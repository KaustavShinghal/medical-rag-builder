"""Minimal projection of an explicitly approved patient source span.

The reader API is trusted local infrastructure. This function is a second,
default-deny projection that a later adapter can use after authenticating its
caller and loading that caller's allowed sources and approved literal spans
from server-side policy.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Set
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from .ocr_search import CONFIRMED_VERIFICATIONS
from .retrieval import Repository

MAX_APPROVED_EXCERPT_CHARS = 800


def source_disclosure_scope(scope: Mapping) -> Literal["eligible", "held", "excluded"]:
    """Separate explicit nonpatient guards from pages with uncertain attribution."""
    if scope.get("eligible") is not True:
        return "excluded"
    guard = scope.get("effective_subject_guard")
    if guard is None:
        guard = (scope.get("metadata") or {}).get("subject_guard")
    if isinstance(guard, str):
        guard = guard.strip().casefold()
    if guard in ("other_person", "relative", "reference"):
        return "excluded"
    if guard not in (None, "patient") or scope.get("has_other_person_assertion"):
        return "held"
    return "eligible"


@dataclass(frozen=True)
class ApprovedAnchor:
    assertion_id: str
    revision: int
    source_id: str
    reading_id: str
    original_sha256: str
    excerpt_sha256: str


def _require_bound_source(scope: Mapping, approval: ApprovedAnchor) -> None:
    if (
        source_disclosure_scope(scope) != "eligible"
        or scope.get("has_other_person_assertion") is not False
        or scope.get("original_state") != "available"
        or not isinstance(approval.original_sha256, str)
        or not re.fullmatch(r"[a-f0-9]{64}", approval.original_sha256)
        or scope.get("sha256") != approval.original_sha256
    ):
        raise LookupError("Evidence is unavailable.")


def _anchor_bounds(row: Mapping, approval: ApprovedAnchor) -> tuple[int, int]:
    if (
        (row.get("assertion_id"), row.get("revision"), row.get("source_id"), row.get("reading_id"))
        != (approval.assertion_id, approval.revision, approval.source_id, approval.reading_id)
        or row.get("subject", "").strip().casefold() != "patient"
        or row.get("verification") not in CONFIRMED_VERIFICATIONS
    ):
        raise LookupError("Evidence is unavailable.")

    anchor, excerpt = row.get("anchor") or {}, row.get("excerpt")
    start, end = anchor.get("char_start"), anchor.get("char_end")
    if (
        row.get("excerpt_truncated") or not isinstance(excerpt, str)
        or type(start) is not int or type(end) is not int
        or not 0 <= start < end <= 2_147_483_647
        or end - start != len(excerpt) or len(excerpt) > MAX_APPROVED_EXCERPT_CHARS
        or sha256(excerpt.encode("utf-8")).hexdigest() != approval.excerpt_sha256
    ):
        raise LookupError("Evidence is unavailable.")
    return start, end


def _project_bound_excerpt(scope: Mapping, row: Mapping, approval: ApprovedAnchor,
                           bounds: tuple[int, int], literal: str | None) -> dict:
    if literal != row["excerpt"]:
        raise LookupError("Evidence is unavailable.")
    start, end = bounds
    page = (scope.get("metadata") or {}).get("page_number")
    return {
        "assertion_id": approval.assertion_id, "revision": approval.revision,
        "source_id": approval.source_id, "reading_id": approval.reading_id,
        "anchor": {"char_start": start, "char_end": end},
        "page_number": page if type(page) is int and page >= 1 else None,
        "excerpt": literal, "verification": row["verification"], "evidence_data_only": True,
    }


def project_preloaded_anchor(approval: ApprovedAnchor, scope: Mapping, row: Mapping, literal: str | None) -> dict:
    """Apply the same checks to material read in one policy-scoped database snapshot."""
    _require_bound_source(scope, approval)
    return _project_bound_excerpt(scope, row, approval, _anchor_bounds(row, approval), literal)


def project_verified_anchor(
    repository: Repository, approval: ApprovedAnchor, *, accessible_sources: Set[str],
) -> dict:
    """Recheck a trusted policy grant and read only its current anchored literal."""
    if approval.source_id not in accessible_sources:
        raise LookupError("Evidence is unavailable.")
    scope = repository.get_source_scopes([approval.source_id]).get(approval.source_id, {})
    _require_bound_source(scope, approval)
    try:
        row = repository.get_assertion(approval.assertion_id)
        start, end = _anchor_bounds(row, approval)
        reading = repository.get_reading(
            approval.source_id, approval.reading_id, text_offset=start, text_limit=end - start,
        )
    except LookupError:
        raise LookupError("Evidence is unavailable.") from None
    return _project_bound_excerpt(scope, row, approval, (start, end), reading.get("text"))
