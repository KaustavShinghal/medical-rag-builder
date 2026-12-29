"""Native PostgreSQL OCR matching with anchored, provisional subject associations."""
from __future__ import annotations

from typing import Any, Literal, get_args

import psycopg

from .source_guard import effective_subject_guard_sql


OCRSubject = Literal["any", "patient", "relative", "reference", "other_person", "unresolved", "unknown", "mixed"]
OCRUncertainty = Literal[
    "any", "recorded", "page_unknown", "field_unknown", "unprocessed", "unmatched", "provisional",
]
OCR_SUBJECTS = frozenset(get_args(OCRSubject))
OCR_UNCERTAINTIES = frozenset(get_args(OCRUncertainty))
SUBJECT_EVIDENCE = OCR_SUBJECTS - {"any", "unknown", "mixed"}
CONFIRMED_VERIFICATIONS = ("human_confirmed", "independent_image", "independently_confirmed", "verified")
TYPED_ASSOCIATION_LIMIT = 5
_SOURCE_GUARD = effective_subject_guard_sql("s")


def fetch_ocr_matches(
    conn: psycopg.Connection,
    query: str,
    pattern: str,
    *,
    eligible_only: bool,
    untyped_only: bool,
    limit: int,
    after: tuple[int, str, int] | None,
) -> list[dict[str, Any]]:
    """Read one bounded block of OCR occurrences before evidence filtering."""
    return conn.execute(
        f"""
        WITH lexical AS (
            SELECT plainto_tsquery('simple', %(query)s) AS terms
        ), candidate_readings AS MATERIALIZED (
            SELECT r.reading_id, r.source_id, r.text, r.is_primary, r.page_confidence,
                   r.uncertainty AS reading_uncertainty, s.capture_index, s.original_filename,
                   s.source_class, s.outcome, s.eligible, s.document_id, s.sha256,
                   s.original_state, {_SOURCE_GUARD} AS subject_guard,
                   CASE WHEN (s.capture_index, r.reading_id) = (%(capture)s, %(reading)s)
                        THEN %(position)s + 1 ELSE 1 END AS position
            FROM readings r
            JOIN source_pages s USING (source_id)
            CROSS JOIN lexical
            WHERE (NOT %(eligible_only)s OR s.eligible)
              AND (NOT %(untyped_only)s OR NOT EXISTS (
                  SELECT 1 FROM current_assertions a WHERE a.source_id = s.source_id))
              AND (%(capture)s::integer IS NULL OR
                   (s.capture_index, r.reading_id) >= (%(capture)s, %(reading)s))
              AND to_tsvector('simple', r.text) @@ lexical.terms
              AND r.text ~* %(pattern)s
              AND (coalesce(s.capture_index <> %(capture)s OR r.reading_id <> %(reading)s, true)
                   OR regexp_instr(r.text, %(pattern)s, %(position)s + 1, 1, 0, 'i') > 0)
            ORDER BY s.capture_index, r.reading_id
            LIMIT %(limit)s
        ), hits AS MATERIALIZED (
            SELECT cr.*, occurrence,
                   regexp_instr(cr.text, %(pattern)s, cr.position, occurrence, 0, 'i') AS start_pos,
                   regexp_instr(cr.text, %(pattern)s, cr.position, occurrence, 1, 'i') AS end_pos
            FROM candidate_readings cr
            CROSS JOIN LATERAL generate_series(
                1, least(regexp_count(cr.text, %(pattern)s, cr.position, 'i'), %(limit)s)
            ) AS occurrence
            ORDER BY cr.capture_index, cr.reading_id, occurrence
            LIMIT %(limit)s
        ), typed AS MATERIALIZED (
            SELECT a.assertion_id, a.revision, a.source_id, a.reading_id,
                   a.subject, a.kind, a.status, a.verification, a.field_confidence,
                   a.details->'uncertainty' AS field_uncertainty,
                   (a.anchor->>'char_start')::integer AS char_start,
                   (a.anchor->>'char_end')::integer AS char_end
            FROM current_assertions a
            WHERE a.source_id IN (SELECT source_id FROM hits)
        ), source_typed AS (
            SELECT source_id, count(*) AS assertions FROM typed GROUP BY source_id
        )
        SELECT h.reading_id, h.source_id, h.is_primary, h.page_confidence, h.reading_uncertainty,
               h.capture_index, h.original_filename, h.source_class, h.outcome, h.eligible,
               h.document_id, h.sha256 AS original_sha256, h.original_state, h.subject_guard,
               encode(sha256(convert_to(h.text, 'UTF8')), 'hex') AS reading_sha256,
               h.start_pos - 1 AS char_start, h.end_pos - 1 AS char_end,
               substring((h.text || '') FROM h.start_pos FOR least(h.end_pos - h.start_pos, 450)) AS matched_text,
               h.end_pos - h.start_pos > 450 AS matched_text_truncated,
               greatest(0, h.start_pos - 161) AS excerpt_char_start,
               substring((h.text || '') FROM greatest(1, h.start_pos - 160)
                         FOR least(800, h.end_pos - h.start_pos + 320)) AS excerpt,
               coalesce(st.assertions, 0) AS source_typed_assertions,
               linked.assertion_count, linked.subjects, linked.field_score_unknown,
               linked.recorded_field_uncertainty, linked.provisional_typed, linked.associations
        FROM hits h
        LEFT JOIN source_typed st ON st.source_id = h.source_id
        LEFT JOIN LATERAL (
            SELECT count(*) AS assertion_count,
                   array_agg(DISTINCT lower(trim(a.subject))) AS subjects,
                   bool_or(a.field_confidence IS NULL) AS field_score_unknown,
                   bool_or(a.field_uncertainty NOT IN ('null', '{{}}', '[]', '""', 'false'))
                      AS recorded_field_uncertainty,
                   bool_or(a.verification <> ALL(%(confirmed)s)) AS provisional_typed,
                   (array_agg(jsonb_build_object(
                       'assertion_id', a.assertion_id, 'revision', a.revision,
                       'subject', a.subject, 'kind', a.kind, 'status', a.status,
                       'field_confidence', a.field_confidence::text, 'verification', a.verification,
                       'anchor', jsonb_build_object('char_start', a.char_start, 'char_end', a.char_end)
                   ) ORDER BY a.assertion_id, a.revision))[1:%(association_limit)s] AS associations
            FROM typed a
            WHERE a.reading_id = h.reading_id
              AND a.char_start <= h.start_pos - 1 AND a.char_end >= h.end_pos - 1
        ) linked ON true
        ORDER BY h.capture_index, h.reading_id, h.occurrence
        """,
        {
            "query": query, "pattern": pattern, "eligible_only": eligible_only, "untyped_only": untyped_only,
            "limit": limit,
            "capture": after[0] if after else None, "reading": after[1] if after else None,
            "position": after[2] if after else 0, "confirmed": list(CONFIRMED_VERIFICATIONS),
            "association_limit": TYPED_ASSOCIATION_LIMIT,
        },
    ).fetchall()


