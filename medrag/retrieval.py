"""Read-only source evidence queries and exact, full-dimension dense retrieval."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import re
import tarfile
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import psycopg
from llama_index.core.schema import TextNode
from pgvector import Vector
from psycopg import sql
from psycopg.rows import dict_row

from .source_guard import effective_subject_guard_sql
from .ocr_search import (
    CONFIRMED_VERIFICATIONS,
    OCR_SUBJECTS,
    OCR_UNCERTAINTIES,
    OCRSubject,
    OCRUncertainty,
    fetch_ocr_matches,
    ocr_item,
    ocr_subject,
    ocr_uncertainty,
    uncertainty_matches,
)


NarrativeSubject = Literal["patient", "any"]
VerificationScope = Literal["confirmed", "review"]
SourceCoverage = Literal["all", "untyped"]

EMBEDDING_DIMENSIONS = 3072
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-large"
MAX_ORIGINAL_BYTES = 32 * 1024 * 1024
MAX_EVIDENCE_CHARS = 16_000
DEFAULT_DATE_ROLES = ("event", "specimen", "result", "consultation", "historical", "start", "stop")
OBSERVATION_DATE_ROLES = ("specimen", "event", "result", "consultation", "historical")
MEDICATION_DATE_ROLES = ("event", "consultation", "historical", "start", "stop")
_SOURCE_GUARD = effective_subject_guard_sql("s")
_NEIGHBOR_GUARD = effective_subject_guard_sql("candidate")
SOURCE_COLUMNS = f"""
    s.source_id, s.original_filename, s.capture_index, s.sha256, s.relative_path,
    s.archive_member, s.original_state, s.source_class, s.outcome, s.eligible,
    s.document_id, s.metadata, {_SOURCE_GUARD} AS effective_subject_guard
"""
DATE_FIELDS = """
    d.role, d.raw_date, d.start_date, d.end_date, d.precision, d.inference
"""


def _embedding_chunk_table_exists(conn: psycopg.Connection) -> bool:
    return conn.execute(
        "SELECT to_regclass('public.record_embedding_chunks') IS NOT NULL AS present"
    ).fetchone()["present"]


def _embedding_index_rows(conn: psycopg.Connection) -> sql.Composed | sql.SQL:
    rows = sql.SQL("SELECT reading_id, false AS is_chunk FROM public.record_embeddings")
    if _embedding_chunk_table_exists(conn):
        return rows + sql.SQL(" UNION ALL SELECT reading_id, true FROM public.record_embedding_chunks")
    return rows


class RetrievalInputError(ValueError):
    """An invalid, bounded evidence query."""


class OriginalUnavailable(LookupError):
    """The original cannot be read and verified from the private source store."""


def _json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        # Strings retain precision for values and confidence assessments.
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(item) for item in value]
    return value


def _bounded_text(value: str, max_length: int, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or "\x00" in value:
        raise RetrievalInputError(f"Invalid {label}.")
    return value


def _bounded_int(value: int, minimum: int, maximum: int, label: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise RetrievalInputError(f"Invalid {label}.")
    return value


def _as_date(value: date | str | None) -> date | None:
    if value is None or type(value) is date:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise RetrievalInputError("Invalid date filter.")


def _cursor_scope(*values: Any) -> str:
    payload = json.dumps(_json_safe(values), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _encode_cursor(scope: str, key: Sequence[Any]) -> str:
    raw = json.dumps([scope, _json_safe(key)], ensure_ascii=False, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(
    cursor: str | None, scope: str, key_types: tuple[type, ...]
) -> tuple[Any, ...] | None:
    if cursor is None:
        return None
    try:
        _bounded_text(cursor, 4096, "cursor")
        decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        cursor_scope, key = json.loads(decoded)
        if (
            cursor_scope != scope or not isinstance(key, list) or len(key) != len(key_types)
            or any(type(value) is not expected for value, expected in zip(key, key_types))
            or any(isinstance(value, str) and "\x00" in value for value in key)
            or any(isinstance(value, int) and not 0 <= value <= 2_147_483_647 for value in key)
        ):
            raise ValueError
        return tuple(key)
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        raise RetrievalInputError("Invalid cursor for this query.") from None


def _vector_text(values: Sequence[float]) -> str:
    try:
        components = [float(value) for value in values]
        if len(components) != EMBEDDING_DIMENSIONS or not all(map(math.isfinite, components)):
            raise ValueError
        vector = Vector(components)
        if not any(vector.to_list()) or not all(map(math.isfinite, vector.to_list())):
            raise ValueError
        return vector.to_text()
    except (TypeError, ValueError, OverflowError):
        raise RetrievalInputError("Invalid full-dimensional cosine embedding.") from None


def put_embedding(
    conn: psycopg.Connection, reading_id: str, model: str, vector: Sequence[float], input_sha256: str
) -> bool:
    """Persist one full-dimensional embedding in the caller's transaction."""
    _bounded_text(reading_id, 1024, "reading identifier")
    _bounded_text(model, 256, "embedding model")
    if not isinstance(input_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", input_sha256):
        raise RetrievalInputError("Invalid embedding input hash.")
    result = conn.execute(
        """
        INSERT INTO record_embeddings (reading_id, model, embedding, input_sha256)
        VALUES (%s, %s, %s::vector, %s)
        ON CONFLICT (reading_id) DO UPDATE
        SET model = EXCLUDED.model, embedding = EXCLUDED.embedding, input_sha256 = EXCLUDED.input_sha256
        WHERE record_embeddings.model IS DISTINCT FROM EXCLUDED.model
           OR record_embeddings.input_sha256 IS DISTINCT FROM EXCLUDED.input_sha256
           OR record_embeddings.embedding IS DISTINCT FROM EXCLUDED.embedding
        """,
        (reading_id, model, _vector_text(vector), input_sha256),
    )
    return result.rowcount > 0


def open_source_original(
    private_root: Path, source: Mapping[str, Any], *, max_bytes: int = MAX_ORIGINAL_BYTES
) -> bytes:
    """Reopen a source by its stored locator and verify its immutable hash."""
    from .storage import open_original

    _bounded_int(max_bytes, 1, MAX_ORIGINAL_BYTES, "original byte limit")
    locator = source.get("relative_path")
    member = source.get("archive_member")
    digest = source.get("sha256")
    if source.get("original_state") != "available" or not isinstance(locator, str) or not digest:
        raise OriginalUnavailable("Verified original is unavailable.")
    try:
        with open_original(private_root, locator, member) as original:
            data = original.read(max_bytes + 1)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile, RuntimeError):
        raise OriginalUnavailable("Verified original is unavailable.") from None
    if len(data) > max_bytes:
        raise OriginalUnavailable("Original exceeds the evidence byte limit.")
    if not isinstance(digest, str) or hashlib.sha256(data).hexdigest() != digest:
        raise OriginalUnavailable("Original hash verification failed.")
    return data


class LocalBGEReranker:
    """Optional cross-encoder loaded from an already present model directory."""

    def __init__(self, model_path: str | Path):
        path = Path(model_path).resolve(strict=True)
        if not path.is_dir():
            raise RetrievalInputError("The local reranker must be a model directory.")
        try:
            from sentence_transformers import CrossEncoder
        except ImportError:
            raise RuntimeError("Local reranking requires sentence-transformers.") from None
        self._model = CrossEncoder(
            str(path), local_files_only=True, trust_remote_code=False, device="cpu", max_length=512
        )

    def __call__(self, query: str, texts: Sequence[str]) -> list[float]:
        pairs = [(query, item) for item in texts]
        prediction = self._model.predict(pairs, batch_size=8, show_progress_bar=False)
        return [float(score) for score in prediction]


def _term_pattern(terms: Sequence[str]) -> str:
    expressions = set()
    special = r"\.^$|?*+()[]{}"
    for term in terms:
        fragments = []
        for word in term.split():
            fragments.append("".join("\\" + char if char in special else char for char in word))
        if fragments:
            expressions.add("[[:space:]]+".join(fragments))
    if not expressions:
        return r"(?!)"
    alternation = "|".join(sorted(expressions, key=lambda item: (-len(item), item)))
    return r"(?<![[:alnum:]_])(?:" + alternation + r")(?![[:alnum:]_])"


def _as_anchored_assertion(item: dict[str, Any]) -> dict[str, Any]:
    excerpt = item["excerpt"]
    if len(excerpt) > MAX_EVIDENCE_CHARS:
        item["excerpt"] = excerpt[:MAX_EVIDENCE_CHARS]
        item["excerpt_truncated"] = True
    return _json_safe(item)


def _discovery_links(item: dict[str, Any]) -> dict[str, Any]:
    links = {"get_source": {"source_id": item["source_id"]}}
    if item["original_state"] == "available" and (item.get("original_sha256") or item.get("sha256")):
        links["get_original"] = {"source_id": item["source_id"]}
    anchor = item.get("anchor")
    if anchor and anchor["char_end"] > anchor["char_start"]:
        links["get_reading"] = {
            "source_id": item["source_id"], "reading_id": item["reading_id"],
            "text_offset": anchor["char_start"], "text_limit": anchor["char_end"] - anchor["char_start"],
        }
    return links


