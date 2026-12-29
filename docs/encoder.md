# Optional offline semantic search

The default local profile uses exact text matching. A dedicated PostgreSQL installation can run the MCP with lexical retrieval alone. For semantic search install `.[mcp,encoder]` in a clean Python 3.12 environment and place two inspected files from the [BGE small English v1.5 model repository](https://huggingface.co/BAAI/bge-small-en-v1.5) in a separate local directory. Review the model card and terms. No weights are in this distribution.

| File in your directory | Source in model repository | Required SHA-256 |
|---|---|---|
| model.onnx | onnx/model.onnx | `828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35` |
| tokenizer.json | tokenizer.json | `d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66` |

Use actual regular files, not symbolic links or text pointers. The adapter checks both hashes and refuses changed assets. The tested model tag uses [revision 5c38ec7c405ec4b44b94cc5a9bb96e735b38267a](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a). The two SHA-256 values above determine compatibility. For the real installation use a private location outside the package. Recheck available space and model terms before downloading. No record text is sent to the model repository.

Follow [the operator guide](operator.md) with `--encoder-dir /absolute/path/to/pinned-folder` when publishing. The operator indexes approved spans. A search can combine lexical matches, aliases and local vectors. Ask for the actual search modes and authorized vector hit count. A zero hit count provides no evidence of a vector match. The optional cross-encoder is outside the standard setup and the original experiment. Only the X condition in the revised comparison used it.

The experiment stores one complete fictional excerpt per reading. Its lookup trials do not measure the effect of longer, mixed-content source pages. Cross-language and specialist vocabulary require separate validation.

## Optional local second pass

The [BGE reranker base release](https://huggingface.co/BAAI/bge-reranker-base/tree/2cfc18c9415c912f9d8155881c133215df768a70) is experimental. Install no extra remote code. The `encoder` Python extra and these two local assets are needed. Put them in a **different** absolute directory from the small embedding model. Verify by byte digest before use. No model files are distributed in this kit.

| Local name | Source path | SHA-256 |
|---|---|---|
| model.onnx | onnx/model.onnx | `15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b` |
| tokenizer.json | tokenizer.json | `9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e` |

After publishing with the local encoder, append `--reranker-dir /absolute/local/reranker` to the operator's `serve` command or supply that directory as the final positional argument to `setup/reader.py` after its reader file. The server checks both files. A client still has to request `rerank: true` on `find_evidence_set`. Leave the larger model disabled unless testing it on representative records. It requires about 1.13 GB on disk plus runtime memory. The revised test observed six gains but seven regressions at five passages. Review the actual modes, truncation and count fields. Local-only lexical mode does not require either set of weights.
