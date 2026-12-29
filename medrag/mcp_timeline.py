"""Paginated chronology over the local MCP's approved, revalidated snapshot."""

from __future__ import annotations

from collections import Counter

from .retrieval import _cursor_scope, _decode_cursor, _encode_cursor
from .whole_history_investigation import _key, _sort_key, _terms, _typed
from .whole_history_overview import _date_bound, scope_evidence, topic_for


_MEDICATION_KINDS = frozenset({"medication", "medication_use", "treatment", "adverse_reaction"})
_UNPLACED_STATES = frozenset({"undated", "date_conflict"})
_STOP_STATUSES = frozenset({"stopped", "discontinued", "ceased", "ended", "held"})


def _project(row, scoped, medications):
    item = _typed(row, scoped)
    item["date_status"] = scoped["status"]
    item["topic"] = topic_for(row)
    if row.get("_event_key"):
        item["event_group"] = row["_event_key"]
    if row.get("field_confidence") is not None:
        item["field_confidence"] = row["field_confidence"]
    if medications:
        status = _key(row["status"])
        if status in _STOP_STATUSES and row["kind"] != "adverse_reaction":
            item["phase"] = "documented_hold" if status == "held" else "documented_stop"
        elif status == "reported" and item["phase"] == "medication_context":
            item["phase"] = "reported_medication_mention"
    return item


def _page(rows, snapshot_id, *, medications, concepts, date_from, date_to, as_of, limit, cursor, aliases):
    if type(limit) is not int or not 1 <= limit <= 40:
        raise ValueError("Timeline page sizes must be between one and forty.")
    concepts = [] if concepts is None else concepts
    if (not isinstance(concepts, list) or len(concepts) > 8
            or any(not isinstance(term, str) or not 1 <= len(_key(term)) <= 256 for term in concepts)):
        raise ValueError("Provide up to eight nonempty concepts.")
    terms = {label for term in concepts for label in _terms(term, aliases)}
    date_from, date_to, as_of = map(_date_bound, (date_from, date_to, as_of))
    filters = {"date_from": date_from, "date_to": date_to, "as_of": as_of}
    scope_evidence({}, **filters)  # Validate the window even when no approved row matches.
    scope = _cursor_scope("mcp-timeline-v1", snapshot_id, medications, sorted(terms), date_from, date_to, as_of)
    marker = _decode_cursor(cursor, scope, (int,))

    selected, dates, examined, matched = [], Counter(), 0, 0
    include_unplaced = not any(filters.values())
    for row in rows:
        examined += 1
        if medications and row["kind"] not in _MEDICATION_KINDS:
            continue
        if terms and _key(row["concept"]) not in terms:
            continue
        matched += 1
        scoped = scope_evidence(row, **filters)
        status = scoped["status"]
        dates[scoped["date_basis"] if status == "included" else status] += 1
        if status == "included" or (include_unplaced and status in _UNPLACED_STATES):
            selected.append((row, scoped))

    offset = marker[0] if marker else 0
    if marker and not 0 < offset < len(selected):
        raise ValueError("Invalid cursor for this query.")
    selected.sort(key=_sort_key)
    items = [_project(row, scoped, medications) for row, scoped in selected[offset:offset + limit]]
    after = offset + len(items)
    result = {
        "items": items,
        "next_cursor": _encode_cursor(scope, (after,)) if after < len(selected) else None,
        "coverage": {"approved_findings_examined": examined, "matching_findings": matched,
                     "returned": len(items), "eligible_for_pagination": len(selected),
                     "excluded_by_date_filters": matched - len(selected), "by_date_status": dict(dates),
                     "count_basis": "approved_assertions", "archive_completeness_established": False},
    }
    if medications:
        result["current_medication_use_established"] = False
    return result


def timeline(rows, snapshot_id, *, concepts=None, date_from=None, date_to=None, as_of=None, limit=25, cursor=None,
             aliases=None):
    """List approved assertions chronologically, with separate clinical and report dates."""
    return _page(rows, snapshot_id, medications=False, concepts=concepts, date_from=date_from, date_to=date_to,
                 as_of=as_of, limit=limit, cursor=cursor, aliases=aliases)


def medication_history(rows, snapshot_id, *, concepts=None, date_from=None, date_to=None, as_of=None, limit=25,
                       cursor=None, aliases=None):
    """List distinct recorded medication phases without inferring treatment adherence."""
    return _page(rows, snapshot_id, medications=True, concepts=concepts, date_from=date_from, date_to=date_to,
                 as_of=as_of, limit=limit, cursor=cursor, aliases=aliases)
