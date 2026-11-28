from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import main
from app.graph.workflow import build_graph
from app.schemas.models import RunbookSection
from app.security.access import RateLimiter

DISK = RunbookSection(
    ref="storage.md > Disk volume full",
    title="Disk volume full",
    symptoms="No space left.",
    steps=["Check disk usage.", "Delete old files."],
)


def fake_search(query: str) -> list[RunbookSection]:
    return [DISK] if "no space left" in query else []


@pytest.fixture(autouse=True)
def graph(monkeypatch):
    graph = build_graph(search=fake_search)
    monkeypatch.setattr(main, "graph", graph)
    monkeypatch.setattr(main, "limiter", RateLimiter(100))
    return graph


client = TestClient(main.app)
SAMPLE = (Path(__file__).parent.parent / "samples" / "incident.log").read_text(encoding="utf-8")


def start(content: str = SAMPLE) -> dict:
    response = client.post("/analyses", json={"content": content})
    assert response.status_code == 200
    return response.json()


def decide(analysis_id: str, approved: bool, risks_acknowledged: bool = True):
    body = {"approved": approved, "risks_acknowledged": risks_acknowledged}
    return client.post(f"/analyses/{analysis_id}/decision", json=body)


def test_risky_steps_must_be_acknowledged_before_approval():
    report = start()
    assert report["risks"]
    refused = decide(report["analysis_id"], True, risks_acknowledged=False)
    assert refused.status_code == 409
    current = client.get(f"/analyses/{report['analysis_id']}").json()
    assert current["status"] == "awaiting_approval"
    assert current["notifications"] == []
    # Leaving the field out counts as not acknowledged.
    path = f"/analyses/{report['analysis_id']}/decision"
    assert client.post(path, json={"approved": True}).status_code == 409


def test_rejection_needs_no_acknowledgement():
    report = start()
    response = decide(report["analysis_id"], False, risks_acknowledged=False)
    assert response.json()["status"] == "rejected"


def test_no_risks_means_no_acknowledgement_needed():
    report = start("ERROR database timeout")
    assert report["risks"] == []
    response = decide(report["analysis_id"], True, risks_acknowledged=False)
    assert response.json()["status"] == "completed"


def test_analysis_waits_for_approval():
    report = start()
    assert report["status"] == "awaiting_approval"
    assert report["notifications"] == []
    assert report["checklist"][0].startswith("[CRITICAL]")


def test_raw_private_values_are_not_returned_or_kept_in_state(graph):
    report = start()
    config = {"configurable": {"thread_id": report["analysis_id"]}}
    saved = list(graph.get_state_history(config))
    for private in ("jane.doe@example.com", "192.0.2.14", "example-only"):
        assert private not in str(report)
        assert private not in str(saved)


def test_approval_creates_simulated_actions_once():
    analysis_id = start()["analysis_id"]
    report = decide(analysis_id, True).json()
    assert report["status"] == "completed"
    assert [n["channel"] for n in report["notifications"]] == ["jira", "jira", "slack"]
    assert {n["delivery"] for n in report["notifications"]} == {"simulated"}
    assert report["live_channels"] == []
    assert decide(analysis_id, True).status_code == 409


def test_report_includes_the_text_of_each_cited_runbook():
    report = start()
    assert [s["ref"] for s in report["sources"]] == [DISK.ref]
    assert [f["runbook"] for f in report["remediations"]].count(DISK.ref) == 1


def test_rejection_sends_nothing():
    analysis_id = start()["analysis_id"]
    report = decide(analysis_id, False).json()
    assert report["status"] == "rejected"
    assert report["notifications"] == []
    assert decide(analysis_id, True).status_code == 409


def test_clean_log_has_no_incidents():
    report = start("INFO all good")
    assert report["status"] == "no_incidents"
    assert decide(report["analysis_id"], True).status_code == 409


def test_bad_requests():
    assert client.post("/analyses", json={"content": ""}).status_code == 422
    assert client.get("/analyses/missing").status_code == 404
    assert decide("missing", True).status_code == 404


def test_trace_shows_each_agent_in_order():
    report = start()
    assert [t["agent"] for t in report["trace"]] == [
        "Log reader",
        "Classifier agent",
        "Runbook search",
        "Remediation agent",
        "Safety check",
        "Cookbook agent",
    ]
    done = decide(report["analysis_id"], True).json()["trace"]
    assert [t["agent"] for t in done[6:]] == ["Reviewer", "JIRA agent", "Notification agent"]
    assert done[6]["duration_ms"] is None
    assert done[7]["summary"] == "Results: 2 simulated."
    assert done[8]["summary"] == "Results: 1 simulated."


def test_rejection_is_the_last_trace_entry():
    report = decide(start()["analysis_id"], False).json()
    assert report["trace"][-1]["summary"] == "A person rejected them."
