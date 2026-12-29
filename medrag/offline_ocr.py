"""Optional local OCR and review-bound transcript candidates for staged pages."""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

from .builder_profile import (
    HEX, MAX_PAGES, MAX_READING, BuilderError, Profile, atomic_bytes, checked_root,
    digest, file_bytes, find_page, label, load_json, now, packed, reading_text, set_reading,
)


CANDIDATES = "ocr-candidates"
MAX_CANDIDATE = 2 * 1024 * 1024
MAX_RASTER = 64 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
PDF_EDGE = 3000
OCR_EDGE = 4000
OCR_SECONDS = 60
PDF_SECONDS = 30
LANGUAGES = re.compile(r"[A-Za-z0-9_]{1,40}(?:\+[A-Za-z0-9_]{1,40}){0,4}\Z")
PSM = (3, 4, 6, 7, 11, 12, 13)
REVIEWABLE = {"previewed", "manual_image"}


def _executable(name: str) -> Path | None:
    found = shutil.which(name)
    if not found:
        return None
    try:
        path = Path(found).resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not path.is_file() or (os.name == "nt" and path.suffix.lower() != ".exe"):
        return None
    return path


def _require_executable(name: str) -> Path:
    path = _executable(name)
    if path is None:
        raise BuilderError(f"Optional local {name} executable is unavailable. Run OCR doctor.")
    return path


def _child_environment() -> dict[str, str]:
    # Only the environment needed by the locally installed tools. In particular,
    # do not propagate the operator's application or database credentials.
    names = {"PATH", "SystemRoot", "WINDIR", "LANG", "LC_ALL", "LC_CTYPE", "TESSDATA_PREFIX", "LD_LIBRARY_PATH"}
    environment = {name: os.environ[name] for name in names if name in os.environ}
    environment.update(OMP_THREAD_LIMIT="1", OMP_NUM_THREADS="1")
    return environment


def _invoke(executable: Path, arguments: list[str], data: bytes, *,
            timeout: int, max_output: int) -> bytes:
    """Bound pipe output and runtime; never include child stderr in the response."""
    try:
        process = subprocess.Popen([str(executable), *arguments], cwd=executable.parent,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env=_child_environment(), shell=False)
    except OSError:
        raise BuilderError("A local OCR tool could not be started.") from None
    output = bytearray()
    problems: list[str] = []

    def terminate() -> None:
        try:
            process.kill()
        except OSError:
            pass

    def feed() -> None:
        try:
            with process.stdin as stream:
                stream.write(data)
        except BrokenPipeError:
            pass  # The tool's exit status still has to be checked.
        except OSError:
            problems.append("A local OCR tool could not read its input.")
            terminate()

    def collect() -> None:
        try:
            with process.stdout as stream:
                while chunk := stream.read(64 * 1024):
                    if len(output) + len(chunk) > max_output:
                        problems.append("A local OCR tool exceeded the output limit.")
                        terminate()
                        return
                    output.extend(chunk)
        except OSError:
            problems.append("A local OCR tool produced unreadable output.")
            terminate()

    writer = threading.Thread(target=feed, daemon=True)
    reader = threading.Thread(target=collect, daemon=True)
    writer.start()
    reader.start()
    try:
        exit_code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise BuilderError("A local OCR tool exceeded the time limit.") from None
    finally:
        if process.poll() is None:
            terminate()
        process.wait()
        writer.join()
        reader.join()
    if problems:
        raise BuilderError(problems[0])
    if exit_code:
        raise BuilderError("A local OCR tool failed. Check its installation and this source's format.")
    return bytes(output)


def _available_languages(executable: Path) -> list[str]:
    report = _invoke(executable, ["--list-langs"], b"", timeout=5, max_output=64 * 1024)
    # The header can contain the installation path. Only return language names.
    return [line for line in report.decode("utf-8", errors="replace").splitlines()[1:]
            if LANGUAGES.fullmatch(line) and "+" not in line]


