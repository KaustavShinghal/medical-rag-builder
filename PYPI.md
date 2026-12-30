# Medical RAG Builder

[Website](https://kaustavshinghal.github.io/medical-rag-builder/) · [Try the demo](https://kaustavshinghal.github.io/medical-rag-builder/#demo) · [Evidence lab](https://kaustavshinghal.github.io/medical-rag-builder/lab.html) · [Read the paper](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/research/paper.pdf) · [Setup](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/START_HERE.md)

Medical RAG Builder helps a person and a trusted reviewer organize medical records into a source-linked, reviewed history. It keeps the original evidence, identity decisions and review status in view so an assistant can investigate approved material without treating every extracted sentence as fact.

**RAG** means retrieval-augmented generation. An assistant looks up relevant evidence before composing an answer. With dated medical records, the difficult part is often finding the later page that changes what an earlier page means.

**See it work.** Open [the interactive example](https://kaustavshinghal.github.io/medical-rag-builder/#demo). An April measurement appears again in September. Switch between the pages to see why it counts once. Then replay an actual fictional study question and change how many passages the reader receives.

[Explore the 60-question evidence lab](https://kaustavshinghal.github.io/medical-rag-builder/lab.html) and switch between ranked passages and the complete fictional timeline. The second research edition tests the new approach against the preserved earlier system.

Read the [searchable setup guide](https://kaustavshinghal.github.io/medical-rag-builder/docs.html) or [research paper](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/research/paper.pdf). The paper includes a worked example and a technical appendix.

## First five minutes

Use a fresh Python 3.12 virtual environment. Choose a new, private folder for the fictional demo. Substitute an absolute Windows path on Windows.

```sh
python -m pip install medical-rag-builder==0.2.0
medical-memory doctor
medical-memory --profile /absolute/private/demo demo
medical-memory --profile /absolute/private/demo board
medical-memory --profile /absolute/private/demo query "sample marker"
```

The result cites page 1 of the April 10 fictional source and 42 fictional units. The repeat and unreviewed interpretation are withheld. The HTML board contains held information and is a private operator snapshot. Never post it in an issue.

To work from source, [download the release](https://github.com/KaustavShinghal/medical-rag-builder/releases/tag/v0.2.0), extract it and run `python -m pip install .` at its root. [PyPI package](https://pypi.org/project/medical-rag-builder/).

## Bring your own records

Use [the operator guide](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/operator.md) to preview an incoming folder, review text, scans and attribution, approve an exact field, attach a correction and verify a restored backup. For a numbered terminal walkthrough use `medical-memory-review --profile PATH`. The [guided workflow](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/guided.md) avoids copying long IDs. Scans can be read with [optional local OCR](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/ocr.md) or a transcript you supply. The ordinary ZIP backup is unencrypted. For a protected copy use [the encrypted backup workflow](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/protected-backup.md). Use a separate protected profile for each person and check where your assistant sends data.

Start with [START_HERE.md](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/START_HERE.md) for the fictional offline demonstration and a guided workflow. Read [PRIVACY.md](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/PRIVACY.md) before adding real records. The [assistant guide](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/assistant.md) describes the 29 tools and 16 task paths. [Troubleshooting](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/troubleshooting.md), [security](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/SECURITY.md), and [contributing](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/CONTRIBUTING.md) are also available. For an offline copy of the website, open `website/index.html` in the downloaded project.

The base local workflow is designed for Python 3.12 and does not require a paid model. Optional packages support PDFs, PostgreSQL and MCP, or a local encoder. A full MCP deployment needs a separately provisioned PostgreSQL database with pgvector and a compatible POSIX environment. Review any assistant client's handling of data before connecting it.

This is a record-review aid, not medical advice. An empty result cannot prove that a condition or event did not occur. A human must check identity, source wording, date and approval status. Consult a qualified clinician for medical decisions.

## Investigate repeated visits

Use [the sequence guide](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/docs/investigation.md) for questions such as “Which two measurements came before the switch, and what happened afterward?” Look up the dated reference event, inspect comparable observations on each side and keep multiple entries on a day visible. Verify source wording before drawing a conclusion.

## What the experiment found

On 120 held-out question instances from 12 fictional families, both approaches passed all items with five passages. With two passages the conventional hybrid route passed 114 and the MCP route passed 120. Dense retrieval alone also found every required source at two. The tool calls took more time. There was no clinical evaluation. Run `python -B evaluation/check.py` to [verify the study offline](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/evaluation/README.md) from the repository root.

## Repeated visits changed the result

In a separate challenge with eight new fictional histories and 40 questions, the conventional hybrid method surfaced every required source in its first five passages for 28 questions. The earlier fixed MCP route did so for 22. This was retrieval only. Paging through the entire approved timeline reached all 152 eligible entries. It did not determine which ones answered a question. A complete timeline is useful when a small search omits a critical visit.

In the [new test](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/evaluation/second_edition.md), the revised route retrieved complete evidence for 46 of 60 questions at five passages. The old route reached 27 and dense search alone reached 47. Four AI readers then matched the expected citation sets for all 60 questions with a much wider review. The tools returned 328 of the 336 approved passages across twelve histories. This measured source selection only. The larger reranker stays off by default.

Run `python -B evaluation/next_score.py` from the repository root to check the new results without a paid key.

## License and authorship

Built by [Kaustav Shinghal](https://github.com/KaustavShinghal). AI assistance is described in the manuscript. All examples and study histories are fictional.

- Original software, website code and evaluation scripts use [Apache 2.0](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/LICENSE).
- The paper, figures, fictional benchmark collections and original research results use [CC BY 4.0](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/LICENSE-RESEARCH.md) where applicable.
- See [component notices](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/THIRD_PARTY_NOTICES.md) and [how to cite the work](https://github.com/KaustavShinghal/medical-rag-builder/blob/v0.2.0/CITATION.cff).
