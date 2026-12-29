# Medical RAG Builder operator guide

The offline command-line interface maintains one local, single-person profile. It stages immutable originals, preserves reading versions, and makes only explicitly reviewed patient fields available to its offline query and release policy. All real records, readings, exports and backups belong in a private local directory separate from this project.

## 1. Start with fictional records

In an installed environment run:

```text
medical-memory doctor
medical-memory --profile /absolute/private/demo-profile demo
medical-memory --profile /absolute/private/demo-profile status
medical-memory --profile /absolute/private/demo-profile query "sample marker"
```

Use `python -m medrag.builder` in place of `medical-memory` from the project or a configured Python environment. On Windows replace the example absolute paths with appropriate local paths, quoted when they contain spaces.

The demonstration creates two explicitly fictional records about Alex Synthetic. The approved April record says “Sample marker: 42 fictional units” on page 1, with specimen date 2026-04-10. The query returns its exact literal, page, original SHA-256, source ID, reading ID, assertion ID, revision and zero-based character offsets. A September 18 printout repeats the April comparison and supplies no separate September sample. Its comparison draft is withheld. The unrelated unreviewed interpretation is also withheld.

The synthetic TXT originals are also available in [examples](../examples/). The demonstration uses simulated review events for the fictional fixture. It never supplies a review decision for real records. For interactive operation with numbered choices see [guided review](guided.md).

## 2. Stage and inspect private originals

```text
medical-memory --profile /absolute/private/profile init --label "Private reference label"
medical-memory --profile /absolute/private/profile add /absolute/private/input/report.pdf
medical-memory --profile /absolute/private/profile sources
medical-memory --profile /absolute/private/profile show SOURCE_ID --page 1
```

Replace `SOURCE_ID` with the ID printed by `add` or `sources`. A document ID with an explicit page number or an individual source-page ID can select a page.

- Supported input is UTF-8 TXT, PDF, JPEG and PNG. TXT form feeds define separate pages. PDF text extraction requires the optional PDF dependency. Embedded text is a preliminary reading and can contain omissions, layout errors or ordering errors. A scanned or blank page can receive a manually supplied reading.
- The exact original bytes are copied to `originals/<sha256>` inside the private profile. The content-addressed filename has no extension. Open the original with a suitable local PDF/image/text viewer and compare it visually before attesting any field.
- The same original bytes are staged only once. Adding a different original with a matching filename or issuer-qualified report key is an explicit possible-duplicate hold until the operator examines it. Use `add FILE --report-key "issuer/report-number"` when the identifier appears on the source. This does not detect every clinical duplicate or repeated historical comparison.
- Locked, unreadable and dependency-blocked PDFs are held without patient claims. For missing PDF support, install the documented optional extra and repeat `add` on the same original. For locked/unreadable originals, retain their hold and stage a separately obtained readable version if available. Do not invent missing pages.
- Staging alone does not perform OCR. For JPEG/PNG or scanned PDF pages, use [offline OCR](ocr.md) or supply the reading yourself. If Pillow is installed, image structure is additionally checked during staging. Visual source inspection remains required.

To supply or correct a reading, prepare a UTF-8 file containing the exact page transcription:

```text
medical-memory --profile /absolute/private/profile reading SOURCE_ID --page 1 --file /absolute/private/page-reading.txt
```

This appends a reading version if the text differs. Earlier text and its anchored assertion revisions remain preserved. A new reading revokes current attribution and current grants for fields based on the earlier reading until the necessary new reviews are completed.

### Stage several files

From an initialized empty profile, run `medical-memory --profile PATH folder INCOMING`. Use a separate incoming directory that contains only documents you intend to review. Check the names, hashes and exclusions. Repeat with `--confirm DIGEST` using the exact preview digest. The flat directory is read by filename in case-insensitive order. Nested folders, links, hidden dot files and unsupported formats are skipped. The command checks each file again and commits one document at a time. Repeating the same import reuses original bytes and preserves review decisions. A changed file needs a new preview. No identity or field is approved by this operation. Run `board` next.

## 3. Identify the source page and draft a field

```text
medical-memory --profile /absolute/private/profile identity SOURCE_ID --page 1 --decision patient --reviewer "Operator name" --basis "Named person and report scope checked on original" --confirm-original
```

