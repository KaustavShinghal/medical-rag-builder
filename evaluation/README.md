# Reproduce the fictional study

From the repository root, use Python 3.12. Run these commands locally. They need only the standard library, include no network calls and do not touch a record database.

```sh
python -B evaluation/check.py
python -B evaluation/next_score.py
python -B evaluation/analyze.py
python -B evaluation/replay.py
python -B -m unittest discover -s evaluation -p test_evaluation.py
```

The [paper](../research/paper.pdf) and [protocol](PROTOCOL.md) define the comparisons. The [fixture guide](FICTIONAL_CASES.md) explains the authoring and invariants. [Retrieval methods](retrieval.md) specify the separate PostgreSQL run. The source tree contains the complete evaluation. The installable application wheel omits research and data files.

See [the revised evaluation](second_edition.md) for Tables 15–17, the new 60-question test and the later reader exercise. The original 25-tool study is preserved alongside the current software. The new four tools were added after the first experiments.

## What the offline checks prove

- `check.py` recreates the fictional cases and grading key and verifies the frozen file digests, including the recorded reader subset correction and a documentation pointer update. It rebuilds the exact reader request bodies and verifies hashes against the recorded rows. Independent code tallies successes, source coverage and token costs. It checks the controlled claim dispositions.
- `analyze.py` prints per-arm, per-stratum and paired results with denominators. In `paired`, the second arm is the right arm. Its difference and interval are counts on the matched denominator. A strict pass requires a correct option with exactly the expected visible citations. E and M additionally require dated verification. D is the ungated E draft. A false refusal may be the safest behavior given insufficient supplied evidence.
- `replay.py` reranks the same scores with 1,000 alternate tie orders, fixed seeds, several dense weights and fusion constants. This is an exploratory check after observing errors. It never changes raw outputs.
- The checks can verify internal consistency. They cannot independently certify a remote provider invoice, factual correctness in real medicine, or that a future model version will produce identical answers.

## Saved data

There are separate development and test rows in `data`. The retrieval files contain per-question rankings, timings, actual search signals and successful call counts. The answer files contain zero-based choices, ordered visible IDs, citations, usage, request digest and measured seconds. The case files contain one-time timings, permission-scope counts and discovered tools. `controls.jsonl` records the post hoc altered-claim study. Values marked human-confirmed in generated manifests are simulated roles for fixture testing. No clinical review took place. All record text is generated from the fictional source templates. The only additional model call was a storage probe. It used 271 input and 23 output tokens. One GET checked its stored answer. No reader retries occurred.

Run `python -B evaluation/generate.py NEW_EMPTY_DIRECTORY` to materialize the two JSON files in a new folder outside the project. Keep the answer file separate from any responder. File bytes can vary with platform line endings. The freeze used Windows JSON output. The offline checker normalizes this difference. Source identifiers are synthetic and have no relationship to real people.

## Replaying retrieval and readers

1. Use the isolated PostgreSQL 16 procedure in [retrieval.md](retrieval.md) on Linux. Never run it on a personal profile or general-purpose database. Provide the two hash-checked model assets described in [the encoder guide](../docs/encoder.md). Each history gets a separate database. Keep the cluster isolated and input and output directories distinct.
2. After the test ranking run and **before** stopping that disposable cluster, optionally run `python evaluation/controls.py TEST_OUTPUT CASES_JSON NEW_CONTROLS_JSONL`. It uses the disposable study reader to check original, wrong-role, wrong-date, status, source, current-status, value, unit and missing-identity proposals. No model call is involved.
3. `reader.jobs(cases, ranks)` constructs the ordered JSON request objects for a split. Run `python evaluation/packets.py test NEW_FILE.jsonl` to create them from the released rankings without sending them. For a new retrieval trial replace the ranking input using `--rankings PATH`. The body carries the exact schema, prompt, effort, output cap, storage choice and model used here. The arm and question ID are local bookkeeping. Send only the body if conducting a separately authorized study.
4. Regenerating model outputs is optional, external and paid. No submission code, private credential wrapper or raw response envelopes are distributed. Use a new, explicitly authorized synthetic project, check current prices and retention controls, reserve maximum cost before each attempt and retain unknown liabilities. Never substitute personal data into these stored requests. No prior consent travels with this kit.
5. The original comparison ran 40 development jobs followed by 540 test jobs. Test concurrency was five. Jobs were shuffled with seed 4081. Each received its own Standard request with explicit cache mode and no cache breakpoints. There were zero reported cache reads or writes and zero separately reported reasoning tokens. The provider returned the requested medium setting. No inference about internal model effort follows from the reported counters.

The post hoc controls and tie experiments were added after the primary run. The original five-passage comparison remained frozen. The secondary two-passage comparison was chosen after development and before held-out answers. No subsequent tuned replay replaces any original response.

## Exploratory retry analysis

Run `python -B evaluation/adaptive.py` to start with each recorded two-passage hybrid draft. On an empty citation list only, substitute the independently collected five-passage hybrid answer. Count both calls and their measured resource use. The script also reports three- and four-passage retrieval coverage. This is a retrospective simulation selected after scoring and requires no new requests. The constrained reader was explicitly told to return no citations if essential evidence was absent. The trigger can miss inadequate answers with plausible citations. Do not assume the timing sums predict a working service.

## The separate repeated-visit challenge

See [additional experiments](extension.md) for the independent cases and retrieval-only results. Run `python -B evaluation/diagnostics.py` for the original label shortcut and `python -B evaluation/stress_score.py` for the additional 40 questions. The latter regenerates only the new fictional sources and key in an isolated temporary directory, then checks the released rank lists. It also checks the separately recorded full timeline source sets. To repeat the exhaustive control against the disposable test cluster, run `python evaluation/timeline_probe.py EXTENSION_OUTPUT EXTENSION_CASES_JSON NEW_TIMELINE_JSONL` before stopping that cluster. A complete walk intentionally reads every approved row and checks each excerpt. It is not a competing five-passage method.

The scripts use [Apache 2.0](../LICENSE). See the [research license](../LICENSE-RESEARCH.md) for the fictional benchmark collections and original results.
