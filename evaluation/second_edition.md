# Second edition · reproducibility note

Use Python 3.12 and the **complete source kit**. From the extracted root:

```sh
python -B evaluation/check.py
python -B evaluation/next_score.py
```

The first script checks the original study and its preserved source versions. The second regenerates both fictional challenges in temporary storage, verifies the second freeze and recomputes Tables 15–17, including individual task counts, profile resampling, timing, and exact source agreement. Neither submits requests. Open [the evidence lab](../website/lab.html) to inspect the first five passages and full eligible timeline for each question.

## What is frozen

The first 25-tool evaluation used the original two modules in `evaluation/frozen/`. All remaining engine files that were in the first freeze are checked at their original relative locations. The new product also has operator features outside that freeze. The first model study used a later correction to its full-context subset ID code, as explained in [the original protocol](PROTOCOL.md) and freeze-amendment.json.

For the second comparison, [next_protocol.md](next_protocol.md) and [next_freeze.json](next_freeze.json) record the comparison plan, inputs, rankers and retrieval code. The gold file and question text were created independently of the ranking implementation. The ranking code and analysis plan were fixed before running the holdout. Statistical analysis code was written separately, after the runs began. This was an internal freeze with no external registration.

[The unchanged author memo](holdout/design.md) describes a dated-only eligibility rule. **The executed protocol differed.** Twelve undated approved records remained searchable distractors. All six rankers searched 336 approved records, including these twelve, and the source key credits only the 324 dated approved records as possible positives. Each profile also has an excluded third-party record. None of those 12 records entered any scored packet. Undated material appeared among the first five for 9, 8, 8, 2, 12 and 14 of the 60 requests for A, B, C, E, R and X, respectively. This discrepancy is disclosed without rewriting the frozen inputs. The variable number of actual slots left for dated sources is a limitation.

The author's separate checksum manifest and generated JSON files are deliberately omitted from the repository. The `--verify` command described in the original memo assumes those files are present. Use `next_score.py` instead. To materialize a development copy, first copy only `evaluation/holdout/generator.py` and `design.md` to a fresh empty scratch directory. Running the copied generator writes both files and a checksum manifest in that directory. Keep the key and generator out of the search process.

## R and X

The database grants and original condition definitions are in [retrieval.md](retrieval.md). R and X operate on approved literals from the same snapshot. The methods enrich each passage with date and concept context for search. The calendar score is a soft hint. The ranking window is not a clinical chronology and its outputs are not verified conclusions.

- R combines normalized cosine similarity on the pinned BGE encoder with inverse-frequency weighted overlap, label and calendar hints. Multi-part queries can reserve an early result per fragment. This is a local rescore of eligible excerpts. It does not search the entire unreviewed page. The first query on each profile can incur passage encoding. Cached coordinates are process-local and bound to the snapshot.
- X uses the same features, plus the optional cross-encoder on up to 24 leading passages. It ran second and could reuse the earlier vectors. Signals, elapsed seconds and the exact source IDs are in the two next-*.jsonl files. Neither condition used a provider. Comparisons are operational. C does not have all the same metadata. E timings include separate evidence calls. Some benchmark work ran concurrently, so timings are indicative.
- The first eight-profile challenge had already been inspected and is a development comparison. The separate new set has twelve profiles. There is one exposure per profile for uncertainty resampling, with five dependent questions within each profile.

## Full local regeneration

1. Follow [the isolated cluster instructions](retrieval.md). Keep all test files on a private POSIX filesystem. Never use an operational database. Keep the fictional project and output directories separate. No existing personal data is required.
2. To recreate the original server exactly on a fresh tree, copy the current medrag folder to an empty baseline project, replace only the **copies** of local_mcp.py and mcp_catalog.py there with the two preserved files in evaluation/frozen, and copy the evaluation directory without data, keys or generators. The only harness scripts needed for the initial ranking process are retrieve.py and pg_study.py. The new operator-side modules are unused. Keep the regular installed environment and pinned local encoder available. Prepare a second working directory with the new medrag and the three scripts retrieve.py, pg_study.py and next_routes.py under evaluation.
3. Give each ranking process only cases.json. From the baseline copy, run `python evaluation/retrieve.py /absolute/cases.json /absolute/new-run test`. This creates new isolated databases, source bindings, permission grants and standard A, B, C and E rankings. Do not stop the dedicated test server yet.
4. In the revised tree use the **same** disposable cluster and encoder. Set MMB_LOCAL_RERANKER to the verified [reranker directory](../docs/encoder.md). Run `python evaluation/next_routes.py /absolute/new-run /absolute/cases.json /absolute/new-rankings.jsonl`. The client checks actual tool discovery, reader scope, eligibility, pagination and exact excerpt matches before saving R and X packets alongside the earlier rankings. The first eight-profile run instead uses stress.py to generate the earlier cases. Compare reruns separately and preserve the released measurements. The public script handles both cohorts.
5. To score a rerun without changing the release, pass the newly loaded arrays to `next_score.metrics(cases, gold, rows)` in a separate scoring process. Keep the answer key outside the retrieval environment. Shut down only the isolated study cluster after verification.

## Later assistant exercise

Four coding assistants used lexical-mode stdio via a scoped local broker. Each got five questions about each of three histories. The initial three-profile pilot was extended after a successful outcome. Instructions mentioned how to look up the series schema, and readers could select the actual calls. The 34 calls exclude schema/catalog discovery shortcuts. The published rows contain only source selections, tool names, assigned profiles and returned source IDs. For each profile the verification process matched the actual returned excerpts to the approved fictional documents. The released check can independently verify ID coverage and agreement with the author key. It cannot establish model attention, correctness of prose, chronological reasoning, or generalization to other data.

For a fresh trial assign case questions without documents, key, generator or earlier results. Grant access only to the corresponding fictional reader. Ask for the minimal complete citation set plus a concise answer. Preserve raw logs privately, freeze the selections and then compare them with the separate key. Never represent this later exercise as a head-to-head equal-budget model trial.