class Repository:
    """Bounded evidence reads from a PostgreSQL reader connection."""

    def __init__(
        self,
        dsn: str,
        *,
        query_embedder: Callable[[str], Sequence[float] | None] | None = None,
        embedding_model: str | None = DEFAULT_EMBEDDING_MODEL,
        reranker: Callable[[str, Sequence[str]], Sequence[float]] | None = None,
        route_verified_findings: bool = True,
    ):
        self.dsn = _bounded_text(dsn, 16_384, "database connection")
        self.query_embedder = query_embedder
        if embedding_model is None and query_embedder is not None:
            raise ValueError("An embedding model is required when supplying a query encoder.")
        self.embedding_model = (_bounded_text(embedding_model, 256, "embedding model")
                                if embedding_model is not None else None)
        self.reranker = reranker
        self.route_verified_findings = route_verified_findings

    @contextmanager
    def _read(self) -> Iterator[psycopg.Connection]:
        with psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5) as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                conn.execute("SET LOCAL statement_timeout = '15s'")
                yield conn

    @staticmethod
    def _coverage(conn: psycopg.Connection) -> dict[str, Any]:
        rows = conn.execute(
            sql.SQL("""
            WITH vector_rows AS (
                {vector_rows}
            ), vector_by_reading AS (
                SELECT reading_id, count(*) FILTER (WHERE is_chunk) AS chunks
                FROM vector_rows GROUP BY reading_id
            ), indexed AS (
                SELECT source_id, count(*) AS readings, count(e.reading_id) AS embeddings,
                       coalesce(sum(e.chunks), 0)::bigint AS embedding_chunks
                FROM readings AS r LEFT JOIN vector_by_reading AS e USING (reading_id)
                GROUP BY source_id
            ), extracted AS (
                SELECT source_id, count(*) AS assertions FROM current_assertions GROUP BY source_id
            )
            SELECT s.source_class, s.outcome, s.eligible, s.original_state,
                   count(*) AS sources,
                   count(i.source_id) AS sources_with_readings,
                   count(*) FILTER (WHERE i.source_id IS NULL) AS sources_without_readings,
                   count(a.source_id) AS sources_with_assertions,
                   count(*) FILTER (WHERE a.source_id IS NULL) AS sources_without_assertions,
                   count(i.source_id) FILTER (WHERE a.source_id IS NULL) AS untyped_sources_with_readings,
                   coalesce(sum(i.readings) FILTER (WHERE a.source_id IS NULL), 0)::bigint AS untyped_readings,
                   coalesce(sum(i.readings), 0)::bigint AS readings,
                   coalesce(sum(i.embeddings), 0)::bigint AS embeddings,
                   coalesce(sum(i.embedding_chunks), 0)::bigint AS embedding_chunks,
                   coalesce(sum(a.assertions), 0)::bigint AS assertions
            FROM source_pages AS s
            LEFT JOIN indexed AS i USING (source_id)
            LEFT JOIN extracted AS a USING (source_id)
            GROUP BY s.source_class, s.outcome, s.eligible, s.original_state
            ORDER BY s.source_class, s.outcome, s.eligible, s.original_state
            """).format(vector_rows=_embedding_index_rows(conn), subject_guard=sql.SQL(_SOURCE_GUARD))
        ).fetchall()
        groups = conn.execute(
            """
            SELECT count(*) FILTER (WHERE g.provisional) AS provisional_group_links,
                   count(*) FILTER (WHERE related.source_id IS NULL) AS unresolved_group_links
            FROM group_links g LEFT JOIN source_pages related ON related.source_id = g.related_source_id
            """
        ).fetchone()
        typed = conn.execute(
            f"""
            WITH scoped AS (
                SELECT a.source_id, lower(trim(a.subject)) AS subject,
                       a.verification = ANY(%s) AS verified,
                       lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person' AS patient_allowed
                FROM current_assertions a JOIN source_pages s USING (source_id)
                WHERE s.eligible
            )
            SELECT count(*) AS entries, count(DISTINCT source_id) AS sources_with_entries,
                   count(*) FILTER (WHERE verified) AS verified_entries,
                   count(DISTINCT source_id) FILTER (WHERE verified) AS sources_with_verified_entries,
                   count(*) FILTER (WHERE NOT verified) AS review_only_entries,
                   count(*) FILTER (WHERE subject = 'unresolved') AS unresolved_entries,
                   count(*) FILTER (WHERE subject = 'unresolved' AND verified) AS verified_unresolved_entries,
                   count(*) FILTER (WHERE subject = 'patient' AND verified AND patient_allowed) AS confirmed_patient_entries,
                   count(DISTINCT source_id) FILTER (WHERE subject = 'patient' AND verified AND patient_allowed)
                       AS sources_with_confirmed_patient_entries
            FROM scoped
            """,
            (list(CONFIRMED_VERIFICATIONS),),
        ).fetchone()
        return {
            "total_sources": sum(row["sources"] for row in rows),
            "eligible_sources": sum(row["sources"] for row in rows if row["eligible"]),
            "readings_with_embeddings": sum(row["embeddings"] for row in rows),
            "embedding_chunks": sum(row["embedding_chunks"] for row in rows),
            "eligible_without_readings": sum(
                row["sources_without_readings"] for row in rows if row["eligible"]
            ),
            "eligible_without_assertions": sum(
                row["sources_without_assertions"] for row in rows if row["eligible"]
            ),
            "eligible_missing_originals": sum(
                row["sources"] for row in rows if row["eligible"] and row["original_state"] != "available"
            ),
            **groups,
            "typed_coverage": typed,
            "dispositions": rows,
        }

    @staticmethod
    def _source_page(
        conn: psycopg.Connection, limit: int, cursor: str | None, eligible_only: bool,
        source_coverage: SourceCoverage = "all",
    ) -> dict[str, Any]:
        scope = _cursor_scope("source-pages", eligible_only, source_coverage)
        after = _decode_cursor(cursor, scope, (int,))
        rows = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS},
                   EXISTS (SELECT 1 FROM readings r WHERE r.source_id = s.source_id) AS has_readings,
                   EXISTS (SELECT 1 FROM current_assertions a WHERE a.source_id = s.source_id)
                      AS has_assertions
            FROM source_pages s
            WHERE (%s::integer IS NULL OR s.capture_index > %s)
              AND (NOT %s OR s.eligible)
              AND (NOT %s OR NOT EXISTS (
                  SELECT 1 FROM current_assertions a WHERE a.source_id = s.source_id))
            ORDER BY s.capture_index
            LIMIT %s
            """,
            (after[0] if after else None, after[0] if after else None, eligible_only,
             source_coverage == "untyped", limit + 1),
        ).fetchall()
        items = rows[:limit]
        for item in items:
            item["links"] = _discovery_links(item)
        return {
            "items": _json_safe(items),
            "truncated": len(rows) > limit,
            "next_cursor": _encode_cursor(scope, [items[-1]["capture_index"]]) if len(rows) > limit else None,
        }

    def scan_sources(
        self, *, limit: int = 100, cursor: str | None = None, eligible_only: bool = True,
        source_coverage: SourceCoverage = "all",
    ) -> dict[str, Any]:
        _bounded_int(limit, 1, 100, "source limit")
        if type(eligible_only) is not bool:
            raise RetrievalInputError("Invalid eligibility filter.")
        if source_coverage not in ("all", "untyped"):
            raise RetrievalInputError("Invalid source coverage filter.")
        with self._read() as conn:
            return {
                **self._source_page(conn, limit, cursor, eligible_only, source_coverage),
                "source_coverage": source_coverage,
                "coverage": self._coverage(conn),
            }

    def get_coverage(self, *, limit: int = 100, cursor: str | None = None) -> dict[str, Any]:
        _bounded_int(limit, 1, 100, "source limit")
        with self._read() as conn:
            return {
                **self._coverage(conn),
                **self._source_page(conn, limit, cursor, eligible_only=False),
            }

    @staticmethod
    def _concept_terms(conn: psycopg.Connection, concept: str) -> tuple[list[str], list[str]]:
        from .measurements import clinical_search_aliases

        rows = conn.execute(
            """
            WITH matching_concepts AS (
                SELECT lower(concept) AS concept FROM concept_aliases
                WHERE lower(alias) = lower(%s) OR lower(concept) = lower(%s)
                UNION SELECT lower(%s)
            )
            SELECT ca.concept, ca.alias
            FROM concept_aliases ca JOIN matching_concepts mc ON lower(ca.concept) = mc.concept
            ORDER BY ca.concept, ca.alias
            """,
            (concept, concept, concept),
        ).fetchall()
        canonical = {row["concept"].lower() for row in rows} or {concept.lower()}
        aliases = clinical_search_aliases(concept)
        terms = {concept, *(row["concept"] for row in rows), *(row["alias"] for row in rows), *aliases}
        canonical.update(aliases)
        return sorted(canonical), sorted(terms)

    def get_concept_aliases(self, concept: str) -> list[str]:
        concept = _bounded_text(concept, 256, "concept").strip()
        with self._read() as conn:
            return self._concept_terms(conn, concept)[1]

    @staticmethod
    def _date_map(
        conn: psycopg.Connection, items: Sequence[Mapping[str, Any]],
    ) -> dict[tuple[str, int], list[dict[str, Any]]]:
        if not items:
            return {}
        rows = conn.execute(
            f"""
            SELECT d.assertion_id, d.revision, {DATE_FIELDS}
            FROM assertion_dates d
            JOIN unnest(%s::text[], %s::integer[]) AS key(assertion_id, revision)
              USING (assertion_id, revision)
            ORDER BY d.assertion_id, d.revision, d.role, d.date_index
            """,
            ([item["assertion_id"] for item in items], [item["revision"] for item in items]),
        ).fetchall()
        dates = defaultdict(list)
        for row in rows:
            key = row.pop("assertion_id"), row.pop("revision")
            dates[key].append(row)
        return dates

    @classmethod
    def _attach_dates(
        cls, conn: psycopg.Connection, items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        dates = cls._date_map(conn, items)
        for item in items:
            item["dates"] = dates.get((item["assertion_id"], item["revision"]), [])
        return [_as_anchored_assertion(item) for item in items]

    def get_timeline(
        self, concept: str | None = None, *, limit: int = 25, cursor: str | None = None,
        subject: str = "patient", date_from: date | str | None = None,
        date_to: date | str | None = None, date_role: str | None = None,
        include_raw_mentions: bool = False, raw_cursor: str | None = None,
        verification_scope: VerificationScope | None = None,
    ) -> dict[str, Any]:
        return self._exact(
            None, DEFAULT_DATE_ROLES, concept, limit, cursor, subject,
            date_from, date_to, date_role, include_raw_mentions, raw_cursor, verification_scope
        )

    def get_observations(
        self, concept: str | None = None, *, limit: int = 25, cursor: str | None = None,
        subject: str = "patient", date_from: date | str | None = None,
        date_to: date | str | None = None, date_role: str | None = None,
        include_raw_mentions: bool = False, raw_cursor: str | None = None,
        verification_scope: VerificationScope | None = None,
    ) -> dict[str, Any]:
        return self._exact(
            "observation", OBSERVATION_DATE_ROLES, concept, limit, cursor, subject,
            date_from, date_to, date_role, include_raw_mentions, raw_cursor, verification_scope
        )

    def get_medication_history(
        self, concept: str | None = None, *, limit: int = 25, cursor: str | None = None,
        subject: str = "patient", date_from: date | str | None = None,
        date_to: date | str | None = None, date_role: str | None = None,
        include_raw_mentions: bool = False, raw_cursor: str | None = None,
        verification_scope: VerificationScope | None = None,
    ) -> dict[str, Any]:
        return self._exact(
            "medication", MEDICATION_DATE_ROLES, concept, limit, cursor, subject,
            date_from, date_to, date_role, include_raw_mentions, raw_cursor, verification_scope
        )

    def get_measurements(
        self, concept: str, *, limit: int = 25, cursor: str | None = None,
        subject: str = "patient", date_role: str | None = None,
        date_from: date | str | None = None, date_to: date | str | None = None,
        verification_scope: VerificationScope = "confirmed", include_raw_mentions: bool = False,
        raw_cursor: str | None = None,
    ) -> dict[str, Any]:
        return self._exact(
            ("lab_result", "observation"), OBSERVATION_DATE_ROLES, concept, limit, cursor,
            subject, date_from, date_to, date_role, include_raw_mentions, raw_cursor, verification_scope
        )

    def _exact(
        self, kind: str | tuple[str, ...] | None, default_roles: Sequence[str], concept: str | None, limit: int,
        cursor: str | None, subject: str, date_from: date | str | None, date_to: date | str | None,
        date_role: str | None, include_raw_mentions: bool, raw_cursor: str | None,
        verification_scope: VerificationScope | None,
    ) -> dict[str, Any]:
        _bounded_int(limit, 1, 100, "result limit")
        subject = _bounded_text(subject, 64, "subject").strip().lower()
        if verification_scope not in (None, "confirmed", "review"):
            raise RetrievalInputError("Invalid verification scope.")
        if verification_scope == "confirmed" and include_raw_mentions:
            raise RetrievalInputError("Raw mentions require an evidence review request.")
        confirmed_only = verification_scope == "confirmed" or verification_scope is None and subject == "patient"
        if concept is not None:
            concept = _bounded_text(concept, 256, "concept").strip()
        if type(include_raw_mentions) is not bool:
            raise RetrievalInputError("Invalid raw enumeration flag.")
        if include_raw_mentions and concept is None:
            raise RetrievalInputError("Raw mention enumeration requires a concept.")
        if raw_cursor is not None and not include_raw_mentions:
            raise RetrievalInputError("Raw mention cursor requires raw enumeration.")
        date_from, date_to = _as_date(date_from), _as_date(date_to)
        if date_from is not None and date_to is not None and date_from > date_to:
            raise RetrievalInputError("Invalid date interval.")
        roles = list(default_roles)
        if date_role is not None:
            roles = [_bounded_text(date_role, 64, "date role").strip().lower()]
        scope = _cursor_scope("exact-date-precision", kind, concept, subject, roles, date_from, date_to,
                              date_role is not None, confirmed_only)
        after = _decode_cursor(cursor, scope, (bool, str, int, str, int, str))
        after_date = _as_date(after[1]) if after else None
        with self._read() as conn:
            canonical, terms = self._concept_terms(conn, concept) if concept else ([], [])
            if isinstance(kind, tuple) and concept is not None:
                from .measurements import measurement_aliases

                terms = sorted(set(terms) | measurement_aliases(terms))
                canonical = sorted(set(canonical) | {term.lower() for term in terms})
            matching_concepts = sorted({term.lower() for term in terms})
            rows = conn.execute(
                f"""
                WITH matches AS (
                    SELECT a.*, s.capture_index, s.original_filename, s.source_class,
                           r.page_confidence, r.uncertainty AS reading_uncertainty,
                           picked.start_date AS sort_date,
                           picked.end_date AS sort_end_date,
                           picked.role AS sort_role,
                           picked.precision AS sort_precision,
                           coalesce(picked.precision_rank, 5) AS precision_rank
                    FROM current_assertions a
                    JOIN source_pages s USING (source_id)
                    JOIN readings r USING (reading_id)
                    LEFT JOIN LATERAL (
                        SELECT d.start_date, d.end_date, d.role, d.precision,
                               CASE d.precision WHEN 'day' THEN 0 WHEN 'month' THEN 1
                                   WHEN 'year' THEN 2 WHEN 'range' THEN 3 ELSE 4 END AS precision_rank
                        FROM assertion_dates d
                        WHERE d.assertion_id = a.assertion_id AND d.revision = a.revision
                          AND d.role = ANY(%(roles)s)
                          AND d.start_date IS NOT NULL AND d.end_date IS NOT NULL
                          AND (%(date_from)s::date IS NULL OR d.end_date >= %(date_from)s)
                          AND (%(date_to)s::date IS NULL OR d.start_date <= %(date_to)s)
                        ORDER BY array_position(%(roles)s, d.role), d.start_date,
                                 precision_rank, d.end_date, d.date_index
                        LIMIT 1
                    ) picked ON true
                    WHERE s.eligible AND lower(a.subject) = %(subject)s
                      AND (NOT %(confirmed_only)s OR a.verification = ANY(%(confirmed)s))
                      AND (%(subject)s <> 'patient' OR
                           lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person')
                      AND (%(kinds)s::text[] IS NULL OR a.kind = ANY(%(kinds)s))
                      AND (%(unfiltered)s OR lower(a.concept) = ANY(%(concepts)s))
                      AND (NOT %(role_filter)s OR EXISTS (
                          SELECT 1 FROM assertion_dates d
                          WHERE d.assertion_id = a.assertion_id AND d.revision = a.revision
                            AND d.role = ANY(%(roles)s)))
                      AND (%(undated_ok)s OR picked.start_date IS NOT NULL)
                )
                SELECT * FROM matches
                WHERE (%(after_date)s::date IS NULL OR
                      (sort_date IS NULL, coalesce(sort_date, '9999-12-31'::date), precision_rank,
                       coalesce(sort_end_date, '9999-12-31'::date), capture_index, assertion_id)
                      > (%(after_undated)s, %(after_date)s, %(after_precision)s,
                         %(after_end)s, %(after_capture)s, %(after_id)s))
                ORDER BY sort_date NULLS LAST, precision_rank, sort_end_date NULLS LAST,
                         capture_index, assertion_id
                LIMIT %(limit)s
                """,
                {
                    "roles": roles, "date_from": date_from, "date_to": date_to,
                    "role_filter": date_role is not None,
                    "confirmed_only": confirmed_only, "confirmed": list(CONFIRMED_VERIFICATIONS),
                    "subject": subject, "kinds": list(kind) if isinstance(kind, tuple) else [kind] if kind else None,
                    "unfiltered": concept is None,
                    "concepts": matching_concepts, "undated_ok": date_from is None and date_to is None,
                    "after_date": after_date, "after_undated": after[0] if after else None,
                    "after_precision": after[2] if after else None,
                    "after_end": _as_date(after[3]) if after else None,
                    "after_capture": after[4] if after else None, "after_id": after[5] if after else None,
                    "limit": limit + 1,
                },
            ).fetchall()
            items = rows[:limit]
            next_cursor = None
            if len(rows) > limit:
                last = items[-1]
                next_cursor = _encode_cursor(
                    scope,
                    [
                        last["sort_date"] is None, last["sort_date"] or date.max,
                        last["precision_rank"], last["sort_end_date"] or date.max,
                        last["capture_index"], last["assertion_id"],
                    ],
                )
            for item in items:
                ordering_interval = {
                    "start_date": item.pop("sort_date"),
                    "end_date": item.pop("sort_end_date"),
                    "role": item.pop("sort_role"),
                    "precision": item.pop("sort_precision"),
                }
                item.pop("precision_rank")
                item["ordering_interval"] = ordering_interval if ordering_interval["role"] else None
            raw_mentions, next_raw_cursor = [], None
            if include_raw_mentions:
                raw_mentions, next_raw_cursor = self._raw_mentions(
                    conn, concept, matching_concepts, terms, limit, raw_cursor, patient_scope=subject == "patient"
                )
            return {
                "items": self._attach_dates(conn, items),
                "next_cursor": next_cursor,
                "truncated": next_cursor is not None,
                "coverage": self._coverage(conn),
                "verification_scope": "confirmed" if confirmed_only else "review",
                "result_scope": "evidence_review" if include_raw_mentions or not confirmed_only else "confirmed_typed",
                "raw_mentions": raw_mentions,
                "next_raw_cursor": next_raw_cursor,
                "raw_mentions_truncated": next_raw_cursor is not None,
                "raw_scope": (
                    "eligible_source_readings_all_dates_except_known_other_person"
                    if subject == "patient" else "eligible_source_readings_all_subjects_and_dates"
                ) if include_raw_mentions else None,
                "date_roles": roles,
                "canonical_concepts": canonical,
            }

    @staticmethod
    def _raw_mentions(
        conn: psycopg.Connection, concept: str, matching_concepts: list[str], terms: list[str],
        limit: int, cursor: str | None, *, patient_scope: bool,
    ) -> tuple[list[dict[str, Any]], str | None]:
        scope = _cursor_scope("raw-mentions", concept, matching_concepts, terms, patient_scope)
        after = _decode_cursor(cursor, scope, (int, str, int))
        if after:
            _bounded_int(after[2], 0, 2_147_483_646, "raw mention offset")
        rows = conn.execute(
            f"""
            WITH candidate_readings AS (
                SELECT r.reading_id, r.source_id, r.text, r.page_confidence,
                       s.capture_index, s.original_filename, {_SOURCE_GUARD} AS subject_guard,
                       CASE WHEN (s.capture_index, r.reading_id) = (%(capture)s, %(reading)s)
                            THEN %(position)s + 1 ELSE 1 END AS position
                FROM readings r JOIN source_pages s USING (source_id)
                WHERE s.eligible
                  AND (NOT %(patient_scope)s OR
                       lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person')
                  AND (%(capture)s::integer IS NULL OR
                       (s.capture_index, r.reading_id) >= (%(capture)s, %(reading)s))
                  AND r.text ~* %(pattern)s
                  AND (coalesce(s.capture_index <> %(capture)s OR r.reading_id <> %(reading)s, true)
                       OR regexp_instr(r.text, %(pattern)s, %(position)s + 1, 1, 0, 'i') > 0)
                ORDER BY s.capture_index, r.reading_id
                LIMIT %(limit)s
            ), matches AS (
                SELECT cr.*, occurrence,
                       regexp_instr(cr.text, %(pattern)s, cr.position, occurrence, 0, 'i') AS start_pos,
                       regexp_instr(cr.text, %(pattern)s, cr.position, occurrence, 1, 'i') AS end_pos
                FROM candidate_readings cr
                CROSS JOIN LATERAL generate_series(
                    1, least(regexp_count(cr.text, %(pattern)s, cr.position, 'i'), %(limit)s)
                ) AS occurrence
                ORDER BY cr.capture_index, cr.reading_id, occurrence
                LIMIT %(limit)s
            )
            SELECT m.reading_id, m.source_id, m.capture_index, m.original_filename, m.page_confidence,
                   m.subject_guard,
                   m.start_pos - 1 AS char_start, m.end_pos - 1 AS char_end,
                   substring((m.text || '') FROM m.start_pos FOR least(500, m.end_pos - m.start_pos)) AS mention,
                   m.end_pos - m.start_pos > 500 AS mention_truncated,
                   substring((m.text || '') FROM greatest(1, m.start_pos - 160)
                             FOR least(500, m.end_pos - m.start_pos + 320)) AS excerpt,
                   greatest(0, m.start_pos - 161) AS excerpt_char_start,
                   coalesce(link.evidence, '[]'::jsonb) AS matching_assertions,
                   (link.evidence IS NOT NULL) AS has_matching_assertion
            FROM matches m
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(to_jsonb(a) ORDER BY a.assertion_id) AS evidence
                FROM (
                    SELECT assertion_id, revision, subject, kind, status FROM current_assertions a
                    WHERE a.reading_id = m.reading_id AND lower(a.concept) = ANY(%(concepts)s)
                      AND (a.anchor->>'char_start')::integer < m.end_pos - 1
                      AND (a.anchor->>'char_end')::integer > m.start_pos - 1
                    ORDER BY a.assertion_id
                    LIMIT 10
                ) a
            ) link ON true
            ORDER BY m.capture_index, m.reading_id, m.occurrence
            """,
            {
                "pattern": _term_pattern(terms), "concepts": matching_concepts, "limit": limit + 1,
                "patient_scope": patient_scope,
                "capture": after[0] if after else None, "reading": after[1] if after else None,
                "position": after[2] if after else 0,
            },
        ).fetchall()
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = _encode_cursor(
                scope, [last["capture_index"], last["reading_id"], last["char_end"]]
            )
        for item in items:
            item["subject_association"] = ocr_subject(
                item.pop("subject_guard"), [row["subject"].strip().lower() for row in item["matching_assertions"]]
            )
        return _json_safe(items), next_cursor

    def get_source_scopes(self, source_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        """Get page-wide attribution before returning a reading or original page."""
        if not source_ids:
            return {}
        _bounded_int(len(source_ids), 1, 100, "source scope limit")
        for source_id in source_ids:
            _bounded_text(source_id, 1024, "source identifier")
        with self._read() as conn:
            rows = conn.execute(
                f"""
                SELECT {SOURCE_COLUMNS},
                       (SELECT r.reading_id FROM readings r WHERE r.source_id = s.source_id
                           ORDER BY r.is_primary DESC, r.reading_id LIMIT 1) AS preferred_reading_id,
                       EXISTS (SELECT 1 FROM current_assertions a WHERE a.source_id = s.source_id
                           AND lower(trim(a.subject)) = 'patient' AND a.verification = ANY(%s))
                           AS has_confirmed_patient_assertion,
                       EXISTS (SELECT 1 FROM current_assertions a WHERE a.source_id = s.source_id
                           AND lower(trim(a.subject)) IN ('other_person', 'mixed'))
                           AS has_other_person_assertion
                FROM source_pages s WHERE s.source_id = ANY(%s)
                """,
                (list(CONFIRMED_VERIFICATIONS), list(source_ids)),
            ).fetchall()
        return {row["source_id"]: _json_safe(row) for row in rows}

    @staticmethod
    def _original_relationships(conn, source_ids, limit, *, closed_scope=False):
        source_ids = list(source_ids)
        rows = conn.execute(
            """
                SELECT g.source_id, g.related_source_id, g.relation
                FROM group_links g
                JOIN source_pages original ON original.source_id = g.source_id
                JOIN source_pages related ON related.source_id = g.related_source_id
                WHERE ((g.source_id = ANY(%s) AND g.related_source_id = ANY(%s))
                       OR (NOT %s AND (g.source_id = ANY(%s) OR g.related_source_id = ANY(%s))))
                  AND NOT g.provisional
                  AND g.relation IN ('duplicate_representation', 'reviewed_continuation',
                                     'same_test_support', 'followup_context')
                  AND g.metadata->>'basis' = 'original_relationship_review_v1'
                  AND jsonb_typeof(g.metadata->'review_scope') = 'string'
                  AND length(trim(g.metadata->>'review_scope')) BETWEEN 1 AND 1000
                  AND g.metadata->'affects_outcome' = 'false'::jsonb
                  AND g.metadata->>'source_sha256' = original.sha256
                  AND g.metadata->>'related_sha256' = related.sha256
                  AND original.eligible AND related.eligible
                  AND original.original_state = 'available' AND related.original_state = 'available'
                ORDER BY original.capture_index, related.capture_index, g.relation
                LIMIT %s
            """,
            (source_ids, source_ids, closed_scope, source_ids, source_ids, limit + 1),
        ).fetchall()
        return {"items": rows[:limit], "truncated": len(rows) > limit}

    def get_original_relationships(self, source_ids: Sequence[str], *, limit: int = 20) -> dict[str, Any]:
        """Read bounded, original-backed relationships touching the given sources."""
        _bounded_int(limit, 1, 30, "relationship limit")
        if not source_ids:
            return {"items": [], "truncated": False}
        _bounded_int(len(source_ids), 1, 30, "relationship source limit")
        for source_id in source_ids:
            _bounded_text(source_id, 1024, "source identifier")
        with self._read() as conn:
            return self._original_relationships(conn, source_ids, limit)

    def get_history_material(self, assertion_ids: Sequence[str], *, max_literal_chars: int) -> dict[str, Any]:
        """Fetch policy-requested current findings and their literals in one read-only transaction."""
        _bounded_int(len(assertion_ids), 0, 2_000, "history scope size")
        _bounded_int(max_literal_chars, 1, MAX_EVIDENCE_CHARS, "history literal size")
        for assertion_id in assertion_ids:
            _bounded_text(assertion_id, 1024, "assertion identifier")
        with self._read() as conn:
            rows = conn.execute(
                f"""
                WITH mixed_sources AS MATERIALIZED (
                    SELECT DISTINCT source_id FROM current_assertions
                    WHERE lower(trim(subject)) IN ('other_person', 'mixed')
                )
                SELECT a.*, s.eligible, s.sha256, s.original_state,
                       s.metadata->'page_number' AS page_number, {_SOURCE_GUARD} AS effective_subject_guard,
                       (mixed_sources.source_id IS NOT NULL) AS has_other_person_assertion,
                       CASE WHEN p.last_pos - p.first_pos BETWEEN 1 AND %s
                            THEN substring(r.text FROM p.first_pos + 1 FOR p.last_pos - p.first_pos)
                       END AS anchor_literal
                FROM current_assertions a
                JOIN source_pages s USING (source_id)
                JOIN readings r USING (reading_id, source_id)
                LEFT JOIN mixed_sources ON mixed_sources.source_id = a.source_id
                CROSS JOIN LATERAL (SELECT
                    CASE WHEN a.anchor->>'char_start' ~ '^[0-9]{{1,9}}$'
                         THEN (a.anchor->>'char_start')::integer END,
                    CASE WHEN a.anchor->>'char_end' ~ '^[0-9]{{1,9}}$'
                         THEN (a.anchor->>'char_end')::integer END
                ) p(first_pos, last_pos)
                WHERE a.assertion_id = ANY(%s) AND lower(trim(a.subject)) = 'patient'
                  AND s.eligible AND a.verification = ANY(%s)
                  AND lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person'
                ORDER BY a.assertion_id
                """,
                (max_literal_chars, list(assertion_ids), list(CONFIRMED_VERIFICATIONS)),
            ).fetchall()
            sources = sorted({row["source_id"] for row in rows})
            linked = self._original_relationships(conn, sources, 2_000, closed_scope=True)
            coverage = self._coverage(conn)
            archive = {key: coverage[key] for key in (
                "total_sources", "eligible_sources", "eligible_without_readings", "eligible_without_assertions",
                "eligible_missing_originals", "provisional_group_links",
            )}
            archive["archive_confirmed_patient_assertions"] = coverage["typed_coverage"]["confirmed_patient_entries"]
            return {"items": self._attach_dates(conn, rows), "links": linked, "archive": archive}

    def get_assertion(self, assertion_id: str, *, revision: int | None = None) -> dict[str, Any]:
        _bounded_text(assertion_id, 1024, "assertion identifier")
        if revision is not None:
            _bounded_int(revision, 1, 2_147_483_647, "assertion revision")
        with self._read() as conn:
            item = conn.execute(
                """
                SELECT a.*, s.capture_index, s.original_filename, s.source_class,
                       r.page_confidence, r.uncertainty AS reading_uncertainty
                FROM assertions a
                JOIN source_pages s USING (source_id)
                JOIN readings r USING (reading_id)
                WHERE a.assertion_id = %s AND (%s::integer IS NULL OR a.revision = %s)
                ORDER BY a.revision DESC
                LIMIT 1
                """,
                (assertion_id, revision, revision),
            ).fetchone()
            if item is None:
                raise LookupError("Assertion is unavailable.")
            return self._attach_dates(conn, [item])[0]

    @staticmethod
    def _reading_chunks(
        conn: psycopg.Connection, source_id: str, limit: int,
        after_id: str | None, text_offset: int, text_limit: int, reading_id: str | None = None,
    ) -> list[dict[str, Any]]:
        # Materialize the whole PGLZ text before slicing. PostgreSQL can reject
        # a partial decompression ending inside a UTF-8 character.
        rows = conn.execute(
            """
            SELECT reading_id, source_id, is_primary, page_confidence, uncertainty, created_at,
                   char_length(text) AS text_length,
                   substring((text || '') FROM %s + 1 FOR %s) AS text
            FROM readings
            WHERE source_id = %s
              AND (%s::text IS NULL OR reading_id > %s)
              AND (%s::text IS NULL OR reading_id = %s)
            ORDER BY reading_id
            LIMIT %s
            """,
            (text_offset, text_limit, source_id, after_id, after_id, reading_id, reading_id, limit),
        ).fetchall()
        for row in rows:
            end_offset = text_offset + len(row["text"])
            row["text_offset"] = text_offset
            row["next_text_offset"] = end_offset if end_offset < row["text_length"] else None
        return _json_safe(rows)

    def get_reading(
        self, source_id: str, reading_id: str, *,
        text_offset: int = 0, text_limit: int = MAX_EVIDENCE_CHARS,
    ) -> dict[str, Any]:
        _bounded_text(source_id, 1024, "source identifier")
        _bounded_text(reading_id, 1024, "reading identifier")
        _bounded_int(text_offset, 0, 2_147_483_646, "text offset")
        _bounded_int(text_limit, 1, MAX_EVIDENCE_CHARS, "text limit")
        with self._read() as conn:
            rows = self._reading_chunks(conn, source_id, 1, None, text_offset, text_limit, reading_id)
            if not rows:
                raise LookupError("Reading is unavailable.")
            return rows[0]

    @classmethod
    def _reading_page(
        cls, conn: psycopg.Connection, source_id: str, limit: int, cursor: str | None,
        text_offset: int, text_limit: int,
    ) -> dict[str, Any]:
        scope = _cursor_scope("source-readings", source_id)
        after = _decode_cursor(cursor, scope, (str,))
        rows = cls._reading_chunks(
            conn, source_id, limit + 1, after[0] if after else None, text_offset, text_limit
        )
        readings = rows[:limit]
        next_cursor = _encode_cursor(scope, [readings[-1]["reading_id"]]) if len(rows) > limit else None
        return {
            "readings": readings,
            "next_cursor": next_cursor,
            "truncated": next_cursor is not None or any(
                reading["next_text_offset"] is not None for reading in readings
            ),
        }

    def scan_readings(
        self, source_id: str, *, limit: int = 25, cursor: str | None = None,
        text_offset: int = 0, text_limit: int = MAX_EVIDENCE_CHARS,
    ) -> dict[str, Any]:
        """Page immutable reading versions without loading source overlays."""
        _bounded_text(source_id, 1024, "source identifier")
        _bounded_int(limit, 1, 100, "reading limit")
        _bounded_int(text_offset, 0, 2_147_483_646, "text offset")
        _bounded_int(text_limit, 1, MAX_EVIDENCE_CHARS, "text limit")
        with self._read() as conn:
            source = conn.execute(
                "SELECT 1 FROM source_pages WHERE source_id = %s", (source_id,)
            ).fetchone()
            if source is None:
                raise LookupError("Source is unavailable.")
            return self._reading_page(conn, source_id, limit, cursor, text_offset, text_limit)

    def get_source(
        self, source_id: str, *, limit: int = 25, cursor: str | None = None,
        anchor_cursor: str | None = None, text_offset: int = 0, text_limit: int = MAX_EVIDENCE_CHARS,
    ) -> dict[str, Any]:
        _bounded_text(source_id, 1024, "source identifier")
        _bounded_int(limit, 1, 100, "source detail limit")
        _bounded_int(text_offset, 0, 2_147_483_646, "text offset")
        _bounded_int(text_limit, 1, MAX_EVIDENCE_CHARS, "text limit")
        anchor_scope = _cursor_scope("source-anchors", source_id)
        after_anchor = _decode_cursor(anchor_cursor, anchor_scope, (str, int))
        with self._read() as conn:
            source = conn.execute(
                f"SELECT {SOURCE_COLUMNS} FROM source_pages s WHERE s.source_id = %s", (source_id,)
            ).fetchone()
            if source is None:
                raise LookupError("Source is unavailable.")
            reading_page = self._reading_page(conn, source_id, limit, cursor, text_offset, text_limit)
            anchors = conn.execute(
                """
                SELECT a.assertion_id, a.revision, a.source_id, a.reading_id, a.kind, a.concept, a.subject,
                       a.status, a.excerpt, a.anchor, a.field_confidence, a.verification,
                       r.page_confidence,
                       (a.revision = latest.revision) AS is_current
                FROM assertions a
                JOIN readings r USING (reading_id)
                JOIN current_assertions latest USING (assertion_id)
                WHERE a.source_id = %s
                  AND (%s::text IS NULL OR (a.assertion_id, a.revision) > (%s, %s))
                ORDER BY a.assertion_id, a.revision
                LIMIT %s
                """,
                (source_id, after_anchor[0] if after_anchor else None, *(
                    after_anchor or (None, None)
                ), limit + 1),
            ).fetchall()
            links = conn.execute(
                """
                SELECT source_id, related_source_id, relation, provisional, metadata
                FROM group_links
                WHERE source_id = %s OR related_source_id = %s
                ORDER BY source_id, related_source_id, relation, provisional
                LIMIT %s
                """,
                (source_id, source_id, limit + 1),
            ).fetchall()
            reviews = conn.execute(
                """
                SELECT review_id, reading_id, status, reviewer, details, created_at
                FROM source_reviews WHERE source_id = %s ORDER BY created_at, review_id LIMIT %s
                """,
                (source_id, limit + 1),
            ).fetchall()
            corrections = conn.execute(
                """
                SELECT correction_id, revision, reading_id, details, created_at
                FROM source_corrections WHERE source_id = %s ORDER BY correction_id, revision LIMIT %s
                """,
                (source_id, limit + 1),
            ).fetchall()
            next_anchor_cursor = None
            if len(anchors) > limit:
                last = anchors[limit - 1]
                next_anchor_cursor = _encode_cursor(anchor_scope, [last["assertion_id"], last["revision"]])
            truncated = reading_page["truncated"] or any(
                len(rows) > limit for rows in (anchors, links, reviews, corrections)
            )
            return {
                "source": _json_safe(source),
                **reading_page,
                "anchor_items": self._attach_dates(conn, anchors[:limit]),
                "links": _json_safe(links[:limit]),
                "reviews": _json_safe(reviews[:limit]),
                "corrections": _json_safe(corrections[:limit]),
                "next_anchor_cursor": next_anchor_cursor,
                "truncated": truncated,
                "links_truncated": len(links) > limit,
                "reviews_truncated": len(reviews) > limit,
                "corrections_truncated": len(corrections) > limit,
                "coverage": self._coverage(conn),
            }

    @staticmethod
    def _fts_candidates(
        conn: psycopg.Connection, query: str, expanded: str, cap: int, *, patient_scope: bool,
    ) -> list[dict[str, Any]]:
        return conn.execute(
            f"""
            WITH q AS (
                SELECT websearch_to_tsquery('simple', %s) AS original,
                       websearch_to_tsquery('simple', %s) AS expanded
            )
            SELECT r.reading_id,
                   ts_rank_cd(to_tsvector('simple', r.text), q.expanded)
                     + ts_rank_cd(to_tsvector('simple', r.text), q.original) AS score
            FROM readings r JOIN source_pages s USING (source_id) CROSS JOIN q
            WHERE s.eligible AND to_tsvector('simple', r.text) @@ q.expanded
              AND (NOT %s OR lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person')
            ORDER BY score DESC, r.is_primary DESC, s.capture_index, r.reading_id
            LIMIT %s
            """,
            (query, expanded, patient_scope, cap),
        ).fetchall()

    @staticmethod
    def _alias_candidates(
        conn: psycopg.Connection, pattern: str, cap: int, *, patient_scope: bool,
    ) -> list[dict[str, Any]]:
        return conn.execute(
            f"""
            SELECT r.reading_id, regexp_count(r.text, %s, 1, 'i') AS score
            FROM readings r JOIN source_pages s USING (source_id)
            WHERE s.eligible AND r.text ~* %s
              AND (NOT %s OR lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person')
            ORDER BY score DESC, r.is_primary DESC, s.capture_index, r.reading_id
            LIMIT %s
            """,
            (pattern, pattern, patient_scope, cap),
        ).fetchall()

    @staticmethod
    def _vector_candidates(
        conn: psycopg.Connection, vector: str, model: str, cap: int, *, patient_scope: bool,
    ) -> list[dict[str, Any]]:
        has_chunks = _embedding_chunk_table_exists(conn)
        chunks = (
            sql.SQL("""
                SELECT c.reading_id, c.char_start, c.char_end, c.embedding, c.input_sha256
                FROM public.record_embedding_chunks c JOIN scoped s USING (reading_id)
                WHERE c.model = %(model)s AND c.char_end <= s.text_length
            """)
            if has_chunks else sql.SQL("""
                SELECT NULL::text AS reading_id, NULL::integer AS char_start,
                       NULL::integer AS char_end, NULL::vector AS embedding,
                       NULL::text AS input_sha256
                WHERE false
            """)
        )
        return conn.execute(
            sql.SQL("""
            WITH scoped AS MATERIALIZED (
                SELECT r.reading_id, r.is_primary, s.capture_index, char_length(r.text) AS text_length
                FROM readings r JOIN source_pages s USING (source_id)
                WHERE s.eligible AND (NOT %(patient_scope)s OR
                    lower(trim({subject_guard})) IS DISTINCT FROM 'other_person')
            ), chunks AS MATERIALIZED (
                {chunks}
            ), vector_candidates AS (
                SELECT c.reading_id, c.char_start, c.char_end, c.input_sha256,
                       (c.embedding <=> %(vector)s::vector) AS score, 'chunk' AS storage
                FROM chunks c
                UNION ALL
                SELECT e.reading_id, 0, s.text_length, e.input_sha256,
                       (e.embedding <=> %(vector)s::vector), 'legacy_whole_reading'
                FROM record_embeddings e JOIN scoped s USING (reading_id)
                WHERE e.model = %(model)s AND s.text_length > 0
                  AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.reading_id = e.reading_id)
            ), nearest AS (
                SELECT DISTINCT ON (reading_id) *
                FROM vector_candidates
                WHERE score < 'Infinity'::float8
                ORDER BY reading_id, score, char_start, char_end
            )
            SELECT n.*
            FROM nearest n JOIN scoped s USING (reading_id)
            ORDER BY score, s.is_primary DESC, s.capture_index, reading_id
            LIMIT %(cap)s
            """).format(chunks=chunks, subject_guard=sql.SQL(_SOURCE_GUARD)),
            {"vector": vector, "model": model, "cap": cap, "patient_scope": patient_scope},
        ).fetchall()

    @staticmethod
    def _retrieved_nodes(
        conn: psycopg.Connection, reading_ids: list[str], pattern: str,
        excerpt_bounds: dict[str, dict[str, int | bool]],
    ) -> list[tuple[TextNode, dict[str, Any]]]:
        if not reading_ids:
            return []
        anchors = [excerpt_bounds.get(reading_id, {}) for reading_id in reading_ids]
        rows = conn.execute(
            f"""
            WITH bounds AS (
                SELECT * FROM unnest(%s::text[], %s::integer[], %s::integer[], %s::boolean[])
                    AS b(reading_id, char_start, char_end, fixed_excerpt)
            ), evidence AS (
                SELECT r.reading_id, r.source_id, r.is_primary, r.page_confidence,
                       r.uncertainty AS reading_uncertainty, s.capture_index, s.original_filename,
                       s.source_class, s.document_id, {_SOURCE_GUARD} AS subject_guard,
                       s.original_state, s.sha256 AS original_sha256,
                       char_length(r.text) AS text_length, coalesce(b.char_start, 0) AS evidence_offset,
                       b.fixed_excerpt,
                       CASE WHEN b.char_start IS NULL THEN r.text || ''
                            ELSE substring((r.text || '') FROM b.char_start + 1 FOR b.char_end - b.char_start)
                       END AS evidence_text
                FROM bounds b JOIN readings r USING (reading_id) JOIN source_pages s USING (source_id)
            ), anchored AS (
                SELECT *, CASE WHEN fixed_excerpt THEN 1 ELSE
                    greatest(1, regexp_instr(evidence_text, %s, 1, 1, 0, 'i') - 320) END AS start_pos
                FROM evidence
            )
            SELECT reading_id, source_id, is_primary, page_confidence, reading_uncertainty,
                   capture_index, original_filename, source_class, document_id, text_length, subject_guard,
                   original_state, original_sha256,
                   substring(evidence_text FROM start_pos FOR 2000) AS excerpt,
                   evidence_offset + start_pos - 1 AS char_start
            FROM anchored
            """,
            (
                reading_ids, [anchor.get("char_start") for anchor in anchors],
                [anchor.get("char_end") for anchor in anchors],
                [anchor.get("fixed_excerpt", False) for anchor in anchors], pattern,
            ),
        ).fetchall()
        nodes = []
        for row in rows:
            start = row.pop("char_start")
            excerpt = row.pop("excerpt")
            row["anchor"] = {"char_start": start, "char_end": start + len(excerpt)}
            row["source_subject_association"] = ocr_subject(row.pop("subject_guard"), None)
            row["evidence_status"] = "provisional_ocr"
            row["links"] = _discovery_links(row)
            item = _json_safe(row)
            node = TextNode(id_=row["reading_id"], text=excerpt, metadata=item)
            nodes.append((node, item))
        return nodes

    @classmethod
    def _attach_preview_assertions(
        cls, conn: psycopg.Connection, items: list[dict[str, Any]], *, patient_scope: bool
    ) -> None:
        if not items:
            return
        assertions = conn.execute(
            """
            SELECT a.*
            FROM unnest(%s::text[], %s::integer[], %s::integer[])
                AS anchor(reading_id, char_start, char_end)
            JOIN LATERAL (
                SELECT a.assertion_id, a.revision, a.source_id, a.reading_id, a.kind,
                       a.concept, a.subject, a.status, a.excerpt, a.anchor,
                       a.field_confidence, a.verification
                FROM current_assertions a
                WHERE a.reading_id = anchor.reading_id
                  AND (NOT %s OR lower(trim(a.subject)) <> 'other_person')
                  AND (a.anchor->>'char_start')::integer < anchor.char_end
                  AND (a.anchor->>'char_end')::integer > anchor.char_start
                ORDER BY (a.anchor->>'char_start')::integer, a.assertion_id
                LIMIT 4
            ) a ON true
            """,
            (
                [item["reading_id"] for item in items],
                [item["anchor"]["char_start"] for item in items],
                [item["anchor"]["char_end"] for item in items],
                patient_scope,
            ),
        ).fetchall()
        by_reading = defaultdict(list)
        for assertion in cls._attach_dates(conn, assertions):
            by_reading[assertion["reading_id"]].append(assertion)
        for item in items:
            linked = by_reading[item["reading_id"]]
            item["assertions"] = linked[:3]
            item["assertions_truncated"] = len(linked) > 3

    @staticmethod
    def _neighbors(
        conn: psycopg.Connection, seeds: list[str], cap: int, *, patient_scope: bool,
    ) -> tuple[list[dict[str, Any]], bool]:
        if not seeds:
            return [], False
        rows = conn.execute(
            f"""
            WITH seed AS (
                SELECT s.source_id, s.capture_index, s.document_id, k.seed_rank
                FROM unnest(%s::text[]) WITH ORDINALITY k(source_id, seed_rank)
                JOIN source_pages s USING (source_id)
            ), candidates AS (
                SELECT seed.source_id AS matched_source_id, seed.seed_rank,
                       candidate.source_id, candidate.capture_index, g.relation, g.provisional,
                       1 AS priority
                FROM seed
                JOIN group_links g ON g.source_id = seed.source_id OR g.related_source_id = seed.source_id
                JOIN source_pages candidate ON candidate.eligible AND candidate.source_id =
                    CASE WHEN g.source_id = seed.source_id THEN g.related_source_id ELSE g.source_id END
                    AND (NOT %s OR
                         lower(trim({_NEIGHBOR_GUARD})) IS DISTINCT FROM 'other_person')
                UNION ALL
                SELECT seed.source_id, seed.seed_rank, candidate.source_id, candidate.capture_index,
                       CASE WHEN candidate.document_id = seed.document_id THEN 'document_neighbor'
                            ELSE 'capture_neighbor' END,
                       candidate.document_id IS NULL OR seed.document_id IS NULL
                           OR candidate.document_id <> seed.document_id,
                       CASE WHEN candidate.document_id = seed.document_id THEN 2 ELSE 3 END
                FROM seed
                JOIN source_pages candidate ON candidate.eligible
                    AND candidate.capture_index IN (seed.capture_index::bigint - 1, seed.capture_index::bigint + 1)
                    AND (NOT %s OR
                         lower(trim({_NEIGHBOR_GUARD})) IS DISTINCT FROM 'other_person')
            ), unique_neighbors AS (
                SELECT DISTINCT ON (source_id) * FROM candidates
                WHERE source_id <> ALL(%s)
                ORDER BY source_id, priority, seed_rank, provisional, relation
            )
            SELECT n.source_id, n.matched_source_id, n.capture_index, s.original_filename,
                   s.source_class, s.document_id, {_SOURCE_GUARD} AS subject_guard,
                   s.original_state, s.sha256 AS original_sha256,
                   n.relation, n.provisional,
                   r.reading_id, r.page_confidence, r.excerpt,
                   0 AS char_start, char_length(r.excerpt) AS char_end
            FROM unique_neighbors n JOIN source_pages s USING (source_id)
            LEFT JOIN LATERAL (
                SELECT rr.reading_id, rr.page_confidence, left(rr.text, 1200) AS excerpt
                FROM readings rr WHERE rr.source_id = n.source_id
                ORDER BY rr.is_primary DESC, rr.reading_id
                LIMIT 1
            ) r ON true
            ORDER BY n.priority, n.seed_rank, n.capture_index
            LIMIT %s
            """,
            (seeds, patient_scope, patient_scope, seeds, cap + 1),
        ).fetchall()
        items = rows[:cap]
        for item in items:
            start, end = item.pop("char_start"), item.pop("char_end")
            item["anchor"] = {"char_start": start, "char_end": end} if end is not None else None
            item["source_subject_association"] = ocr_subject(item.pop("subject_guard"), None)
            item["evidence_status"] = "provisional_ocr"
            item["links"] = _discovery_links(item)
        return _json_safe(items), len(rows) > cap

    def search_ocr(
        self,
        query: str,
        *,
        subject: OCRSubject = "any",
        uncertainty: OCRUncertainty = "any",
        eligible_only: bool = True,
        limit: int = 25,
        cursor: str | None = None,
        source_coverage: SourceCoverage = "all",
    ) -> dict[str, Any]:
        """Search raw OCR terms without requiring structured extraction."""
        query = _bounded_text(query, 1000, "OCR search query").strip()
        terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query)))
        if not terms:
            raise RetrievalInputError("An OCR search requires a searchable term.")
        _bounded_int(limit, 1, 100, "result limit")
        if not isinstance(subject, str) or subject not in OCR_SUBJECTS:
            raise RetrievalInputError("Invalid OCR subject filter.")
        if not isinstance(uncertainty, str) or uncertainty not in OCR_UNCERTAINTIES:
            raise RetrievalInputError("Invalid OCR uncertainty filter.")
        if type(eligible_only) is not bool:
            raise RetrievalInputError("Invalid eligibility filter.")
        if source_coverage not in ("all", "untyped"):
            raise RetrievalInputError("Invalid source coverage filter.")
        scope = _cursor_scope("ocr-fts-v1", query, subject, uncertainty, eligible_only, source_coverage)
        after = _decode_cursor(cursor, scope, (int, str, int))
        if after:
            _bounded_int(after[2], 0, 2_147_483_646, "OCR offset")
        candidate_limit = max(50, 5 * limit)
        with self._read() as conn:
            candidates = fetch_ocr_matches(
                conn, query, _term_pattern([query, *terms]),
                eligible_only=eligible_only, untyped_only=source_coverage == "untyped",
                limit=candidate_limit + 1, after=after,
            )
            coverage = self._coverage(conn)

        items = []
        examined = 0
        for row in candidates[:candidate_limit]:
            examined += 1
            association = ocr_subject(row["subject_guard"], row["subjects"])
            flags = ocr_uncertainty(row)
            if (subject == "any" or association["subject"] == subject) and uncertainty_matches(uncertainty, flags):
                items.append(ocr_item(row, association, flags))
                if len(items) == limit:
                    break
        next_cursor = None
        if examined < len(candidates):
            last = candidates[examined - 1]
            next_cursor = _encode_cursor(scope, [last["capture_index"], last["reading_id"], last["char_end"]])

        dispositions = [row for row in coverage["dispositions"] if row["eligible"] or not eligible_only]
        if source_coverage == "untyped":
            in_scope = sum(row["sources_without_assertions"] for row in dispositions)
            with_readings = sum(row["untyped_sources_with_readings"] for row in dispositions)
            reading_count = sum(row["untyped_readings"] for row in dispositions)
            sources_with_assertions = assertion_count = 0
        else:
            in_scope = sum(row["sources"] for row in dispositions)
            with_readings = sum(row["sources_with_readings"] for row in dispositions)
            reading_count = sum(row["readings"] for row in dispositions)
            sources_with_assertions = sum(row["sources_with_assertions"] for row in dispositions)
            assertion_count = sum(row["assertions"] for row in dispositions)
        return _json_safe({
            "items": items,
            "result_scope": "evidence_discovery",
            "next_cursor": next_cursor,
            "truncated": next_cursor is not None,
            "modes": ["ocr_fts"],
            "scope": {
                "eligible_only": eligible_only, "subject": subject, "uncertainty": uncertainty,
                "source_coverage": source_coverage,
                "query_mode": "all_fts_terms_in_reading_with_anchored_literal_occurrences",
                "unprocessed_basis": "no_current_assertions_on_source",
            },
            "page": {"candidates_examined": examined, "candidate_limit": candidate_limit},
            "ocr_coverage": {
                "sources_in_scope": in_scope,
                "sources_with_readings": with_readings,
                "sources_without_readings": in_scope - with_readings,
                "readings_in_scope": reading_count,
            },
            "typed_coverage": {
                "basis": "current_assertion_presence",
                "sources_with_assertions": sources_with_assertions,
                "sources_without_assertions": in_scope - sources_with_assertions,
                "current_assertions": assertion_count,
            },
            "coverage": coverage,
        })

    @staticmethod
    def _verified_finding_candidates(
        conn: psycopg.Connection, terms: Sequence[str], cap: int, *, latest: bool,
    ) -> list[dict[str, Any]]:
        """Locate tightly matched source assertions independently of the OCR ranking."""
        return conn.execute(
            f"""
            WITH query_terms AS (
                SELECT unnest(tsvector_to_array(to_tsvector('english', %(terms)s))) AS term
            ), candidates AS MATERIALIZED (
                SELECT a.reading_id, a.assertion_id, a.revision, a.kind, a.status,
                       (a.anchor->>'char_start')::integer AS char_start,
                       (a.anchor->>'char_end')::integer AS char_end,
                       char_length(r.text) AS text_length,
                       s.capture_index,
                       matches.count AS score
                FROM current_assertions a
                JOIN source_pages s USING (source_id)
                JOIN readings r ON (r.reading_id, r.source_id) = (a.reading_id, a.source_id)
                CROSS JOIN LATERAL (
                    SELECT count(*) AS count FROM query_terms
                    WHERE term = ANY(tsvector_to_array(to_tsvector('english', a.concept)))
                ) matches
                WHERE s.eligible AND s.original_state = 'available'
                  AND lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person'
                  AND lower(trim(a.subject)) = 'patient'
                  AND a.verification = ANY(%(verified)s)
                  AND coalesce(s.metadata->>'document_role', '') NOT IN
                        ('secondary_summary', 'summary', 'synthesis', 'reference')
                  AND matches.count >= 2
            ), checked AS (
                SELECT c.*, observed.date_start, observed.date_end, observed.date_role, observed.date_precision
                FROM candidates c
                LEFT JOIN LATERAL (
                    SELECT d.start_date AS date_start, d.end_date AS date_end,
                           d.role AS date_role, d.precision AS date_precision
                    FROM assertion_dates d
                    WHERE (d.assertion_id, d.revision) = (c.assertion_id, c.revision)
                      AND d.end_date IS NOT NULL
                      AND d.role IN ('event', 'specimen', 'consultation', 'result', 'report')
                      AND (d.role <> 'report' OR NOT EXISTS (
                          SELECT 1 FROM assertion_dates history
                          WHERE (history.assertion_id, history.revision) = (c.assertion_id, c.revision)
                            AND history.role = 'historical'
                      ))
                    ORDER BY CASE d.role
                        WHEN 'event' THEN 0 WHEN 'specimen' THEN 1 WHEN 'consultation' THEN 2
                        WHEN 'result' THEN 3 ELSE 4 END,
                        d.end_date DESC
                    LIMIT 1
                ) observed ON true
                WHERE c.char_start >= 0 AND c.char_end > c.char_start
                  AND c.char_end <= c.text_length AND c.char_end - c.char_start <= 1600
            ), per_reading AS (
                SELECT DISTINCT ON (reading_id) * FROM checked
                ORDER BY reading_id, score DESC,
                         CASE WHEN %(latest)s THEN date_end END DESC NULLS LAST,
                         assertion_id
            )
            SELECT * FROM per_reading
            ORDER BY score DESC,
                     CASE WHEN %(latest)s THEN date_end END DESC NULLS LAST,
                     capture_index, reading_id
            LIMIT %(cap)s
            """,
            {
                "terms": " ".join(terms), "verified": list(CONFIRMED_VERIFICATIONS),
                "latest": latest, "cap": cap,
            },
        ).fetchall()

    def search_records(
        self, query: str, *, limit: int = 12, expand_neighbors: bool = True, subject: NarrativeSubject = "patient",
    ) -> dict[str, Any]:
        query = _bounded_text(query, 1000, "search query").strip()
        _bounded_int(limit, 1, 100, "result limit")
        if type(expand_neighbors) is not bool:
            raise RetrievalInputError("Invalid neighbor expansion flag.")
        if subject not in ("patient", "any"):
            raise RetrievalInputError("Invalid narrative subject scope.")
        patient_scope = subject == "patient"
        vector = self.query_embedder(query) if self.query_embedder is not None else None
        dense_input = _vector_text(vector) if vector is not None else None
        stopwords = {
            "a", "an", "and", "are", "about", "all", "did", "do", "during", "for", "from",
            "how", "i", "in", "is", "of", "on", "or", "the", "to", "was", "were", "what",
            "when", "where", "which", "who", "with",
        }
        tokens = list(dict.fromkeys(re.findall(r"[^\W_]+", query.lower())))
        terms = [term for term in tokens if term not in stopwords] or tokens
        expanded = " OR ".join(terms[:64])
        cap = min(100, max(16, limit * 4))
        with self._read() as conn:
            _, aliases = self._concept_terms(conn, query)
            direct_aliases = aliases if len(aliases) > 1 or len(terms) == 1 else []
            channels = {
                "fts": self._fts_candidates(conn, query, expanded, cap + 1, patient_scope=patient_scope)
            }
            if direct_aliases:
                channels["alias"] = self._alias_candidates(
                    conn, _term_pattern(direct_aliases), cap + 1, patient_scope=patient_scope
                )
            if dense_input is not None:
                channels["vector"] = self._vector_candidates(
                    conn, dense_input, self.embedding_model, cap + 1, patient_scope=patient_scope
                )
            latest = bool(set(terms) & {"latest", "recent", "newest", "last", "current"})
            clinical_terms = [term for term in terms[:64] if term not in {
                "latest", "recent", "newest", "last", "current", "shows", "show", "result",
                "results", "report", "record", "records", "verified", "original",
            } and not term.isnumeric()]
            if self.route_verified_findings and patient_scope and len(clinical_terms) >= 2:
                verified = self._verified_finding_candidates(conn, clinical_terms, cap + 1, latest=latest)
                if verified:
                    channels["verified_finding"] = verified
            too_many_candidates = any(len(rows) > cap for rows in channels.values())
            signals = defaultdict(dict)
            finding_excerpts = {}
            for channel, rows in channels.items():
                for rank, row in enumerate(rows[:cap], 1):
                    signal = {"rank": rank, "score": row["score"]}
                    if channel == "vector":
                        signal.update(
                            storage=row["storage"], input_sha256=row["input_sha256"],
                            anchor={"char_start": row["char_start"], "char_end": row["char_end"]},
                        )
                    if channel == "verified_finding":
                        signal.update(
                            assertion_id=row["assertion_id"], revision=row["revision"],
                            kind=row["kind"], status=row["status"],
                            anchor={"char_start": row["char_start"], "char_end": row["char_end"]},
                            date_role=row["date_role"], date_precision=row["date_precision"],
                            date_start=row["date_start"].isoformat() if row["date_start"] else None,
                            date_end=row["date_end"].isoformat() if row["date_end"] else None,
                        )
                        finding_excerpts[row["reading_id"]] = {
                            "char_start": max(0, row["char_start"] - 250),
                            "char_end": min(row["text_length"], max(row["char_end"], row["char_start"] + 900)),
                            "fixed_excerpt": True,
                        }
                    signals[row["reading_id"]][channel] = signal
            scores = {
                reading_id: sum(1 / (60 + signal["rank"]) for signal in channels.values())
                for reading_id, channels in signals.items()
            }
            ranked = sorted(scores, key=lambda reading_id: (-scores[reading_id], reading_id))
            candidate_ids = ranked[:cap]
            # Keep a place for the strongest available original-backed finding even
            # if a long secondary narrative dominates the OCR and vector channels.
            best_finding = next(iter(finding_excerpts), None)
            if best_finding is not None and best_finding not in candidate_ids:
                candidate_ids[-1] = best_finding
            excerpt_bounds = {
                reading_id: weights["vector"]["anchor"]
                for reading_id, weights in signals.items() if weights.keys() == {"vector"}
            }
            excerpt_bounds.update(finding_excerpts)
            nodes = self._retrieved_nodes(
                conn, candidate_ids, _term_pattern([query, *aliases, *terms]), excerpt_bounds
            )
            by_id = {node.node_id: (node, item) for node, item in nodes}
            finding_source = by_id[best_finding][1]["source_id"] if best_finding is not None else None
            fused = []
            seen_sources = set()
            for reading_id in candidate_ids:
                node, item = by_id[reading_id]
                if (item["source_id"] in seen_sources
                        or item["source_id"] == finding_source and reading_id != best_finding):
                    continue
                seen_sources.add(item["source_id"])
                item.update(
                    excerpt=node.text,
                    signals=signals[reading_id],
                    fusion_rank=len(fused) + 1,
                    fusion_score=scores[reading_id],
                    reranker_score=None,
                )
                fused.append((node, item))
            modes = [*channels, "rrf"]
            if self.reranker is not None and fused:
                scores = self.reranker(query, [node.text for node, _ in fused])
                if len(scores) != len(fused) or not all(math.isfinite(float(score)) for score in scores):
                    raise RuntimeError("Local reranker returned invalid scores.")
                for (_, item), score in zip(fused, scores):
                    item["reranker_score"] = float(score)
                fused.sort(key=lambda pair: (-pair[1]["reranker_score"], pair[1]["fusion_rank"]))
                modes.append("reranker")
            if best_finding is not None:
                primary_window = min(3, limit)
                for position, (_, item) in enumerate(fused):
                    if item["reading_id"] == best_finding:
                        if position >= primary_window:
                            fused.insert(primary_window - 1, fused.pop(position))
                        break
            items = [item for _, item in fused[:limit]]
            self._attach_preview_assertions(conn, items, patient_scope=patient_scope)
            neighbors, neighbors_truncated = [], False
            if expand_neighbors and items:
                neighbors, neighbors_truncated = self._neighbors(
                    conn, [item["source_id"] for item in items], min(20, len(items) * 2),
                    patient_scope=patient_scope,
                )
                modes.append("neighbors")
            return {
                "items": items,
                "result_scope": "evidence_discovery",
                "neighbors": neighbors,
                "neighbors_truncated": neighbors_truncated,
                "modes": modes,
                "subject_scope": subject,
                "embedding_model": self.embedding_model if dense_input is not None else None,
                "candidate_limit_per_mode": cap,
                "truncated": len(fused) > limit or len(ranked) > cap or too_many_candidates,
                "next_cursor": None,
                "coverage": self._coverage(conn),
            }

    def search_related(
        self, reading_id: str, *, text_offset: int = 0, limit: int = 12,
        subject: NarrativeSubject = "patient",
    ) -> dict[str, Any]:
        """Retrieve related passages from a stored, verified embedding input span."""
        reading_id = _bounded_text(reading_id, 1024, "reading identity")
        _bounded_int(text_offset, 0, 2_147_483_646, "reading offset")
        _bounded_int(limit, 1, 100, "result limit")
        if subject not in ("patient", "any"):
            raise RetrievalInputError("Invalid narrative subject scope.")
        if self.embedding_model is None:
            return {"items": [], "result_scope": "evidence_discovery", "seed_status": "disabled",
                    "subject_scope": subject, "modes": [], "truncated": False}
        patient_scope = subject == "patient"
        with self._read() as conn:
            if not _embedding_chunk_table_exists(conn):
                return {"items": [], "result_scope": "evidence_discovery", "seed_status": "no_stored_chunk",
                        "subject_scope": subject, "truncated": False}
            seed = conn.execute(
                f"""
                SELECT r.source_id, c.char_start, c.char_end, c.embedding::text AS vector, c.input_sha256
                FROM record_embedding_chunks c JOIN readings r USING (reading_id)
                JOIN source_pages s USING (source_id)
                WHERE c.reading_id = %s AND c.model = %s AND s.eligible
                  AND (NOT %s OR lower(trim({_SOURCE_GUARD})) IS DISTINCT FROM 'other_person')
                  AND c.char_start <= %s AND %s < c.char_end AND c.char_end <= char_length(r.text)
                  AND c.input_sha256 = encode(sha256(convert_to(
                      substring((r.text || '') FROM c.char_start + 1 FOR c.char_end - c.char_start), 'UTF8')), 'hex')
                ORDER BY c.char_start, c.char_end LIMIT 1
                """,
                (reading_id, self.embedding_model, patient_scope, text_offset, text_offset),
            ).fetchone()
            if seed is None:
                return {"items": [], "result_scope": "evidence_discovery", "seed_status": "no_stored_chunk",
                        "subject_scope": subject, "truncated": False}
            cap = min(100, max(16, limit * 4))
            candidates = self._vector_candidates(
                conn, seed["vector"], self.embedding_model, cap + 1, patient_scope=patient_scope,
            )
            rows = {r["reading_id"]: r for r in candidates[:cap]}
            nodes = self._retrieved_nodes(conn, list(rows), _term_pattern([]), rows)
            nodes_by_id = {node.node_id: (node, item) for node, item in nodes}
            seen = {seed["source_id"]}
            items = []
            for rid, row in rows.items():
                node, item = nodes_by_id[rid]
                if item["source_id"] in seen:
                    continue
                seen.add(item["source_id"])
                item["excerpt"] = node.text
                item["distance"] = row["score"]
                items.append(item)
            return _json_safe({
                "items": items[:limit], "result_scope": "evidence_discovery",
                "seed_status": "stored_chunk", "subject_scope": subject, "modes": ["stored_seed_vector"],
                "embedding_model": self.embedding_model,
                "seed": {"source_id": seed["source_id"], "reading_id": reading_id,
                         "char_start": seed["char_start"], "char_end": seed["char_end"],
                         "input_sha256": seed["input_sha256"]},
                "truncated": len(items) > limit or len(candidates) > cap,
            })
