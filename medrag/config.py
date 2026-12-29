"""Runtime settings and private-file boundaries shared by CLI entry points."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from pathlib import Path

_CODE_ROOT = Path(__file__).resolve().parents[1]

_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")


class ConfigurationError(ValueError):
    """An operator can resolve this error without inspecting private contents."""


def private_root(value: str | Path) -> Path:
    root = Path(value)
    if not root.is_absolute():
        raise ConfigurationError("PRIVATE_DATA_ROOT must be absolute.")
    root = root.resolve()
    if root == _CODE_ROOT or root in _CODE_ROOT.parents or _CODE_ROOT in root.parents:
        raise ConfigurationError("PRIVATE_DATA_ROOT must be separate from the code checkout.")
    if not root.is_dir():
        raise ConfigurationError("PRIVATE_DATA_ROOT must exist and be a directory.")
    return root


def private_path(root: Path, value: str | Path) -> Path:
    """Resolve an operator file under the private root without following symlinks."""
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    if not candidate.is_relative_to(root):
        raise ConfigurationError("Runtime files must be inside PRIVATE_DATA_ROOT.")
    walk = root
    for part in candidate.relative_to(root).parts:
        if part == "..":
            raise ConfigurationError("Runtime file paths cannot contain parent traversal.")
        walk = walk / part
        if walk.is_symlink():
            raise ConfigurationError("Runtime file paths cannot contain symlinks.")
    return candidate


def private_directory(root: Path, relative: str) -> Path:
    path = private_path(root, relative)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def safe_filename(value: str) -> str:
    if not _SAFE_NAME.fullmatch(value) or value in {".", ".."}:
        raise ConfigurationError("Use a filename containing only letters, digits, dots, dashes or underscores.")
    return value


@dataclass(frozen=True)
class Settings:
    private_root: Path | None
    write_dsn: str | None = field(repr=False)
    read_dsn: str | None = field(repr=False)

    @classmethod
    def from_environment(cls) -> Settings:
        root = os.environ.get("PRIVATE_DATA_ROOT")
        return cls(private_root(root) if root else None, os.environ.get("MEDRAG_DATABASE_URL"),
                   os.environ.get("MEDRAG_READ_DATABASE_URL"))

    def require_root(self) -> Path:
        if self.private_root is None:
            raise ConfigurationError("Set PRIVATE_DATA_ROOT to the private runtime directory.")
        return self.private_root

    def require_writer(self) -> str:
        if not self.write_dsn:
            raise ConfigurationError("Set MEDRAG_DATABASE_URL to the writer PostgreSQL connection.")
        return self.write_dsn

    def require_reader(self) -> str:
        if not self.read_dsn:
            raise ConfigurationError("Set MEDRAG_READ_DATABASE_URL to the read-only PostgreSQL connection.")
        return self.read_dsn

