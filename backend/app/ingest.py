"""Split a document into chunks, embed them, and store everything in one transaction."""

import hashlib

import numpy as np
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import Language, RecursiveCharacterTextSplitter
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool

from .loading import clean_filename, kind_of, load_pages

DOCUMENT_COLUMNS = "id, filename, kind, size_bytes, page_count, chunk_count, created_at"


class DuplicateDocument(ValueError):
    pass


def split_pages(
    pages: list[Document], kind: str, chunk_size: int, chunk_overlap: int
) -> list[Document]:
    """Split each page on its own, so every chunk belongs to exactly one page.

    add_start_index records where a chunk starts in its page. That offset is what
    lets the UI highlight the cited passage.
    """
    options = {
        "chunk_size": chunk_size,
        "chunk_overlap": chunk_overlap,
        "add_start_index": True,
    }
    if kind == "markdown":
        splitter = RecursiveCharacterTextSplitter.from_language(Language.MARKDOWN, **options)
    else:
        splitter = RecursiveCharacterTextSplitter(**options)
    return splitter.split_documents(pages)


def ingest(
    pool: ConnectionPool,
    embeddings: Embeddings,
    filename: str,
    data: bytes,
    *,
    chunk_size: int,
    chunk_overlap: int,
) -> dict:
    filename = clean_filename(filename)
    kind = kind_of(filename)
    digest = hashlib.sha256(data).hexdigest()

    # Checked before the slow work. The UNIQUE constraint still covers two
    # identical uploads that arrive at the same moment.
    with pool.connection() as conn:
        if conn.execute("SELECT 1 FROM documents WHERE sha256 = %s", (digest,)).fetchone():
            raise DuplicateDocument("This file has already been uploaded.")

    pages = load_pages(kind, data)
    chunks = split_pages(pages, kind, chunk_size, chunk_overlap)
    vectors = embeddings.embed_documents([chunk.page_content for chunk in chunks])

    try:
        with pool.connection() as conn, conn.cursor() as cur:
            document = cur.execute(
                f"""INSERT INTO documents
                        (filename, kind, sha256, size_bytes, page_count, chunk_count)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING {DOCUMENT_COLUMNS}""",
                (filename, kind, digest, len(data), len(pages), len(chunks)),
            ).fetchone()
            cur.executemany(
                "INSERT INTO pages (document_id, page_number, content) VALUES (%s, %s, %s)",
                [(document["id"], p.metadata["page_number"], p.page_content) for p in pages],
            )
            cur.executemany(
                """INSERT INTO chunks
                       (document_id, page_number, start_char, end_char, content, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    (
                        document["id"],
                        chunk.metadata["page_number"],
                        chunk.metadata["start_index"],
                        chunk.metadata["start_index"] + len(chunk.page_content),
                        chunk.page_content,
                        np.array(vector, dtype=np.float32),
                    )
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ],
            )
    except UniqueViolation as error:
        raise DuplicateDocument("This file has already been uploaded.") from error
    return document
