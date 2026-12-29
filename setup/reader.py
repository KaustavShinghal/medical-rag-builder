"""Local POSIX stdio entry point. Invoke using the installed environment's Python -I."""
from pathlib import Path
import os
import shlex
import stat
import sys


def read_setting(path: Path) -> str:
    info=path.lstat()
    if (not path.is_absolute() or path.resolve()!=path or path.name!="reader.sh" or
        not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode & 0o077 or
        info.st_size>4096):
        raise ValueError("Use the protected reader configuration from provisioning.")
    parts=shlex.split(path.read_text(encoding="utf-8"))
    if len(parts)!=2 or parts[0]!="export" or not parts[1].startswith("MEDRAG_READ_DATABASE_URL="):
        raise ValueError("Invalid reader file.")
    return parts[1].split("=",1)[1]


def main():
    if os.name!="posix" or len(sys.argv) not in (3,4) or not Path(sys.argv[1]).is_absolute():return 2
    try:
        dsn=read_setting(Path(sys.argv[2]))
        env={key:os.environ[key] for key in ("LANG","LC_ALL","HOME","PATH","TZ") if key in os.environ}
        env["MEDRAG_READ_DATABASE_URL"]=dsn
        extra=["--reranker-dir",sys.argv[3]] if len(sys.argv)==4 else []
        os.execve(sys.executable,[sys.executable,"-I","-B","-m","medrag.builder","--profile",sys.argv[1],"serve",*extra],env)
    except (OSError,ValueError):
        print("Use the absolute profile and its protected reader.sh from provisioning.",file=sys.stderr)
        return 1


if __name__=="__main__":raise SystemExit(main())
