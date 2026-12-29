"""Local single-profile state, source capture, and deterministic review operations."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sqlite3
import stat
import tempfile
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path


MAX_ORIGINAL = 32 * 1024 * 1024
MAX_READING = 256_000
MAX_PAGES = 100
MAX_STATE = 32 * 1024 * 1024
MAX_DOCUMENTS = 1_500
MAX_APPROVALS = 2_000
PROFILE_FILE = "profile.sqlite3"
RESTORE_PENDING = ".restore-pending.json"
ACTIVE_POLICY = "active-policy.json"
HEX = re.compile(r"[a-f0-9]{64}\Z")
DATE_ROLES = ("event", "specimen", "result", "consultation", "report", "historical", "start", "stop")
ACCESS_MATERIAL = re.compile(
    r"https?://|www\.|\b(?:password|passwd|passphrase|one[- ]time (?:code|password)|qr code|"
    r"(?:access|security|verification) (?:code|pin|key|token)|portal (?:login|sign[- ]in)|otp)\b",
    re.IGNORECASE,
)


class BuilderError(ValueError):
    """Actionable operator error without private payloads."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def packed(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_line(value: str, limit: int = 160) -> str:
    return "".join(ch if ch.isprintable() or ch in "\n\t" else "�" for ch in value)[:limit]


def label(value: str, limit: int = 300) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise BuilderError("Enter a nonempty, single-line value within the displayed limit.")
    return value.strip()


