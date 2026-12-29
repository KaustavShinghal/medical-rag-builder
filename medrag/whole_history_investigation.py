"""Read-only investigations and claim checks over an approved history snapshot."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from .audit import SEMANTIC_OPPOSITES
from .measurements import sleep_index_phase
from .whole_history_overview import care_phase, evidence_ref, primary_date, scope_evidence, topic_for


DATE_ROLES = frozenset({"event", "specimen", "result", "consultation", "historical", "start", "stop", "report"})
CLINICAL_ROLES = DATE_ROLES - {"report"}
OPERATOR_ALIASES = {None: "=", "≤": "<=", "≥": ">=", "≈": "~"}
OPPOSITES = {
    **SEMANTIC_OPPOSITES,
    "performed": {"not_performed", "cancelled"},
    "completed": {"not_performed", "cancelled"},
    "taken": {"not_taken"},
    "not_taken": {"taken"},
    "not_performed": {"performed", "completed"},
    "cancelled": {"performed", "completed"},
}
CONTEXT_FIELDS = ("modality", "method", "specimen", "body_site", "site", "laterality", "device")
ACTION_PHASES = ("performed_procedure", "confirmed_exposure", "observed_outcome", "adverse_reaction",
                 "explicit_absence", "planned_or_prescribed", "diagnosis", "reported_exposure")
MAX_CONTEXT = 6
MAX_COUNTERS = 8
NEGATIVE_STATUSES = frozenset({"negated", "negative", "not_present", "absent", "ruled_out", "explicit_absence"})
NORMAL_LABELS = frozenset({"normal", "within_normal_limits", "within_reference_range", "unremarkable"})
ABNORMAL_LABELS = frozenset({"abnormal", "high", "low", "elevated", "decreased"})
UNPERFORMED = frozenset({"not_performed", "cancelled", "not_taken", "not_administered"})
PERFORMED_OR_EXPOSED = frozenset({"performed", "completed", "undertaken", "done", "administered", "actual_use",
                                  "taken", "confirmed_exposure", "used"})
AFFIRMATIVE_STATUSES = frozenset({"positive", "present", "confirmed", "diagnosed", "detected"})
DIRECT_STATUSES = frozenset({
    "documented", "recorded", "present", "positive", "confirmed", "diagnosed", "detected", "measured",
    "reported", "resulted", "performed", "completed", "administered", "taken", "used", "actual_use",
})
REVIEWED_REPORT_LINKS = frozenset({"same_test_support", "reviewed_continuation", "duplicate_representation"})


def _day(value):
    if value is None or type(value) is date:
        return value
    if not isinstance(value, str) or not (len(value) == 10 and value[4] == value[7] == "-"):
        raise ValueError("Use an ISO calendar day for the history filter.")
    return date.fromisoformat(value)


def _key(value):
    return " ".join(str(value or "").casefold().split())


def _terms(concept, aliases):
    normalized = _key(concept)
    names = {normalized}
    for key, other in (aliases or {}).items():
        if _key(key) == normalized:
            values = [other] if isinstance(other, str) else other
            names.update(_key(item) for item in values)
    return names


def _operator(value):
    return OPERATOR_ALIASES.get(value, value)


def _dates(row, role=None):
    return [entry for entry in row.get("dates") or () if entry.get("role") in DATE_ROLES
            and (role is None or entry["role"] == role) and entry.get("start_date") and entry.get("end_date")]


def _single_interval(row, role=None):
    dates = _dates(row, role)
    values = {(entry["start_date"], entry["end_date"]) for entry in dates}
    return next(iter(values)) if len(values) == 1 else None


def _typed(row, scoped):
    # The local evidence reader has already checked these fields. The whole-history
    # packet deliberately leaves literal excerpts and underlying locations to drill-down.
    out = {**evidence_ref(row), "kind": row["kind"], "concept": row["concept"], "status": row["status"],
           "date": scoped["date"], "date_basis": scoped["date_basis"], "phase": care_phase(row)}
    for name in ("raw_value", "raw_unit", "operator", "verification"):
        if row.get(name) is not None:
            out[name] = row[name]
    return out


def _sort_key(entry):
    row, scoped = entry
    when = scoped["date"] or {}
    return (when.get("start_date") or "9999-12-31", when.get("end_date") or "9999-12-31",
            str(row["assertion_id"]))


def _same_context(first, second):
    phase_a, phase_b = (sleep_index_phase(row.get("concept") or "") for row in (first, second))
    if phase_a and phase_b and phase_a != phase_b:
        return False
    a, b = first.get("_clinical_context") or {}, second.get("_clinical_context") or {}
    return all(not a.get(key) or not b.get(key) or _key(a[key]) == _key(b[key]) for key in CONTEXT_FIELDS)


def _same_event(first, second):
    return (bool(first.get("_event_key")) and first["_event_key"] == second.get("_event_key")
            and first["kind"] == second["kind"] and _same_context(first, second))


def _numeric_literal(value):
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def _distinct_values(first, second):
    if (first.get("raw_unit") or "") != (second.get("raw_unit") or ""):
        return False
    a, b = _numeric_literal(first.get("raw_value")), _numeric_literal(second.get("raw_value"))
    if a is None or b is None:
        return False
    # Two different inequalities (or an exact value and compatible threshold)
    # do not establish a contradictory measurement.
    return a != b and _operator(first.get("operator")) == _operator(second.get("operator")) == "="


def _opposed(first, second):
    return _opposes(_status(first), _status(second))


def _status(row):
    status = _key(row.get("status"))
    literal = _key(row.get("raw_value"))
    if status in DIRECT_STATUSES and literal in NORMAL_LABELS | ABNORMAL_LABELS | NEGATIVE_STATUSES | {"positive"}:
        return literal
    return status


def _opposes(expected, observed):
    return (observed in OPPOSITES.get(expected, ())
            or (expected in AFFIRMATIVE_STATUSES and observed in NEGATIVE_STATUSES)
            or (expected in NEGATIVE_STATUSES and observed in AFFIRMATIVE_STATUSES)
            or (expected in NORMAL_LABELS and observed in ABNORMAL_LABELS)
            or (expected in ABNORMAL_LABELS and observed in NORMAL_LABELS))


def _presence(row, basis):
    status, phase = _key(row.get("status")), care_phase(row)
    if status in UNPERFORMED:
        return False
    if phase in {"planned_or_prescribed", "reported_exposure"} or status in {
        "suspected", "possible", "provisional", "pending", "deferred", "indeterminate", "unknown",
    }:
        return None
    if status in NEGATIVE_STATUSES or _status(row) in NEGATIVE_STATUSES:
        if basis == "record" and row.get("kind") in {"lab_result", "observation", "imaging", "finding"}:
            return True
        return False
    if status in DIRECT_STATUSES or _status(row) in NORMAL_LABELS | ABNORMAL_LABELS:
        return True
    return None


def _report_context(first, second, reviewed_pairs):
    left, right = primary_date(first), primary_date(second)
    if not left or not right:
        return False
    if left["role"] == "historical" or right["role"] == "historical":
        return False
    if not left["start_date"] == left["end_date"] == right["start_date"] == right["end_date"]:
        return False
    source_a, source_b = first.get("source_id"), second.get("source_id")
    if not source_a or not source_b or (source_a != source_b and frozenset((source_a, source_b)) not in reviewed_pairs):
        return False
    if _same_context(first, second):
        return True
    # An explicitly paired bilateral and focal statement can be at different
    # anatomical granularity inside a single report. This is report-level
    # opposition, not an assertion that the two describe one measured object.
    a, b = (row.get("_clinical_context") or {} for row in (first, second))
    sides = {_key(a.get("laterality")), _key(b.get("laterality"))}
    broader_scope = bool(sides & {"bilateral", "both", "both sides"}) and bool(sides & {"left", "right"})
    return broader_scope and all(not a.get(key) or not b.get(key) or _key(a[key]) == _key(b[key])
                                 for key in ("modality", "method", "device", "specimen"))


def _explicit_related_opposition(first, second, reviewed_pairs):
    if not _report_context(first, second, reviewed_pairs):
        return False
    if any(care_phase(row) == "planned_or_prescribed" for row in (first, second)):
        return False
    status_a, status_b = _status(first), _status(second)
    a_negative = status_a in NORMAL_LABELS | NEGATIVE_STATUSES
    b_negative = status_b in NORMAL_LABELS | NEGATIVE_STATUSES
    return ((a_negative and not b_negative and _presence(second, "finding") is True)
            or (b_negative and not a_negative and _presence(first, "finding") is True))


def _potential_conflicts(entries, *, group_aliases=False):
    events = defaultdict(list)
    for row, scoped in entries:
        if row.get("_event_key") and scoped["status"] == "included":
            key = None if group_aliases else _key(row["concept"])
            events[(row["_event_key"], key)].append((row, scoped))
    hits, count = [], 0
    for group in events.values():
        for index, (first, when) in enumerate(group):
            for second, other_when in group[index + 1:]:
                if _event_conflict(first, second):
                    count += 1
                    if len(hits) < 2:
                        hits.append({"first": _typed(first, when), "second": _typed(second, other_when)})
    return {"items": hits, "omitted_pairs": count - len(hits)}


def _event_conflict(first, second):
    left, right = primary_date(first), primary_date(second)
    return (_same_event(first, second) and left is not None and right is not None
            and left["role"] in CLINICAL_ROLES and left["role"] == right["role"]
            and left["start_date"] == left["end_date"] == right["start_date"] == right["end_date"]
            and (_opposed(first, second) or _distinct_values(first, second)))


def _topic(name, entries, *, group_aliases=False):
    ordered = sorted(entries, key=_sort_key)
    clinical = [entry for entry in ordered if entry[1]["status"] == "included" and entry[1]["date_basis"] == "clinical"]
    report_only = [entry for entry in ordered if entry[1]["status"] == "included" and entry[1]["date_basis"] == "report_only"]
    anchors = {}
    if clinical:
        anchors["earliest_clinical"] = _typed(*clinical[0])
        if clinical[-1] != clinical[0]:
            anchors["latest_clinical"] = _typed(*clinical[-1])
    if report_only:
        anchors["latest_report_only"] = _typed(*report_only[-1])
    unplaced = [entry for entry in ordered if entry[1]["status"] in {"undated", "date_conflict"}]
    if unplaced:
        anchors["unplaced_timing_example"] = _typed(*unplaced[0])
    actions = {}
    # Keep a clinical date as the main timing for a phase when available.
    # A report-only entry may still support a different phase.
    for row, scoped in report_only + clinical:
        phase = care_phase(row)
        if phase in ACTION_PHASES:
            actions[phase] = (row, scoped)
    disclosed_actions = [phase for phase in ACTION_PHASES if phase in actions][:4]
    # Give later evidence explicitly. Temporal succession without a reviewed
    # same-episode outcome is represented as chronology rather than resolution.
    intervention = next(((row, scoped) for row, scoped in reversed(clinical)
                         if care_phase(row) in {"performed_procedure", "confirmed_exposure"}), None)
    later = []
    if intervention is not None:
        cutoff = intervention[1]["date"]["end_date"]
        later = [entry for entry in clinical if entry[1]["date"]["start_date"] > cutoff]
    events = set()
    for row, scoped in ordered:
        when = scoped["date"]
        events.add(("recorded", row["_event_key"], when["role"], when["start_date"], when["end_date"])
                   if row.get("_event_key") and when else ("assertion", row["assertion_id"], row["revision"]))
    return {
        "topic": name, "findings": len(ordered), "events": len(events),
        "dated_findings_in_window": len(clinical) + len(report_only),
        "scope_states": dict(Counter(scope["status"] for _, scope in ordered)),
        "date_bases": dict(Counter(scope["date_basis"] for _, scope in ordered)),
        "care_phases": dict(Counter(care_phase(row) for row, _ in ordered)),
        "anchors": anchors,
        "latest_actions_by_phase": {phase: _typed(*actions[phase]) for phase in disclosed_actions},
        "omitted_action_phases": len(actions) - len(disclosed_actions),
        "later_clinical_context": {"count": len(later), "latest": _typed(*later[-1]) if later else None,
                                   "establishes_outcome": False},
        "potential_conflicts": _potential_conflicts(ordered, group_aliases=group_aliases),
        "outcome_status": ("recorded_outcomes_present_relationship_unestablished"
                           if any(care_phase(row) == "observed_outcome" for row, _ in clinical)
                           else "outcome_not_established_by_investigation"),
    }


def investigate_history(rows, question, concepts, *, date_from=None, date_to=None, as_of=None, ranked_ids=(),
                        links=(), aliases=None):
    """Traverse every approved finding, then attach bounded, secondary evidence context."""
    if not isinstance(question, str) or not question.strip() or len(question) > 400 or len(concepts) > 8:
        raise ValueError("Supply a bounded whole-history question and up to eight concepts.")
    if any(not _key(concept) for concept in concepts) or len({_key(concept) for concept in concepts}) != len(concepts):
        raise ValueError("Supply distinct, nonempty investigation concepts.")
    first, last, cutoff = _day(date_from), _day(date_to), _day(as_of)
    if (first and last and first > last) or (first and cutoff and first > cutoff):
        raise ValueError("History dates must be ordered.")
    groups = {concept: [] for concept in concepts}
    selected = set()
    dated_matches = set()
    allowed = {}
    states = Counter()
    years = Counter()
    terms = {concept: _terms(concept, aliases) for concept in concepts}
    for row in rows:
        scoped = scope_evidence(row, date_from=first, date_to=last, as_of=cutoff)
        status = scoped["status"]
        interval = scoped["date"]
        if status == "included" and ((first and interval["start_date"] < first.isoformat())
                                     or (last and interval["end_date"] > last.isoformat())):
            status = "overlaps_window"
            scoped = {**scoped, "status": status}
        states[status] += 1
        if status not in {"included", "undated", "date_conflict", "overlaps_window"}:
            continue
        allowed[row["assertion_id"]] = row, scoped
        targets = [concept for concept, names in terms.items() if _key(row["concept"]) in names]
        if not concepts:
            targets = [topic_for(row)]
        for name in targets:
            groups.setdefault(name, []).append((row, scoped))
        if targets:
            selected.add(row["assertion_id"])
            if status == "included":
                dated_matches.add(row["assertion_id"])
        if status == "included":
            years[scoped["date"]["start_date"][:4]] += 1

    ranked = [allowed[item] for item in dict.fromkeys(ranked_ids) if item in allowed and
              allowed[item][1]["status"] == "included"]
    selected_sources = {allowed[item][0]["source_id"] for item in selected}
    visible_sources = {row["source_id"] for row, scoped in allowed.values() if scoped["status"] == "included"}
    linked = [
        {key: link[key] for key in ("source_id", "related_source_id", "relation")}
        for link in links if link.get("source_id") in visible_sources and link.get("related_source_id") in visible_sources
        and (link["source_id"] in selected_sources or link["related_source_id"] in selected_sources)
        and isinstance(link.get("relation"), str) and not link.get("provisional", False) and cutoff is None
    ]
    ranked_groups = sorted(groups.items(), key=lambda group: (-len(group[1]), group[0]))
    # All topic counts remain available even when detailed anchors are capped.
    detailed = [_topic(name, records, group_aliases=bool(concepts)) for name, records in ranked_groups[:8]]
    return {
        "coverage": {"findings_examined": len(rows), "findings_matched": len(selected),
                     "dated_matches_in_window": len(dated_matches),
                     "scope_states": dict(states), "findings_by_year": dict(sorted(years.items())),
                     "topic_counts": {name: len(entries) for name, entries in ranked_groups},
                     "omitted_topic_details": max(0, len(ranked_groups) - len(detailed)),
                     "raw_ocr_discovery": "trusted_local_review_only"},
        "topics": detailed,
        "ranked_context": {"items": [_typed(row, scoped) for row, scoped in ranked[:MAX_CONTEXT]],
                           "omitted_findings": max(0, len(ranked) - MAX_CONTEXT),
                           "used_as_sole_history": False},
        "source_relationships": {"items": linked[:MAX_CONTEXT], "omitted_links": max(0, len(linked) - MAX_CONTEXT),
                                 "establishes_outcome": False},
    }


def _expected_result(row, target_role, day, expected_status, raw_value, raw_unit, operator,
                     expected_presence=None, presence_basis="finding"):
    if day is not None:
        wanted = (day.isoformat(), day.isoformat())
        if _single_interval(row, target_role) != wanted:
            return "date_role_or_precision_mismatch"
    if expected_status is not None:
        wanted_status = _key(expected_status)
        if wanted_status in PERFORMED_OR_EXPOSED and care_phase(row) == "planned_or_prescribed":
            return "different_recorded_status"
        if wanted_status not in {_key(row["status"]), _status(row)}:
            if _opposes(wanted_status, _status(row)):
                return "contrary_recorded_status"
            return "different_recorded_status"
    if expected_presence is not None:
        observed = _presence(row, presence_basis)
        if observed is None:
            return "requested_presence_not_established"
        if observed is not expected_presence:
            return "documented_record_contradicts_absence" if observed else "explicit_absence_contradicts_presence"
    if raw_value is not None:
        if (row.get("raw_unit") or "") != raw_unit or row.get("raw_value") is None:
            return "value_or_unit_not_comparable"
        if row["raw_value"] != raw_value or _operator(row.get("operator")) != _operator(operator):
            expected = {"raw_unit": raw_unit, "raw_value": raw_value, "operator": operator}
            if _distinct_values(row, expected):
                return "different_exact_value"
            return "different_recorded_literal"
    return "matches"


CONTRARY_CHECKS = frozenset({"contrary_recorded_status", "different_exact_value",
                            "documented_record_contradicts_absence", "explicit_absence_contradicts_presence"})


def _ordered_pair_checks(entries, date_role, expected_change):
    first, second = (row for row, _ in entries)
    if _key(first["concept"]) != _key(second["concept"]):
        return "different_concept", None, []
    if not _same_context(first, second):
        return "different_measurement_context", None, []
    actual_kind = first["kind"]
    if actual_kind != second["kind"]:
        return "different_record_kind", None, []
    left, right = (row.get("_clinical_context") or {} for row in (first, second))
    same_finding = bool(left.get("finding_id") and left["finding_id"] == right.get("finding_id"))
    if actual_kind not in {"lab_result", "observation"}:
        if not same_finding:
            return "finding_identity_unestablished", None, []
    if actual_kind != "lab_result":
        if ((set(left) | set(right)) & set(CONTEXT_FIELDS)) - (set(left) & set(right)):
            return "measurement_context_incomplete", None, []
        known_method = any(left.get(key) and right.get(key) for key in ("modality", "method", "device"))
        known_site = any(left.get(key) and right.get(key) for key in ("body_site", "site", "specimen"))
        if not same_finding and not (known_method and known_site):
            return "measurement_context_incomplete", None, []

    role = date_role
    if role is None:
        candidates = [primary_date(row) for row, _ in entries]
        if any(item is None for item in candidates) or candidates[0]["role"] != candidates[1]["role"]:
            return "date_role_or_precision_mismatch", None, []
        role = candidates[0]["role"]
    dates = [_single_interval(row, role) for row, _ in entries]
    if role not in CLINICAL_ROLES or any(interval is None or interval[0] != interval[1] for interval in dates):
        return "date_role_or_precision_mismatch", None, []
    if dates[0] == dates[1] or _same_event(first, second):
        return "distinct_clinical_observations_required", None, []
    values = [_numeric_literal(row.get("raw_value")) for row, _ in entries]
    if (any(value is None for value in values)
            or any(_operator(row.get("operator")) != "=" for row, _ in entries)
            or not first.get("raw_unit") or first.get("raw_unit") != second.get("raw_unit")):
        return "value_or_unit_not_comparable", None, []
    before, after = sorted(range(2), key=dates.__getitem__)
    if values[before] < values[after]:
        actual = "increase"
    elif values[before] > values[after]:
        actual = "decrease"
    else:
        actual = "unchanged"
    evidence = [dict(_typed(*entries[index]), comparison_date=dates[index][0], comparison_date_role=role)
                for index in (before, after)]
    reason = "change_direction_checked" if actual == expected_change else "opposite_recorded_change"
    return reason, actual, evidence


def _audit_comparison(scoped, concept_terms, assertion_ids, expected_change, date_role, base):
    citations, entries = [], []
    for item in assertion_ids:
        if item not in scoped:
            citations.append({"check": "reference_unavailable_in_approved_scope"})
            continue
        row, when = scoped[item]
        check = "eligible_for_comparison" if _key(row["concept"]) in concept_terms else "different_concept"
        citations.append({"reference": evidence_ref(row), "check": check})
        if check == "eligible_for_comparison":
            entries.append((row, when))
    if len(assertion_ids) != 2 or len(entries) != 2:
        reason, actual, evidence = "two_approved_comparable_references_required", None, []
    else:
        reason, actual, evidence = _ordered_pair_checks(entries, date_role, expected_change)
    status = ("supported" if reason == "change_direction_checked" else
              "contradicted" if reason == "opposite_recorded_change" else "unresolved")
    return {**base, "status": status, "citation_checks": citations,
            "claim_limitations": [] if actual is not None else [reason], "context": {},
            "support": evidence if status == "supported" else [],
            "counterevidence": [dict(item, reason=reason) for item in evidence] if status == "contradicted" else [],
            "comparison": {"check": reason, "expected_change": expected_change, "observed_change": actual,
                           "scope": "direction_of_comparable_recorded_values_no_causation_or_focal_identity"}}


def audit_finding(rows, concept, assertion_ids, *, date_role=None, expected_status=None, raw_value=None,
                  raw_unit=None, operator=None, date=None, as_of=None, aliases=None, competing_concepts=(),
                  expected_presence=None, presence_basis="finding", opposing_concepts=(), expected_change=None,
                  links=()):
    """Check the cited record and separately enumerate contrary or contextual records."""
    if not _key(concept) or len(assertion_ids) > 12 or len(set(assertion_ids)) != len(assertion_ids):
        raise ValueError("Supply a concept and up to twelve distinct evidence references.")
    day, cutoff = _day(date), _day(as_of)
    if date_role is not None and date_role not in DATE_ROLES:
        raise ValueError("Choose a recorded date role.")
    if presence_basis not in {"finding", "record"} or (expected_presence is not None and type(expected_presence) is not bool):
        raise ValueError("Choose a recorded presence basis.")
    if len(opposing_concepts) > 6 or any(not _key(name) for name in opposing_concepts):
        raise ValueError("Supply at most six opposing concepts.")
    if expected_change is not None:
        if (expected_change not in {"increase", "decrease", "unchanged"}
                or any(value is not None for value in (day, expected_status, expected_presence, raw_value, raw_unit, operator))):
            raise ValueError("A change check compares two cited findings without an additional exact claim.")
    missing = []
    if not assertion_ids and expected_presence is not False:
        missing.append("approved_reference_required")
    if expected_status is None and raw_value is None and expected_presence is None:
        missing.append("specific_recorded_value_or_status_required")
    if (date_role is None) != (day is None) or (raw_value is not None and day is None):
        missing.append("exact_date_and_role_required")
    if raw_value is not None and raw_unit is None:
        missing.append("raw_unit_required_use_empty_for_unitless")

    related_terms = _terms(concept, aliases)
    competing = set().union(*(_terms(name, aliases) for name in competing_concepts))
    opposing = set().union(*(_terms(name, aliases) for name in opposing_concepts)) - related_terms
    scoped = {}
    excluded_by_as_of = 0
    for row in rows:
        scope = scope_evidence(row, as_of=cutoff)
        if scope["status"] in {"included", "undated", "date_conflict"}:
            scoped[row["assertion_id"]] = row, scope
        else:
            excluded_by_as_of += 1
    base = {
        "coverage": {"findings_examined": len(rows), "outside_as_of_scope": excluded_by_as_of,
                     "omitted_support": 0, "omitted_counterevidence": 0},
        "interpretation_scope": "verified_recorded_facts",
        "requested_date_role": date_role,
        "report_date_establishes_event_date": False,
        "independent_original_review": "not_performed_by_this_tool",
    }
    if expected_change is not None:
        return _audit_comparison(scoped, related_terms, assertion_ids, expected_change, date_role, base)

    reviewed_pairs = {
        frozenset((link.get("source_id"), link.get("related_source_id"))) for link in links
        if not link.get("provisional") and link.get("relation") in REVIEWED_REPORT_LINKS and cutoff is None
    }
    hits, contrary, citations = [], [], []
    context = defaultdict(list)
    eligible_targets = []
    for assertion_id in assertion_ids:
        if assertion_id not in scoped:
            citations.append({"check": "reference_unavailable_in_approved_scope"})
            continue
        row, when = scoped[assertion_id]
        status = "different_concept" if _key(row["concept"]) not in related_terms else (
            "claim_not_specific" if missing else _expected_result(row, date_role, day, expected_status,
                                                                  raw_value, raw_unit, operator,
                                                                  expected_presence, presence_basis)
        )
        citations.append({"reference": evidence_ref(row), "check": status})
        if status == "matches":
            hits.append(_typed(row, when))
            eligible_targets.append(row)
        elif status in CONTRARY_CHECKS:
            contrary.append({**_typed(row, when), "reason": status})

    requested_ids = set(assertion_ids)
    context_role = date_role
    context_day = day.isoformat() if day is not None else None
    if context_day is None:
        pivot = [primary_date(row) for row in eligible_targets]
        if pivot and all(item is not None and item == pivot[0] for item in pivot):
            first = pivot[0]
            if first["start_date"] == first["end_date"] and first["role"] in CLINICAL_ROLES:
                context_role, context_day = first["role"], first["start_date"]
    for row, when in scoped.values():
        target = _key(row["concept"])
        if row["assertion_id"] in requested_ids or target not in related_terms | competing | opposing:
            continue
        label = "other_context"
        if target not in related_terms:
            label = "competing_concept"
            if target in opposing and any(_explicit_related_opposition(prior, row, reviewed_pairs) for prior in eligible_targets):
                contrary.append({**_typed(row, when), "reason": "same_report_conflicting_statement"})
                continue
        else:
            if expected_presence is False and not missing and _expected_result(
                    row, date_role, day, expected_status, raw_value, raw_unit, operator, False, presence_basis,
            ) == "documented_record_contradicts_absence":
                contrary.append({**_typed(row, when), "reason": "documented_record_contradicts_absence"})
                continue
            interval = _single_interval(row, context_role)
            if context_day is not None:
                if interval and interval[1] < context_day:
                    label = "earlier_context"
                elif interval and interval[0] > context_day:
                    label = "later_context"
                elif interval != (context_day, context_day):
                    label = "date_or_precision_unresolved"
                else:
                    label = "same_day_context"
            if (label not in {"earlier_context", "later_context", "date_or_precision_unresolved"}
                    and any(_event_conflict(prior, row) for prior in eligible_targets)):
                contrary.append({**_typed(row, when), "reason": "conflict_within_linked_event"})
                continue
            if any(_opposed(prior, row) for prior in eligible_targets):
                label = f"{label}_different_status"
        context[label].append((row, when))

    if hits:
        status = "supported" if not contrary and all(citation["check"] == "matches" for citation in citations) else "partial"
    elif contrary and (expected_presence is False or all(citation["check"] in CONTRARY_CHECKS for citation in citations)):
        status = "contradicted"
    elif contrary:
        status = "partial"
    else:
        status = "unresolved"
    if expected_presence is False and not hits and not contrary and not missing:
        missing.append("approved_explicit_negative_required_to_support_absence")
    return {
        **base,
        **({"presence_check": {"basis": presence_basis, "date": day.isoformat() if day else None,
                              "scope": "approved_recorded_history_not_current_patient_status"}}
           if expected_presence is not None else {}),
        "status": status, "claim_limitations": missing, "citation_checks": citations,
        "support": hits[:MAX_COUNTERS], "counterevidence": contrary[:MAX_COUNTERS],
        "context": {key: {"count": len(values), "latest": _typed(*sorted(values, key=_sort_key)[-1])}
                    for key, values in sorted(context.items())},
        "coverage": {**base["coverage"], "omitted_support": max(0, len(hits) - MAX_COUNTERS),
                     "omitted_counterevidence": max(0, len(contrary) - MAX_COUNTERS)},
    }
