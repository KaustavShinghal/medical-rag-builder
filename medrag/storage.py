"""Private source ingestion and append-only, reading-anchored evidence storage.

The v1 manifest is JSON. It enumerates source pages in capture order, nests
reading versions beneath their source, and may provide identity reference,
document groups and links, review events, correction overlays, concept aliases,
and assertion revisions. See the models below for the public field schema.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import os
import re
import stat
import tarfile
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Annotated, BinaryIO, Literal

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PrivateAttr,
    StrictBool,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Identifier = Annotated[str, StringConstraints(pattern=r"\S")]
PositiveInt = Annotated[int, Field(gt=0, le=2_147_483_647, strict=True)]
CaptureIndex = Annotated[int, Field(ge=0, le=2_147_483_647, strict=True)]
Confidence = Annotated[Decimal, Field(ge=0, le=1)]
Metadata = dict[str, JsonValue]
OriginalState = Literal["available", "missing", "not_provided"]
MIGRATION_LOCK = 0x4D5241470001
INGEST_LOCK = 0x4D5241470002


class EvidenceError(ValueError):
    """Invalid input or evidence identity; messages omit private record values."""


class StorageModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", hide_input_in_errors=True, allow_inf_nan=False, revalidate_instances="always",
    )


class Reading(StorageModel):
    reading_id: Identifier
    text: str
    page_confidence: Decimal | None = None
    uncertainty: Metadata | list[JsonValue] = Field(default_factory=dict)
    is_primary: StrictBool | None = None
    created_at: AwareDatetime | None = None


def _relative_parts(location: str) -> tuple[str, ...]:
    parts = tuple(location.split("/"))
    if any(part in {"", ".", ".."} or "\\" in part or "\0" in part for part in parts):
        raise EvidenceError("Original and manifest paths must be relative to the private data root")
    return parts


class Source(StorageModel):
    source_id: Identifier | None = None
    original_filename: Annotated[str, StringConstraints(min_length=1)]
    capture_index: CaptureIndex | None = None
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{64}$")] | None = None
    relative_path: str | None = None
    archive_member: str | None = None
    source_class: Label
    outcome: Label
    eligible: StrictBool
    document_id: Identifier | None = None
    metadata: Metadata = Field(default_factory=dict)
    readings: list[Reading] = Field(default_factory=list)
    _original_state: OriginalState = PrivateAttr(default="not_provided")

    @property
    def original_state(self) -> OriginalState:
        """Availability observed during private manifest loading."""
        return self._original_state

    @field_validator("relative_path", "archive_member")
    @classmethod
    def validate_relative_path(cls, value: str | None) -> str | None:
        if value is not None:
            _relative_parts(value)
        return value

    @model_validator(mode="after")
    def validate_source(self) -> Source:
        if not self.original_filename.strip():
            raise EvidenceError("Original filename must contain a non-whitespace character")
        if self.source_id is None:
            self.source_id = self.original_filename
        if self.sha256 is not None:
            self.sha256 = self.sha256.lower()
        if self.archive_member is not None and self.relative_path is None:
            raise EvidenceError("An archive member requires a relative archive path")
        if sum(reading.is_primary is True for reading in self.readings) > 1:
            raise EvidenceError("A source can designate only one primary reading")
        return self


class DocumentGroup(StorageModel):
    document_id: Identifier
    metadata: Metadata = Field(default_factory=dict)


class GroupLink(StorageModel):
    source_id: Identifier
    related_source_id: Identifier | None = None
    relation: Label
    provisional: StrictBool = True
    metadata: Metadata = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_target(self) -> GroupLink:
        if self.related_source_id == self.source_id:
            raise EvidenceError("A group link cannot point to its own source")
        if self.related_source_id is None and not self.provisional:
            raise EvidenceError("A confirmed group link requires a target")
        return self


class IdentityDiscrepancy(StorageModel):
    source_id: Identifier
    reading_id: Identifier | None = None
    field: Label
    observed: JsonValue
    interpretation: str | None = None
    details: Metadata = Field(default_factory=dict)


class Identity(StorageModel):
    identity_id: Identifier = "canonical"
    revision: PositiveInt = 1
    details: Metadata
    discrepancies: list[IdentityDiscrepancy] = Field(default_factory=list)
    created_at: AwareDatetime | None = None


class Review(StorageModel):
    review_id: Identifier
    source_id: Identifier
    reading_id: Identifier | None = None
    status: Label
    reviewer: str | None = None
    details: Metadata = Field(default_factory=dict)
    created_at: AwareDatetime | None = None


class Correction(StorageModel):
    correction_id: Identifier
    revision: PositiveInt = 1
    source_id: Identifier
    reading_id: Identifier | None = None
    details: Metadata
    created_at: AwareDatetime | None = None


class ConceptAlias(StorageModel):
    concept: Label
    alias: Label


class Anchor(StorageModel):
    char_start: Annotated[int, Field(ge=0, strict=True)] | None = None
    char_end: Annotated[int, Field(gt=0, strict=True)] | None = None
    section: Label | None = None
    table: Label | Metadata | None = None
    table_row: str | int | None = None
    table_column: str | int | None = None
    line: str | int | None = None
    image_region: Metadata | None = None

    @model_validator(mode="after")
    def validate_offsets(self) -> Anchor:
        if (self.char_start is None) != (self.char_end is None):
            raise EvidenceError("Both character offsets must be supplied together")
        if self.char_start is not None:
            if self.char_end <= self.char_start:
                raise EvidenceError("Character offsets must span a nonempty excerpt")
        elif all(
            value is None
            for value in (self.section, self.table, self.table_row, self.table_column, self.line, self.image_region)
        ):
            raise EvidenceError("An anchor needs character offsets or a structural location")
        return self

    def resolve(self, text: str, excerpt: str) -> Anchor:
        """Resolve structural-only anchors and verify exact code-point offsets."""
        if self.char_start is not None:
            if self.char_end > len(text) or text[self.char_start : self.char_end] != excerpt:
                raise EvidenceError("Assertion excerpt does not match its reading at the stated character offsets")
            return self
        start = text.find(excerpt)
        if start < 0 or text.find(excerpt, start + 1) >= 0:
            raise EvidenceError("A structural-only anchor requires an excerpt occurring exactly once in the reading")
        return self.model_copy(update={"char_start": start, "char_end": start + len(excerpt)})


class EvidencedField(StorageModel):
    """One independently anchored value in an assertion's optional details.fields."""

    model_config = ConfigDict(extra="allow")

    name: Label
    raw_value: str | None = None
    excerpt: Annotated[str, StringConstraints(min_length=1)]
    anchor: Anchor
    confidence: Confidence | None = None


