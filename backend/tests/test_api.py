import json

import pytest
from conftest import WordHashEmbeddings
from fastapi.testclient import TestClient

from app.db import migrate
from app.main import create_app

LEAVE = b"Employees receive twenty four days of paid leave each year."
PARKING = b"Visitors must park bicycles behind the north gate."


def upload(client, name="leave.txt", data=LEAVE):
    return client.post("/api/documents", files={"file": (name, data)})


def ask(client, question):
    """Ask a question and return the stream as a list of (event name, data)."""
    response = client.post("/api/ask", json={"question": question})
    assert response.status_code == 200
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def test_answer_streams_and_cites_the_right_passage(make_client):
    client = make_client("You get twenty four days [1].")
    upload(client)
    upload(client, "parking.txt", PARKING)

    events = ask(client, "How many days of paid leave do employees receive?")

    assert [name for name, _ in events][0] == "passages"
    first = events[0][1]["passages"][0]
    assert (first["number"], first["filename"]) == (1, "leave.txt")
    tokens = [data["text"] for name, data in events if name == "token"]
    assert len(tokens) > 1
    assert "".join(tokens) == "You get twenty four days [1]."
    assert events[-1] == ("done", {"status": "answered", "cited": [1]})


def test_unrelated_question_never_reaches_the_model(make_client):
    client = make_client("This reply must not appear [1].")
    upload(client)
    events = ask(client, "zebra quantum volcano")
    assert [name for name, _ in events] == ["passages", "done"]
    assert events[-1][1]["status"] == "not_found"


def test_model_can_say_the_passages_do_not_answer(make_client):
    client = make_client("NOT_IN_DOCUMENTS")
    upload(client)
    events = ask(client, "Do employees receive paid leave each century?")
    assert [name for name, _ in events] == ["passages", "done"]
    assert events[-1][1]["status"] == "not_found"


def test_answer_without_a_valid_citation_is_flagged(make_client):
    client = make_client("You get many days [8].")
    upload(client)
    events = ask(client, "How many days of paid leave do employees receive?")
    assert events[-1] == ("done", {"status": "uncited", "cited": []})


def test_without_a_key_passages_are_still_returned(make_client):
    client = make_client()
    upload(client)
    events = ask(client, "How many days of paid leave do employees receive?")
    assert events[0][1]["passages"][0]["filename"] == "leave.txt"
    assert events[-1][0] == "error"
    assert "GROQ_API_KEY" in events[-1][1]["message"]
    assert client.get("/api/health").json()["can_answer"] is False


def test_asking_with_no_documents(make_client):
    events = ask(make_client("unused"), "Anything?")
    assert events[-1] == ("done", {"status": "not_found", "cited": []})


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
def test_every_retrieval_mode_finds_the_passage(make_client, mode):
    client = make_client("Behind the gate [1].", retrieval_mode=mode)
    upload(client)
    upload(client, "parking.txt", PARKING)
    events = ask(client, "Where do visitors park bicycles?")
    assert events[0][1]["passages"][0]["filename"] == "parking.txt"


def test_reranking_overrules_the_search_order(settings):
    def prefer_parking(question, passages):
        return [9.0 if "gate" in passage else 2.0 for passage in passages]

    app = create_app(settings, WordHashEmbeddings(), prefer_parking)
    with TestClient(app) as client:
        upload(client)
        upload(client, "parking.txt", PARKING)
        found = ask(client, "How many days of paid leave do employees receive?")[0][1]["passages"]
    assert [p["filename"] for p in found] == ["parking.txt", "leave.txt"]


def test_passage_view_locates_the_passage_in_its_page(make_client, make_pdf):
    client = make_client("Yes [1].")
    pdf = make_pdf("Cover sheet", "Refunds take ten working days.")
    assert upload(client, "policy.pdf", pdf).json()["page_count"] == 2

    events = ask(client, "How many working days do refunds take?")
    passage = events[0][1]["passages"][0]
    page = client.get(f"/api/passages/{passage['id']}").json()

    assert (page["filename"], page["page_number"]) == ("policy.pdf", 2)
    assert page["page_content"][page["start_char"] : page["end_char"]] == passage["content"]


def test_deleting_a_document_removes_its_passages(make_client):
    client = make_client("unused")
    document = upload(client).json()
    passage = ask(client, "paid leave days")[0][1]["passages"][0]

    assert client.delete(f"/api/documents/{document['id']}").status_code == 204

    assert client.get("/api/documents").json() == []
    assert client.get(f"/api/passages/{passage['id']}").status_code == 404
    assert ask(client, "paid leave days")[0][1]["passages"] == []
    assert client.delete(f"/api/documents/{document['id']}").status_code == 404


def test_rejected_uploads(make_client):
    client = make_client(max_upload_mb=1)
    assert upload(client).status_code == 201
    assert upload(client, "same-content.txt").status_code == 409
    assert upload(client, "photo.png").status_code == 422
    assert upload(client, "big.txt", b"a" * (1024 * 1024 + 1)).status_code == 413
    assert len(client.get("/api/documents").json()) == 1


def test_changing_the_embedding_model_is_refused(settings):
    migrate(settings.database_url, settings)
    other = settings.model_copy(update={"embedding_model": "another/model"})
    with pytest.raises(RuntimeError, match="cannot be compared"):
        migrate(settings.database_url, other)
