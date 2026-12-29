"""Side-by-side approved imaging assertions without assuming a shared lesion."""

from collections import defaultdict
from itertools import islice, product
import re

from .scoped_evidence import MAX_APPROVED_EXCERPT_CHARS
from .whole_history_investigation import NEGATIVE_STATUSES, NORMAL_LABELS, _explicit_related_opposition, _presence, _status
from .whole_history_overview import _text_words, care_phase, evidence_ref, scope_evidence


_REPORT_LINKS = {"reviewed_continuation", "duplicate_representation"}
_MAX_FINDINGS, _MAX_POSITIONS, _MAX_COMPARISONS = 16, 8, 4
_MAX_REPORT_DATES = 4
_CONTEXT_FIELDS = ("site", "laterality", "modality", "method", "device")
_SIDES = re.compile(r"\b(?:left|right|bilateral|both sides)\b")
_RENAL_DRAINAGE = re.compile(r"\b(?:pelvicalyceal|hydro(?:uretero)?nephrosis|back ?pressure|renal collecting system)\b")
_STONE = re.compile(r"\b(?:calculus|calculi|stones?)\b")
_UNCERTAIN_LOCATION = re.compile(r"\b(?:possible|suspected|questionable|cannot exclude|query)\b")
_URINARY_SITES = {
    "lower pole": re.compile(r"\blower pole\b"),
    "upper pole": re.compile(r"\bupper pole\b"),
    "middle pole": re.compile(r"\b(?:mid|middle) pole\b"),
    "renal pelvis": re.compile(r"\b(?:renal pelvis|pelvis of (?:the )?(?:left |right )?kidney)\b"),
    "upper ureter": re.compile(r"\b(?:upper|proximal) (?:left |right )?ureter(?:ic|al)?\b"),
    "middle ureter": re.compile(r"\b(?:mid|middle) (?:left |right )?ureter(?:ic|al)?\b"),
    "lower ureter": re.compile(r"\b(?:lower|distal) (?:left |right )?ureter(?:ic|al)?\b"),
}


def _groups(snapshot):
    findings, links = defaultdict(list), defaultdict(set)
    for row in snapshot.rows:
        findings[row["source_id"]].append(row)
    for link in snapshot.links:
        first, second, relation = link.get("source_id"), link.get("related_source_id"), link.get("relation")
        if (first in findings and second in findings and first != second
                and relation in _REPORT_LINKS and not link.get("provisional")):
            links[first].add((second, relation))
            links[second].add((first, relation))
    return findings, links


def _report_positions(start, linked):
    positions = {start: "requested"}
    pending = [start]
    for source in pending:
        for other, relation in sorted(linked[source]):
            if other in positions:
                continue
            if len(positions) >= _MAX_POSITIONS:
                return positions, True
            positions[other] = relation
            pending.append(other)
    return positions, False


def _locations(row):
    recorded = row.get("_clinical_context") or {}
    context = {field: recorded[field] for field in _CONTEXT_FIELDS if recorded.get(field)}
    concept = _text_words(row.get("concept") or "")
    excerpt = _text_words(row.get("excerpt") or "")
    if not context.get("laterality"):
        terms = _SIDES.findall(concept) or _SIDES.findall(excerpt)
        sides = {"bilateral" if side == "both sides" else side for side in terms}
        if len(sides) == 1:
            context["laterality"] = sides.pop()
            context["laterality_basis"] = "approved_wording"
    if not context.get("site") and _STONE.search(concept) and re.search(r"\b(?:renal|kidney|ureter\w*|calyx)\b", concept):
        sites = _site_terms(concept)
        if len(sites) == 1 and sites <= _site_terms(excerpt):
            context["site"] = next(iter(sites))
            context["site_basis"] = "approved_wording"
    return context


def _site_terms(text):
    return {site for site, pattern in _URINARY_SITES.items() if pattern.search(text)}


def _possible_conflicts(rows, approved_pairs):
    negative, positive = defaultdict(list), defaultdict(list)
    for row in rows:
        concept = _text_words(row.get("concept") or "")
        target = ("group", "renal_drainage") if _RENAL_DRAINAGE.search(concept) else ("concept", concept)
        if concept and _status(row) in NORMAL_LABELS | NEGATIVE_STATUSES:
            negative[target].append(row)
        elif concept and _presence(row, "finding") is True:
            positive[target].append(row)
    for target in sorted(negative.keys() & positive.keys()):
        for first, second in product(negative[target], positive[target]):
            a, b = (_text_words(_locations(row).get("laterality", "")) for row in (first, second))
            if {a, b} != {"left", "right"} and _explicit_related_opposition(first, second, approved_pairs):
                yield {"first": evidence_ref(first), "second": evidence_ref(second),
                       "status": "contrasting_statements_for_review"}


def _bounded_comparisons(items):
    shown = list(islice(items, _MAX_COMPARISONS + 1))
    return shown[:_MAX_COMPARISONS], len(shown) > _MAX_COMPARISONS


