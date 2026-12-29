# Fictional-case retrieval experiment

The retrieval runner evaluates three text-search baselines and the candidate's actual local evidence MCP against the same fictional case corpus. It consumes `cases.json` and writes rankings with source IDs. Scoring against answer/evidence labels runs separately. No answers or evidence labels enter the retrieval process, and the answer-option text is not used to produce rankings. The runner has no language-model API calls.

## Corpus and storage

Each case gets a new PostgreSQL 16 database, one source/original UTF-8 file, one primary reading and one anchored assertion per document. The normal `medrag.storage.migrate` and `import_manifest` functions apply the release migrations and verify the original hashes and reading anchors. The pinned `medrag.offline_embeddings.LocalEmbeddings` creates one document vector per reading. `medrag.retrieval.put_embedding` inserts its full 3,072-dimensional padded vector, exact model tag and input SHA-256 into `record_embeddings`. The runner verifies the database's stored original/reading/excerpt/input hash bindings and vector dimensions before any question is processed.

The fictional inputs already include structured concepts, kinds, recorded statuses, raw values/units, dates, date roles and an approval field. An approved record is imported with synthetic `human_confirmed` verification to exercise the actual product contract. This verification label represents fixture setup, with real human and clinical review outside the study's scope. Every approved document has one hash-bound local MCP grant. Unapproved fictional quarantine documents have `eligible = false`, no grant, an other-person subject guard and provisional verification. Raw text from the entire case is stored and every arm is constrained to the same approved document set. The MCP is also asked to retrieve each quarantine assertion directly and must return an error. An approved undated record remains eligible to be returned by all ranking arms.

Each synthetic database has its own login reader role. The role gets the study-equivalent of the release's `deployment/grant-reader.sql` grants, including schema usage and table/view SELECT privileges, with no write privileges, no CREATE or TEMPORARY privileges and read-only transaction defaults. Catalog checks confirm those properties before the MCP starts. The actual `medrag.local_mcp` independently checks the reader role at startup. The process receives only the study reader DSN, model directory and policy, and accesses the database over the dedicated local Unix socket.

## Fixed retrieval protocol

The unit ranked in every arm is the source document. Lower-scoring or additional documents may be preserved in output lists. The common scored budget is the first five unique source IDs. Source IDs are opaque. Each question is submitted verbatim, without its answer-options text, a manually derived concept list or any gold evidence.

### A — PostgreSQL lexical full-text ranking

The PostgreSQL text-search configuration is `simple`. Tokenize the lowercased natural-language question into unique contiguous alphanumeric Unicode sequences in occurrence order. Discard the fixed stopword set declared in `pg_study.py`, which matches the candidate's search tokenization. If that yields an empty set, retain the original tokens. Join at most 64 terms with `OR` as the expanded query.

For each eligible reading text *t*, define both `q_original = websearch_to_tsquery('simple', original_question)` and `q_expanded = websearch_to_tsquery('simple', expanded_question)`. Retain a reading if `to_tsvector('simple', t) @@ q_expanded`. The lexical score is

`A(t) = ts_rank_cd(to_tsvector('simple', t), q_expanded) + ts_rank_cd(to_tsvector('simple', t), q_original)`.

Sort by decreasing score and then ascending source ID. A can return fewer than five sources if there are fewer lexical matches. It explicitly includes neither alias expansion nor structured clinical fields.

### B — Pinned offline BGE and pgvector cosine ranking

Document embeddings are the pinned BAAI/bge-small-en-v1.5 ONNX encoder's normalized CLS vectors, 384 native dimensions, padded with zeros to the current 3,072-dimensional storage schema. The model tag is `BAAI/bge-small-en-v1.5@5c38ec7:onnx-cls-overlap-v1`. File SHA-256 verification is part of the offline encoder constructor. The query encoder prefixes the unchanged question with `Represent this sentence for searching relevant passages: `.

