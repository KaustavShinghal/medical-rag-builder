# Advanced manifest reference

The standard setup uses [the builder CLI](operator.md). This lower-level interface is for independently configured development databases only. It does not provision roles or generate a builder release.

# Local report intake

Run this operator workflow from the private runtime. Stage and preview use the configured reader. Publication requires the writer. The commands use local storage and database connections.

## 1. Prepare the draft

- Put the originals and a draft [schema v1 manifest](../medrag/MANIFEST.md) under the private data root. Supply stable source and reading IDs and explicit capture indices. Each new source needs a unique index.
- Keep each physical source position even when a copy should add zero findings. For pages of a PDF, retain each exact 1-based `metadata.page_number`. Optionally set the source-backed, issuer-qualified `metadata.intake_report_key` such as `fictional-lab/FICT-123`. Byte equality, this report identifier and matching event keys are independent checks.
- Record uncertain findings and attribution as unresolved. For a patient assertion add a named review `intake_patient_attribution` with `details.basis` equal to `original_demographics`, `matched_report_scope` or `family_report_confirmation`. Bind it to the reading and `details.assertion_ids` when a source contains mixed attribution. A new patient claim on a source explicitly held for other-person, relative, reference or unknown attribution blocks publication.
- For each independently verified patient assertion add a named `intake_field_review` covering the exact reading. Set `details.basis` to `original_page_check` and provide `details.assertion_id` and `details.assertion_revision`. Preserve the assertion value, unit, dates, evidence and uncertainty.

## 2. Stage and review locally

    python -m medrag.local_intake stage incoming/draft.json
    python -m medrag.local_intake preview MANIFEST_SHA256

Stage verifies available original hashes and copies new originals to `intake/originals` with content-addressed names. Existing source locators stay fixed. Its private inventory records the file or archive member and staged reference. Both steps use PostgreSQL read-only transactions.

Open `intake/previews/PREVIEW_SHA256.json` inside the private tree. Review the attribution, exact and suspected matches, latest original status, and prior and proposed timeline assertions with their date roles. The command prints digests and aggregate counts.

- For a byte-for-byte copy of a source position, keep the source and attach a checked, non-provisional `duplicate_representation` link to one verified match. Include the unchanged target source entry in the manifest so the reference validates. Withhold duplicate findings. A differently indexed page within the same PDF continues as its own source.
- A report or event match is a review lead. Hold the findings pending review, link the confirmed duplicate, or record `intake_duplicate_decision` with a reviewer, `details.candidate_source_id`, `details.disposition` of `distinct_evidence`, and a brief source-based `details.basis`. Give distinct clinical events separate event keys.
- To clear a blocker, edit the draft, stage it and generate another preview. Prior artifacts remain available.

## 3. Publish the reviewed package

Ensure the writer database has the normal packaged migrations. Publish using the two digests printed in the read-only steps.

    python -m medrag.local_intake publish MANIFEST_SHA256 --approve PREVIEW_SHA256

The command rechecks original hashes and takes the existing transaction-scoped ingestion lock. If an affected finding, duplicate match or attribution changes after review, generate a fresh preview. Publication commits the approved manifest and its receipt in one database transaction. After an interruption, retry the same digest pair. A receipt marked `replay` corresponds to the earlier commit and makes zero new writes.

Run the normal local retrieval verification after publication. Inspect the affected concepts, original page anchors and patient scope, then take a fresh encrypted checkpoint that includes the intake manifests, inventory, preview and staged originals. Independently decrypt and restore the checkpoint. The receipt reports these follow-up checks separately from the successful database commit.
