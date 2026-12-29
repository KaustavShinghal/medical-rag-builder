"""Patient-scoped evidence navigation over the read-only repository."""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from .ocr_search import CONFIRMED_VERIFICATIONS
from .retrieval import MAX_EVIDENCE_CHARS, OriginalUnavailable, Repository, open_source_original
from .source_guard import source_is_other_person


MAX_TERMS = 6
MAX_EXACT_ROWS_PER_TERM = 60
MAX_RELATED = 12
CONTEXT_CHARS = 120
MAX_PAGE_IMAGE_BYTES = 8 * 1024 * 1024
DATE_PRIORITY = ("event", "specimen", "consultation", "result", "start", "stop", "historical", "report")
OUTCOME_STATUSES = {"resolved", "cleared", "improved", "worsened", "persistent", "unchanged"}
BLOCKED_GUARDS = {"mixed", "other_person", "relative", "reference"}

EvidenceID = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1024)]
Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class EpisodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    concepts: list[Term] = Field(default_factory=list, max_length=MAX_TERMS)
    outcome_concepts: list[Term] = Field(default_factory=list, max_length=3)
    date_from: date | None = None
    as_of: date | None = None
    limit: int = Field(default=20, ge=1, le=30, strict=True)

    @field_validator("date_from", "as_of", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if value is not None and not (
            isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value)
        ):
            raise ValueError("Use an ISO calendar date.")
        return value

    @model_validator(mode="after")
    def date_window(self):
        if self.date_from is not None and self.as_of is not None and self.date_from > self.as_of:
            raise ValueError("Date window is reversed.")
        return self