For an eligible document vector *v* and encoded query *q*, the pgvector `<=>` operator computes cosine distance

`B(v, q) = 1 − (v · q) / (||v|| ||q||)`.

Sort by increasing distance and then ascending source ID. One real pgvector query ranks every approved reading. The harness checks that the resulting set equals the approved document universe. No similarity threshold, alias expansion or structured fields are used by this arm.

### C — Reciprocal rank fusion

Use the union of documents returned by A and B. For source *d* with 1-indexed lexical rank `r_A(d)` and dense rank `r_B(d)`, its score is

`C(d) = Σ_(j ∈ {A,B}, d ∈ ranking_j) 1 / (60 + r_j(d))`.

Absent members contribute zero. Sort by decreasing fused score and then ascending source ID. The fusion constant 60 is the candidate's existing RRF constant and is fixed across splits.

### E — Existing MCP whole-history navigation

One actual `python -m medrag.local_mcp --transport stdio` process runs per case. The harness creates a real MCP SDK `ClientSession`, initializes it, lists tools, obtains `get_tool_guide`, and invokes `get_history_overview`. Those case-level calls establish that the expected tool catalog exists and that the approved snapshot re-anchors the complete approved synthetic history. The overview is used solely for the coverage check.

For each question the deterministic client calls `get_question_context` with only the question string and `limit_per_subject = 5`. The unmodified candidate code resolves subjects and labels from question clues and approved records, uses its whole-history snapshot and care/clinical-date classifications, and can retain direct label matches, related ranked leads, distinct requested labels, temporal endpoints, and conflicting same-event evidence. Its own search-history function can combine lexical, aliases, dense retrieval and verified-finding routes. The client records the `search_modes`, group count and each selected source's match basis.

Harvest each group's ordered `evidence` array in rounds across the MCP's original ordered groups, deduplicating source IDs while preserving the first occurrence. If this yields fewer than five unique sources, call `investigate_history` with the same question and append its ordered `ranked_context.items`, deduplicating against the previous results. If it still yields fewer than five, keep the shorter list. Then call `get_evidence` for every returned unique source ID, in ranked order, and verify the returned source/reading/assertion identity, revision, char anchor, exact excerpt SHA-256, concept, kind, status and raw value/unit against the imported fictional source. A failing check aborts the case.

This route exercises structured whole-history navigation features. The context tool has access to the reviewed structured concepts and dates across the whole approved case, and it returns subject-specific evidence packets with bounded previews and coverage. The actual `search_modes`, origins, fallback flags, exact-evidence calls, and snapshot coverage are recorded per question or case. The prescribed E protocol tests one integrated route. Estimating the separate contribution of individual tools or signals would require a different experiment. Measure the integrated route's performance gain over A/C from the held-out results.

## Separate clinical-claim gate

An approved dated document is proposed to the real MCP `review_clinical_claims` with its individual assertion ID, exact recorded concept, date, date role, status, and value plus raw unit when present. Batches have at most six independent single-document claims. For a successful verdict, the harness verifies the returned fact refers to the expected source/reading/assertion and date and the citation reports `original_verified = true`. For each document, the actual per-claim status and reasons are recorded. An approved undated document has no exact-dated claim submission, and an unapproved document has no grant or claim submission. Each receives the explicit `not_submitted` outcome and its reason.

The gate is run once per case before question retrieval and does not affect the A/B/C/E ranked lists. `validated` is the list of case documents independently verified by the clinical gate. `E_validated` is its intersection with E's returned documents, in E order. To evaluate a gate at the common budget, first take an arm's unfiltered top five, then use the membership in `validated`. Filtering or filling the top five with additional candidates would change the retrieval budget.

The dev protocol additionally submits two deliberately incorrect real claims per case. One starts with an already accepted claim and changes its date to the previous day. The other substitutes the citation of a different clinical kind and concept. Both must be withheld. The original claims and real MCP results appear in the per-case transcript.

