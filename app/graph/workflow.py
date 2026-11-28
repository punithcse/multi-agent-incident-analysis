"""LangGraph flow with a pause for human approval.

ingest -> classify -> retrieve -> remediate -> safety_check -> cookbook -> approval
-> jira -> slack

State holds plain dictionaries so that checkpoints stay easy to serialize.
"""

from functools import partial
from operator import add
from typing import Annotated, TypedDict

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agents.classifier import classify
from app.agents.cookbook import build_checklist
from app.agents.remediation import remediate
from app.graph.trace import traced
from app.ingest.parser import group_incidents, parse_events
from app.integrations.jira import JiraClient, create_tickets
from app.integrations.slack import SlackClient, send_summary
from app.rag.index import Search, find_matches
from app.schemas.models import Incident, Notification, Remediation, RiskFlag, RunbookSection
from app.security.redact import redact
from app.security.risk import find_risks


class State(TypedDict, total=False):
    content: str
    redactions: int
    incidents: list[dict]
    matches: dict[str, list[dict]]
    remediations: list[dict]
    risks: list[dict]
    checklist: list[str]
    approved: bool
    notifications: list[dict]
    warnings: list[str]
    # Each node's entry is added to the list instead of replacing it.
    trace: Annotated[list[dict], add]


def _incidents(state: State) -> list[Incident]:
    return [Incident.model_validate(item) for item in state["incidents"]]


def start_analysis(graph, raw_log: str, config: dict) -> None:
    """Run the flow up to approval. Always start a run through this function.

    The log is masked before it enters the graph, because LangGraph saves its input.
    """
    clean, count = redact(raw_log)
    graph.invoke({"content": clean, "redactions": count}, config)


def ingest(state: State) -> State:
    incidents = group_incidents(parse_events(state["content"]))
    return {"incidents": [i.model_dump(mode="json") for i in incidents]}


def classify_node(state: State, llm: BaseChatModel | None) -> State:
    incidents, warnings = classify(_incidents(state), llm)
    return {"incidents": [i.model_dump(mode="json") for i in incidents], "warnings": warnings}


def retrieve_node(state: State, search: Search | None) -> State:
    matches, warnings = find_matches(_incidents(state), search)
    return {
        "matches": {key: [s.model_dump() for s in found] for key, found in matches.items()},
        "warnings": [*state["warnings"], *warnings],
    }


def remediate_node(state: State, llm: BaseChatModel | None) -> State:
    matches = {
        key: [RunbookSection.model_validate(item) for item in found]
        for key, found in state["matches"].items()
    }
    remediations, warnings = remediate(_incidents(state), llm, matches)
    return {
        "remediations": [r.model_dump(mode="json") for r in remediations],
        "warnings": [*state["warnings"], *warnings],
    }


def _remediations(state: State) -> list[Remediation]:
    return [Remediation.model_validate(item) for item in state["remediations"]]


def safety_check_node(state: State) -> State:
    return {"risks": [flag.model_dump() for flag in find_risks(_remediations(state))]}


def cookbook_node(state: State) -> State:
    return {"checklist": build_checklist(_incidents(state), _remediations(state))}


def approval(state: State) -> State:
    return {"approved": interrupt("Approve sending notifications?")}


def _risks(state: State) -> list[RiskFlag]:
    return [RiskFlag.model_validate(item) for item in state["risks"]]


def jira_node(state: State, client: JiraClient | None) -> State:
    notes = create_tickets(_incidents(state), _remediations(state), _risks(state), client)
    return {"notifications": [n.model_dump(mode="json") for n in notes]}


def slack_node(state: State, client: SlackClient | None) -> State:
    tickets = [Notification.model_validate(item) for item in state["notifications"]]
    message = send_summary(_incidents(state), _remediations(state), _risks(state), tickets, client)
    return {"notifications": [*state["notifications"], message.model_dump(mode="json")]}


def build_graph(
    classifier_llm: BaseChatModel | None = None,
    remediation_llm: BaseChatModel | None = None,
    search: Search | None = None,
    jira: JiraClient | None = None,
    slack: SlackClient | None = None,
):
    """Build the flow. Anything left out is replaced: models by rules, search by no
    sources, and JIRA or Slack by a simulation.
    """
    nodes = {
        "ingest": ingest,
        "classify": partial(classify_node, llm=classifier_llm),
        "retrieve": partial(retrieve_node, search=search),
        "remediate": partial(remediate_node, llm=remediation_llm),
        "safety_check": safety_check_node,
        "cookbook": cookbook_node,
        "approval": approval,
        "jira": partial(jira_node, client=jira),
        "slack": partial(slack_node, client=slack),
    }
    graph = StateGraph(State)
    for name, node in nodes.items():
        graph.add_node(name, traced(name, node))

    graph.add_edge(START, "ingest")
    graph.add_conditional_edges(
        "ingest", lambda s: "classify" if s["incidents"] else END, ["classify", END]
    )
    graph.add_edge("classify", "retrieve")
    graph.add_edge("retrieve", "remediate")
    graph.add_edge("remediate", "safety_check")
    graph.add_edge("safety_check", "cookbook")
    graph.add_edge("cookbook", "approval")
    graph.add_conditional_edges(
        "approval", lambda s: "jira" if s["approved"] else END, ["jira", END]
    )
    graph.add_edge("jira", "slack")
    graph.add_edge("slack", END)
    return graph.compile(checkpointer=InMemorySaver())
