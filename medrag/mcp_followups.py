"""Show documented follow-up threads from the approved medical snapshot."""

from collections import Counter, defaultdict
import re

from .whole_history_overview import _date_bound, _focused, _item, _text_words, care_phase, scope_evidence, topic_for


_SIGNIFICANT = {"abnormal", "concerning", "critical", "suspicious", "urgent", "clinically significant"}
_CARE_KINDS = {"medication", "medication use", "treatment"}
_ACTION_PHASES = {"performed_procedure", "confirmed_exposure"}
_NO_ACTION = {"cancelled", "not performed", "not taken", "not administered", "declined"}
_UNRESOLVED_OUTCOMES = {"improved", "worsened", "unchanged", "persistent", "not resolved"}
_LATER_OUTCOMES = _UNRESOLVED_OUTCOMES | {"resolved", "follow up finding", "follow up result"}
_CLINICAL_ROLES = {"event", "specimen", "consultation", "result", "start", "stop"}
_UNPLACED = {"undated", "date_conflict"}
_MAX_CONTEXT = 3
_OBSTRUCTIVE_FINDING = re.compile(
    r"\b(?:hydro(?:uretero)?nephrosis|(?:urinary|ureter\w*|renal) obstruction|"
    r"(?:ureter\w*|urinary)(?: \w+){0,8} with (?:mild |moderate |severe )?(?:back pressure|backpressure))\b"
)
_UNCERTAIN_WORDING = re.compile(
    r"\b(?:no|without|not|negative|non|excluded|exclude|possible|possibly|suspect\w*|"
    r"rule out|risk|history|historical|resolved)\b"
)


def _trigger_type(row, phase):
    kind, status = _text_words(row.get("kind") or ""), _text_words(row.get("status") or "")
    if status in _NO_ACTION | _LATER_OUTCOMES | {"not indicated", "rejected", "negated", "ruled out", "completed"}:
        return None
    if phase == "planned_or_prescribed":
        return "recommendation" if kind not in _CARE_KINDS else None
    if phase in {"recorded_finding", "diagnosis"} and kind in {"finding", "diagnosis", "observation", "lab result"}:
        if status in _SIGNIFICANT:
            return "explicit_concern"
        if status in {"documented", "confirmed", "present", "reported"} and kind != "lab result":
            concept = _text_words(row.get("concept") or "")
            # Use only the approved literal segment. Uncertain or negative wording
            # leaves a row discoverable through the general evidence tools.
            excerpt = row.get("excerpt") or ""
            wording = f"{concept} {_text_words(excerpt)}"
            if "?" not in excerpt and _OBSTRUCTIVE_FINDING.search(wording) and not _UNCERTAIN_WORDING.search(wording):
                return "documented_urinary_obstruction"
    return None


def _item_with_timing(row, scoped):
    return {**_item(row, scoped["date"], care_phase(row)), "date_basis": scoped["date_basis"]}


def _timing_key(entry):
    when = entry[1]["date"] or {}
    return when.get("end_date", ""), entry[0]["assertion_id"]


def _recorded_through(row, scoped):
    dates = [entry["end_date"] for entry in row.get("dates", ()) if entry.get("role") == "report"
             and entry.get("end_date")]
    if scoped["date"]:
        dates.append(scoped["date"]["end_date"])
    return max(dates, default=None)


def _consistent_context(anchor, later):
    first, second = (row.get("_clinical_context") or {} for row in (anchor, later))
    if any(_text_words(first.get(field) or "") != _text_words(second.get(field) or "")
           for field in ("site", "laterality")):
        return False
    return all(not first.get(field) or not second.get(field)
               or _text_words(first[field]) == _text_words(second[field])
               for field in ("modality", "method", "device", "specimen"))


def _later_disposition(anchor, when, episode):
    recorded_through = _recorded_through(anchor, when) if when["status"] == "included" else None
    if not recorded_through:
        return "open_in_reviewed_history", [], [], []

    actions, outcomes, action_denials = [], [], defaultdict(list)
    for row, scoped in episode:
        interval = scoped["date"] or {}
        if (scoped["status"] != "included" or interval.get("role") not in _CLINICAL_ROLES
                or interval.get("precision") != "day" or interval["start_date"] <= recorded_through
                or not _consistent_context(anchor, row)):
            continue
        phase, status = care_phase(row), _text_words(row.get("status") or "")
        if phase in _ACTION_PHASES:
            actions.append((row, scoped))
        if status in _NO_ACTION:
            action_denials[interval["start_date"]].append((row, scoped))
        if status in _LATER_OUTCOMES and phase not in {
            "planned_or_prescribed", "reported_exposure", "medication_context", "recorded_procedure",
        }:
            outcomes.append((row, scoped))

    unopposed, action_conflicts = [], {}
    for entry in actions:
        row, scoped = entry
        denials = action_denials.get(scoped["date"]["start_date"])
        if denials:
            action_conflicts[row["assertion_id"]] = entry
            action_conflicts.update((candidate["assertion_id"], (candidate, timing)) for candidate, timing in denials)
        else:
            unopposed.append(entry)
    latest_outcomes = []
    if outcomes:
        latest_day = max(scoped["date"]["start_date"] for _, scoped in outcomes)
        latest_outcomes = [(row, scoped) for row, scoped in outcomes if scoped["date"]["start_date"] == latest_day]
        states = {_text_words(row["status"]) for row, _ in latest_outcomes}
        if ("resolved" in states and states & _UNRESOLVED_OUTCOMES) or {"worsened", "improved"} <= states:
            disposition = "conflicting_later_outcomes"
        elif "resolved" in states:
            disposition = "resolution_documented"
        else:
            disposition = "later_outcome_documented"
    else:
        if action_conflicts:
            disposition = "conflicting_later_action"
        else:
            disposition = "action_documented_outcome_unknown" if unopposed else "open_in_reviewed_history"
    return (disposition, sorted(unopposed, key=_timing_key, reverse=True), sorted(latest_outcomes, key=_timing_key),
            sorted(action_conflicts.values(), key=_timing_key, reverse=True))