The gate verifies exact, already-structured record facts. A verified document claim can be irrelevant to a particular question, and an uncertain clinical status can itself be accurately recorded. Question-specific relevance, diagnoses, treatment effects, present-day status and clinical reasoning correctness require separate evidence and evaluation.

## Reproduction and artifacts

Run under Linux or WSL in a Python environment with the candidate's offline dependencies already installed (including `psycopg`, `pgvector`, `pydantic`, `llama-index-core`, `numpy`, `onnxruntime`, `tokenizers`, `mcp`, `anyio` and `starlette`). The local pinned model directory must contain the package's expected `model.onnx` and `tokenizer.json`. The executable PostgreSQL major version must be 16, with pgvector already installed in that PostgreSQL instance.

Create a fresh synthetic-only, user-owned PostgreSQL cluster and socket on the native Linux filesystem. The following example is for a user-operated disposable environment with a free port and PostgreSQL 16 tools on `PATH`.

```bash
umask 077
STUDY_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/mmb-study.XXXXXX")
mkdir -m 700 "$STUDY_ROOT/socket"
initdb -D "$STUDY_ROOT/cluster" --auth=trust --no-locale --encoding=UTF8
printf "\nlisten_addresses = ''\nunix_socket_permissions = 0700\n" >> "$STUDY_ROOT/cluster/postgresql.conf"
STUDY_PORT=55429
pg_ctl -D "$STUDY_ROOT/cluster" -l "$STUDY_ROOT/postgres.log" \
    -o "-k '$STUDY_ROOT/socket' -p $STUDY_PORT" -w start
export MMB_ADMIN_DSN="host=$STUDY_ROOT/socket port=$STUDY_PORT dbname=postgres user=$(id -un)"
export MMB_MODEL_DIR=/absolute/path/to/pinned/bge-small-en-v1.5

cd /absolute/path/to/release-candidate
python evaluation/retrieve.py /absolute/path/to/frozen/cases.json "$STUDY_ROOT/dev" dev
python evaluation/retrieve.py /absolute/path/to/frozen/cases.json "$STUDY_ROOT/test" test

# Stop only the disposable local study cluster after collecting the outputs.
pg_ctl -D "$STUDY_ROOT/cluster" -w stop
```

The retrieval program rejects a DSN with password, service, TCP/host address or other routing options. It independently checks PostgreSQL major 16, the exact Unix socket directory, disabled TCP listening, pgvector availability, and database names limited to the standard PostgreSQL catalog plus earlier study-created databases. It creates one separate database per fictional case. Existing study outputs are preserved. A fresh output directory outside the candidate checkout must have owner-only permissions (the MCP verifies policy ownership and mode). WSL's native Linux filesystem is preferable to a Windows mount. The example runs entirely on fictional data and local assets over a dedicated Unix socket.

Each split emits `results.jsonl`, one row per question with A/B/C/E lists, all gate-verified IDs, signals, timings and MCP call counts. `run-audit.json` records model and input hashes, split and case/question counts, cluster assertions, retrieval/gate protocol, per-case setup evidence and completion. Per-case subdirectories contain exact synthetic originals and manifests, the approved policy, `case-audit.json`, `gate-outcomes.json`, `mcp-trace.jsonl` and `mcp-stderr.log`. The trace contains real SDK initialization, catalog discovery, tool arguments, full responses, error flags and call timing. These artifacts allow independent reproduction and verification without the gold labels during retrieval.

Question timings record actual elapsed wall-clock phases. A times its FTS query, B times embedding the question plus the pgvector query, C records fusion-only and A+B+fusion total time, and E includes question-context navigation, optional investigation and all per-source drill-down calls. The case-level database setup, embedding indexing, guide, overview, server startup and claim-gate precompute have separate timings. These are small-case local workflow measurements. Steady-state deployment throughput, peak concurrency and answer-generation latency remain outside their measurement scope. C's combined timing reflects two baselines being executed sequentially here.
