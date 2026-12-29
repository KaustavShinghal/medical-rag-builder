# Fictional history retrieval stress test

This authored challenge tests retrieval of the minimum evidence needed to respond to a request. It does not evaluate medical reasoning, answer accuracy, or real records. The author read only the two supplied interface scripts and saw no rankings or other corpora. The requests and source key were written together, without a second annotator.

Each of eight independent histories contains 18 dated in-scope records, one in-scope undated fragment and one excluded record about someone else. Only dated in-scope records qualify for the key. A fixed shuffle determines display order and source IDs. Dates in the excerpts govern relative time. Numeric fields capture selected measurements with literal units. Narrative observations retain details in the excerpt.

Each history has one request in each category.

- **precision** selects a specific result among close alternatives.
- **paraphrase** uses everyday wording for a recorded detail.
- **pair** combines two topics or settings, sometimes with several values.
- **anchor** asks for an event date and one or more observations relative to it.
- **series** requests three filtered observations.

There are 16 single-source, 9 two-source and 15 three-source requests. The key treats citations as unordered sets. A complete retrieval requires every cited source in the chosen cutoff. Extra results can consume that budget. Report partial coverage separately from complete retrieval. Questions within a history share evidence and are dependent. This small purposive sample cannot estimate population performance.

Run `python -B stress.py NEW_DIRECTORY` with Python 3.12. File creation is exclusive. Only `cases.json` goes to retrieval, using the test split. Keep `gold.json` separate until rankings are fixed. The generator contains both definitions. SHA256SUMS.txt records the frozen generator, design, inputs and key.
