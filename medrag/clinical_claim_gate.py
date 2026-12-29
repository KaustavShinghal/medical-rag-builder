"""Fail-closed publication of explicitly dated, source-linked clinical facts."""

from __future__ import annotations

from datetime import date
from itertools import combinations
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .measurements import sleep_index_phase
from .whole_history_investigation import _event_conflict, audit_finding
from .whole_history_overview import care_phase, evidence_ref, scope_evidence


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]
ClaimDate = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
ClaimStatus = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
CURRENT_ROLES = frozenset({"event", "specimen", "consultation"})
MAX_CLINICAL_CLAIMS = 24
DERIVATIVE_REDACTION_KINDS = frozenset({"credential_mask_only", "isolated_third_party_context_mask"})
EXPLICITLY_NEGATIVE_LABEL = re.compile(
    r"\b(?:no|not|without|absence|absent|negative|none|undetected|free of|ruled out)\b", re.IGNORECASE,
)


class ClinicalClaim(BaseModel):
    """A proposed record assertion with no model-generated prose field."""

    model_config = ConfigDict(extra="forbid", strict=True)

    concept: Label
    assertion_ids: list[Identifier] = Field(min_length=1, max_length=6)
    date: ClaimDate
    date_role: Literal["event", "specimen", "result", "consultation", "historical", "start", "stop", "report"]
    temporal_scope: Literal["recorded", "current"] = "recorded"
    expected_status: ClaimStatus | None = None
    raw_value: Label | None = None
    raw_unit: Annotated[str, StringConstraints(max_length=64)] | None = None
    operator: Literal["=", "<", ">", "<=", ">=", "~", "≤", "≥", "≈"] | None = None


def render_verified_fact(fact):
    """Word a checked fact using the source polarity and value, without model prose."""
    role = fact["date_role"].replace("_", " ")
    label = fact["concept"]
    parts = [f"{fact['date']} ({role})."]
    if status := fact.get("status"):
        wording = status.replace("_", " ")
        negative_status = wording.casefold() in {"negated", "explicit absence", "absent", "not present", "ruled out", "negative"}
        if negative_status and EXPLICITLY_NEGATIVE_LABEL.search(label):
            # Some approved labels are recorded as complete negative sentences.
            # Quote that label and its status instead of re-negating the sentence.
            parts.append(f"The source records the wording “{label}” with a negative status of “{wording}”.")
        elif negative_status and wording.casefold() != "negative":
            parts.append(f"The source records “{label}” as absent.")
        else:
            parts.append(f"The source labels “{label}” as {wording}.")
    else:
        parts.append(f"{label}.")
    if fact.get("raw_value") is not None:
        operator = fact.get("operator") or ""
        value = str(fact["raw_value"])
        if operator and not value.lstrip().startswith(operator):
            value = f"{operator}{value}"
        shown = " ".join(piece for piece in (value, fact.get("raw_unit")) if piece)
        parts.append(f"The recorded value is {shown}.")
    return {"text": " ".join(parts), "evidence": evidence_ref(fact)}


def _claim_requirements(claim, current_day):
    try:
        day = date.fromisoformat(claim.date)
    except ValueError:
        return ["invalid_calendar_date"]
    reasons = []
    if len(set(claim.assertion_ids)) != len(claim.assertion_ids):
        reasons.append("distinct_references_required")
    if claim.expected_status is None and claim.raw_value is None:
        reasons.append("specific_recorded_value_or_status_required")
    if claim.raw_value is not None and claim.raw_unit is None:
        reasons.append("raw_unit_required_use_empty_for_unitless")
    if claim.raw_value is None and (claim.raw_unit is not None or claim.operator is not None):
        reasons.append("raw_value_required_for_unit_or_operator")
    if day > current_day:
        reasons.append("future_clinical_date")
    if claim.date_role == "report":
        reasons.append("report_date_cannot_support_clinical_claim")
    if claim.temporal_scope == "current":
        if day != current_day:
            reasons.append("current_scope_requires_today")
        if claim.date_role not in CURRENT_ROLES:
            reasons.append("current_scope_requires_contemporaneous_clinical_role")
    return reasons


def _date_check(row, claim, current_day):
    entries = row.get("dates") or ()
    if scope_evidence(row)["status"] == "date_conflict":
        return "conflicting_clinical_dates"
    if claim.date_role != "historical" and any(entry.get("role") == "historical" for entry in entries):
        return "historical_column_requires_historical_date"
    role_entries = [entry for entry in entries if entry.get("role") == claim.date_role]
    if not role_entries or any(
        (entry.get("start_date"), entry.get("end_date"), entry.get("precision"))
        != (claim.date, claim.date, "day") for entry in role_entries
    ):
        return "date_role_or_precision_mismatch"
    wanted = (claim.date_role, claim.date, claim.date)
    if not any(tuple(entry) == wanted for entry in row.get("_literal_dates", ())):
        return "source_date_literal_required"
    if any(entry.get("role") == "report" and (entry.get("start_date") or "") > current_day.isoformat()
           for entry in entries):
        return "source_report_dated_after_validation"
    if claim.temporal_scope == "current" and care_phase(row) in {
        "planned_or_prescribed", "reported_exposure",
    }:
        return "current_observation_or_confirmed_exposure_required"
    return None


