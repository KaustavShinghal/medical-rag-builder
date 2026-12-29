"""Fictional, isolated interaction tests for the local operator guide."""
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from medrag import builder_profile as bp
from medrag import guided


TEXT = ("Fictional Example\r\nSpecimen: 2026-04-10\r\nMarker: <42 mg/L\r\n"
        "Marker: <42 mg/L\r\nPossible finding\r\n")
PATIENT = ["3", "1", "Operator", "Verified fictional subject on this page", "PATIENT"]
DRAFT = ["4", "4", "y", "marker", "observation", "reported", "y", "y",
         "y", "2", "y", "y", "2", "n", "", "SAVE"]
REVIEW = ["1", "CHECKED", *(["yes"] * 10), "Operator", "APPROVE"]


class Terminal(io.StringIO):
    def isatty(self):
        return True


class GuideTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / "profile"
        self.profile = bp.Profile.create(self.root, "Fictional Example", fictional=True)
        self.file = self.folder / "example.txt"
        self.file.write_bytes(TEXT.encode())

    def interact(self, *steps, code=0, profile=None):
        out = Terminal()
        responses = iter(steps)

        def answer(prompt):
            out.write(prompt + "\n")
            try:
                action = next(responses)
            except StopIteration:
                self.fail(f"Unexpected prompt at end of script:\n{out.getvalue()[-600:]}")
            if callable(action):
                action = action(prompt)
            if isinstance(action, BaseException):
                raise action
            return str(action)

        with patch("sys.stdin", Terminal()), patch("sys.stdout", out), patch("sys.stderr", out), \
                patch("builtins.input", answer):
            status = guided.main(["--profile", str(profile or self.root)])
        self.assertEqual(code, status, out.getvalue()[-600:])
        self.assertEqual(list(responses), [], out.getvalue()[-600:])
        return out.getvalue()

    def stage(self, *, patient=False):
        with self.profile.state(write=True) as state:
            doc, _ = bp.add_document(self.profile, state, self.file.name, self.file.read_bytes())
            if patient:
                bp.identity_decision(self.profile, doc, doc["pages"][0], decision="patient",
                                     reviewer="Operator", basis="Fictional example", checked_original=True)

    def snapshot(self):
        with self.profile.state() as state:
            return state

    def test_end_to_end_exact_occurrence_dates_approval_and_hold(self):
        output = self.interact("OPEN", "1", self.file, "", "STAGE", "3", "1", *PATIENT,
                               *DRAFT, "5", "1", *REVIEW, "", "5", "")
        self.assertIn("1 currently approved of 1", output)
        self.assertIn("4 | 'Marker: <42 mg/L'", output)
        self.assertIn("Candidate only", output)
        self.assertIn("Confirm date role", output)
        self.assertIn("Confirm subject", output)
        self.assertIn("Confirm excerpt (row 4, character 1)", output)
        self.assertIn("Date evidence", output)
        state = self.snapshot()
        entry = state["assertions"][0]
        self.assertNotIn(entry["assertion_id"], output)
        self.assertTrue(bp.current_approved(self.profile, state, entry))
        content = entry["revisions"][-1]["content"]
        self.assertEqual(content["anchor"]["char_start"], TEXT.rindex("Marker"))
        self.assertEqual(content["dates"][0]["role"], "specimen")
        self.assertEqual(content["dates"][0]["raw_date"], "2026-04-10")
        self.assertEqual((content["operator"], content["raw_value"], content["raw_unit"]), ("<", "42", "mg/L"))
        self.assertFalse((self.root / "exports").exists())
        policy = self.root / bp.ACTIVE_POLICY
        bp.write_json(policy, {"release_id": "fictional", "approvals": [{"fictional": True}]})
        self.interact("OPEN", "4", "1", "2", "Operator", "", "")
        self.assertTrue(bp.load_json(policy)["approvals"])
        out = self.interact("OPEN", "4", "1", "2", "Operator", "HOLD", "5", "")
        self.assertEqual(bp.load_json(policy)["approvals"], [])
        self.assertIn("0 currently approved of 1", out)
        self.assertIn("1 approved revisions including history", out)
        latest = self.snapshot()["assertions"][0]["revisions"]
        self.assertEqual([v["review"]["decision"] for v in latest], ["approve", "hold"])

    def test_no_piped_review_or_implicit_profile(self):
        path = self.folder / "new"
        with patch("sys.stdin", io.StringIO("CREATE\n")), patch("sys.stderr", io.StringIO()):
            self.assertEqual(1, guided.main(["--profile", str(path)]))
        self.assertFalse(path.exists())
        self.interact("Fictional", "", profile=path)
        self.assertFalse(path.exists())
        self.interact("Fictional", "CREATE", "OPEN", "", profile=path)
        with bp.Profile(path).state() as state:
            self.assertEqual(state["label"], "Fictional")
        self.interact(profile="relative", code=1)
        with self.assertRaises(bp.BuilderError):
            guided.path_from(r"\\server\share\example")

    def test_cancellation_eof_and_interruption_leave_no_partial_approval(self):
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", *DRAFT, "", "")
        before = self.snapshot()
        for cancel in ("/back", "", "n", "/quit", EOFError(), KeyboardInterrupt()):
            with self.subTest(cancel=cancel):
                tail = [""] if isinstance(cancel, str) and cancel != "/quit" else []
                self.interact("OPEN", "4", "1", "1", "CHECKED", "y", cancel, *tail,
                              code=130 if isinstance(cancel, KeyboardInterrupt) else 0)
                self.assertEqual(before, self.snapshot())
        self.interact("OPEN", "4", "1", *REVIEW[:-1], "", "")
        self.assertEqual(before, self.snapshot())

    def test_declined_identity_and_other_person_cannot_draft_or_approve(self):
        self.stage()
        self.interact("OPEN", "3", "1", *PATIENT[:-1], "", "", "")
        self.assertEqual(self.snapshot()["documents"][0]["pages"][0]["identity_reviews"], [])
        self.interact("OPEN", "3", "1", *PATIENT, *DRAFT, "5", "1", *REVIEW, "", "")
        for option, decision in [("2", "hold"), ("3", "other_person")]:
            output = self.interact("OPEN", "3", "1", "3", option, "Operator", "Different subject",
                                   decision, "4", "", "4", "1", "1", "5", "")
            self.assertIn("Approval blocked", output)
            self.assertIn("0 currently approved", output)
            self.assertNotIn("mg/L", output)
            state = self.snapshot()
            page = state["documents"][0]["pages"][0]
            self.assertEqual(page["identity_reviews"][-1]["decision"], decision)
            self.assertFalse(bp.current_approved(self.profile, state, state["assertions"][0]))

    def test_correct_reading_then_reanchor_and_reconfirm(self):
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", *DRAFT, "5", "1", *REVIEW, "", "")
        correction = self.folder / "correction.txt"
        correction.write_text(TEXT.replace("42", "43"), encoding="utf-8", newline="")
        out = self.interact("OPEN", "3", "1", "2", correction, "SAVE", *PATIENT,
                            "5", "1", "1", "", "5", "")
        self.assertIn("outdated reading", out)
        self.assertIn("0 currently approved", out)
        self.interact("OPEN", "4", "1", "3", *DRAFT[1:], "")
        state = self.snapshot()
        first, latest = state["assertions"][0]["revisions"]
        self.assertNotEqual(first["content"]["reading_id"], latest["content"]["reading_id"])
        self.assertEqual(first["content"]["raw_value"], "42")
        self.assertEqual(latest["content"]["raw_value"], "43")
        self.assertIsNone(latest["review"])
        out = self.interact("OPEN", "4", "1", *REVIEW, "5", "")
        self.assertIn("1 currently approved of 1", out)
        self.assertIn("2 approved revisions including history", out)

    def test_correct_single_field_before_saving_and_cancel_invalid_draft(self):
        self.stage(patient=True)
        script = ["OPEN", "3", "1", "4", "4", "y", "Marker", "observation", "reported",
                  "y", "n", "41", "mg/L", "<", "n", "n", ""]
        self.interact(*script, "", "", "")
        self.assertEqual(self.snapshot()["assertions"], [])
        out = self.interact(*script, "5", "42", "EDIT", "2", "sample marker", "SAVE", "", "")
        self.assertIn("Draft validation stopped", out)
        entries = self.snapshot()["assertions"]
        self.assertEqual(len(entries), 1)
        version = entries[0]["revisions"][0]
        self.assertIsNone(version["review"])
        self.assertEqual(version["content"]["concept"], "sample marker")
        self.assertEqual(version["content"]["raw_value"], "42")
        self.assertEqual(version["content"]["raw_unit"], "mg/L")

    def test_revise_preview_warns_about_removed_fields_without_saving(self):
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", *DRAFT, "5", "1", *REVIEW, "", "")
        before = self.snapshot()
        output = self.interact("OPEN", "4", "1", "3", "4", "y", "Marker", "observation", "reported",
                               "n", "n", "n", "", "", "")
        self.assertIn("Omitted from the previous version | date, date_role, operator, raw_unit, raw_value", output)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(bp.current_approved(self.profile, before, before["assertions"][0]))

    def test_concurrent_revision_aborts_and_no_transaction_during_input(self):
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", *DRAFT, "", "")

        def concurrent(prompt):
            self.assertIn("APPROVE", prompt)
            connection = sqlite3.connect(self.profile.database, timeout=0)
            try:
                connection.execute("BEGIN EXCLUSIVE")
                connection.rollback()
            finally:
                connection.close()
            with self.profile.state(write=True) as state:
                doc = state["documents"][0]
                bp.set_reading(self.profile, doc, doc["pages"][0], TEXT + "Changed\n")
            return "APPROVE"

        out = self.interact("OPEN", "4", "1", *REVIEW[:-1], concurrent, "")
        self.assertIn("Profile changed during review", out)
        self.assertIsNone(self.snapshot()["assertions"][0]["revisions"][0]["review"])

    def test_tampered_original_at_final_confirmation_cannot_be_approved(self):
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", *DRAFT, "", "")
        before = self.snapshot()
        path = self.profile.original(before["documents"][0]["sha256"])

        def alter(prompt):
            self.assertIn("APPROVE", prompt)
            path.write_bytes(b"Changed fictional source bytes")
            return "APPROVE"

        out = self.interact("OPEN", "4", "1", *REVIEW[:-1], alter, "")
        self.assertIn("SHA-256", out)
        self.assertEqual(before, self.snapshot())
        self.interact("OPEN", "4", "1", "2", "Operator", "HOLD", "")
        review = self.snapshot()["assertions"][0]["revisions"][0]["review"]
        self.assertEqual(review["decision"], "hold")

    def test_duplicate_cannot_be_attributed_without_distinctness(self):
        self.stage()
        self.file.write_text("Different fictional document", encoding="utf-8")
        self.interact("OPEN", "1", self.file, "", "STAGE", "3", "2", "3", "1", "", "", "")
        self.assertFalse(bp.identity_current(self.snapshot()["documents"][1]["pages"][0]))
        self.interact("OPEN", "3", "2", "3", "1", "DISTINCT", "Operator",
                      "Different fictional event", "PATIENT", "", "")
        self.assertTrue(bp.identity_current(self.snapshot()["documents"][1]["pages"][0]))

    def test_file_and_folder_require_unchanged_preview(self):
        def alter(prompt):
            self.assertIn("STAGE", prompt)
            self.file.write_bytes(b"changed fictional document")
            return "STAGE"

        self.interact("OPEN", "1", self.file, "", alter, "")
        self.assertEqual(self.snapshot()["documents"], [])
        folder = self.folder / "pending"
        folder.mkdir()
        self.file = folder / "1.txt"
        for i in range(11):
            (folder / f"{i}.txt").write_text(f"Fictional example {i}")
        self.interact("OPEN", "2", folder, "/back", "")
        self.interact("OPEN", "2", folder, "n", alter, "")
        self.assertEqual(self.snapshot()["documents"], [])
        out = self.interact("OPEN", "2", folder, "n", "STAGE", "3", "n", "11", "1", "", "")
        self.assertIn("11-11 of 11", out)
        self.assertIn("Fictional example 9", out)
        self.assertEqual(len(self.snapshot()["documents"]), 11)
        out = self.interact("OPEN", "3", "g 11", "f 3.txt", "1", "1", "", "")
        self.assertIn("Fictional example 3", out)
        self.assertNotIn("Fictional example 9", out)

    def test_multipage_navigation_and_reading_search(self):
        text = "\n".join(["Example"] * 10 + ["Fictional: Specific Marker and context"])
        self.file.write_bytes((text + "\fOther fictional page").encode())
        self.stage()
        out = self.interact("OPEN", "3", "1", "7", "1", "8", "3", "1", "n",
                            *PATIENT[2:], "4", "g 11", "11=Specific Marker", "y", "Marker",
                            "observation", "reported", "n", "n", "n", "", "SAVE", "", "")
        self.assertIn("Other fictional page", out)
        state = self.snapshot()
        first, second = state["documents"][0]["pages"]
        self.assertTrue(bp.identity_current(first))
        self.assertFalse(bp.identity_current(second))
        content = state["assertions"][0]["revisions"][0]["content"]
        self.assertEqual(content["excerpt"], "Specific Marker")
        self.assertEqual(content["anchor"]["char_start"], text.index("Specific Marker"))

    def test_locked_or_unreadable_inventory_stays_held(self):
        source = self.folder / "fictional.pdf"
        source.write_bytes(b"fictional unreadable source")
        out = self.interact("OPEN", "1", source, "", "STAGE", "3", "1", "3", "1", "", "")
        self.assertIn("No verified page inventory", out)
        self.interact("OPEN", "3", "1", "3", "2", "Operator", "Unreadable", "HOLD", "", "")
        page = self.snapshot()["documents"][0]["pages"][0]
        self.assertFalse(bp.identity_current(page))
        self.assertEqual(page["identity_reviews"][-1]["decision"], "hold")

    def test_multipage_scan_manual_reading_does_not_confirm_identity(self):
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("Optional PDF support is absent.")
        doc = PdfWriter()
        doc.add_blank_page(width=100, height=100)
        doc.add_blank_page(width=100, height=100)
        source = self.folder / "simulated-scan.pdf"
        with source.open("wb") as stream:
            doc.write(stream)
        self.file.write_text("Fictional example of an unresolved transcription")
        out = self.interact("OPEN", "1", source, "", "STAGE", "3", "2", "2", self.file,
                            "SAVE", "4", "3", "2", "Operator", "Page needs clarification", "HOLD", "", "")
        self.assertIn("Check identity on the current reading before drafting", out)
        state = self.snapshot()
        one, two = state["documents"][0]["pages"]
        self.assertEqual(one["readings"], [])
        self.assertEqual(two["readings"][0]["origin"], "operator_supplied")
        self.assertEqual(two["identity_reviews"][0]["decision"], "hold")
        self.assertFalse(state["assertions"])

    def test_all_optional_fields_and_normalization_need_individual_confirmation(self):
        self.file.write_bytes(
            b"Sample: 10 April 2026\n2026-04-10 08:15\nFICT-1234\n"
            b"Marker: <42 mg/L serum reference 10-50 assay A left site X test Y\nReport: 2026-04-12")
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", "4", "4", "y", "Marker", "observation", "reported",
                      "y", "42", "mg/L", "<", "y", "1", "y", "10 April 2026", "2026-04-10", "2",
                      "y", "site X", "left", "test Y", "serum", "assay A", "10-50", "FICT-1234",
                      "2026-04-10 08:15", "0.8", "y", "5=2026-04-12", "y", "Fictional note", "SAVE", "", "")
        before = self.snapshot()
        version = before["assertions"][0]["revisions"][0]
        fields = bp.review_fields(version)
        self.assertEqual(len(fields), 22)
        self.assertEqual(fields["normalized_date"], "2026-04-10")
        self.assertEqual(fields["date"], "10 April 2026")
        self.assertEqual(fields["report_day"], "2026-04-12")
        self.assertEqual([d["role"] for d in version["content"]["dates"]], ["specimen", "report"])
        confirmations = ["yes"] * len(fields)
        out = self.interact("OPEN", "4", "1", "1", "CHECKED", *confirmations[:-1], "no", "")
        self.assertIn("Confirm report day (row 5, character 9)", out)
        for field in fields:
            self.assertIn("Confirm " + field.replace("_", " "), out)
        self.assertEqual(before, self.snapshot())
        self.interact("OPEN", "4", "1", "1", "CHECKED", *confirmations, "Operator", "APPROVE", "")
        review = self.snapshot()["assertions"][0]["revisions"][0]["review"]
        self.assertEqual(set(review["fields"]), set(fields))

    def test_reading_navigation_controls_and_anchoring(self):
        text = "abc\r\ndef\r\n" + "x" * 100 + "\n" + "password fake\n"
        rows = guided.reading_rows(text)
        self.assertEqual(guided.select_span(text, rows, "1-2"), ("abc\r\ndef", 0))
        self.assertEqual(guided.select_span(text, rows, "2:2-3"), ("ef", 6))
        self.assertEqual(guided.select_span(text, rows, "3-4"), ("x" * 100, 10))
        for bad in ("0", "2-1", "1:2-5", "5", "9" * 5000):
            with self.assertRaises(bp.BuilderError):
                guided.select_span(text, rows, bad)
        self.file.write_bytes((text + "other\n" * 10 + "end\x1b[31m").encode())
        self.stage()
        out = self.interact("OPEN", "3", "1", "1", "n", "", "")
        self.assertIn("Rows 11-", out)
        self.assertNotIn("password fake", out)
        self.assertNotIn("\x1b", out)
        self.assertIn(r"\x1b", out)

    def test_manual_date_ambiguity_remains_unplaced_and_historical(self):
        self.file.write_bytes(b"Historical comparison from last winter: possible finding")
        self.stage(patient=True)
        self.interact("OPEN", "3", "1", "4", "1", "y", "example", "assessment", "suspected",
                      "n", "y", "1", "y", "last winter", "", "6", "n", "Unplaced", "SAVE", "", "")
        content = self.snapshot()["assertions"][0]["revisions"][0]["content"]
        self.assertEqual(content["dates"][0]["role"], "historical")
        self.assertIsNone(content["dates"][0]["start_date"])
        self.assertIsNone(content["raw_value"])
        self.assertIsNone(content["raw_unit"])


if __name__ == "__main__":
    unittest.main()
