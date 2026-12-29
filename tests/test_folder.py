import unittest
import tempfile
from pathlib import Path
from medrag.builder_profile import Profile, BuilderError
from medrag.folder import stage_folder
from medrag.review_board import board


class FolderTests(unittest.TestCase):
    def test_preview_change_profile_alias_and_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            incoming=root/"incoming"
            incoming.mkdir()
            for name in ("a.txt","B.txt"):
                (incoming/name).write_text("FICTIONAL • <script>ignored</script>", encoding="utf-8")
            (incoming/"n.doc").write_bytes(b"unsupported")
            p=Profile.create(root/"one","Fictional one")
            q=Profile.create(root/"two","Fictional two")
            preview=stage_folder(p,incoming,None)
            with self.assertRaises(BuilderError):
                stage_folder(q,incoming,preview["preview"])
            (incoming/"late.txt").write_text("another fictional excerpt")
            with self.assertRaises(BuilderError):
                stage_folder(p,incoming,preview["preview"])
            with p.state() as state:self.assertEqual(state["documents"],[])
            key=stage_folder(p,incoming,None)["preview"]
            result=stage_folder(p,incoming,key)
            self.assertEqual([x["state"] for x in result["files"]],["previewed","exact_copy","previewed","unsupported"])
            retry=stage_folder(p,incoming,key)
            self.assertEqual(sum(r["state"]=="exact_copy" for r in retry["files"]),3)
            with p.state() as state:
                self.assertEqual(len(state["documents"]),2)
                self.assertEqual(state["documents"][0]["aliases"],["B.txt"])
                snapshot=board(p,state)
                self.assertEqual(snapshot["approved"],0)
                text=Path(snapshot["private_review_file"]).read_text(encoding="utf-8")
                self.assertIn("&lt;script&gt;",text)
                self.assertNotIn("<script>",text)
            stage_folder(q,incoming,stage_folder(q,incoming,None)["preview"])
            with q.state() as second:
                self.assertNotEqual(second["documents"][0]["document_id"],state["documents"][0]["document_id"])