class EvidenceSelector(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assertion_id: EvidenceID | None = None
    revision: int | None = Field(default=None, ge=1, le=2_147_483_647, strict=True)
    source_id: EvidenceID | None = None
    reading_id: EvidenceID | None = None
    text_offset: int = Field(default=0, ge=0, le=2_147_483_646, strict=True)

    @model_validator(mode="after")
    def selector(self):
        if (self.assertion_id is None) == (self.source_id is None):
            raise ValueError("Select one assertion or source.")
        if self.assertion_id is not None and (self.reading_id is not None or self.text_offset):
            raise ValueError("The assertion already supplies a reading and location.")
        if self.assertion_id is None and self.revision is not None:
            raise ValueError("A revision requires an assertion.")
        return self


class EvidenceInspectionRequest(EvidenceSelector):
    compare_with: EvidenceSelector | None = None


def _source_allowed(source: dict) -> bool:
    if not source.get("eligible") or source_is_other_person(source):
        return False
    guard = source.get("effective_subject_guard") or (source.get("metadata") or {}).get("subject_guard")
    return not (isinstance(guard, str) and guard.strip().casefold() in BLOCKED_GUARDS)


def _full_page_allowed(source: dict) -> bool:
    return _source_allowed(source) and not source.get("has_other_person_assertion")


def _normalized_label(label: str) -> str:
    return label.strip().casefold()


def _assertion_allowed(row: dict) -> bool:
    return _normalized_label(row.get("subject", "")) == "patient"


def _episode_date(assertion: dict) -> dict | None:
    dates = assertion.get("dates", ())
    if any(value["role"] == "historical" for value in dates):
        # A comparison result never inherits its host report's newer issue date.
        dates = [value for value in dates if value["role"] != "report"]
    for role in DATE_PRIORITY:
        same_role = [value for value in dates if value["role"] == role]
        if same_role:
            if (any(not value.get("start_date") or not value.get("end_date") for value in same_role)
                    or len({(value["start_date"], value["end_date"]) for value in same_role}) != 1):
                return None
            return same_role[0]
    return None


def _phase(row: dict) -> str:
    kind = _normalized_label(row["kind"])
    status = _normalized_label(row["status"])
    if status in {"recommended", "planned", "ordered", "proposed", "scheduled"} or kind == "recommendation":
        return "plan"
    if status == "reported_context" or kind == "reported_context":
        return "reported_context"
    if kind == "procedure" and status in {"performed", "documented", "completed"}:
        return "procedure_record"
    if kind == "medication":
        return "medication_record"
    if status in OUTCOME_STATUSES:
        return "outcome_candidate"
    return "finding"


def _episode_link(row: dict) -> str | None:
    # A shared explicit episode ID can link a later outcome to a tracked problem.
    # A shared event ID would instead suggest multiple representations of one event.
    episode_id = (row.get("details") or {}).get("episode_id")
    return episode_id.strip() if isinstance(episode_id, str) and episode_id.strip() else None


def _outcome_state(rows: list[dict], outcomes: set[tuple[str, int]]) -> dict:
    present = []
    index = {}
    for entry in rows:
        row, when = entry["assertion"], entry["date"]
        episode_id = _episode_link(row)
        if not episode_id or entry["date_scope"] != "in_window" or entry["verification_status"] != "confirmed":
            continue
        if when["role"] not in ("event", "specimen", "consultation", "result"):
            continue
        if entry["phase"] in {"finding", "procedure_record"}:
            index.setdefault(episode_id, []).append(when["end_date"])
        elif (row["assertion_id"], row["revision"]) in outcomes and entry["phase"] == "outcome_candidate":
            present.append((episode_id, when["start_date"], row))
    supported = [
        {"assertion_id": row["assertion_id"], "revision": row["revision"], "status": row["status"]}
        for episode_id, day, row in present if any(prior < day for prior in index.get(episode_id, ()))
    ]
    if supported:
        return {"status": "linked_follow_up_found", "evidence": supported,
                "reason": "Review the linked measurements and any conflicting outcomes before drawing a current conclusion."}
    return {"status": "outcome_unknown", "evidence": [],
            "reason": "This search did not establish a verified later outcome linked to the same episode."}


def _episode_entry(row: dict, request: EpisodeRequest) -> dict | None:
    when = _episode_date(row)
    if when is None:
        scope = "date_unresolved"
    elif request.as_of and when["start_date"] > request.as_of.isoformat():
        return None
    elif request.date_from and when["end_date"] < request.date_from.isoformat():
        return None
    elif request.as_of and when["end_date"] > request.as_of.isoformat():
        scope = "interval_crosses_as_of"
    else:
        scope = "in_window"
    if request.as_of and any(
        value["role"] == "report" and value.get("end_date")
        and value["end_date"] > request.as_of.isoformat() for value in row.get("dates", ())
    ):
        return None
    return {
        "assertion": row, "date": when, "date_scope": scope, "phase": _phase(row),
        "verification_status": "confirmed" if row["verification"] in CONFIRMED_VERIFICATIONS else "review_only",
        "inspect_evidence": {"assertion_id": row["assertion_id"], "revision": row["revision"]},
    }


def _discovery(records: list[dict], scopes: dict) -> list[dict]:
    hits = []
    for row in records:
        if not _full_page_allowed(scopes.get(row["source_id"], {})):
            continue
        assertions = [assertion for assertion in row.get("assertions", ()) if _assertion_allowed(assertion)]
        arguments = {"source_id": row["source_id"]}
        if row.get("reading_id"):
            arguments["reading_id"] = row["reading_id"]
        if row.get("anchor"):
            arguments["text_offset"] = row["anchor"]["char_start"]
        hits.append({
            "source_id": row["source_id"], "reading_id": row.get("reading_id"),
            "anchor": row.get("anchor"), "excerpt": row.get("excerpt"), "relation": row.get("relation"),
            "provisional_relation": row.get("provisional"), "assertions": assertions,
            "signals": row.get("signals", {}),
            "source_subject_association": row.get("source_subject_association"),
            "verification_status": "discovery_only", "date_scope": "independent_date_check_required",
            "inspect_evidence": arguments,
        })
    return hits


def _original_relationships(repository: Repository, entries: list[dict]) -> dict:
    selected = list(dict.fromkeys(
        entry["assertion"]["source_id"] for entry in entries if entry["verification_status"] == "confirmed"
    ))
    if not selected:
        return {"items": [], "truncated": False, "status": "no_confirmed_sources"}
    page = repository.get_original_relationships(selected)
    endpoints = list(dict.fromkeys(
        source_id for row in page["items"] for source_id in (row["source_id"], row["related_source_id"])
    ))
    scopes = repository.get_source_scopes(endpoints) if endpoints else {}
    items = []
    for row in page["items"]:
        original = scopes.get(row["source_id"], {})
        related = scopes.get(row["related_source_id"], {})
        if not (_full_page_allowed(original) and _full_page_allowed(related)):
            continue
        items.append({
            "relation": row["relation"],
            "source_id": row["source_id"], "related_source_id": row["related_source_id"],
            "linked_patient_attribution": "confirmed_on_both_sources" if all(
                scope.get("has_confirmed_patient_assertion") for scope in (original, related)
            ) else "check_linked_source_attribution",
            "evidence_scope": "original_relationship_only", "establishes_outcome": False,
        })
    return {"items": items, "truncated": page["truncated"], "status": "checked"}


def get_episode(repository: Repository, request: EpisodeRequest) -> dict:
    """Return a dated evidence packet and distinguish outcome evidence from search leads."""
    terms = request.concepts or ([request.query] if len(request.query) <= 256 else [])
    unique_terms = dict.fromkeys([*terms, *request.outcome_concepts])
    exact_rows = {}
    outcome_keys = set()
    exact_coverage = []
    for term in unique_terms:
        response = repository.get_timeline(
            term, limit=MAX_EXACT_ROWS_PER_TERM, subject="patient", verification_scope="review",
        )
        exact_coverage.append({"concept": term, "examined": len(response["items"]),
                               "next_cursor": response["next_cursor"]})
        for assertion in response["items"]:
            key = assertion["assertion_id"], assertion["revision"]
            exact_rows[key] = assertion
            if term in request.outcome_concepts:
                outcome_keys.add(key)

    found = repository.search_records(request.query, limit=MAX_RELATED, subject="patient", expand_neighbors=True)
    candidates = found["items"] + found.get("neighbors", [])
    source_ids = list(dict.fromkeys(
        [row["source_id"] for row in exact_rows.values()] + [row["source_id"] for row in candidates]
    ))
    source_scopes = {}
    for offset in range(0, len(source_ids), 100):
        source_scopes.update(repository.get_source_scopes(source_ids[offset:offset + 100]))

    timeline = []
    for row in exact_rows.values():
        scope = source_scopes.get(row["source_id"], {})
        if not _full_page_allowed(scope) or not _assertion_allowed(row):
            continue
        entry = _episode_entry(row, request)
        if entry is not None:
            timeline.append(entry)
    timeline.sort(key=lambda entry: (
        entry["date"] is None, (entry["date"] or {}).get("start_date", ""),
        entry["assertion"]["source_id"], entry["assertion"]["assertion_id"],
    ))
    if len(timeline) > request.limit:
        # Keep the newest dated evidence in a bounded first response.
        dated = [entry for entry in timeline if entry["date"]]
        undated = [entry for entry in timeline if not entry["date"]]
        selected = dated[-request.limit:] + undated[:max(0, request.limit - len(dated))]
    else:
        selected = timeline
    # A dated assertion on a page does not date arbitrary text from that page.
    # Historical snapshots therefore expose exact evidence and withhold raw excerpts.
    if request.as_of is None:
        discovery = _discovery(candidates, source_scopes)
        relationships = _original_relationships(repository, selected)
    else:
        discovery = []
        relationships = {"items": [], "truncated": False, "status": "withheld_for_as_of"}
    suggestions = list(dict.fromkeys(
        row["concept"] for hit in discovery for row in hit["assertions"]
        if row.get("concept") and row["verification"] in CONFIRMED_VERIFICATIONS
    ))
    return {
        "query": request.query, "as_of": request.as_of, "date_from": request.date_from,
        "timeline": selected, "exact_coverage": exact_coverage,
        "timeline_truncated": len(timeline) > len(selected) or any(row["next_cursor"] for row in exact_coverage),
        "outcome": _outcome_state(selected, outcome_keys), "original_relationships": relationships,
        "discovery": discovery, "suggested_concepts_from_discovery": suggestions,
        "search": {"modes": found["modes"], "truncated": found["truncated"],
                   "raw_excerpts_withheld_for_as_of": request.as_of is not None,
                   "neighbors_truncated": found.get("neighbors_truncated", False)},
        "coverage": found["coverage"],
    }


def _original_media(source: dict) -> tuple[str, int | None] | None:
    extension = Path(source["original_filename"]).suffix.lower()
    if extension in {".jpg", ".jpeg"}:
        return "image/jpeg", None
    if extension == ".png":
        return "image/png", None
    if extension == ".pdf":
        page = (source.get("metadata") or {}).get("page_number")
        if type(page) is int and 1 <= page <= 100_000:
            return "image/png", page
    return None


def _original_preview(source: dict, *, has_original_store: bool) -> dict:
    if source.get("original_state") != "available" or not source.get("sha256") or not has_original_store:
        return {"status": "original_unavailable"}
    media = _original_media(source)
    if media is None:
        return {"status": "page_format_or_locator_unavailable"}
    if media[1] is not None and not shutil.which("pdftoppm"):
        return {"status": "pdf_renderer_unavailable", "page_number": media[1]}
    return {"status": "page_preview_supported", "page_number": media[1],
            "open_evidence_page": {"source_id": source["source_id"]}}


def _inspect_one(repository: Repository, selector: EvidenceSelector, private_root: Path | None) -> dict:
    assertion = None
    latest_revision = None
    source_id = selector.source_id
    if selector.assertion_id is not None:
        assertion = repository.get_assertion(selector.assertion_id, revision=selector.revision)
        if not _assertion_allowed(assertion):
            raise LookupError("Evidence is unavailable.")
        source_id = assertion["source_id"]
        latest = repository.get_assertion(selector.assertion_id) if selector.revision is not None else assertion
        latest_revision = latest["revision"]
    current = None if assertion is None else latest_revision == assertion["revision"]
    scope = repository.get_source_scopes([source_id]).get(source_id, {})
    if not _full_page_allowed(scope):
        raise LookupError("Evidence is unavailable.")
    info = repository.get_source(source_id, limit=MAX_RELATED, text_limit=1)
    reading_id = assertion["reading_id"] if assertion is not None else selector.reading_id
    anchor = assertion["anchor"] if assertion is not None else None
    if reading_id is None:
        reading_id = scope.get("preferred_reading_id")
    reading = None
    anchor_status: Literal["matched", "mismatch", "unchecked"] = "unchecked"
    if reading_id is not None:
        if anchor is not None:
            start, end = anchor.get("char_start"), anchor.get("char_end")
            if type(start) is int and type(end) is int and 0 <= start < end and end - start <= MAX_EVIDENCE_CHARS:
                literal = repository.get_reading(source_id, reading_id, text_offset=start, text_limit=end - start)
                anchor_status = "matched" if literal["text"] == assertion["excerpt"] else "mismatch"
                offset = max(0, start - CONTEXT_CHARS)
                limit = min(MAX_EVIDENCE_CHARS, end - offset + CONTEXT_CHARS)
            else:
                offset, limit = 0, 2_000
        else:
            offset, limit = selector.text_offset, 2_000
        reading = repository.get_reading(source_id, reading_id, text_offset=offset, text_limit=limit)
    links = info["links"]
    related_ids = {row["related_source_id"] for row in links} | {row["source_id"] for row in links}
    related_ids.discard(source_id)
    related_scopes = repository.get_source_scopes(sorted(value for value in related_ids if value))
    related = []
    for row in links:
        target = row["related_source_id"] if row["source_id"] == source_id else row["source_id"]
        if _full_page_allowed(related_scopes.get(target, {})):
            related.append({
                "relation": row["relation"], "provisional": row["provisional"],
                "inspect_evidence": {"source_id": target},
            })
    original = _original_preview(scope, has_original_store=private_root is not None)
    top_level_source = {key: scope.get(key) for key in (
        "source_id", "capture_index", "source_class", "document_id", "outcome", "original_state", "sha256",
    )}
    review_status = "review_only"
    if current is False:
        review_status = "historical_revision"
    elif assertion and assertion["verification"] in CONFIRMED_VERIFICATIONS and anchor_status == "matched":
        review_status = "confirmed_assertion"
    return {
        "source": top_level_source, "assertion": assertion, "reading": reading, "anchor_status": anchor_status,
        "selected_revision_is_current": current, "latest_revision": latest_revision,
        "subject_status": "confirmed_patient_assertion_on_page" if scope.get("has_confirmed_patient_assertion")
        else "review_subject_before_use",
        "review_status": review_status,
        "reviews": info["reviews"], "corrections": info["corrections"], "related_sources": related,
        "page_assertions": [row for row in info["anchor_items"] if _assertion_allowed(row)],
        "original": original,
        "coverage": {"related_truncated": info["links_truncated"], "reviews_truncated": info["reviews_truncated"],
                     "corrections_truncated": info["corrections_truncated"],
                     "page_assertions_truncated": info["next_anchor_cursor"] is not None},
    }


def inspect_evidence(repository: Repository, request: EvidenceInspectionRequest, private_root: Path | None) -> dict:
    entries = [_inspect_one(repository, request, private_root)]
    if request.compare_with is not None:
        entries.append(_inspect_one(repository, request.compare_with, private_root))
    return {"items": entries, "comparison_status": "evidence_for_review" if len(entries) > 1 else "single_source"}


def open_evidence_page(repository: Repository, private_root: Path, source_id: str) -> tuple[bytes, str]:
    """Serve a verified image or a single source-bound PDF page, never a whole PDF."""
    source = repository.get_source_scopes([source_id]).get(source_id, {})
    if not _full_page_allowed(source):
        raise LookupError("Evidence is unavailable.")
    media = _original_media(source)
    if media is None:
        raise OriginalUnavailable("Original page format or locator unavailable.")
    media_type, page = media
    original = open_source_original(private_root, source)
    if page is None:
        signature = b"\x89PNG\r\n\x1a\n" if media_type == "image/png" else b"\xff\xd8\xff"
        if original.startswith(signature):
            return original, media_type
        raise OriginalUnavailable("Original file type does not match source metadata.")
    renderer = shutil.which("pdftoppm")
    if renderer is None:
        raise RuntimeError("PDF page rendering is unavailable.")
    try:
        result = subprocess.run(
            [renderer, "-f", str(page), "-l", str(page), "-singlefile", "-scale-to", "1600", "-png", "-"],
            input=original, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise OriginalUnavailable("The PDF page could not be rendered.") from None
    image = result.stdout
    if len(image) > MAX_PAGE_IMAGE_BYTES or not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise OriginalUnavailable("The PDF page image is unavailable.")
    return image, media_type