Use `--decision hold` for unresolved attribution and `other_person` for another individual's page. Confirm patient attribution only when the original supports it. A possible duplicate also requires `--distinct` and a source-based explanation documenting the distinction. The profile label itself supplies no evidence of identity.

The next example uses the exact literal wording of the fictional April report. For a real source, enter only what the reviewed reading supports.

```text
medical-memory --profile /absolute/private/profile draft SOURCE_ID --page 1 --concept "sample marker" --kind observation --status reported --excerpt "Sample marker: 42 fictional units" --raw-value 42 --raw-unit "fictional units" --date 2026-04-10 --date-role specimen
```

The command requires the literal excerpt and rejects contradictory raw values, units and comparators. When an excerpt appears multiple times, provide its zero-based character start with `--start N`. Dates also require literal anchors. Where the original date wording differs from ISO format, provide `--date-text "10 April 2026" --date 2026-04-10` to record both actual wording and operator-confirmed normalization. Use only `--date-text "Last winter"` for an unresolved date when appropriate. It stores unknown precision and null normalized bounds. `--date-excerpt` supplies additional original wording for the date anchor and `--date-start` disambiguates repeated text.

Choose the actual role of a date. A historical column on a new report may refer to an already recorded event. The printed report date does not establish a new specimen. Use explicit documented statuses such as `reported`, `suspected`, `prescription`, or `reported_actual_use` according to the source. The CLI does not infer a diagnosis, normalize medications or calculate clinical conclusions.

If needed, add `--uncertainty "original wording allows two interpretations"` to preserve an operator note, or `--confidence 0.8` to record an explicit human-supplied field confidence between 0 and 1. Confidence defaults to null/unscored and no calibrated or automatic score is manufactured. Both optional fields require separate review confirmations when supplied. Use a hold when the uncertainty prevents confirmation of the recorded field.

## 4. Review individual fields and inspect the result

The draft command prints the assertion ID and required field confirmations. In an interactive terminal run:

```text
medical-memory --profile /absolute/private/profile review ASSERTION_ID --decision approve --reviewer "Operator name"
```

The prompt requires original inspection and one confirmation for each supplied field, including concept, kind, recorded status, subject, literal, values and date roles. A scripted review can provide explicit human-reviewed attestations as repeated flags:

```text
medical-memory --profile /absolute/private/profile review ASSERTION_ID --decision approve --reviewer "Operator name" --confirm-original --confirm-field concept --confirm-field kind --confirm-field status --confirm-field subject --confirm-field excerpt --confirm-field raw_value --confirm-field raw_unit --confirm-field date --confirm-field date_role
```

The exact list depends on the draft. A different literal and normalized date needs the additional `normalized_date` confirmation. Any omitted confirmation blocks approval. Recognizable URL/access-secret text is rejected in prospective disclosed excerpts. The operator must still examine each excerpt for unrelated sensitive information.

To withhold a record, use `review ASSERTION_ID --decision hold --reviewer "Operator name"`. To revise content, run another `draft` with `--revise ASSERTION_ID`, using the same source page and the current reading, then review the new revision. Changing an already recorded review disposition appends a revision. A previous confirmation is never silently applied to a corrected reading or reattribution.

```text
medical-memory --profile /absolute/private/profile status
medical-memory --profile /absolute/private/profile query "sample marker"
medical-memory --profile /absolute/private/profile export
```

The offline query matches a short case-insensitive substring against staged concepts and excerpts. It reports reviewed current records with exact citations and the number of matching fields withheld. Search coverage depends on staged drafts and the query wording. Missing results do not establish clinical absence.

The export writes `exports/<release_id>/manifest.json` and `policy.json`. The schema-v1 manifest contains sourced human-approved assertion revisions and their relevant readings, identity and review records. The candidate policy grants only current approved patient fields, bound by release ID, assertion/revision, source/reading IDs and original/excerpt hashes. Never-approved source pages and drafts remain in local profile state and backups. They do not appear in this publication manifest. Older reviewed revisions are retained for append-only database persistence while removed from current policy grants.

## 5. Optional dedicated local PostgreSQL and stdio MCP

