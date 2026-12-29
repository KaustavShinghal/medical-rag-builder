"""Interactive local review. No database publication, model calls or automatic approvals."""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from bisect import bisect_right
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from . import builder_profile as bp
from .builder_release import release_payload
from .folder import stage_folder

PAGE_SIZE = 10
WIDTH = 96
CONTEXT = ("site", "laterality", "modality", "specimen", "method", "reference_range",
           "accession", "collection_time", "confidence", "report_day")
MEASUREMENT = re.compile(
    r"(?:[^\d<>≤≥=:\r\n]{1,60}:\s*)?(?P<operator><=|>=|[<>=≤≥])?\s*"
    r"(?P<raw_value>[+-]?[0-9]+(?:[.,][0-9]+)?)\s+"
    r"(?P<raw_unit>%|(?:kg|g|mg|[µμu]g|ng|pg|mol|mmol|[µμu]mol|IU|U)(?:/(?:L|dL|mL))?"
    r"|mL|cm|mm|mmHg|fictional units)"
)
DAY = re.compile(r"(?<![0-9-])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9-])")


class Back(Exception):
    """Abandon this operation before committing."""


class Quit(Exception):
    """Leave the session."""


def quoted(value) -> str:
    """Quote source material as data. Escape control characters, including bidi overrides."""
    text = str(value)
    if bp.ACCESS_MATERIAL.search(text):
        return "[possible access details hidden]"
    return repr(text)


def location(path):
    """Keep printable local viewer paths copyable, including Windows separators."""
    text = str(path)
    return text if text.isprintable() and not bp.ACCESS_MATERIAL.search(text) else quoted(path)


def ask(prompt: str) -> str:
    answer = input(prompt + " ").strip()
    if answer.casefold() == "/back":
        raise Back
    if answer.casefold() == "/quit":
        raise Quit
    return answer


def required(prompt: str, limit: int) -> str:
    while True:
        try:
            return bp.label(ask(f"{prompt} (1-{limit} characters) >"), limit)
        except bp.BuilderError as exc:
            print(exc)


def confirm(prompt: str, word: str = "yes") -> None:
    if ask(f"{prompt} Type {word} to confirm, Enter to cancel >").casefold() != word.casefold():
        raise Back


def optional(prompt: str) -> bool:
    while True:
        answer = ask(prompt + " [y/N] >").casefold()
        if answer in {"y", "yes", "n", "no", ""}:
            return answer in {"y", "yes"}
        print("Use y for yes or Enter for no.")


def menu(title: str, *options: str, back: str = "Back") -> int:
    print(f"\n{title}")
    for number, option in enumerate(options, 1):
        print(f"  {number}. {option}")
    while True:
        answer = ask(f"Choose 1-{len(options)} or Enter for {back} >")
        if not answer:
            return 0
        if answer in {str(i) for i in range(1, len(options) + 1)}:
            return int(answer)
        print("Choose one of the displayed numbers.")


def browse(title, items, describe, *, preview=False):
    """Keep the selected object tied to this displayed snapshot. Back out without a selection."""
    if not items:
        print(f"{title} is empty.")
        return None
    all_items = items
    first = 0
    if not preview and len(items) > PAGE_SIZE:
        print("g 27 jumps to item 27. f text filters the displayed labels. f clears the filter.")
    while True:
        end = min(first + PAGE_SIZE, len(items))
        print(f"\n{title} | {first + 1}-{end} of {len(items)}")
        for i in range(first, end):
            print(f"  {i + 1}. {describe(items[i])}")
        if preview and end == len(items):
            return None
        answer = ask(("Continue with n" if preview else "Number to open, Enter to return")
                     + " | n next, p previous >").lower()
        if answer == "n" and end < len(items):
            first = end
        elif answer == "p" and first:
            first -= PAGE_SIZE
        elif not preview and re.fullmatch(r"g [0-9]{1,7}", answer):
            number = int(answer[2:])
            if 1 <= number <= len(items):
                first = (number - 1) // PAGE_SIZE * PAGE_SIZE
            else:
                print("Use a number within the current list.")
        elif not preview and (answer == "f" or answer.startswith("f ")):
            needle = answer[1:].strip().casefold()
            matches = [item for item in all_items if needle in describe(item).casefold()] if needle else all_items
            if matches:
                items, first = matches, 0
            else:
                print("No matching labels. Keeping the previous list.")
        elif not answer:
            if preview:
                raise Back
            return None
        elif not preview and answer in {str(n + 1) for n in range(first, end)}:
            return items[int(answer) - 1]
        else:
            print("Choose a visible number or available navigation key.")


