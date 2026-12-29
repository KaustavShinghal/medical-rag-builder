"""Report review gaps with a separate, metadata-only operator grant."""

from __future__ import annotations

from dataclasses import dataclass
import hmac
import json
import os
from pathlib import Path
import secrets
import stat

from .config import private_path
from .local_mcp_evidence import HEX_SHA256, _day, _json_object, _limit, _text
from .scoped_evidence import source_disclosure_scope


REVIEW_TOPICS = frozenset({
    "breast_imaging", "cardiac", "endocrine", "follow_up", "gynecology", "hematology", "imaging", "laboratory",
    "medication", "oncology", "other", "pathology", "procedure", "rheumatology", "sleep", "surgery", "urology",
})
_SCOPE = "patient_report_metadata"
_REQUIRED_GRANT_FIELDS = {"source_id", "original_sha256", "scope", "topic"}
_MAX_GRANT_BYTES = 128 * 1024
_MAX_GRANTS = 100
_TICKET_SECRET = secrets.token_bytes(32)


@dataclass(frozen=True)
class _Grant:
    source_id: str
    original_sha256: str
    topic: str
    report_date: str | None


def _read_grant_file(root: Path, path: Path) -> bytes:
    """Open relative to directory descriptors so a replaced symlink cannot escape the root."""
    if os.name != "posix" or not root.is_absolute():
        raise ValueError("The review grant requires an absolute private root on a POSIX runtime.")
    parts = private_path(root, path).relative_to(root).parts
    if not parts:
        raise ValueError("The review grant must be a file.")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, directory_flags)
    try:
        for part in parts[:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(parts[-1], flags, dir_fd=directory), "rb") as handle:
            info = os.fstat(handle.fileno())
            if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.geteuid()):
                raise ValueError("The review grant must be an operator-owned file with mode 0600.")
            packed = handle.read(_MAX_GRANT_BYTES + 1)
        if len(packed) > _MAX_GRANT_BYTES:
            raise ValueError("The review grant exceeds its size limit.")
        return packed
    finally:
        os.close(directory)


def _load_grants(packed: bytes, release_id: str) -> list[_Grant]:
    data = json.loads(packed, object_pairs_hook=_json_object)
    if (not isinstance(data, dict) or data.keys() != {"release_id", "grants"} or data["release_id"] != release_id
            or not isinstance(data["grants"], list) or len(data["grants"]) > _MAX_GRANTS):
        raise ValueError("Invalid review grant.")
    grants = {}
    for entry in data["grants"]:
        if (not isinstance(entry, dict) or not _REQUIRED_GRANT_FIELDS <= entry.keys()
                or entry.keys() - _REQUIRED_GRANT_FIELDS - {"report_date"} or entry["scope"] != _SCOPE):
            raise ValueError("Invalid review grant entry.")
        source = _text(entry["source_id"], 1024)
        digest, topic, report_date = entry["original_sha256"], entry["topic"], entry.get("report_date")
        if (source != entry["source_id"] or source in grants or not isinstance(digest, str)
                or not HEX_SHA256.fullmatch(digest) or not isinstance(topic, str) or topic not in REVIEW_TOPICS):
            raise ValueError("Invalid review grant entry.")
        _day(report_date)
        grants[source] = _Grant(source, digest, topic, report_date)
    return list(grants.values())


def _matches_source(grant: _Grant, scope: dict) -> bool:
    return (scope.get("source_id") == grant.source_id and scope.get("original_state") == "available"
            and scope.get("sha256") == grant.original_sha256 and scope.get("has_other_person_assertion") is False
            and source_disclosure_scope(scope) == "eligible")


def _ticket(grant: _Grant, release_id: str) -> dict:
    # This value can group results within a local server session. It is never a
    # source locator or an input accepted by evidence tools.
    identity = json.dumps((release_id, grant.source_id, grant.original_sha256)).encode("utf-8")
    identifier = "review-" + hmac.digest(_TICKET_SECRET, identity, "sha256").hex()[:32]
    item = {"ticket_id": identifier, "topic": grant.topic}
    if grant.report_date is not None:
        item["report_date"] = grant.report_date
    return item


def _archive_count(inventory: dict, name: str) -> int | None:
    value = inventory.get(name)
    return value if type(value) is int and value >= 0 else None


def get_record_review_queue(repository, snapshot, *, private_root, grant_path, release_id, limit=12, topic=None) -> dict:
    """List separately approved metadata for review candidates outside the evidence snapshot."""
    _limit(limit, 18)
    if topic is not None:
        topic = _text(topic, 64).casefold().replace(" ", "_").replace("-", "_")
        if topic not in REVIEW_TOPICS:
            raise ValueError("Choose a supported review topic.")
    approved_sources = {row["source_id"] for row in snapshot.rows}
    inventory = snapshot.coverage.get("archive_inventory", {})
    items = []
    if grant_path is not None:
        try:
            packed = _read_grant_file(Path(private_root), Path(grant_path))
            grants = _load_grants(packed, release_id)
        except (OSError, ValueError, RecursionError):
            raise ValueError("The local review metadata grant is unavailable or invalid.") from None

        pending = [grant for grant in grants if grant.source_id not in approved_sources
                   and (topic is None or grant.topic == topic)]
        scopes = repository.get_source_scopes([grant.source_id for grant in pending]) if pending else {}
        items = [_ticket(grant, release_id) for grant in pending if _matches_source(grant, scopes.get(grant.source_id, {}))]
        try:
            if not hmac.compare_digest(packed, _read_grant_file(Path(private_root), Path(grant_path))):
                raise LookupError("The review metadata grant changed during the request.")
        except (OSError, ValueError):
            raise LookupError("The review metadata grant changed during the request.") from None
        items.sort(key=lambda item: (item.get("report_date", ""), item["ticket_id"]), reverse=True)

    return {
        "items": items[:limit],
        "coverage": {
            "grant_status": "configured" if grant_path is not None else "not_configured",
            "approved_source_positions": len(approved_sources),
            "eligible_archive_source_positions": _archive_count(inventory, "eligible_sources"),
            "eligible_archive_sources_without_assertions": _archive_count(inventory, "eligible_without_assertions"),
            "matching_review_tickets": len(items),
            "returned_review_tickets": min(limit, len(items)),
        },
        "truncated": len(items) > limit,
        "interpretation": (
            "Archive counts are aggregate and may include sources outside this permission. Review tickets disclose "
            "operator-approved metadata only. The report date describes the report. A ticket provides neither a "
            "clinical finding nor proof about which procedures were completed."
        ),
    }