def _review_context(links, approved_sources):
    context = defaultdict(set)
    for link in links:
        left, right = link.get("source_id"), link.get("related_source_id")
        if (link.get("relation") == "followup_context" and not link.get("provisional", False)
                and left in approved_sources and right in approved_sources and left != right):
            context[left].add(right)
            context[right].add(left)
    return context


def _related_context(anchor, context, by_source):
    topic = topic_for(anchor)
    candidates = []
    for source in context[anchor["source_id"]]:
        matching = [entry for entry in by_source[source] if topic_for(entry[0]) == topic]
        if matching:
            candidates.append(max(matching, key=_timing_key))
    ordered = sorted(candidates, key=_timing_key, reverse=True)
    return [_item_with_timing(row, scoped) for row, scoped in ordered[:_MAX_CONTEXT]], len(ordered)


def followups(rows, links, *, concepts=None, as_of=None, limit=20, include_resolved=False):
    """List approved recommendations and explicit concerns with source-linked later evidence."""
    cutoff = _date_bound(as_of)
    terms = {_text_words(concept) for concept in concepts or ()}
    if "" in terms:
        raise ValueError("Follow-up concepts must contain words.")
    if type(limit) is not int or not 1 <= limit <= 40:
        raise ValueError("Follow-up limit must be between 1 and 40.")

    entries, episodes, by_source = [], defaultdict(list), defaultdict(list)
    states = Counter()
    for row in rows:
        scoped = scope_evidence(row, as_of=cutoff)
        states[scoped["status"]] += 1
        if scoped["status"] == "included" or cutoff is None and scoped["status"] in _UNPLACED:
            entries.append((row, scoped))
            by_source[row["source_id"]].append((row, scoped))
            if row.get("_episode_key"):
                episodes[(row["_episode_key"], _text_words(row.get("concept") or ""))].append((row, scoped))

    # The date a source relationship was reviewed is outside the historical cutoff contract.
    context = _review_context(links if cutoff is None else (), by_source)
    matches = []
    for row, scoped in entries:
        trigger_type = _trigger_type(row, care_phase(row))
        topic = "renal_urinary" if trigger_type == "documented_urinary_obstruction" else topic_for(row)
        if trigger_type is None or terms and not any(_focused(row, topic, term) for term in terms):
            continue
        key = (row.get("_episode_key"), _text_words(row.get("concept") or ""))
        disposition, actions, outcomes, action_conflicts = _later_disposition(row, scoped, episodes.get(key, ()))
        matches.append(((row, scoped), trigger_type, topic, disposition, actions, outcomes, action_conflicts))

    matches.sort(key=lambda match: _timing_key(match[0]), reverse=True)
    dispositions = Counter(match[3] for match in matches)
    visible = [match for match in matches if include_resolved or match[3] != "resolution_documented"]
    items = []
    for (row, scoped), trigger_type, topic, disposition, actions, outcomes, action_conflicts in visible[:limit]:
        related, related_count = _related_context(row, context, by_source)
        items.append({
            "trigger": _item_with_timing(row, scoped), "topic": topic,
            "trigger_type": trigger_type,
            "status": disposition, "last_documented_action": _item_with_timing(*actions[0]) if actions else None,
            "latest_documented_outcomes": [_item_with_timing(*entry) for entry in outcomes[:_MAX_CONTEXT]],
            "omitted_latest_outcomes": max(0, len(outcomes) - _MAX_CONTEXT),
            "conflicting_action_records": [_item_with_timing(*entry) for entry in action_conflicts[:_MAX_CONTEXT]],
            "omitted_conflicting_action_records": max(0, len(action_conflicts) - _MAX_CONTEXT),
            "related_evidence_for_review": related, "omitted_related_evidence": related_count - len(related),
        })
    return {"items": items, "coverage": {"approved_findings_examined": sum(states.values()),
            "findings_by_scope": dict(states), "matching_triggers": len(matches),
            "triggers_by_status": dict(dispositions), "matching_requested_statuses": len(visible),
            "omitted_matching_triggers": len(visible) - len(items), "as_of": cutoff,
            "result_scope": "approved_records_only"}, "truncated": len(visible) > len(items),
            "limitations": ["Open means a qualifying outcome was not established in the reviewed records.",
                            "Different triggers may document the same episode.",
                            "Reviewed source relationships supply context only.",
                            "Historical resolution does not establish present status."]}