def _item(row, context):
    timing = scope_evidence(row)
    excerpt = row.get("excerpt") or ""
    report_dates = [date for date in row.get("dates") or [] if date.get("role") == "report"]
    # An exact excerpt remains available through its evidence reference when the preview is shortened.
    preview = excerpt.encode("utf-8")[:MAX_APPROVED_EXCERPT_CHARS].decode("utf-8", errors="ignore")
    return {
        "evidence": evidence_ref(row), "concept": row.get("concept"), "kind": row.get("kind"),
        "recorded_status": row.get("status"), "phase": care_phase(row),
        "date": timing["date"], "date_basis": timing["date_basis"],
        "report_dates": report_dates[:_MAX_REPORT_DATES], "report_dates_truncated": len(report_dates) > _MAX_REPORT_DATES,
        "recorded_context": context, "approved_excerpt": preview, "excerpt_truncated": preview != excerpt,
        "raw_value": row.get("raw_value"), "raw_unit": row.get("raw_unit"), "operator": row.get("operator"),
    }


def _report(start, positions, truncated, rows, links, limit):
    approved_pairs = {frozenset((source, other)) for source in positions for other, _ in links[source]
                      if other in positions}
    conflicts, conflict_overflow = _bounded_comparisons(_possible_conflicts(rows, approved_pairs))
    conflicting_ids = {ref["assertion_id"] for pair in conflicts
                       for ref in (pair["first"], pair["second"])}
    ranked = sorted(rows, key=lambda row: (
        row["assertion_id"] not in conflicting_ids, row["source_id"] != start,
        row.get("page_number") or 0, row["source_id"], row["assertion_id"],
    ))
    return {
        "requested_source_id": start,
        "source_positions": [{"source_id": source, "relationship": relation} for source, relation in positions.items()],
        "findings": [_item(row, _locations(row)) for row in ranked[:limit]],
        "potential_conflicts": conflicts, "total_findings": len(rows),
        "omitted_findings": max(0, len(rows) - limit), "potential_conflicts_truncated": conflict_overflow,
        "source_positions_truncated": truncated,
    }


def _distinct_stone_sites(first_rows, second_rows):
    def scoped(rows):
        for row in rows:
            if not _STONE.search(_text_words(row.get("concept") or "")) or _presence(row, "finding") is not True:
                continue
            excerpt = row.get("excerpt") or ""
            if "?" in excerpt or _UNCERTAIN_LOCATION.search(_text_words(excerpt)):
                continue
            context = _locations(row)
            site = _site_terms(_text_words(context.get("site", "")))
            if len(site) == 1:
                yield row, context, next(iter(site))

    for first_entry, second_entry in product(scoped(first_rows), scoped(second_rows)):
        first, first_context, first_site = first_entry
        second, second_context, second_site = second_entry
        if first_site != second_site:
            yield {"first": {"evidence": evidence_ref(first), "recorded_context": first_context},
                   "second": {"evidence": evidence_ref(second), "recorded_context": second_context},
                   "status": "different_recorded_sites_for_urinary_stone_findings"}


def compare_imaging_reports(snapshot, first_source_id, second_source_id, *, limit=12):
    """Compare two approved source positions with original-backed report continuations."""
    if type(limit) is not int or not 1 <= limit <= _MAX_FINDINGS:
        raise ValueError("Provide a valid per-report result limit.")
    approved, links = _groups(snapshot)
    if first_source_id not in approved or second_source_id not in approved:
        raise LookupError("Evidence is unavailable in the approved scope.")
    sources = (first_source_id, second_source_id)
    positions = [_report_positions(source, links) for source in sources]
    rows = [sorted((row for source in group for row in approved[source]), key=lambda row: row["assertion_id"])
            for group, _ in positions]
    reports = [_report(source, group, truncated, selected, links, limit)
               for source, (group, truncated), selected in zip(sources, positions, rows)]
    shared_report_positions = bool(positions[0][0].keys() & positions[1][0].keys())
    links_truncated = bool(snapshot.coverage.get("reviewed_links_truncated"))
    site_differences, sites_truncated = ([], False) if shared_report_positions else _bounded_comparisons(
        _distinct_stone_sites(*rows))
    return {
        "reports": reports,
        "comparison": {"shared_reviewed_report_positions": shared_report_positions,
                       "same_lesion_established": False, "growth_established": False,
                       "different_recorded_sites": site_differences, "different_recorded_sites_truncated": sites_truncated},
        "coverage": {"approved_source_positions_examined": len(approved),
                     "reviewed_links_truncated": links_truncated},
        "truncated": links_truncated or any(report["omitted_findings"] or report["source_positions_truncated"]
                         or report["potential_conflicts_truncated"] for report in reports) or sites_truncated,
        "limitations": ["Report-only dates describe when the report was issued.",
                        "Review the original wording before resolving a potential conflict.",
                        "A side-by-side comparison does not establish lesion identity, growth, or later resolution."],
    }
