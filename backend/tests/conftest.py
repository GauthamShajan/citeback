"""Shared fixtures. Nothing here needs a Groq key, Docker, or a model download."""

import io
import os
import re
import zlib

import psycopg
import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from reportlab.pdfgen import canvas

from app.config import Settings
from app.db import local_database_url
from app.main import create_app


class WordHashEmbeddings(Embeddings):
    """Counts words into 384 buckets. Texts that share words get similar vectors."""

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * 384
        for word in re.findall(r"[a-z]+", text.lower()):
            vector[zlib.crc32(word.encode()) % 384] += 1.0
        return vector if any(vector) else [1.0] * 384

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]


def count_shared_words(question: str, passages: list[str]) -> list[float]:
    """Stands in for the re-ranker."""
    words = set(re.findall(r"[a-z]+", question.lower()))
    return [float(len(words & set(re.findall(r"[a-z]+", p.lower())))) for p in passages]


@pytest.fixture(scope="session")
def database_url(tmp_path_factory) -> str:
    return os.environ.get("TEST_DATABASE_URL") or local_database_url(tmp_path_factory.mktemp("pg"))


@pytest.fixture
def settings(database_url) -> Settings:
    with psycopg.connect(database_url) as conn:
        conn.execute("DROP TABLE IF EXISTS chunks, pages, documents, app_meta")
    # _env_file=None keeps a developer's real .env, and its key, out of the tests.
    return Settings(_env_file=None, database_url=database_url, groq_api_key=None, min_relevance=1.0)


@pytest.fixture
def make_client(settings):
    """Start the app with a language model that replies with the given text."""
    clients = []

    def start(reply: str | None = None, **overrides) -> TestClient:
        model = None
        if reply is not None:
            model = GenericFakeChatModel(messages=iter([AIMessage(reply)] * 5))
        app = create_app(
            settings.model_copy(update=overrides), WordHashEmbeddings(), count_shared_words, model
        )
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def make_pdf():
    def build(*pages: str) -> bytes:
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer)
        for page in pages:
            for line_number, line in enumerate(page.split("\n")):
                pdf.drawString(72, 760 - 16 * line_number, line)
            pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    return build
