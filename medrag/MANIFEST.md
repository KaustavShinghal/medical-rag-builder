# Private manifest format

Place the UTF-8 JSON manifest and its original files or archives under the configured private data root. Run the [fictional demo and export](../docs/operator.md) to generate a manifest. Use the real manifest and originals only at private runtime.

Use the [operator guide](../docs/operator.md) for profiles. The [low-level intake module](../docs/local-intake.md) is a separate developer interface and does not grant access to the builder database.

## Required fields

| Location | Fields and behavior |
| --- | --- |
| Manifest | Set `schema_version` to integer `1` and provide the `sources` array. |
| Source | Provide `original_filename`, `source_class`, `outcome`, and Boolean `eligible`. Include every capture position, including exclusions, dividers, reference pages, and processing failures. Set eligibility independently of class. |
| Source identity | `source_id` defaults to the exact original filename. `capture_index` defaults to the one-based array position. Give explicit unique nonnegative indices when importing out of order. |
| Reading | `readings` contains separate objects with `reading_id` and exact `text`. Keep line breaks and spacing. Optional fields include `page_confidence`, `uncertainty`, `is_primary`, and an offset-aware ISO `created_at`. A source can designate one primary. If omitted on initial import, the first unspecified reading becomes primary. |
| Original | Optional `relative_path` names a regular file. For a ZIP or TAR archive, also set `archive_member` to the member's relative path within the archive. Use forward slashes. Optional `sha256` specifies the expected hash of the original's bytes. The importer verifies it when available and computes it when omitted. |
| Group membership | Optional `document_id` is a stable membership identifier. Optional source `metadata` holds additional capture metadata. |

Use explicit outcomes such as `processed`, `failed`, or `excluded`. The import summary separately reports availability as `available`, `missing` for a declared locator, or `not_provided`. It also retains any expected digest for an unavailable original.

## Optional collections

| Key | Format |
| --- | --- |
| `identity` | One object with `details` for the canonical identity, optional `identity_id` (default `canonical`), positive `revision`, and `discrepancies`. Each discrepancy has `source_id`, `field`, and `observed`, with optional `reading_id`, `interpretation`, and `details`. Source wording remains in the reading. |
| `groups` | Objects with `document_id` and optional `metadata`. |
| `group_links` | Objects with `source_id`, `relation`, optional `related_source_id`, optional `metadata`, and Boolean `provisional` (default `true`). An unnamed or absent target is allowed provisionally. |
| `reviews` | Events with `review_id`, `source_id`, and `status`. Optional `reading_id`, `reviewer`, `details`, and `created_at` specify evidence, scope, and timing. |
| `corrections` | Overlays with `correction_id`, `source_id`, and `details`. Optional `reading_id`, `created_at`, and positive `revision` (default `1`). Use a new revision for a changed overlay. |
| `assertions` | Source-linked assertion revisions described below. |
| `concept_aliases` | Objects with a canonical `concept` and one `alias` per object. |

Referenced readings accompany their sources in the manifest. A supplemental manifest can omit unrelated sources and records while retaining the original fields and explicitly preserving capture indices for included records.

The episode reader can surface a reviewed `duplicate_representation`, `reviewed_continuation`, `same_test_support`, or `followup_context` link. Use `provisional: false` only for an examined relationship. Include `basis: original_relationship_review_v1`, `source_sha256` and `related_sha256` bound to the current originals, a nonempty `review_scope`, and `affects_outcome: false`. This linkage records how the evidence belongs together. Patient attribution, a performed treatment, and its outcome still require their own evidence.

## Assertions

Each assertion has `assertion_id`, `source_id`, `reading_id`, `kind`, `concept`, `subject`, `status`, `excerpt`, and `anchor`. Use labels suitable for exact queries, such as `observation` or `medication` for kind and `patient`, `relative`, `reference`, `other_person`, or `unresolved` for subject. Distinguish statuses such as `prescription`, `reported_actual_use`, `suspected`, and `negated`.

- An anchor uses zero-based Python character offsets `char_start` and `char_end` with an exclusive end. The reading slice must exactly equal `excerpt`. You may add `section`, `table`, `table_row`, `table_column`, `line`, and a checked `image_region`. A structural hint can stand in for both offsets at import only when the exact excerpt occurs once in the reading.
- `raw_value`, `raw_unit`, and `operator` retain evidence wording. Optional `normalized_value` accepts a number or decimal string, and `normalized_unit` retains the explicitly normalized unit. Document conversion or normalization provenance in `details.normalization`.
- `field_confidence` is an optional value between 0 and 1. Leave it null if the field was never scored. `verification` defaults to `model_provisional`. Use a specific value such as `human_confirmed`, `independent_image`, or `unassessable` when supported and record the scope in `details`.
- `details` holds supplemental evidence, including uncertainty alternatives, reference intervals, method and specimen context, medication names and candidates, and independently recorded fields. For independently recorded values, `details.fields` accepts objects with `name`, `excerpt`, `anchor`, optional `raw_value`, and optional `confidence`. These anchors are checked against the same reading. Missing medication components can be omitted or recorded as null.
- Each object in `dates` carries a `role`, `precision`, and at least one of `raw_date` or `inference`. Use independent roles for event, specimen, consultation, historical column, report, capture, start, and stop dates. Include both inclusive ISO `start_date` and `end_date` when normalized. A day uses matching dates, a month or year uses its full calendar interval, and an unknown date has null bounds. Store a reported or inferred range with `range` precision.
- `revision` defaults to `1`. To revise an assertion, keep its ID and source, use a new positive revision, and supply the matching anchor and reading. `event_key` can associate duplicates while retaining each source assertion.

## Import behavior

The dry run checks schema, references, exact excerpts, paths, and available original hashes without a database connection. The database import writes atomically. Re-importing identical records is idempotent. New readings, revisions, and overlays are appended. Previously known source metadata, capture order, reading contents, and assertion revisions are checked for drift. A supplemental manifest can supply a source's first original locator. Once recorded, the locator stays fixed. When the original becomes available, the importer verifies any expected hash and records availability.

Code that generates candidate assertions can use `Assertion.model_json_schema()`, `EvidencedField.model_json_schema()`, and `persist_assertions(conn, assertions)`. The persistence helper uses the caller's transaction and validates anchors before saving. A writer that reads current revisions before allocating a new revision can call `lock_ingest(conn)` in that same transaction before its reads.
