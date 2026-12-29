"""Trace one approved follow-up without equating a similar report to closure."""

from collections import defaultdict
from datetime import date
import re

from .mcp_followups import _consistent_context, _item_with_timing, _later_disposition, _recorded_through, _trigger_type
from .whole_history_investigation import REVIEWED_REPORT_LINKS, _event_conflict, _explicit_related_opposition, _presence
from .whole_history_overview import _date_bound, _text_words, care_phase, scope_evidence


_SLEEP_STUDY = re.compile(r"\b(?:sleep stud(?:y|ies)|polysomnograph\w*|home sleep apn(?:o)?ea test)\b")
_DIAGNOSTIC_AHI = re.compile(r"\bdiagnostic (?:portion )?apn(?:o)?ea hypopn(?:o)?ea index\b")
_CANDIDATE_DAYS = 180
_MAX_GROUP_RECORDS = 5
_UNPLACED = {"undated", "date_conflict"}


def _when_key(scoped):
    when = scoped["date"]
    return (when["role"], when["start_date"], when["end_date"]) if when else None


def _row_order(entry):
    row, scoped = entry
    when = scoped["date"] or {}
    return when.get("start_date", ""), when.get("end_date", ""), row["assertion_id"]


def _same_reporting_event(anchor, anchor_scope, row, scoped):
    return (bool(anchor.get("_event_key")) and anchor["_event_key"] == row.get("_event_key")
            and _when_key(anchor_scope) is not None and _when_key(anchor_scope) == _when_key(scoped)
            and scoped["date"]["role"] != "historical")


def _record_group(entries, *, prioritize=()):
    priority = set(prioritize)
    ordered = sorted(entries, key=lambda entry: (entry[0]["assertion_id"] not in priority, _row_order(entry)))
    return {"evidence": [_item_with_timing(*entry) for entry in ordered[:_MAX_GROUP_RECORDS]],
            "evidence_count": len(ordered), "omitted_evidence": max(0, len(ordered) - _MAX_GROUP_RECORDS)}


def _plausible_later_evidence(anchor, scoped, row, later_scope):
    when = later_scope["date"]
    anchor_through = _recorded_through(anchor, scoped)
    if (scoped["status"] != "included" or not anchor_through or not when
            or when["role"] == "historical" or when["start_date"] <= anchor_through):
        return None
    gap = (date.fromisoformat(when["start_date"]) - date.fromisoformat(anchor_through)).days
    if gap > _CANDIDATE_DAYS or not _consistent_context(anchor, row):
        return None

    phase = care_phase(row)
    anchor_name = _text_words(anchor.get("concept") or "")
    name = _text_words(row.get("concept") or "")
    if anchor_name == name and phase in {"performed_procedure", "confirmed_exposure", "observed_outcome"}:
        return "later_record_with_same_concept"
    if (care_phase(anchor) == "planned_or_prescribed" and _SLEEP_STUDY.search(anchor_name)
            and (_SLEEP_STUDY.search(name) or _DIAGNOSTIC_AHI.search(name))
            and row.get("kind") in {"observation", "finding", "procedure"}
            and phase in {"recorded_finding", "observed_outcome", "performed_procedure"}
            and _presence(row, "record") is True):
        return "documented_sleep_study_result"
    return None


def _related_sources(links, anchor_source, visible_sources):
    reviewed_pairs, adjacent = set(), set()
    for link in links:
        left, right = link.get("source_id"), link.get("related_source_id")
        if link.get("provisional") or not left or not right or not {left, right} <= visible_sources:
            continue
        relation = link.get("relation")
        if relation in REVIEWED_REPORT_LINKS:
            reviewed_pairs.add(frozenset((left, right)))
        if relation == "followup_context" and anchor_source in (left, right):
            adjacent.add(right if left == anchor_source else left)
    return reviewed_pairs, adjacent