def doctor(profile_path: Path | None = None) -> dict:
    tesseract = _executable("tesseract")
    poppler = _executable("pdftoppm")
    pillow = importlib.util.find_spec("PIL") is not None
    pypdf = importlib.util.find_spec("pypdf") is not None
    available_languages = []
    if tesseract:
        try:
            available_languages = _available_languages(tesseract)
        except BuilderError:
            pass
    result = {"local_only": True, "tesseract_found": tesseract is not None,
              "pdftoppm_found": poppler is not None, "pillow_found": pillow, "pypdf_found": pypdf,
              "tesseract_languages": available_languages,
              "image_ocr_ready": pillow and bool(available_languages),
              "pdf_ocr_ready": pillow and pypdf and poppler is not None and bool(available_languages),
              "supplied_transcript_ready": True,
              "note": "No installations, remote service checks or record OCR were performed."}
    if profile_path is not None:
        Profile(profile_path)
        result["profile_opened"] = True
    return result


def _pdf_raster(data: bytes, page: int) -> bytes:
    executable = _require_executable("pdftoppm")
    # Both PDF and raster are piped in memory. With no output prefix, pdftoppm
    # writes the selected single page to stdout, and '-' is its stdin input.
    return _invoke(executable, ["-f", str(page), "-l", str(page), "-singlefile",
                               "-scale-to", str(PDF_EDGE), "-png", "-"], data,
                   timeout=PDF_SECONDS, max_output=MAX_RASTER)


def _raster_for_ocr(data: bytes, *, expected_format: str, rotate: int,
                    crop: tuple[int, ...] | None) -> tuple[bytes, dict]:
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise BuilderError("Optional Pillow is unavailable. Run OCR doctor.") from None
    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.format != expected_format or original.width * original.height > MAX_IMAGE_PIXELS:
                raise BuilderError("The image format or pixel count exceeds the supported OCR limits.")
            if getattr(original, "n_frames", 1) != 1:
                raise BuilderError("OCR requires an image with exactly one frame.")
            # Correct camera orientation before applying explicit clockwise rotation.
            image = ImageOps.exif_transpose(original)
            if rotate:
                turns = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                         270: Image.Transpose.ROTATE_90}
                image = image.transpose(turns[rotate])
            oriented_size = list(image.size)
            if crop is not None:
                left, top, right, bottom = crop
                if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
                    raise BuilderError("Crop must be a nonempty rectangle within the oriented page's pixel dimensions.")
                image = image.crop(crop)
            image.thumbnail((OCR_EDGE, OCR_EDGE), Image.Resampling.LANCZOS)
            if "A" in image.getbands() or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            # Create a fresh pixel-only image so EXIF and ancillary image metadata
            # cannot accompany the raster sent to the OCR executable.
            clean = Image.frombytes("RGB", image.size, image.tobytes())
            buffer = io.BytesIO()
            clean.save(buffer, format="PNG")
            raster = buffer.getvalue()
            if len(raster) > MAX_RASTER:
                raise BuilderError("The prepared OCR raster exceeds the byte limit.")
            return raster, {"oriented_size": oriented_size, "ocr_size": list(image.size),
                            "rotation_clockwise": rotate, "crop_pixels": list(crop) if crop is not None else None}
    except BuilderError:
        raise
    except (OSError, ValueError, SyntaxError, OverflowError, Image.DecompressionBombError):
        raise BuilderError("The image could not be safely opened or transformed.") from None


