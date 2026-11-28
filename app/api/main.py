"""HTTP API for starting an analysis and approving or rejecting its actions."""

import uuid
from threading import Lock

from fastapi import FastAPI, HTTPException
from langgraph.types import Command

from app.agents.llm import load_models
from app.graph.workflow import build_graph, start_analysis
from app.integrations.config import load_jira, load_slack
from app.rag.index import load_search
from app.schemas.models import AnalysisReport, AnalyzeRequest, DecisionRequest, Status

app = FastAPI(title="DevOps Incident Analysis Suite")
jira, slack = load_jira(), load_slack()
graph = build_graph(*load_models(), search=load_search(), jira=jira, slack=slack)
live_channels = [name for name, client in (("jira", jira), ("slack", slack)) if client]
# Stops two approvals of the same analysis from both sending notifications.
decision_lock = Lock()


def _config(analysis_id: str) -> dict:
    return {"configurable": {"thread_id": analysis_id}}


def _report(analysis_id: str) -> AnalysisReport:
    snapshot = graph.get_state(_config(analysis_id))
    state = snapshot.values
    if not state:
        raise HTTPException(status_code=404, detail="Analysis not found")

    if "approval" in snapshot.next:
        status = Status.AWAITING_APPROVAL
    elif not state["incidents"]:
        status = Status.NO_INCIDENTS
    elif state["approved"]:
        status = Status.COMPLETED
    else:
        status = Status.REJECTED

    remediations = state.get("remediations", [])
    cited = {item["runbook"] for item in remediations}
    found = [section for group in state.get("matches", {}).values() for section in group]
    sources = {section["ref"]: section for section in found if section["ref"] in cited}

    return AnalysisReport(
        analysis_id=analysis_id,
        status=status,
        redactions=state["redactions"],
        incidents=state["incidents"],
        remediations=remediations,
        sources=list(sources.values()),
        risks=state.get("risks", []),
        checklist=state.get("checklist", []),
        notifications=state.get("notifications", []),
        live_channels=live_channels,
        warnings=state.get("warnings", []),
    )


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/analyses")
def create_analysis(request: AnalyzeRequest) -> AnalysisReport:
    analysis_id = uuid.uuid4().hex
    start_analysis(graph, request.content, _config(analysis_id))
    return _report(analysis_id)


@app.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: str) -> AnalysisReport:
    return _report(analysis_id)


@app.post("/analyses/{analysis_id}/decision")
def decide(analysis_id: str, request: DecisionRequest) -> AnalysisReport:
    with decision_lock:
        report = _report(analysis_id)
        if report.status != Status.AWAITING_APPROVAL:
            raise HTTPException(status_code=409, detail="Analysis is not awaiting approval")
        if request.approved and report.risks and not request.risks_acknowledged:
            raise HTTPException(status_code=409, detail="Acknowledge the risky steps to approve")
        graph.invoke(Command(resume=request.approved), _config(analysis_id))
        return _report(analysis_id)
