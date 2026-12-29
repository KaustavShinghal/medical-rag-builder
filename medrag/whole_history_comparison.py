"""Compare periods using current, scoped and original-linked findings."""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
import re

from .analytics import OPERATORS, Period, _UNITS, _convert, _date, _decimal, _interval, _summary, _unit
from .measurements import sleep_index_phase


DATE_ROLES = frozenset({"event", "specimen", "result", "consultation", "historical", "start", "stop", "report"})
PERIODS = ("first", "intervening", "second")
CONTEXT_FIELDS = ("method", "specimen", "site", "laterality", "modality", "device")
MAX_CONCEPTS = 6
MAX_GROUPS = 12
MAX_GROUPS_PER_CONCEPT = 4
MAX_EXCLUSION_EXAMPLES = 4
NON_EXACT_RAW = re.compile(
    r"^\s*(?:[<>≤≥±~≈]|(?:between|less than|greater than|at least|at most)\b"
    r"|[+-]?(?:\d+\.?\d*|\.\d+)\s*[-–—]\s*[+-]?(?:\d+\.?\d*|\.\d+))", re.IGNORECASE,
)
UNMEASURED_STATUS = frozenset({"planned", "recommended", "ordered", "suspected", "possible", "unresolved"})
ORDINAL_UNITS = frozenset({"stage", "grade", "class", "category"})


def _key(value: object) -> str:
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def _ref(row: Mapping) -> dict:
    return {field: row[field] for field in ("assertion_id", "revision", "source_id", "reading_id", "page_number")
            if row.get(field) is not None}


def _context(row: Mapping) -> tuple[tuple[str, str], ...]:
    value = row.get("_clinical_context") or {}
    context = tuple((field, value[field].strip()) for field in CONTEXT_FIELDS
                    if isinstance(value, Mapping) and isinstance(value.get(field), str)
                    and 0 < len(value[field].strip()) <= 96)
    concept = row.get("concept")
    phase = sleep_index_phase(concept) if isinstance(concept, str) else None
    return (*context, ("sleep_index_phase", phase)) if phase else context


def _context_group(context: tuple[tuple[str, str], ...]) -> tuple:
    return tuple((field, _key(value)) for field, value in context)


