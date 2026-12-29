"""Fictional records only. The real round trip runs if local GnuPG is available."""
from contextlib import redirect_stderr, redirect_stdout
import getpass
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from medrag import protected_backup as pb
from medrag.builder import _demo
from medrag.builder_profile import Profile


class ProtectedBackupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="mmb-fictional-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir(mode=0o700)
        self.profile = self.root / "profile"
        _demo(self.profile)
        self.archive = self.root / "new copy.gpg"
        self.restored = self.root / "restored"
        self.secret = secrets.token_urlsafe(32).encode()

    def invoke(self, command, success=True, secret=None):
        arguments = {
            "create": [self.profile, self.archive],
            "verify": [self.archive],
            "restore": [self.archive, self.restored],
        }[command]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(pb, "_prompt", return_value=secret or self.secret), \
                redirect_stdout(out), redirect_stderr(err):
            code = pb.main([command, *map(str, arguments), "--scratch", str(self.scratch)])
        self.assertEqual(code, 0 if success else 1, err.getvalue())
        self.assertFalse(self.secret.decode() in out.getvalue() + err.getvalue())
        self.assertEqual(list(self.scratch.iterdir()), [])
        if success:
            info = json.loads(out.getvalue())
            self.assertTrue(info["verified"])
            self.assertEqual(info["originals"], 2)
            self.assertEqual(info["restored"], command == "restore")
        else:
            self.assertFalse(out.getvalue())

    @unittest.skipUnless(shutil.which("gpg.exe" if os.name == "nt" else "gpg")
                         and shutil.which("gpgconf.exe" if os.name == "nt" else "gpgconf"),
                         "GnuPG suite unavailable")
    def test_local_gnupg(self):
        self.invoke("create")
        self.invoke("verify")
        self.invoke("restore", False, secrets.token_urlsafe(32).encode())
        self.assertFalse(self.restored.exists())
        self.invoke("restore")
        self.archive.write_bytes(self.archive.read_bytes()[:40])
        self.invoke("verify", False)

    def simulate(self, *, mismatch=False, integrity=True):
        # Exercise the true ZIP, file publication and profile restore routines.
        # No fake cryptography. Keep the ZIP only in memory between simulated calls.
        self.stopped = []

        def run(cmd, *, input=None, stdin=None, stdout, stderr, cwd):
            if "--kill" in cmd:
                self.assertEqual(Path(cmd[0]).stem, "gpgconf")
                self.assertEqual(cmd[1:], ["--homedir", str(cwd), "--kill", "gpg-agent"])
                self.assertEqual(Path(cwd).parent, self.scratch)
                self.assertEqual(stdin, subprocess.DEVNULL)
                self.stopped.append(cwd)
                return subprocess.CompletedProcess(cmd, 0)
            self.assertEqual(Path(cmd[0]).stem, "gpg")
            self.assertEqual(cmd[1:4], ["--no-options", "--homedir", str(cwd)])
            self.assertTrue(self.secret not in repr(cmd).encode())
            self.assertTrue(input == self.secret + b"\n")
            self.assertIn("--no-symkey-cache", cmd)
            self.assertEqual(Path(cwd).parent, self.scratch)
            self.assertEqual(stderr, subprocess.DEVNULL)
            output = Path(cmd[cmd.index("--output") + 1])
            if "--symmetric" in cmd:
                self.data = Path(cmd[-1]).read_bytes()
                output.write_bytes(b"fictional placeholder")
            else:
                output.write_bytes(self.data + (b"alteration" if mismatch else b""))
            status = b"[GNUPG:] DECRYPTION_OKAY\n"
            if integrity:
                status += b"[GNUPG:] GOODMDC\n"
            return subprocess.CompletedProcess(cmd, 0, status)

        self.enterContext(patch.object(pb, "_tool_path", side_effect=lambda exe,p: str(p)))
        self.enterContext(patch.object(pb.shutil, "which", side_effect=lambda name: name))
        self.enterContext(patch.object(pb.subprocess, "run", side_effect=run))

    def test_round_trip_with_simulated_gpg(self):
        self.simulate()
        self.invoke("create")
        self.invoke("verify")
        self.invoke("restore")
        with Profile(self.profile).state() as original, Profile(self.restored).state() as copy:
            self.assertEqual(original, copy)
            for doc in copy["documents"]:
                Profile(self.restored).check_original(doc["sha256"])
        self.assertEqual(self.archive.read_bytes(), b"fictional placeholder")
        self.assertEqual(len(set(self.stopped)), 3)
        self.data = b"not a backup"
        self.invoke("verify", False)

    def test_refuses_existing_files_and_even_empty_restore_directory(self):
        self.archive.write_bytes(b"existing")
        self.restored.mkdir()
        with patch.object(pb.shutil, "which", side_effect=AssertionError) as lookup:
            self.invoke("create", False)
            self.invoke("restore", False)
            lookup.assert_not_called()
        self.assertEqual(self.archive.read_bytes(), b"existing")
        self.assertFalse(list(self.restored.iterdir()))

    def test_file_created_during_publish_is_preserved(self):
        source = self.root / "sealed"
        source.write_bytes(b"staged ciphertext")
        self.archive.write_bytes(b"earlier backup")
        with self.assertRaises(FileExistsError):
            pb._publish(source, self.archive)
        self.assertEqual(self.archive.read_bytes(), b"earlier backup")
        self.assertFalse(list(self.root.glob(".mmb-sealed-*")))

    def test_missing_gpg_stops_before_prompt(self):
        with patch.object(pb.shutil, "which", return_value=None), \
                patch.object(pb.getpass, "getpass") as prompt, \
                redirect_stderr(io.StringIO()) as err:
            code = pb.main(["create", str(self.profile), str(self.archive),
                            "--scratch", str(self.scratch)])
            self.assertEqual(code, 1)
            self.assertIn("GnuPG installation", err.getvalue())
            prompt.assert_not_called()
        self.assertFalse(self.archive.exists())

    def test_mismatch_does_not_publish(self):
        self.simulate(mismatch=True)
        self.invoke("create", False)
        self.assertFalse(self.archive.exists())
        self.assertEqual(len(self.stopped), 1)

    def test_missing_integrity_status_does_not_publish(self):
        self.simulate(integrity=False)
        self.invoke("create", False)
        self.assertFalse(self.archive.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX modes")
    def test_scratch_permissions(self):
        self.scratch.chmod(0o755)
        with patch.object(pb.shutil, "which") as lookup:
            self.invoke("create", False)
            lookup.assert_not_called()

    def test_hidden_input_only(self):
        with patch.object(pb.sys.stdin, "isatty", return_value=False), \
                patch.object(getpass, "getpass") as prompt:
            with self.assertRaises(pb.BackupError):
                pb._prompt(True)
            prompt.assert_not_called()
        with patch.object(pb.sys.stdin, "isatty", return_value=True), \
                patch.object(pb.sys.stderr, "isatty", return_value=True), \
                patch.object(getpass, "getpass", side_effect=[self.secret.decode(), "different"]):
            with self.assertRaises(pb.BackupError):
                pb._prompt(True)
