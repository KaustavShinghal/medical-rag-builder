"""Guided local Medical RAG Builder. Run --help for the review workflow."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path

from .builder_profile import (
    ACTIVE_POLICY, DATE_ROLES, MAX_READING, BuilderError, Profile, add_document, current_approved,
    file_bytes, find_assertion, find_page, identity_current, identity_decision, make_draft,
    review_assertion, review_fields, safe_line, set_reading,
)
from .builder_release import backup, export_release, publish, restore, serve, verify_backup


def _parser():
    parser = argparse.ArgumentParser(prog="medical-memory", description=__doc__,
        epilog="Start with init or demo, then add, show, identity, draft, review and query. "
               "The local PostgreSQL/MCP bridge is optional.")
    parser.add_argument("--profile", type=Path, help="Explicit local single-profile directory, outside the code checkout.")
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("init", help="Create a new, empty single-person profile.")
    command.add_argument("--label", required=True, help="Private reference label; this does not establish source identity.")
    commands.add_parser("doctor", help="Check local dependencies, profile and original hashes.")
    commands.add_parser("demo", help="Build and query a clearly fictional, offline example in a new profile.")
    command = commands.add_parser("folder", help="Preview a flat directory or stage its unchanged files after review.")
    command.add_argument("directory", type=Path)
    command.add_argument("--confirm", help="Exact digest of the reviewed inventory and profile.")
    command = commands.add_parser("add", help="Stage one immutable original and inspect its page preview.")
    command.add_argument("file", type=Path)
    command.add_argument("--report-key", help="Optional issuer-qualified report identifier as seen on the original.")
    commands.add_parser("board", help="Write a sensitive, offline HTML review snapshot inside this profile.")
    commands.add_parser("sources", help="List staged pages, hashes, reading and attribution state.")
    command = commands.add_parser("show", help="Inspect a source page, its local file and current reading.")
    command.add_argument("source")
    command.add_argument("--page", type=int)
    command = commands.add_parser("reading", help="Supply a UTF-8 reading or append a corrected reading.")
    command.add_argument("source")
    command.add_argument("--page", type=int)
    command.add_argument("--file", required=True, type=Path)
    command = commands.add_parser("identity", help="Record explicit human attribution for the current page.")
    command.add_argument("source")
    command.add_argument("--page", type=int)
    command.add_argument("--decision", choices=("patient", "hold", "other_person"), required=True)
    command.add_argument("--reviewer", required=True)
    command.add_argument("--basis", required=True, help="Source-based reason for the attribution or hold.")
    command.add_argument("--confirm-original", action="store_true", help="I inspected the original page and its identity evidence.")
    command.add_argument("--distinct", action="store_true", help="I resolved possible duplicate report/name matches as distinct evidence.")
    command = commands.add_parser("draft", help="Create an anchored field or revise an existing assertion.")
    command.add_argument("source")
    command.add_argument("--page", type=int)
    command.add_argument("--concept", required=True)
    command.add_argument("--kind", default="observation", help="Recorded assertion kind, e.g. observation, medication.")
    command.add_argument("--status", default="reported", help="Evidence status, e.g. reported, prescribed, suspected.")
    command.add_argument("--excerpt", required=True, help="Exact literal from the current page reading (800 characters maximum).")
    command.add_argument("--start", type=int, help="Zero-based character start, required if exact excerpt occurs more than once.")
    command.add_argument("--raw-value", help="Literal value occurring inside the assertion excerpt.")
    command.add_argument("--raw-unit", help="Literal unit occurring inside the assertion excerpt.")
    command.add_argument("--operator", help="Literal comparator occurring inside the assertion excerpt.")
    command.add_argument("--date", dest="raw_date", help="Normalized ISO day YYYY-MM-DD, or omit.")
    command.add_argument("--date-text", help="Exact original date wording if different from normalized ISO day, or unknown date.")
    command.add_argument("--date-role", choices=DATE_ROLES, default="specimen")
    command.add_argument("--date-excerpt", help="Separate literal source excerpt with the recorded date.")
    command.add_argument("--date-start", type=int, help="Zero-based character start for repeated date text.")
    command.add_argument("--report-day", help="Separate, literal ISO issue date. Use with an exact clinical date only.")
    command.add_argument("--report-start", type=int, help="Select the zero-based start of the printed issue date when repeated.")
    command.add_argument("--confidence", help="Optional human-supplied field confidence between 0 and 1; omitted means unscored.")
    command.add_argument("--uncertainty", help="Optional operator uncertainty note; use hold when the field is not ready.")
    for field in ("site","laterality","modality","specimen","method","reference-range"):
        command.add_argument("--"+field,help="Exact wording within the approved excerpt. Requires review.")
    command.add_argument("--accession", help="Printed unique laboratory accession identifier for a shared collection.")
    command.add_argument("--collection-time", help="Exact unique printed specimen timestamp YYYY-MM-DD HH:MM[:SS].")
    command.add_argument("--revise", help="Existing assertion ID to append a new revision to.")
    command = commands.add_parser("review", help="Confirm each supplied field against the original page, or hold.")
    command.add_argument("assertion")
    command.add_argument("--decision", choices=("approve", "hold"), required=True)
    command.add_argument("--reviewer", required=True)
    command.add_argument("--confirm-original", action="store_true")
    command.add_argument("--confirm-field", action="append", default=[], metavar="FIELD",
                         help="Individually confirmed field name, repeat for every supplied field; omit for guided prompts.")
    commands.add_parser("status", help="Review current page and field readiness.")
    command = commands.add_parser("query", help="Offline exact-substring query over current approved local fields.")
    command.add_argument("term")
    commands.add_parser("export", help="Write deterministic schema-v1 manifest and release-bound candidate policy.")
    command = commands.add_parser("backup", help="Create and verify an UNENCRYPTED local ZIP backup.")
    command.add_argument("file", type=Path)
    command = commands.add_parser("verify-backup", help="Check a backup's member inventory and SHA-256 hashes.")
    command.add_argument("file", type=Path)
    command = commands.add_parser("restore", help="Verify and restore a ZIP into a nonexistent profile directory.")
    command.add_argument("file", type=Path)
    command = commands.add_parser("publish", help="Import a reviewed release into an explicitly provisioned local PostgreSQL database.")
    command.add_argument("--confirm-database", required=True)
    command.add_argument("--encoder-dir", type=Path, help="Optional pinned local encoder assets for exact approved-span hybrid retrieval.")
    command = commands.add_parser("serve", help="Start the current published release with the existing guarded MCP over stdio.")
    command.add_argument("--encoder-dir", type=Path, help="Optional path for the same pinned local encoder assets already published.")
    command.add_argument("--reranker-dir", type=Path, help="Optional experimental local cross-encoder. Never used by default.")
    return parser


def _source_list(state: dict):
    return [{
        "document_id": doc["document_id"], "filename": doc["filename"], "original_sha256": doc["sha256"],
        "aliases": doc.get("aliases", []), "report_key": doc.get("added_report_key") or doc["report_key"], "format": doc["format"], "preview_state": doc["preview_state"], "possible_duplicates": doc["possible_duplicates"],
        "pages": [{
            "source_id": page["source_id"], "page": page["number"], "reading_versions": len(page["readings"]),
            "attribution": "patient" if identity_current(page) else (
                page["identity_reviews"][-1]["decision"] if page["identity_reviews"] and
                page["identity_reviews"][-1]["decision"] != "patient" else "held_until_review"),
        } for page in doc["pages"]],
    } for doc in state["documents"]]


def _query(profile: Profile, state: dict, term: str):
    if not isinstance(term, str) or not term.strip() or len(term) > 256:
        raise BuilderError("Query a nonempty concept or short phrase of at most 256 characters.")
    query = term.strip().casefold()
    items, withheld = [], 0
    verified_originals = set()
    for entry in state["assertions"]:
        version = entry["revisions"][-1]
        content = version["content"]
        if query not in content["concept"].casefold() and query not in content["excerpt"].casefold():
            continue
        if not current_approved(profile, state, entry, verified_originals):
            withheld += 1
            continue
        doc, page = find_page(state, content["source_id"])
        items.append({
            "concept": content["concept"], "kind": content["kind"], "status": content["status"],
            "raw_value": content["raw_value"], "raw_unit": content["raw_unit"], "operator": content["operator"],
            "dates": content["dates"], "verification": "human_confirmed", "field_confidence": content.get("field_confidence"),
            "uncertainty": content.get("uncertainty"),
            "citation": {"original_filename": doc["filename"], "page": page["number"],
                         "original_sha256": doc["sha256"], "source_id": content["source_id"],
                         "reading_id": content["reading_id"], "assertion_id": entry["assertion_id"],
                         "revision": version["revision"], "anchor": content["anchor"], "excerpt": content["excerpt"]},
        })
    return {"scope": "local_exact_reviewed_fields", "query": term, "approved_results": items,
            "matching_fields_withheld": withheld, "coverage": "Search covers staged field drafts only; "
            "absence of a reviewed result is not evidence of clinical absence."}


def _status(profile: Profile, state: dict):
    assertions = []
    verified_originals = set()
    for entry in state["assertions"]:
        version = entry["revisions"][-1]
        assertions.append({
            "assertion_id": entry["assertion_id"], "revision": version["revision"],
            "source_id": version["content"]["source_id"], "concept": version["content"]["concept"],
            "state": "approved" if current_approved(profile, state, entry, verified_originals) else "withheld",
            "review_required_fields": list(review_fields(version)),
        })
    return {"profile_id": state["profile_id"], "fictional": state["fictional"], "label": state["label"],
            "sources": _source_list(state), "assertions": assertions,
            "approved_fields": sum(item["state"] == "approved" for item in assertions),
            "withheld_fields": sum(item["state"] == "withheld" for item in assertions)}


def _doctor(profile_path: Path | None):
    modules = {module: importlib.util.find_spec(module) is not None
               for module in ("pypdf", "PIL", "psycopg", "pydantic", "mcp", "llama_index", "pgvector",
                              "numpy", "onnxruntime", "tokenizers")}
    result = {"python": sys.version.split()[0], "offline_builder": True, "dependencies": modules,
              "pdf_text_preview": modules["pypdf"], "image_metadata_validation": modules["PIL"],
              "local_postgres_mcp": all(modules[module] for module in ("psycopg", "pydantic", "mcp", "llama_index", "pgvector")),
              "local_encoder_dependencies": all(modules[module] for module in ("numpy", "onnxruntime", "tokenizers")),
              "note": "No API or remote checks performed. Database role verification occurs during publish or serve."}
    if profile_path is not None:
        profile = Profile(profile_path)
        with profile.state() as state:
            for doc in state["documents"]:
                profile.check_original(doc["sha256"])
            result["local_policy_status"]="unpublished"
            if (profile.root/ACTIVE_POLICY).is_file():
                from .builder_profile import load_json
                from .builder_release import release_payload
                active=load_json(profile.root/ACTIVE_POLICY,1_048_576)
                current=release_payload(profile,state)[1]
                result["local_policy_status"]="current" if active==current else "stale"
                result["current_local_grants"]=len(active["approvals"]) if active==current else 0
            result.update(profile=str(profile.root), originals_verified=len(state["documents"]),
                          profile_id=state["profile_id"], fictional=state["fictional"],
                          active_policy_exists=(profile.root / ACTIVE_POLICY).is_file())
    return result


DEMO_APRIL = (
    "FICTIONAL MEDICAL RAG BUILDER DEMONSTRATION\n"
    "Name: Alex Synthetic\n"
    "Specimen date: 2026-04-10\n"
    "Sample marker: 42 fictional units\n"
    "Unreviewed interpretation: condition suspected\n"
)
DEMO_SEPTEMBER = (
    "FICTIONAL MEDICAL RAG BUILDER DEMONSTRATION\n"
    "Name: Alex Synthetic\n"
    "Report printed: 2026-09-18\n"
    "Historical comparison from 2026-04-10: Sample marker: 42 fictional units\n"
    "No new sample recorded for this marker.\n"
)


def _demo(root: Path):
    if root.exists() and (root / "profile.sqlite3").is_file():
        profile = Profile(root)
        with profile.state() as existing:
            if not existing["fictional"] or existing["label"] != "Alex Synthetic (FICTIONAL DEMO)":
                raise BuilderError("The offline demo requires its own new fictional profile.")
    else:
        profile = Profile.create(root, "Alex Synthetic (FICTIONAL DEMO)", fictional=True)
    with profile.state(write=True) as state:
        april, _ = add_document(profile, state, "synthetic-lab-20260410.txt", DEMO_APRIL.encode(),
                                report_key="fictional-lab/FICT-APR", demo_id="demo-synthetic-lab-20260410")
        september, _ = add_document(profile, state, "synthetic-comparison-20260918.txt", DEMO_SEPTEMBER.encode(),
                                    report_key="fictional-lab/FICT-SEP", demo_id="demo-synthetic-comparison-20260918")
        for doc in (april, september):
            identity_decision(profile, doc, doc["pages"][0], decision="patient", reviewer="Demo operator",
                              basis="Fictional named subject on the example original.", checked_original=True)
        marker = make_draft(state, april, april["pages"][0], concept="sample marker", kind="observation",
                            status="reported", excerpt="Sample marker: 42 fictional units", raw_value="42",
                            raw_unit="fictional units", raw_date="2026-04-10", date_role="specimen",
                            demo_id="demo-sample-marker")
        review_assertion(profile, state, marker, decision="approve", reviewer="Demo operator",
                         confirmed=set(review_fields(marker["revisions"][-1])), checked_original=True)
        make_draft(state, april, april["pages"][0], concept="unreviewed interpretation", kind="assessment",
                   status="suspected", excerpt="Unreviewed interpretation: condition suspected",
                   demo_id="demo-unreviewed-interpretation")
        make_draft(state, september, september["pages"][0], concept="sample marker", kind="observation",
                   status="historical comparison", excerpt="Sample marker: 42 fictional units", raw_value="42",
                   raw_unit="fictional units", raw_date="2026-04-10", date_role="historical",
                   demo_id="demo-september-historical-comparison")
        result = {"fictional": True, "profile": str(profile.root), "marker_query": _query(profile, state, "sample marker"),
                  "interpretation_query": _query(profile, state, "unreviewed interpretation"),
                  "explanation": "The September print date belongs to a report repeating an April comparison. "
                                 "Its draft remains withheld; the single approved specimen date is 2026-04-10."}
    return result


def _guided_review(args, profile, state):
    entry = find_assertion(state, args.assertion)
    version = entry["revisions"][-1]
    doc, page = find_page(state, version["content"]["source_id"])
    fields = review_fields(version)
    confirmed = set(args.confirm_field)
    original = args.confirm_original
    if args.decision == "approve" and not confirmed:
        if not sys.stdin.isatty():
            raise BuilderError("Use repeated --confirm-field flags in non-interactive mode. Run status for the required fields.")
        print(f"Original to inspect: {profile.original(doc['sha256'])}")
        print(f"Captured filename: {safe_line(doc['filename'], 255)}, page {page['number']}")
        print("Compare each value and attribution directly against that original.")
        if not original:
            original = input("I inspected the original and compared this reading [y/N] ").strip().casefold() == "y"
        for name, value in fields.items():
            if input(f"Confirm {name} = {safe_line(str(value), 800)} [y/N] ").strip().casefold() == "y":
                confirmed.add(name)
    result = review_assertion(profile, state, entry, decision=args.decision, reviewer=args.reviewer,
                              confirmed=confirmed, checked_original=original)
    return {"assertion_id": args.assertion, "revision": result["revision"], "review": result["review"]}


def _run(args):
    command = args.command
    if command == "doctor":
        return _doctor(args.profile)
    if command == "verify-backup":
        info, _ = verify_backup(args.file)
        return info
    if args.profile is None:
        raise BuilderError("Provide --profile with an explicit local directory before the command.")
    if command == "init":
        profile = Profile.create(args.profile, args.label)
        return {"created": True, "profile": str(profile.root), "next": "add an original or run doctor"}
    if command == "demo":
        return _demo(args.profile)
    if command == "restore":
        return restore(args.file, args.profile)
    profile = Profile(args.profile)
    if command == "folder":
        from .folder import stage_folder
        return stage_folder(profile, args.directory, args.confirm)
    if command == "serve":
        with profile.state() as state:
            snapshot = state
        return serve(profile, snapshot, args.encoder_dir, args.reranker_dir)
    mutating = command in {"add", "reading", "identity", "draft", "review", "publish"}
    with profile.state(write=mutating) as state:
        if command == "board":
            from .review_board import board
            return board(profile, state)
        if command == "sources":
            return {"sources": _source_list(state)}
        if command == "status":
            return _status(profile, state)
        if command == "query":
            return _query(profile, state, args.term)
        if command == "add":
            doc, duplicate = add_document(profile, state, args.file.name, file_bytes(args.file), report_key=args.report_key)
            return {"duplicate_exact_bytes": duplicate, "staged": _source_list({"documents": [doc]})[0],
                    "preview": [{"page": page["number"], "preview_text": safe_line(page["readings"][-1]["text"], 600)
                                 if page["readings"] else None} for page in doc["pages"]],
                    "next": "Exact copy. Check current attribution and any new duplicate holds." if duplicate else "Inspect the original and current page reading before explicitly reviewing identity."}
        if command in {"show", "reading", "identity", "draft"}:
            doc, page = find_page(state, args.source, args.page)
            if command == "show":
                profile.check_original(doc["sha256"])
                return {"filename": doc["filename"], "source_id": page["source_id"], "page": page["number"],
                        "original": str(profile.original(doc["sha256"])), "original_sha256": doc["sha256"],
                        "preview_state": doc["preview_state"], "possible_duplicates": doc["possible_duplicates"],
                        "readings": page["readings"], "identity_reviews": page["identity_reviews"]}
            if command == "reading":
                try:
                    value = file_bytes(args.file, MAX_READING * 4).decode("utf-8-sig")
                except UnicodeError:
                    raise BuilderError("Supply a UTF-8 page reading.") from None
                result = set_reading(profile, doc, page, value)
                return {"reading_id": result["reading_id"], "source_id": page["source_id"],
                        "versions": len(page["readings"]), "current_identity_confirmed": identity_current(page)}
            if command == "identity":
                return identity_decision(profile, doc, page, decision=args.decision, reviewer=args.reviewer,
                                         basis=args.basis, distinct=args.distinct, checked_original=args.confirm_original)
            values = {key: getattr(args, key) for key in ("concept", "kind", "status", "excerpt", "start", "raw_value",
                      "raw_unit", "operator", "raw_date", "date_text", "date_role", "date_excerpt", "date_start",
                      "report_day", "report_start", "confidence", "uncertainty", "site", "laterality", "modality", "specimen", "method", "collection_time", "accession", "reference_range", "revise")}
            entry = make_draft(state, doc, page, **values)
            version = entry["revisions"][-1]
            return {"assertion_id": entry["assertion_id"], "revision": version["revision"], "review_required_fields": review_fields(version)}
        if command == "review":
            return _guided_review(args, profile, state)
        if command == "export":
            return export_release(profile, state)
        if command == "backup":
            return backup(profile, state, args.file)
        if command == "publish":
            return publish(profile, state, args.confirm_database, args.encoder_dir)
    raise BuilderError("Unknown operator command.")


def _emit(value):
    # Ensure terminal control sequences cannot be injected by source material.
    rendered = json.dumps(value, ensure_ascii=True, indent=2)
    print(rendered)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        result = _run(args)
        if args.command == "serve":
            return int(result)
        _emit(result)
        return 0
    except BuilderError as error:
        print(f"Medical RAG Builder: {error}", file=sys.stderr)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        print("Medical RAG Builder: the local operation could not complete. "
              "Check the profile, source format, dependency and filesystem permissions.", file=sys.stderr)
    except KeyboardInterrupt:
        print("Medical RAG Builder: interrupted. Committed state is preserved.", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
