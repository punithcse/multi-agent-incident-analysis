"""JIRA and Slack tests against a local stand-in server. Nothing leaves this computer."""

import base64
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from langgraph.types import Command

from app.graph.workflow import build_graph, start_analysis
from app.integrations.config import load_jira, load_slack
from app.integrations.jira import MAX_TICKETS, JiraClient, create_tickets
from app.integrations.slack import MAX_CHARS, SlackClient, build_message, send_summary
from app.schemas.models import Delivery, Incident, Remediation, RiskFlag, Severity

SECRET_PATH = "/services/T000/B000/example-only-secret"


class StandIn:
    """Behaves like the parts of JIRA and Slack that the app uses."""

    def __init__(self):
        self.requests = []
        self.open_tickets = {}  # label -> key
        self.status = {"search": 200, "create": 201, "slack": 200}
        self.searchable = True
        self.created = 0

    def of_kind(self, kind):
        return [r for r in self.requests if r["kind"] == kind]


@pytest.fixture
def server():
    stand_in = StandIn()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _reply(self, status, body):
            raw = body.encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parts = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(parts.query).items()}
            stand_in.requests.append({"kind": "search", "path": parts.path, "query": query})
            found = [
                {"key": key}
                for label, key in stand_in.open_tickets.items()
                if stand_in.searchable and f'labels = "{label}"' in query["jql"]
            ]
            self._reply(stand_in.status["search"], json.dumps({"issues": found}))

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            kind = "slack" if self.path == SECRET_PATH else "create"
            stand_in.requests.append(
                {"kind": kind, "path": self.path, "body": body, "headers": dict(self.headers)}
            )
            status = stand_in.status[kind]
            if kind == "slack":
                self._reply(status, "ok")
                return
            if status == 201:
                stand_in.created += 1
                key = f"OPS-{stand_in.created}"
                stand_in.open_tickets[body["fields"]["labels"][0]] = key
                self._reply(status, json.dumps({"key": key}))
            else:
                self._reply(status, "{}")

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    stand_in.url = f"http://127.0.0.1:{http.server_port}"
    yield stand_in
    http.shutdown()
    http.server_close()


def jira_for(server) -> JiraClient:
    return JiraClient(server.url, "me@example.com", "example-only", "OPS", "Task")


def incident(key: str, severity=Severity.CRITICAL, title="disk full") -> Incident:
    return Incident(
        id=key, title=title, level="ERROR", count=2, line_numbers=[3, 4], severity=severity
    )


def fixes_for(incidents, steps=("Check usage.",)) -> list[Remediation]:
    return [Remediation(incident_id=i.id, steps=list(steps), rationale="why") for i in incidents]


def tickets(incidents, client, risks=()):
    return create_tickets(incidents, fixes_for(incidents), list(risks), client)


def test_creates_a_ticket_only_for_critical_incidents(server):
    items = [incident("aaa"), incident("bbb", Severity.HIGH)]
    [note] = tickets(items, jira_for(server))
    assert (note.delivery, note.url) == (Delivery.SENT, f"{server.url}/browse/OPS-1")

    [search] = server.of_kind("search")
    assert search["path"] == "/rest/api/3/search/jql"
    assert search["query"]["jql"] == (
        'project = "OPS" AND labels = "incident-aaa" AND statusCategory != Done'
    )
    [create] = server.of_kind("create")
    assert create["path"] == "/rest/api/3/issue"
    expected = base64.b64encode(b"me@example.com:example-only").decode()
    assert create["headers"]["Authorization"] == f"Basic {expected}"
    fields = create["body"]["fields"]
    assert fields["project"] == {"key": "OPS"}
    assert fields["issuetype"] == {"name": "Task"}
    assert fields["summary"] == "[CRITICAL] disk full"
    assert fields["labels"] == ["incident-aaa"]
    assert fields["description"]["type"] == "doc"
    assert "Check usage." in json.dumps(fields["description"])


def test_an_open_ticket_found_by_search_is_reused(server):
    server.open_tickets["incident-aaa"] = "OPS-7"
    [note] = tickets([incident("aaa")], jira_for(server))
    assert (note.delivery, note.url) == (Delivery.EXISTING, f"{server.url}/browse/OPS-7")
    assert server.of_kind("create") == []


def test_a_new_ticket_is_reused_before_search_can_see_it(server):
    server.searchable = False
    client = jira_for(server)
    first = tickets([incident("aaa")], client)
    second = tickets([incident("aaa")], client)
    assert [first[0].delivery, second[0].delivery] == [Delivery.SENT, Delivery.EXISTING]
    assert len(server.of_kind("create")) == 1


def test_tickets_per_approval_are_limited(server):
    items = [incident(f"id{n}") for n in range(MAX_TICKETS + 2)]
    notes = tickets(items, jira_for(server))
    assert [n.delivery for n in notes].count(Delivery.SKIPPED) == 2
    assert len(server.of_kind("create")) == MAX_TICKETS


@pytest.mark.parametrize("failing", ["search", "create"])
def test_jira_failure_stops_further_requests(server, failing):
    server.status[failing] = 401
    notes = tickets([incident("aaa"), incident("bbb")], jira_for(server))
    assert [n.delivery for n in notes] == [Delivery.FAILED, Delivery.SKIPPED]
    assert "HTTP 401" in notes[0].summary
    assert len(server.of_kind(failing)) == 1