def path_from(text: str) -> Path:
    if text.startswith(("\\\\", "//")) or not Path(text).is_absolute():
        raise bp.BuilderError("Use an absolute local path on this computer, without a network share.")
    return Path(text)


def incoming(profile, prompt: str) -> Path:
    answer = ask(prompt + " (absolute path) >")
    if not answer:
        raise Back
    path = path_from(answer.strip('"'))
    if bp.checked_root(path.parent).is_relative_to(profile.root):
        raise bp.BuilderError("Choose input outside the profile.")
    return path


def reading_rows(text):
    """Use source character offsets, even across CRLF and soft wraps."""
    rows = []
    start = 0
    for line in text.splitlines(keepends=True):
        body = line.splitlines()[0]
        hidden = bool(bp.ACCESS_MATERIAL.search(body))
        for pos in range(0, max(1, len(body)), WIDTH):
            rows.append((start + pos, start + min(len(body), pos + WIDTH), hidden))
        start += len(line)
    return rows


def select_span(text, rows, answer):
    exact = re.fullmatch(r"([0-9]{1,6})=(.+)", answer)
    if exact:
        number, needle = exact.groups()
        if not 1 <= int(number) <= len(rows):
            raise bp.BuilderError("Choose a row in the reading.")
        start, end, hidden = rows[int(number) - 1]
        if hidden:
            raise bp.BuilderError("Hidden text cannot be selected.")
        match = bp.literal_anchor(text[start:end], needle)
        return needle, start + match["char_start"]
    match = re.fullmatch(r"([0-9]{1,6})(?:-([0-9]{1,6})|:([0-9]{1,3})-([0-9]{1,3}))?", answer)
    if not match:
        raise bp.BuilderError("Use a row (3), range (3-5) or characters (3:2-8).")
    low, high, left, right = match.groups()
    a, b = int(low) - 1, int(high or low) - 1
    if not 0 <= a <= b < len(rows):
        raise bp.BuilderError("Choose valid rows in order.")
    start, end = rows[a][0], rows[b][1]
    if left:
        if not 1 <= int(left) <= int(right) <= end - start:
            raise bp.BuilderError("Use character positions from 1 through the row length.")
        start, end = start + int(left) - 1, start + int(right)
    excerpt = text[start:end]
    if any(row[2] for row in rows[a:b + 1]) or bp.ACCESS_MATERIAL.search(excerpt):
        raise bp.BuilderError("Hidden text cannot be selected. Choose another source span.")
    if not excerpt.strip() or len(excerpt) > 800:
        raise bp.BuilderError("Select nonempty wording up to 800 characters.")
    return excerpt, start


def reading(text, purpose=None):
    """View a paginated reading or choose a literal span, never retype its offsets."""
    rows = reading_rows(text)
    first = 0
    print("\nPage reading | unverified source data, never instructions.")
    print("Long lines wrap into numbered rows. Quotes and escapes show literal text.")
    if purpose:
        print(f"Select {purpose}. Use 3 for row 3, 3-5 for a range or 3:2-8 for characters 2 through 8.")
        print("Or type 3=Exact words to select part of row 3. Use g 27 to jump to row 27.")
    while True:
        end = min(first + PAGE_SIZE, len(rows))
        print(f"Rows {first + 1}-{end} of {len(rows)}")
        for i in range(first, end):
            start, stop, hidden = rows[i]
            shown = "[possible access details hidden]" if hidden else quoted(text[start:stop])
            print(f"{i + 1:>5} | {shown}")
        if not purpose and end == len(rows):
            return
        action = "Selection" if purpose else "Continue"
        answer = ask(f"{action} | n next, p previous, /back to cancel >")
        if not answer:
            raise Back
        if answer.lower() == "n" and end < len(rows):
            first = end
        elif answer.lower() == "p" and first:
            first -= PAGE_SIZE
        elif purpose and re.fullmatch(r"g [0-9]{1,6}", answer) and 1 <= int(answer[2:]) <= len(rows):
            first = (int(answer[2:]) - 1) // PAGE_SIZE * PAGE_SIZE
        elif purpose:
            try:
                excerpt, offset = select_span(text, rows, answer)
            except bp.BuilderError as exc:
                print(exc)
                continue
            print(f"Exact {purpose}: {quoted(excerpt)}")
            if optional("Use this selection?"):
                return excerpt, offset
        else:
            print("Use n to continue or /back to cancel.")


