"""Optional local GnuPG wrapping of a verified builder backup."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import warnings

from .builder_profile import Profile, _ordinary, _profile_root, checked_root
from .builder_release import MAX_BACKUP_TOTAL, backup, restore, verify_backup


class BackupError(Exception):
    """Messages safe to print without paths, GnuPG diagnostics or profile data."""


def _prompt(confirm: bool) -> bytes:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise BackupError("Run in a private interactive terminal with hidden input.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass("Backup passphrase (hidden): ")
        if not value.strip() or not value.isprintable() or len(value.encode()) > 512:
            raise BackupError("Enter a nonblank printable passphrase up to 512 UTF-8 bytes.")
        if confirm:
            if len(value) < 16:
                raise BackupError("Use a long unique random passphrase of at least 16 characters.")
            if getpass.getpass("Repeat passphrase (hidden): ") != value:
                raise BackupError("Passphrases differ. No backup created.")
    return value.encode()


def _tool_path(executable: str, path: Path) -> str:
    """Git for Windows ships an MSYS build. Native GnuPG uses Windows paths."""
    if os.name=="nt" and Path(executable).with_name("msys-2.0.dll").is_file():
        if not path.is_absolute() or len(path.drive)!=2:
            raise BackupError("MSYS GnuPG requires absolute local drive paths.")
        return "/"+path.drive[0].lower()+path.as_posix()[2:]
    return str(path)


def _gpg(executable: str, home: Path, source: Path, target: Path,
         secret: bytes, *, decrypt: bool) -> None:
    # GnuPG gets one line over a private pipe. Never forward its diagnostics.
    command = [
        executable, "--no-options", "--homedir", _tool_path(executable, home),
        "--no-symkey-cache", "--batch", "--no-tty", "--pinentry-mode", "loopback",
        "--passphrase-fd", "0", "--status-fd", "1", "--output", _tool_path(executable, target),
    ]
    if decrypt:
        command.extend(["--max-output", str(MAX_BACKUP_TOTAL + 1024**3), "--decrypt"])
    else:
        command.extend(["--compress-algo", "none", "--cipher-algo", "AES256", "--symmetric"])
    result = subprocess.run(
        [*command, "--", _tool_path(executable, source)], input=secret + b"\n",
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=home,
    )
    status = [line.split() for line in result.stdout.splitlines() if line.startswith(b"[GNUPG:] ")]
    if result.returncode:
        raise BackupError("GnuPG failed. Check installation, passphrase, archive and disk space.")
    if decrypt:
        # Require an actual integrity-checked encrypted message, including on older GnuPG.
        tags = [fields[1] for fields in status if len(fields) >= 2]
        aead = any(len(fields) >= 5 and fields[1] == b"DECRYPTION_INFO"
                   and fields[4].isdigit() and int(fields[4]) > 0 for fields in status)
        if tags.count(b"DECRYPTION_OKAY") != 1 or not (b"GOODMDC" in tags or aead):
            raise BackupError("GnuPG did not confirm successful integrity-checked decryption.")
    _ordinary(target)


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _publish(source: Path, destination: Path) -> None:
    # Copy ciphertext only. The final name is reserved atomically on its own volume.
    dst = tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".mmb-sealed-", delete=False)
    temporary = Path(dst.name)
    try:
        with dst, source.open("rb") as src:
            shutil.copyfileobj(src, dst, length=1024**2)
            dst.flush()
            os.fsync(dst.fileno())
        if _digest(temporary) != _digest(source):
            raise BackupError("Encrypted copy failed its read-back check.")
        if os.name == "nt":
            temporary.rename(destination)
        else:
            os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _executables() -> tuple[str, str]:
    # An absolute program name prevents Windows from implicitly using the current directory.
    name = "gpg.exe" if os.name == "nt" else "gpg"
    for directory in os.get_exec_path():
        if Path(directory).is_absolute():
            executable = shutil.which(str(Path(directory) / name))
            if executable:
                helper = "gpgconf.exe" if os.name == "nt" else "gpgconf"
                control = shutil.which(str(Path(directory) / helper))
                if control:
                    return executable, control
    raise BackupError("A trusted GnuPG installation with gpg and gpgconf on PATH is required.")


@contextmanager
def _private_home(scratch: Path, control: str):
    # GnuPG may start an agent even for symmetric loopback input. Never stop a
    # user's ordinary agent. Both commands use the same newly-created home.
    with tempfile.TemporaryDirectory(prefix=".mmb-private-", dir=scratch) as folder:
        home = Path(folder)
        try:
            yield home
        finally:
            stopped = subprocess.run(
                [control, "--homedir", _tool_path(control, home), "--kill", "gpg-agent"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, cwd=home,
            )
            if stopped.returncode:
                raise BackupError("Could not confirm temporary agent shutdown. Check scratch and destination.")


def _run(args: argparse.Namespace) -> dict:
    if os.name == "nt":
        for value in (args.scratch, args.archive, args.profile):
            if value is None:
                continue
            path = Path(os.path.abspath(value))
            if (len(path.drive) != 2 or any(
                    ":" in part or part.endswith((" ", ".")) or Path(part).is_reserved()
                    for part in path.parts[1:])):
                raise BackupError("Use ordinary local Windows paths on a drive letter.")
    scratch = _profile_root(args.scratch)
    _ordinary(scratch, directory=True)
    if os.name == "posix":
        info = scratch.stat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise BackupError("Choose an owner-only scratch directory (mode 0700).")
    archive = Path(os.path.abspath(args.archive))
    checked_root(archive.parent)
    _ordinary(archive.parent, directory=True)
    if archive.is_relative_to(Path(__file__).resolve().parents[1]):
        raise BackupError("Keep archives outside the project.")
    creating = args.command == "create"
    profile = _profile_root(args.profile) if args.profile else None
    if profile is not None:
        if archive.is_relative_to(profile) or scratch.is_relative_to(profile):
            raise BackupError("Keep scratch and archive outside the profile.")
        _ordinary(profile.parent, directory=True)
    if not creating:
        _ordinary(archive)
    destination = archive if creating else profile
    if destination is not None and os.path.lexists(destination):
        raise BackupError("Choose a new, nonexistent destination. Existing files are preserved.")
    executable, control = _executables()
    print("Temporary plaintext ZIPs will be written to scratch. Use private, encrypted, "
          "unsynced storage. Interruptions can leave copies.", file=sys.stderr)
    secret = _prompt(creating)
    with _private_home(scratch, control) as home:
        plain = home / "backup.zip"
        recovered = home / "recovered.zip"
        sealed = home / "backup.gpg" if creating else archive
        if creating:
            original = Profile(profile)
            with original.state() as state:
                backup(original, state, plain)
            expected = _digest(plain)
            _gpg(executable, home, plain, sealed, secret, decrypt=False)
            plain.unlink()
        _gpg(executable, home, sealed, recovered, secret, decrypt=True)
        del secret
        if creating and expected != _digest(recovered):
            raise BackupError("Decrypted ZIP differs from the verified original.")
        info, _ = verify_backup(recovered)
        if creating:
            _publish(sealed, archive)
        elif profile is not None:
            # The ordinary restorer permits resuming. This command always starts fresh.
            profile.mkdir(mode=0o700, exist_ok=False)
            restore(recovered, profile)
        return {"command": args.command, "verified": True, "originals": info["originals"],
                "encrypted_archive": True, "restored": args.command == "restore"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("create", "Create and decrypt-check a new encrypted backup."),
        ("verify", "Decrypt and verify a trusted backup without restoring."),
        ("restore", "Decrypt and restore to a new plaintext profile."),
    ):
        sub = commands.add_parser(name, help=help_text, allow_abbrev=False)
        sub.set_defaults(profile=None)
        if name == "create":
            sub.add_argument("profile", type=Path)
        sub.add_argument("archive", type=Path)
        if name == "restore":
            sub.add_argument("profile", type=Path)
        sub.add_argument("--scratch", type=Path, required=True,
                         help="Existing private, encrypted, unsynced directory for plaintext ZIPs.")
    args = parser.parse_args(argv)
    try:
        result = _run(args)
    except BackupError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (Exception, KeyboardInterrupt):
        # Do not expose private paths, records or raw tool exceptions on malformed input.
        print("Operation incomplete. Check inputs, scratch, disk space and destination "
              "for partial files before retrying.", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