def ocr_subject(guard: str | None, evidence: list[str] | None) -> dict[str, Any]:
    subjects = {subject if subject in SUBJECT_EVIDENCE else "unknown" for subject in evidence or []}
    normalized_guard = guard.strip().lower() if isinstance(guard, str) else None
    recognized = normalized_guard if normalized_guard in SUBJECT_EVIDENCE else None
    if recognized is not None:
        conflict = subjects - {recognized, "unresolved", "unknown"}
        resolved = "mixed" if conflict else recognized
        basis = "guard_assertion_conflict" if conflict else "explicit_source_guard"
    elif guard is not None:
        resolved, basis = "unknown", "unrecognized_source_guard"
    elif len(subjects) > 1:
        resolved, basis = "mixed", "overlapping_typed_assertions"
    elif subjects:
        resolved, basis = next(iter(subjects)), "overlapping_typed_assertions"
    else:
        resolved, basis = "unknown", "no_subject_evidence"
    return {
        "subject": resolved, "basis": basis, "source_guard": recognized,
        "overlapping_assertion_subjects": sorted(subjects),
    }


def ocr_uncertainty(row: dict[str, Any]) -> dict[str, Any]:
    if row["assertion_count"] == 0:
        field_status = "unassessed"
    elif row["field_score_unknown"]:
        field_status = "missing_scores"
    else:
        field_status = "scores_recorded"
    return {
        "page_score_missing": row["page_confidence"] is None,
        "page_uncertainty_recorded": bool(row["reading_uncertainty"]),
        "field_score_status": field_status,
        "field_uncertainty_recorded": bool(row["recorded_field_uncertainty"]),
        "no_current_source_assertions": row["source_typed_assertions"] == 0,
        "no_overlapping_assertions": row["assertion_count"] == 0,
        "overlapping_provisional_assertions": bool(row["provisional_typed"]),
    }


