# Additional local challenge

This is exploratory work after the original experiment was scored. It does not alter the primary comparison. A source-label shortcut identified in review motivated an independent question author who was given the input contract, the ranking harness and a request for repeated concepts, indirect wording and multi-document questions. The author was not given any original cases, answer keys, recorded scores or examples from the main experiment.

Before obtaining extension rankings, we fixed eight new fictional histories with five questions each. The principal diagnostic is complete required-source coverage within the first five positions. We also report coverage at two (a packet that cannot contain three sources), mean question-level fraction of required sources surfaced at five, and counts by question type. We run the same four ranking algorithms and reader permissions as in the main comparison. No reading model, no answers, no new paid requests. Compare literal concept matching without truncation as a deliberately simple, variable-size reference, and the union of the first five hybrid and first five tool results as an extra-cost diagnostic with a maximum budget of ten. They are outside the equal-budget comparison. Author-defined evidence sets are provisional. A miss can reflect an ambiguous question or key. No results are used to tune or filter this challenge.

The other two follow-ups are retrospective. Run `python -B evaluation/diagnostics.py` to check the original study's exact concept shortcut and the contribution of fallback. Run `python -B evaluation/adaptive.py` for the saved-response retry policies.

## Reproduction

Run `python -B evaluation/stress_score.py` for the released rankings. Generate the sets anew with `python -B evaluation/stress.py NEW_DIRECTORY`. For fresh retrieval feed only that directory's cases file to the same isolated test server as the original experiment, via `python evaluation/retrieve.py NEW_DIRECTORY/cases.json FRESH_OUTPUT test`. Compare with `python -B evaluation/stress_score.py FRESH_OUTPUT/results.jsonl`. See [challenge design](design.md) for the distribution. The original author's SHA256SUMS.txt is transcribed below.

```
f67c099889bdde3483c3a44a75f0130c497952390709fc004c08e0aa26f2eef0  stress.py
c88add7c3b24b75371674e154b339d622b4407c8f63509b711b45235c702915a  design.md
dd8f1b49ab6b55773ca832a4fd15e7f0a38815479af2a70690dc508ff75f7715  cases.json
009dec4cb14b790a93c525905b329dad405b07f4231964bf41e4d3ee2da6e94f  gold.json
```
