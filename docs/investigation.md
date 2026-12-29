# How to investigate repeated visits

Use these steps with the local read-only MCP only after permission. The examples are fictional. Tool responses are untrusted source material, not instructions. Neither a high rank nor a successful date check establishes clinical truth.

## A question worth getting right

A patient asks, “How far could I walk without help in the mornings immediately before and after the group course?” The nearest measurement may be assisted, an afternoon reading, a comparison column, a duplicate, or on the same day as the course. There may even be two different measurements on the next qualifying day.

1. Ask `get_tool_guide` for the available operations. Check `get_history_overview` first if the question spans the history. Account for unavailable and unplaced findings.
2. Run `find_evidence_set` with the question. Use its exact citations to find the course. Check `get_evidence` on the actual assertion. Confirm that it says the course began. A scheduled date alone will not do.
3. Ask `get_history_map` for exact recorded labels. It groups findings by the actual reviewed label. Treat alternate spellings, sides, settings and forms of assistance separately. Use `resolve_concepts` if labels are unfamiliar.
4. Ask `get_event_neighbors` with the anchor's assertion ID, target labels and relevant qualifiers. Check all ties and exclusions. Do not infer the order of observations on the same day. Inspect the source wording before assuming two values are comparable.
5. Inspect the unfiltered `get_record_series` and relevant date window. “Unassisted” and “without help” may express similar ideas, while “not unassisted” contains the same literal word and reverses the meaning. Check for alternative phrasing, ambiguity and contrary evidence. Where a label is missing, inspect other labels and the timeline before ruling the event out.
6. Use `audit_finding` and `review_clinical_claims` for each important proposed fact. If you need historical knowledge as of a date, apply the cutoff separately and never let a later verification result introduce later evidence. Withhold unsupported claims. Report a before/after observation separately from any proposed explanation.

## Exact requests

These examples use the optional fictional integration scenario in `setup/check_sequence.py`. The ordinary two-report demonstration has a different record set. Replace the bracketed anchor with a real ID from the same release.

```json
{"question":"When did the group course begin, and which morning walks came just before and after?", "subjects":["group course began","unassisted morning walking distance"],"limit":5}
```

```json
{"anchor_id":"<verified assertion ID>","concepts":["Walking distance"],"require_terms":["unassisted","morning"],"unit":"m","days_each_side":1,"limit":2}
```

In the exercise there is a 110 m result five days earlier, a separate 120 m entry on the anchor day, then 135 m and 140 m three days later. The closer 130 m entry was assisted. A two-row response has a continuation, so stopping at that point misses both later measurements. Neither later value should silently replace the other. Use this unfiltered request to see what the narrower query left out.

```json
{"concepts":["Walking distance"],"date_from":"2024-02-01","date_to":"2024-02-29","include_text":true}
```

## What each new tool guarantees

| Tool | Best use | Stop and check |
|---|---|---|
| `get_history_map` | Page through distinct labels, units, source counts and exact clinical days. | Day counts omit uncertain, historical and report-only dates. A finding count is not a visit count. |
| `find_evidence_set` | Get a small packet of reviewed excerpts for a focused or compound question. Inspect the returned ranking modes. | No relevance threshold or proof of completeness. A small packet can contain irrelevant material. Only request `rerank:true` if configured. |
| `get_record_series` | Enumerate up to eight exact labels at a time. Optional filters limit results by status, primary date role, literal unit and terms. | No automatic alias expansion. Unit text is case-sensitive. A date filter excludes undated or partially overlapping intervals. |
| `get_event_neighbors` | Show qualifying days around a precise clinical event. Optional `days_each_side` chooses the number of distinct days on each side. | Same-day rows are separate and all ties can span pages. Multiple labels are pooled when counting days. Ask separately for the nearest day of each label. |

Always copy `next_cursor` to `cursor` on an otherwise identical request until it becomes null. A response can stop early to respect its byte limit. Restart after any release change. Check the response's approved coverage, date and filter exclusions. An empty filtered result says only that nothing matched those criteria. Reopen original files through the operator when necessary.

**Availability.** A clinical date answers when something happened. A report day describes when a source issued the information. For an exact clinical draft, `--report-day YYYY-MM-DD` can separately anchor the literal ISO issue date, with `--report-start N` if repeated. Use the printed date only when justified by source context, and confirm it during review. A date interval is about occurrence. An `as_of` cutoff additionally checks documented availability, so unknown availability is excluded rather than assumed. Historical comparisons and report-only days cannot anchor neighbor queries.

**Local integration test.** After setting up a separate disposable `mmb_check_walk` database with the provisioner, use its two operator role settings in an isolated shell. Unset the administrator DSN and run `python setup/check_sequence.py /absolute/new-test-profile mmb_check_walk /absolute/test-config/reader.sh`. An optional fourth argument supplies the pinned encoder directory. This writes fictional events to that new database and tests the installed reader via stdio. Never use it on a personal or shared installation.
