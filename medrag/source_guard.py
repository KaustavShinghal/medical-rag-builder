"""Resolve a source-wide guard without changing the immutable source record."""
from __future__ import annotations

import re

OTHER_PERSON_REVIEW_STATUS = "confirmed_other_person_source"
GUARD_REVIEW_BASIS = "source_subject_guard_v1"


def effective_subject_guard_sql(source: str) -> str:
    """SQL expression for an immutable source alias and its accepted negative reviews.

    Source reviews can add an exclusion only. A hash-bound, full-source decision is
    required, so a partial reading review cannot change the subject of a whole page.
    The source metadata remains untouched and continues to supply existing guards.
    """
    if re.fullmatch(r"[a-z][a-z0-9_]*", source) is None:
        raise ValueError("Invalid internal source alias.")
    return f"""(
        CASE WHEN EXISTS (
            SELECT 1 FROM public.source_reviews AS guard_review
            WHERE guard_review.source_id = {source}.source_id
              AND guard_review.reading_id IS NULL
              AND guard_review.status = '{OTHER_PERSON_REVIEW_STATUS}'
              AND nullif(trim(guard_review.reviewer), '') IS NOT NULL
              AND guard_review.details->>'basis' = '{GUARD_REVIEW_BASIS}'
              AND guard_review.details->>'scope' = 'entire_source'
              AND guard_review.details->>'subject_guard' = 'other_person'
              AND guard_review.details->>'original_sha256' = {source}.sha256
              AND guard_review.details->>'evidence_sha256' ~ '^[0-9a-f]{{64}}$'
        ) THEN 'other_person' ELSE {source}.metadata->>'subject_guard' END
    )"""


def source_is_other_person(source: dict) -> bool:
    """Read the effective guard when available, with old snapshots as a fallback."""
    guard = source.get("effective_subject_guard", (source.get("metadata") or {}).get("subject_guard"))
    return isinstance(guard, str) and guard.strip().casefold() == "other_person"