def _verify_one(rows, by_id, claim, aliases, original_status, current_day, links, page_derivative_status):
    reasons = _claim_requirements(claim, current_day)
    if reasons:
        return {"status": "withheld", "reasons": reasons, "citation_checks": []}, None

    audit = audit_finding(
        rows, claim.concept, claim.assertion_ids, date_role=claim.date_role, date=claim.date,
        expected_status=claim.expected_status, raw_value=claim.raw_value, raw_unit=claim.raw_unit,
        operator=claim.operator, aliases=aliases, links=links,
    )
    citations, facts, matched_rows = [], [], []
    for assertion_id, citation in zip(claim.assertion_ids, audit["citation_checks"], strict=True):
        row = by_id.get(assertion_id)
        reason = citation["check"]
        original_verified = bool(row and original_status.get(row.get("source_id")) is True)
        # A separately verified, locally reviewed exact-page rendering can support
        # the same deterministic claim checks without masquerading as the original.
        derivative = page_derivative_status.get(row.get("source_id")) if row else None
        redacted = (isinstance(derivative, dict) and derivative.keys() == {"verified", "redaction_kind"}
                    and derivative["verified"] is True and isinstance(derivative["redaction_kind"], str)
                    and derivative["redaction_kind"] in DERIVATIVE_REDACTION_KINDS)
        derivative_verified = bool(row and not original_verified and (derivative is True or redacted))
        source_verified = original_verified or derivative_verified
        if reason == "matches":
            reason = _date_check(row, claim, current_day) or reason
            # A broad sleep label can aid discovery without licensing an equivalence
            # claim between a baseline, titration, or device-reported measurement.
            wanted_phase, observed_phase = map(sleep_index_phase, (claim.concept, row["concept"]))
            if wanted_phase and observed_phase and wanted_phase != observed_phase:
                reason = "different_concept"
        citation_result = {**citation, "check": reason, "original_verified": original_verified}
        if derivative_verified:
            citation_result["verification_basis"] = "verified_locally_with_page_derivative"
            citation_result["page_derivative_verified"] = True
            if redacted:
                citation_result["page_derivative_redacted"] = True
                citation_result["redaction_kind"] = derivative["redaction_kind"]
        citations.append(citation_result)
        if reason != "matches":
            reasons.append(reason)
        if row and not source_verified:
            reasons.append("original_source_not_verified")
        if reason == "matches" and source_verified:
            matched_rows.append(row)
            fact = {**evidence_ref(row), **{key: row.get(key) for key in (
                "concept", "kind", "status", "raw_value", "raw_unit", "operator", "field_confidence",
            )}, "date": claim.date, "date_role": claim.date_role}
            if derivative_verified:
                fact["verification_basis"] = "verified_locally_with_page_derivative"
                if redacted:
                    fact["page_derivative_redacted"] = True
                    fact["redaction_kind"] = derivative["redaction_kind"]
            facts.append(fact)

    if audit["counterevidence"] or any(_event_conflict(first, second) for first, second in combinations(matched_rows, 2)):
        reasons.append("contradictory_recorded_evidence")
    if audit["status"] != "supported" and not reasons:
        reasons.append("clinical_evidence_unresolved")
    check = {
        "status": "withheld" if reasons else "verified",
        "reasons": list(dict.fromkeys(reasons)),
        "citation_checks": citations,
    }
    if reasons:
        return check, None
    result = {"interpretation_scope": "dated_recorded_fact", "facts": facts,
              "rendered_facts": [render_verified_fact(fact) for fact in facts]}
    if any(fact.get("verification_basis") for fact in facts):
        result["verification_basis"] = "verified_locally_with_page_derivative"
        redaction_kinds = sorted({fact["redaction_kind"] for fact in facts if fact.get("page_derivative_redacted")})
        if redaction_kinds:
            result["page_derivative_redacted"] = True
            if len(redaction_kinds) == 1:
                result["redaction_kind"] = redaction_kinds[0]
            else:
                result["redaction_kinds"] = redaction_kinds
        for fact, rendered in zip(facts, result["rendered_facts"], strict=True):
            if fact.get("verification_basis"):
                rendered["verification_basis"] = fact["verification_basis"]
            if fact.get("page_derivative_redacted"):
                rendered["page_derivative_redacted"] = True
                rendered["redaction_kind"] = fact["redaction_kind"]
    return check, result


def verify_clinical_claims(rows, claims, *, aliases=None, original_status, current_day, links=(),
                           page_derivative_status=None):
    """Evaluate claims against reanchored rows and separately verified originals or page derivatives."""
    if not 1 <= len(claims) <= MAX_CLINICAL_CLAIMS:
        raise ValueError(f"Supply between one and {MAX_CLINICAL_CLAIMS} clinical claims.")
    if isinstance(current_day, str):
        current_day = date.fromisoformat(current_day)
    if type(current_day) is not date:
        raise ValueError("Supply the current local calendar date.")
    by_id = {row["assertion_id"]: row for row in rows}
    checks, verified = [], []
    for index, value in enumerate(claims):
        try:
            claim = value if isinstance(value, ClinicalClaim) else ClinicalClaim.model_validate(value)
        except ValidationError:
            checks.append({
                "claim_index": index, "status": "withheld", "reasons": ["invalid_clinical_claim"],
                "citation_checks": [],
            })
            continue
        check, accepted = _verify_one(rows, by_id, claim, aliases, original_status, current_day, links,
                                      page_derivative_status or {})
        checks.append({"claim_index": index, **check})
        if accepted is not None:
            verified.append({"claim_index": index, **accepted})
    return {
        "checks": checks,
        "verified_claims": verified,
        "counts": {"proposed": len(checks), "verified": len(verified), "withheld": len(checks) - len(verified)},
    }
