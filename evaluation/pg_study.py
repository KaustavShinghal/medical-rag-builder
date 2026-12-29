"""Isolated synthetic PostgreSQL provisioning and the raw retrieval baselines."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from time import perf_counter

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pgvector import Vector

from medrag.offline_embeddings import MODEL, LocalEmbeddings
from medrag.retrieval import put_embedding
from medrag.storage import import_manifest, migrate


READ_TABLES = (
    "assertion_dates", "assertions", "concept_aliases", "current_assertions",
    "document_groups", "group_links", "readings", "record_embeddings", "source_corrections",
    "source_pages", "source_reviews", "record_embedding_chunks",
)
STOPWORDS = frozenset(
    "a an and are about all did do during for from how i in is of on or the to was were "
    "what when where which who with".split()
)
RRF_CONSTANT = 60


def digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def private_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)


def read_id(doc_id: str) -> str:
    return "r_" + doc_id


def assertion_id(doc_id: str) -> str:
    return "a_" + doc_id


def validate_admin_dsn(dsn: str) -> dict:
    """Fail closed before any mutations unless this looks like the dedicated study cluster."""
    options = conninfo_to_dict(dsn)
    if set(options) - {"host", "port", "dbname", "user"}:
        raise ValueError("Study DSN may contain only an explicit local host, port, database and user")
    host = options.get("host", "")
    port = options.get("port", "")
    if (not host.startswith("/") or "," in host or not port.isdigit() or not options.get("user")
            or options.get("dbname") != "postgres"):
        raise ValueError("Study DSN must identify the dedicated Unix socket and postgres database")
    if any(os.environ.get(name) for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS")):
        raise ValueError("Unset inherited PostgreSQL routing or configuration overrides for the study")
    with psycopg.connect(dsn) as conn:
        version, listener, sockets = conn.execute(
            "SELECT current_setting('server_version_num'), current_setting('listen_addresses'), "
            "current_setting('unix_socket_directories')"
        ).fetchone()
        dbs = {row[0] for row in conn.execute("SELECT datname FROM pg_database")}
        if int(version) // 10000 != 16 or listener or host not in {part.strip() for part in sockets.split(",")}:
            raise RuntimeError("Study requires PostgreSQL 16 with the specified Unix socket and no TCP listener")
        if any(name not in {"postgres", "template0", "template1"} and
               not re.fullmatch(r"mmb_eval_[0-9a-f]{12}_[0-9]{3}", name) for name in dbs):
            raise RuntimeError("Study refuses a cluster with databases outside the synthetic naming convention")
        available = conn.execute("SELECT default_version FROM pg_available_extensions WHERE name = 'vector'").fetchone()
        if not available:
            raise RuntimeError("The isolated PostgreSQL installation lacks pgvector")
    return {"server_version_num": version, "tcp_listener_disabled": True,
            "pgvector_available": available[0], "existing_study_databases": len(dbs - {"postgres", "template0", "template1"})}


def make_manifest(case: dict, root: Path, release_id: str) -> tuple[Path, Path, dict]:
    originals = root / "originals"
    originals.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources, assertions, approvals = [], [], []
    original_hashes = {}
    for doc in case["documents"]:
        doc_id, body = doc["id"], doc["text"]
        original = originals / (doc_id + ".txt")
        original.write_bytes(body.encode("utf-8"))
        original.chmod(0o600)
        original_hash = digest(body)
        original_hashes[doc_id] = original_hash
        granted = doc["approved"]
        sources.append({
            "source_id": doc_id, "original_filename": original.name, "sha256": original_hash,
            "relative_path": original.relative_to(root).as_posix(), "source_class": "synthetic_text",
            "outcome": "indexed" if granted else "quarantined", "eligible": granted,
            "metadata": {"subject_guard": "patient" if granted else "other_person", "page_number": 1},
            "readings": [{"reading_id": read_id(doc_id), "text": body, "is_primary": True, "page_confidence": 1}],
        })
        dates = []
        if doc["date"] is not None:
            dates.append({"role": doc["date_role"], "raw_date": doc["date"], "start_date": doc["date"],
                          "end_date": doc["date"], "precision": "day"})
        assertions.append({
            "source_id": doc_id, "reading_id": read_id(doc_id), "assertion_id": assertion_id(doc_id),
            "kind": doc["kind"], "concept": doc["concept"], "status": doc["status"],
            "subject": "patient" if granted else "other_person", "verification": "human_confirmed" if granted else "model_provisional",
            "anchor": {"char_start": 0, "char_end": len(body)}, "excerpt": body,
            "field_confidence": 1 if granted else None, "raw_value": doc["raw_value"], "raw_unit": doc["raw_unit"], "dates": dates,
        })
        if granted:
            approvals.append({"assertion_id": assertion_id(doc_id), "source_id": doc_id, "revision": 1,
                              "reading_id": read_id(doc_id), "original_sha256": original_hash,
                              "excerpt_sha256": digest(body)})
    manifest = root / "manifest.json"
    policy = root / "policy.json"
    private_json(manifest, {"schema_version": 1, "sources": sources, "assertions": assertions})
    private_json(policy, {"release_id": release_id, "approvals": approvals})
    return manifest, policy, original_hashes


@dataclass(frozen=True)
class StudyDatabase:
    name: str
    reader_dsn: str
    root: Path
    policy: Path
    release_id: str
    evidence: dict


def provision(admin_dsn: str, case: dict, root: Path, run_id: str, number: int, encoder: LocalEmbeddings) -> StudyDatabase:
    started = perf_counter()
    db = "mmb_eval_" + run_id + f"_{number:03d}"
    role = "mmb_read_" + run_id + f"_{number:03d}"
    release_id = "synthetic-" + db
    manifest, policy, hashes = make_manifest(case, root, release_id)
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(db)))
        admin.execute(sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(sql.Identifier(db)))
        admin.execute(sql.SQL(
            "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS"
        ).format(sql.Identifier(role)))
        admin.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(role)))
        admin.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(db), sql.Identifier(role)))
    writer_dsn = make_conninfo(admin_dsn, dbname=db)
    reader_dsn = make_conninfo(admin_dsn, dbname=db, user=role)
    migrate(writer_dsn)
    imported = import_manifest(writer_dsn, manifest, root)
    documents = case["documents"]
    expected_count = len(documents)
    if (imported["reading_count"] != expected_count or imported["assertion_count"] != expected_count
            or imported["original_states"] != {"available": expected_count}):
        raise RuntimeError("Synthetic manifest import did not verify every original or anchor")
    embeddings = encoder.embed([doc["text"] for doc in documents])
    with psycopg.connect(writer_dsn) as writer:
        for doc, embedding in zip(documents, embeddings, strict=True):
            if not put_embedding(writer, read_id(doc["id"]), MODEL, embedding, hashes[doc["id"]]):
                raise RuntimeError("Unexpected existing embedding in new study database")
        writer.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        writer.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)))
        writer.execute(sql.SQL("GRANT SELECT ON TABLE {} TO {}").format(
            sql.SQL(", ").join(map(sql.Identifier, READ_TABLES)), sql.Identifier(role)))
        migration_count = writer.execute("SELECT count(*) FROM medrag_schema_migrations").fetchone()[0]
        vector_version = writer.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0]
    with psycopg.connect(reader_dsn) as reader:
        proof = reader.execute("""
            SELECT current_setting('transaction_read_only') = 'on', NOT r.rolsuper,
                   NOT r.rolcreatedb, NOT r.rolcreaterole, NOT r.rolreplication, NOT r.rolbypassrls,
                   NOT has_schema_privilege(current_user, 'public', 'CREATE'),
                   NOT has_database_privilege(current_user, current_database(), 'TEMPORARY'),
                   NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                               WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
                                 AND has_table_privilege(current_user, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE'))
            FROM pg_roles r WHERE r.rolname=current_user
        """).fetchone()
        if not all(proof):
            raise RuntimeError("Synthetic MCP reader failed least-privilege checks")
        rows = reader.execute("""
            SELECT s.source_id, s.sha256, s.original_state, r.text, e.input_sha256, e.model,
                   vector_dims(e.embedding), a.excerpt, a.anchor
            FROM source_pages s JOIN readings r USING (source_id)
            JOIN record_embeddings e USING (reading_id)
            JOIN current_assertions a USING (source_id,reading_id)
            ORDER BY s.source_id
        """).fetchall()
        observed = {}
        for source, source_hash, original_state, text, embedding_hash, model, dimensions, excerpt, anchor in rows:
            actual_hash = digest(text)
            expected = hashes[source]
            observed[source] = (expected == source_hash == actual_hash == embedding_hash == digest(excerpt)
                                and original_state == "available" and model == MODEL and dimensions == 3072
                                and anchor == {"char_start": 0, "char_end": len(text)})
        if set(observed) != set(hashes) or not all(observed.values()):
            raise RuntimeError("Stored evidence or BGE embedding input hashes do not match the synthetic originals")
    audit = {"database": db, "reader_role": role, "reader_privilege_checks_passed": len(proof),
             "migrations_applied": migration_count, "pgvector_version": vector_version, "manifest_import": imported,
             "embedding_model": MODEL, "embedding_count": len(rows), "document_hashes": hashes,
             "verified_stored_original_reading_excerpt_embedding_input_bindings": len(observed),
             "policy_grants": sum(doc["approved"] for doc in documents), "provision_seconds": perf_counter() - started}
    return StudyDatabase(db, reader_dsn, root, policy, release_id, audit)


def fts_rows(conn, question: str) -> list[tuple[str, float]]:
    # Candidate's public retrieval tokenization and scoring over the same approved corpus as E.
    tokens = list(dict.fromkeys(re.findall(r"[^\W_]+", question.lower())))
    terms = [term for term in tokens if term not in STOPWORDS] or tokens
    if not terms:
        return []
    expanded = " OR ".join(terms[:64])
    return conn.execute("""
        WITH q AS (SELECT websearch_to_tsquery('simple', %s) AS original,
                          websearch_to_tsquery('simple', %s) AS expanded)
        SELECT r.source_id, ts_rank_cd(to_tsvector('simple', r.text), q.expanded)
                          + ts_rank_cd(to_tsvector('simple', r.text), q.original) AS score
        FROM readings r JOIN source_pages s USING (source_id) CROSS JOIN q
        WHERE s.eligible AND to_tsvector('simple', r.text) @@ q.expanded
        ORDER BY score DESC, r.source_id
    """, (question, expanded)).fetchall()


def vector_rows(conn, encoder: LocalEmbeddings, question: str) -> list[tuple[str, float]]:
    query_vector = encoder(question)
    if query_vector is None:
        raise ValueError("Study question is too long for the pinned BGE query encoder")
    return conn.execute("""
        SELECT r.source_id, e.embedding <=> %s::vector AS distance
        FROM record_embeddings e JOIN readings r USING (reading_id) JOIN source_pages s USING (source_id)
        WHERE s.eligible AND e.model = %s
        ORDER BY distance ASC, r.source_id
    """, (Vector(query_vector).to_text(), MODEL)).fetchall()


def baseline_rankings(conn, encoder: LocalEmbeddings, question: str) -> tuple[dict, dict, dict]:
    start = perf_counter()
    a = fts_rows(conn, question)
    a_seconds = perf_counter() - start
    start = perf_counter()
    b = vector_rows(conn, encoder, question)
    b_seconds = perf_counter() - start
    start = perf_counter()
    scores: dict[str, float] = {}
    for channel in (a, b):
        for rank, (source, _) in enumerate(channel, 1):
            scores[source] = scores.get(source, 0) + 1 / (RRF_CONSTANT + rank)
    c = sorted(scores, key=lambda source: (-scores[source], source))
    c_seconds = perf_counter() - start
    rankings = {"A": [source for source, _ in a], "B": [source for source, _ in b], "C": c}
    signals = {"A_fts_score": dict(a), "B_cosine_distance": dict(b), "C_rrf_score": scores}
    timings = {"A_seconds": a_seconds, "B_seconds": b_seconds, "C_fusion_seconds": c_seconds,
               "C_total_seconds": a_seconds + b_seconds + c_seconds}
    return rankings, signals, timings
