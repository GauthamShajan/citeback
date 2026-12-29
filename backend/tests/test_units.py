import pytest
from langchain_core.documents import Document

from app.answering import NOT_FOUND, cited_numbers, hold_back_marker
from app.config import Settings
from app.ingest import split_pages
from app.loading import UnreadableDocument, clean_filename, kind_of, load_pages
from app.retrieval import reciprocal_rank_fusion


def test_fusion_prefers_items_found_by_both_searches():
    assert reciprocal_rank_fusion([[1, 2, 3], [3, 4]])[0] == 3


def test_fusion_keeps_the_order_of_a_single_ranking():
    assert reciprocal_rank_fusion([[7, 5, 9]]) == [7, 5, 9]


def test_citations_are_ordered_unique_and_must_exist():
    assert cited_numbers("A [2]. B [1, 2]. C [9]. D [0].", passage_count=3) == [2, 1]
    assert cited_numbers("A [3†L1-L4].", passage_count=3) == [3]


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (["Hel", "lo"], ["Hel", "lo"]),
        # "NOT" could still become the marker, so it waits for the next token.
        (["NOT", " true"], ["NOT true"]),
        (["NOT_IN", "_DOCUMENTS"], [NOT_FOUND]),
        (["  ", "Yes"], ["  Yes"]),
        ([], []),
    ],
)
def test_marker_is_never_shown_in_pieces(tokens, expected):
    assert list(hold_back_marker(tokens)) == expected


@pytest.mark.parametrize("kind", ["markdown", "text"])
def test_chunk_offsets_point_at_the_exact_text(kind):
    # Repeated paragraphs would expose an offset found by searching from the start.
    text = "\n\n".join(f"# Part {i % 3}\n\n" + "The same sentence again. " * 30 for i in range(9))
    page = Document(text, metadata={"page_number": 1})
    chunks = split_pages([page], kind, chunk_size=300, chunk_overlap=60)
    starts = [c.metadata["start_index"] for c in chunks]
    assert len(chunks) > 9
    assert starts == sorted(starts)
    for chunk, start in zip(chunks, starts, strict=True):
        assert text[start : start + len(chunk.page_content)] == chunk.page_content


@pytest.mark.parametrize(
    ("sent", "kept"),
    [("..\\..\\secret.pdf", "secret.pdf"), ("/etc/notes.txt", "notes.txt"), ("a.md", "a.md")],
)
def test_filename_loses_its_folder(sent, kept):
    assert clean_filename(sent) == kept


def test_pdf_pages_keep_their_numbers(make_pdf):
    pages = load_pages("pdf", make_pdf("First page", "Second page"))
    assert [p.metadata["page_number"] for p in pages] == [1, 2]
    assert "Second page" in pages[1].page_content


def test_unusable_files_are_explained(make_pdf):
    with pytest.raises(UnreadableDocument, match="Only PDF"):
        kind_of("photo.png")
    with pytest.raises(UnreadableDocument, match="damaged"):
        load_pages("pdf", b"not a pdf")
    with pytest.raises(UnreadableDocument, match="scanned"):
        load_pages("pdf", make_pdf(""))
    with pytest.raises(UnreadableDocument, match="UTF-8"):
        load_pages("text", b"\xff\xfe\x00bad")
    with pytest.raises(UnreadableDocument, match="empty"):
        load_pages("text", b"  \n ")


def test_api_key_is_hidden_and_blank_means_missing():
    assert "abc123" not in repr(Settings(_env_file=None, groq_api_key="abc123"))
    assert Settings(_env_file=None, groq_api_key=" ").groq_api_key is None