def _number(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


@dataclass(frozen=True)
class Point:
    row: Mapping
    interval: tuple[date, date]
    period: str
    value: Decimal | None
    unit: str
    context: tuple[tuple[str, str], ...]

    def order(self) -> tuple:
        return (*self.interval, str(self.row.get("assertion_id", "")), self.row.get("revision", 0))


def _period(interval: tuple[date, date], first: Period, second: Period) -> str:
    start, end = interval
    if first.start <= start <= end <= first.end:
        return "first"
    if first.end < start <= end < second.start:
        return "intervening"
    if second.start <= start <= end <= second.end:
        return "second"
    if end < first.start or start > second.end:
        return "outside_periods"
    return "date_crosses_period_boundary"


def _point(row: Mapping, first: Period, second: Period, role: str, cutoff: date | None) -> tuple[Point | None, str]:
    kind = _key(row.get("kind"))
    state = _key(row.get("status"))
    if kind not in {"observation", "lab_result", "finding"} or state in UNMEASURED_STATUS:
        return None, "not_recorded_measurement_or_finding"
    interval = _interval(row, role)
    if role == "report" and any(d.get("role") == "historical" for d in row.get("dates", ())):
        return None, "comparison_value_on_later_report"
    if interval is None:
        return None, "missing_or_conflicting_date_role"
    period = _period(interval, first, second)
    if period not in PERIODS:
        return None, period
    if cutoff is not None:
        issue = _interval(row, "report")
        if issue is None or issue[1] > cutoff or interval[1] > cutoff:
            return None, "not_established_by_as_of"
    raw = row.get("raw_value")
    if row.get("operator") not in OPERATORS or isinstance(raw, str) and NON_EXACT_RAW.search(raw):
        return None, "censored_or_non_exact_value"
    context = _context(row)
    unit = _unit(row.get("normalized_unit") or "")
    value = _decimal(row.get("normalized_value"))
    if value is None or not unit:
        value = _decimal(raw)
        unit = _unit(row.get("raw_unit") or "")
    if value is not None and unit and _key(unit) not in ORDINAL_UNITS and state not in {"negated", "absent"}:
        return Point(row, interval, period, value, unit, context), ""
    if kind == "finding" or any(key in ("site", "laterality", "modality") for key, _ in context):
        return Point(row, interval, period, None, "", context), ""
    return None, "missing_comparable_value_or_unit"


def _unit_group(unit: str) -> tuple:
    return ("dimension", _UNITS[unit][0]) if unit in _UNITS else ("printed_unit", unit)


def _event_values(point: Point) -> tuple:
    equivalence = point.value
    if equivalence is not None and point.unit in _UNITS:
        equivalence *= _UNITS[point.unit][1]
    qualitative = (point.row.get("raw_value") or point.row.get("excerpt")) if point.value is None else None
    return point.interval, _unit_group(point.unit), equivalence, qualitative, _context_group(point.context), _key(point.row.get("status"))


def _deduplicate(points: list[Point], excluded) -> list[Point]:
    distinct = []
    events = defaultdict(list)
    for point in sorted(points, key=Point.order):
        key = point.row.get("_event_key")
        if key:
            # A diagnostic and treatment measurement can share the same
            # sleep-study event without being duplicate or conflicting values.
            phase = dict(point.context).get("sleep_index_phase")
            events[(key, phase)].append(point)
        else:
            distinct.append(point)
    for members in events.values():
        if len({_event_values(point) for point in members}) == 1:
            distinct.append(members[0])
            for point in members[1:]:
                excluded(point.row, "duplicate_analytical_event")
        else:
            for point in members:
                excluded(point.row, "conflicting_event_link")
    return sorted(distinct, key=Point.order)


def _evidence(point: Point) -> dict:
    value = point.row.get("raw_value")
    return {**_ref(point.row), "start_date": point.interval[0].isoformat(), "end_date": point.interval[1].isoformat(),
            "raw_value": str(value)[:120] if value is not None else None, "raw_unit": point.row.get("raw_unit"),
            "operator": point.row.get("operator"), "status": point.row.get("status")}


def _summarize_group(points: list[Point]) -> dict:
    samples = {period: [] for period in PERIODS}
    for point in points:
        samples[point.period].append(point)
    output = {"context": dict(points[0].context)}
    if points[0].value is None:
        output.update(type="qualitative", comparison_status="evidence_aligned_without_numeric_comparison")
        for period, entries in samples.items():
            display = entries[:1] + entries[-1:] if len(entries) > 1 else entries
            output[period] = {"count": len(entries), "examples": [_evidence(p) for p in display]}
        return output

    unit = points[0].unit
    values = {}
    for period, entries in samples.items():
        sequence = [_convert(p.value, p.unit, unit) for p in entries]
        stats = _summary(sequence)
        fields = {key: _number(stats[key]) for key in ("min", "max", "median")}
        fields.update(count=stats["count"])
        if entries:
            fields["earliest"] = _evidence(entries[0]) | {"comparison_value": _number(sequence[0])}
            if len(entries) > 1:
                fields["latest"] = _evidence(entries[-1]) | {"comparison_value": _number(sequence[-1])}
                fields["intervals_overlap"] = any(a.interval[1] >= b.interval[0] for a, b in zip(entries, entries[1:]))
        output[period] = fields
        values[period] = stats["median"]
    first, second = values["first"], values["second"]
    compared = first is not None and second is not None
    output.update(type="numeric", unit=unit, comparison_status="descriptive" if compared else "missing_comparable_period",
                  second_minus_first_median=_number(second - first) if compared else None)
    return output


def compare_periods(rows: Sequence[Mapping], concepts: Sequence[str], first_period: Mapping, second_period: Mapping,
                    *, date_role: str = "specimen", as_of: str | None = None,
                    aliases: Mapping[str, Sequence[str]] | None = None) -> dict:
    """Return descriptive comparisons with scoped citations and complete counts."""
    first, second = Period.model_validate(first_period), Period.model_validate(second_period)
    if first.end >= second.start:
        raise ValueError("Comparison periods must be ordered and must not overlap.")
    if date_role not in DATE_ROLES:
        raise ValueError("Use a supported clinical date role.")
    cutoff = _date(as_of)
    if as_of is not None and (cutoff is None or str(cutoff) != as_of):
        raise ValueError("The availability cutoff must be an ISO calendar date.")
    if (not isinstance(concepts, Sequence) or isinstance(concepts, (str, bytes)) or not 1 <= len(concepts) <= MAX_CONCEPTS
            or any(not _key(concept) or len(concept) > 120 for concept in concepts)
            or len({_key(concept) for concept in concepts}) != len(concepts)):
        raise ValueError("Provide one to six distinct comparison concepts.")

    translations = {_key(key): {_key(value) for value in values} for key, values in (aliases or {}).items()}
    requests = {concept: {_key(concept)} | translations.get(_key(concept), set()) for concept in concepts}
    matches = defaultdict(list)
    ambiguity = 0
    for row in rows:
        candidates = [concept for concept, names in requests.items() if _key(row.get("concept")) in names]
        if len(candidates) == 1:
            matches[candidates[0]].append(row)
        else:
            ambiguity += len(candidates) > 1

    series, total_groups, returned_groups = [], 0, 0
    with localcontext() as context:
        context.prec = 64
        for concept in concepts:
            matched = matches[concept]
            reasons, examples = Counter(), []

            def excluded(row, reason):
                reasons[reason] += 1
                if len(examples) < MAX_EXCLUSION_EXAMPLES and reason != "outside_periods":
                    examples.append({**_ref(row), "reason": reason})

            points = []
            for row in matched:
                point, reason = _point(row, first, second, date_role, cutoff)
                if point is None:
                    excluded(row, reason)
                else:
                    points.append(point)

            distinct = _deduplicate(points, excluded)
            groups = defaultdict(list)
            for point in distinct:
                group = (point.value is not None, _unit_group(point.unit), _context_group(point.context))
                groups[group].append(point)
            ordered = sorted(groups.values(), key=lambda values: (
                not (values[0].value is not None and {p.period for p in values}.issuperset({"first", "second"})),
                -len(values), values[0].order(),
            ))
            limit = min(MAX_GROUPS_PER_CONCEPT, MAX_GROUPS - returned_groups)
            result_groups = [_summarize_group(group) for group in ordered[:limit]]
            total_groups += len(ordered)
            returned_groups += len(result_groups)
            series.append({"concept": concept, "matched_assertions": len(matched), "included_events": len(distinct),
                           "exclusions": dict(sorted(reasons.items())), "exclusion_examples": examples,
                           "total_groups": len(ordered), "groups": result_groups})
    return {"date_role": date_role, "as_of": as_of, "first_period": first.model_dump(mode="json"),
            "second_period": second.model_dump(mode="json"), "series": series,
            "coverage": {"authorised_assertions_examined": len(rows), "ambiguous_alias_matches": ambiguity,
                         "total_groups": total_groups, "returned_groups": returned_groups,
                         "groups_truncated": returned_groups < total_groups},
            "limitations": ["Date intervals must fit fully inside one period. Report dates do not stand in for other dates.",
                            "Known differences in methods, sites, specimens, devices and units are kept separate. Unrecorded context can limit comparability.",
                            "Figures describe recorded observations. Causation, treatment effectiveness and current status require additional evidence."]}
