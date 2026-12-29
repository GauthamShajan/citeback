"""The two local models: one finds candidate passages, the other re-orders them."""

from langchain_core.embeddings import Embeddings

from .config import Settings


class LocalEmbeddings(Embeddings):
    """Runs the model on the CPU with ONNX Runtime, so PyTorch is not needed."""

    def __init__(self, settings: Settings) -> None:
        from fastembed import TextEmbedding

        self._query_prefix = settings.query_prefix
        self._model = TextEmbedding(
            settings.embedding_model, cache_dir=str(settings.model_cache_dir)
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        # A small batch keeps memory low on laptops.
        return [vector.tolist() for vector in self._model.passage_embed(texts, batch_size=16)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(self._query_prefix + text))).tolist()


class LocalReranker:
    """Scores how well a passage answers a question. Higher is better, 0 is the middle.

    An embedding model reads the question and the passage separately. This model reads
    them together, which is more accurate but too slow to run on every passage.
    """

    def __init__(self, settings: Settings) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self._model = TextCrossEncoder(
            settings.rerank_model, cache_dir=str(settings.model_cache_dir)
        )

    def __call__(self, question: str, passages: list[str]) -> list[float]:
        return [float(score) for score in self._model.rerank(question, passages, batch_size=10)]