def test_a_failed_search_never_creates_a_ticket(server):
    server.status["search"] = 500
    tickets([incident("aaa")], jira_for(server))
    assert server.of_kind("create") == []


def test_slack_failure_does_not_reveal_the_webhook(server, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    server.status["slack"] = 403
    items = [incident("aaa")]
    note = send_summary(items, fixes_for(items), [], [], SlackClient(server.url + SECRET_PATH))
    assert (note.delivery, note.summary) == (Delivery.FAILED, "HTTP 403")
    assert "example-only-secret" not in note.model_dump_json()
    assert "Slack request failed: HTTP 403" in caplog.text
    assert "example-only-secret" not in caplog.text


def test_unreachable_slack_is_reported_without_the_address():
    items = [incident("aaa")]
    client = SlackClient("http://127.0.0.1:1" + SECRET_PATH)
    note = send_summary(items, fixes_for(items), [], [], client)
    assert note.delivery == Delivery.FAILED
    assert "127.0.0.1" not in note.summary


def test_slack_message_escapes_text_and_marks_risky_steps():
    items = [incident("aaa", title="<!channel> a & b")]
    step = "Delete old files."
    risk = RiskFlag(incident_id="aaa", step=step, reasons=["may delete or overwrite data"])
    message = build_message(items, fixes_for(items, [step]), [risk], [])
    assert "<!channel>" not in message
    assert "&lt;!channel&gt; a &amp; b" in message
    assert "RISKY, check first: Delete old files." in message


def test_long_slack_messages_are_cut_at_whole_lines():
    items = [incident(f"id{n}", title="x" * 200) for n in range(5)]
    message = build_message(items, fixes_for(items, ["y" * 300] * 5), [], [])
    assert len(message) <= MAX_CHARS + len("(Message shortened.)")
    assert message.endswith("(Message shortened.)")
    # Every long step that made it in is complete.
    steps = [line for line in message.splitlines() if "yyy" in line]
    assert steps
    assert all(line.endswith("y" * 300) for line in steps)


def approve_run(graph, thread: str, approved: bool = True):
    config = {"configurable": {"thread_id": thread}}
    start_analysis(graph, "CRITICAL no space left on device", config)
    graph.invoke(Command(resume=approved), config)
    return graph.get_state(config).values["notifications"] if approved else []


def test_nothing_is_sent_before_approval_or_after_rejection(server):
    graph = build_graph(jira=jira_for(server), slack=SlackClient(server.url + SECRET_PATH))
    config = {"configurable": {"thread_id": "wait"}}
    start_analysis(graph, "CRITICAL no space left on device", config)
    assert server.requests == []
    graph.invoke(Command(resume=False), config)
    assert server.requests == []


def test_same_incident_approved_twice_gives_one_ticket(server):
    graph = build_graph(jira=jira_for(server), slack=SlackClient(server.url + SECRET_PATH))
    first = approve_run(graph, "one")
    second = approve_run(graph, "two")
    assert [n["delivery"] for n in first] == ["sent", "sent"]
    assert [n["delivery"] for n in second] == ["existing", "sent"]
    assert len(server.of_kind("create")) == 1
    messages = server.of_kind("slack")
    assert len(messages) == 2
    assert f"Ticket: {server.url}/browse/OPS-1" in messages[0]["body"]["text"]


def test_slack_is_still_told_when_jira_fails(server):
    server.status["create"] = 500
    graph = build_graph(jira=jira_for(server), slack=SlackClient(server.url + SECRET_PATH))
    notes = approve_run(graph, "partial")
    assert [n["delivery"] for n in notes] == ["failed", "sent"]
    assert "Ticket:" not in server.of_kind("slack")[0]["body"]["text"]


def test_without_settings_nothing_is_live():
    assert (load_jira(), load_slack()) == (None, None)


def set_jira(monkeypatch, **changes):
    values = {
        "JIRA_BASE_URL": "https://example.atlassian.net",
        "JIRA_EMAIL": "me@example.com",
        "JIRA_API_TOKEN": "example-only",
        "JIRA_PROJECT_KEY": "OPS",
    } | changes
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_complete_jira_settings_make_a_client(monkeypatch):
    set_jira(monkeypatch)
    assert load_jira().issue_type == "Task"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"JIRA_API_TOKEN": ""}, "Missing: JIRA_API_TOKEN"),
        ({"JIRA_BASE_URL": "http://example.atlassian.net"}, "https"),
        ({"JIRA_PROJECT_KEY": 'OPS" OR project != "X'}, "JIRA_PROJECT_KEY"),
    ],
)
def test_bad_jira_settings_are_rejected(monkeypatch, changes, message):
    set_jira(monkeypatch, **changes)
    with pytest.raises(RuntimeError, match=message):
        load_jira()


def test_bad_slack_url_is_rejected_without_showing_it(monkeypatch):
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "http://hooks.example.com" + SECRET_PATH)
    with pytest.raises(RuntimeError) as error:
        load_slack()
    assert "example-only-secret" not in str(error.value)
