"""Run the real LangChain Groq client against a local stand-in for Groq's API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from langchain_core.documents import Document

from app.answering import answer, build_model
from app.config import Settings


class GroqStandIn(BaseHTTPRequestHandler):
    status = 200
    seen: dict = {}

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        type(self).seen = json.loads(self.rfile.read(length))
        self.send_response(self.status)
        if self.status != 200:
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "refused"}}')
            return
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        deltas = [{"role": "assistant", "content": ""}, {"reasoning": "thinking"}]
        deltas += [{"content": part} for part in ["Ten ", "days ", "【1】", "."]]
        for delta in deltas:
            self._send({"delta": delta, "finish_reason": None})
        self._send({"delta": {}, "finish_reason": "stop"})
        self.wfile.write(b"data: [DONE]\n\n")

    def _send(self, choice):
        chunk = {
            "id": "1",
            "object": "chat.completion.chunk",
            "created": 0,
            "model": "stand-in",
            "choices": [{"index": 0, **choice}],
        }
        self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def groq_events(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), GroqStandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GROQ_API_BASE", f"http://127.0.0.1:{server.server_port}")

    def run(status=200):
        monkeypatch.setattr(GroqStandIn, "status", status)
        model = build_model(Settings(_env_file=None, groq_api_key="test-only"))
        passage = Document(
            "Refunds take ten days.",
            metadata={"filename": "policy.pdf", "page_number": 2, "relevance": 0.9},
        )
        return list(answer("How long do refunds take?", [passage], model, 0.5))

    yield run
    server.shutdown()


def test_streams_through_the_real_client(groq_events):
    events = groq_events()
    text = "".join(data["text"] for name, data in events if name == "token")
    # The model's reasoning is left out and its odd brackets are normalised.
    assert text == "Ten days [1]."
    assert events[-1] == ("done", {"status": "answered", "cited": [1]})

    sent = GroqStandIn.seen
    assert (sent["model"], sent["stream"]) == ("openai/gpt-oss-20b", True)
    assert sent["reasoning_effort"] == "medium"
    assert "[1] policy.pdf, page 2\nRefunds take ten days." in sent["messages"][1]["content"]


@pytest.mark.parametrize(
    ("status", "message"),
    [(401, "rejected the API key"), (404, "does not offer this model"), (400, "failed")],
)
def test_groq_errors_are_explained(groq_events, status, message):
    name, data = groq_events(status)[-1]
    assert name == "error"
    assert message in data["message"]
