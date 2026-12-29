# Start here

You can try the fictional offline demo first. It does not need a model account or a database. The instructions below use a terminal. Choose a private location outside this checkout for any profile containing real records. Check device access, encryption and sync settings before using personal information. Read [Privacy](PRIVACY.md) before adding it.

## Paste into a coding assistant

> Read START_HERE.md, AGENTS.md and PRIVACY.md in this extracted project. Work locally with Python 3.12 in an isolated environment. Check dependencies before installing anything. Use only the built-in fictional records and a new profile directory outside the source tree. Run doctor, demo, board and an exact query. Show me the source excerpt, specimen date, held comparison and limits of the answer. Create and verify a fictional backup and restore it to a separate new location. Explain each file created and how to reopen it. Stop before any personal import, model call, database provisioning or client connection. Never infer permission to share records from a successful demo.

## Choose a path

- For an offline trial, install the base application, run the demo and check the April result. Allow space for source copies, profile data, optional exports and an independent restore.
- For your own archive, check consent and device encryption first. Use a separate profile. The [operator guide](docs/operator.md) explains identity, transcription, holds and corrections. Do not put a personal document in a chat or in this source tree.
- For AI access, test a dedicated database and [read-only client](docs/client.md) against the fictional case before considering personal data. If a client cannot ask before access, leave it disconnected.
- For research only, skip installation and use [the offline verification guide](evaluation/README.md).

## Install

Install Python 3.12, open a terminal in the project directory, and create an isolated environment.

On macOS or Linux:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

On Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
```

Use `python -m medrag.builder --help` if the `medical-memory` command is not on your path. Install `.[pdf]` for PDF support, `.[mcp]` for the PostgreSQL and MCP components, or `.[encoder]` for the optional encoder. Installing packages requires access to package sources and may incur network or storage costs. The offline demo itself uses fictional material and does not require a paid model.

## Fictional demo

```sh
medical-memory --profile /absolute/path/to/new-demo-profile demo
medical-memory --profile /absolute/path/to/new-demo-profile status
```

On Windows use an absolute Windows path, for example `C:\Private\mmb-demo`. The profile is persistent and should be separate from your real profile. The demo shows an approved fictional measurement, a withheld interpretation and a later report repeating an earlier result. Query it with `medical-memory --profile /absolute/path/to/new-demo-profile query "sample marker"`. Use `--help` on commands for their current arguments. The profile option comes before the subcommand.

The [operator guide](docs/operator.md) contains exact review commands. Use `medical-memory --profile /absolute/path/to/new-demo-profile board` to create a private, read-only HTML review sheet inside that fictional profile. It includes drafts and held text. Protect it like an original.

## Prefer a guided review?

After the demo, run `medical-memory-review --profile /absolute/path/to/new-demo-profile` in an interactive terminal. It uses numbered menus and asks you to check each finding against its original. See [the walkthrough](docs/guided.md). It never publishes a database or connects a client. For a fresh fictional profile, choose a different path.

[Local OCR](docs/ocr.md) is optional. Use `medical-memory-ocr doctor` to check Tesseract, language packs, Poppler and the optional Python dependencies. Scans, rotated pages and handwriting require original inspection. A suggested reading is not an approval.

[Protected backups](docs/protected-backup.md) use GnuPG, with masked passphrase entry. Check disk encryption, temporary plaintext handling, original custody and restore instructions before starting. The ordinary ZIP command below remains unencrypted.

## Working with records

Use the [step-by-step operator examples](docs/operator.md) for exact flags. For a folder use `medical-memory --profile PATH folder INCOMING` to preview it. Only repeat with `--confirm DIGEST` once the list is correct. This stage does not approve findings.

1. Create a separate profile with `init --label`, and run `doctor`. Confirm the profile location, the person's consent and the intended recipient before importing.
2. Add a file with `add FILE`. Review the preview and staged source. List sources with `sources` and inspect a page with `show SOURCE_ID --page N`. Originals and derived material in the profile are sensitive.
3. Supply or check a page reading with `reading SOURCE_ID --page N --file UTF8_TXT`. Review the original image or document, since extraction can be wrong. Decide attribution for each page with `identity`, including a reviewer and basis. Patient attribution requires `--confirm-original`. Hold uncertain identity or another person's information instead of attributing it to the patient. A possible duplicate needs an explicit distinctness decision when appropriate.
4. Create a `draft` for each source-backed finding. Capture exact wording, value, unit and date role where known. Do not turn a historical value cited by a later document into a result from the report date. A supplied date must be supported by a date excerpt and its role. Omit uncertain dates and leave uncertain details unresolved.
5. Use `review` to approve or hold a draft after checking it against its source, attribution and date. Confirm the original and each supplied field through the interactive prompts or the corresponding confirmation options. Inspect `status` and use `query TERM` to check the approved record. A missing result only describes the available scope. See each command's `--help` for required arguments.
6. After any change or correction, recheck the source and affected findings. Publish a fresh snapshot if using MCP. Use `draft --revise ASSERTION_ID` with the required draft fields to append a corrected assertion revision. A new reading creates a revision and invalidates prior approvals until attribution and assertion revisions are reviewed against it. Changes deactivate the current runtime policy until a fresh publication.
7. Use `backup ZIP` to create a checkpoint and `restore ZIP` in a separate test location. The ZIP is unencrypted. It contains profile state, immutable originals and a SHA-256 index, but not credentials or database contents. Protect it with encryption managed outside this workflow. Restore to a nonexistent profile directory and verify the restored records, decisions and findings. An archive is sensitive and may have other copies. For example, choose a backup filename that does not yet exist and a restore directory that does not exist:

```sh
medical-memory --profile /absolute/path/to/profile backup /absolute/path/to/new-backup.zip
medical-memory verify-backup /absolute/path/to/new-backup.zip
medical-memory --profile /absolute/path/to/nonexistent-restore restore /absolute/path/to/new-backup.zip
medical-memory --profile /absolute/path/to/nonexistent-restore status
```

`verify-backup` checks the archive and hashes. Inspect the restored profile as well. Backup and verification do not independently prove all database state can be recovered.

## Optional local MCP on POSIX

The standalone profile and demo do not need a database. For the full local MCP, use Linux or another compatible POSIX environment with PostgreSQL 16 or 17 and pgvector installed. Windows users can use WSL for this component. Install `.[mcp]` in the environment that will run it.

Provision a **new dedicated** database using an administrator DSN for the local server. `MMB_ADMIN_DSN` must explicitly identify an absolute Unix socket or `127.0.0.1` and the `postgres` database. Do not put credentials in a shared command history. For example, after securely setting that environment variable:

```sh
python setup/provision.py mmb_synthetic --config-dir /absolute/path/to/new-config-folder
. /absolute/path/to/new-config-folder/writer.sh
. /absolute/path/to/new-config-folder/reader.sh
medical-memory --profile /absolute/path/to/profile publish --confirm-database mmb_synthetic
```

The provisioner creates the database, dedicated writer and reader roles, and permission-restricted shell files holding connection settings. Keep the configuration folder private. The files export `MEDRAG_DATABASE_URL` and `MEDRAG_READ_DATABASE_URL`. Only the operator needs the writer setting. Check the exact destination and approved content before publishing. In a separate clean shell, activate the environment and load only `reader.sh`. Start the server with `medical-memory --profile /absolute/path/to/profile serve` and configure the client for stdio after reviewing its privacy and retention settings. Grant the assistant only the scoped reader access. Re-publish after changing the profile before serving the updated snapshot. See `publish --help`, `serve --help` and [assistant.md](docs/assistant.md).

A database, export, backup and connected assistant can each hold separate copies. Protect each copy, check access, and test recovery. See [Security](SECURITY.md) and [Troubleshooting](docs/troubleshooting.md).

## Connect a local client only after permission

Start with the built-in fictional demo, published to its own isolated database. Check [the local client instructions](docs/client.md) and have the client ask before each access. Always require explicit consent before exposing a personal profile. Keep the writer credentials and the administrator shell separate.