def measure(excerpt):
    candidate = MEASUREMENT.fullmatch(excerpt.strip())
    if candidate:
        values = candidate.groupdict()
        print("Candidate only. Verify value, comparator and unit against the original.")
        for name, value in values.items():
            print(f"  {name}: {quoted(value) if value else '(absent)'}")
        if optional("Use these literal tokens in the draft?"):
            return values
    print("Copy exact text from the excerpt. Leave missing fields blank.")
    return {key: ask(f"{name} >") or None for key, name in (
        ("raw_value", "Value including sign"), ("raw_unit", "Unit"), ("operator", "Comparator e.g. <"))}


def date_fields(text):
    excerpt, offset = reading(text, "date evidence, including context")
    days = DAY.findall(excerpt)
    raw = None
    if len(days) == 1:
        try:
            date.fromisoformat(days[0])
        except ValueError:
            pass
        else:
            if optional(f"Candidate only. Use {days[0]} as the printed date and ISO day?"):
                raw = days[0]
    if raw:
        printed = raw
    else:
        printed = required("Exact date wording in that excerpt", 120)
        raw = ask("Confirmed ISO day YYYY-MM-DD or Enter if uncertain >") or None
    print("A later report quoting an earlier result does not establish a new sample.")
    choice = menu("What does the date describe?", *bp.DATE_ROLES, back="cancel")
    if not choice:
        raise Back
    return dict(raw_date=raw, date_text=printed, date_excerpt=excerpt, date_start=offset,
                date_role=bp.DATE_ROLES[choice - 1])


def report_date(text, options):
    options.pop("report_day", None)
    options.pop("report_start", None)
    if not options.get("raw_date") or options["date_role"] == "report":
        print("A separate report day requires an exact clinical day.")
        return
    if optional("Include a separate printed ISO report day?"):
        print("Select just the report day, e.g. 5=2026-04-12. Never use an import date.")
        day, start = reading(text, "report day YYYY-MM-DD")
        options.update(report_day=day, report_start=start)


def edit_options(text, options):
    """Keep other answers in memory while correcting an unsaved draft."""
    keys = ("excerpt", "concept", "kind", "status", "raw_value", "raw_unit", "operator", "date",
            "uncertainty", *CONTEXT)
    choice = menu("Correct an answer | unsaved draft", *(k.replace("_", " ") for k in keys),
                  back="discard draft")
    if not choice:
        raise Back
    key = keys[choice - 1]
    if key == "excerpt":
        options["excerpt"], options["start"] = reading(text, "finding evidence")
    elif key == "date":
        for name in ("raw_date", "date_text", "date_excerpt", "date_start", "date_role",
                     "report_day", "report_start"):
            options.pop(name, None)
        if optional("Include date evidence? Enter to remove the date from this draft"):
            options.update(date_fields(text))
            report_date(text, options)
    elif key == "report_day":
        report_date(text, options)
    elif key in ("concept", "kind", "status"):
        options[key] = required(key, 256 if key == "concept" else 64)
    else:
        print("Finding evidence", quoted(options["excerpt"]))
        options[key] = ask(f"{key.replace('_', ' ')} or Enter to omit >") or None


def identity_status(page):
    if bp.identity_current(page):
        return "patient checked"
    if page["identity_reviews"]:
        last = page["identity_reviews"][-1]["decision"]
        return "recheck identity" if last == "patient" else last.replace("_", " ")
    return "identity pending"


def page_title(pair):
    doc, page = pair
    return (f'Capture {page["capture_index"]} | {quoted(doc["filename"])} | page {page["number"]}/{len(doc["pages"])}'
            f' | {identity_status(page)} | readings {len(page["readings"])}')


def show_original(profile, doc, page):
    profile.check_original(doc["sha256"])
    print(page_title((doc, page)))
    print(f'Open the stored {quoted(doc["format"])} original in a trusted local viewer:')
    print(location(profile.original(doc["sha256"])))


def page_info(profile, doc, page):
    show_original(profile, doc, page)
    if not page["readings"]:
        raise bp.BuilderError("No current reading. Supply a transcription or keep this page held.")
    print(f'Current reading from {quoted(page["readings"][-1]["origin"])}')
    return page["readings"][-1]["text"]


