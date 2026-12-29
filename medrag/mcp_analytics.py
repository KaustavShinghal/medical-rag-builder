"""Bounded descriptive analysis of a revalidated local MCP evidence snapshot."""

from collections import Counter, defaultdict
from decimal import localcontext

from .analytics import OPERATORS, Period, _convert, _date, _decimal, _interval, _summary, _unit
from .measurements import sleep_index_phase
from .whole_history_comparison import (
    DATE_ROLES, NON_EXACT_RAW, ORDINAL_UNITS, UNMEASURED_STATUS, Point, _context,
    _context_group, _deduplicate, _evidence, _key, _number, _unit_group,
)
from .whole_history_overview import _availability, _date_bound, care_phase, evidence_ref


MAX_GROUPS = 8
MAX_DETAILS = 24
MAX_EXCLUSION_EXAMPLES = 6
OPERATIONS = frozenset({"trend", "comparison", "intervals", "missingness"})
MEASUREMENT_KINDS = frozenset({"observation", "lab_result", "finding", "measurement"})


def _window(row, role, lower, upper, cutoff):
    entries = row.get("dates") or ()
    historical = any(entry.get("role") == "historical" for entry in entries)
    if historical and role != "historical":
        return None, "comparison_value_on_later_report" if role == "report" else "historical_date_role_required"
    interval = _interval(row, role)
    if cutoff is not None:
        available = _availability(row)
        if available is None:
            return None, "availability_unknown_at_as_of"
        if available > cutoff.isoformat() or interval is not None and interval[1] > cutoff:
            return None, "not_established_by_as_of"
    if interval is None:
        return None, "missing_or_conflicting_date_role"
    start, end = interval
    if lower is not None and end < lower or upper is not None and start > upper:
        return None, "outside_date_window"
    if lower is not None and start < lower or upper is not None and end > upper:
        return None, "date_crosses_window_boundary"
    return interval, None


def _measurement(row):
    raw = row.get("raw_value")
    value, unit = _decimal(row.get("normalized_value")), _unit(row.get("normalized_unit") or "")
    if value is None or not unit:
        value, unit = _decimal(raw), _unit(row.get("raw_unit") or "")
    inexact = row.get("operator") not in OPERATORS or isinstance(raw, str) and bool(NON_EXACT_RAW.search(raw))
    return value, unit, inexact


def _stats(summary):
    return {"count": summary["count"], **{key: _number(summary[key]) for key in ("min", "max", "median", "mean")}}


def _group_key(point, operation):
    # For interval queries retain separate care phases. An order date and a
    # performed procedure are distinct even when their concept labels match.
    phase = care_phase(point.row) if operation == "intervals" else ""
    method = _context_group(point.context)
    # A numeric imaging finding can name the same organ on two reports and
    # still represent two different lesions. This snapshot has no finding ID.
    finding_scope = point.row.get("source_id") if _key(point.row.get("kind")) == "finding" else None
    return _unit_group(point.unit), method, phase, point.row.get("kind"), finding_scope


def _describe(points, operation, date_role, limit):
    context = dict(points[0].context)

    def citation(point):
        row = point.row
        return {**_evidence(point), "raw_value": row.get("raw_value"), "date_precision": sorted({
                    entry["precision"] for entry in row.get("dates") or ()
                    if entry.get("role") == date_role and entry.get("precision")}),
                "field_confidence": row.get("field_confidence"), "verification": row.get("verification")}

    if operation == "intervals":
        def gap(left, right):
            low = (right.interval[0] - left.interval[1]).days
            high = (right.interval[1] - left.interval[0]).days
            return {"from": citation(left), "to": citation(right), "difference_days_min": low,
                    "difference_days_max": high, "ordering_uncertain": low <= 0 < high}

        count = len(points) - 1
        pair_limit = (limit - 1) // 2
        pairs = [gap(left, right) for left, right in zip(points[:pair_limit], points[1:pair_limit + 1])]
        return {"context": context, "care_phase": care_phase(points[0].row), "points": [
                    citation(points[0])], "event_count": len(points), "interval_count": count,
                "intervals": pairs, "details_truncated": len(pairs) < count}, 1 + 2 * len(pairs)

    unit = points[0].unit
    series = [(point, _convert(point.value, point.unit, unit)) for point in points]
    shown = series[:limit - 1] + series[-1:] if 0 < limit < len(series) else series[:limit]
    output = {"context": context, "unit": unit, "stats": _stats(_summary([value for _, value in series])),
              "points": [citation(point) | {"value": _number(value), "period": point.period}
                         for point, value in shown], "details_truncated": len(shown) < len(series)}
    if operation == "comparison":
        before = _summary([value for point, value in series if point.period == "first"])
        after = _summary([value for point, value in series if point.period == "second"])
        delta = after["median"] - before["median"] if before["count"] and after["count"] else None
        output.update(first=_stats(before), second=_stats(after), second_minus_first_median=_number(delta))
    return output, len(shown)