_DATE_ROLES = {
    "event": "event",
    "event_date": "event",
    "specimen": "specimen",
    "specimen_date": "specimen",
    "consultation": "consultation",
    "consultation_date": "consultation",
    "historical": "historical",
    "historical_column": "historical",
    "report": "report",
    "report_date": "report",
    "capture": "capture",
    "capture_date": "capture",
    "start": "start",
    "start_date": "start",
    "stop": "stop",
    "stop_date": "stop",
    "import": "import",
    "import_date": "import",
}
_DATE_PRECISIONS = {
    "date": "day",
    "day": "day",
    "exact": "day",
    "exact_day": "day",
    "month": "month",
    "year_month": "month",
    "year": "year",
    "range": "range",
    "interval": "range",
    "unknown": "unknown",
    "unparsed": "unknown",
}


def _normalize_label(label: str, aliases: Mapping[str, str]) -> str:
    key = label.casefold().replace("-", "_").replace(" ", "_")
    return aliases.get(key, label)


class AssertionDate(StorageModel):
    role: Label
    raw_date: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    precision: Label
    inference: str | None = None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def validate_iso_date(cls, value):
        if value is None or (isinstance(value, date) and not isinstance(value, datetime)):
            return value
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise EvidenceError("Normalized date bounds require ISO calendar dates")
        return value

    @model_validator(mode="after")
    def validate_bounds(self) -> AssertionDate:
        self.role = _normalize_label(self.role, _DATE_ROLES)
        self.precision = _normalize_label(self.precision, _DATE_PRECISIONS)
        start, end = self.start_date, self.end_date
        if (start is None) != (end is None) or (start is not None and start > end):
            raise EvidenceError("A date interval needs ordered inclusive bounds")
        if not ((self.raw_date and self.raw_date.strip()) or (self.inference and self.inference.strip())):
            raise EvidenceError("A date needs the raw wording or its inference provenance")
        if self.precision == "unknown" and start is not None:
            raise EvidenceError("An unknown date cannot have normalized bounds")
        if self.precision in {"day", "month", "year", "range"} and start is None:
            raise EvidenceError("Normalized date precision requires inclusive bounds")
        if self.precision == "day" and start != end:
            raise EvidenceError("Day precision requires matching bounds")
        if self.precision == "month":
            expected_end = date(start.year, start.month, calendar.monthrange(start.year, start.month)[1])
            if start.day != 1 or end != expected_end:
                raise EvidenceError("Month precision requires the full calendar month")
        if self.precision == "year":
            if (start.month, start.day) != (1, 1) or end != date(start.year, 12, 31):
                raise EvidenceError("Year precision requires the full calendar year")
        return self


