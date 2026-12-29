# Building a Source-Linked AI Memory System for Longitudinal Medical Records

[Read the manuscript](paper.pdf) · [Protocol](../evaluation/PROTOCOL.md) · [Reproduction instructions](../evaluation/README.md)

A search returned an order for a medicine and a note about a follow-up for something else. The report that the patient stopped the medicine came third. A reader given only two passages could reasonably say it did not know. In the fictional archive the answer was available all along.

At five passages, both the hybrid method and the tool route answered all 120 test instances with the exact required sources. At two, the hybrid method missed six. The tool route missed none, but simple dense retrieval also located all necessary records at two, and the tool route was slower. These are new, small, deliberately structured fictional histories. The scores do not predict clinical performance.

## Rebuild

The editable manuscript is `paper.tex` with its bibliography in `references.tex`. The four monochrome figures use `architecture.tex`, `depth.tex`, `paired.tex` and `technical.tex`. Keep all six files together. From a fresh copy of this folder, run `tectonic --untrusted paper.tex` with Tectonic 0.17.0 and a compatible standard bundle. The first run can fetch TeX packages and the TeX Gyre fonts. With the bundle already cached use `tectonic --untrusted --only-cached paper.tex`. There is no shell escape or external figure generator. Inspect the resulting PDF and any font warnings. Timestamps and PDF file digests may differ between compilations.

Read the paper as a research manuscript awaiting independent review. This copy has no publication identifier. Citations point to original papers and publisher records where available. The underlying question and response materials, executable checks and reader packet builder live in the evaluation folder. The synthetic scenarios are examples of evidence handling. They do not recommend medication or treatment.

## Repeated visits changed the result

In a separate challenge with eight new fictional histories and 40 questions, the conventional hybrid method surfaced every required source in its first five passages for 28 questions. The fixed MCP route did so for 22. This was retrieval only. Paging through the entire approved timeline reached all 152 eligible entries. It did not determine which ones answered a question. A complete timeline is useful when a small search omits a critical visit.

## Second edition

Read Sections 11–13 for the revision, its new 60-question test, the reranking decision and a wider source-selection exercise. The four AI readers returned all expected citation sets using nearly the entire searchable corpus. Their prose was not scored. Compare [the actual packets](../website/lab.html) and [the scoring instructions](../evaluation/second_edition.md). Results from the original 25-tool and revised 29-tool systems are labeled separately.

[Research license and suggested credit](../LICENSE-RESEARCH.md) · [Interactive evidence lab](https://kaustavshinghal.github.io/medical-rag-builder/lab.html)