def reading_text(value: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_READING or not value.strip() or "\0" in value:
        raise BuilderError("A reading must be nonempty text, at most 256,000 characters, without NUL characters.")
    return value


def _ordinary(path: Path, *, directory: bool = False) -> None:
    try:
        info = path.lstat()
    except OSError:
        raise BuilderError("A required local file or directory is unavailable.") from None
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise BuilderError("Use ordinary local files/directories, without symbolic links or reparse points.")


def checked_root(value: str | Path) -> Path:
    path = Path(os.path.abspath(value))
    for part in reversed((path, *path.parents)):
        if part.exists() or part.is_symlink():
            _ordinary(part, directory=True)
    return path


def _profile_root(value: str | Path) -> Path:
    path = checked_root(value)
    code = Path(__file__).resolve().parents[1]
    if path == code or path in code.parents or code in path.parents:
        raise BuilderError("Choose a private profile directory separate from the code checkout.")
    return path


def file_bytes(path: str | Path, limit: int = MAX_ORIGINAL) -> bytes:
    path = Path(path)
    _ordinary(path)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise BuilderError("File exceeds the local size limit.")
    return data


def atomic_bytes(path: Path, payload: bytes) -> None:
    _ordinary(path.parent, directory=True)
    if path.exists() or path.is_symlink():
        _ordinary(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, prefix=".mmb-") as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def write_json(path: Path, value) -> None:
    atomic_bytes(path, packed(value) + b"\n")


def load_json(path: Path, limit: int = MAX_STATE):
    try:
        return json.loads(file_bytes(path, limit))
    except (ValueError, UnicodeError, RecursionError):
        raise BuilderError("A local JSON artifact is invalid.") from None


def new_state(name: str, *, fictional: bool = False) -> dict:
    return {
        "version": 1, "profile_id": uuid.uuid4().hex, "label": label(name),
        "fictional": fictional, "created_at": now(), "documents": [], "assertions": [],
    }


class Profile:
    def __init__(self, root: str | Path, *, allow_incomplete_restore: bool = False):
        self.root = _profile_root(root)
        _ordinary(self.root, directory=True)
        if not allow_incomplete_restore and (self.root / RESTORE_PENDING).exists():
            raise BuilderError("This profile has an interrupted restore. Retry restore with the same verified backup.")
        self.database = self.root / PROFILE_FILE
        _ordinary(self.database)
        self.originals = self.root / "originals"
        _ordinary(self.originals, directory=True)

    @classmethod
    def create(cls, root: str | Path, name: str, *, fictional: bool = False, state: dict | None = None):
        root = _profile_root(root)
        initial = state or new_state(name, fictional=fictional)
        if root.exists():
            _ordinary(root, directory=True)
            contents = list(root.iterdir())
            if contents:
                if contents != [root / "originals"]:
                    raise BuilderError("Choose a new or empty directory for a single profile.")
                _ordinary(contents[0], directory=True)
                if any(contents[0].iterdir()):
                    raise BuilderError("Choose a new or empty directory for a single profile.")
        else:
            root.mkdir(mode=0o700, parents=True)
        (root / "originals").mkdir(mode=0o700, exist_ok=True)
        _ordinary(root / "originals", directory=True)
        write_profile_database(root, initial)
        return cls(root)

    @contextmanager
    def state(self, *, write: bool = False):
        connection = sqlite3.connect(self.database, timeout=15)
        try:
            with connection:
                yield from self._transaction(connection, write)
        finally:
            connection.close()

    def _transaction(self, connection, write):
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        row = connection.execute("SELECT contents FROM profile WHERE id = 1").fetchone()
        if not row or len(row[0]) > MAX_STATE:
            raise BuilderError("Profile state is missing or exceeds its local limit.")
        try:
            state = json.loads(row[0])
        except ValueError:
            raise BuilderError("Profile state is unreadable.") from None
        yield state
        if write:
            updated = packed(state)
            if len(updated) > MAX_STATE:
                raise BuilderError("Profile exceeds its local review-state size limit.")
            if updated != row[0]:
                self.invalidate_active_policy()
                connection.execute("UPDATE profile SET contents = ? WHERE id = 1", (updated,))

    def invalidate_active_policy(self):
        path = self.root / ACTIVE_POLICY
        if path.exists() or path.is_symlink():
            policy = load_json(path, 1_048_576)
            # Pending edits revoke the old runtime grants before the state commits.
            write_json(path, {"release_id": policy["release_id"], "approvals": []})

    def original(self, sha: str) -> Path:
        if not isinstance(sha, str) or not HEX.fullmatch(sha):
            raise BuilderError("Invalid original digest.")
        return self.originals / sha

    def check_original(self, sha: str) -> bytes:
        original = file_bytes(self.original(sha))
        if digest(original) != sha:
            raise BuilderError("Original bytes are missing or fail SHA-256 verification.")
        return original

    def save_original(self, data: bytes) -> str:
        sha = digest(data)
        path = self.original(sha)
        if path.exists() or path.is_symlink():
            self.check_original(sha)
        else:
            atomic_bytes(path, data)
        return sha


def write_profile_database(root: Path, state: dict):
    """Create the profile database without exposing partially initialized state."""
    path = root / PROFILE_FILE
    if path.exists() or path.is_symlink():
        raise BuilderError("Profile state already exists.")
    with tempfile.NamedTemporaryFile(dir=root, delete=False, prefix=".mmb-profile-") as placeholder:
        temporary = Path(placeholder.name)
    connection = None
    try:
        connection = sqlite3.connect(temporary)
        with connection:
            connection.execute("CREATE TABLE profile (id INTEGER PRIMARY KEY CHECK(id = 1), contents BLOB NOT NULL)")
            connection.execute("INSERT INTO profile VALUES(1, ?)", (packed(state),))
        connection.close()
        connection = None
        if os.name == "nt":
            temporary.rename(path)
        else:
            os.link(temporary, path)
    finally:
        if connection is not None:
            connection.close()
        temporary.unlink(missing_ok=True)


def extract_pages(name: str, data: bytes) -> tuple[str, str, list[str | None]]:
    suffix = Path(name).suffix.casefold()
    if suffix == ".txt":
        try:
            value = data.decode("utf-8-sig")
            pages = value.split("\f")
            if len(pages) > MAX_PAGES:
                raise BuilderError("A document may contain at most 100 source pages.")
            return "text", "previewed", [
                reading_text(page) if page.strip() else None for page in pages
            ]
        except UnicodeError:
            return "text", "unreadable", [None]
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return "pdf", "pdf_dependency_missing", [None]
        try:
            if not data.startswith(b"%PDF-"):
                return "pdf", "unreadable", [None]
            pdf = PdfReader(io.BytesIO(data), strict=False)
            if pdf.is_encrypted:
                return "pdf", "locked", [None]
            if len(pdf.pages) > MAX_PAGES:
                raise BuilderError("A document may contain at most 100 source pages.")
            output = []
            for page in pdf.pages:
                try:
                    value = page.extract_text()
                    output.append(reading_text(value) if value and value.strip() else None)
                except Exception:
                    output.append(None)
            return "pdf", "previewed", output or [None]
        except BuilderError:
            raise
        except Exception:
            return "pdf", "unreadable", [None]
    if suffix in {".jpg", ".jpeg", ".png"}:
        image_type = "png" if suffix == ".png" else "jpeg"
        valid = data.startswith(b"\x89PNG\r\n\x1a\n") if image_type == "png" else data.startswith(b"\xff\xd8\xff")
        if valid:
            try:
                from PIL import Image
                with Image.open(io.BytesIO(data)) as image:
                    if image.format != image_type.upper() or image.width * image.height > 40_000_000:
                        valid = False
                    else:
                        image.verify()
            except ImportError:
                pass  # Magic-only preview; original requires visual human inspection.
            except Exception:
                valid = False
        return image_type, ("manual_image" if valid else "unreadable"), [None]
    raise BuilderError("Supported files are UTF-8 .txt, .pdf, .jpg, .jpeg and .png.")


def _reading(page: dict, text: str, origin: str) -> dict:
    revision = len(page["readings"]) + 1
    return {"reading_id": f'{page["source_id"]}-r{revision}', "text": reading_text(text),
            "origin": origin, "created_at": now(), "is_primary": revision == 1}


def _matches(doc, name, report_key):
    registered = doc.get("added_report_key") or doc["report_key"]
    return (name.casefold() in {x.casefold() for x in [doc["filename"], *doc.get("aliases",[])]}
            or bool(report_key and registered and registered.casefold()==report_key.casefold()))


def add_document(profile: Profile, state: dict, filename: str, data: bytes, *, report_key: str | None = None,
                 demo_id: str | None = None) -> tuple[dict, bool]:
    if len(data) > MAX_ORIGINAL or not data:
        raise BuilderError("Choose a nonempty supported original, up to 32 MiB.")
    filename = label(Path(filename).name, 255)
    report_key = label(report_key, 200) if report_key is not None else None
    sha = digest(data)
    for doc in state["documents"]:
        if doc["sha256"] == sha:
            profile.check_original(sha)
            registered=doc.get("added_report_key") or doc["report_key"]
            if registered and report_key and registered.casefold()!=report_key.casefold():
                raise BuilderError("Conflicting issuer/report identifier on identical bytes. Original link retained.")
            extra_key=report_key if not registered else None
            alias=filename!=doc["filename"] and filename not in doc.get("aliases",[])
            if extra_key:
                # Never change historical PostgreSQL source metadata on a reimport.
                doc["added_report_key"]=extra_key
            if alias or extra_key:
                new_matches=[other["document_id"] for other in state["documents"]
                             if other is not doc and _matches(other,filename,extra_key)
                             and other["document_id"] not in doc["possible_duplicates"]]
                if new_matches:
                    doc["possible_duplicates"].extend(new_matches)
                    for item in doc["pages"]:
                        if identity_current(item):
                            identity_decision(profile,doc,item,decision="hold",reviewer="Duplicate check",
                                              basis="A newly supplied filename or report identifier matches a different original.")
            if alias:
                doc.setdefault("aliases", []).append(filename)
            if doc["preview_state"] == "pdf_dependency_missing":
                _, preview_state, values = extract_pages(doc["filename"], data)
                if preview_state != "pdf_dependency_missing":
                    doc["preview_state"] = preview_state
                    page = doc["pages"][0]
                    if values[0]:
                        page["readings"].append(_reading(page, values[0], "text_extraction"))
                    offset = 1 + sum(len(item["pages"]) for item in state["documents"])
                    for index, value in enumerate(values[1:], 2):
                        page = {"number": index, "source_id": f'{doc["document_id"]}-p{index}',
                                "capture_index": offset + index - 2, "readings": [], "identity_reviews": []}
                        if value:
                            page["readings"].append(_reading(page, value, "text_extraction"))
                        doc["pages"].append(page)
            return doc, True
    if len(state["documents"]) >= MAX_DOCUMENTS:
        raise BuilderError("This profile has reached the local limit of 1,500 originals.")
    if demo_id and any(doc["document_id"] == demo_id for doc in state["documents"]):
        raise BuilderError("The fictional demonstration has already been edited. Use a fresh demo profile for a clean run.")
    file_type, preview_state, values = extract_pages(filename, data)
    profile.save_original(data)
    key = demo_id or "src-" + digest((state["profile_id"] + ":" + sha).encode())[:32]
    offset = 1 + sum(len(doc["pages"]) for doc in state["documents"])
    possible = [
        doc["document_id"] for doc in state["documents"]
        if _matches(doc, filename, report_key)
    ]
    pages = []
    for index, value in enumerate(values):
        source_id = key if len(values) == 1 else f"{key}-p{index + 1}"
        page = {"number": index + 1, "source_id": source_id, "capture_index": offset + index,
                "readings": [], "identity_reviews": []}
        if value:
            page["readings"].append(_reading(page, value, "text_extraction"))
        pages.append(page)
    doc = {"document_id": key, "filename": filename, "sha256": sha, "format": file_type,
           "preview_state": preview_state, "report_key": report_key, "possible_duplicates": possible,
           "pages": pages, "created_at": now()}
    state["documents"].append(doc)
    return doc, False


def find_page(state: dict, source: str, page_number: int | None = None) -> tuple[dict, dict]:
    for doc in state["documents"]:
        for page in doc["pages"]:
            if source == page["source_id"] or (source == doc["document_id"] and page["number"] == (page_number or 1)):
                if page_number is None or page_number == page["number"]:
                    return doc, page
    raise BuilderError("Source/page ID not found. Run sources to see the exact IDs.")


def set_reading(profile: Profile, doc: dict, page: dict, text: str):
    if doc["preview_state"] in {"locked", "unreadable", "pdf_dependency_missing"}:
        raise BuilderError("This source has no verified page inventory. Keep it held and add a readable original.")
    profile.check_original(doc["sha256"])
    text = reading_text(text)
    if page["readings"] and page["readings"][-1]["text"] == text:
        return page["readings"][-1]
    reading = _reading(page, text, "operator_supplied")
    page["readings"].append(reading)
    return reading


def identity_decision(profile: Profile, doc: dict, page: dict, *, decision: str, reviewer: str,
                      basis: str, distinct: bool = False, checked_original: bool = False):
    if decision not in {"patient", "hold", "other_person"}:
        raise BuilderError("Choose patient, hold or other_person.")
    reviewer, basis = label(reviewer, 120), label(basis, 1000)
    if decision == "patient":
        if doc["preview_state"] in {"locked", "unreadable", "pdf_dependency_missing"} or not page["readings"]:
            raise BuilderError("A readable original and an explicit page reading are required for patient attribution.")
        if not checked_original:
            raise BuilderError("Confirm the original page and its patient identity before approving attribution.")
        if doc["possible_duplicates"] and not distinct:
            raise BuilderError("A possible duplicate needs an explicit distinct-evidence decision and documented basis.")
        profile.check_original(doc["sha256"])
    current = {"decision": decision, "reviewer": reviewer, "basis": basis, "distinct": distinct,
               "original_checked": checked_original, "reading_id": page["readings"][-1]["reading_id"] if page["readings"] else None}
    if page["identity_reviews"] and all(page["identity_reviews"][-1][key] == value for key, value in current.items()):
        return page["identity_reviews"][-1]
    current.update(review_id=f'{page["source_id"]}-identity-{len(page["identity_reviews"]) + 1}', created_at=now())
    page["identity_reviews"].append(current)
    return current


def identity_current(page: dict) -> bool:
    return bool(page["readings"] and page["identity_reviews"]
                and page["identity_reviews"][-1]["decision"] == "patient"
                and page["identity_reviews"][-1]["original_checked"]
                and page["identity_reviews"][-1]["reading_id"] == page["readings"][-1]["reading_id"])


def literal_anchor(text: str, excerpt: str, start: int | None = None) -> dict:
    if not excerpt or len(excerpt) > 800:
        raise BuilderError("Use a nonempty literal excerpt of at most 800 characters.")
    if start is None:
        start = text.find(excerpt)
        if start < 0 or text.find(excerpt, start + 1) >= 0:
            raise BuilderError("The excerpt is missing or repeated. Supply the exact character start for a repeated excerpt.")
    if type(start) is not int or start < 0 or text[start:start + len(excerpt)] != excerpt:
        raise BuilderError("The requested excerpt does not match the source reading at that character offset.")
    return {"char_start": start, "char_end": start + len(excerpt)}


def find_assertion(state: dict, identifier: str) -> dict:
    for entry in state["assertions"]:
        if entry["assertion_id"] == identifier:
            return entry
    raise BuilderError("Assertion ID not found. Run status to view revision IDs.")


def make_draft(state: dict, doc: dict, page: dict, *, concept: str, kind: str, status: str,
               excerpt: str, start: int | None = None, raw_value: str | None = None,
               raw_unit: str | None = None, operator: str | None = None,
               raw_date: str | None = None, date_role: str = "specimen",
               date_excerpt: str | None = None, date_start: int | None = None, date_text: str | None = None,
               report_day: str | None = None, report_start: int | None = None,
               confidence: str | None = None, uncertainty: str | None = None,
               collection_time: str | None = None, accession: str | None = None, reference_range: str | None = None,
               site: str | None = None, laterality: str | None = None, modality: str | None = None,
               specimen: str | None = None, method: str | None = None,
               revise: str | None = None, demo_id: str | None = None) -> dict:
    if not page["readings"]:
        raise BuilderError("Supply a page reading before drafting a field.")
    if not identity_current(page):
        raise BuilderError("Review attribution for the current page reading before drafting a patient field.")
    concept, kind, status = label(concept, 256), label(kind, 64), label(status, 64)
    text = page["readings"][-1]["text"]
    anchor = literal_anchor(text, excerpt, start)
    fields = []
    recorded = {"raw_value": None, "raw_unit": None, "operator": None}
    for name, value, limit in (("raw_value", raw_value, 120), ("raw_unit", raw_unit, 64), ("operator", operator, 16)):
        if value is not None:
            value = label(value, limit)
            if name == "raw_value" and re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?",value):
                if not re.search(r"(?<![\d.,+-])"+re.escape(value)+r"(?!\d|[.,]\d)",excerpt):
                    raise BuilderError("Record the complete number, including its sign and decimal places.")
            if value not in excerpt:
                raise BuilderError("Each recorded value, unit and comparator must occur literally in the assertion excerpt.")
            fields.append({"name": name, "raw_value": value, "excerpt": excerpt, "anchor": anchor})
        recorded[name] = value
    dates = []
    if raw_date is not None or date_text is not None:
        if date_role not in DATE_ROLES:
            raise BuilderError("Select a supported recorded date role.")
        if raw_date is not None:
            try:
                day = date.fromisoformat(raw_date)
                if day.isoformat() != raw_date:
                    raise ValueError
            except ValueError:
                raise BuilderError("Enter a full normalized ISO calendar day, or supply only the unnormalized date text.") from None
        recorded_date = label(date_text, 120) if date_text is not None else raw_date
        if date_excerpt is None:
            date_excerpt = recorded_date
        if recorded_date not in date_excerpt:
            raise BuilderError("The recorded date wording must occur literally in its date excerpt; otherwise omit the date.")
        date_anchor = literal_anchor(text, date_excerpt, date_start)
        fields.append({"name": "date", "raw_value": recorded_date, "excerpt": date_excerpt, "anchor": date_anchor})
        dates.append({"role": date_role, "raw_date": recorded_date, "start_date": raw_date, "end_date": raw_date,
                      "precision": "day" if raw_date else "unknown"})
        if raw_date and raw_date != recorded_date:
            dates[-1]["inference"] = "operator-confirmed normalization of the recorded date wording"
    elif date_excerpt is not None or date_start is not None:
        raise BuilderError("A separate date excerpt requires recorded date wording.")
    if report_day is not None:
        if not raw_date or date_role == "report":
            raise BuilderError("An additional report day requires a separate exact clinical date.")
        try:
            if date.fromisoformat(report_day).isoformat()!=report_day:
                raise ValueError
        except (ValueError, TypeError):
            raise BuilderError("Copy an exact ISO report date. Never use the import or capture date.") from None
        report_anchor=literal_anchor(text,report_day,report_start)
        if report_day==raw_date and (date_anchor["char_start"]<report_anchor["char_end"] and
                                    report_anchor["char_start"]<date_anchor["char_end"]):
            raise BuilderError("Use separate anchors for the report date and the clinical date.")
        if report_day<raw_date and date_role in {"specimen","historical","result","consultation","event"}:
            raise BuilderError("Report precedes the event. Check date roles and hold the conflict.")
        fields.append({"name":"report_day","raw_value":report_day,"excerpt":report_day,"anchor":report_anchor})
        dates.append({"role":"report","raw_date":report_day,"start_date":report_day,"end_date":report_day,"precision":"day"})
    elif report_start is not None:
        raise BuilderError("Specify the report day for this offset.")
    for key, token in (("site",site), ("laterality",laterality), ("modality",modality),
                       ("specimen",specimen), ("method",method), ("reference_range",reference_range)):
        if token is not None:
            token=label(token,120)
            if token not in excerpt:
                raise BuilderError("A reviewed context field must occur in the exact assertion excerpt.")
            fields.append({"name":key,"raw_value":token,"excerpt":excerpt,"anchor":anchor})
    if accession is not None:
        code=label(accession,80)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./~_-]{3,79}",code) or not any(c.isdigit() for c in code):
            raise BuilderError("Use the exact printed alphanumeric laboratory accession identifier.")
        fields.append({"name":"accession","raw_value":code,"excerpt":code,"anchor":literal_anchor(text,code,None)})
    if collection_time is not None:
        literal=label(collection_time,120)
        if not raw_date or date_role!="specimen" or not re.fullmatch(re.escape(raw_date)+r"[ T](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?",literal):
            raise BuilderError("Use the exact printed ISO specimen date and time, matching the specimen day.")
        fields.append({"name":"printed_specimen_timestamp","raw_value":literal,"excerpt":literal,
                       "anchor":literal_anchor(text,literal,None)})
    content = {
        "source_id": page["source_id"], "reading_id": page["readings"][-1]["reading_id"],
        "concept": concept, "kind": kind, "status": status, "subject": "patient",
        "excerpt": excerpt, "anchor": anchor, **recorded, "dates": dates, "fields": fields,
    }
    if confidence is not None:
        if not re.fullmatch(r"(?:0(?:\.[0-9]{1,12})?|1(?:\.0{1,12})?)", confidence):
            raise BuilderError("Operator-supplied field confidence must be a decimal between 0 and 1, or omitted.")
        content["field_confidence"] = confidence
    if uncertainty is not None:
        content["uncertainty"] = label(uncertainty, 500)
    if revise:
        entry = find_assertion(state, revise)
        if entry["revisions"][-1]["content"]["source_id"] != page["source_id"]:
            raise BuilderError("A revision must remain anchored to its original source page.")
        if entry["revisions"][-1]["content"] == content:
            return entry
    else:
        for entry in state["assertions"]:
            if entry["revisions"][-1]["content"] == content:
                return entry
        if demo_id and any(entry["assertion_id"] == demo_id for entry in state["assertions"]):
            raise BuilderError("The fictional demonstration has already been edited. Use a fresh demo profile for a clean run.")
        entry = {"assertion_id": demo_id or f"assert-{uuid.uuid4().hex}", "revisions": []}
        state["assertions"].append(entry)
    entry["revisions"].append({"revision": len(entry["revisions"]) + 1, "content": content,
                               "created_at": now(), "review": None})
    return entry