class Assertion(StorageModel):
    assertion_id: Identifier
    revision: PositiveInt = 1
    source_id: Identifier
    reading_id: Identifier
    kind: Label
    concept: Label
    subject: Label
    status: Label
    excerpt: Annotated[str, StringConstraints(min_length=1)]
    anchor: Anchor
    raw_value: str | None = None
    normalized_value: Decimal | None = None
    raw_unit: str | None = None
    normalized_unit: str | None = None
    operator: str | None = None
    field_confidence: Confidence | None = None
    verification: Label = "model_provisional"
    event_key: Label | None = None
    details: Metadata = Field(default_factory=dict)
    dates: list[AssertionDate] = Field(default_factory=list)
    created_at: AwareDatetime | None = None

    def resolve_evidence(self, reading_text: str) -> Assertion:
        anchor = self.anchor.resolve(reading_text, self.excerpt)
        field_entries = self.details.get("fields")
        if field_entries is None:
            return self.model_copy(update={"anchor": anchor})
        if not isinstance(field_entries, list):
            raise EvidenceError("Assertion details.fields must be a list of individually anchored fields")
        fields = []
        for item in field_entries:
            try:
                field = EvidencedField.model_validate(item)
            except ValidationError:
                raise EvidenceError("An individually recorded assertion field is missing valid evidence") from None
            if field.raw_value is not None and (not field.raw_value.strip() or field.raw_value not in field.excerpt):
                raise EvidenceError("An independently recorded raw value must match its field excerpt")
            field_anchor = field.anchor.resolve(reading_text, field.excerpt)
            fields.append({**item, "anchor": field_anchor.model_dump(exclude_none=True)})
        return self.model_copy(update={"anchor": anchor, "details": {**self.details, "fields": fields}})


def _add_unique(seen: set, key: tuple | str | int, category: str) -> None:
    if key in seen:
        raise EvidenceError(f"Duplicate {category} in the manifest")
    seen.add(key)


