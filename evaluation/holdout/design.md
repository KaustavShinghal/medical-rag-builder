# Fictional longitudinal evidence retrieval holdout

## Scope

All subjects, encounters, results and questions were written for this test. No real records, patient histories or private examples were used. The task is selecting sources for factual questions about a single chart. The material offers no medical guidance.

The 12 independent profiles contain 348 excerpts across 2010 to 2025. Individual profiles have 26 to 38 documents. Each has one dated record explicitly about another person with approval set to false and one approved excerpt with an unknown date. This leaves 324 dated, eligible sources. Each profile has one historical date, repeated topics and records from several years.

The 60 questions have 145 required citation occurrences. Sixteen need one source, thirteen need two, twenty-one need three and ten need four. Questions within each profile may draw on the same event.

## Running blind

Use cases.json for retrieval. Give each request the documents of its own case and only its current question. The fixed eligibility rule is to use approved, dated documents belonging to the subject. Every question is open-ended. The options array is deliberately empty.

Keep gold.json and generator.py away from retrieval, prompt construction, parameter selection and answer generation. Both contain answer information. Freeze predictions before opening the answer key. The key joins on case_id and qid. Any tuning on these results makes subsequent runs development comparisons. A fresh independent set would then be needed for another blind test.

Opaque IDs are stable digests of private authoring labels. Cases, documents and questions are independently ordered by their IDs. Display order does not encode chronology or relevance. The status field records that an excerpt was documented. It conveys no assertion about ongoing treatment or present illness.

## Evidence rules

The ISO date at the start of an excerpt is its indexing date. A historical date represents when a past event was recalled to have happened. A report about an earlier period remains indexed by its own date. The year of an earlier event mentioned in passing does not change the index date. Date ranges include both endpoints. Undated material cannot establish recency or membership in a period.

Each subject has one request of each kind.

- Routine lookup asks for a fact from one qualifying record.
- Multi-topic requests require separate facts across distinct documents.
- Filtered sequences include every qualifying entry in the specified period. Laterality, collection quality, recording method or another explicit constraint determines membership.
- Before and after requests include the reference event itself and the specified number of nearest qualifying records on either side, ordered by date. Intervening visits on unrelated topics do not count.
- Paraphrases use ordinary language for function, activities or equipment. The cited excerpts directly support the requested facts.

The key lists the minimal positive evidence. A distractor used only to eliminate an alternative is excluded. The author reviewed the questions, supporting text and candidate alternatives for each profile. The build also checks unique textual anchors, complete filtered series and independently selected chronological neighbours against manually specified labels. These checks are author-side consistency tests. They do not establish independent clinical validation.

## Interpreting results

For evidence retrieval, compare predicted citation IDs as sets within each question. Report exact set matches and precision and recall at a declared retrieval depth, alongside any citations to ineligible or foreign records. Depth below four can make complete retrieval impossible for some items. Break down results by task and retain the profile as the grouping unit when assessing uncertainty. Correct temporal ordering and factual answer quality can be assessed separately.

The small, hand-authored, English-only corpus uses clear excerpts, a single primary date and explicit metadata. It cannot establish performance on real documents, noisy OCR, conflicting patient identity, medical reasoning or situations requiring abstention.

## Reproducibility

Use Python 3.12 with the standard library. Run `python -B generator.py --verify` for a read-only comparison of both regenerated JSON byte streams and all four frozen SHA-256 digests. The command `python -B generator.py` rebuilds both JSON files and replaces the checksum manifest. Preserve an independent copy of the original manifest for comparisons across revisions.

SHA256SUMS.txt covers cases.json, gold.json, design.md and generator.py. JSON files use ASCII with LF endings and no byte-order mark. No network, external dataset, model invocation or random seed is required.
