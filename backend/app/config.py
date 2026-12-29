"""Settings, read from environment variables or the .env file in the repo root."""

from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent

RetrievalMode = Literal["vector", "keyword", "hybrid"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR.parent / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = ""

    # SecretStr prints as "**********", so the key cannot leak through a log line.
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-20b"

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    # The bge models were trained with this text in front of search queries, but not
    # in front of passages. Clear it when switching to another kind of model.
    query_prefix: str = "Represent this sentence for searching relevant passages: "
    # Re-orders the search results.
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    model_cache_dir: Path = BACKEND_DIR / ".models"

    chunk_size: int = 1000
    chunk_overlap: int = 200

    retrieval_mode: RetrievalMode = "hybrid"
    top_k: int = 5
    # Below this re-ranker score, a question counts as unrelated to the documents.
    # Chosen with backend/evals; a different RERANK_MODEL needs a different value.
    min_relevance: float = -7.5

    max_upload_mb: int = 20

    @field_validator("groq_api_key", mode="before")
    @classmethod
    def blank_key_means_no_key(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value