class Manifest(StorageModel):
    schema_version: Literal[1]
    sources: list[Source]
    identity: Identity | None = None
    groups: list[DocumentGroup] = Field(default_factory=list)
    group_links: list[GroupLink] = Field(default_factory=list)
    reviews: list[Review] = Field(default_factory=list)
    corrections: list[Correction] = Field(default_factory=list)
    assertions: list[Assertion] = Field(default_factory=list)
    concept_aliases: list[ConceptAlias] = Field(default_factory=list)

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_version(cls, value):
        if type(value) is not int or value != 1:
            raise EvidenceError("Manifest schema_version must be the integer 1")
        return value

    @model_validator(mode="after")
    def validate_references(self) -> Manifest:
        source_ids, filenames, capture_positions = set(), set(), set()
        readings: dict[str, tuple[str, str]] = {}
        for position, source in enumerate(self.sources, start=1):
            if source.capture_index is None:
                source.capture_index = position
            _add_unique(source_ids, source.source_id, "source ID")
            _add_unique(filenames, source.original_filename, "original filename")
            _add_unique(capture_positions, source.capture_index, "capture index")
            for reading in source.readings:
                if reading.reading_id in readings:
                    raise EvidenceError("Duplicate reading ID in the manifest")
                readings[reading.reading_id] = (source.source_id, reading.text)

        def check_reference(source_id: str, reading_id: str | None) -> None:
            if source_id not in source_ids:
                raise EvidenceError("Evidence references an undefined source")
            if reading_id is not None and (
                reading_id not in readings or readings[reading_id][0] != source_id
            ):
                raise EvidenceError("Evidence references an undefined reading or a reading from a different source")

        seen_groups, seen_links, seen_reviews, seen_corrections, seen_assertions, seen_aliases = (
            set(), set(), set(), set(), set(), set()
        )
        for group in self.groups:
            _add_unique(seen_groups, group.document_id, "document group ID")
        for link in self.group_links:
            check_reference(link.source_id, None)
            if not link.provisional:
                check_reference(link.related_source_id, None)
            _add_unique(seen_links, (link.source_id, link.related_source_id, link.relation, link.provisional), "group link")
        if self.identity is not None:
            for discrepancy in self.identity.discrepancies:
                check_reference(discrepancy.source_id, discrepancy.reading_id)
        for review in self.reviews:
            check_reference(review.source_id, review.reading_id)
            _add_unique(seen_reviews, review.review_id, "review ID")
        correction_origins, assertion_origins = {}, {}
        for correction in self.corrections:
            check_reference(correction.source_id, correction.reading_id)
            _add_unique(seen_corrections, (correction.correction_id, correction.revision), "correction revision")
            if correction_origins.setdefault(correction.correction_id, correction.source_id) != correction.source_id:
                raise EvidenceError("A correction revision cannot change its source")
        for position, assertion in enumerate(self.assertions):
            check_reference(assertion.source_id, assertion.reading_id)
            _add_unique(seen_assertions, (assertion.assertion_id, assertion.revision), "assertion revision")
            if assertion_origins.setdefault(assertion.assertion_id, assertion.source_id) != assertion.source_id:
                raise EvidenceError("An assertion revision cannot change its source")
            self.assertions[position] = assertion.resolve_evidence(readings[assertion.reading_id][1])
        for alias in self.concept_aliases:
            _add_unique(seen_aliases, (alias.concept, alias.alias), "concept alias")
        return self


@contextmanager
def _open_private_file(private_root: Path, relative_path: str) -> Iterator[BinaryIO]:
    parts = _relative_parts(relative_path)
    directory_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    directory_fd = os.open(private_root, directory_flags)
    try:
        for part in parts[:-1]:
            child_fd = os.open(part, directory_flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = child_fd
        file_fd = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd,
        )
        try:
            if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                raise EvidenceError("Originals and manifests must be regular files")
            with os.fdopen(file_fd, "rb", closefd=False) as original:
                yield original
        finally:
            os.close(file_fd)
    finally:
        os.close(directory_fd)


def _archive_path(name: str) -> str | None:
    # TAR commonly stores "./folder/file". Normalize the match without
    # extracting or traversing archive member names on the filesystem.
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or "\0" in name:
        return None
    return path.as_posix()


@contextmanager
def _open_archive_member(archive: BinaryIO, name: str) -> Iterator[BinaryIO]:
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as folder:
            matches = [info for info in folder.infolist() if _archive_path(info.filename) == name]
            if not matches:
                raise FileNotFoundError("Original archive member is missing")
            if len(matches) != 1:
                raise EvidenceError("Original archive member is ambiguous")
            member = matches[0]
            if member.is_dir() or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG):
                raise EvidenceError("Original archive member must be a regular file")
            with folder.open(member) as original:
                yield original
        return
    archive.seek(0)
    with tarfile.open(fileobj=archive, mode="r:*") as folder:
        matches = [info for info in folder if _archive_path(info.name) == name]
        if not matches:
            raise FileNotFoundError("Original archive member is missing")
        if len(matches) != 1:
            raise EvidenceError("Original archive member is ambiguous")
        if not matches[0].isreg():
            raise EvidenceError("Original archive member must be a regular file")
        with folder.extractfile(matches[0]) as original:
            yield original