def review_fields(version: dict) -> dict:
    content = version["content"]
    fields = {name: content[name] for name in ("concept", "kind", "status", "subject", "excerpt")}
    for name in ("raw_value", "raw_unit", "operator"):
        if content[name] is not None:
            fields[name] = content[name]
    if content["dates"]:
        day = content["dates"][0]
        fields["date"] = day["raw_date"]
        fields["date_role"] = day["role"]
        if day["start_date"] and day["start_date"] != day["raw_date"]:
            fields["normalized_date"] = day["start_date"]
    for f in content["fields"]:
        if f["name"] in {"report_day","site","laterality","modality","specimen","method","reference_range","accession","printed_specimen_timestamp"}:
            fields[f["name"]]=f["raw_value"]
    for name in ("field_confidence", "uncertainty"):
        if name in content:
            fields[name] = content[name]
    return fields


def review_assertion(profile: Profile, state: dict, entry: dict, *, decision: str, reviewer: str,
                     confirmed: set[str], checked_original: bool):
    reviewer = label(reviewer, 120)
    version = entry["revisions"][-1]
    content = version["content"]
    doc, page = find_page(state, content["source_id"])
    if decision == "approve":
        if not checked_original or not identity_current(page) or page["readings"][-1]["reading_id"] != content["reading_id"]:
            raise BuilderError("Current reading, patient attribution and original-page inspection are required.")
        profile.check_original(doc["sha256"])
        if confirmed != set(review_fields(version)):
            raise BuilderError("Approve every supplied field independently, including attribution and date role.")
        if ACCESS_MATERIAL.search(content["excerpt"]) or any(
            ACCESS_MATERIAL.search(field["excerpt"]) for field in content["fields"]
        ):
            raise BuilderError("This excerpt contains recognizable access material. Supply a narrower, safe evidence span.")
        if any(ACCESS_MATERIAL.search(str(value)) for value in review_fields(version).values()):
            raise BuilderError("A proposed field contains recognizable access material.")
    elif decision != "hold":
        raise BuilderError("Use approve or hold.")
    review = {"decision": decision, "reviewer": reviewer, "fields": sorted(confirmed) if decision == "approve" else [],
              "original_sha256": doc["sha256"], "original_checked": checked_original,
              "identity_review_id": page["identity_reviews"][-1]["review_id"] if page["identity_reviews"] else None}
    prior = version["review"]
    if prior is not None:
        if all(prior[key] == value for key, value in review.items()):
            return version
        # Immutable reviewed versions: a changed disposition becomes a new local revision.
        version = {"revision": len(entry["revisions"]) + 1, "content": content,
                   "created_at": now(), "review": None}
        entry["revisions"].append(version)
    version["review"] = {**review, "created_at": now()}
    return version