def trace_followup(snapshot, assertion_id, *, as_of=None, limit=12):
    """Return linked care stages and separately labelled plausible follow-up evidence."""
    if type(limit) is not int or not 1 <= limit <= 24:
        raise ValueError("Choose a follow-up result limit between 1 and 24.")
    cutoff = _date_bound(as_of)
    rows = [(row, scope_evidence(row, as_of=cutoff)) for row in snapshot.rows]
    entries = [entry for entry in rows if entry[1]["status"] == "included"
               or cutoff is None and entry[1]["status"] in _UNPLACED]
    try:
        anchor, scoped = next(entry for entry in entries if entry[0]["assertion_id"] == assertion_id)
    except StopIteration:
        raise LookupError("Follow-up evidence is outside the approved scope.") from None
    anchor_name = _text_words(anchor.get("concept") or "")
    episode_key = anchor.get("_episode_key")
    episode = [(row, timing) for row, timing in entries
               if episode_key and row.get("_episode_key") == episode_key
               and _text_words(row.get("concept") or "") == anchor_name]
    trigger_type = _trigger_type(anchor, care_phase(anchor))
    disposition, actions, outcomes, action_conflicts = _later_disposition(anchor, scoped, episode)
    established = {row["assertion_id"] for row, _ in (*actions, *outcomes, *action_conflicts)}

    report_rows, candidates, supporting = [(anchor, scoped)], defaultdict(list), []
    approved_sources = {row["source_id"] for row, _ in entries}
    # Relationship review dates are not available for historical cutoff queries.
    reviewed_pairs, adjacent = _related_sources(snapshot.links if cutoff is None else (),
                                                anchor["source_id"], approved_sources)
    for row, timing in entries:
        if row["assertion_id"] == assertion_id or timing["status"] != "included":
            continue
        if _same_reporting_event(anchor, scoped, row, timing):
            report_rows.append((row, timing))
        elif row["assertion_id"] not in established and (basis := _plausible_later_evidence(anchor, scoped, row, timing)):
            candidates[(basis, row["source_id"], _when_key(timing))].append((row, timing))
        elif row["source_id"] in adjacent:
            supporting.append((row, timing))

    reporting_pairs = reviewed_pairs | {frozenset((anchor["source_id"], row["source_id"])) for row, _ in report_rows[1:]}
    conflicts = [(row, timing) for row, timing in report_rows[1:]
                 if _event_conflict(anchor, row) or _explicit_related_opposition(anchor, row, reporting_pairs)]
    nearby = sorted(candidates.items(), key=lambda item: _row_order(item[1][0]))
    priority = [assertion_id, *(row["assertion_id"] for row, _ in conflicts)]
    return {
        "trigger": _item_with_timing(anchor, scoped),
        "trigger_type": trigger_type or "selected_record",
        "status": disposition,
        "completion_evidence": _record_group(actions),
        "outcome_evidence": _record_group(outcomes),
        "conflicting_action_evidence": _record_group(action_conflicts),
        "same_reporting_event": {**_record_group(report_rows, prioritize=priority), "conflict_count": len(conflicts),
                                  "conflicting_evidence": _record_group(conflicts)},
        "candidate_matches": [
            {"basis": basis, "relationship_status": "association_unverified", **_record_group(group)}
            for (basis, _, _), group in nearby[:limit]
        ],
        "reviewed_followup_context": _record_group(supporting),
        "coverage": {"approved_findings_examined": len(rows), "findings_within_scope": len(entries),
                     "candidate_groups": len(nearby), "omitted_candidate_groups": max(0, len(nearby) - limit),
                     "candidate_window_days": _CANDIDATE_DAYS, "as_of": cutoff},
        "limitations": ["A later diagnostic study may be documented while its link to a particular order remains unverified.",
                        "A completed investigation and an outcome after treatment are distinct events.",
                        "Open means a linked outcome was not established in the approved record scope."],
    }
