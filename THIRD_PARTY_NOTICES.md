# Licenses and attribution

Medical RAG Builder combines software and a fictional research study. The following terms apply to the rights the author can grant.

| Material | License |
| --- | --- |
| Original application and website code, setup, software documentation, tests, demonstration examples, evaluation programs and generators | [Apache License 2.0](LICENSE) |
| Original manuscript, typesetting sources, figures, study documentation, fictional benchmark collections and recorded research results, including those displayed on the website | [Creative Commons Attribution 4.0 International](LICENSE-RESEARCH.md) |
| Embedded Instrument Sans font | [SIL Open Font License 1.1](website/OFL.txt) |

Third-party materials retain their own terms. Neither project license grants rights in personal records, third-party research, trademarks, models or provider services. No model weights are bundled. The reference list identifies the works cited in the manuscript.

## Dependencies installed separately

The standard-library demo runs with Python 3.12 (PSF license). The optional PDF extractor pypdf is BSD-3-Clause. Pillow, if installed, provides extra image-format checks under its own license. The optional Python dependencies include MCP, LlamaIndex core, pgvector-python, Pydantic, AnyIO and ONNX Runtime (MIT), Starlette and Uvicorn (BSD-3-Clause), tokenizers (Apache-2.0), NumPy (BSD-3-Clause and component notices), and Psycopg and its binary distribution (LGPL-3.0-only, with additional bundled-component notices). Hatchling and pytest are MIT-licensed build/test tools. The release does not redistribute dependency wheels. Each installed dependency and transitive component retains its own notices. Inspect the resolved environment before redistribution.

The database and extension are installed separately under their respective [PostgreSQL](https://www.postgresql.org/about/licence/) and [pgvector](https://github.com/pgvector/pgvector/blob/master/LICENSE) terms. The optional [BAAI BGE model](https://huggingface.co/BAAI/bge-small-en-v1.5) is listed as MIT. Verify the exact asset revision and terms before use. The manuscript uses Times-compatible text and Latin Modern mathematical and monospaced glyphs supplied by the TeX distribution under the applicable font terms. No standalone font or TeX files from those projects are redistributed.

The evaluation uses invented histories. Recorded outputs contain selections, synthetic identifiers, timings and usage measurements. The study used AI assistance as described in the manuscript. No service account, model subscription or credit is included. Any new provider requests are subject to the terms of the provider. The results measure evidence retrieval and selection. They establish no clinical validation or provider endorsement.

## Optional tools

The experimental [BAAI reranker](https://huggingface.co/BAAI/bge-reranker-base) is listed under MIT on the publisher's model card. It is not included. Confirm terms for the exact model files before acquisition. The optional software can invoke independently installed [Tesseract](https://github.com/tesseract-ocr/tesseract), [Poppler](https://poppler.freedesktop.org/) and [GnuPG](https://gnupg.org/). Their binaries and language packs are outside this distribution, licensed separately. No external tool executable or credential is embedded.