@contextmanager
def open_original(
    private_root: Path, relative_path: str, archive_member: str | None = None,
) -> Iterator[BinaryIO]:
    """Open one direct original, ZIP member, or TAR member without extracting it."""
    with _open_private_file(private_root, relative_path) as original:
        if archive_member is None:
            yield original
        else:
            _relative_parts(archive_member)
            with _open_archive_member(original, archive_member) as member:
                yield member


def _first_validation_error(error: ValidationError) -> str:
    issue = error.errors(include_url=False, include_context=False, include_input=False)[0]
    # Field names for forbidden extra keys can themselves be private.
    if issue["type"] == "extra_forbidden":
        return "Unexpected field in schema"
    safe_fields = {
        field for model in StorageModel.__subclasses__() for field in model.model_fields
    }
    location = ".".join(
        str(part) if isinstance(part, int) or part in safe_fields else "<item>" for part in issue["loc"]
    )
    return f"{location}: {issue['msg']}" if location else issue["msg"]


def _reject_json_constant(_: str) -> None:
    raise EvidenceError("Manifest numbers must be finite JSON values")


def _finite_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise EvidenceError("Manifest numbers must be finite JSON values")
    return number


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError("Manifest JSON contains a duplicate object key")
        result[key] = value
    return result


def load_manifest(manifest_path: Path, private_root: Path) -> Manifest:
    """Load a self-contained manifest, verify available originals and resolve anchors."""
    private_root, manifest_path = Path(private_root), Path(manifest_path)
    if not private_root.is_absolute():
        raise EvidenceError("Private data root must be absolute")
    if manifest_path.is_absolute():
        try:
            manifest_path = manifest_path.relative_to(private_root)
        except ValueError:
            raise EvidenceError("Manifest must be under the private data root") from None
    try:
        with _open_private_file(private_root, manifest_path.as_posix()) as handle:
            encoded_manifest = handle.read()
    except OSError:
        raise EvidenceError("Cannot open manifest under the private data root") from None
    try:
        decoded = json.loads(
            encoded_manifest.decode("utf-8"),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
            parse_float=_finite_json_float,
        )
    except EvidenceError:
        raise
    except (ValueError, RecursionError):
        raise EvidenceError("Manifest must contain valid UTF-8 JSON") from None
    try:
        manifest = Manifest.model_validate(decoded)
    except ValidationError as error:
        raise EvidenceError(_first_validation_error(error)) from None

    for position, source in enumerate(manifest.sources, start=1):
        if source.relative_path is None:
            continue
        try:
            with open_original(private_root, source.relative_path, source.archive_member) as original:
                digest = hashlib.file_digest(original, "sha256").hexdigest()
        except FileNotFoundError:
            source._original_state = "missing"
            continue
        except (OSError, EvidenceError, zipfile.BadZipFile, tarfile.TarError, RuntimeError, ValueError):
            raise EvidenceError(f"Cannot safely read the original for source entry {position}") from None
        if source.sha256 is not None and source.sha256 != digest:
            raise EvidenceError(f"Original SHA-256 mismatch for source entry {position}")
        source.sha256 = digest
        source._original_state = "available"
    return manifest