The offline steps require no server. The existing repository/MCP engine is an optional local PostgreSQL publication and reading layer. Follow the project's explicit local provisioning instructions with PostgreSQL and pgvector installed. The supplied `setup/provision.py` expects a trusted local POSIX administrator and creates a new dedicated database named `mmb_<suffix>` plus distinct unprivileged writer and reader roles. Load the generated writer and reader environment settings only in the operator's private shell.

```text
medical-memory --profile /absolute/private/profile publish --confirm-database mmb_example
```

The database and roles must already have the supplied migrations, restricted grants and dedicated-database marker. Both DSNs must have explicit matching local host and port, database name and appropriate distinct user. The bridge refuses a foreign profile identity, a nonlocal or ambiguous connection, an administrative role and a reader carrying write privileges. Only the writer performs the transactional manifest import. Repeating an identical publication preserves previously stored source, reading and assertion versions. Reader verification checks every current grant after commit. The profile binds to the dedicated local database endpoint on publication.

For [model provenance and the two exact hashes](encoder.md), check the encoder guide. The optional local hybrid search uses previously obtained pinned model assets matching the hashes documented in `medrag/offline_embeddings.py` and the installed encoder extra. No downloads or provider calls occur during publication.

```text
medical-memory --profile /absolute/private/profile publish --confirm-database mmb_example --encoder-dir /absolute/private/pinned-encoder
```

Only current approved exact literal spans are encoded. Each stored vector chunk binds the reading, character start/end, model tag and SHA-256 of that literal. The bridge removes obsolete generated pinned-model chunks on later publications. Leaving the encoder option off publishes lexical mode and removes those generated chunks. Missing/mismatched assets or an excerpt exceeding the encoder token limit stop hybrid publication before database writes.

Run the read-only MCP server using stdio from a locally configured client:

```text
medical-memory --profile /absolute/private/profile serve
```

The server requires the provisioned reader DSN. It derives the release ID and evidence policy from the current private publication receipt, strips writer and provider credentials from its process environment, and refuses a stale or mismatched profile release. Hybrid mode rechecks the same pinned assets. If the assets moved, pass `serve --encoder-dir /new/verified/pinned-encoder`. Commands that change local profile state atomically empty the active evidence grant policy. Publish the reviewed new release and restart the MCP process. An already running client tied to an older release loses its grants.

The MCP service exposes reviewed evidence through the existing local guarded tool catalog. Raw access to the PostgreSQL reader's permitted tables is trusted local infrastructure and may include complete page readings of published sources. Keep the reader connection private and use the MCP evidence policy for mediated access.

## 6. Backup, verify and restore

```text
medical-memory --profile /absolute/private/profile backup /absolute/private/new-backup.zip
medical-memory verify-backup /absolute/private/new-backup.zip
medical-memory --profile /absolute/private/new-restored-profile restore /absolute/private/new-backup.zip
medical-memory --profile /absolute/private/new-restored-profile doctor
```

Backups contain the full profile state and all staged original bytes, including held documents and drafts. They are **unencrypted ZIP files**. Use a suitably protected local directory or encrypted storage, and verify your private permissions before handling real records. The operator is responsible for encryption and recoverable keys. No database DSN, provider key, database dump, or active MCP policy is included. Integrity uses a member inventory and SHA-256 checks; this is not an authenticity signature.

Backup creates a new filename, verifies the archive and reads it back at its final destination. Restore verifies before writing to a new or empty private profile directory, checks each original and the recovered profile, and restores no active MCP release. If an interruption left a registered restore marker, resume that same destination with the same verified backup. Existing unrelated profiles are preserved. Republish the restored profile to activate MCP.

## Limits and verification

The local builder currently admits at most 1,500 originals, 32 MiB per original, 100 pages per document, 256,000 characters per reading, 32 MiB of serialized profile state, and 48 GiB total backup member data. The existing local MCP policy limit is 2,000 approvals and 1 MiB serialized policy. These are independent bounds rather than scale benchmarks. A limit failure leaves already committed profile state available.

The Windows Python 3.12 synthetic verification covered demo citation and withholding, exact-byte deduplication and possible-report collisions, PDF multipage and locked-source holds, PNG/JPEG page-reading review, independent field confirmation, correction/revision and active-grant invalidation, literal date preservation, and verified ZIP restore including interrupted-restore resumption and corruption rejection. Run the builder tests with:

