"""Release-scoped read-only evidence for the local MCP transport."""

from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import re
import stat

from .evidence_navigation import EpisodeRequest, get_episode as read_episode
from .retrieval import Repository
from .scoped_evidence import MAX_APPROVED_EXCERPT_CHARS, ApprovedAnchor, project_verified_anchor


MAX_POLICY_BYTES = 1_048_576
MAX_APPROVALS = 2_000
MAX_SCAN_PAGES = 4
SCAN_PAGE_SIZE = 25
DATE_ROLES = frozenset({"event", "specimen", "result", "consultation", "historical", "start", "stop", "report"})
SEARCH_MODES = frozenset({"fts", "alias", "vector", "verified_finding", "rrf", "reranker"})
APPROVAL_FIELDS = frozenset({
    "assertion_id", "revision", "source_id", "reading_id", "original_sha256", "excerpt_sha256",
})
HEX_SHA256 = re.compile(r"[a-f0-9]{64}\Z")
ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
ACCESS_MATERIAL = re.compile(
    r"https?://|www\.|\b(?:password|passwd|passphrase|one[- ]time (?:code|password)|qr code|"
    r"(?:access|security|verification) (?:code|pin|key|token)|portal (?:login|sign[- ]in)|otp)\b", re.IGNORECASE,
)


