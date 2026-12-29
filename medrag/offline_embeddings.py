"""Pinned CPU query encoder for the recovered offline vector index."""

from __future__ import annotations

from hashlib import file_digest
import os
from pathlib import Path


MODEL = "BAAI/bge-small-en-v1.5@5c38ec7:onnx-cls-overlap-v1"
MODEL_DIRECTORY = "models/bge-small-en-v1.5"
MODEL_HASH = "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"
TOKENIZER_HASH = "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
NATIVE_DIMENSIONS = 384
STORAGE_DIMENSIONS = 3072
MODEL_TOKEN_LIMIT = 512


def verified_files(folder: Path) -> tuple[Path, Path]:
    model = folder / "model.onnx"
    tokenizer = folder / "tokenizer.json"
    for path, expected in ((model, MODEL_HASH), (tokenizer, TOKENIZER_HASH)):
        if not path.is_file() or path.is_symlink():
            raise ValueError("An offline embedding asset is missing or is not a regular file.")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("The offline embedding assets do not match the pinned release.")
    return model, tokenizer


class LocalEmbeddings:
    def __init__(self, folder: Path):
        model, tokenizer = verified_files(folder)
        import numpy as np
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.pad_id = self.tokenizer.token_to_id("[PAD]")
        options = SessionOptions()
        options.intra_op_num_threads = max(1, min(os.cpu_count() or 1, 4))
        options.inter_op_num_threads = 1
        self.session = InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        self.inputs = {item.name for item in self.session.get_inputs()}
        if (self.pad_id is None or "input_ids" not in self.inputs
                or not self.inputs <= {"input_ids", "attention_mask", "token_type_ids"}):
            raise ValueError("Unexpected offline embedding model inputs.")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        np = self.np
        encodings = self.tokenizer.encode_batch(texts)
        lengths = [len(item.ids) for item in encodings]
        if max(lengths) > MODEL_TOKEN_LIMIT:
            raise ValueError("Input exceeds the offline embedding model token limit.")
        ids = np.full((len(texts), max(lengths)), self.pad_id, dtype=np.int64)
        mask = np.zeros_like(ids)
        types = np.zeros_like(ids)
        for index, item in enumerate(encodings):
            length = lengths[index]
            ids[index, :length] = item.ids
            mask[index, :length] = 1
            types[index, :length] = item.type_ids
        inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": types}
        output = self.session.run(None, {name: inputs[name] for name in self.inputs})[0]
        vectors = output[:, 0, :]
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if vectors.shape != (len(texts), NATIVE_DIMENSIONS) or not np.isfinite(vectors).all() or (norms == 0).any():
            raise ValueError("The offline encoder returned invalid embeddings.")
        # Preserve angles in the indexed vector space and its existing model tag.
        return np.pad(vectors / norms, ((0, 0), (0, STORAGE_DIMENSIONS - NATIVE_DIMENSIONS))).tolist()

    def __call__(self, query: str) -> list[float] | None:
        decorated = QUERY_PREFIX + query
        if len(self.tokenizer.encode(decorated).ids) > MODEL_TOKEN_LIMIT:
            return None
        return self.embed([decorated])[0]
