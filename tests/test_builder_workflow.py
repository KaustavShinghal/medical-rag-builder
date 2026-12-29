"""Synthetic offline operator workflow, including correction and portable backups."""
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from medrag.builder import _demo, _query
from medrag.builder_profile import (
    ACTIVE_POLICY, RESTORE_PENDING, BuilderError, Profile, add_document, current_approved,
    identity_decision, make_draft, review_assertion, review_fields, set_reading, write_json,
)
from medrag.builder_release import backup, export_release, release_payload, restore, verify_backup


class BuilderWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="mmb-builder-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_demo_citation_and_replay(self):
        path = self.root / "demo"
        first = _demo(path)
        second = _demo(path)
        self.assertEqual(first, second)
        marker = first["marker_query"]
        self.assertEqual(marker["matching_fields_withheld"], 1)
        self.assertEqual(first["interpretation_query"]["approved_results"], [])
        self.assertEqual(first["interpretation_query"]["matching_fields_withheld"], 1)
        item, = marker["approved_results"]
        self.assertEqual(item["raw_value"], "42")
        self.assertIsNone(item["field_confidence"])
        self.assertEqual(item["dates"][0]["role"], "specimen")
        self.assertEqual(item["dates"][0]["start_date"], "2026-04-10")
        citation = item["citation"]
        self.assertEqual(citation["original_filename"], "synthetic-lab-20260410.txt")
        self.assertEqual(citation["page"], 1)
        self.assertEqual(citation["excerpt"], "Sample marker: 42 fictional units")
        source = (Path(__file__).resolve().parents[1] / "examples" /
                  citation["original_filename"]).read_text(encoding="utf-8")
        self.assertEqual(source.count(citation["excerpt"]), 1)
        start = source.index(citation["excerpt"])
        self.assertEqual(citation["anchor"], {"char_start": start, "char_end": start + len(citation["excerpt"])})
        profile = Profile(path)
        with profile.state() as state:
            self.assertEqual(len(state["documents"]), 2)
            manifest, policy = release_payload(profile, state)
            self.assertEqual(len(manifest["assertions"]), 1)
            self.assertEqual(len(policy["approvals"]), 1)
            self.assertEqual(len(manifest["sources"]), 1)
            self.assertEqual(export_release(profile, state), export_release(profile, state))

    def test_manual_correction_revisions_and_policy_revocation(self):
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            doc, _ = add_document(profile, state, "report.txt", b"Fictional person\nMarker: 7 units\n2026-01-02")
            page = doc["pages"][0]
            with self.assertRaises(BuilderError):
                make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                           excerpt="Marker: 7 units")
            identity_decision(profile, doc, page, decision="patient", reviewer="Test",
                              basis="Fictional name appears", checked_original=True)
            entry = make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                               excerpt="Marker: 7 units", raw_value="7", raw_unit="units", raw_date="2026-01-02")
            with self.assertRaises(BuilderError):
                review_assertion(profile, state, entry, decision="approve", reviewer="Test",
                                 confirmed={"concept"}, checked_original=True)
            review_assertion(profile, state, entry, decision="approve", reviewer="Test",
                             confirmed=set(review_fields(entry["revisions"][-1])), checked_original=True)
            self.assertTrue(current_approved(profile, state, entry))
        with profile.state() as state:
            _, initial_policy = release_payload(profile, state)
            write_json(profile.root / ACTIVE_POLICY, initial_policy)
        with profile.state(write=True) as state:
            doc = state["documents"][0]
            page = doc["pages"][0]
            entry = state["assertions"][0]
            set_reading(profile, doc, page, "Fictional person\nMarker: 7 units\n2026-01-02\nCorrected spacing")
            self.assertFalse(current_approved(profile, state, entry))
            self.assertEqual(_query(profile, state, "marker")["matching_fields_withheld"], 1)
            identity_decision(profile, doc, page, decision="patient", reviewer="Test",
                              basis="Fictional name rechecked on original", checked_original=True)
            self.assertFalse(current_approved(profile, state, entry))
            make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                       excerpt="Marker: 7 units", raw_value="7", raw_unit="units", raw_date="2026-01-02",
                       revise=entry["assertion_id"])
            review_assertion(profile, state, entry, decision="approve", reviewer="Test",
                             confirmed=set(review_fields(entry["revisions"][-1])), checked_original=True)
            self.assertTrue(current_approved(profile, state, entry))
        self.assertEqual(json.loads((profile.root / ACTIVE_POLICY).read_text())["approvals"], [])
        with profile.state() as state:
            manifest, policy = release_payload(profile, state)
            self.assertEqual([item["revision"] for item in manifest["assertions"]], [1, 2])
            self.assertEqual(len(manifest["sources"][0]["readings"]), 2)
            self.assertEqual(policy["approvals"][0]["revision"], 2)
        with profile.state(write=True) as state:
            entry = state["assertions"][0]
            review_assertion(profile, state, entry, decision="hold", reviewer="Test", confirmed=set(), checked_original=False)
            self.assertFalse(current_approved(profile, state, entry))
            self.assertEqual(release_payload(profile, state)[1]["approvals"], [])

    def test_exact_dedup_and_ambiguous_report_hold(self):
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            first, duplicate = add_document(profile, state, "report.txt", b"Fictional report 1", report_key="fictional/one")
            self.assertFalse(duplicate)
            same, duplicate = add_document(profile, state, "copy.txt", b"Fictional report 1")
            self.assertTrue(duplicate)
            self.assertEqual(first, same)
            other, duplicate = add_document(profile, state, "other.txt", b"Fictional report 2", report_key="fictional/one")
            self.assertFalse(duplicate)
            self.assertEqual(other["possible_duplicates"], [first["document_id"]])
            with self.assertRaises(BuilderError):
                identity_decision(profile, other, other["pages"][0], decision="patient", reviewer="Test",
                                  basis="Name appears", checked_original=True)
            identity_decision(profile, other, other["pages"][0], decision="patient", reviewer="Test",
                              basis="Original report marks distinct capture", distinct=True, checked_original=True)
            self.assertEqual(len(state["documents"]), 2)

    def test_exact_anchor_and_literal_secret_material_hold(self):
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            doc, _ = add_document(profile, state, "report.txt", b"Name: Fictional\nMarker 7\nMarker 7\nPortal login: 123")
            page = doc["pages"][0]
            identity_decision(profile, doc, page, decision="patient", reviewer="Test", basis="Name", checked_original=True)
            with self.assertRaises(BuilderError):
                make_draft(state, doc, page, concept="marker", kind="observation", status="reported", excerpt="Marker 7")
            entry = make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                               excerpt="Marker 7", start=16)
            self.assertEqual(entry["revisions"][0]["content"]["anchor"]["char_start"], 16)
            with self.assertRaises(BuilderError):
                make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                           excerpt="Marker 7", start=16, raw_value="8")
            secret = make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                                excerpt="Portal login: 123")
            with self.assertRaises(BuilderError):
                review_assertion(profile, state, secret, decision="approve", reviewer="Test",
                                 confirmed=set(review_fields(secret["revisions"][-1])), checked_original=True)

    def test_literal_date_retained_with_reviewed_normalization_or_unknown_precision(self):
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            doc, _ = add_document(profile, state, "report.txt", b"Fictional\n10 April 2026\nMarker: 7 units\nLast winter")
            page = doc["pages"][0]
            identity_decision(profile, doc, page, decision="patient", reviewer="Test",
                              basis="Fictional original name", checked_original=True)
            entry = make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                               excerpt="Marker: 7 units", raw_date="2026-04-10", date_text="10 April 2026",
                               confidence="0.8", uncertainty="Fictional operator uncertainty note")
            self.assertEqual(entry["revisions"][0]["content"]["dates"][0]["raw_date"], "10 April 2026")
            self.assertIn("normalized_date", review_fields(entry["revisions"][0]))
            self.assertIn("field_confidence", review_fields(entry["revisions"][0]))
            self.assertIn("uncertainty", review_fields(entry["revisions"][0]))
            review_assertion(profile, state, entry, decision="approve", reviewer="Test",
                             confirmed=set(review_fields(entry["revisions"][-1])), checked_original=True)
            manifest, _ = release_payload(profile, state)
            self.assertEqual(manifest["assertions"][0]["field_confidence"], "0.8")
            self.assertEqual(manifest["assertions"][0]["details"]["confidence_basis"], "operator_supplied")
            uncertain = make_draft(state, doc, page, concept="historical marker", kind="observation",
                                   status="reported", excerpt="Marker: 7 units", date_text="Last winter",
                                   date_role="historical")
            self.assertEqual(uncertain["revisions"][0]["content"]["dates"][0]["precision"], "unknown")
            self.assertIsNone(uncertain["revisions"][0]["content"]["dates"][0]["start_date"])

    def test_pdf_multipage_and_locked_source(self):
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("optional PDF preview dependency is unavailable")
        pdf = PdfWriter()
        pdf.add_blank_page(width=100, height=100)
        pdf.add_blank_page(width=100, height=100)
        plain = io.BytesIO()
        pdf.write(plain)
        pdf.encrypt("fictional-lock")
        locked = io.BytesIO()
        pdf.write(locked)
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            doc, _ = add_document(profile, state, "fictional.pdf", plain.getvalue())
            self.assertEqual([page["number"] for page in doc["pages"]], [1, 2])
            self.assertEqual(len(doc["pages"][0]["readings"]), 0)
            second = doc["pages"][1]
            set_reading(profile, doc, second, "Fictional page two")
            identity_decision(profile, doc, second, decision="patient", reviewer="Test",
                              basis="Fictional page manual review", checked_original=True)
            locked_doc, _ = add_document(profile, state, "locked.pdf", locked.getvalue())
            self.assertEqual(locked_doc["preview_state"], "locked")
            with self.assertRaises(BuilderError):
                set_reading(profile, locked_doc, locked_doc["pages"][0], "Invented reading")

    def test_image_hold_requires_manual_reading_and_identity(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional image validation dependency is unavailable")
        profile = Profile.create(self.root / "person", "Fictional person")
        with profile.state(write=True) as state:
            for name, fmt in (("one.png", "PNG"), ("two.jpg", "JPEG")):
                payload = io.BytesIO()
                Image.new("RGB", (16, 12), color="white").save(payload, format=fmt)
                doc, _ = add_document(profile, state, name, payload.getvalue())
                self.assertEqual(doc["preview_state"], "manual_image")
                page = doc["pages"][0]
                with self.assertRaises(BuilderError):
                    identity_decision(profile, doc, page, decision="patient", reviewer="Test",
                                      basis="Identity", checked_original=True)
                set_reading(profile, doc, page, "Fictional manually supplied reading")
                identity_decision(profile, doc, page, decision="patient", reviewer="Test",
                                  basis="Fictional manual review", checked_original=True)

    def test_backup_verify_restore_and_interrupted_resume(self):
        _demo(self.root / "demo")
        original = Profile(self.root / "demo")
        archive = self.root / "demo.zip"
        with original.state() as state:
            result = backup(original, state, archive)
            expected = release_payload(original, state)
        self.assertTrue(result["verified"])
        self.assertFalse(result["encrypted"])
        info, _ = verify_backup(archive)
        self.assertEqual(info["originals"], 2)
        restored_path = self.root / "restored"
        restored_path.mkdir()
        write_json(restored_path / RESTORE_PENDING, {"version": 1, "profile_state_sha256": info["profile_state_sha256"]})
        self.assertTrue(restore(archive, restored_path)["restored"])
        restored = Profile(restored_path)
        with restored.state() as state:
            self.assertEqual(release_payload(restored, state), expected)
        self.assertFalse((restored.root / ACTIVE_POLICY).exists())
        with self.assertRaises(BuilderError):
            restore(archive, restored_path)
        tampered = self.root / "tampered.zip"
        with zipfile.ZipFile(archive) as incoming, zipfile.ZipFile(tampered, "w") as outgoing:
            for name in incoming.namelist():
                value = incoming.read(name)
                outgoing.writestr(name, value + b"!" if name.startswith("originals/") else value)
        with self.assertRaises(BuilderError):
            verify_backup(tampered)


if __name__ == "__main__":
    unittest.main()