def _recognize(data: bytes, *, format: str, page: int, language: str, psm: int,
               rotate: int, crop: tuple[int, ...] | None) -> tuple[str, dict]:
    executable = _require_executable("tesseract")
    available = _available_languages(executable)
    if any(identifier not in available for identifier in language.split("+")):
        raise BuilderError("Requested local OCR language data is unavailable. Run OCR doctor.")
    if format == "pdf":
        data = _pdf_raster(data, page)
    expected_format = "JPEG" if format == "jpeg" else "PNG"
    raster, parameters = _raster_for_ocr(data, expected_format=expected_format, rotate=rotate, crop=crop)
    version = _invoke(executable, ["--version"], b"", timeout=5, max_output=64 * 1024)
    first_line = version.decode("utf-8", errors="replace").splitlines()[0] if version else ""
    version_match = re.match(r"tesseract\s+([A-Za-z0-9.\-+_]+)", first_line)
    result = _invoke(executable, ["stdin", "stdout", "-l", language, "--psm", str(psm)], raster,
                     timeout=OCR_SECONDS, max_output=4 * MAX_READING)
    try:
        text = result.decode("utf-8")
    except UnicodeError:
        raise BuilderError("The local OCR output is not valid UTF-8.") from None
    if not text.strip():
        raise BuilderError("OCR returned no readable text. Check the source or try another orientation or crop.")
    parameters.update(language=language, psm=psm, engine_version=version_match.group(1) if version_match else None,
                      pdf_scale_edge=PDF_EDGE if format == "pdf" else None)
    return reading_text(text), parameters


def _binding(state: dict, doc: dict, page: dict) -> dict:
    latest = page["readings"][-1] if page["readings"] else None
    assertions = [entry for entry in state["assertions"]
                  if entry["revisions"][-1]["content"]["source_id"] == page["source_id"]]
    return {"profile_id": state["profile_id"], "source_id": page["source_id"], "page": page["number"],
            "original_sha256": doc["sha256"], "format": doc["format"],
            "current_reading_id": latest["reading_id"] if latest else None,
            "current_reading_sha256": digest(latest["text"].encode("utf-8")) if latest else None,
            "review_state_sha256": digest(packed([page, assertions, doc["preview_state"], doc["possible_duplicates"]]))}


def _candidate_directory(profile: Profile, *, create: bool = False) -> Path:
    folder = profile.root / CANDIDATES
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    checked_root(folder)
    if not folder.is_dir():
        raise BuilderError("The private OCR candidate directory is unavailable.")
    return folder


def _save_candidate(profile: Profile, binding: dict, text: str, method: str, parameters: dict) -> dict:
    value = {"schema_version": 1, "status": "provisional", "binding": binding,
             "method": method, "parameters": parameters, "text": reading_text(text)}
    contents = packed(value)
    if len(contents) + 1 > MAX_CANDIDATE:
        raise BuilderError("The OCR candidate exceeds the private artifact size limit.")
    identifier = digest(contents)
    path = _candidate_directory(profile, create=True) / f"{identifier}.json"
    if path.exists() or path.is_symlink():
        if file_bytes(path, MAX_CANDIDATE) != contents + b"\n":
            raise BuilderError("An existing candidate artifact differs from its original contents.")
    else:
        atomic_bytes(path, contents + b"\n")
    return {"candidate": identifier, "candidate_file": str(path), "status": "provisional", "method": method,
            "source_id": binding["source_id"], "page": binding["page"], "characters": len(text),
            "current_reading_exists": binding["current_reading_id"] is not None, "parameters": parameters,
            "next": "Inspect the original and candidate privately. Accept only the complete, human-checked page."}


def _staged_page(profile: Profile, source: str, page_number: int | None) -> tuple[dict, bytes]:
    if page_number is not None and (type(page_number) is not int or not 1 <= page_number <= MAX_PAGES):
        raise BuilderError("Choose a staged page number from 1 to 100.")
    with profile.state() as state:
        doc, page = find_page(state, source, page_number)
        if doc["preview_state"] not in REVIEWABLE:
            raise BuilderError("A verified page inventory is required. Check this source in the builder first.")
        return _binding(state, doc, page), profile.check_original(doc["sha256"])


