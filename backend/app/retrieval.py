"""Find the passages most likely to answer a question.

Two searches run against PostgreSQL. Vector search matches meaning, keyword search
matches exact terms such as setting names. Hybrid mode merges both rankings.
"""

import numpy as np
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from psycopg_pool import ConnectionPool
from pydantic import ConfigDict

from .config import RetrievalMode

# How many results each search contributes before merging.
CANDIDATES = 20

VECTOR_SEARCH = """
    SELECT id FROM chunks ORDER BY embedding <=> %(vector)s LIMIT %(limit)s
"""

# plainto_tsquery joins words with AND, so a full question would match almost
# nothing. Swapping AND for OR lets ts_rank favour chunks with more of the words.
KEYWORD_SEARCH = """
    WITH q AS (
        SELECT replace(plainto_tsquery('english', %(question)s)::text, '&', '|')::tsquery AS query
    )
    SELECT id FROM chunks, q
    WHERE search_text @@ q.query
    ORDER BY ts_rank(search_text, q.query, 1) DESC, id
    LIMIT %(limit)s
"""

FETCH = """
    SELECT c.id, c.document_id, d.filename, d.kind, c.page_number, c.start_char, c.end_char,
           c.content, 1 - (c.embedding <=> %(vector)s) AS similarity
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.id = ANY(%(ids)s)
"""


def reciprocal_rank_fusion(rankings: list[list[int]], constant: int = 60) -> list[int]:
    """Merge rankings by position: an item scores 1 / (constant + rank) in each list.

    Positions are used because cosine similarity and ts_rank are on different
    scales and cannot be added together. 60 is the value from the original paper.
    """
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (constant + rank)
    return sorted(scores, key=lambda item: -scores[item])


class PassageRetriever(BaseRetriever):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    pool: ConnectionPool
    embeddings: Embeddings
    mode: RetrievalMode = "hybrid"
    k: int = 5

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        params = {
            "vector": np.array(self.embeddings.embed_query(query), dtype=np.float32),
            "question": query,
            "limit": max(CANDIDATES, self.k),
        }
        searches = {
            "vector": [VECTOR_SEARCH],
            "keyword": [KEYWORD_SEARCH],
            "hybrid": [VECTOR_SEARCH, KEYWORD_SEARCH],
        }[self.mode]

        with self.pool.connection() as conn:
            rankings = [
                [row["id"] for row in conn.execute(sql, params).fetchall()] for sql in searches
            ]
            best = reciprocal_rank_fusion(rankings)[: self.k]
            rows = conn.execute(FETCH, {"vector": params["vector"], "ids": best}).fetchall()

        by_id = {row["id"]: row for row in rows}
        return [Document(by_id[i].pop("content"), metadata=by_id[i]) for i in best if i in by_id]
