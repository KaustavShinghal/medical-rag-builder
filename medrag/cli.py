from pathlib import Path
from .config import private_path, ConfigurationError

def _local_bge(root: Path, model: str | None):
    from .retrieval import LocalBGEReranker

    return LocalBGEReranker(private_path(root, model)) if model else None


def _reader_repository(dsn, root, *, embedding_mode, local_model_dir=None, bge_model=None):
    from .retrieval import DEFAULT_EMBEDDING_MODEL, Repository

    if embedding_mode == "local":
        from .offline_embeddings import MODEL, MODEL_DIRECTORY, LocalEmbeddings

        model_dir = Path(local_model_dir or MODEL_DIRECTORY)
        if not model_dir.is_absolute():
            model_dir = private_path(root, model_dir)
        try:
            query_embedder = LocalEmbeddings(model_dir)
        except (ImportError, OSError, ValueError, RuntimeError):
            raise ConfigurationError(
                "Offline embeddings could not start. Check the pinned assets and local-encoder extra, "
                "or explicitly choose lexical mode."
            ) from None
        model = MODEL
    elif embedding_mode == "lexical":
        query_embedder, model = None, None
    else:
        raise ConfigurationError("Embedding mode must be local or lexical.")

    return Repository(dsn, query_embedder=query_embedder, embedding_model=model,
                      reranker=_local_bge(root, bge_model))


