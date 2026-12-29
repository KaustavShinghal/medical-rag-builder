"""Stage, review and publish private manifests with a transactional receipt."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import ConfigurationError, Settings, private_directory, private_path
from .ocr_search import CONFIRMED_VERIFICATIONS
from .source_guard import OTHER_PERSON_REVIEW_STATUS, effective_subject_guard_sql
from .storage import EvidenceError, Manifest, load_manifest, lock_ingest, open_original, persist_manifest


_DIGEST = re.compile(r"[0-9a-f]{64}")
_GUARD = effective_subject_guard_sql("s")
_BLOCKED_SUBJECTS = {"other_person", "relative", "reference", "unresolved", "unknown"}
_ATTRIBUTION_BASES = {"original_demographics", "matched_report_scope", "family_report_confirmation"}


def _serialized(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _named_path(category: str, digest: str) -> str:
    if not _DIGEST.fullmatch(digest):
        raise EvidenceError("Intake requires a lowercase SHA-256 identifier.")
    suffix = ".json" if category != "originals" else ""
    return f"intake/{category}/{digest}{suffix}"


def _save_immutable(root: Path, category: str, digest: str, source: BinaryIO) -> str:
    relative = _named_path(category, digest)
    parent = private_directory(root, f"intake/{category}")
    path = private_path(root, relative)
    with NamedTemporaryFile(mode="w+b", dir=parent, prefix=".intake-") as staged:
        shutil.copyfileobj(source, staged)
        staged.flush()
        staged.seek(0)
        if hashlib.file_digest(staged, "sha256").hexdigest() != digest:
            raise EvidenceError("Input bytes changed during private staging.")
        os.fsync(staged.fileno())
        try:
            os.link(staged.name, path, follow_symlinks=False)
        except FileExistsError:
            with open_original(root, relative) as already:
                if hashlib.file_digest(already, "sha256").hexdigest() != digest:
                    raise EvidenceError("An immutable intake artifact no longer matches its identifier.")
        parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    return relative


def _save_document(root: Path, category: str, document: dict) -> str:
    payload = _serialized(document)
    digest = _sha(payload)
    _save_immutable(root, category, digest, io.BytesIO(payload))
    return digest


def _stored_manifest(root: Path, digest: str) -> Manifest:
    relative = _named_path("manifests", digest)
    manifest = load_manifest(Path(relative), root)
    if _sha(_serialized(manifest.model_dump(mode="json"))) != digest:
        raise EvidenceError("The staged intake no longer matches its identifier.")
    return manifest


def _read_transaction(conn: psycopg.Connection) -> None:
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


def stage_intake(dsn: str, root: Path, draft_path: Path) -> dict:
    """Copy available new originals into an immutable private store."""
    original = load_manifest(draft_path, root)
    if not original.sources:
        raise EvidenceError("An intake manifest must declare at least one source.")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _read_transaction(conn)
        existing = {
            row["source_id"]: row for row in conn.execute(
                """SELECT source_id, sha256, relative_path, archive_member
                   FROM public.source_pages WHERE source_id = ANY(%s::text[])""",
                ([source.source_id for source in original.sources],),
            )
        }
    sources = []
    locations = []
    staged_assets = {}
    for source in original.sources:
        source_row = existing.get(source.source_id)
        locator = (source.relative_path, source.archive_member)
        if source_row and source_row["relative_path"] is not None:
            prior_locator = (source_row["relative_path"], source_row["archive_member"])
            if locator != prior_locator and (
                source.original_state != "available" or source.sha256 != source_row["sha256"]
            ):
                raise EvidenceError("Intake cannot replace the private locator of an existing source.")
            staged_source = source.model_copy(update={
                "relative_path": prior_locator[0], "archive_member": prior_locator[1],
            })
        elif source.original_state == "available":
            if source.sha256 not in staged_assets:
                with open_original(root, *locator) as stream:
                    staged_assets[source.sha256] = _save_immutable(root, "originals", source.sha256, stream)
            stable = staged_assets[source.sha256]
            staged_source = source.model_copy(update={"relative_path": stable, "archive_member": None})
        else:
            staged_source = source
        sources.append(staged_source)
        locations.append({
            "source_id": source.source_id, "input_path": locator[0], "input_archive_member": locator[1],
            "staged_path": staged_source.relative_path, "original_sha256": source.sha256,
        })
    staged = original.model_copy(update={"sources": sources})
    digest = _save_document(root, "manifests", staged.model_dump(mode="json"))
    _stored_manifest(root, digest)
    inventory_digest = _save_document(root, "inventories", {
        "schema_version": 1, "manifest_sha256": digest, "original_locations": locations,
    })
    return {"manifest_sha256": digest, "inventory_sha256": inventory_digest, "source_positions": len(sources)}


def _report_key(metadata: dict) -> str | None:
    # Optional issuer-qualified identifier recorded by the intake operator.
    value = metadata.get("intake_report_key")
    return value.strip().casefold() if isinstance(value, str) and value.strip() else None


def _page_key(metadata: dict) -> int | None:
    number = metadata.get("page_number")
    return number if type(number) is int and number > 0 else None


def _matches(conn: psycopg.Connection, manifest: Manifest) -> tuple[list[dict], list[dict]]:
    ids = [source.source_id for source in manifest.sources]
    rows = conn.execute(
        f"""SELECT s.*, {_GUARD} AS effective_subject_guard
            FROM public.source_pages s
            WHERE s.source_id = ANY(%s::text[])
               OR s.original_filename = ANY(%s::text[])
               OR s.capture_index = ANY(%s::integer[])
               OR s.sha256 = ANY(%s::text[])
               OR lower(btrim(s.metadata->>'intake_report_key')) = ANY(%s::text[])
            ORDER BY s.capture_index, s.source_id""",
        (ids, [s.original_filename for s in manifest.sources], [s.capture_index for s in manifest.sources],
         [s.sha256 for s in manifest.sources if s.sha256],
         [key for s in manifest.sources if (key := _report_key(s.metadata))]),
    ).fetchall()
    revisions = conn.execute(
        """SELECT a.assertion_id, a.revision, a.source_id, a.concept, a.subject, a.kind,
                  a.status, a.verification, a.event_key, a.raw_value, a.raw_unit, a.operator,
                  COALESCE(
                      (SELECT jsonb_agg(to_jsonb(d) - 'assertion_id' - 'revision' - 'date_index'
                                        ORDER BY d.date_index)
                       FROM public.assertion_dates d
                       WHERE d.assertion_id = a.assertion_id AND d.revision = a.revision),
                      '[]'::jsonb) AS dates
           FROM public.current_assertions a
           WHERE a.assertion_id = ANY(%s::text[]) OR a.event_key = ANY(%s::text[])
           ORDER BY a.assertion_id""",
        ([a.assertion_id for a in manifest.assertions],
         [a.event_key for a in manifest.assertions if a.event_key]),
    ).fetchall()
    return rows, revisions


def _reviewed_claim(assertion, reviews: list, guard: str) -> bool:
    for review in reviews:
        ids = review.details.get("assertion_ids")
        if (
            review.status == "intake_patient_attribution" and review.reviewer and review.reviewer.strip()
            and isinstance(review.details.get("basis"), str) and review.details["basis"] in _ATTRIBUTION_BASES
            and review.reading_id in (None, assertion.reading_id)
            and ((ids is None and guard != "mixed") or (
                isinstance(ids, list) and assertion.assertion_id in ids
                and (guard != "mixed" or review.reading_id == assertion.reading_id)
            ))
        ):
            return True
    return False


def _reviewed_field(assertion, reviews: list) -> bool:
    return any(
        review.status == "intake_field_review" and review.reviewer and review.reviewer.strip()
        and review.reading_id == assertion.reading_id and review.details.get("basis") == "original_page_check"
        and type(review.details.get("assertion_revision")) is int
        and review.details.get("assertion_revision") == assertion.revision
        and review.details.get("assertion_id") == assertion.assertion_id
        for review in reviews
    )


def _reviewed_distinct_candidates(reviews: list) -> set[str]:
    return {
        review.details["candidate_source_id"] for review in reviews
        if review.status == "intake_duplicate_decision" and review.reviewer and review.reviewer.strip()
        and isinstance(review.details.get("basis"), str) and review.details["basis"].strip()
        and isinstance(review.details.get("candidate_source_id"), str)
        and review.details.get("disposition") == "distinct_evidence"
    }


def _source_review(source, source_rows: list[dict], own: dict | None, earlier: list[dict],
                   event_matches: set[str], reviews: list, claims: list, duplicate_links: set[str]) -> dict:
    source_id = source.source_id
    guard = str((own or {}).get("effective_subject_guard") or source.metadata.get("subject_guard") or "").casefold().strip()
    if any(review.status == OTHER_PERSON_REVIEW_STATUS for review in reviews):
        guard = "other_person"
    same_bytes, candidates = set(), set(event_matches)
    blockers = []
    for row in (*source_rows, *earlier):
        target = row["source_id"]
        if target == source_id:
            continue
        if row["capture_index"] == source.capture_index or row["original_filename"] == source.original_filename:
            blockers.append("source_position_or_filename_already_used")
        if row["sha256"] and row["sha256"] == source.sha256:
            if _page_key(row["metadata"]) == _page_key(source.metadata):
                same_bytes.add(target)
            else:
                # A PDF digest identifies the whole file. Its pages remain separate sources.
                continue
        elif _report_key(row["metadata"]) and _report_key(row["metadata"]) == _report_key(source.metadata):
            candidates.add(target)
    if source.eligible and source.original_state != "available":
        blockers.append("eligible_original_not_verified")
    if same_bytes and own is None and not (same_bytes & duplicate_links):
        blockers.append("exact_duplicate_link_required")
    if claims and (duplicate_links or (same_bytes and own is None)):
        blockers.append("duplicate_cannot_add_findings")
    if event_matches:
        blockers.append("event_key_already_linked_to_another_source")
    candidates -= same_bytes
    if claims and candidates - _reviewed_distinct_candidates(reviews):
        blockers.append("suspected_duplicate_needs_review")
    for assertion in claims:
        if assertion.subject.strip().casefold() != "patient":
            continue
        if not source.eligible or guard in _BLOCKED_SUBJECTS or not _reviewed_claim(assertion, reviews, guard):
            blockers.append("patient_attribution_needs_scoped_review")
        if assertion.verification in CONFIRMED_VERIFICATIONS and not _reviewed_field(assertion, reviews):
            blockers.append("verified_assertion_needs_original_field_review")
    return {"source_id": source_id, "capture_index": source.capture_index, "existing_source": own is not None,
            "eligible": source.eligible, "original_state": source.original_state, "sha256": source.sha256,
            "same_bytes": sorted(same_bytes), "suspected_duplicates": sorted(candidates),
            "blockers": sorted(set(blockers))}


def _preview(conn: psycopg.Connection, manifest: Manifest, digest: str) -> dict:
    source_rows, revisions = _matches(conn, manifest)
    current_sources = {row["source_id"]: row for row in source_rows}
    current_assertions = {row["assertion_id"]: row for row in revisions}
    scopes = defaultdict(list)
    by_source = defaultdict(list)
    proposed_links = defaultdict(set)
    stored_links = defaultdict(set)
    event_matches = defaultdict(set)
    for review in manifest.reviews:
        scopes[review.source_id].append(review)
    for link in manifest.group_links:
        if link.relation == "duplicate_representation" and not link.provisional:
            proposed_links[link.source_id].add(link.related_source_id)
    for row in conn.execute(
        """SELECT g.source_id, g.related_source_id FROM public.group_links g
           WHERE g.source_id = ANY(%s::text[]) AND g.relation = 'duplicate_representation'
             AND NOT g.provisional""",
        ([s.source_id for s in manifest.sources],),
    ):
        stored_links[row["source_id"]].add(row["related_source_id"])
    prior_events = defaultdict(set)
    for row in revisions:
        prior_events[(row["event_key"], row["concept"], row["subject"])].add(row["source_id"])
    positions = {s.source_id: s.capture_index for s in manifest.sources}
    proposals = sorted(manifest.assertions, key=lambda a: positions[a.source_id])
    for assertion in proposals:
        by_source[assertion.source_id].append(assertion)
        if assertion.event_key:
            known = prior_events[(assertion.event_key, assertion.concept, assertion.subject)]
            previous = current_assertions.get(assertion.assertion_id)
            if not previous or previous["source_id"] != assertion.source_id or previous["event_key"] != assertion.event_key:
                event_matches[assertion.source_id].update(known - {assertion.source_id})
            known.add(assertion.source_id)
    documents, earlier = [], []
    for source in sorted(manifest.sources, key=lambda item: item.capture_index):
        own = current_sources.get(source.source_id)
        doc = _source_review(source, source_rows, own, earlier, event_matches[source.source_id],
                             scopes[source.source_id], by_source[source.source_id],
                             proposed_links[source.source_id] | stored_links[source.source_id])
        documents.append(doc)
        if own is None:
            earlier.append(source.model_dump(mode="json", exclude={"readings"}))
    fields = {"assertion_id", "revision", "source_id", "concept", "subject", "kind", "status", "verification",
              "event_key", "raw_value", "raw_unit", "operator", "dates"}
    timeline = [{
        "prior": current_assertions.get(a.assertion_id), "proposed": a.model_dump(mode="json", include=fields),
    } for a in manifest.assertions]
    return {
        "schema_version": 1, "manifest_sha256": digest,
        "can_publish": not any(row["blockers"] for row in documents),
        "sources": documents, "timeline_delta": timeline,
        "identity_revision": manifest.identity.revision if manifest.identity is not None else None,
        "review_count": len(manifest.reviews), "group_link_count": len(manifest.group_links),
    }


def preview_intake(dsn: str, root: Path, digest: str) -> dict:
    """Freeze the review against current source matches, findings and original hashes."""
    manifest = _stored_manifest(root, digest)
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        _read_transaction(conn)
        preview = _preview(conn, manifest, digest)
    approval = _save_document(root, "previews", preview)
    return {"manifest_sha256": digest, "preview_sha256": approval, "can_publish": preview["can_publish"],
            "blocked_positions": sum(bool(row["blockers"]) for row in preview["sources"]),
            "proposed_findings": len(preview["timeline_delta"])}


def publish_intake(dsn: str, root: Path, digest: str, approval: str) -> dict:
    """Commit the sealed manifest and its retry receipt in the same writer transaction."""
    manifest = _stored_manifest(root, digest)
    try:
        with open_original(root, _named_path("previews", approval)) as stream:
            approved = stream.read()
    except FileNotFoundError:
        raise EvidenceError("The approved private preview is unavailable.") from None
    if _sha(approved) != approval:
        raise EvidenceError("The approved intake preview no longer matches its identifier.")
    with psycopg.connect(dsn, row_factory=dict_row) as conn, conn.transaction():
        lock_ingest(conn)
        previous = conn.execute(
            "SELECT approval_sha256, receipt FROM public.local_intake_receipts WHERE manifest_sha256 = %s",
            (digest,),
        ).fetchone()
        if previous:
            if approval != previous["approval_sha256"]:
                raise EvidenceError("The intake is already published under a different preview.")
            return {**previous["receipt"], "replay": True}
        fresh = _preview(conn, manifest, digest)
        if approved != _serialized(fresh):
            raise EvidenceError("The intake or relevant database evidence changed. Generate and review a fresh preview.")
        if not fresh["can_publish"]:
            raise EvidenceError("The private intake preview has unresolved publication blockers.")
        inserted = persist_manifest(conn, manifest)
        receipt = {
            "manifest_sha256": digest, "preview_sha256": approval, "inserted": inserted,
            "next_checks": ["retrieval_regression", "encrypted_release_checkpoint"],
        }
        conn.execute(
            """INSERT INTO public.local_intake_receipts (manifest_sha256, approval_sha256, receipt)
               VALUES (%s, %s, %s)""",
            (digest, approval, Jsonb(receipt)),
        )
    return {**receipt, "replay": False}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Stage and publish reviewed local medical-record manifests.")
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("stage").add_argument("manifest", type=Path)
    commands.add_parser("preview").add_argument("manifest_sha256")
    publish = commands.add_parser("publish")
    publish.add_argument("manifest_sha256")
    publish.add_argument("--approve", required=True, metavar="PREVIEW_SHA256")
    args = parser.parse_args(argv)
    try:
        settings = Settings.from_environment()
        root = settings.require_root()
        if args.command == "stage":
            result = stage_intake(settings.require_reader(), root, args.manifest)
        elif args.command == "preview":
            result = preview_intake(settings.require_reader(), root, args.manifest_sha256)
        else:
            result = publish_intake(settings.require_writer(), root, args.manifest_sha256, args.approve)
    except (ConfigurationError, EvidenceError) as exc:
        parser.exit(2, f"{exc}\n")
    except (psycopg.Error, OSError):
        parser.exit(2, "The private intake files or database are unavailable. Check the local operator configuration.\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