def uncertainty_matches(request: OCRUncertainty, flags: dict[str, Any]) -> bool:
    return {
        "any": True,
        "recorded": flags["page_uncertainty_recorded"] or flags["field_uncertainty_recorded"],
        "page_unknown": flags["page_score_missing"],
        "field_unknown": flags["field_score_status"] != "scores_recorded",
        "unprocessed": flags["no_current_source_assertions"],
        "unmatched": flags["no_overlapping_assertions"],
        "provisional": flags["no_overlapping_assertions"] or flags["overlapping_provisional_assertions"],
    }[request]


def ocr_item(row: dict[str, Any], subject: dict[str, Any], uncertainty: dict[str, Any]) -> dict[str, Any]:
    source_id, reading_id = row["source_id"], row["reading_id"]
    start = row["excerpt_char_start"]
    excerpt = row["excerpt"]
    excerpt_scope = "ocr_context"
    associations = row["associations"] or []
    if (
        subject["basis"] == "overlapping_typed_assertions"
        and subject["subject"] in SUBJECT_EVIDENCE and associations
    ):
        anchors = [item["anchor"] for item in associations]
        left = max(start, min(anchor["char_start"] for anchor in anchors))
        right = min(start + len(excerpt), max(anchor["char_end"] for anchor in anchors))
        excerpt = excerpt[left - start:right - start]
        start = left
        excerpt_scope = "overlapping_typed_span"
    links = {
        "get_source": {"source_id": source_id},
        "get_reading": {
            "source_id": source_id, "reading_id": reading_id,
            "text_offset": start, "text_limit": len(excerpt),
        },
    }
    if row["original_state"] == "available" and row["original_sha256"]:
        links["get_original"] = {"source_id": source_id}
    return {
        **{
            key: row[key] for key in (
                "source_id", "reading_id", "original_filename", "capture_index", "source_class",
                "outcome", "eligible", "document_id", "original_state", "original_sha256",
                "reading_sha256", "is_primary", "page_confidence", "reading_uncertainty",
                "matched_text", "matched_text_truncated", "source_typed_assertions",
            )
        },
        "anchor": {"char_start": row["char_start"], "char_end": row["char_end"]},
        "excerpt": excerpt,
        "excerpt_anchor": {"char_start": start, "char_end": start + len(excerpt)},
        "excerpt_scope": excerpt_scope,
        "evidence_status": "provisional_ocr",
        "subject_association": subject, "uncertainty": uncertainty,
        "typed_associations": associations,
        "typed_association_count": row["assertion_count"],
        "typed_associations_truncated": row["assertion_count"] > TYPED_ASSOCIATION_LIMIT,
        "links": links,
    }