def current_approved(profile: Profile, state: dict, entry: dict, verified_originals: set[str] | None = None) -> bool:
    version = entry["revisions"][-1]
    review = version["review"]
    doc, page = find_page(state, version["content"]["source_id"])
    if not (review and review["decision"] == "approve" and review["original_checked"]
            and set(review["fields"]) == set(review_fields(version)) and identity_current(page)
            and page["identity_reviews"][-1]["review_id"] == review["identity_review_id"]
            and page["readings"][-1]["reading_id"] == version["content"]["reading_id"]
            and review["original_sha256"] == doc["sha256"]):
        return False
    if verified_originals is None or doc["sha256"] not in verified_originals:
        profile.check_original(doc["sha256"])
        if verified_originals is not None:
            verified_originals.add(doc["sha256"])
    validate_reviewed_version(doc, page, version)
    return True


def validate_reviewed_version(doc: dict, page: dict, version: dict):
    """Recheck stored evidence relationships before a reviewed version is exported or queried."""
    review = version["review"]
    content = version["content"]
    reading = next((item for item in page["readings"] if item["reading_id"] == content["reading_id"]), None)
    identity = next((event for event in page["identity_reviews"] if event["review_id"] == review["identity_review_id"]), None)
    if (not reading or not identity or identity["decision"] != "patient" or not identity["original_checked"]
            or identity["reading_id"] != content["reading_id"] or review["decision"] != "approve"
            or not review["original_checked"] or review["original_sha256"] != doc["sha256"]
            or set(review["fields"]) != set(review_fields(version)) or content["subject"] != "patient"):
        raise BuilderError("A stored reviewed revision is missing its exact attribution or human review binding.")
    if literal_anchor(reading["text"], content["excerpt"], content["anchor"]["char_start"]) != content["anchor"]:
        raise BuilderError("Stored assertion evidence offsets are inconsistent.")
    if ACCESS_MATERIAL.search(content["excerpt"]):
        raise BuilderError("A stored reviewed excerpt is not within the local disclosure boundary.")
    for field in content["fields"]:
        if (field["raw_value"] not in field["excerpt"]
                or literal_anchor(reading["text"], field["excerpt"], field["anchor"]["char_start"]) != field["anchor"]
                or ACCESS_MATERIAL.search(field["excerpt"])):
            raise BuilderError("Stored field evidence is inconsistent with the exact reading.")
