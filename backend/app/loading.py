"""Turn an uploaded file into LangChain documents, one per page."""

import io
from collections.abc import Iterator
from pathlib import PurePosixPath, PureWindowsPath

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document
from pypdf import PdfReader
from pypdf.errors import PyPdfError

KINDS = {".pdf": "pdf", ".md": "markdown", ".markdown": "markdown", ".txt": "text"}


class UnreadableDocument(ValueError):
    """The file cannot be used. The message is written for the person uploading it."""


def clean_filename(name: str) -> str:
    """Drop any folder part a browser or client might send."""
    return PurePosixPath(PureWindowsPath(name).name).name.replace("\x00", "")[:255]


def kind_of(filename: str) -> str:
    kind = KINDS.get(PurePosixPath(filename).suffix.lower())
    if kind is None:
        raise UnreadableDocument("Only PDF, Markdown (.md) and text (.txt) files are supported.")
    return kind


def _clean(text: str) -> str:
    # PostgreSQL text columns cannot store NUL characters, which some PDFs contain.
    return text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")


class PdfLoader(BaseLoader):
    def __init__(self, data: bytes) -> None:
        self._data = data

    def lazy_load(self) -> Iterator[Document]:
        try:
            reader = PdfReader(io.BytesIO(self._data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise UnreadableDocument("This PDF is password protected.")
            for number, page in enumerate(reader.pages, start=1):
                yield Document(_clean(page.extract_text() or ""), metadata={"page_number": number})
        except (PyPdfError, ValueError, KeyError, TypeError, AttributeError) as error:
            if isinstance(error, UnreadableDocument):
                raise
            raise UnreadableDocument("This PDF is damaged and could not be read.") from error


class TextLoader(BaseLoader):
    def __init__(self, data: bytes) -> None:
        self._data = data

    def lazy_load(self) -> Iterator[Document]:
        try:
            text = self._data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise UnreadableDocument("This file is not UTF-8 text.") from error
        yield Document(_clean(text), metadata={"page_number": 1})


def load_pages(kind: str, data: bytes) -> list[Document]:
    pages = (PdfLoader(data) if kind == "pdf" else TextLoader(data)).load()
    if not any(page.page_content.strip() for page in pages):
        raise UnreadableDocument(
            "No text found. If this is a scanned PDF, run it through text recognition (OCR) first."
            if kind == "pdf"
            else "This file is empty."
        )
    return pages