def preview(profile: Profile, source: str, *, page: int | None = None, language: str = "eng", psm: int = 3,
            rotate: int = 0, crop: tuple[int, ...] | None = None) -> dict:
    if not LANGUAGES.fullmatch(language) or psm not in PSM or rotate not in (0, 90, 180, 270):
        raise BuilderError("Invalid local OCR language, segmentation mode or rotation.")
    if crop is not None and (len(crop) != 4 or any(type(value) is not int for value in crop)):
        raise BuilderError("Crop requires four integer pixel coordinates.")
    binding, data = _staged_page(profile, source, page)
    if binding["format"] not in {"jpeg", "png", "pdf"}:
        raise BuilderError("Local OCR preview supports staged JPEG, PNG and PDF pages.")
    text, parameters = _recognize(data, format=binding["format"], page=binding["page"], language=language,
                                  psm=psm, rotate=rotate, crop=crop)
    return _save_candidate(profile, binding, text, "local_tesseract", parameters)


def _transcript(path: Path) -> str:
    checked_root(path.absolute().parent)
    try:
        return reading_text(file_bytes(path, 4 * MAX_READING + 3).decode("utf-8-sig"))
    except UnicodeError:
        raise BuilderError("Supply a valid UTF-8 transcript.") from None


def supply(profile: Profile, source: str, *, page: int | None, path: Path) -> dict:
    binding, _ = _staged_page(profile, source, page)
    return _save_candidate(profile, binding, _transcript(path), "supplied_transcript", {})


def _load_candidate(profile: Profile, identifier: str) -> dict:
    if not isinstance(identifier, str) or not HEX.fullmatch(identifier):
        raise BuilderError("Enter the exact SHA-256 candidate digest from a private OCR preview.")
    path = _candidate_directory(profile) / f"{identifier}.json"
    try:
        value = load_json(path, MAX_CANDIDATE)
        if (digest(packed(value)) != identifier or value["schema_version"] != 1 or value["status"] != "provisional"
                or value["method"] not in {"local_tesseract", "supplied_transcript"}):
            raise ValueError
        reading_text(value["text"])
        binding = value["binding"]
        if type(binding["page"]) is not int or not 1 <= binding["page"] <= MAX_PAGES:
            raise ValueError
        if not isinstance(binding["source_id"], str) or not isinstance(value["parameters"], dict):
            raise ValueError
        return value
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise BuilderError("The OCR candidate is invalid or its digest does not match.") from None