def analyze(rows, *, concept, operation="trend", date_from=None, date_to=None, as_of=None, date_role="specimen",
            first_period=None, second_period=None, target_unit=None, aliases=()):
    """Calculate over already approved rows and report exclusions and display limits."""
    if not _key(concept) or len(concept) > 120 or operation not in OPERATIONS or date_role not in DATE_ROLES:
        raise ValueError("An analysis requires a concept, operation and supported date role.")
    lower, upper, cutoff = (_date(_date_bound(value)) for value in (date_from, date_to, as_of))
    if lower and (upper and lower > upper or cutoff and lower > cutoff):
        raise ValueError("Analysis window dates are reversed.")
    if operation == "comparison":
        first, second = Period.model_validate(first_period), Period.model_validate(second_period)
        if first.end >= second.start or lower and first.start < lower or upper and second.end > upper:
            raise ValueError("Comparison requires two separate ordered periods inside the analysis window.")
    elif first_period is not None or second_period is not None:
        raise ValueError("Date periods apply only to a comparison.")
    target = _unit(target_unit) if target_unit else None
    if target_unit is not None and (not target or len(target_unit) > 32 or operation in {"intervals", "missingness"}):
        raise ValueError("Target units apply only to numeric analyses.")

    labels = {_key(concept), *(_key(alias) for alias in aliases)}
    expected_phase = sleep_index_phase(concept)
    reasons, examples, points = Counter(), [], []
    matched = assessed = 0
    missing = dict(date=0, numeric_value=0, unit=0, non_exact_operator=0)

    def exclude(row, reason):
        reasons[reason] += 1
        if len(examples) < MAX_EXCLUSION_EXAMPLES and reason != "outside_date_window":
            examples.append({**evidence_ref(row), "reason": reason})

    with localcontext() as context:
        context.prec = 64
        for row in rows:
            if _key(row.get("concept")) not in labels:
                continue
            matched += 1
            phase = sleep_index_phase(row.get("concept") or "")
            if expected_phase and expected_phase != "unspecified" and phase != expected_phase:
                exclude(row, "different_sleep_measurement_phase")
                continue
            if care_phase(row) == "planned_or_prescribed" or _key(row.get("status")) in UNMEASURED_STATUS:
                exclude(row, "not_recorded_measurement_or_finding")
                continue
            if operation != "intervals" and _key(row.get("kind")) not in MEASUREMENT_KINDS:
                exclude(row, "not_recorded_measurement_or_finding")
                continue
            interval, reason = _window(row, date_role, lower, upper, cutoff)
            if reason and reason != "missing_or_conflicting_date_role":
                exclude(row, reason)
                continue

            assessed += 1
            value, unit, inexact = _measurement(row)
            missing["date"] += interval is None
            missing["numeric_value"] += value is None
            missing["unit"] += not unit
            missing["non_exact_operator"] += inexact
            if interval is None:
                exclude(row, reason)
                continue
            if operation == "missingness":
                continue

            period = "window"
            if operation == "comparison":
                start, end = interval
                if first.start <= start <= end <= first.end:
                    period = "first"
                elif second.start <= start <= end <= second.end:
                    period = "second"
                else:
                    exclude(row, "date_interval_outside_or_overlapping_period")
                    continue

            if operation == "intervals":
                value, unit = None, ""
            else:
                if care_phase(row) == "explicit_absence" or inexact:
                    exclude(row, "censored_or_non_exact_value")
                    continue
                if value is None or not unit or _key(unit) in ORDINAL_UNITS:
                    exclude(row, "missing_comparable_value_or_unit")
                    continue
                if target:
                    try:
                        value = _convert(value, unit, target)
                    except ValueError:
                        exclude(row, "incompatible_unit")
                        continue
                    unit = target
            points.append(Point(row, interval, period, value, unit, _context(row)))

        unique = _deduplicate(points, exclude)
        groups = defaultdict(list)
        for point in unique:
            groups[_group_key(point, operation)].append(point)
        ranked = sorted(groups.values(), key=lambda group: (
            operation == "comparison" and len({point.period for point in group}) < 2, -len(group), group[0].order(),
        ))
        remaining = MAX_DETAILS
        results = []
        for group in ranked[:MAX_GROUPS]:
            if remaining <= 0:
                break
            described, used = _describe(group, operation, date_role, min(remaining, max(3, MAX_DETAILS // len(ranked))))
            results.append(described)
            remaining -= used

    return {
        "concept": concept, "operation": operation, "date_role": date_role, "as_of": as_of,
        "date_from": date_from, "date_to": date_to, "target_unit": target_unit,
        **({"first_period": first.model_dump(mode="json"), "second_period": second.model_dump(mode="json")}
           if operation == "comparison" else {}),
        "outputs": {"source_assertions_assessed": assessed, "missing_or_inexact": missing}
                   if operation == "missingness" else {"groups": results},
        "coverage": {"approved_assertions_examined": len(rows), "matched_assertions": matched,
                     "included_events": len(unique) if operation != "missingness" else None,
                     "total_groups": len(ranked), "returned_groups": len(results),
                     "groups_truncated": len(results) < len(ranked),
                     "details_truncated": any(group["details_truncated"] for group in results)},
        "exclusions": {"counts": dict(sorted(reasons.items())), "examples": examples},
        "limitations": ["Date intervals must fit the requested window. Report dates describe report timing.",
                        "Only known compatible unit conversions are used. Missing context limits comparison.",
                        "Narrative findings from different sources remain separate without a finding identity.",
                        "Figures describe approved historical evidence. Causation and current status require separate evidence."],
    }
