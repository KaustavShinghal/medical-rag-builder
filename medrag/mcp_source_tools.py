"""Coverage and source discovery within a revalidated MCP approval snapshot."""

from __future__ import annotations

from collections import defaultdict
import re

from .whole_history_overview import LINK_TYPES, evidence_ref, history_overview, primary_date


MAX_ITEMS = 40
_TERMS = re.compile(r"[^\W_]+")
_RELATION_PRIORITY = {
    "reviewed_source_link": 0,
    "shared_recorded_event_key": 1,
    "same_concept": 2,
    "same_source": 3,
    "provisional_source_link": 4,
}


def coverage(snapshot, *, focus=None, date_from=None, date_to=None, as_of=None):
    """Summarize date and topic coverage without returning record previews."""
    overview = history_overview(snapshot.rows, focus=focus, date_from=date_from, date_to=date_to, as_of=as_of)
    return {
        "window": overview["window"],
        "coverage": overview["coverage"],
        "years": overview["chronology"],
        "topics": [{"topic": item["topic"], "coverage": item["coverage"],
                    "clinical_events": item["clinical_events"]} for item in overview["topics"]],
        "interpretation": (
            "Counts describe approved findings examined. Inventory totals describe the archive as a whole. "
            "Missing or unreviewed evidence leaves the clinical outcome unknown."
        ),
    }


def _source_links(links, allowed):
    grouped = defaultdict(set)
    for link in links:
        left, right, relation = link.get("source_id"), link.get("related_source_id"), link.get("relation")
        if left in allowed and right in allowed and left != right and relation in LINK_TYPES:
            kind = "provisional_source_link" if link.get("provisional") else "reviewed_source_link"
            grouped[left].add((right, kind, relation))
            grouped[right].add((left, kind, relation))
    return grouped


def _evidence_item(row):
    return {"evidence": evidence_ref(row), "concept": row.get("concept"), "kind": row.get("kind"),
            "recorded_status": row.get("status"), "date": primary_date(row)}


def _check_limit(limit):
    if type(limit) is not int or not 1 <= limit <= MAX_ITEMS:
        raise ValueError("Supply a valid result limit.")


def _matches_concept(left, right):
    first, second = left.get("concept"), right.get("concept")
    return (isinstance(first, str) and isinstance(second, str) and bool(first.strip())
            and first.strip().casefold() == second.strip().casefold())


def related(snapshot, assertion_id, *, limit=12):
    """Find scoped connections without using a link as clinical proof."""
    _check_limit(limit)
    seed = next((row for row in snapshot.rows if row["assertion_id"] == assertion_id), None)
    if seed is None:
        raise LookupError("Evidence is unavailable in the approved scope.")
    allowed = {row["source_id"] for row in snapshot.rows}
    by_source = defaultdict(set)
    for other, basis, relation in _source_links(snapshot.links, allowed)[seed["source_id"]]:
        by_source[other].add((basis, relation))

    candidates = []
    for row in snapshot.rows:
        if row["assertion_id"] == assertion_id:
            continue
        links = set(by_source[row["source_id"]])
        if seed["source_id"] == row["source_id"]:
            links.add(("same_source", None))
        if seed.get("_event_key") and row.get("_event_key") == seed["_event_key"]:
            links.add(("shared_recorded_event_key", None))
        same_concept = _matches_concept(seed, row)
        if same_concept:
            links.add(("same_concept", None))
        if not links:
            continue
        ordered = sorted(links, key=lambda item: (_RELATION_PRIORITY[item[0]], item[1] or ""))
        item = {**_evidence_item(row), "connections": [{"basis": basis, "relation": relation}
                                                       for basis, relation in ordered]}
        candidates.append(((_RELATION_PRIORITY[ordered[0][0]], not same_concept, row["source_id"], row["assertion_id"]), item))

    candidates.sort(key=lambda entry: entry[0])
    return {
        "starting_evidence": evidence_ref(seed),
        "items": [item for _, item in candidates[:limit]],
        "coverage": {"matching_findings": len(candidates), "approved_sources_examined": len(allowed),
                     "reviewed_links_truncated": bool(snapshot.coverage.get("reviewed_links_truncated"))},
        "truncated": len(candidates) > limit,
        "interpretation": "Connections are leads for inspection. An association alone cannot establish an outcome or change.",
    }


def _tokens(value):
    return set(_TERMS.findall(value.casefold())) if isinstance(value, str) else set()


def source_leads(snapshot, query, *, limit=12):
    """Search approved text and group results by source. Never inspect the rest of the OCR reading."""
    _check_limit(limit)
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 400:
        raise ValueError("Supply a bounded source lookup phrase.")
    wanted = _tokens(query)
    if not wanted:
        raise ValueError("Supply a searchable source lookup phrase.")
    by_source = defaultdict(list)
    matched = {}
    for row in snapshot.rows:
        source_id = row["source_id"]
        by_source[source_id].append(row)
        literal = _tokens(row.get("excerpt"))
        context = row.get("_clinical_context") or {}
        typed = _tokens(row.get("concept"))
        for value in context.values():
            typed.update(_tokens(value))
        if not wanted <= literal | typed:
            continue
        basis = "approved_literal" if wanted <= literal else "approved_terms"
        prior = matched.get(source_id)
        if prior is None or (basis, row["assertion_id"]) < (prior[0], prior[1]["assertion_id"]):
            matched[source_id] = (basis, row)

    available = _source_links(snapshot.links, by_source)
    linked = {}
    for source_id, (_, matched_row) in sorted(matched.items()):
        for other, basis, relation in sorted(available[source_id]):
            if other not in matched and basis == "reviewed_source_link":
                linked.setdefault(other, (relation, matched_row))

    direct_items = [{"evidence": evidence_ref(row), "basis": basis, "status": "discovery_only"}
                    for _, (basis, row) in sorted(matched.items(), key=lambda item: (item[1][0], item[0]))]
    linked_items = [{"evidence": evidence_ref(min(by_source[source_id], key=lambda row: row["assertion_id"])),
                     "basis": "reviewed_source_link", "relation": relation,
                     "matched_evidence": evidence_ref(matched_row), "status": "discovery_only"}
                    for source_id, (relation, matched_row) in sorted(linked.items())]
    items = direct_items + linked_items
    return {
        "items": items[:limit],
        "coverage": {"approved_sources_examined": len(by_source), "direct_source_matches": len(direct_items),
                     "reviewed_link_source_leads": len(linked_items),
                     "reviewed_links_truncated": bool(snapshot.coverage.get("reviewed_links_truncated"))},
        "truncated": len(items) > limit,
        "discovery_scope": "approved_literals_and_typed_terms_only",
        "interpretation": (
            "Results are source leads. Inspect the approved citation before drawing a conclusion. "
            "Broader OCR is available to the trusted local operator."
        ),
    }