def migrate(dsn: str) -> None:
    """Apply each packaged SQL migration once, each in its own transaction."""
    migrations = sorted(Path(__file__).with_name("migrations").glob("*.sql"))
    if not migrations:
        raise EvidenceError("Packaged database migrations are missing")
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (MIGRATION_LOCK,))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS public.medrag_schema_migrations (
                filename text PRIMARY KEY,
                sha256 text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        for migration in migrations:
            encoded = migration.read_bytes()
            digest = hashlib.sha256(encoded).hexdigest()
            with conn.transaction():
                conn.execute("SET LOCAL search_path = public, pg_temp")
                existing = conn.execute(
                    "SELECT sha256 FROM medrag_schema_migrations WHERE filename = %s", (migration.name,),
                ).fetchone()
                if existing is not None:
                    if existing["sha256"] != digest:
                        raise EvidenceError(f"Previously applied migration differs from packaged SQL: {migration.name}")
                    continue
                conn.execute(encoded.decode("utf-8"), prepare=False)
                conn.execute(
                    "INSERT INTO medrag_schema_migrations (filename, sha256) VALUES (%s, %s)",
                    (migration.name, digest),
                )


def _select_version(conn: psycopg.Connection, table: str, identity: Mapping):
    where = sql.SQL(" AND ").join(
        sql.SQL("{} IS NULL" if value is None else "{} = %s").format(sql.Identifier(key))
        for key, value in identity.items()
    )
    query = sql.SQL("SELECT * FROM {} WHERE {}").format(sql.Identifier("public", table), where)
    params = tuple(value for value in identity.values() if value is not None)
    return conn.cursor(row_factory=dict_row).execute(query, params).fetchone()


def _values(values: Mapping) -> tuple:
    return tuple(Jsonb(value) if isinstance(value, (list, dict)) else value for value in values.values())


def _insert_row(conn: psycopg.Connection, table: str, values: Mapping) -> None:
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
        sql.Identifier("public", table),
        sql.SQL(", ").join(map(sql.Identifier, values)),
        sql.SQL(", ").join(sql.Placeholder() * len(values)),
    )
    conn.execute(query, _values(values))


def _same_value(existing: object, supplied: object) -> bool:
    # JSON booleans and numbers are distinct even though Python can equate them.
    if isinstance(existing, bool) or isinstance(supplied, bool):
        return type(existing) is type(supplied) and existing == supplied
    if isinstance(existing, (int, float, Decimal)) and isinstance(supplied, (int, float, Decimal)):
        # JSONB can expand a floating-point exponent into an integer literal.
        return Decimal(str(existing)) == Decimal(str(supplied))
    if isinstance(existing, dict) and isinstance(supplied, dict):
        return existing.keys() == supplied.keys() and all(
            _same_value(existing[key], supplied[key]) for key in supplied
        )
    if isinstance(existing, list) and isinstance(supplied, list):
        return len(existing) == len(supplied) and all(
            _same_value(left, right) for left, right in zip(existing, supplied)
        )
    return existing == supplied


def _assert_unchanged(table: str, existing: Mapping, supplied: Mapping) -> None:
    for field, value in supplied.items():
        if not _same_value(existing[field], value):
            raise EvidenceError(f"Immutable {table} data changed in field {field}")


def _insert_version(
    conn: psycopg.Connection, table: str, identity: Mapping, supplied: Mapping,
) -> bool:
    existing = _select_version(conn, table, identity)
    if existing is not None:
        _assert_unchanged(table, existing, supplied)
        return False
    _insert_row(conn, table, {**identity, **supplied})
    return True


def _model_fields(model: StorageModel, *excluded: str) -> dict:
    fields = model.model_dump(exclude=set(excluded))
    if fields.get("created_at") is None:
        fields.pop("created_at", None)
    return fields


def _import_source(conn: psycopg.Connection, source: Source) -> bool:
    existing = _select_version(conn, "source_pages", {"source_id": source.source_id})
    fields = _model_fields(source, "source_id", "sha256", "readings")
    if existing is None:
        _insert_row(conn, "source_pages", {
            "source_id": source.source_id,
            **fields,
            "sha256": source.sha256,
            "original_state": source.original_state,
        })
        return True
    locator_added = existing["relative_path"] is None and source.relative_path is not None
    if locator_added:
        fields.pop("relative_path")
        fields.pop("archive_member")
    _assert_unchanged("source_pages", existing, fields)
    if source.sha256 is not None and existing["sha256"] not in (None, source.sha256):
        raise EvidenceError("Immutable source_pages data changed in field sha256")
    digest = existing["sha256"] or source.sha256
    if locator_added or existing["sha256"] != digest or existing["original_state"] != source.original_state:
        conn.execute(
            """
            UPDATE public.source_pages
            SET relative_path = %s, archive_member = %s, sha256 = %s, original_state = %s
            WHERE source_id = %s
            """,
            (source.relative_path, source.archive_member, digest, source.original_state, source.source_id),
        )
    return False