def accept(profile: Profile, identifier: str, *, reviewer: str, confirm_original: bool,
           replace_existing: bool = False, path: Path | None = None) -> dict:
    reviewer = label(reviewer, 120)
    if not confirm_original:
        raise BuilderError("Confirm that you compared the entire page reading against the original.")
    value = _load_candidate(profile, identifier)
    binding = value["binding"]
    if value["parameters"].get("crop_pixels") is not None and path is None:
        raise BuilderError("A crop is partial evidence. Supply a complete, corrected UTF-8 page reading with --file.")
    text = _transcript(path) if path is not None else value["text"]
    with profile.state(write=True) as state:
        if state["profile_id"] != binding.get("profile_id"):
            raise BuilderError("The candidate belongs to a different profile.")
        doc, page = find_page(state, binding["source_id"], binding["page"])
        if doc["sha256"] != binding.get("original_sha256") or doc["preview_state"] not in REVIEWABLE:
            raise BuilderError("The staged original binding changed. Create a fresh preview.")
        profile.check_original(doc["sha256"])
        latest = page["readings"][-1] if page["readings"] else None
        if latest and latest["text"] == text and latest.get("ocr_review", {}).get("candidate_sha256") == identifier:
            return {"status": "already_accepted", "reading_id": latest["reading_id"], "candidate": identifier,
                    "source_id": page["source_id"], "page": page["number"]}
        if _binding(state, doc, page) != binding:
            raise BuilderError("The page or its review state changed after preview. Create a fresh candidate.")
        if latest and latest["text"] == text:
            return {"status": "unchanged", "reading_id": latest["reading_id"], "candidate": identifier,
                    "source_id": page["source_id"], "page": page["number"]}
        if latest and not replace_existing:
            raise BuilderError("This page has a reading. Use --replace-existing only after reviewing the revision and its approval impact.")
        reading = set_reading(profile, doc, page, text)
        reading["ocr_review"] = {"candidate_sha256": identifier, "candidate_text_sha256": digest(value["text"].encode("utf-8")),
                                 "reviewer": reviewer, "reviewed_at": now(), "method": value["method"],
                                 "parameters": value["parameters"], "corrected": text != value["text"]}
        return {"status": "accepted_operator_reading", "reading_id": reading["reading_id"], "candidate": identifier,
                "source_id": page["source_id"], "page": page["number"], "revised_existing_reading": latest is not None,
                "next": "Review page identity and draft/review each finding in the builder. Prior approvals require re-review."}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, help="Existing private profile, outside the checkout.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="Check optional local tools and installed language packs.")
    cmd = commands.add_parser("preview", help="Recognize a staged page; write a private provisional candidate only.")
    cmd.add_argument("source", help="Staged source/page ID from medical-memory sources.")
    cmd.add_argument("--page", type=int, help="One-based staged page number.")
    cmd.add_argument("--language", default="eng", help="Installed local language identifier(s), e.g. eng+hin.")
    cmd.add_argument("--psm", type=int, default=3, choices=PSM, help="Tesseract page segmentation mode.")
    cmd.add_argument("--rotate", type=int, default=0, choices=(0, 90, 180, 270), help="Clockwise rotation after EXIF orientation.")
    cmd.add_argument("--crop", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"), help="Oriented raster pixel rectangle.")
    cmd = commands.add_parser("supply", help="Stage a supplied UTF-8 transcript as a provisional candidate.")
    cmd.add_argument("source")
    cmd.add_argument("--page", type=int)
    cmd.add_argument("--file", type=Path, required=True)
    cmd = commands.add_parser("accept", help="Accept a human-checked complete page reading against its original.")
    cmd.add_argument("candidate", help="Exact preview SHA-256 digest.")
    cmd.add_argument("--reviewer", required=True)
    cmd.add_argument("--confirm-original", required=True, action="store_true", help="I checked the complete reading against the original page.")
    cmd.add_argument("--replace-existing", action="store_true", help="Explicitly append a revision to an existing reading and require fresh evidence reviews.")
    cmd.add_argument("--file", type=Path, help="Complete corrected UTF-8 page reading; mandatory for crop candidates.")
    cmd = commands.add_parser("inspect", help="Print sensitive provisional candidate text to this terminal.")
    cmd.add_argument("candidate")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "doctor":
            result = doctor(args.profile)
        else:
            if args.profile is None:
                raise BuilderError("Supply an existing private profile using --profile before the subcommand.")
            profile = Profile(args.profile)
            if args.command == "preview":
                result = preview(profile, args.source, page=args.page, language=args.language, psm=args.psm,
                                 rotate=args.rotate, crop=tuple(args.crop) if args.crop is not None else None)
            elif args.command == "supply":
                result = supply(profile, args.source, page=args.page, path=args.file)
            elif args.command == "inspect":
                result = _load_candidate(profile, args.candidate)
                with profile.state() as state:
                    if result["binding"].get("profile_id") != state["profile_id"]:
                        raise BuilderError("The candidate belongs to another profile.")
            else:
                result = accept(profile, args.candidate, reviewer=args.reviewer, confirm_original=args.confirm_original,
                                replace_existing=args.replace_existing, path=args.file)
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return 0
    except BuilderError as error:
        print(f"Medical RAG Builder offline OCR: {error}", file=sys.stderr)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        print("Medical RAG Builder offline OCR: the local operation could not complete. Check the profile, source and local dependencies.",
              file=sys.stderr)
    except KeyboardInterrupt:
        print("Medical RAG Builder offline OCR: interrupted. Committed state is preserved.", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
