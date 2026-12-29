"""Pair clinically reviewed measurements by documented collection evidence."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
import re

from .local_mcp_evidence import _safe_text
from .whole_history_investigation import _key, _terms
from .whole_history_overview import _date_bound, _role_date, care_phase, evidence_ref, scope_evidence


_ACCESSION_FIELDS = {"accession", "printed_lab_accession", "printed_report_id", "printed_lab_id"}
_COLLECTION_FIELDS = {"printed_collection_date", "printed_sample_date", "printed_specimen_timestamp",
                      "printed_specimen_time", "source_specimen_timestamp", "specimen_date_header", "specimen_date"}
_INTERVAL_FIELDS = {"printed_reference_interval", "reference_interval", "reference_range"}
_MEASUREMENT_KINDS = {"lab_result", "measurement", "observation"}
_UNMEASURED = {"pending", "cancelled", "not performed", "unavailable", "unknown", "suspected"}
_MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_CLOCK = re.compile(
    r"(?<![\w/])(?:(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<day>\d{1,2})[/.-](?P<month>\d{1,2}|[a-z]{3})[/.-](?P<year>\d{4}|\d{2}))"
    r"[ T]+(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::(?P<second>\d{2}))?"
    r"(?:\s*(?P<meridiem>am|pm))?(?![\w:+-])", re.IGNORECASE,
)
_ACCESSION_PREFIX = re.compile(r"^(?:lab(?:oratory)?|report|accession)(?:\s+(?:no\.?|number|id))?\s*[:#=]\s*",
                               re.IGNORECASE)
_BINDING_ORDER = ("explicit_specimen_scope", "same_original_report_and_clock",
                  "same_issuer_accession_and_clock", "same_original_reviewed_clock")


def _tag(*parts):
    return sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _field_text(field):
    if not isinstance(field, dict) or not _safe_text(field.get("name"), 80):
        return None
    excerpt, anchor = field.get("excerpt"), field.get("anchor") or {}
    if not isinstance(anchor, dict) or not _safe_text(excerpt, 240):
        return None
    start, end = anchor.get("char_start"), anchor.get("char_end")
    if type(start) is not int or type(end) is not int or start < 0 or end - start != len(excerpt):
        return None
    value = field.get("raw_value") or excerpt
    return value.strip() if isinstance(value, str) and value in excerpt else None


def _collection_clock(literal, day):
    matches = list(_CLOCK.finditer(literal))
    if len(matches) != 1:
        return None
    match = matches[0]
    if re.match(r"\s*(?:[+-]\d{2}:?\d{2}|(?:utc|gmt|z)\b)", literal[match.end():], re.IGNORECASE):
        return None
    parts = match.groupdict()
    try:
        if parts["iso"]:
            recorded = date.fromisoformat(parts["iso"])
        else:
            year, month = parts["year"], parts["month"].casefold()
            # Compare the printed two-digit year with the already reviewed calendar day.
            full_year = int(year) if len(year) == 4 else int(day[:2] + year)
            recorded = date(full_year, int(month) if month.isdigit() else _MONTHS[month], int(parts["day"]))
    except (ValueError, KeyError):
        return None
    hour, minute, second = int(parts["hour"]), int(parts["minute"]), int(parts["second"] or 0)
    meridiem = parts["meridiem"]
    if meridiem:
        if not 1 <= hour <= 12:
            return None
        hour = (hour % 12) + (12 if meridiem.casefold() == "pm" else 0)
    if recorded.isoformat() != day or not (hour < 24 and minute < 60 and second < 60):
        return None
    return f"{day}T{hour:02}:{minute:02}:{second:02}"


def _approved_interval(details, fields, literal):
    approved = literal.get("excerpt") or ""
    bounds = literal.get("anchor") or {}
    base, end = bounds.get("char_start"), bounds.get("char_end")
    intervals = set()
    if type(base) is int and type(end) is int:
        for field, value in fields:
            if field["name"] not in _INTERVAL_FIELDS or not _safe_text(value, 120):
                continue
            start, stop = field["anchor"]["char_start"], field["anchor"]["char_end"]
            if base <= start < stop <= end and approved[start - base:stop - base] == field["excerpt"]:
                intervals.add(value)
    for name in ("raw_reference_interval", "reference_interval_raw"):
        value = _safe_text(details.get(name), 120)
        if value and re.search(r"\d\s*(?:[-–—]|to)\s*\d|[<>≤≥]\s*\d", value, re.IGNORECASE):
            if re.search(rf"(?<![\w.]){re.escape(value)}(?![\w.])", approved):
                intervals.add(value)
    return next(iter(intervals)) if len(intervals) == 1 else None


def _accession(value):
    identifier = _ACCESSION_PREFIX.sub("", value)
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./~_-]{3,79}", identifier) and any(c.isdigit() for c in identifier):
        return identifier.casefold()
    return None


def project_pairing_fields(raw_row, approved_literal):
    """Project non-disclosable collection witnesses and approved range text."""
    details = raw_row.get("details") or {}
    if not isinstance(details, dict):
        return {}
    candidates = details.get("fields")
    candidates = candidates if isinstance(candidates, list) else []
    fields = [(field, value) for field in candidates if (value := _field_text(field))]
    projected = {}
    interval = _approved_interval(details, fields, approved_literal)
    if interval is not None:
        projected["_paired_reference_interval"] = interval

    dates = raw_row.get("dates") or []
    specimen, conflict = _role_date(dates, "specimen")
    if conflict or not specimen or specimen["precision"] != "day" or any(d.get("role") == "historical" for d in dates):
        return projected
    day = specimen["start_date"]
    clocks = {_collection_clock(value, day) for field, value in fields if field["name"] in _COLLECTION_FIELDS}
    source_hash = raw_row.get("sha256")
    verified_original = isinstance(source_hash, str) and re.fullmatch(r"[a-f0-9]{64}", source_hash)
    # A dedicated original review can record the literal draw header as a dated
    # witness rather than as a separate per-field anchor.
    if (not clocks and verified_original and details.get("original_reopened") is True
            and details.get("original_sha256") == source_hash and details.get("specimen_scope_id")):
        clocks = {_collection_clock(value, day) for d in dates if d.get("role") == "specimen"
                  and (value := _safe_text(d.get("raw_date"), 120))}
    if len(clocks) != 1 or None in clocks:
        return projected
    clock = next(iter(clocks))
    accessions = {identifier for field, value in fields if field["name"] in _ACCESSION_FIELDS
                  and (identifier := _accession(value))}
    if len(accessions) > 1:
        return projected
    bindings = {}
    if verified_original:
        bindings["same_original_reviewed_clock"] = _tag(source_hash, clock)
    if len(accessions) == 1:
        accession = next(iter(accessions))
        bindings["accession_marker"] = _tag(accession)
        if verified_original:
            bindings["same_original_report_and_clock"] = _tag(source_hash, accession, clock)
        if issuer := _safe_text(details.get("issuer"), 120):
            bindings["same_issuer_accession_and_clock"] = _tag(" ".join(issuer.casefold().split()), accession, clock)
    if bindings:
        projected["_collection_bindings"] = bindings
    return projected


def _measurement(row, requested, when):
    result = {"concept": row["concept"], "requested_concept": requested, "date": when,
              "raw_value": row.get("raw_value"), "raw_unit": row.get("raw_unit"),
              "operator": row.get("operator"), "recorded_status": row.get("status"), "evidence": evidence_ref(row)}
    if row.get("_paired_reference_interval") is not None:
        result["reference_interval"] = row["_paired_reference_interval"]
    return result


def _identity_conflict(group, basis):
    scopes = {row["_specimen_scope"] for row, _, _ in group if row.get("_specimen_scope")}
    accessions = {row["_collection_bindings"]["accession_marker"] for row, _, _ in group
                  if (row.get("_collection_bindings") or {}).get("accession_marker")}
    if len(scopes) > 1 or len(accessions) > 1:
        return "conflicting_collection_identifiers"
    if basis == "same_original_reviewed_clock" and not scopes:
        return "clock_time_without_verified_collection_binding"
    return None


def _same_value(group):
    # Do not collapse discordant comparators, units, values or printed ranges.
    fields = ("raw_value", "raw_unit", "operator", "_paired_reference_interval")
    return len({tuple(item[0].get(field) for field in fields) for item in group}) == 1


def get_paired_measurements(snapshot, concepts, *, date_from=None, date_to=None, as_of=None, limit=12, aliases=None):
    """Group approved observations by verified, date-qualified collection identity."""
    if type(limit) is not int or not 1 <= limit <= 24:
        raise ValueError("A paired measurement result must contain 1 to 24 entries.")
    if not isinstance(concepts, list) or not 2 <= len(concepts) <= 4 or any(
            not isinstance(term, str) or not _key(term) or len(term) > 256 for term in concepts):
        raise ValueError("Supply two to four distinct measurement names.")
    names = {}
    for term in concepts:
        labels = _terms(term, aliases)
        if names.keys() & labels:
            raise ValueError("Measurement names must refer to distinct concepts.")
        names.update({label: term for label in labels})
    start, end, cutoff = map(_date_bound, (date_from, date_to, as_of))
    scope_evidence({}, date_from=start, date_to=end, as_of=cutoff)

    grouped = defaultdict(list)
    unmatched, historical, omissions, candidates = [], [], defaultdict(int), {}
    examined = 0
    for row in snapshot.rows:
        term = names.get(_key(row.get("concept")))
        if term is None or _key(row.get("kind")) not in _MEASUREMENT_KINDS:
            continue
        examined += 1
        frame = scope_evidence(row, as_of=cutoff)
        if frame["status"] not in {"included", "undated", "date_conflict"}:
            omissions[frame["status"]] += 1
            continue
        when = frame["date"]
        if any(item.get("role") == "historical" for item in row.get("dates") or []):
            if when and ((start and when["end_date"] < start) or (end and when["start_date"] > end)):
                omissions["outside_historical_window"] += 1
                continue
            historical.append(_measurement(row, term, when) | {"reason": "historical_comparison_column"})
            continue
        specimen, conflict = _role_date(row.get("dates") or [], "specimen")
        if conflict or not specimen or specimen["precision"] != "day":
            unmatched.append(_measurement(row, term, when) | {"reason": "collection_day_unavailable_or_conflicting"})
            continue
        day = specimen["start_date"]
        if start and day < start or end and day > end:
            omissions["outside_collection_window"] += 1
            continue
        if (_key(row.get("status")) in _UNMEASURED or not row.get("raw_value")
                or care_phase(row) in {"explicit_absence", "planned_or_prescribed"}):
            unmatched.append(_measurement(row, term, specimen) | {"reason": "measurement_unestablished"})
            continue
        bindings = row.get("_collection_bindings") or {}
        entry = (row, term, specimen)
        candidates[row["assertion_id"]] = entry
        if row.get("_specimen_scope"):
            grouped[(_BINDING_ORDER[0], day, row["_specimen_scope"])].append(entry)
        for basis in _BINDING_ORDER[1:]:
            if bindings.get(basis):
                grouped[(basis, day, bindings[basis])].append(entry)

    pairs, paired, conflicts = [], set(), {}
    for (basis, day, _), group in sorted(grouped.items(), key=lambda item: (_BINDING_ORDER.index(item[0][0]), item[0][1:])):
        if any(row["assertion_id"] in paired for row, _, _ in group):
            continue
        by_term = defaultdict(list)
        for entry in group:
            by_term[entry[1]].append(entry)
        if len(by_term) < len(concepts):
            continue
        reason = _identity_conflict(group, basis)
        if reason is None and any(not _same_value(values) for values in by_term.values()):
            reason = "conflicting_values_in_collection"
        if reason is not None:
            for row, _, _ in group:
                conflicts.setdefault(row["assertion_id"], reason)
            continue
        if any(row["assertion_id"] in conflicts for row, _, _ in group):
            continue
        measurements = []
        for term in concepts:
            values = sorted(by_term[term], key=lambda item: item[0]["assertion_id"])
            item = _measurement(*values[0])
            item["equivalent_representations"] = [evidence_ref(row) for row, _, _ in values[1:3]]
            item["additional_representation_count"] = len(values) - 1
            measurements.append(item)
        paired.update(row["assertion_id"] for row, _, _ in group)
        pairs.append({"specimen_date": day, "collection_binding": basis, "measurements": measurements})

    for key, entry in candidates.items():
        if key not in paired:
            row = entry[0]
            has_binding = row.get("_specimen_scope") or row.get("_collection_bindings")
            reason = conflicts.get(key, "no_matching_measurement_in_verified_collection" if has_binding
                                   else "collection_identity_unverified")
            unmatched.append(_measurement(*entry) | {"reason": reason})
    pairs.sort(key=lambda item: item["specimen_date"], reverse=True)
    for entries in (unmatched, historical):
        entries.sort(key=lambda item: ((item["date"] or {}).get("start_date", ""), item["requested_concept"],
                                       item["evidence"]["assertion_id"]), reverse=True)
    return {
        "concepts": concepts, "pairs": pairs[:limit], "unmatched": unmatched[:limit],
        "historical_comparisons": historical[:limit],
        "coverage": {"approved_assertions_examined": len(snapshot.rows), "matching_measurements_examined": examined,
                     "pairs_found": len(pairs), "unmatched_found": len(unmatched),
                     "historical_comparisons_found": len(historical), "outside_scope": dict(omissions),
                     "pairs_truncated": len(pairs) > limit, "unmatched_truncated": len(unmatched) > limit,
                     "historical_comparisons_truncated": len(historical) > limit},
        "limitations": ["Pairing establishes a shared recorded collection, which can cover separate specimen containers.",
                        "A shared calendar date alone cannot establish a shared collection.",
                        "Historical comparison columns remain separate from directly collected results."],
    }
