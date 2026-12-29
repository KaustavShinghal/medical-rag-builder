"""Read-only MCP operations over a revalidated whole-history snapshot."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from .clinical_claim_gate import ClinicalClaim, verify_clinical_claims
from .clinical_metrics import calculate_clinical_metric as derive_clinical_metric, load_metric_age_context
from .local_mcp_evidence import LocalEvidence, _result_fields, _safe_text, operator_safe_excerpt
from .mcp_analytics import analyze as analyze_approved
from .mcp_concept_resolution import resolve_concepts as build_resolution
from .mcp_followups import followups as build_followups
from .mcp_followup_trace import trace_followup as build_followup_trace
from .mcp_imaging_compare import compare_imaging_reports as build_imaging_comparison
from .mcp_paired_measurements import get_paired_measurements as build_measurement_pairs, project_pairing_fields
from .mcp_question_context import question_context as build_question_context
from .mcp_record_review_queue import get_record_review_queue as build_record_review_queue
from .mcp_source_tools import coverage as build_coverage, related as build_related, source_leads
from .mcp_timeline import medication_history, timeline
from .measurements import measurement_aliases
from .retrieval import open_source_original
from .scoped_evidence import ApprovedAnchor, MAX_APPROVED_EXCERPT_CHARS, project_preloaded_anchor, source_disclosure_scope
from .whole_history_comparison import compare_periods as build_comparison
from .whole_history_investigation import audit_finding as build_audit, investigate_history as build_investigation
from .whole_history_overview import history_overview as build_overview, scope_evidence

SNAPSHOT_SCHEMA = "whole-history-v1"
CONTEXT_FIELDS = ("specimen", "method", "site", "laterality", "modality", "device")


@dataclass(frozen=True)
class HistorySnapshot:
    snapshot_id: str
    grants: dict[str, ApprovedAnchor]
    rows: list[dict]
    links: list[dict]
    coverage: dict
    literal_dates: dict[str, frozenset[tuple]]


def _snapshot_row(row, approval):
    scope = {key: row.get(key) for key in (
        "eligible", "sha256", "original_state", "effective_subject_guard", "has_other_person_assertion",
    )}
    scope["metadata"] = {"page_number": row.get("page_number")}
    literal = project_preloaded_anchor(approval, scope, row, row.get("anchor_literal"))
    if not operator_safe_excerpt(literal["excerpt"]):
        raise LookupError("Evidence is unavailable.")
    item = {**literal, **_result_fields(row)}
    item.update(project_pairing_fields(row, literal))
    event_key = row.get("event_key")
    if isinstance(event_key, str) and event_key:
        item["_event_key"] = sha256(event_key.encode()).hexdigest()
    context = row.get("details") or {}
    if isinstance(context, dict):
        if episode_id := _safe_text(context.get("episode_id"), 256):
            item["_episode_key"] = sha256(episode_id.encode()).hexdigest()
        specimen_scope = context.get("specimen_scope_id")
        if isinstance(specimen_scope, str) and specimen_scope:
            item["_specimen_scope"] = sha256(specimen_scope.encode()).hexdigest()
        reviewed_context = context.get("clinical_context")
        if not isinstance(reviewed_context, dict):
            reviewed_context = {}
        values = {key: value for key in CONTEXT_FIELDS
                  if (value := _safe_text(reviewed_context.get(key) or context.get(key), 128))}
        if values:
            item["_clinical_context"] = values
    return item


def _audit_references(result):
    if isinstance(result, dict):
        if isinstance(result.get("assertion_id"), str):
            yield result["assertion_id"]
        for value in result.values():
            yield from _audit_references(value)
    elif isinstance(result, list):
        for value in result:
            yield from _audit_references(value)


class WholeHistoryEvidence(LocalEvidence):
    """Extend the existing exact tools without bypassing the owner-approved scope."""

    def __init__(self, repository, policy_path, release_id, *, private_root: Path, claim_timezone: str = "UTC",
                 review_queue_grant: Path | None = None):
        super().__init__(repository, policy_path, release_id)
        self.private_root = private_root
        self.claim_timezone = ZoneInfo(claim_timezone)
        self.review_queue_grant = review_queue_grant

    def _project_snapshot_row(self, row, approval):
        return _snapshot_row(row, approval)

    def _snapshot(self):
        grants = self._policy()
        material = self.repository.get_history_material(sorted(grants), max_literal_chars=MAX_APPROVED_EXCERPT_CHARS)
        rows, literal_dates = [], {}
        for row in material["items"]:
            approval = grants.get(row["assertion_id"])
            if approval is None:
                continue
            try:
                rows.append(self._project_snapshot_row(row, approval))
            except LookupError:
                continue
            literal_dates[approval.assertion_id] = frozenset(
                (entry.get("role"), entry.get("start_date"), entry.get("end_date"))
                for entry in (row.get("dates") or ())[:24]
                if entry.get("precision") == "day" and _safe_text(entry.get("raw_date"), 256)
            )
        sources = {row["source_id"] for row in rows}
        links = [link for link in material["links"]["items"]
                 if link["source_id"] in sources and link["related_source_id"] in sources]
        coverage = {
            "approved_bindings_checked": len(grants), "reanchored_findings": len(rows),
            "unavailable_approved_bindings": len(grants) - len(rows), "approved_source_positions": len(sources),
            "reviewed_links_returned": len(links), "reviewed_links_truncated": material["links"]["truncated"],
            "archive_inventory": material["archive"],
            "archive_counts_include_material_outside_this_grant": True,
        }
        payload = {"schema": SNAPSHOT_SCHEMA, "release": self.release_id, "rows": rows, "links": links,
                   "coverage": coverage}
        signature = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return HistorySnapshot(signature, grants, rows, links, coverage, literal_dates)

    def _finish(self, snapshot, result):
        if self._policy() != snapshot.grants:
            raise LookupError("The evidence scope changed during the request.")
        return self._envelope(snapshot_id=snapshot.snapshot_id, approved_coverage=snapshot.coverage, **result)

    def _aliases(self, concepts):
        aliases = {}
        for concept in dict.fromkeys(concepts):
            exact = set(self.repository.get_concept_aliases(concept)) | {concept}
            matches = exact | measurement_aliases(exact)
            aliases[concept] = sorted(value for value in matches if _safe_text(value, 256))
        return aliases

    def _resolution_hint(self, snapshot, query):
        suggestions = build_resolution(snapshot, query, limit=4, aliases=self._aliases([query])[query])
        return {key: suggestions[key] for key in ("items", "topic_suggestions", "suggested_calls")}

    def get_measurements(self, concept, limit=25, date_from=None, date_to=None):
        result = super().get_measurements(concept, limit=limit, date_from=date_from, date_to=date_to)
        if not result["items"]:
            snapshot = self._snapshot()
            result["empty_result_guidance"] = self._resolution_hint(snapshot, concept)
            return self._finish(snapshot, result)
        return result

    def get_history_overview(self, date_from=None, date_to=None, as_of=None, focus=None):
        snapshot = self._snapshot()
        result = build_overview(snapshot.rows, date_from=date_from, date_to=date_to, as_of=as_of,
                                focus=focus, links=snapshot.links)
        if focus and not result["topics"]:
            result["empty_focus_guidance"] = {
                **self._resolution_hint(snapshot, focus),
                "unfiltered_overview": {"tool": "get_history_overview", "arguments": {
                    key: value for key, value in {"date_from": date_from, "date_to": date_to, "as_of": as_of}.items()
                    if value is not None
                }},
            }
        return self._finish(snapshot, result)

    def investigate_history(self, question, concepts=None, date_from=None, date_to=None, as_of=None):
        snapshot = self._snapshot()
        concepts = concepts or []
        ranked = self.search_history(question, limit=12)
        ids = [item["assertion_id"] for item in ranked["items"]]
        result = build_investigation(snapshot.rows, question, concepts, date_from=date_from, date_to=date_to,
                                     as_of=as_of, ranked_ids=ids, links=snapshot.links, aliases=self._aliases(concepts))
        return self._finish(snapshot, result)

    def get_question_context(self, question, subjects=None, recent_context=None, date_from=None, date_to=None,
                             as_of=None, limit_per_subject=3):
        snapshot = self._snapshot()
        result = build_question_context(
            snapshot, question, subjects, recent_context, date_from, date_to, as_of, limit_per_subject,
            aliases=lambda phrase: self._aliases([phrase])[phrase],
            rank=lambda phrase: self.search_history(phrase, limit=12),
        )
        return self._finish(snapshot, result)

    def get_timeline(self, concepts=None, date_from=None, date_to=None, as_of=None, limit=25, cursor=None):
        snapshot = self._snapshot()
        result = timeline(snapshot.rows, snapshot.snapshot_id, concepts=concepts, date_from=date_from, date_to=date_to,
                          as_of=as_of, limit=limit, cursor=cursor, aliases=self._aliases(concepts or []))
        return self._finish(snapshot, result)

    def get_medication_history(self, concepts=None, date_from=None, date_to=None, as_of=None, limit=25, cursor=None):
        snapshot = self._snapshot()
        result = medication_history(
            snapshot.rows, snapshot.snapshot_id, concepts=concepts, date_from=date_from, date_to=date_to,
            as_of=as_of, limit=limit, cursor=cursor, aliases=self._aliases(concepts or []),
        )
        return self._finish(snapshot, result)

    def get_followups(self, concepts=None, as_of=None, limit=20, include_resolved=False):
        snapshot = self._snapshot()
        result = build_followups(snapshot.rows, snapshot.links, concepts=concepts, as_of=as_of, limit=limit,
                                 include_resolved=include_resolved)
        return self._finish(snapshot, result)

    def get_coverage(self, focus=None, date_from=None, date_to=None, as_of=None):
        snapshot = self._snapshot()
        result = build_coverage(snapshot, focus=focus, date_from=date_from, date_to=date_to, as_of=as_of)
        if focus and not result["topics"]:
            result["empty_focus_guidance"] = self._resolution_hint(snapshot, focus)
        return self._finish(snapshot, result)

    def resolve_concepts(self, query, limit=8):
        snapshot = self._snapshot()
        return self._finish(snapshot, build_resolution(snapshot, query, limit=limit, aliases=self._aliases([query])[query]))

    def trace_followup(self, assertion_id, as_of=None, limit=12):
        snapshot = self._snapshot()
        return self._finish(snapshot, build_followup_trace(snapshot, assertion_id, as_of=as_of, limit=limit))

    def compare_imaging_reports(self, first_source_id, second_source_id, limit=12):
        snapshot = self._snapshot()
        return self._finish(snapshot, build_imaging_comparison(snapshot, first_source_id, second_source_id, limit=limit))

    def get_paired_measurements(self, concepts, date_from=None, date_to=None, as_of=None, limit=12):
        snapshot = self._snapshot()
        result = build_measurement_pairs(snapshot, concepts, date_from=date_from, date_to=date_to,
                                         as_of=as_of, limit=limit, aliases=self._aliases(concepts))
        return self._finish(snapshot, result)

    def get_record_review_queue(self, topic=None, limit=12):
        snapshot = self._snapshot()
        result = build_record_review_queue(self.repository, snapshot, private_root=self.private_root,
                                           grant_path=self.review_queue_grant, release_id=self.release_id,
                                           limit=limit, topic=topic)
        return self._finish(snapshot, result)

    def search_related(self, assertion_id, limit=12):
        snapshot = self._snapshot()
        return self._finish(snapshot, build_related(snapshot, assertion_id, limit=limit))

    def find_source_leads(self, query, limit=12):
        snapshot = self._snapshot()
        return self._finish(snapshot, source_leads(snapshot, query, limit=limit))

    def run_analysis(self, concept, operation="trend", date_from=None, date_to=None, as_of=None, date_role="specimen",
                     first_period=None, second_period=None, target_unit=None):
        snapshot = self._snapshot()
        result = analyze_approved(
            snapshot.rows, concept=concept, operation=operation, date_from=date_from, date_to=date_to, as_of=as_of,
            date_role=date_role, first_period=first_period, second_period=second_period, target_unit=target_unit,
            aliases=self._aliases([concept])[concept],
        )
        if result["coverage"]["matched_assertions"] == 0:
            result["empty_result_guidance"] = self._resolution_hint(snapshot, concept)
        return self._finish(snapshot, result)

    def compare_periods(self, concepts, first_period, second_period, date_role="specimen", as_of=None):
        snapshot = self._snapshot()
        result = build_comparison(snapshot.rows, concepts, first_period, second_period,
                                  date_role=date_role, as_of=as_of, aliases=self._aliases(concepts))
        return self._finish(snapshot, result)

    def audit_finding(self, concept, assertion_ids=None, *, date_role=None, expected_status=None, raw_value=None,
                      raw_unit=None, operator=None, date=None, as_of=None, competing_concepts=None,
                      opposing_concepts=None, expected_presence=None, presence_basis="finding", expected_change=None):
        snapshot = self._snapshot()
        assertion_ids = assertion_ids or []
        competing_concepts = competing_concepts or []
        opposing_concepts = opposing_concepts or []
        result = build_audit(snapshot.rows, concept, assertion_ids, date_role=date_role,
                             expected_status=expected_status, raw_value=raw_value, raw_unit=raw_unit,
                             operator=operator, date=date, as_of=as_of, competing_concepts=competing_concepts,
                             opposing_concepts=opposing_concepts, expected_presence=expected_presence,
                             presence_basis=presence_basis, expected_change=expected_change, links=snapshot.links,
                             aliases=self._aliases([concept, *competing_concepts, *opposing_concepts]))
        by_id = {row["assertion_id"]: row for row in snapshot.rows}
        source_refs = dict.fromkeys([*_audit_references(result.get("counterevidence", [])), *assertion_ids,
                                    *_audit_references(result.get("support", []))])
        sources = list(dict.fromkeys(by_id[key]["source_id"] for key in source_refs if key in by_id
                                    and (as_of is None or scope_evidence(by_id[key], as_of=as_of)["status"] == "included")))
        scopes = self.repository.get_source_scopes(sources[:4]) if sources else {}
        original_checks = []
        for source in sources[:4]:
            try:
                open_source_original(self.private_root, scopes.get(source, {}))
            except LookupError:
                status = "not_reopened"
            else:
                status = "original_bytes_hash_verified"
            original_checks.append({"source_id": source, "status": status})
        result["requested_original_checks"] = {"items": original_checks, "unattempted_sources": max(0, len(sources) - 4),
                                               "visual_review_performed": False}
        return self._finish(snapshot, result)

    def review_page_derivative(self, source_id, scope, expected_hash):
        """Local and ordinary readers have no hosted page-derivative attestations."""
        return False

    def page_derivative_redaction_kind(self, source_id, scope):
        return None

    def review_clinical_claims(self, claims):
        """Issue only record-backed facts after mandatory source and date verification."""
        claims = [ClinicalClaim.model_validate(claim) for claim in claims]
        if not 1 <= len(claims) <= 6 or sum(len(claim.assertion_ids) for claim in claims) > 24:
            raise ValueError("Supply up to six claims and twenty-four citations")
        snapshot = self._snapshot()
        return self._finish(snapshot, self._review_claims_in_snapshot(snapshot, claims))

    def _review_claims_in_snapshot(self, snapshot, claims):
        visible = {row["assertion_id"] for row in snapshot.rows}
        expected_sources = {
            grant.source_id: grant.original_sha256 for claim in claims for assertion_id in claim.assertion_ids
            if assertion_id in visible and (grant := snapshot.grants.get(assertion_id)) is not None
        }
        scopes = self.repository.get_source_scopes(sorted(expected_sources)) if expected_sources else {}
        original_status = {}
        page_derivative_status = {}
        for source_id, expected_hash in expected_sources.items():
            scope = scopes.get(source_id, {})
            if (source_disclosure_scope(scope) != "eligible" or scope.get("has_other_person_assertion") is not False
                    or scope.get("sha256") != expected_hash):
                original_status[source_id] = False
                continue
            try:
                open_source_original(self.private_root, scope)
            except LookupError:
                original_status[source_id] = False
                if self.review_page_derivative(source_id, scope, expected_hash):
                    kind = self.page_derivative_redaction_kind(source_id, scope)
                    page_derivative_status[source_id] = ({"verified": True, "redaction_kind": kind}
                                                         if kind is not None else True)
            else:
                original_status[source_id] = True

        rows = [{**row, "_literal_dates": snapshot.literal_dates[row["assertion_id"]]} for row in snapshot.rows]
        return verify_clinical_claims(
            rows, claims, aliases=self._aliases([claim.concept for claim in claims]), original_status=original_status,
            current_day=datetime.now(self.claim_timezone).date(), links=snapshot.links,
            page_derivative_status=page_derivative_status,
        )

    def calculate_clinical_metric(self, metric, date_from=None, date_to=None, as_of=None, limit=4):
        snapshot = self._snapshot()
        age_context = load_metric_age_context(self.private_root, self.release_id) if metric == "fib4" else None
        result = derive_clinical_metric(snapshot, metric, lambda claims: self._review_claims_in_snapshot(snapshot, claims),
                                        age_context=age_context, date_from=date_from, date_to=date_to, as_of=as_of,
                                        limit=limit)
        if metric == "fib4" and age_context != load_metric_age_context(self.private_root, self.release_id):
            raise LookupError("The demographic context changed during the request.")
        return self._finish(snapshot, result)