def _import_readings(conn: psycopg.Connection, source: Source) -> int:
    existing_readings = {
        entry["reading_id"]: entry
        for entry in conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM public.readings WHERE source_id = %s", (source.source_id,),
        )
    }
    primary = any(record["is_primary"] for record in existing_readings.values())
    primary_designated = any(reading.is_primary is True for reading in source.readings)
    inserted = 0
    for reading in source.readings:
        existing = existing_readings.get(reading.reading_id)
        fields = _model_fields(reading, "reading_id", "is_primary")
        if existing is not None:
            if reading.is_primary is not None:
                fields["is_primary"] = reading.is_primary
            _assert_unchanged("readings", existing, fields)
            continue
        is_primary = reading.is_primary
        if is_primary is None:
            is_primary = not primary and not primary_designated
        _insert_row(conn, "readings", {
            "reading_id": reading.reading_id,
            "source_id": source.source_id,
            **fields,
            "is_primary": is_primary,
        })
        primary = primary or is_primary
        inserted += 1
    return inserted


def _check_version_source(
    conn: psycopg.Connection, table: str, id_column: str, identifier: str, source_id: str,
) -> None:
    previous = conn.execute(
        sql.SQL("SELECT 1 FROM {} WHERE {} = %s AND source_id <> %s LIMIT 1").format(
            sql.Identifier("public", table), sql.Identifier(id_column),
        ),
        (identifier, source_id),
    ).fetchone()
    if previous is not None:
        raise EvidenceError(f"A revision cannot change the source of its {table} record")


def _store_assertion(
    conn: psycopg.Connection, assertion: Assertion, reading_cache: dict[str, tuple[str, str]],
) -> bool:
    if assertion.reading_id not in reading_cache:
        reading = conn.cursor(row_factory=dict_row).execute(
            "SELECT source_id, text FROM public.readings WHERE reading_id = %s", (assertion.reading_id,),
        ).fetchone()
        if reading is None:
            raise EvidenceError("Assertion references an undefined reading")
        reading_cache[assertion.reading_id] = (reading["source_id"], reading["text"])
    source_id, text = reading_cache[assertion.reading_id]
    if source_id != assertion.source_id:
        raise EvidenceError("Assertion references a reading from a different source")
    assertion = assertion.resolve_evidence(text)
    _check_version_source(conn, "assertions", "assertion_id", assertion.assertion_id, assertion.source_id)
    identity = {"assertion_id": assertion.assertion_id, "revision": assertion.revision}
    fields = _model_fields(assertion, "assertion_id", "revision", "anchor", "dates")
    fields["anchor"] = assertion.anchor.model_dump(exclude_none=True)
    inserted = _insert_version(conn, "assertions", identity, fields)
    dates = [entry.model_dump() for entry in assertion.dates]
    if inserted:
        for index, entry in enumerate(dates):
            _insert_row(conn, "assertion_dates", {**identity, "date_index": index, **entry})
    else:
        existing_dates = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT role, raw_date, start_date, end_date, precision, inference
            FROM public.assertion_dates
            WHERE assertion_id = %s AND revision = %s ORDER BY date_index
            """,
            (assertion.assertion_id, assertion.revision),
        ).fetchall()
        if existing_dates != dates:
            raise EvidenceError("Immutable assertion dates changed")
    return inserted


def lock_ingest(conn: psycopg.Connection) -> None:
    """Serialize a writer transaction that includes current-revision reads."""
    if conn.autocommit and conn.info.transaction_status == TransactionStatus.IDLE:
        raise EvidenceError("Start a transaction before acquiring the ingestion lock")
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (INGEST_LOCK,))


def persist_assertions(
    conn: psycopg.Connection, assertions: Iterable[Assertion | Mapping],
) -> int:
    """Validate and insert immutable assertion revisions in the caller's transaction."""
    try:
        validated = [Assertion.model_validate(entry) for entry in assertions]
    except ValidationError as error:
        raise EvidenceError(_first_validation_error(error)) from None
    if not validated:
        return 0
    reading_cache: dict[str, tuple[str, str]] = {}
    try:
        lock_ingest(conn)
        with conn.transaction():
            return sum(_store_assertion(conn, assertion, reading_cache) for assertion in validated)
    except (psycopg.DataError, psycopg.IntegrityError):
        raise EvidenceError("Assertion data conflicts with a storage constraint") from None


