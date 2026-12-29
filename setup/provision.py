"""Create one new local database. Never attach to or reset an existing profile."""
import argparse
import os
from pathlib import Path
import re
import secrets
import shlex
import sys

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from medrag.storage import migrate
from medrag.local_mcp import _require_read_only


def provision(name, folder):
    if os.name != "posix" or not re.fullmatch(r"mmb_[a-z][a-z0-9_]{0,30}", name):
        raise ValueError("Use POSIX and a new mmb_ database name.")
    if (not folder.is_absolute() or folder.exists() or
            folder.resolve().is_relative_to(Path(__file__).resolve().parents[1])):
        raise ValueError("Use a new absolute config directory outside this tree.")
    opts = conninfo_to_dict(os.environ["MMB_ADMIN_DSN"])
    if (set(opts) - {"host", "port", "user", "password", "dbname", "sslmode"} or
            any(os.getenv(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS")) or
            opts.get("dbname") != "postgres" or "," in opts.get("host", "") or
            not (opts.get("host", "").startswith("/") or opts.get("host") == "127.0.0.1") or
            not opts.get("port", "").isdigit() or not opts.get("user")):
        raise ValueError("Specify a local host, port, user and dbname=postgres.")
    admin = make_conninfo(**opts)
    roles = {k: name + "_" + k for k in ("reader", "writer")}
    db = sql.Identifier(name)
    with psycopg.connect(admin, autocommit=True) as c:
        if (c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone() or
                c.execute("SELECT 1 FROM pg_roles WHERE rolname=ANY(%s)", (list(roles.values()),)).fetchone()):
            raise ValueError("Choose a new database and new roles.")
        if not c.execute("SELECT 1 FROM pg_available_extensions WHERE name='vector'").fetchone():
            raise ValueError("PostgreSQL needs the vector extension installed.")
        folder.mkdir(mode=0o700)
        dsn = {}
        for kind, role in roles.items():
            pw = secrets.token_urlsafe(36)
            dsn[kind] = make_conninfo(host=opts["host"], port=opts["port"], user=role, dbname=name, password=pw)
            setting = "MEDRAG_DATABASE_URL" if kind == "writer" else "MEDRAG_READ_DATABASE_URL"
            with (folder / (kind + ".sh")).open("x") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(f"export {setting}={shlex.quote(dsn[kind])}\n")
        c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(db))
        c.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(db))
        c.execute(sql.SQL("COMMENT ON DATABASE {} IS 'Medical Memory Builder dedicated database v1'").format(db))
        with c.transaction():
            for kind, role in roles.items():
                ident = sql.Identifier(role)
                # Send only a SCRAM verifier in the role DDL.
                verifier = c.pgconn.encrypt_password(conninfo_to_dict(dsn[kind])["password"].encode(),
                                                     role.encode(), b"scram-sha-256").decode()
                c.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(ident, sql.Literal(verifier)))
                c.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db, ident))
            c.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(sql.Identifier(roles["reader"])))
    instance = make_conninfo(admin, dbname=name)
    migrate(instance)
    with psycopg.connect(instance) as c:
        reader, writer = map(sql.Identifier, roles.values())
        c.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        c.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}, {}").format(reader, writer))
        tables = """assertion_dates, assertions, concept_aliases, current_assertions, document_groups,
                    group_links, readings, record_embeddings, record_embedding_chunks,
                    source_corrections, source_pages, source_reviews"""
        c.execute(sql.SQL("GRANT SELECT ON " + tables + " TO {}").format(reader))
        c.execute(sql.SQL("GRANT SELECT, INSERT ON " + tables + ", identity_profiles, local_intake_receipts TO {}").format(writer))
        c.execute(sql.SQL("GRANT DELETE ON public.record_embedding_chunks TO {}").format(writer))
        c.execute(sql.SQL("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {}").format(writer))
    _require_read_only(dsn["reader"])
    with psycopg.connect(dsn["writer"]) as c:
        assert c.execute("SELECT count(*) FROM source_pages").fetchone() == (0,)
    print("New profile database ready. Load reader.sh for serving. Keep writer.sh for local review only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--config-dir", required=True, type=Path)
    arguments = parser.parse_args()
    try:
        provision(arguments.name, arguments.config_dir)
    except Exception as exc:
        print("Provisioning stopped. Check prerequisites and any partial setup before trying a fresh name.",
              type(exc).__name__, getattr(exc, "sqlstate", ""), file=sys.stderr)
        sys.exit(1)
