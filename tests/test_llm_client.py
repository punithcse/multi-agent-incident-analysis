"""Check the real OpenRouter client against a local server that always fails."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.agents.llm import load_models


@pytest.fixture
def failing_server():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            requests.append(self.path)
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", requests
    server.shutdown()
    server.server_close()


def test_server_error_is_not_retried(monkeypatch, failing_server):
    url, requests = failing_server
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    monkeypatch.setenv("OPENROUTER_MODEL", "example/model")
    monkeypatch.setenv("OPENROUTER_API_BASE", url)
    classifier, _ = load_models()

    with pytest.raises(Exception):  # noqa: B017 - the SDK error type does not matter here
        classifier.invoke("hello")

    assert len(requests) == 1
