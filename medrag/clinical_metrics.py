"""Calculate a small set of explicitly requested metrics from verified collections."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from .clinical_claim_gate import ClinicalClaim, DERIVATIVE_REDACTION_KINDS
from .mcp_paired_measurements import get_paired_measurements


@dataclass(frozen=True)
class MetricDefinition:
    label: str
    concepts: tuple[str, ...]
    aliases: dict[str, tuple[str, ...]]
    formula: str
    source: str


METRICS = {
    "fib4": MetricDefinition(
        "FIB-4", ("AST", "ALT", "Platelet count"),
        {"AST": ("SGOT", "Aspartate aminotransferase (AST)", "Aspartate aminotransferase (AST/SGOT)",
                 "Transaminase (AST)", "Aspartate aminotransferase"),
         "ALT": ("SGPT", "Alanine aminotransferase (ALT)", "Alanine aminotransferase (ALT/SGPT)",
                 "Transaminase (ALT)", "Alanine aminotransferase"),
         "Platelet count": ("Platelets",)},
        "age in completed years × AST / (platelet count × square root of ALT)",
        "https://www.rcpa.edu.au/pathology-resources/rcpa-manual/pathology-tests/f/fib-4/fib-4",
    ),
    "non_hdl_cholesterol": MetricDefinition(
        "Non-HDL cholesterol", ("Total cholesterol", "HDL cholesterol"),
        {"Total cholesterol": ("Cholesterol, total", "Total serum cholesterol"),
         "HDL cholesterol": ("Cholesterol, HDL, direct", "HDL-C", "High-density lipoprotein cholesterol")},
        "total cholesterol − HDL cholesterol",
        "https://www.ncbi.nlm.nih.gov/books/NBK305897/",
    ),
    "transferrin_saturation": MetricDefinition(
        "Calculated transferrin saturation", ("Serum iron", "Total iron binding capacity"),
        {"Serum iron": ("Iron, serum",),
         "Total iron binding capacity": ("Total iron-binding capacity", "Total iron binding capacity (TIBC)", "TIBC")},
        "serum iron / total iron-binding capacity × 100",
        "https://www.mayocliniclabs.com/test-catalog/overview/621385",
    ),
}


@dataclass(frozen=True)
class MetricAgeContext:
    birth_date: date
    digest: str


def load_metric_age_context(private_root: Path, release_id: str) -> MetricAgeContext | None:
    """Read an optional operator-owned, release-bound family-confirmed date of birth."""
    try:
        root = private_root.resolve(strict=True)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", release_id):
            return None
        specific = root / "mcp" / f"{release_id}-metric-context.json"
        path = specific if specific.exists() or specific.is_symlink() else root / "mcp" / "metric-context.json"
        info = path.lstat()
        if (path.resolve(strict=True) != path or not stat.S_ISREG(info.st_mode) or info.st_size > 2048
                or os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            return None
        raw = path.read_bytes()
        record = json.loads(raw)
        if (not isinstance(record, dict)
                or set(record) != {"schema", "release_id", "date_of_birth", "basis"}
                or record["schema"] != "medical-metric-context-v1"
                or record["release_id"] != release_id or record["basis"] != "family_confirmed_canonical_identity"):
            return None
        birth = date.fromisoformat(record["date_of_birth"])
        if birth.isoformat() != record["date_of_birth"]:
            return None
    except (OSError, ValueError, TypeError):
        return None
    return MetricAgeContext(birth, sha256(raw).hexdigest())


def _unit(value):
    unit = (value or "").casefold().replace("⁹", "^9").replace("³", "^3").replace("~", "^")
    unit = unicodedata.normalize("NFKC", unit).replace("μ", "u").replace("×", "x")
    return "".join(unit.split())


def _number(measurement):
    raw = measurement.get("raw_value")
    if (not isinstance(raw, str) or len(raw) > 32 or not re.fullmatch(r"(?:\d+(?:\.\d+)?|\.\d+)", raw.strip())
            or measurement.get("operator") not in (None, "=")):
        raise ValueError("exact_numeric_input_required")
    amount = Decimal(raw.strip())
    if not amount.is_finite() or amount < 0:
        raise ValueError("nonnegative_exact_input_required")
    return amount


def _age_at(birth, specimen):
    age = specimen.year - birth.year - ((specimen.month, specimen.day) < (birth.month, birth.day))
    if age < 18 or age > 120:
        raise ValueError("supported_adult_age_required")
    return age


def _calculate(metric, pair, age_context):
    values = [_number(item) for item in pair["measurements"]]
    units = [_unit(item.get("raw_unit")) for item in pair["measurements"]]
    extra = {}
    with localcontext() as context:
        context.prec = 36
        if metric == "fib4":
            # 10^3/µL and 10^9/L express the same platelet concentration.
            platelet_units = {"10^9/l", "x10^9/l", "10^3/ul", "x10^3/ul", "thou/ul", "thou/mm3", "k/ul"}
            if units[:2] != ["u/l", "u/l"] or units[2] not in platelet_units:
                raise ValueError("fib4_input_units_unsupported")
            if min(values) <= 0:
                raise ValueError("positive_fib4_inputs_required")
            if age_context is None:
                raise ValueError("family_confirmed_age_context_unavailable")
            age = _age_at(age_context.birth_date, date.fromisoformat(pair["specimen_date"]))
            result = Decimal(age) * values[0] / (values[2] * values[1].sqrt())
            extra = {"age_years_at_collection": age, "age_basis": "family_confirmed_canonical_identity"}
            result_unit = "unitless"
        elif metric == "non_hdl_cholesterol":
            if units[0] != units[1] or units[0] not in {"mg/dl", "mmol/l"}:
                raise ValueError("matching_cholesterol_units_required")
            if values[0] <= 0 or values[1] > values[0]:
                raise ValueError("inconsistent_cholesterol_values")
            result = values[0] - values[1]
            result_unit = {"mg/dl": "mg/dL", "mmol/l": "mmol/L"}[units[0]]
        else:
            if units[0] != units[1] or units[0] not in {"ug/dl", "umol/l"}:
                raise ValueError("matching_iron_units_required")
            if values[1] <= 0 or values[0] > values[1]:
                raise ValueError("inconsistent_iron_binding_values")
            result = values[0] * 100 / values[1]
            result_unit = "%"
        return {"calculated_value": format(result, ".2f"), "unit": result_unit, **extra}


def _claim(measurement, specimen_date):
    return ClinicalClaim(concept=measurement["concept"], assertion_ids=[measurement["evidence"]["assertion_id"]],
                         date=specimen_date, date_role="specimen", expected_status=measurement.get("recorded_status"),
                         raw_value=measurement["raw_value"], raw_unit=measurement["raw_unit"],
                         operator=measurement.get("operator"))


def calculate_clinical_metric(snapshot, metric, verify_claims, *, age_context=None, date_from=None,
                              date_to=None, as_of=None, limit=4):
    """Use only shared, exact, source-checked specimen inputs for an explicit calculation."""
    if metric not in METRICS or type(limit) is not int or not 1 <= limit <= 6:
        raise ValueError("Choose a supported metric and between one and six candidate collections.")
    definition = METRICS[metric]
    pairs = get_paired_measurements(snapshot, list(definition.concepts), aliases=definition.aliases,
                                    date_from=date_from, date_to=date_to, as_of=as_of, limit=limit)
    pending, held, claims = [], [], []
    for pair in pairs["pairs"]:
        source_date = pair["specimen_date"]
        try:
            calculation = _calculate(metric, pair, age_context)
            inputs = [_claim(item, source_date) for item in pair["measurements"]]
        except (ValueError, InvalidOperation) as error:
            reasons = {"exact_numeric_input_required", "nonnegative_exact_input_required", "fib4_input_units_unsupported",
                       "positive_fib4_inputs_required", "family_confirmed_age_context_unavailable",
                       "supported_adult_age_required", "matching_cholesterol_units_required", "inconsistent_cholesterol_values",
                       "matching_iron_units_required", "inconsistent_iron_binding_values"}
            reason = str(error) if str(error) in reasons else "input_validation_failed"
            held.append({"specimen_date": source_date, "reason": reason,
                         "evidence": [item["evidence"] for item in pair["measurements"]]})
            continue
        start = len(claims)
        claims.extend(inputs)
        pending.append((pair, calculation, start))

    by_index = {}
    if claims:
        for check in verify_claims(claims)["checks"]:
            by_index[check["claim_index"]] = check
    results = []
    for pair, calculation, start in pending:
        inputs = []
        failures = set()
        for index, item in enumerate(pair["measurements"], start=start):
            check = by_index.get(index, {})
            citation = next(iter(check.get("citation_checks", [])), {})
            original = citation.get("original_verified") is True
            derivative = (citation.get("page_derivative_verified") is True
                          and citation.get("verification_basis") == "verified_locally_with_page_derivative")
            reference = citation.get("reference") or {}
            if (check.get("status") != "verified" or citation.get("check") != "matches"
                    or reference.get("assertion_id") != item["evidence"]["assertion_id"]
                    or not (original or derivative)):
                failures.update(check.get("reasons") or ["input_source_verification_missing"])
                continue
            verified_input = {"concept": item["concept"], "raw_value": item["raw_value"], "raw_unit": item["raw_unit"],
                              "date": pair["specimen_date"], "date_role": "specimen", "evidence": item["evidence"],
                              "verification_basis": ("original_bytes_hash_verified" if original
                                                     else "verified_locally_with_page_derivative")}
            if derivative and citation.get("page_derivative_redacted") is True:
                kind = citation.get("redaction_kind")
                if not isinstance(kind, str) or kind not in DERIVATIVE_REDACTION_KINDS:
                    failures.add("input_source_verification_missing")
                    continue
                verified_input.update(page_derivative_redacted=True, redaction_kind=kind)
            inputs.append(verified_input)
        if failures:
            held.append({"specimen_date": pair["specimen_date"], "reason": "clinical_input_gate_withheld",
                         "checks": sorted(failures), "evidence": [item["evidence"] for item in pair["measurements"]]})
            continue
        results.append({"specimen_date": pair["specimen_date"], "date_role": "specimen",
                        "collection_binding": pair["collection_binding"], **calculation, "inputs": inputs})

    coverage = pairs["coverage"]
    return {"metric": metric, "label": definition.label, "formula": definition.formula,
            "formula_reference": definition.source, "interpretation_scope": "calculation_from_verified_dated_inputs",
            "results": results, "withheld": held, "coverage": {**coverage, "verified_calculations": len(results),
                                                                  "withheld_calculations": len(held)},
            "limitations": ["All inputs must share a documented collection and pass the clinical claim gate.",
                            "The value is a dated calculated estimate. Clinical interpretation requires the relevant context.",
                            *(["FIB-4 is a fibrosis risk screening measure. Acute injury, age and other conditions can affect its meaning."]
                              if metric == "fib4" else [])]}
