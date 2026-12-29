"""Database connection, schema setup, and the local PostgreSQL used without Docker."""

from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import BACKEND_DIR, Settings

SCHEMA = Path(__file__).with_name("schema.sql")


def local_database_url(data_dir: Path = BACKEND_DIR / ".localdb") -> str:
    """Start PostgreSQL from the pip package and return its URL.

    The server stops when this Python process exits; the data stays in data_dir.
    """
    try:
        import pixeltable_pgserver
    except ImportError as error:
        raise RuntimeError(
            'DATABASE_URL is empty. Set it, or run: pip install -e ".[dev]"'
        ) from error
    return pixeltable_pgserver.get_server(data_dir).get_uri()


def migrate(url: str, settings: Settings) -> None:
    """Create any missing tables, and refuse to mix embeddings from two models."""
    with psycopg.connect(url) as conn:
        conn.execute(SCHEMA.read_text("utf-8").format(embedding_dim=int(settings.embedding_dim)))
        conn.execute(
            "INSERT INTO app_meta VALUES ('embedding_model', %s) ON CONFLICT DO NOTHING",
            (settings.embedding_model,),
        )
        stored = conn.execute("SELECT value FROM app_meta WHERE key = 'embedding_model'").fetchone()
        if stored[0] != settings.embedding_model:
            raise RuntimeError(
                f"This database holds embeddings from {stored[0]}, but EMBEDDING_MODEL is "
                f"{settings.embedding_model}. Vectors from different models cannot be compared. "
                "Use an empty database or change the setting back."
            )


def open_pool(url: str) -> ConnectionPool:
    return ConnectionPool(
        url,
        min_size=1,
        max_size=10,
        kwargs={"row_factory": dict_row},
        configure=register_vector,
        open=True,
    )
