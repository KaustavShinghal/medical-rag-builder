# Fictional paired histories

These cases were written from scratch for a controlled reading exercise. All names
of findings, events, values and dates form invented combinations. They are unsuitable
for clinical decisions. No real records, external services or learned generator are
needed to reproduce the cases.

From this directory, run the following with a standard Python 3 installation.
Use a separate output folder outside the reader's context.

```
python -B generate.py OUTPUT_DIRECTORY
python -B -m unittest -v test_evaluation
```

## Design

| Split | Families | Histories | Questions | Changed | Stable | Two sources | Withhold |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 2 | 4 | 20 | 8 | 12 | 8 | 4 |
| Test | 12 | 24 | 120 | 48 | 72 | 48 | 24 |

Columns after Questions overlap. Counts refer to individual questions. Each
family has two matched histories with the same five prompts and option order.
One of eleven approved excerpts changes. All identifiers are reassigned, and
there is also one explicitly excluded third-party excerpt per history.
Two answers must change and three must stay stable. One stable answer withholds
an unsupported detail using a dated source. This includes filing dates that do
not establish when an undated diary entry was written. Each withholding target
is limited to the requested field and source.

Each test topic serves as the edited topic in three families. The four topics
are laboratory transcription and comparison, prescriptions and subsequent
reported use, planned investigations and completion, and provisional impressions
and subsequent conclusions. Both single-source and two-source tasks are included.
Development and test use disjoint concept names but share task patterns.
Option ordering uses fixed hash seeds selected for equal answer-position counts
within each split before any reader evaluation. Every position is correct 30
times in test and five times in development.

## Data separation and scoring

`cases.json` contains case identifiers, splits, documents and questions. A
document's text is one literal excerpt. Its metadata is for the retrieval
pipeline. Only approved evidence selected by an arm, citation handles, the
question and options belong in the reader context. Keep the other twin,
generator, tests and `gold.json` outside that context. Treat test families as
held out only if every choice of prompt and system configuration was frozen
before test evaluation.

`gold.json` is an array keyed by unique question identifier `qid`. Each row
also carries `case_id`, `family`, `split`, `twin`, `task`, `changed`, `refusal`,
zero-based `choice`, and a nonempty list of required document IDs in
`citations`. The refusal flag identifies the correct bounded withholding
option. That option still requires the evidence documenting the gap.

`score(row, answer, validated_ids)` expects exactly two fields, an integer
`choice` and a list of string `citations`. The output contains `correct` for
option accuracy, `exact_citations` for set equality without duplicates,
`validated` for coverage of all supplied citations by the external checks,
and `pass` for joint success. The caller must restrict validated IDs to evidence
shown for this question that passed the applicable evidence checks. Pass an
empty collection when no IDs are verified. Omitting the argument skips this
external check for offline use only. Report any skipped checks explicitly.

The independent unit is the family. For pair accuracy, match on family and task
and require both answers to pass. A stable pair of identical wrong responses
does not count as successful. Repeated templates, bounded options, short records,
and predetermined evidence sets restrict what can be inferred from the scores.
This design evaluates retrieval and constrained reading on these fixtures.
It cannot establish performance on open-ended clinical questions or other records.