def persist_manifest(conn: psycopg.Connection, manifest: Manifest) -> dict:
    """Append an already validated manifest in the caller's transaction."""
    lock_ingest(conn)
    inserted = {
        "sources": 0,
        "readings": 0,
        "groups": 0,
        "group_links": 0,
        "identity": 0,
        "reviews": 0,
        "corrections": 0,
        "assertions": 0,
        "concept_aliases": 0,
    }
    for source in manifest.sources:
        inserted["sources"] += _import_source(conn, source)
        inserted["readings"] += _import_readings(conn, source)
    for group in manifest.groups:
        inserted["groups"] += _insert_version(
            conn, "document_groups", {"document_id": group.document_id}, {"metadata": group.metadata},
        )
    for link in manifest.group_links:
        identity = _model_fields(link, "metadata")
        inserted["group_links"] += _insert_version(conn, "group_links", identity, {"metadata": link.metadata})
    if manifest.identity is not None:
        identity = manifest.identity
        existing = conn.execute(
            "SELECT 1 FROM public.identity_profiles WHERE identity_id <> %s LIMIT 1", (identity.identity_id,),
        ).fetchone()
        if existing is not None:
            raise EvidenceError("The manifest cannot change the canonical identity identifier")
        inserted["identity"] += _insert_version(
            conn, "identity_profiles", {"identity_id": identity.identity_id, "revision": identity.revision},
            _model_fields(identity, "identity_id", "revision"),
        )
    for review in manifest.reviews:
        inserted["reviews"] += _insert_version(
            conn, "source_reviews", {"review_id": review.review_id}, _model_fields(review, "review_id"),
        )
    for correction in manifest.corrections:
        _check_version_source(
            conn, "source_corrections", "correction_id", correction.correction_id, correction.source_id,
        )
        inserted["corrections"] += _insert_version(
            conn, "source_corrections", {"correction_id": correction.correction_id, "revision": correction.revision},
            _model_fields(correction, "correction_id", "revision"),
        )
    inserted["assertions"] = persist_assertions(conn, manifest.assertions)
    for alias in manifest.concept_aliases:
        inserted["concept_aliases"] += _insert_version(conn, "concept_aliases", alias.model_dump(), {})
    return inserted


def import_manifest(
    dsn: str, manifest_path: Path, private_root: Path, *, dry_run: bool = False,
) -> dict:
    """Preflight an import or atomically add an already migrated manifest to the database."""
    manifest = load_manifest(manifest_path, private_root)
    source_ids = {source.source_id for source in manifest.sources}
    result = {
        "dry_run": dry_run,
        "source_count": len(manifest.sources),
        "reading_count": sum(len(source.readings) for source in manifest.sources),
        "assertion_count": len(manifest.assertions),
        "dispositions": dict(Counter(source.outcome for source in manifest.sources)),
        "original_states": dict(Counter(source.original_state for source in manifest.sources)),
        "unresolved_group_links": sum(link.related_source_id not in source_ids for link in manifest.group_links),
        "provisional_group_links": sum(link.provisional for link in manifest.group_links),
    }
    if not dry_run:
        try:
            with psycopg.connect(dsn, row_factory=dict_row) as conn, conn.transaction():
                result["inserted"] = persist_manifest(conn, manifest)
        except (psycopg.DataError, psycopg.IntegrityError):
            raise EvidenceError("Manifest data conflicts with a storage constraint") from None
    return result
