"""HTTP API. Endpoints are plain functions: FastAPI runs them in a thread pool,
which suits blocking database calls and CPU-bound embedding."""

import json
from collections.abc import Iterator
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from .answering import answer, build_model
from .config import Settings
from .db import local_database_url, migrate, open_pool
from .embeddings import LocalEmbeddings, LocalReranker
from .ingest import DOCUMENT_COLUMNS, DuplicateDocument, ingest
from .loading import UnreadableDocument
from .retrieval import PassageRetriever, Rerank


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def to_sse(events: Iterator[tuple[str, dict]]) -> Iterator[str]:
    for name, data in events:
        yield f"event: {name}\ndata: {json.dumps(jsonable_encoder(data))}\n\n"


def create_app(
    settings: Settings | None = None,
    embeddings: Embeddings | None = None,
    rerank: Rerank | None = None,
    model: BaseChatModel | None = None,
) -> FastAPI:
    """Build the app. Tests pass in fakes for the three models."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        url = settings.database_url or local_database_url()
        migrate(url, settings)
        app.state.embeddings = embeddings or LocalEmbeddings(settings)
        app.state.rerank = rerank or LocalReranker(settings)
        app.state.model = model or build_model(settings)
        with open_pool(url) as pool:
            app.state.pool = pool
            yield

    app = FastAPI(title="Citeback", lifespan=lifespan)

    def pool_of(request: Request) -> ConnectionPool:
        return request.app.state.pool

    @app.get("/api/health")
    def health(request: Request) -> dict:
        with pool_of(request).connection() as conn:
            conn.execute("SELECT 1")
        return {
            "status": "ok",
            "can_answer": request.app.state.model is not None,
            "model": settings.groq_model,
            "max_upload_mb": settings.max_upload_mb,
        }

    @app.get("/api/documents")
    def list_documents(request: Request) -> list[dict]:
        with pool_of(request).connection() as conn:
            return conn.execute(
                f"SELECT {DOCUMENT_COLUMNS} FROM documents ORDER BY created_at DESC, filename"
            ).fetchall()

    @app.post("/api/documents", status_code=201)
    def upload_document(request: Request, file: UploadFile) -> dict:
        limit = settings.max_upload_mb * 1024 * 1024
        data = file.file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, f"Files can be at most {settings.max_upload_mb} MB.")
        try:
            return ingest(
                pool_of(request),
                request.app.state.embeddings,
                file.filename or "",
                data,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )
        except DuplicateDocument as error:
            raise HTTPException(409, str(error)) from error
        except UnreadableDocument as error:
            raise HTTPException(422, str(error)) from error

    @app.delete("/api/documents/{document_id}", status_code=204)
    def delete_document(request: Request, document_id: UUID) -> None:
        with pool_of(request).connection() as conn:
            deleted = conn.execute("DELETE FROM documents WHERE id = %s", (document_id,)).rowcount
        if not deleted:
            raise HTTPException(404, "This document no longer exists.")

    @app.get("/api/passages/{passage_id}")
    def get_passage(request: Request, passage_id: int) -> dict:
        """The whole page a passage came from, and where the passage sits in it."""
        with pool_of(request).connection() as conn:
            row = conn.execute(
                """SELECT c.id, d.filename, d.kind, d.page_count, c.page_number,
                          c.start_char, c.end_char, p.content AS page_content
                   FROM chunks c
                   JOIN documents d ON d.id = c.document_id
                   JOIN pages p USING (document_id, page_number)
                   WHERE c.id = %s""",
                (passage_id,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, "The document this passage came from was deleted.")
        return row

    @app.post("/api/ask")
    def ask(request: Request, body: Question) -> StreamingResponse:
        retriever = PassageRetriever(
            pool=pool_of(request),
            embeddings=request.app.state.embeddings,
            mode=settings.retrieval_mode,
            k=settings.top_k,
            rerank=request.app.state.rerank,
        )
        passages = retriever.invoke(body.question)
        events = answer(body.question, passages, request.app.state.model, settings.min_relevance)
        return StreamingResponse(
            to_sse(events),
            media_type="text/event-stream",
            # Tells nginx not to buffer, otherwise the answer arrives all at once.
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app