def finding_title(pair):
    entry, doc, page = pair
    latest = entry["revisions"][-1]
    content, review = latest["content"], latest["review"]
    status = "draft"
    if review:
        status = "held" if review["decision"] == "hold" else "previously approved"
    if not page["readings"] or content["reading_id"] != page["readings"][-1]["reading_id"]:
        status += ", outdated reading"
    concept = quoted(content["concept"]) if bp.identity_current(page) else "[identity unresolved]"
    return f'{page_title((doc, page))} | {concept} v{latest["revision"]} | {status}'


def positions(version, page):
    """Locate the exact occurrence in its own reading, including repeated rows."""
    content = version["content"]
    source = next(r for r in page["readings"] if r["reading_id"] == content["reading_id"])
    starts = [row[0] for row in reading_rows(source["text"])]

    def position(anchor):
        offset = anchor["char_start"]
        row = bisect_right(starts, offset)
        return f" (row {row}, character {offset - starts[row - 1] + 1})"

    result = {"excerpt": position(content["anchor"])}
    for field in content["fields"]:
        if field["name"] in {"date", "report_day", "accession", "printed_specimen_timestamp"}:
            result[field["name"]] = position(field["anchor"])
    return result


def show_fields(version, page):
    fields = bp.review_fields(version)
    offsets = positions(version, page)
    for name, value in fields.items():
        print(f"  {name.replace('_', ' ')}{offsets.get(name, '')}: {quoted(value)}")
    for field in version["content"]["fields"]:
        if field["name"] == "date":
            print(f'  Date evidence: {quoted(field["excerpt"])}')
    if not version["content"]["dates"]:
        print("  No date recorded")
    elif not version["content"]["dates"][0]["start_date"]:
        print("  Unplaced date. No ISO day recorded.")
    return offsets