```text
python -m unittest discover -s tests -p test_builder_workflow.py -v
```

The existing engine's separate integration and optional encoder verification depend on the local PostgreSQL and pinned assets described in the setup and evaluation material.

## Local page review

Run `medical-memory --profile /absolute/private/profile board` for a read-only HTML inventory inside your profile. Open the printed file in a local browser with cloud extensions disabled. It has a review-only filter and expandable current readings. It includes withheld material. Each time the contents change a new snapshot remains on disk. It cannot update approvals and it is not part of the backup. Keep this file with the same care as an original. A repeated original with a different filename is listed as an alias in `sources`.

For scans, use an offline transcription tool of your choice or enter a UTF-8 reading yourself. Check orientation on a separate working copy and preserve each original. Never infer a hard-to-read dose or a missing column. Word and RTF files require local conversion to PDF or plain text. Work from a copy in a trusted viewer with macros and remote content disabled, export locally, check page order and dates, and retain the original separately. Neither layout fidelity nor handwriting recognition is automatic.

## Optional measurement context

Use `draft` with `--site`, `--laterality`, `--modality`, `--method`, `--specimen` and `--reference-range` only for complete wording inside the selected literal. These fields require individual confirmation. Distinguish a reference range from a series of measured values. Do not put a laboratory accession identifier into the public excerpt.

Pairing needs more than a calendar date. For several results on one original with the same verified collection, use the same exact printed `--accession FICT-601` and `--collection-time "2024-03-02 08:15"` with `--date 2024-03-02 --date-role specimen` on each reviewed measurement, **only when these appear uniquely on the corresponding source page**. The example identifiers are fictional. Confirm that the header actually belongs to those rows. The time and identifier are private field witnesses used for grouping. A shared date or time alone is insufficient. Never fabricate a missing identifier. The current CLI supports this narrow same-original case. Do not infer continuity across different reports. Keep duplicate representations on hold if they would count an event twice.

The FIB-4 calculation also requires a separate private, owner-readable, release-bound age context. It is absent by default. The synthetic example in `setup/check_collections.py` demonstrates the exact file layout for a fictitious person. Never copy its identity values into a personal profile. Age context, client credentials and model assets are outside the profile ZIP and need separate protection and reconfiguration after a release change. None of the calculators recommends treatment.

## Test the connection on fictional data

After publishing the built-in demo with an isolated test profile and loading only the reader settings, run `python setup/check_demo.py /absolute/path/to/demo`. It checks all 29 tool responses, held material, invalid claim controls and documented refusal paths. The two sample documents are not a pair of reviewed imaging reports. The imaging comparison must refuse this input.

For an additional administrative test, use the provisioner with a **new empty disposable** database named `mmb_check_trial` and a fresh configuration directory. Load both newly generated role settings in an operator-only shell, unset the admin DSN and run `python setup/check_collections.py /absolute/new/scratch mmb_check_trial`. This creates synthetic documents, checks formulas and tests withdrawal of approval. It writes synthetic rows to that database and retains the profile, test ZIP and restored copy in scratch. Never point these setup tests at a live installation.

## Duplicate and publication checks

Re-adding an exact copy can record another filename and attach the first missing issuer-qualified report key for later duplicate matching. That later key stays in the operator profile without rewriting previously exported source metadata. A different key for identical bytes is refused. If a new tie to a different original is found on reimport, examine the updated identity hold. `doctor` distinguishes a locally current, stale and unpublished policy. This is a file-level check, not a live database readiness test.

When exporting, the operator archive can contain full readings that supported previous approvals, even if the approvals were later withdrawn. A later reading without an approval is excluded until reviewed. For these boundaries see [Privacy](../PRIVACY.md).

## Repeated visits

[The sequence guide](investigation.md) explains the new issue-date field, historical cutoffs, multiple observations on one day, exact units and the four additional inquiry tools. The issue date is optional. It requires an independent printed date anchor. Omit it if the date cannot be verified.

For an encrypted backup, see [protected checkpoints](protected-backup.md). Plain backup and restore use readable files. Keep credentials, database configuration, ephemeral OCR candidates and any separate age context under their own recovery plan.
