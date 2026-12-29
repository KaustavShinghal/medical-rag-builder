"""Regressions for local review decisions, duplicate holds and publication."""
from pathlib import Path
import tempfile
import unittest
from medrag.builder import _demo, _doctor
from medrag.builder_profile import (
    Profile, add_document, identity_decision, identity_current, BuilderError, set_reading,
    make_draft, review_assertion, review_fields, write_json, ACTIVE_POLICY,
)
from medrag.builder_release import release_payload


class Decisions(unittest.TestCase):
    def test_late_key_and_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"profile"
            p=Profile.create(root,"Demo")
            with p.state(write=True) as s:
                x,_=add_document(p,s,"first.txt",b"Fictional A")
                doc,dup=add_document(p,s,"alias.txt",b"Fictional A", report_key="Example/123")
                self.assertTrue(dup)
                self.assertIsNone(doc["report_key"])
                self.assertEqual(doc["added_report_key"],"Example/123")
                y,_=add_document(p,s,"alias.txt",b"Fictional B")
                z,_=add_document(p,s,"third.txt",b"Fictional C",report_key="Example/123")
                for hit in (y,z):
                    self.assertIn(x["document_id"],hit["possible_duplicates"])
                    with self.assertRaises(BuilderError):
                        identity_decision(p,hit,hit["pages"][0],decision="patient",basis="Demo",reviewer="Example",checked_original=True)
                with self.assertRaises(BuilderError):
                    add_document(p,s,"first.txt",b"Fictional A",report_key="Example/992")

    def test_revoke_if_reimport_reveals_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Profile.create(Path(tmp)/"t","Test")
            with p.state(write=True) as s:
                a,_=add_document(p,s,"one.txt",b"Fictional A",report_key="Example/123")
                b,_=add_document(p,s,"two.txt",b"Fictional B")
                page=b["pages"][0]
                identity_decision(p,b,page,decision="patient",basis="Demo",reviewer="Example",checked_original=True)
                self.assertTrue(identity_current(page))
                add_document(p,s,"two.txt",b"Fictional B",report_key="Example/123")
                self.assertFalse(identity_current(page))

    def test_unapproved_correction_is_not_in_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"demo"
            _demo(root)
            p=Profile(root)
            with p.state() as s:
                _,policy=release_payload(p,s)
                write_json(root/ACTIVE_POLICY,policy)
            self.assertEqual(_doctor(root)["local_policy_status"],"current")
            with p.state(write=True) as s:
                doc=s["documents"][0]
                set_reading(p,doc,doc["pages"][0],"FICTIONAL NEW READING ONLY")
            with p.state() as s:
                m,grants=release_payload(p,s)
                self.assertEqual(grants["approvals"],[])
                self.assertNotIn("FICTIONAL NEW READING ONLY",str(m))
                self.assertEqual(len(m["sources"][0]["readings"]),1)
            self.assertEqual(_doctor(root)["local_policy_status"],"stale")

    def test_check_every_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Profile.create(Path(tmp)/"test","Fictional")
            with p.state(write=True) as s:
                doc,_=add_document(p,s,"report.txt",b"Fictional A 2025-04-05 08:45 S123\nLeft marker 42.5 mg/L range 10-25")
                page=doc["pages"][0]
                identity_decision(p,doc,page,decision="patient",basis="Test",reviewer="Example",checked_original=True)
                kw=dict(concept="marker",kind="lab_result",status="reported",excerpt="Left marker 42.5 mg/L range 10-25",
                    raw_unit="mg/L",raw_date="2025-04-05",collection_time="2025-04-05 08:45",
                    accession="S123",reference_range="10-25",laterality="Left")
                with self.assertRaises(BuilderError):
                    make_draft(s,doc,page,raw_value="42",**kw)
                entry=make_draft(s,doc,page,raw_value="42.5",**kw)
                fields=set(review_fields(entry["revisions"][-1]))
                self.assertTrue({"reference_range","laterality","accession","printed_specimen_timestamp"}<=fields)
                with self.assertRaises(BuilderError):
                    review_assertion(p,s,entry,decision="approve",reviewer="Test",
                                     confirmed=fields-{"accession"},checked_original=True)