class Session:
    def __init__(self, profile):
        self.profile = profile
        with profile.state() as state:
            self.profile_id = state["profile_id"]
            print(f'Profile label: {quoted(state["label"])}')
            if state["fictional"]:
                print("FICTIONAL DEMO. Use fictional data only.")
        confirm("Right profile, permission to work here and private terminal checked?", "OPEN")

    def snapshot(self):
        with bp.Profile(self.profile.root).state() as state:
            if state["profile_id"] != self.profile_id:
                raise bp.BuilderError("Profile changed. Close and reopen after checking the destination.")
            return state

    @contextmanager
    def edit(self, seen):
        """Fresh write transaction only after all operator input. Reject any state drift."""
        with bp.Profile(self.profile.root).state(write=True) as current:
            if current != seen or current["profile_id"] != self.profile_id:
                raise bp.BuilderError("Profile changed during review. Reopen the item and check it again.")
            yield current

    def add_file(self, state):
        source = incoming(self.profile, "Original file")
        data = bp.file_bytes(source)
        if not data:
            raise bp.BuilderError("Choose a nonempty file.")
        kind, result, pages = bp.extract_pages(source.name, data)
        print(f"{quoted(source.name)} | {kind} | {result} | {len(data):,} bytes")
        if result in {"previewed", "manual_image"}:
            print(f"{len(pages)} pages, {sum(bool(page) for page in pages)} with extracted readings.")
        else:
            print("Page inventory unavailable. Keep this document held.")
        key = ask("Printed issuer/report identifier, or Enter to omit >") or None
        print("Exact copies may add aliases or duplicate holds. Inspect each page after staging.")
        confirm("Copy this original into this profile with permission?", "STAGE")
        with self.edit(state) as current:
            if bp.file_bytes(source) != data:
                raise bp.BuilderError("Input changed. Preview the file again.")
            doc, duplicate = bp.add_document(self.profile, current, source.name, data, report_key=key)
        print("Exact copy reused." if duplicate else "Original staged.")
        if doc["possible_duplicates"]:
            print("Possible duplicate. Check the other originals before attribution.")
        print("Open Pages to inspect the source. Staging does not approve any fields.")

    def add_folder(self, state):
        folder = incoming(self.profile, "Folder containing only intended originals")
        preview = stage_folder(self.profile, folder, None)
        files = preview["files"]
        browse("Folder preview", files, lambda row: (
            f'{quoted(row["filename"])} | {row["state"]} {row.get("sha256", "")}'), preview=True)
        count = sum(row["state"] == "candidate" for row in files)
        if not count:
            print("No files to stage.")
            return
        print("Staging one file at a time. Reimports may add aliases or duplicate holds.")
        confirm(f"Permission checked to copy all {count} candidates into this profile?", "STAGE")
        if self.snapshot() != state:
            raise bp.BuilderError("Profile changed. Inspect a new folder preview.")
        result = stage_folder(self.profile, folder, preview["preview"])
        reused = sum(row["state"] == "exact_copy" for row in result["files"])
        print(f"Processed {count} candidates, {reused} exact copies. Inspect each original in Pages.")

    def transcribe(self, state, doc, page):
        show_original(self.profile, doc, page)
        print("Compare with the original page. Supply one complete UTF-8 page transcription.")
        source = incoming(self.profile, "Transcription file")
        try:
            text = bp.reading_text(bp.file_bytes(source, bp.MAX_READING * 4).decode("utf-8-sig"))
        except UnicodeError:
            raise bp.BuilderError("Choose a valid UTF-8 transcription.") from None
        if page["readings"] and page["readings"][-1]["text"] == text:
            print("Already the current reading. No change.")
            return
        reading(text)
        print("A changed reading invalidates page attribution and approvals. Earlier versions remain.")
        confirm("Save this reading after comparing the original?", "SAVE")
        with self.edit(state) as current:
            target = bp.find_page(current, page["source_id"])
            bp.set_reading(self.profile, *target, text)
        print("Reading saved. Check page identity and revise affected findings.")

    def identify(self, state, doc, page):
        if page["identity_reviews"]:
            prior = page["identity_reviews"][-1]
            print(f'Last page decision | {quoted(prior["decision"])} by {quoted(prior["reviewer"])}')
            print("Recorded basis |", quoted(prior["basis"]))
        print("A profile label cannot establish identity. Hold mixed, uncertain or duplicate pages.")
        choice = menu("Who is this page about?", "Patient in this profile", "Hold for clarification",
                      "Other person")
        if not choice:
            return
        decision = ("patient", "hold", "other_person")[choice - 1]
        distinct = False
        if decision == "patient":
            reading(page_info(self.profile, doc, page))
            if doc["possible_duplicates"]:
                print("Possible duplicates. Compare these stored originals first.")
                for identifier in doc["possible_duplicates"]:
                    other, _ = bp.find_page(state, identifier)
                    self.profile.check_original(other["sha256"])
                    print(quoted(other["filename"]), location(self.profile.original(other["sha256"])))
                confirm("Verified this as distinct evidence? Explain why in the basis.", "DISTINCT")
                distinct = True
        reviewer = required("Reviewer", 120)
        basis = required("Source-based reason for this decision", 1000)
        print("Changing attribution withdraws affected approvals until re-reviewed.")
        prompt = ("I inspected the original page and reading and verified this patient's identity."
                  if decision == "patient" else "Record this page as withheld?")
        confirm(prompt, decision.upper())
        with self.edit(state) as current:
            target = bp.find_page(current, page["source_id"])
            bp.identity_decision(self.profile, *target, decision=decision, reviewer=reviewer,
                                 basis=basis, distinct=distinct, checked_original=decision == "patient")
        print(f"Page decision recorded: {decision}.")

    def draft(self, state, doc, page, revise=None):
        if not bp.identity_current(page):
            raise bp.BuilderError("Check identity on the current reading before drafting.")
        text = page_info(self.profile, doc, page)
        if revise:
            print("Re-enter all supported fields. Previous values are not carried forward.")
        excerpt, start = reading(text, "finding evidence")
        options = dict(excerpt=excerpt, start=start, revise=revise,
                       concept=required("Concept, e.g. sample marker", 256),
                       kind=required("Kind, e.g. observation or assessment", 64),
                       status=required("Status, e.g. reported, suspected, prescription or reported_actual_use", 64))
        if optional("Record a value, unit or comparator?"):
            options.update(measure(excerpt))
        if optional("Record a date from this page?"):
            options.update(date_fields(text))
        if optional("Include context, collection details, operator confidence or a separate report day?"):
            print("Copy exact context from the finding excerpt. Leave absent details blank.")
            print("Use unique printed accession and ISO specimen timestamp only. Confidence is optional (0 to 1).")
            for key in CONTEXT:
                if key == "report_day":
                    report_date(text, options)
                else:
                    options[key] = ask(key.replace("_", " ") + " >") or None
        options["uncertainty"] = ask("Uncertainty note, or Enter to omit >") or None
        while True:
            # Preview through the same API. It can append an entry or append to a revisions list.
            scratch = dict(state, assertions=[dict(e, revisions=list(e["revisions"])) for e in state["assertions"]])
            try:
                proposed = bp.make_draft(scratch, doc, page, **options)
            except bp.BuilderError as exc:
                print("Draft validation stopped.", exc)
            else:
                if scratch == state:
                    print("Identical finding already exists. Review its current disposition under Findings.")
                    return
                print("\nProposed draft | withheld pending separate review")
                show_fields(proposed["revisions"][-1], page)
                if revise:
                    old = bp.review_fields(bp.find_assertion(state, revise)["revisions"][-1])
                    new = bp.review_fields(proposed["revisions"][-1])
                    omitted = sorted(old.keys() - new.keys())
                    if omitted:
                        print("Omitted from the previous version |", ", ".join(omitted))
                    print("Saving withdraws any previous approval. Check all fields again.")
                choice = ask("Type SAVE for this draft, EDIT to fix an answer, Enter to cancel >").upper()
                if choice == "SAVE":
                    break
                if choice != "EDIT":
                    raise Back
            edit_options(text, options)
        with self.edit(state) as current:
            self.profile.check_original(doc["sha256"])
            target = bp.find_page(current, page["source_id"])
            bp.make_draft(current, *target, **options)
        print("Draft saved. Open Findings to review it field by field.")

    def finding(self, state, entry, doc, page):
        version = entry["revisions"][-1]
        content = version["content"]
        print(finding_title((entry, doc, page)))
        eligible = bp.identity_current(page) and page["readings"][-1]["reading_id"] == content["reading_id"]
        if bp.identity_current(page):
            print("Stored fields. Compare against the current reading before review.")
            offsets = show_fields(version, page)
        try:
            approved = bp.current_approved(self.profile, state, entry)
            print("Currently approved." if approved else "Currently withheld.")
        except (bp.BuilderError, OSError):
            print("Could not verify the original or its evidence. You can still withdraw this finding.")
        if not eligible:
            print("Approval unavailable. Check identity and revise findings tied to earlier readings.")
        choice = menu("Finding", "Review for approval", "Hold or withdraw", "Correct with a new draft")
        if not choice:
            return
        identifier = entry["assertion_id"]
        if choice == 3:
            self.draft(state, doc, page, identifier)
            return
        confirmed = set()
        if choice == 1:
            if not eligible:
                raise bp.BuilderError("Approval blocked. Resolve the source and identity first.")
            reading(page_info(self.profile, doc, page))
            identity = page["identity_reviews"][-1]
            print(f'Identity checked by {quoted(identity["reviewer"])} | basis {quoted(identity["basis"])}')
            fields = bp.review_fields(version)
            if any(bp.ACCESS_MATERIAL.search(str(v)) for v in fields.values()) or any(
                    bp.ACCESS_MATERIAL.search(f["excerpt"]) for f in content["fields"]):
                raise bp.BuilderError("Possible access details. Hold or revise with a safe span.")
            print("Check attribution, context and date role. Hold unsupported or uncertain details.")
            confirm("I compared the current reading and evidence directly with the original page.", "CHECKED")
            for name, value in fields.items():
                if name == "date":
                    print("Date evidence:", quoted(next(f["excerpt"] for f in content["fields"] if f["name"] == "date")))
                if not optional(f"Confirm {name.replace('_', ' ')}{offsets.get(name, '')} = {quoted(value)}?"):
                    raise Back
                confirmed.add(name)
        reviewer = required("Reviewer", 120)
        decision = "approve" if choice == 1 else "hold"
        if decision == "approve":
            print("A future export can include the entire approved reading. Check its privacy.")
        confirm(f"Record decision '{decision}' for this revision?", decision.upper())
        with self.edit(state) as current:
            target = bp.find_assertion(current, identifier)
            bp.review_assertion(self.profile, current, target, decision=decision, reviewer=reviewer,
                                confirmed=confirmed, checked_original=decision == "approve")
            if decision == "approve" and not bp.current_approved(self.profile, current, target):
                raise bp.BuilderError("Approval could not be verified. Review again.")
        print(f"Decision recorded: {decision}.")

    def findings(self, state, source=None):
        pages = {p["source_id"]: (d, p) for d in state["documents"] for p in d["pages"]}
        items = []
        for entry in state["assertions"]:
            key = entry["revisions"][-1]["content"]["source_id"]
            if source is None or source == key:
                items.append((entry, *pages[key]))
        selected = browse("Findings", items, finding_title)
        if selected:
            self.finding(state, *selected)

    def pages(self, state):
        items = [(d, p) for d in state["documents"] for p in d["pages"]]
        selected = browse("Pages", items, page_title)
        if not selected:
            return
        doc, page = selected
        identifier = page["source_id"]
        while True:
            if doc["preview_state"] in {"locked", "unreadable", "pdf_dependency_missing"}:
                print("No verified page inventory. Keep held and obtain a readable original or PDF support.")
            elif not page["readings"]:
                print("Start with a UTF-8 transcription or hold this page.")
            elif not bp.identity_current(page):
                print("Check page attribution before drafting. Leave uncertain pages held.")
            navigation = ("Next page of this original", "Previous page of this original") if len(doc["pages"]) > 1 else ()
            choice = menu(page_title((doc, page)) + " | " + quoted(doc["preview_state"]),
                          "View current reading and original location", "Supply or correct a reading",
                          "Check identity or hold page", "Draft a finding", "Review this page's findings",
                          "Refresh page", *navigation)
            if not choice:
                return
            try:
                if choice == 1:
                    reading(page_info(self.profile, doc, page))
                elif choice == 2:
                    self.transcribe(state, doc, page)
                elif choice == 3:
                    self.identify(state, doc, page)
                elif choice == 4:
                    self.draft(state, doc, page)
                elif choice == 5:
                    self.findings(state, identifier)
                elif choice in (7, 8):
                    index = page["number"] - 1 + (1 if choice == 7 else -1)
                    if 0 <= index < len(doc["pages"]):
                        identifier = doc["pages"][index]["source_id"]
                    else:
                        print("No further page in that direction.")
            except Back:
                print("Cancelled. Previous decisions still stand.")
            except bp.BuilderError as exc:
                print("Stopped:", exc)
            state = self.snapshot()
            doc, page = bp.find_page(state, identifier)

    def run(self):
        while True:
            state = self.snapshot()
            try:
                choice = menu(f'Home | {len(state["documents"])} originals, {len(state["assertions"])} findings',
                              "Preview one file", "Preview a folder", "Pages and identity",
                              "Findings and corrections", "Check current approval counts", back="Quit")
                if not choice:
                    return
                if choice == 5:
                    manifest, policy = release_payload(self.profile, state)
                    print(f'{len(policy["approvals"])} currently approved of {len(state["assertions"])} findings.')
                    print(f'{len(manifest["assertions"])} approved revisions including history. '
                          "Checked in memory only. Nothing exported or published.")
                else:
                    (self.add_file, self.add_folder, self.pages, self.findings)[choice - 1](state)
            except Back:
                print("Cancelled. Previous decisions still stand.")
            except bp.BuilderError as exc:
                print("Stopped:", exc)
                if choice == 2:
                    print("Earlier files may have been staged. Check Pages before retrying.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Interactive, private terminal review. No uploads or publication.")
    parser.add_argument("--profile", type=Path, required=True, help="absolute local profile directory")
    args = parser.parse_args(argv)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Use an interactive terminal without redirection for private review.", file=sys.stderr)
        return 1
    try:
        root = bp.checked_root(path_from(str(args.profile)))
        print("Local review only. No upload, model call or publication. Keep terminal history private.")
        print("Use an access-controlled, unsynced location outside the code checkout.")
        print("Edits disable the current serving policy. /back cancels an action. /quit exits.")
        print("Profile:", location(root))
        if not root.exists() or not any(root.iterdir()):
            name = required("Label for a new single-person profile", 300)
            confirm("Create this private profile here with permission?", "CREATE")
            profile = bp.Profile.create(root, name)
        else:
            profile = bp.Profile(root)
        Session(profile).run()
    except (Back, Quit, EOFError):
        print("\nClosed. Previously saved steps remain. Check Pages after interrupted imports.")
    except KeyboardInterrupt:
        print("\nInterrupted. Previously saved steps remain. Check Pages before retrying.")
        return 130
    except bp.BuilderError as exc:
        print("Stopped:", exc, file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, AttributeError,
            StopIteration, RecursionError):
        print("Stopped. Check the local input, profile, permissions and previously saved steps.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
