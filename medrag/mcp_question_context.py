"""Build a balanced, source-linked starting packet for a medical-history question."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import re
from types import SimpleNamespace

from .clinical_claim_gate import ClinicalClaim
from .local_mcp_evidence import SEARCH_MODES, _limit, _text
from .mcp_concept_resolution import _MEDICATION, _pap_use, resolve_concepts
from .measurements import measurement_aliases, sleep_index_phase
from .scoped_evidence import MAX_APPROVED_EXCERPT_CHARS
from .whole_history_investigation import _potential_conflicts, _sort_key, _typed
from .whole_history_overview import _date_bound, _text_words, care_phase, scope_evidence, topic_for


MAX_GROUPS = 6
MAX_CLAUSES = 12
MAX_QUESTION = 1600
# Leave room for the release's existing snapshot and archive-accounting envelope.
MAX_PACKET_BYTES = 32 * 1024
MAX_LABELS = 5
RETURNABLE_STATES = {"included", "undated", "date_conflict", "overlaps_window"}
DIRECT_LABEL_MATCHES = {"exact_record_label", "equivalent_measurement_label", "catalog_alias"}
GENERIC_TERMS = frozenset({"acute", "all", "any", "assess", "best", "clinical", "condition", "conditions",
                           "concern", "concerns", "current", "date", "diagnosis", "disease", "doctors", "findings",
                           "general", "health", "history", "important", "issue", "issues", "last", "latest", "medical",
                           "mom", "mother", "new", "old", "overall", "patient", "problem", "problems", "recent",
                           "record", "records", "report", "reports", "result", "results", "risk", "risks", "status",
                           "test", "tests", "treatment", "value", "values", "years", "year", "today",
                           "left", "right", "bilateral"})
CLAUSE_SEPARATOR = re.compile(r"(?:[;!?]|,\s+|\b(?:and|versus|vs\.?|while|alongside|as well as)\b)", re.I)
LONGITUDINAL = re.compile(r"\b(?:after|before|chang\w*|compar\w*|deteriorat\w*|earli\w*|evolution|history|"
                          r"improv\w*|over time|progress\w*|since|trend\w*|worsen\w*)\b", re.I)
BROAD_REQUEST = re.compile(r"\b(?:whole history|entire history|full history|overall|general health|all (?:records|findings)|"
                           r"health (?:journey|trajectory)|what matters|all medical|across conditions)\b", re.I)
PAIR_REQUEST = re.compile(r"\b(?:(?:same|shared|common) (?:documented )?(?:blood )?(?:draw|sample|specimen|collection|day|date|test panel)|paired|pair up|together|"
                          r"collected together|drawn together)\b", re.I)
FOLLOWUP_REQUEST = re.compile(r"\b(?:follow[- ]?up|recommend\w*|prescrib\w*|plan\w*|perform\w*|underwent|"
                              r"carried out|completed|surgery|operation|procedure|actually done|actually taken)\b", re.I)
IMAGING_REQUEST = re.compile(r"\b(?:imaging|scan\w*|ultrasound|mri|ct |x[- ]?ray|laterality|lesion\w*|"
                             r"stone\w*|renal calculus|size change|site)\b", re.I)
MEDICATION_REQUEST = re.compile(r"\b(?:medication\w*|medicine\w*|drug\w*|dose\w*|prescription\w*|"
                                r"prescribed|taking|taken|adverse reaction\w*)\b", re.I)
METRIC_NAMES = (
    (re.compile(r"\bfib[-\u2010-\u2015\s]*4\b", re.I), "fib4"),
    (re.compile(r"\bnon[-\u2010-\u2015\s]*hdl(?:\s+cholesterol)?\b", re.I), "non_hdl_cholesterol"),
    (re.compile(r"\b(?:transferrin saturation|tsat)\b", re.I), "transferrin_saturation"),
)


@dataclass(frozen=True)
class GroupPlan:
    query: str
    origin: str
    requested_subject: int | None = None
    topics: tuple[str, ...] = ()
    labels: tuple[tuple[str, str], ...] = ()
    resolution_truncated: bool = False


def _window(snapshot, date_from, date_to, as_of):
    start, end, cutoff = map(_date_bound, (date_from, date_to, as_of))
    if start and ((end and start > end) or (cutoff and start > cutoff)):
        raise ValueError("History window dates are reversed.")
    states, visible = Counter(), {}
    for row in snapshot.rows:
        scoped = scope_evidence(row, date_from=start, date_to=end, as_of=cutoff)
        interval = scoped["date"]
        if scoped["status"] == "included" and ((start and interval["start_date"] < start)
                                                or (end and interval["end_date"] > end)):
            scoped = {**scoped, "status": "overlaps_window"}
        states[scoped["status"]] += 1
        if scoped["status"] in RETURNABLE_STATES:
            visible[row["assertion_id"]] = (row, scoped)
    return visible, states


def _meaningful_resolution(resolution):
    return [item for item in resolution["items"]
            if item["match_type"] != "token_overlap" or any(
                term not in GENERIC_TERMS for term in item["matched_terms"])]


def _resolution(visible, query, aliases):
    rows = SimpleNamespace(rows=[row for row, _ in visible.values()])
    return resolve_concepts(rows, query, limit=20, aliases=aliases(query))


def _question_text(value, maximum):
    if not isinstance(value, str) or len(value) > maximum or any(ord(ch) < 32 and ch not in "\t\r\n" for ch in value):
        raise ValueError("Supply a bounded clinical question or context phrase.")
    return _text(" ".join(value.split()), maximum)


def _clauses(question):
    notes = []
    for phrase in CLAUSE_SEPARATOR.split(question):
        phrase = phrase.strip()
        while len(phrase) > 400:
            end = phrase.rfind(" ", 0, 400)
            if end <= 0:
                end = 400
            notes.append(phrase[:end])
            phrase = phrase[end:].strip()
        if phrase:
            notes.append(phrase)
    return notes


def _auto_plans(visible, question, aliases, origin):
    labels_to_topic = {row.get("concept"): topic_for(row) for row, _ in visible.values()}
    clause_plans, signatures = [], set()
    # Independent clauses keep a long compound question from being treated as
    # one catalog lookup. An exact label can also contribute a different group
    # within the same clause when the recorded topics differ.
    for phrase in _clauses(question)[:MAX_CLAUSES]:
        plans = []
        resolution = _resolution(visible, phrase, aliases)
        grouped = defaultdict(list)
        for item in _meaningful_resolution(resolution):
            grouped[labels_to_topic[item["concept"]]].append((item["concept"], item["match_type"]))
        for item in resolution["topic_suggestions"]:
            grouped.setdefault(item["focus"], [])
        for topic, labels in grouped.items():
            selected = tuple(labels)
            signature = topic, tuple(sorted(label for label, _ in selected))
            if signature in signatures:
                continue
            signatures.add(signature)
            # Rank a specific clinical phrase. Reusing the whole compound
            # question for every group would favor the same dominant topic.
            query = selected[0][0] if selected and len(grouped) > 1 else phrase
            plans.append(GroupPlan(query, origin, topics=(topic,), labels=selected,
                                   resolution_truncated=resolution["truncated"]))
        if plans:
            clause_plans.append(plans)
    # Give different clauses a first opportunity before returning a second
    # topic from one clause with many matching labels.
    return [plans[index] for index in range(max(map(len, clause_plans), default=0))
            for plans in clause_plans if index < len(plans)]


def _rank_in_window(query, rank, visible):
    result = rank(query)
    ids = []
    for item in result.get("items", ()):
        current = visible.get(item.get("assertion_id"))
        if not current:
            continue
        row, _ = current
        if all(item.get(key) == row.get(key) for key in ("revision", "source_id", "reading_id")):
            ids.append(row["assertion_id"])
    return list(dict.fromkeys(ids)), [mode for mode in result.get("search_modes", ()) if mode in SEARCH_MODES]


def _claim_check(row, scoped, source_dates):
    when = scoped["date"]
    if scoped["status"] != "included" or not when or scoped["date_basis"] != "clinical":
        return None, "clinical_day_not_established_in_window"
    day = when["start_date"]
    if when["precision"] != "day" or day != when["end_date"]:
        return None, "exact_clinical_day_required"
    if (when["role"], day, day) not in source_dates:
        return None, "source_date_literal_required"
    claim = {"concept": row.get("concept"), "assertion_ids": [row["assertion_id"]], "date": day,
             "date_role": when["role"], "temporal_scope": "recorded"}
    if row.get("status"):
        claim["expected_status"] = row["status"]
    if (row.get("raw_value") and row.get("raw_unit") is not None
            and row.get("operator") in (None, "=", "<", ">", "<=", ">=", "~", "≤", "≥", "≈")):
        claim["raw_value"], claim["raw_unit"] = row["raw_value"], row["raw_unit"]
        if row.get("operator") is not None:
            claim["operator"] = row["operator"]
    if "expected_status" not in claim and "raw_value" not in claim:
        return None, "specific_recorded_status_or_value_required"
    try:
        ClinicalClaim.model_validate(claim)
    except ValueError:
        return None, "typed_claim_requires_further_review"
    return claim, "requires_review_clinical_claims"


def _entry(match, basis, literal_dates):
    row, scoped = match
    item = {**_typed(row, scoped), "window_status": scoped["status"], "match_basis": basis}
    if row.get("field_confidence") is not None:
        item["field_confidence"] = row["field_confidence"]
    excerpt = row.get("excerpt")
    if isinstance(excerpt, str) and len(excerpt) <= MAX_APPROVED_EXCERPT_CHARS:
        item["excerpt"] = excerpt
    check, status = _claim_check(row, scoped, literal_dates.get(row["assertion_id"], ()))
    item["claim_check_status"] = status
    if check is not None:
        item["claim_check"] = check
    return item


def _choose(matched, related, label_order, rank_ids, longitudinal, limit):
    candidates = {entry[0][0]["assertion_id"]: entry for entry in matched + related}
    ranks = {item: index for index, item in enumerate(rank_ids)}
    selected = []

    def add(entry):
        if entry and len(selected) < limit and entry[0][0]["assertion_id"] not in selected:
            selected.append(entry[0][0]["assertion_id"])

    def ordered(entries):
        return sorted(entries, key=lambda entry: _sort_key(entry[0]))

    def best(entries):
        return min(entries, key=lambda entry: (
            entry[1] not in DIRECT_LABEL_MATCHES,
            entry[0][1]["status"] != "included", entry[0][1]["date_basis"] != "clinical",
            ranks.get(entry[0][0]["assertion_id"], 100), -int(
                (entry[0][1]["date"] or {}).get("start_date", "0000-00-00").replace("-", "")),
            entry[0][0]["assertion_id"],
        ), default=None)

    # Explicit same-event disagreements are valuable to read together. The
    # existing conflict test compares status/value, event, context and day.
    direct = [entry for entry in matched if entry[1] in DIRECT_LABEL_MATCHES]
    preferred = direct or matched
    conflicts = _potential_conflicts([entry for entry, _ in matched])
    preferred_conflicts = (_potential_conflicts([entry for entry, _ in preferred])
                           if direct and len(direct) != len(matched) else conflicts)
    if preferred_conflicts["items"] and limit >= 2:
        pair = preferred_conflicts["items"][0]
        for key in ("first", "second"):
            add(candidates.get(pair[key]["assertion_id"]))

    # Cover different requested labels before spending the preview on more
    # values from one common analyte.
    preferred_labels = {entry[0][0].get("concept") for entry in preferred}
    if len(preferred_labels) > 1:
        for label in label_order:
            if label in preferred_labels:
                add(best([entry for entry in preferred if entry[0][0].get("concept") == label]))
    clinical = ordered([entry for entry in preferred if entry[0][1]["status"] == "included"
                        and entry[0][1]["date_basis"] == "clinical"])
    if longitudinal and clinical:
        add(clinical[-1])
        add(clinical[0])
    add(best(matched))
    for entries in (matched, related):
        for candidate in sorted(entries, key=lambda entry: (
            entry[1] not in DIRECT_LABEL_MATCHES,
            entry[0][1]["status"] != "included", entry[0][0]["assertion_id"] not in ranks,
            ranks.get(entry[0][0]["assertion_id"], 100), _sort_key(entry[0]),
        )):
            add(candidate)
    return [candidates[item] for item in selected], len(conflicts["items"]) + conflicts["omitted_pairs"]


def _group(plan, visible, ranked, modes, question, limit, window, literal_dates):
    labels = dict(plan.labels)
    topics = set(plan.topics)
    matched = []
    for row, scoped in visible.values():
        concept = row.get("concept")
        if concept in labels:
            matched.append(((row, scoped), labels[concept]))
        elif not labels and topic_for(row) in topics and plan.origin != "ranked_discovery":
            matched.append(((row, scoped), "topic_discovery"))
    matched_ids = {row["assertion_id"] for (row, _), _ in matched}
    sided = {"left", "right", "bilateral"}
    normalized = _text_words(plan.query)
    words = set(normalized.split())
    requested_sides = words & sided
    only_pap_use = _pap_use(normalized, words) and not words & {"ahi", "apnea", "apnoea", "index"}

    def compatible_side(row):
        recorded = set(_text_words(str(row.get("concept") or "")).split()) & sided
        return not requested_sides or not recorded or bool(requested_sides & recorded)

    def related_usage(row):
        return not only_pap_use or (row.get("kind") not in _MEDICATION
                                    and not sleep_index_phase(row.get("concept") or ""))

    related = [(visible[item], "ranked_search_lead") for item in ranked if item not in matched_ids
               and (not topics or topic_for(visible[item][0]) in topics) and compatible_side(visible[item][0])
               and related_usage(visible[item][0])]
    chosen, conflict_count = _choose(matched, related, list(labels), ranked, bool(LONGITUDINAL.search(question)), limit)
    scopes = Counter(scope["status"] for (row, scope), _ in matched)
    phases = Counter(care_phase(row) for (row, _), _ in matched)
    count_labels = Counter(row.get("concept") for (row, _), _ in matched)
    direct_count = sum(basis in DIRECT_LABEL_MATCHES for _, basis in matched)
    arguments = {"concepts": list(labels)[:MAX_LABELS], **{key: value for key, value in window.items() if value is not None}}
    group = {
        "origin": plan.origin, "requested_subject": plan.requested_subject, "topics": list(plan.topics),
        "resolved_labels": [{"concept": label, "match_basis": basis, "findings_in_scope": count_labels[label]}
                            for label, basis in plan.labels[:MAX_LABELS]],
        "coverage": {"matched_findings": len(matched), "matched_source_positions": len({row["source_id"] for (row, _), _ in matched}),
                     "exact_or_alias_findings": direct_count, "discovery_match_findings": len(matched) - direct_count,
                     "matched_window_states": dict(scopes), "matched_care_phases": dict(phases),
                     "resolved_labels_available": len(plan.labels), "omitted_label_details": max(0, len(plan.labels) - MAX_LABELS),
                     "resolution_candidate_limit_reached": plan.resolution_truncated,
                     "ranked_related_candidates": len(related), "same_event_conflict_pairs": conflict_count,
                     "shown_findings": 0, "other_matched_or_ranked_findings": len(matched) + len(related)},
        "search_modes": modes, "evidence": [],
        "followup": ({"tool": "get_timeline", "arguments": arguments} if labels else
                     {"tool": "get_history_overview", "arguments": {**window, "focus": plan.topics[0]}} if
                     len(plan.topics) == 1 and plan.origin != "ranked_discovery" else
                     {"tool": "resolve_concepts", "reason": "Check the requested subject and use a returned evidence ID."}),
    }
    return group, [_entry(entry, basis, literal_dates) for entry, basis in chosen]


def _packet_size(result):
    return len(json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"))


def _measurement_labels(groups, visible):
    measurement_kinds = {"lab_result", "lab_panel", "measurement"}
    concepts = {row.get("concept") for row, _ in visible.values() if row.get("kind") in measurement_kinds}
    by_group = [[item["concept"] for item in group["resolved_labels"] if item["concept"] in concepts] for group in groups]
    selected, represented = [], set()
    for index in range(max(map(len, by_group), default=0)):
        for labels in by_group:
            if index >= len(labels):
                continue
            label = labels[index]
            family = {_text_words(item) for item in measurement_aliases((label,)) | {label}}
            if represented & family:
                continue
            selected.append(label)
            represented.update(family)
            if len(selected) == 4:
                return selected
        if len(selected) >= 2:
            # Prefer one named analyte per independently requested group.
            return selected
    return selected


def _next_steps(question, groups, visible, window):
    dates = {key: value for key, value in window.items() if value is not None}
    steps = []
    for pattern, metric in METRIC_NAMES:
        if pattern.search(question):
            steps.append({"tool": "calculate_clinical_metric", "arguments": {"metric": metric, **dates},
                          "use": "Use the requested date bounds and verified inputs from a documented collection. Review the calculation and any omitted inputs."})
    if PAIR_REQUEST.search(question):
        labels = _measurement_labels(groups, visible)
        step = {"tool": "get_paired_measurements", "use": "Check same-collection evidence for the requested measurements. A shared calendar date alone is insufficient."}
        if len(labels) >= 2:
            step["arguments"] = {"concepts": labels, **dates}
        steps.append(step)
    if FOLLOWUP_REQUEST.search(question):
        steps.extend([
            {"tool": "get_timeline", "use": "Separate the recommendation, performed procedure, documented exposure and later clinical findings; use the relevant group's exact labels and requested dates."},
            {"tool": "get_followups", "use": "Find approved follow-up candidates and later evidence. Use trace_followup with a specific recommendation assertion ID to check what happened."},
            {"tool": "trace_followup", "use": "Start with the approved recommendation's assertion ID to distinguish a possible later match, completed action and documented outcome."},
        ])
    if IMAGING_REQUEST.search(question):
        steps.append({"tool": "compare_imaging_reports", "use": "Choose two relevant approved imaging source IDs and compare exact wording, date role, location and laterality. An anatomical finding can refer to a different lesion."})
    if MEDICATION_REQUEST.search(question):
        steps.append({"tool": "get_medication_history", "use": "Separate prescriptions, reported use, confirmed administration, discontinuation and reactions. Apply the requested date bounds."})
    if LONGITUDINAL.search(question):
        steps.extend([
            {"tool": "run_analysis", "use": "Calculate a trend for one comparable recorded measurement with its correct date role, units and site."},
            {"tool": "compare_periods", "use": "Use the exact concepts and the question's two comparable, nonoverlapping date windows when available."},
        ])
    steps.extend([
        {"tool": "get_evidence", "use": "Reopen selected assertion IDs to confirm exact wording and page."},
        {"tool": "get_history_overview", "arguments": dates, "use": "Review the whole history or important omitted topics, respecting any requested date bounds."},
        {"tool": "get_record_review_queue", "use": "If findings are missing, check which approved review tickets exist. Tickets do not establish a clinical finding or its historical availability."},
        {"tool": "audit_finding", "use": "Independently investigate competing explanations and contrary findings. Check dates, clinical context and comparability before a claimed change, absence or connection. Retain the requested historical cutoff."},
        {"tool": "review_clinical_claims", "use": "Copy the selected claim_check objects into claims (up to six per call). Inspect withheld reasons and cite returned rendered_facts. Retain the question's date scope even if fresh checks reveal newer evidence. A recorded fact does not establish current status."},
    ])
    return steps


def question_context(snapshot, question, subjects=None, recent_context=None, date_from=None, date_to=None, as_of=None,
                     limit_per_subject=3, *, aliases, rank):
    """Return a compact multi-subject investigation entry point for the approved snapshot."""
    question = _question_text(question, MAX_QUESTION)
    if subjects is not None and (not isinstance(subjects, list) or len(subjects) > MAX_GROUPS):
        raise ValueError("Supply at most six separate clinical subjects.")
    subjects = [_question_text(subject, 256) for subject in subjects or []]
    normalized_subjects = {_text_words(subject) for subject in subjects}
    if "" in normalized_subjects or len(normalized_subjects) != len(subjects):
        raise ValueError("Supply distinct clinical subjects.")
    if recent_context is not None:
        recent_context = _question_text(recent_context, 256)
    limit = _limit(limit_per_subject, 5)
    window = {"date_from": date_from, "date_to": date_to, "as_of": as_of}
    visible, states = _window(snapshot, **window)
    topic_map = {row.get("concept"): topic_for(row) for row, _ in visible.values()}
    topic_counts = Counter(topic_for(row) for row, _ in visible.values())
    cached_ranks = {}

    def ranked(query):
        if query not in cached_ranks:
            cached_ranks[query] = _rank_in_window(query, rank, visible) if visible else ([], [])
        return cached_ranks[query]

    plans = []
    if subjects:
        for number, phrase in enumerate(subjects, 1):
            resolved = _resolution(visible, phrase, aliases)
            labels = tuple((item["concept"], item["match_type"]) for item in _meaningful_resolution(resolved))
            topics = ({topic_map[label] for label, _ in labels} if labels else
                      {item["focus"] for item in resolved["topic_suggestions"]})
            plans.append(GroupPlan(phrase, "requested_subject", number, tuple(sorted(topics)), labels,
                                   resolved["truncated"]))
    else:
        plans = _auto_plans(visible, question, aliases, "question_clue")
        if not plans and recent_context:
            plans = _auto_plans(visible, recent_context, aliases, "recent_subject_hint")
        if not plans:
            # Without record-label evidence, inspect every topic at the coverage
            # level. Ranked candidates only provide additional question leads.
            query = _clauses(question)[0] if _clauses(question) else question[:400]
            ids, _ = ranked(query)
            for topic in dict.fromkeys(topic_for(visible[item][0]) for item in ids):
                origin = "whole_history_topic" if BROAD_REQUEST.search(question) else "ranked_discovery"
                plans.append(GroupPlan(query, origin, topics=(topic,)))
            suggested = {plan.topics[0] for plan in plans}
            plans.extend(GroupPlan("", "whole_history_topic", topics=(topic,)) for topic in
                         sorted(topic_counts, key=lambda item: (-topic_counts[item], item)) if topic not in suggested)

    groups, packets = [], []
    for plan in plans[:MAX_GROUPS]:
        ids, modes = ranked(plan.query) if plan.query else ([], [])
        group, packet = _group(plan, visible, ids, modes, question, limit, window, getattr(snapshot, "literal_dates", {}))
        groups.append(group)
        packets.append(packet)
    result = {
        "coverage": {"approved_findings_examined": len(snapshot.rows), "within_or_unplaced_in_window": len(visible),
                     "window_states": dict(states), "visible_topic_counts": dict(sorted(topic_counts.items())),
                     "groups_available": len(plans), "omitted_groups": max(0, len(plans) - len(groups)),
                     "automatic_clauses_not_examined": (0 if subjects else max(0, len(_clauses(question)) - MAX_CLAUSES))},
        "groups": groups,
        "next_steps": _next_steps(question, groups, visible, window),
        "current_status": "unestablished_by_question_context",
        "interpretation": "Each group is a bounded retrieval preview. Search leads are pointers for further review. "
                          "Overlapping, undated or conflicting timing is explicitly labelled. "
                          "Association, treatment effects, current status and clinical conclusions require separate verification.",
    }
    # Allocate the byte budget in rounds so one long subject cannot crowd out
    # all remaining groups. The full evidence IDs are kept together or omitted.
    for offset in range(limit):
        for group, packet in zip(groups, packets):
            if offset >= len(packet):
                continue
            candidate = packet[offset]
            group["evidence"].append(candidate)
            if _packet_size(result) > MAX_PACKET_BYTES - 256:
                group["evidence"].pop()
                compact = {key: value for key, value in candidate.items() if key != "excerpt"}
                group["evidence"].append(compact)
                if _packet_size(result) > MAX_PACKET_BYTES - 256:
                    if "claim_check" in compact:
                        compact.pop("claim_check")
                        compact["claim_check_status"] = "claim_template_omitted_for_budget"
                    if _packet_size(result) > MAX_PACKET_BYTES - 256:
                        group["evidence"].pop()
    for group in groups:
        count = len(group["evidence"])
        group["coverage"]["shown_findings"] = count
        group["coverage"]["other_matched_or_ranked_findings"] -= count
    return result
