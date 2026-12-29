"""Translate reviewed profile evidence to schema v1, publish locally, and verify backups."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path

from .builder_profile import (
    ACTIVE_POLICY, ACCESS_MATERIAL, HEX, MAX_APPROVALS, MAX_DOCUMENTS, MAX_ORIGINAL, MAX_PAGES,
    MAX_STATE, PROFILE_FILE, RESTORE_PENDING, BuilderError, Profile, atomic_bytes, checked_root,
    current_approved, digest, file_bytes, find_page, load_json, packed, write_json,
    write_profile_database, validate_reviewed_version, _profile_root,
)

DB_NAME = re.compile(r"mmb_[a-z][a-z0-9_]{0,30}\Z")
DB_MARKER = "Medical Memory Builder dedicated database v1"
MAX_BACKUP_TOTAL = 48 * 1024**3
PUBLICATION = "publication.json"


def _source_filename(doc: dict, page: dict, seen: set[str]) -> str:
    name = doc["filename"]
    if len(doc["pages"]) != 1:
        name += f' [page {page["number"]}]'
    if name in seen:
        name += f' [{doc["sha256"]}]'
    if name in seen:
        raise BuilderError("A generated source filename is ambiguous; contact the local operator.")
    seen.add(name)
    return name


def release_payload(profile: Profile, state: dict) -> tuple[dict, dict]:
    """Manifest includes historical reviewed revisions; policy grants only current approvals."""
    sources, groups, reviews, assertions, approvals = [], [], [], [], []
    admitted = set()
    accepted_readings, identity_ids = set(), set()
    verified_originals = set()
    for entry in state["assertions"]:
        for version in entry["revisions"]:
            if version["review"] and version["review"]["decision"] == "approve":
                admitted.add(version["content"]["source_id"])
                accepted_readings.add(version["content"]["reading_id"])
                identity_ids.add(version["review"]["identity_review_id"])
        if current_approved(profile, state, entry, verified_originals):
            current = entry["revisions"][-1]
            content = current["content"]
            doc, _ = find_page(state, content["source_id"])
            approvals.append({
                "assertion_id": entry["assertion_id"], "revision": current["revision"],
                "source_id": content["source_id"], "reading_id": content["reading_id"],
                "original_sha256": doc["sha256"], "excerpt_sha256": digest(content["excerpt"].encode()),
            })
    filenames = set()
    for doc in state["documents"]:
        included = False
        for page in doc["pages"]:
            filename = _source_filename(doc, page, filenames)
            if page["source_id"] not in admitted:
                continue
            if doc["sha256"] not in verified_originals:
                profile.check_original(doc["sha256"])
                verified_originals.add(doc["sha256"])
            included = True
            sources.append({
                "source_id": page["source_id"], "original_filename": filename,
                "capture_index": page["capture_index"], "sha256": doc["sha256"],
                "relative_path": f'originals/{doc["sha256"]}', "source_class": "medical_record",
                "outcome": "processed", "eligible": True, "document_id": doc["document_id"],
                "metadata": {"page_number": page["number"], "subject_guard": "patient",
                             "original_filename": doc["filename"], "intake_report_key": doc["report_key"],
                             "builder_document_id": doc["document_id"]},
                "readings": [{"reading_id": r["reading_id"], "text": r["text"],
                              "uncertainty": {"origin": r["origin"]}, "is_primary": r["is_primary"],
                              "created_at": r["created_at"]} for r in page["readings"] if r["reading_id"] in accepted_readings],
            })
            for event in page["identity_reviews"]:
                if event["review_id"] not in identity_ids:
                    continue
                reviews.append({
                    "review_id": event["review_id"], "source_id": page["source_id"],
                    "reading_id": event["reading_id"], "status": "builder_source_identity",
                    "reviewer": event["reviewer"], "created_at": event["created_at"],
                    "details": {"decision": event["decision"], "basis": event["basis"],
                                "original_sha256": doc["sha256"], "distinct_evidence": event["distinct"]},
                })
        if included:
            groups.append({"document_id": doc["document_id"], "metadata": {"format": doc["format"]}})
    for entry in state["assertions"]:
        for version in entry["revisions"]:
            review = version["review"]
            if not review or review["decision"] != "approve":
                continue
            value = version["content"]
            doc, page = find_page(state, value["source_id"])
            validate_reviewed_version(doc, page, version)
            identity_event = next((event for event in page["identity_reviews"]
                                   if event["review_id"] == review["identity_review_id"]), None)
            if not identity_event or identity_event["decision"] != "patient":
                raise BuilderError("A historical confirmed revision has no patient attribution review.")
            assertion = {key: field for key, field in value.items() if key not in {"fields", "uncertainty"}}
            assertion.update(
                assertion_id=entry["assertion_id"], revision=version["revision"], verification="human_confirmed",
                created_at=version["created_at"], details={
                    "fields": value["fields"], "builder_reviewed_fields": review["fields"],
                    "builder_identity_review_id": review["identity_review_id"],
                },
            )
            context = {f["name"]: f["raw_value"] for f in value["fields"]
                       if f["name"] in {"site","laterality","modality","specimen","method"}}
            if context:
                assertion["details"]["clinical_context"]=context
            if value.get("uncertainty") is not None:
                assertion["details"]["uncertainty"] = value["uncertainty"]
            if value.get("field_confidence") is not None:
                assertion["details"]["confidence_basis"] = "operator_supplied"
            assertions.append(assertion)
            review_id = f'{entry["assertion_id"]}-v{version["revision"]}'
            reviews.extend([
                {"review_id": f"{review_id}-field", "source_id": value["source_id"], "reading_id": value["reading_id"],
                 "status": "intake_field_review", "reviewer": review["reviewer"], "created_at": review["created_at"],
                 "details": {"basis": "original_page_check", "assertion_id": entry["assertion_id"],
                             "assertion_revision": version["revision"], "fields": review["fields"],
                             "original_sha256": doc["sha256"]}},
                {"review_id": f"{review_id}-subject", "source_id": value["source_id"], "reading_id": value["reading_id"],
                 "status": "intake_patient_attribution", "reviewer": identity_event["reviewer"],
                 "created_at": identity_event["created_at"],
                 "details": {"basis": "original_demographics", "assertion_ids": [entry["assertion_id"]],
                             "operator_basis": identity_event["basis"], "original_sha256": doc["sha256"]}},
            ])
    if len(approvals) > MAX_APPROVALS:
        raise BuilderError("Release exceeds the existing MCP policy limit of 2,000 approvals.")
    manifest = {"schema_version": 1, "sources": sources, "groups": groups, "reviews": reviews,
                "assertions": assertions, "identity": {"identity_id": "canonical", "revision": 1,
                    "details": {"builder_profile_id": state["profile_id"], "label": state["label"]},
                    "created_at": state["created_at"]}}
    release_id = "mmb-" + digest(packed(state))
    policy = {"release_id": release_id, "approvals": approvals}
    if len(packed(policy)) > 1_048_575:
        raise BuilderError("Release exceeds the existing MCP policy byte limit.")
    return manifest, policy


def export_release(profile: Profile, state: dict) -> dict:
    manifest, policy = release_payload(profile, state)
    folder = profile.root / "exports" / policy["release_id"]
    for directory in (folder.parent, folder):
        if not directory.exists():
            directory.mkdir(mode=0o700)
        checked_root(directory)
    for name, value in (("manifest.json", manifest), ("policy.json", policy)):
        path = folder / name
        if path.exists() or path.is_symlink():
            if load_json(path) != value:
                raise BuilderError("Existing release artifact differs from its deterministic contents.")
        else:
            write_json(path, value)
    return {"release_id": policy["release_id"], "manifest": str(folder / "manifest.json"),
            "policy": str(folder / "policy.json"), "approved": len(policy["approvals"]),
            "manifest_assertion_revisions": len(manifest["assertions"]), "manifest_sources": len(manifest["sources"])}


def _validate_for_engine(profile: Profile, manifest: dict):
    # Storage.load_manifest uses POSIX openat flags. Here the only locators are direct,
    # digest-named local originals validated by the profile; storage still owns schema,
    # reference, anchor and transactional database persistence validation.
    from .storage import Manifest
    value = Manifest.model_validate(manifest)
    verified_originals = set()
    for source in value.sources:
        if source.relative_path != f"originals/{source.sha256}" or source.archive_member is not None:
            raise BuilderError("Unexpected original locator in generated manifest.")
        if source.sha256 not in verified_originals:
            profile.check_original(source.sha256)
            verified_originals.add(source.sha256)
        source._original_state = "available"
    return value


def _dsn(env_name: str, database: str, role: str):
    from psycopg.conninfo import conninfo_to_dict
    dsn = os.environ.get(env_name)
    if not dsn:
        raise BuilderError(f"Set {env_name} for this local dedicated database.")
    if any(os.getenv(name) for name in ("PGSERVICE", "PGHOSTADDR", "PGOPTIONS")):
        raise BuilderError("Remove PostgreSQL service, host-address and options environment overrides.")
    try:
        settings = conninfo_to_dict(dsn)
    except Exception:
        raise BuilderError("Invalid PostgreSQL connection settings.") from None
    host = settings.get("host", "")
    if (set(settings) - {"host", "port", "user", "dbname", "password", "passfile", "sslmode", "connect_timeout"}
            or (host != "127.0.0.1" and (os.name != "posix" or not host.startswith("/")))
            or "," in host or "\0" in host or not settings.get("port", "").isdigit()
            or not 1 <= int(settings["port"]) <= 65535 or settings.get("dbname") != database
            or settings.get("user") != f"{database}_{role}"):
        raise BuilderError("Use explicit local host, port, dedicated database and corresponding writer/reader role.")
    return dsn, (host, settings["port"])


def _require_database(connection, database: str, role: str) -> None:
    row = connection.execute(
        """SELECT current_database(), current_user, session_user,
                  shobj_description(d.oid, 'pg_database'), current_setting('transaction_read_only'),
                  r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls,
                  has_schema_privilege(current_user, 'public', 'CREATE'),
                  EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                          WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f')
                            AND has_table_privilege(current_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE'))
           FROM pg_database d JOIN pg_roles r ON r.rolname=current_user WHERE d.datname=current_database()"""
    ).fetchone()
    actual = f"{database}_{role}"
    if not row or tuple(row[:4]) != (database, actual, actual, DB_MARKER) or row[5]:
        raise BuilderError("Database identity is not an explicitly provisioned, unprivileged Medical RAG Builder target.")
    if role == "reader" and (row[4] != "on" or row[6] or row[7]):
        raise BuilderError("The MCP reader must default to read-only transactions and have no data-write privileges.")
    if role == "writer" and (row[4] != "off" or not row[7]):
        raise BuilderError("The writer must have only its provisioned local write role and write access.")


def _require_profile_binding(connection, state: dict):
    identities = connection.execute("SELECT identity_id, details FROM public.identity_profiles").fetchall()
    if identities:
        if identities != [("canonical", {"builder_profile_id": state["profile_id"], "label": state["label"]})]:
            raise BuilderError("The dedicated database already belongs to another profile.")
    else:
        for table in ("source_pages", "readings", "assertions", "document_groups", "source_reviews",
                      "group_links", "source_corrections", "concept_aliases"):
            if connection.execute(f"SELECT EXISTS(SELECT 1 FROM public.{table})").fetchone()[0]:
                raise BuilderError("The dedicated database contains existing evidence without this profile identity.")


def _prepare_chunks(manifest: dict, policy: dict, encoder_directory: str | Path | None):
    from .offline_embeddings import MODEL
    if encoder_directory is None:
        return None, MODEL, {}
    try:
        from .offline_embeddings import LocalEmbeddings
        from .retrieval import _vector_text
        directory = checked_root(encoder_directory)
        encoder = LocalEmbeddings(directory)
        approved = {(item["assertion_id"], item["revision"]) for item in policy["approvals"]}
        spans = {}
        for assertion in manifest["assertions"]:
            if (assertion["assertion_id"], assertion["revision"]) not in approved:
                continue
            anchor = assertion["anchor"]
            key = (assertion["reading_id"], anchor["char_start"], anchor["char_end"])
            if key in spans and spans[key] != assertion["excerpt"]:
                raise BuilderError("Two approved literals disagree at the same reading span.")
            spans[key] = assertion["excerpt"]
        chunks = {}
        keys = list(spans)
        for start in range(0, len(keys), 16):
            batch = keys[start:start + 16]
            vectors = encoder.embed([spans[key] for key in batch])
            if len(vectors) != len(batch):
                raise BuilderError("Offline encoder returned an unexpected result count.")
            chunks.update({key: (digest(spans[key].encode()), _vector_text(vector)) for key, vector in zip(batch, vectors)})
    except (ImportError, OSError, ValueError, RuntimeError):
        raise BuilderError("Offline encoder assets/dependencies are unavailable, mismatched, or an approved excerpt exceeds its token limit. "
                           "Use the pinned assets and encoder extra, or narrow the reviewed excerpt.") from None
    return directory, MODEL, chunks


def _sync_chunks(connection, model: str, wanted: dict, *, enabled: bool) -> dict:
    if enabled and connection.execute(
        "SELECT EXISTS(SELECT 1 FROM public.record_embeddings WHERE model=%s)", (model,),
    ).fetchone()[0]:
        raise BuilderError("Whole-reading embeddings already exist for this model. Use a fresh dedicated profile database.")
    existing = {
        tuple(row[:3]): row[3] for row in connection.execute(
            "SELECT reading_id,char_start,char_end,input_sha256 FROM public.record_embedding_chunks WHERE model=%s",
            (model,),
        ).fetchall()
    }
    removed, inserted = 0, 0
    for key, sha in existing.items():
        if key in wanted and wanted[key][0] == sha:
            continue
        connection.execute(
            "DELETE FROM public.record_embedding_chunks WHERE reading_id=%s AND char_start=%s AND char_end=%s AND model=%s",
            (*key, model),
        )
        removed += 1
    for key, (sha, vector) in wanted.items():
        if existing.get(key) == sha:
            continue
        connection.execute(
            """INSERT INTO public.record_embedding_chunks(reading_id,char_start,char_end,model,embedding,input_sha256)
               VALUES (%s,%s,%s,%s,%s::vector,%s)""", (*key, model, vector, sha),
        )
        inserted += 1
    return {"stored": len(wanted), "inserted": inserted, "stale_removed": removed}


def publish(profile: Profile, state: dict, database: str, encoder_directory: str | Path | None = None) -> dict:
    if not DB_NAME.fullmatch(database):
        raise BuilderError("Database name must be mmb_ followed by a lowercase dedicated profile suffix.")
    try:
        import psycopg
        from .storage import lock_ingest, persist_manifest
    except ImportError:
        raise BuilderError("Install the project MCP extra for local PostgreSQL and MCP publication.") from None
    writer, writer_endpoint = _dsn("MEDRAG_DATABASE_URL", database, "writer")
    reader, reader_endpoint = _dsn("MEDRAG_READ_DATABASE_URL", database, "reader")
    if writer_endpoint != reader_endpoint:
        raise BuilderError("The writer and reader must point to the same explicit local PostgreSQL endpoint.")
    prior_path = profile.root / PUBLICATION
    if prior_path.exists():
        prior = load_json(prior_path)
        if prior["database"] != database or (prior.get("endpoint") is not None and prior["endpoint"] != list(writer_endpoint)):
            raise BuilderError("This profile is already bound to a different local database. Restore to a fresh profile to rebind.")
    manifest, policy = release_payload(profile, state)
    validated = _validate_for_engine(profile, manifest)
    encoder_path, model, chunks = _prepare_chunks(manifest, policy, encoder_directory)
    try:
        with psycopg.connect(reader, connect_timeout=5) as connection:
            _require_database(connection, database, "reader")
        with psycopg.connect(writer, connect_timeout=5) as connection, connection.transaction():
            _require_database(connection, database, "writer")
            lock_ingest(connection)
            _require_profile_binding(connection, state)
            inserted = persist_manifest(connection, validated)
            indexed = _sync_chunks(connection, model, chunks, enabled=encoder_path is not None)
        with psycopg.connect(reader, connect_timeout=5) as connection:
            _require_database(connection, database, "reader")
            for grant in policy["approvals"]:
                row = connection.execute(
                    """SELECT a.revision,a.source_id,a.reading_id,s.sha256,a.excerpt,a.verification,s.original_state
                       FROM public.current_assertions a JOIN public.source_pages s USING(source_id)
                       WHERE a.assertion_id=%s""", (grant["assertion_id"],),
                ).fetchone()
                if (not row or tuple(row[:4]) != (grant["revision"], grant["source_id"], grant["reading_id"],
                                                    grant["original_sha256"])
                        or digest(row[4].encode()) != grant["excerpt_sha256"]
                        or row[5:] != ("human_confirmed", "available")):
                    raise BuilderError("Reader verification failed; no new MCP policy was activated.")
            actual_chunks = {
                tuple(row[:3]): row[3] for row in connection.execute(
                    "SELECT reading_id,char_start,char_end,input_sha256 FROM public.record_embedding_chunks WHERE model=%s",
                    (model,),
                ).fetchall()
            }
            if actual_chunks != {key: value[0] for key, value in chunks.items()}:
                raise BuilderError("Reader verification of exact-span embeddings failed; MCP policy was not activated.")
    except psycopg.Error:
        raise BuilderError("Local PostgreSQL publication failed. Check dedicated provisioning and connection permissions.") from None
    result = export_release(profile, state)
    # Atomic replacement prevents clients from observing a partially written policy.
    publication = {"release_id": policy["release_id"], "database": database, "endpoint": list(writer_endpoint),
                   "policy_sha256": digest(packed(policy)), "embedding_mode": "local" if encoder_path else "lexical",
                   "encoder_directory": str(encoder_path) if encoder_path else None, "embedding_model": model if encoder_path else None}
    write_json(profile.root / PUBLICATION, publication)
    write_json(profile.root / ACTIVE_POLICY, policy)
    return {**result, "database": database, "inserted": inserted, "reader_verified": True,
            "embedding_mode": publication["embedding_mode"], "exact_span_embeddings": indexed}


def serve(profile: Profile, state: dict, encoder_directory: str | Path | None = None,
          reranker_directory: Path | None = None) -> int:
    publication = load_json(profile.root / PUBLICATION)
    _, expected = release_payload(profile, state)
    policy = load_json(profile.root / ACTIVE_POLICY, 1_048_576)
    if (policy != expected or publication["release_id"] != expected["release_id"]
            or publication["policy_sha256"] != digest(packed(expected))):
        raise BuilderError("Local state changed or policy was withheld. Publish the current reviewed release before starting MCP.")
    try:
        import psycopg
        from .local_mcp import main
    except ImportError:
        raise BuilderError("Install the project MCP extra before starting the local stdio server.") from None
    database = publication["database"]
    if not DB_NAME.fullmatch(database):
        raise BuilderError("Invalid dedicated database binding.")
    reader, endpoint = _dsn("MEDRAG_READ_DATABASE_URL", database, "reader")
    if list(endpoint) != publication.get("endpoint"):
        raise BuilderError("The reader must use the dedicated local endpoint from this profile's publication receipt.")
    mode = publication.get("embedding_mode", "lexical")
    if mode == "local":
        from .offline_embeddings import MODEL, verified_files
        if publication.get("embedding_model") != MODEL:
            raise BuilderError("The published encoder version does not match this release.")
        try:
            folder = checked_root(encoder_directory or publication["encoder_directory"])
            verified_files(folder)
        except (OSError, ValueError, TypeError):
            raise BuilderError("The published pinned encoder assets are missing or mismatched.") from None
    elif mode == "lexical" and encoder_directory is None:
        folder = None
    else:
        raise BuilderError("Publish with the explicit encoder directory before enabling local hybrid retrieval.")
    try:
        with psycopg.connect(reader, connect_timeout=5) as connection:
            _require_database(connection, database, "reader")
    except psycopg.Error:
        raise BuilderError("The local reader connection failed.") from None
    # No writer connection, API token, provider key or optional grant is needed by stdio.
    for key in ("MEDRAG_DATABASE_URL", "OPENAI_API_KEY", "MEDRAG_API_TOKEN", "MEDRAG_MCP_REVIEW_QUEUE_GRANT",
                "MEDRAG_MCP_HTTP_TOKEN_FILE", "MEDRAG_MCP_MODEL_DIR","MMB_LOCAL_RERANKER","MMB_ADMIN_DSN"):
        os.environ.pop(key, None)
    os.environ.update({
        "PRIVATE_DATA_ROOT": str(profile.root), "MEDRAG_MCP_POLICY": str(profile.root / ACTIVE_POLICY),
        "MEDRAG_RELEASE_ID": expected["release_id"], "MEDRAG_READ_DATABASE_URL": reader,
        "MEDRAG_MCP_EMBEDDING_MODE": mode, "MEDRAG_LIVE_ENABLED": "0",
    })
    if folder is not None:
        os.environ["MEDRAG_MCP_MODEL_DIR"] = str(folder)
    if reranker_directory is not None:
        if folder is None or not reranker_directory.is_absolute():
            raise BuilderError("Reranking needs a local encoder and an absolute pinned asset directory.")
        os.environ["MMB_LOCAL_RERANKER"]=str(checked_root(reranker_directory))
    return main(["--transport", "stdio"])


def _backup_members(state: dict) -> list[str]:
    if not isinstance(state, dict) or state.get("version") != 1 or not re.fullmatch(r"[a-f0-9]{32}", state.get("profile_id", "")):
        raise BuilderError("Invalid profile backup metadata.")
    if not isinstance(state.get("documents"), list) or len(state["documents"]) > MAX_DOCUMENTS:
        raise BuilderError("Invalid profile document count.")
    digests = set()
    for doc in state["documents"]:
        sha = doc["sha256"]
        if not isinstance(sha, str) or not HEX.fullmatch(sha) or sha in digests:
            raise BuilderError("Invalid or repeated backup original digest.")
        if not isinstance(doc["pages"], list) or not 1 <= len(doc["pages"]) <= MAX_PAGES:
            raise BuilderError("Invalid backup page count.")
        digests.add(sha)
    return ["profile.json", *(f"originals/{sha}" for sha in sorted(digests))]


def backup(profile: Profile, state: dict, destination: str | Path) -> dict:
    destination = Path(os.path.abspath(destination))
    checked_root(destination.parent)
    if destination.exists() or destination.is_symlink():
        raise BuilderError("Choose a new backup filename. Existing files are preserved.")
    members = _backup_members(state)
    total = len(packed(state))
    if sum(profile.original(name.split("/")[1]).stat().st_size for name in members[1:]) + total > MAX_BACKUP_TOTAL:
        raise BuilderError("Backup exceeds the 48 GiB local archive limit.")
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False, prefix=".mmb-backup-") as output:
        temporary = Path(output.name)
    try:
        checks = {}
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            payload = packed(state)
            checks["profile.json"] = digest(payload)
            archive.writestr("profile.json", payload)
            for name in members[1:]:
                sha = name.split("/")[1]
                original = profile.check_original(sha)
                checks[name] = sha
                archive.writestr(name, original)
            archive.writestr("checksums.json", packed({"version": 1, "members": checks}))
        verify_backup(temporary)
        if os.name == "nt":
            # Windows rename refuses an existing target; hard links may be disabled
            # by the filesystem or local sandbox.
            temporary.rename(destination)
        else:
            os.link(temporary, destination)
        info, _ = verify_backup(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return {**info, "path": str(destination), "encrypted": False}


def verify_backup(source: str | Path) -> tuple[dict, dict]:
    source = Path(source)
    try:
        from .builder_profile import _ordinary
        _ordinary(source)
        with zipfile.ZipFile(source, "r") as archive:
            entries = archive.infolist()
            names = [item.filename for item in entries]
            if len(names) != len(set(names)) or len(names) > MAX_DOCUMENTS + 2:
                raise BuilderError("Backup has repeated or excess entries.")
            if sum(item.file_size for item in entries) > MAX_BACKUP_TOTAL or any(
                    item.flag_bits & 1 or item.is_dir()
                    or stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFREG} for item in entries):
                raise BuilderError("Backup has unsupported encrypted/directory members or exceeds the size limit.")
            if "profile.json" not in names or "checksums.json" not in names:
                raise BuilderError("Backup metadata is missing.")
            if archive.getinfo("profile.json").file_size > MAX_STATE or archive.getinfo("checksums.json").file_size > MAX_STATE:
                raise BuilderError("Backup metadata exceeds the size limit.")
            state = json.loads(archive.read("profile.json"))
            checksums = json.loads(archive.read("checksums.json"))
            members = _backup_members(state)
            if set(names) != set(members) | {"checksums.json"} or checksums.get("version") != 1 or set(checksums["members"]) != set(members):
                raise BuilderError("Backup entries do not match the declared profile originals.")
            for name in members:
                item = archive.getinfo(name)
                if item.file_size > (MAX_STATE if name == "profile.json" else MAX_ORIGINAL):
                    raise BuilderError("Backup member exceeds its local size limit.")
                with archive.open(item) as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
                if (actual != checksums["members"][name]
                        or (name.startswith("originals/") and actual != name.split("/")[1])):
                    raise BuilderError("Backup checksum verification failed.")
        return {"verified": True, "originals": len(members) - 1, "profile_state_sha256": digest(packed(state))}, state
    except (OSError, zipfile.BadZipFile, RuntimeError, KeyError, TypeError, UnicodeError, json.JSONDecodeError):
        raise BuilderError("Backup cannot be verified as a valid local profile archive.") from None


def restore(source: str | Path, destination: str | Path) -> dict:
    info, state = verify_backup(source)
    root = _profile_root(destination)
    checked_root(root.parent)
    marker = root / RESTORE_PENDING
    marker_value = {"version": 1, "profile_state_sha256": info["profile_state_sha256"]}
    if root.exists():
        if not any(root.iterdir()):
            write_json(marker, marker_value)
        elif not marker.is_file() or load_json(marker) != marker_value:
            raise BuilderError("Restore into a new directory, or resume an interrupted restore with the same backup.")
    else:
        root.mkdir(mode=0o700)
        write_json(marker, marker_value)
    try:
        originals = root / "originals"
        if not originals.exists():
            originals.mkdir(mode=0o700)
        checked_root(originals)
        with zipfile.ZipFile(source, "r") as archive:
            for name in _backup_members(state)[1:]:
                sha = name.split("/")[1]
                if archive.getinfo(name).file_size > MAX_ORIGINAL:
                    raise BuilderError("Archive changed during restore.")
                with archive.open(name) as stream:
                    value = stream.read(MAX_ORIGINAL + 1)
                if digest(value) != sha:
                    raise BuilderError("Archive changed during restore.")
                path = originals / sha
                if path.exists() or path.is_symlink():
                    if digest(file_bytes(path)) != sha:
                        raise BuilderError("An existing staged restore original does not match its expected bytes.")
                else:
                    atomic_bytes(path, value)
        if not (root / PROFILE_FILE).exists():
            write_profile_database(root, state)
        profile = Profile(root, allow_incomplete_restore=True)
        with profile.state() as restored:
            if digest(packed(restored)) != info["profile_state_sha256"]:
                raise BuilderError("Restored state failed its read-back checksum.")
            release_payload(profile, restored)
        marker.unlink()
    except BuilderError:
        raise
    except (OSError, KeyError, TypeError, ValueError):
        raise BuilderError("Restore did not complete. Retry this destination with the same verified backup.") from None
    return {**info, "restored": True, "profile": str(root), "publication": "publish again to activate MCP"}
