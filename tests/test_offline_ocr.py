"""Synthetic OCR workflow, resource bounds and real optional-tool checks."""

import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from medrag import offline_ocr as ocr
from medrag.builder_profile import (
    ACTIVE_POLICY, BuilderError, Profile, add_document, current_approved,
    identity_decision, make_draft, packed, review_assertion, review_fields, write_json,
)
from medrag.builder_release import release_payload


HAVE_PILLOW = importlib.util.find_spec("PIL") is not None
HAVE_PDF = importlib.util.find_spec("pypdf") is not None


def image_bytes(text: str, *, format: str = "PNG") -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("RGB", (1000, 300), "white")
    font = ImageFont.load_default(size=52)
    ImageDraw.Draw(image).multiline_text((35, 25), text, fill="black", font=font, spacing=20)
    output = io.BytesIO()
    image.save(output, format=format)
    return output.getvalue()


class OfflineOCRTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mmb-ocr-synthetic-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.profile = Profile.create(self.root / "profile", "Fictional OCR test", fictional=True)

    def stage(self, name, data):
        with self.profile.state(write=True) as state:
            doc, _ = add_document(self.profile, state, name, data)
            return doc

    def state_snapshot(self):
        with self.profile.state() as state:
            return packed(state)

    def transcript(self, text, name="transcript.txt"):
        path = self.root / name
        path.write_bytes(text.encode("utf-8"))
        return path

    def test_doctor_without_executables_and_no_state_change(self):
        before = self.state_snapshot()
        with patch.object(ocr, "_executable", return_value=None), patch.object(ocr, "_invoke") as invoke:
            result = ocr.doctor(self.profile.root)
        self.assertTrue(result["local_only"])
        self.assertFalse(result["image_ocr_ready"])
        self.assertFalse(result["pdf_ocr_ready"])
        self.assertTrue(result["supplied_transcript_ready"])
        invoke.assert_not_called()
        self.assertEqual(self.state_snapshot(), before)
        self.assertFalse((self.profile.root / ocr.CANDIDATES).exists())

    @unittest.skipUnless(HAVE_PILLOW, "Requires optional Pillow")
    def test_preview_is_provisional_and_first_acceptance_has_no_approved_fields(self):
        data = image_bytes("FICTIONAL SAMPLE")
        doc = self.stage("fictional.png", data)
        source = doc["pages"][0]["source_id"]
        before = self.state_snapshot()
        with patch.object(ocr, "_recognize", return_value=("FICTIONAL SAMPLE", {"crop_pixels": None})) as recognize:
            first = ocr.preview(self.profile, source)
            second = ocr.preview(self.profile, source)
        recognize.assert_called_with(data, format="png", page=1, language="eng", psm=3, rotate=0, crop=None)
        self.assertEqual(first, second)
        self.assertEqual(before, self.state_snapshot())
        self.assertNotIn("text", first)
        artifact = Path(first["candidate_file"])
        self.assertEqual(artifact.parent, self.profile.root / ocr.CANDIDATES)
        self.assertEqual(list(artifact.parent.iterdir()), [artifact])
        self.assertEqual(json.loads(artifact.read_bytes())["text"], "FICTIONAL SAMPLE")
        self.assertEqual(self.profile.check_original(doc["sha256"]), data)
        with self.assertRaises(BuilderError):
            ocr.accept(self.profile, first["candidate"], reviewer="Operator", confirm_original=False)
        self.assertEqual(before, self.state_snapshot())
        accepted = ocr.accept(self.profile, first["candidate"], reviewer="Operator", confirm_original=True)
        self.assertEqual(accepted["status"], "accepted_operator_reading")
        with self.profile.state() as state:
            staged_page = state["documents"][0]["pages"][0]
            reading, = staged_page["readings"]
            self.assertEqual(reading["origin"], "operator_supplied")
            self.assertEqual(reading["ocr_review"]["candidate_sha256"], first["candidate"])
            self.assertEqual(reading["ocr_review"]["reviewer"], "Operator")
            self.assertEqual(staged_page["identity_reviews"], [])
            self.assertEqual(state["assertions"], [])
            self.assertEqual(release_payload(self.profile, state)[1]["approvals"], [])
        after = self.state_snapshot()
        replay = ocr.accept(self.profile, first["candidate"], reviewer="Operator", confirm_original=True)
        self.assertEqual(replay["status"], "already_accepted")
        self.assertEqual(after, self.state_snapshot())

    def approved_text_page(self):
        doc = self.stage("fictional.txt", b"Fictional Person\nMarker 42 units")
        with self.profile.state(write=True) as state:
            doc = state["documents"][0]
            page = doc["pages"][0]
            identity_decision(self.profile, doc, page, decision="patient", reviewer="Operator",
                              basis="Fictional name on page", checked_original=True)
            entry = make_draft(state, doc, page, concept="marker", kind="observation", status="reported",
                               excerpt="Marker 42 units", raw_value="42", raw_unit="units")
            review_assertion(self.profile, state, entry, decision="approve", reviewer="Operator",
                             confirmed=set(review_fields(entry["revisions"][-1])), checked_original=True)
        with self.profile.state() as state:
            _, policy = release_payload(self.profile, state)
            write_json(self.profile.root / ACTIVE_POLICY, policy)
        return doc["pages"][0]["source_id"]

    def test_conflict_guard_and_explicit_reviewed_revision_revoke_prior_approval(self):
        source = self.approved_text_page()
        before = self.state_snapshot()
        policy_before = (self.profile.root / ACTIVE_POLICY).read_bytes()
        path = self.transcript("Fictional Person\nMarker 42 units\nCorrected transcription")
        candidate = ocr.supply(self.profile, source, page=None, path=path)
        self.assertEqual(before, self.state_snapshot())
        self.assertEqual(policy_before, (self.profile.root / ACTIVE_POLICY).read_bytes())
        with self.assertRaisesRegex(BuilderError, "replace-existing"):
            ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True)
        self.assertEqual(before, self.state_snapshot())
        self.assertEqual(policy_before, (self.profile.root / ACTIVE_POLICY).read_bytes())
        result = ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True,
                            replace_existing=True)
        self.assertTrue(result["revised_existing_reading"])
        with self.profile.state() as state:
            page = state["documents"][0]["pages"][0]
            self.assertEqual(len(page["readings"]), 2)
            self.assertEqual(page["readings"][0]["text"], "Fictional Person\nMarker 42 units")
            self.assertEqual(len(page["identity_reviews"]), 1)
            self.assertFalse(current_approved(self.profile, state, state["assertions"][0]))
            self.assertEqual(state["assertions"][0]["revisions"][0]["review"]["decision"], "approve")
        self.assertEqual(json.loads((self.profile.root / ACTIVE_POLICY).read_bytes())["approvals"], [])

    def test_identical_supply_is_noop_even_with_current_approval(self):
        source = self.approved_text_page()
        path = self.transcript("Fictional Person\nMarker 42 units")
        candidate = ocr.supply(self.profile, source, page=None, path=path)
        before = self.state_snapshot()
        policy_before = (self.profile.root / ACTIVE_POLICY).read_bytes()
        result = ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True)
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(before, self.state_snapshot())
        self.assertEqual(policy_before, (self.profile.root / ACTIVE_POLICY).read_bytes())

    def test_changed_review_state_rejects_stale_candidate(self):
        source = self.approved_text_page()
        candidate = ocr.supply(self.profile, source, page=None, path=self.transcript("Revised fictional text"))
        with self.profile.state(write=True) as state:
            entry = state["assertions"][0]
            review_assertion(self.profile, state, entry, decision="hold", reviewer="Second operator",
                             confirmed=set(), checked_original=False)
        before = self.state_snapshot()
        with self.assertRaisesRegex(BuilderError, "review state changed"):
            ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True,
                       replace_existing=True)
        self.assertEqual(before, self.state_snapshot())

    def test_cross_profile_and_tampered_candidate_rejected(self):
        doc = self.stage("sample.txt", b"Original fictional text")
        candidate = ocr.supply(self.profile, doc["document_id"], page=None,
                               path=self.transcript("Fictional correction"))
        other = Profile.create(self.root / "other-profile", "Another fictional profile", fictional=True)
        directory = other.root / ocr.CANDIDATES
        directory.mkdir()
        artifact = Path(candidate["candidate_file"])
        (directory / artifact.name).write_bytes(artifact.read_bytes())
        with self.assertRaisesRegex(BuilderError, "different profile"):
            ocr.accept(other, candidate["candidate"], reviewer="Operator", confirm_original=True)
        value = json.loads(artifact.read_bytes())
        value["text"] = "Tampered fictional text"
        artifact.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(BuilderError, "digest"):
            ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True)

    def test_original_integrity_and_input_bounds(self):
        doc = self.stage("sample.txt", b"Original fictional text")
        source = doc["document_id"]
        with self.assertRaises(BuilderError):
            ocr.supply(self.profile, source, page=0, path=self.transcript("Fictional correction"))
        with self.assertRaises(BuilderError):
            ocr.supply(self.profile, source, page=None, path=self.transcript("x" * (ocr.MAX_READING + 1)))
        with self.assertRaises(BuilderError):
            ocr.preview(self.profile, source, language="eng;command")
        candidate = ocr.supply(self.profile, source, page=None, path=self.transcript("Fictional correction"))
        self.profile.original(doc["sha256"]).write_bytes(b"Changed synthetic original")
        with self.assertRaisesRegex(BuilderError, "SHA-256"):
            ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True)

    @unittest.skipUnless(HAVE_PILLOW, "Requires optional Pillow")
    def test_crop_candidate_requires_full_reviewed_transcript(self):
        doc = self.stage("fictional.png", image_bytes("FICTIONAL SAMPLE"))
        with patch.object(ocr, "_recognize", return_value=("PARTIAL", {"crop_pixels": [0, 0, 10, 10]})):
            candidate = ocr.preview(self.profile, doc["document_id"], crop=(0, 0, 10, 10))
        with self.assertRaisesRegex(BuilderError, "complete"):
            ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True)
        ocr.accept(self.profile, candidate["candidate"], reviewer="Operator", confirm_original=True,
                   path=self.transcript("Complete fictional page transcript"))
        with self.profile.state() as state:
            reading, = state["documents"][0]["pages"][0]["readings"]
            self.assertTrue(reading["ocr_review"]["corrected"])
            self.assertEqual(reading["text"], "Complete fictional page transcript")

    @unittest.skipUnless(HAVE_PILLOW, "Requires optional Pillow")
    def test_raster_applies_exif_rotation_crop_and_alpha(self):
        from PIL import Image
        original = Image.new("RGB", (40, 20), "red")
        exif = original.getexif()
        exif[274] = 6  # Camera orientation rotates clockwise, producing a 20 x 40 image.
        output = io.BytesIO()
        original.save(output, format="JPEG", exif=exif)
        raster, details = ocr._raster_for_ocr(output.getvalue(), expected_format="JPEG", rotate=90,
                                               crop=(2, 3, 12, 11))
        self.assertEqual(details["oriented_size"], [40, 20])
        self.assertEqual(details["ocr_size"], [10, 8])
        with Image.open(io.BytesIO(raster)) as prepared:
            self.assertEqual(prepared.size, (10, 8))
            self.assertEqual(len(prepared.getexif()), 0)
        with self.assertRaises(BuilderError):
            ocr._raster_for_ocr(output.getvalue(), expected_format="JPEG", rotate=0, crop=(0, 0, 21, 20))
        transparent = io.BytesIO()
        Image.new("RGBA", (12, 10), (0, 0, 0, 0)).save(transparent, format="PNG")
        raster, _ = ocr._raster_for_ocr(transparent.getvalue(), expected_format="PNG", rotate=0, crop=None)
        with Image.open(io.BytesIO(raster)) as prepared:
            self.assertEqual(prepared.getpixel((0, 0)), (255, 255, 255))
        with self.assertRaises(BuilderError):
            ocr._raster_for_ocr(b"not an image", expected_format="PNG", rotate=0, crop=None)

    def test_child_output_and_time_limits(self):
        executable = Path(sys.executable).resolve()
        with self.assertRaisesRegex(BuilderError, "output limit"):
            ocr._invoke(executable, ["-B", "-c", "import sys; sys.stdout.write('X' * 100000)"], b"",
                        timeout=5, max_output=32)
        with self.assertRaisesRegex(BuilderError, "time limit"):
            ocr._invoke(executable, ["-B", "-c", "import time; time.sleep(10)"], b"", timeout=1, max_output=32)

    @unittest.skipUnless(HAVE_PILLOW and HAVE_PDF, "Requires optional Pillow and pypdf")
    def test_real_pdf_raster_selected_page_when_poppler_available(self):
        if not ocr._executable("pdftoppm"):
            self.skipTest("Optional pdftoppm unavailable")
        from PIL import Image
        first = Image.new("RGB", (300, 150), "white")
        second = Image.new("RGB", (100, 200), "white")
        buffer = io.BytesIO()
        first.save(buffer, format="PDF", save_all=True, append_images=[second])
        raster = ocr._pdf_raster(buffer.getvalue(), 2)
        with Image.open(io.BytesIO(raster)) as rendered:
            self.assertEqual(rendered.size, (1500, 3000))

    @unittest.skipUnless(HAVE_PILLOW, "Requires optional Pillow")
    def test_real_tesseract_jpeg_png_and_selected_pdf_page_when_available(self):
        ready = ocr.doctor()
        if "eng" not in ready["tesseract_languages"]:
            self.skipTest("Local Tesseract English language pack unavailable")
        from PIL import Image
        for name, image_format in (("fictional.png", "PNG"), ("fictional.jpg", "JPEG")):
            with self.subTest(name=name):
                doc = self.stage(name, image_bytes("FICTIONAL SAMPLE\nMARKER 42 UNITS", format=image_format))
                result = ocr.preview(self.profile, doc["document_id"], psm=6)
                candidate = json.loads(Path(result["candidate_file"]).read_bytes())
                self.assertIn("MARKER 42 UNITS", " ".join(candidate["text"].upper().split()))
        if not ready["pdf_ocr_ready"]:
            return
        with Image.open(io.BytesIO(image_bytes("FICTIONAL FIRST PAGE"))) as first:
            with Image.open(io.BytesIO(image_bytes("FICTIONAL SECOND PAGE"))) as second:
                buffer = io.BytesIO()
                first.save(buffer, format="PDF", save_all=True, append_images=[second])
        doc = self.stage("fictional.pdf", buffer.getvalue())
        result = ocr.preview(self.profile, doc["document_id"], page=2, psm=6)
        candidate = json.loads(Path(result["candidate_file"]).read_bytes())
        text = " ".join(candidate["text"].upper().split())
        self.assertIn("SECOND PAGE", text)
        self.assertNotIn("FIRST PAGE", text)
        self.assertEqual(candidate["binding"]["page"], 2)


if __name__ == "__main__":
    unittest.main()