def _text(value: str, maximum: int, *, empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > maximum or any(ord(ch) < 32 for ch in value):
        raise ValueError("Invalid evidence request.")
    value = value.strip()
    if not value and not empty:
        raise ValueError("Invalid evidence request.")
    return value


def _limit(value: int, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError("Invalid evidence request.")
    return value


def _day(value: str | None) -> date | None:
    if value is None:
        return None
    if not isinstance(value, str) or not ISO_DAY.fullmatch(value):
        raise ValueError("Use an ISO calendar date.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Use an ISO calendar date.") from None


def _json_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate policy fields.")
    return result


def _approval(value: dict) -> ApprovedAnchor:
    if not isinstance(value, dict) or value.keys() != APPROVAL_FIELDS:
        raise ValueError("Invalid policy approval.")
    for name in ("assertion_id", "source_id", "reading_id"):
        if _text(value[name], 1024) != value[name]:
            raise ValueError("Invalid policy identifier.")
    _limit(value["revision"], 2_147_483_647)
    for name in ("original_sha256", "excerpt_sha256"):
        if not isinstance(value[name], str) or not HEX_SHA256.fullmatch(value[name]):
            raise ValueError("Invalid policy digest.")
    return ApprovedAnchor(**value)


def _safe_text(value, maximum: int):
    if (isinstance(value, str) and len(value) <= maximum and all(ord(ch) >= 32 for ch in value)
            and ACCESS_MATERIAL.search(value) is None):
        return value
    return None


def _safe_dates(rows):
    dates = []
    for row in rows[:24]:
        if row.get("role") not in DATE_ROLES:
            continue
        dates.append({
            "role": row["role"], "start_date": _safe_text(row.get("start_date"), 10),
            "end_date": _safe_text(row.get("end_date"), 10), "precision": _safe_text(row.get("precision"), 32),
        })
    return dates


def _result_fields(row):
    values = {name: _safe_text(row.get(name), bound) for name, bound in (
        ("concept", 256), ("kind", 64), ("status", 64), ("raw_value", 256),
        ("raw_unit", 64), ("normalized_value", 128), ("normalized_unit", 64), ("operator", 16),
    )}
    values["dates"] = _safe_dates(row.get("dates") or [])
    if row.get("field_confidence") is not None:
        confidence = str(row["field_confidence"])
        if re.fullmatch(r"(?:0(?:\.[0-9]{1,12})?|1(?:\.0{1,12})?)", confidence):
            values["field_confidence"] = confidence
    return values


def operator_safe_excerpt(excerpt: str) -> bool:
    """Exclude recognizable access material from literal grants and their projection."""
    return (isinstance(excerpt, str) and 1 <= len(excerpt) <= MAX_APPROVED_EXCERPT_CHARS
            and ACCESS_MATERIAL.search(excerpt) is None)


class LocalEvidence:
    """Perform bounded lookups and recheck the operator's literal grants on each call."""

    def __init__(self, repository: Repository, policy_path: Path | str, release_id: str):
        self.repository = repository
        self.policy_path = Path(policy_path)
        self.release_id = _text(release_id, 128)
        if not self.policy_path.is_absolute():
            raise ValueError("The evidence policy path must be absolute.")

    def _policy(self) -> dict[str, ApprovedAnchor]:
        try:
            # Keep policy outside client control. Avoid blocking on a named pipe and
            # reject symlink endpoints on hosts with O_NOFOLLOW.
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            if self.policy_path.is_symlink():
                raise ValueError("Policy must be a regular file.")
            with os.fdopen(os.open(self.policy_path, flags), "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Policy must be a regular file.")
                if os.name == "posix" and (stat.S_IMODE(info.st_mode) & 0o077 or info.st_uid != os.geteuid()):
                    raise ValueError("Policy must be private to the current operator.")
                packed = stream.read(MAX_POLICY_BYTES + 1)
            if len(packed) > MAX_POLICY_BYTES:
                raise ValueError("Policy is too large.")
            policy = json.loads(packed, object_pairs_hook=_json_object)
            if (not isinstance(policy, dict) or policy.keys() != {"release_id", "approvals"}
                    or policy["release_id"] != self.release_id or not isinstance(policy["approvals"], list)
                    or len(policy["approvals"]) > MAX_APPROVALS):
                raise ValueError("Invalid evidence policy.")
            grants = {}
            for value in policy["approvals"]:
                approved = _approval(value)
                if approved.assertion_id in grants:
                    raise ValueError("Duplicate evidence grant.")
                grants[approved.assertion_id] = approved
        except (OSError, ValueError, RecursionError):
            raise ValueError("Local evidence policy is unavailable or invalid.") from None
        return grants

    def _envelope(self, **result):
        return {"release_id": self.release_id, "scope": "bounded_approved_patient_evidence", **result}

    def _project(self, row, grants):
        approval = grants.get(row.get("assertion_id"))
        if approval is None or (row.get("revision"), row.get("source_id"), row.get("reading_id")) != (
            approval.revision, approval.source_id, approval.reading_id,
        ):
            return None
        try:
            evidence = project_verified_anchor(self.repository, approval, accessible_sources={approval.source_id})
        except LookupError:
            return None
        if not operator_safe_excerpt(evidence["excerpt"]):
            return None
        return {**evidence, **_result_fields(row)}

    def _exact(self, lookup, concept, **arguments):
        cursor = None
        seen = set()
        for _ in range(MAX_SCAN_PAGES):
            page = lookup(concept, subject="patient", verification_scope="confirmed",
                          limit=SCAN_PAGE_SIZE, cursor=cursor, **arguments)
            yield from page["items"]
            cursor = page.get("next_cursor")
            if cursor is None or cursor in seen:
                break
            seen.add(cursor)

    def search_history(self, query: str, limit: int = 8) -> dict:
        query, limit = _text(query, 400), _limit(limit, 18)
        grants = self._policy()
        if not grants:
            return self._envelope(items=[], search_modes=[], authorized_vector_hits=0)
        result = self.repository.search_records(query, limit=max(limit * 2, 12), subject="patient",
                                                expand_neighbors=False)
        visible = {}
        vector_sources = set()
        for hit in result["items"]:
            signals = hit.get("signals", {})
            verified = (signals.get("verified_finding") or {}).get("assertion_id")
            candidates = [verified, *(row.get("assertion_id") for row in hit.get("assertions", ()))]
            for assertion_id in dict.fromkeys(candidates):
                approval = grants.get(assertion_id)
                if approval is None or assertion_id in visible or approval.source_id != hit.get("source_id"):
                    continue
                try:
                    row = self.repository.get_assertion(assertion_id)
                except LookupError:
                    continue
                item = self._project(row, grants)
                if item is not None:
                    visible[assertion_id] = item
                    if "vector" in signals:
                        vector_sources.add(item["source_id"])
                    if len(visible) == limit:
                        return self._search_envelope(visible, vector_sources, result)
        return self._search_envelope(visible, vector_sources, result)

    def _search_envelope(self, visible, vector_sources, result):
        return self._envelope(items=list(visible.values()), authorized_vector_hits=len(vector_sources),
                              coverage="bounded_ranked_sample",
                              search_modes=[mode for mode in result.get("modes", ()) if mode in SEARCH_MODES])

    def get_measurements(self, concept: str, limit: int = 25,
                         date_from: str | None = None, date_to: str | None = None) -> dict:
        concept, limit = _text(concept, 256), _limit(limit, 40)
        start, end = _day(date_from), _day(date_to)
        if start and end and start > end:
            raise ValueError("Use an ordered date range.")
        grants = self._policy()
        items = []
        seen = set()
        if grants:
            for row in self._exact(self.repository.get_measurements, concept, date_role="specimen",
                                   date_from=start, date_to=end):
                # Preserve units and comparators. Only collapse exact repeats tied
                # to the same recorded event, even when an event has several values.
                event = row.get("event_key") or row.get("assertion_id")
                key = (event, row.get("concept"), row.get("raw_value"), row.get("raw_unit"), row.get("operator"),
                       tuple((d.get("start_date"), d.get("end_date")) for d in row.get("dates", ())
                             if d.get("role") == "specimen"))
                if key in seen:
                    continue
                item = self._project(row, grants)
                if item is not None:
                    seen.add(key)
                    items.append(item)
                    if len(items) == limit:
                        break
        return self._envelope(items=items, measurement_date_role="specimen", units_normalized_for_comparison=False,
                              coverage="bounded_approved_measurements", result_limit_reached=len(items) == limit)

    def get_episode(self, query: str, concepts: list[str], limit: int = 12) -> dict:
        query, limit = _text(query, 400), _limit(limit, 24)
        if not isinstance(concepts, list) or not 1 <= len(concepts) <= 6:
            raise ValueError("Supply one to six episode concepts.")
        concepts = [_text(concept, 256) for concept in concepts]
        grants = self._policy()
        items = []
        if grants:
            episode = read_episode(self.repository, EpisodeRequest(query=query, concepts=concepts, limit=30))
            for entry in episode["timeline"]:
                item = self._project(entry["assertion"], grants)
                if item is not None:
                    items.append({**item, "phase": _safe_text(entry.get("phase"), 64)})
        return self._envelope(items=items[-limit:], outcome_status="outcome_not_established",
                              coverage="bounded_approved_episode", result_limit_reached=len(items) >= limit)

    def get_evidence(self, assertion_id: str) -> dict:
        assertion_id = _text(assertion_id, 1024)
        grants = self._policy()
        if assertion_id in grants:
            try:
                row = self.repository.get_assertion(assertion_id)
            except LookupError:
                row = {}
            item = self._project(row, grants)
            if item is not None:
                return self._envelope(item=item)
        raise LookupError("Evidence is unavailable.")

    def check_claim(self, concept: str, raw_value: str, raw_unit: str, date_role: str, date: str,
                    operator: str | None = None) -> dict:
        concept, raw_value = _text(concept, 256), _text(raw_value, 256)
        raw_unit, target = _text(raw_unit, 64, empty=True), _day(date)
        if not isinstance(date_role, str) or date_role not in DATE_ROLES or target is None:
            raise ValueError("Supply the exact date and its recorded role.")
        operator = "=" if operator is None else _text(operator, 16)
        if operator not in {"=", "<", ">", "<=", ">=", "≤", "≥", "~", "≈", "range"}:
            raise ValueError("Invalid claim comparator.")
        grants = self._policy()
        matched, alternatives = [], []
        if grants:
            for row in self._exact(self.repository.get_timeline, concept, date_from=target, date_to=target,
                                   date_role=date_role):
                value = row.get("raw_value")
                if value is None or (row.get("raw_unit") or "") != raw_unit:
                    continue
                if not any(d.get("role") == date_role and d.get("start_date") == target.isoformat()
                           and d.get("end_date") == target.isoformat() for d in row.get("dates", ())):
                    continue
                item = self._project(row, grants)
                if item is not None:
                    bucket = matched if value == raw_value and (row.get("operator") or "=") == operator else alternatives
                    if len(bucket) < 8:
                        bucket.append(item)
        if matched and alternatives:
            status = "exact_match_with_different_recorded_values"
        elif matched:
            status = "matching_approved_record"
        elif alternatives:
            status = "different_recorded_values"
        else:
            status = "no_approved_match"
        return self._envelope(status=status, matched=matched, alternatives=alternatives,
                              coverage="bounded_approved_exact_date")
