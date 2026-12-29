# Local read-only assistant connection

Use a dedicated synthetic profile first. A client that starts a tool under your operating-system account already has that account's potential access. The tool limits the responses it returns. It does not isolate an untrusted local client from other files on your machine.

1. Complete the [operator setup](operator.md) in a private environment outside the source folder. Use a local PostgreSQL installation configured for authenticated roles. Keep the administrator connection and writer configuration away from the client. Do not use the disposable study cluster for your own records.
2. After publishing the built-in fictional profile, close the operator shell. In a clean shell from the extracted project, run this real MCP client test with the installed Python and the absolute paths of the profile and its generated reader file.

```sh
/absolute/venv/bin/python -I -B setup/check_demo.py /absolute/demo-profile /absolute/config/reader.sh
```

The client initializes a local stdio session, verifies the advertised read-only tools and checks a source-bound measurement, refusals and withheld content. A deliberate invalid imaging request should be refused. Never run this fixture against a personal profile.

3. A compatible desktop client needs a command and argument list. The surrounding JSON key depends on the client. Replace paths below with absolute local paths. Keep the configuration local. The launcher reads only the protected reader file and parses its one setting without executing it. It starts the server with a small allowlist of environment variables. Do not supply a writer DSN, an admin DSN, a provider key or a remote URL.

```json
{
  "command": "/absolute/venv/bin/python",
  "args": [
    "-I", "-B", "/absolute/project/setup/reader.py",
    "/absolute/demo-profile", "/absolute/config/reader.sh"
  ]
}
```

For a Windows client running a local Linux installation in Ubuntu under WSL, the corresponding process specification is below. It is a template for a client that can spawn local processes, with all project, profile and role paths on the Linux filesystem. Windows account integration with a particular assistant has not been tested.

```json
{
  "command": "wsl.exe",
  "args": [
    "-d", "Ubuntu", "--cd", "~", "--exec",
    "/absolute/venv/bin/python", "-I", "-B",
    "/absolute/project/setup/reader.py",
    "/absolute/demo-profile", "/absolute/config/reader.sh"
  ]
}
```

4. Request an approval prompt for each access. A client unable to enforce the intended consent behavior should remain disconnected from personal records. Start with the [tool guide](assistant.md). Ask which date supports the sample marker and whether the later printout establishes another specimen. Verify the underlying text and explain any withheld content. No server-side interaction here installs or authorizes an external AI client.
5. Stop the client to disconnect. After changing the profile, inspect the new release and restart the reader. Do not reuse a profile across people. To roll back, restore into a separate test directory and publish to a new empty database. Never redirect a working reader to a different person's database.

A local stdio server is not an HTTPS connector. A client accepting only remote servers needs separate deployment, authentication, consent and provider review. This guide opens no public endpoint.

## Check a whole history

For an operator performing a consented local check, start with a fictional profile. Use the installed Python. This command follows all pages of the approved timeline, checks for duplicates or changes in the release, and reopens each approved excerpt. It prints counts only.

```sh
/absolute/venv/bin/python -I -B setup/walk_history.py /absolute/demo-profile /absolute/config/reader.sh --confirm-local-review --limit 5 --with-excerpts --count-only
```

The command without `--count-only` writes the actual sensitive results to the terminal, including excerpts if requested. Never paste this output in a public issue. Check the unavailable bindings count. This command accounts for what the release can show, including unplaced events. It does not prove that every original was included. It checks citation bindings, and does not replace inspection of the original for an important claim.

For a “before and after” question first identify the dated reference event. Find the nearest comparable observations on both sides. Check collection method, side, location, assistance and units against the actual text. An intervening date can be closer and still be the wrong comparison. If the reference event is absent, keep that uncertainty visible. Use the [tool index](assistant.md) to request the specific supporting rows and verify the claim.

## Optional large-profile rehearsal

This integration exercise creates **1,000 synthetic text originals**, including 50 held findings and 50 approved undated findings. Use it only on an empty disposable PostgreSQL setup on a local socket with pgvector, after the small demo passes. Provision a new `mmb_check_scale` database and load only those test writer and reader settings. Use a fresh destination and the corresponding generated reader file.

```sh
python setup/check_scale.py /absolute/new-synthetic-run mmb_check_scale /absolute/test-config/reader.sh
```

The exercise checks repeat publication, backup and restore, the entire series through pagination, and refusal of an outdated cursor after withdrawing one approval. It leaves the synthetic files, plaintext backup and test database for inspection. This tests functional behavior on compact text, without estimating the performance of OCR, large PDF processing or clinical interpretation.
