"""Runbook tests use real LanceDB with a word-counting embedder, so nothing is downloaded."""

import json
from pathlib import Path

from app.agents.remediation import Fix, FixBatch, remediate
from app.graph.workflow import build_graph, start_analysis
from app.ingest.parser import group_incidents, parse_events
from app.rag.index import MAX_SEARCHES, RunbookIndex, find_matches, load_sections
from app.schemas.models import RunbookSection, Source
from app.security.risk import risk_reasons

CASES = Path(__file__).parent.parent / "evals" / "retrieval_cases.json"
VOCABULARY = ("disk", "memory", "database", "certificate", "login")


def word_embedder():
    def embed(texts):
        # One extra direction for unrelated text. The last value avoids all-zero vectors.
        return [
            [float(text.lower().count(w)) for w in VOCABULARY] + [float("unrelated" in text), 0.1]
            for text in texts
        ]

    return embed


def section(ref: str) -> RunbookSection:
    return RunbookSection(ref=ref, title=ref, symptoms="s", steps=[f"Check {ref}."])


def two_incidents():
    return group_incidents(parse_events("ERROR first problem\nERROR second problem"))


class FakeModel:
    def __init__(self, reply):
        self.reply = reply
        self.messages = []

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        self.messages.append(messages)
        return self.reply


def test_every_runbook_section_is_usable():
    sections = load_sections()
    assert len({s.ref for s in sections}) == len(sections) >= 8
    for item in sections:
        assert item.symptoms
        assert 1 <= len(item.steps) <= 5
        assert all(len(step) <= 300 for step in item.steps)
        assert all("may delete or overwrite data" not in risk_reasons(s) for s in item.steps)


def test_eval_cases_refer_to_real_sections():
    refs = {s.ref for s in load_sections()} | {None}
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    assert all(case["expected"] in refs for group in cases.values() for case in group)


def test_search_returns_close_sections_only():
    index = RunbookIndex(embedder_factory=word_embedder, max_distance=0.2)
    assert index.search("certificate certificate")[0].ref == "network.md > Certificate error"
    assert index.search("unrelated") == []


def test_search_failure_gives_a_warning_without_details():
    def broken(query):
        raise OSError("private detail")

    matches, warnings = find_matches(two_incidents(), broken)
    assert matches == {}
    assert "OSError" in warnings[0]
    assert "private detail" not in warnings[0]


def test_searches_are_limited_to_the_most_severe():
    words = [chr(97 + n // 26) + chr(97 + n % 26) for n in range(MAX_SEARCHES + 3)]
    incidents = group_incidents(parse_events("\n".join(f"ERROR failure {w}" for w in words)))
    matches, warnings = find_matches(incidents, lambda query: [])
    assert len(matches) == MAX_SEARCHES
    assert "skipped 3" in warnings[0]


def test_without_a_model_the_runbook_steps_are_used_and_cited():
    first, second = two_incidents()
    fixes, _ = remediate([first, second], None, {first.id: [section("a")]})
    assert (fixes[0].steps, fixes[0].runbook) == (["Check a."], "a")
    assert fixes[1].runbook is None
    assert "No runbook matched" in fixes[1].steps[0]


def test_only_citations_retrieved_for_that_incident_are_kept():
    first, second = two_incidents()
    matches = {first.id: [section("a")], second.id: [section("b")]}
    reply = FixBatch(
        items=[
            Fix(incident_id=first.id, steps=["Check."], runbook="a"),
            Fix(incident_id=second.id, steps=["Check."], runbook="a"),
        ]
    )
    fixes, _ = remediate([first, second], FakeModel(reply), matches)
    assert [f.runbook for f in fixes] == ["a", None]
    assert all(f.generated_by == Source.LLM for f in fixes)


def test_model_receives_the_candidate_runbooks():
    first, second = two_incidents()
    model = FakeModel(FixBatch(items=[]))
    remediate([first, second], model, {first.id: [section("a")]})
    human = model.messages[0][1][1]
    assert "<runbooks>" in human
    assert "Check a." in human
    assert '"candidate_runbooks": []' in human


def test_workflow_cites_sources():
    graph = build_graph(search=lambda query: [section("a")])
    config = {"configurable": {"thread_id": "rag"}}
    start_analysis(graph, "ERROR database timeout", config)
    assert graph.get_state(config).values["remediations"][0]["runbook"] == "a"
