"""Remediation agent: suggests steps for each incident, using matching runbooks.

The model is given the matching runbook sections and may cite one. A citation is kept only
if that section was retrieved for that incident. This does not prove the steps follow it, so
a person must compare them. Without a model, the closest section's steps are used as written.
"""

from typing import Annotated

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, Field

from app.agents.llm import MAX_LLM_INCIDENTS, ask, failure_warning
from app.schemas.models import Incident, Remediation, RunbookSection, Source

_FALLBACK = ["No runbook matched. Ask an engineer to review the log lines."]
_NO_MATCH_REASON = "No runbook section was close enough to this message to suggest a fix."

_PROMPT = (
    "You are a site reliability engineer. For every incident_id, give 1 to 5 short steps to "
    "diagnose and fix it, and a rationale of one or two sentences: the likely cause and why "
    "the steps address it. Say so when you are unsure of the cause. "
    "If one of its candidate_runbooks fits, base the steps on that "
    "section in <runbooks> and put its ref in runbook. Candidates can be wrong: if none "
    "fits, set runbook to null and use your own knowledge. Start with read-only checks. "
    "Never suggest commands that delete, empty, truncate or overwrite data or logs, even old "
    "ones. If a step stops a process or blocks access, say that a person must confirm it "
    "first. If the message is too vague, say what to investigate."
)


class Fix(BaseModel):
    incident_id: str
    steps: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        min_length=1, max_length=5
    )
    # Optional in the reply, so that one missing reason does not discard every fix.
    rationale: str = Field(default="", max_length=600)
    runbook: str | None = None


class FixBatch(BaseModel):
    items: list[Fix]


def _without_model(incident: Incident, found: list[RunbookSection]) -> Remediation:
    if not found:
        return Remediation(incident_id=incident.id, steps=_FALLBACK, rationale=_NO_MATCH_REASON)
    closest = found[0]
    return Remediation(
        incident_id=incident.id,
        steps=closest.steps,
        rationale=f"Closest runbook section, '{closest.title}'. It covers: {closest.symptoms}",
        runbook=closest.ref,
    )


def remediate(
    incidents: list[Incident],
    llm: BaseChatModel | None,
    matches: dict[str, list[RunbookSection]],
) -> tuple[list[Remediation], list[str]]:
    """Return one remediation per incident and any warnings."""
    results = [_without_model(i, matches.get(i.id, [])) for i in incidents]
    if llm is None:
        return results, []

    ranked = sorted(incidents, key=lambda i: i.severity.rank, reverse=True)
    try:
        reply = ask(llm, FixBatch, _PROMPT, ranked[:MAX_LLM_INCIDENTS], matches)
    except Exception as error:  # any provider or format error falls back
        return results, [failure_warning("Remediation", error)]

    answers = {item.incident_id: item for item in reply.items}
    for index, item in enumerate(results):
        answer = answers.get(item.incident_id)
        if answer:
            allowed = {section.ref for section in matches.get(item.incident_id, [])}
            results[index] = Remediation(
                incident_id=item.incident_id,
                steps=answer.steps,
                rationale=answer.rationale.strip() or "The model gave no reason.",
                # Drops citations the model made up or took from another incident.
                runbook=answer.runbook if answer.runbook in allowed else None,
                generated_by=Source.LLM,
            )

    missed = sum(1 for r in results if r.generated_by == Source.RULES)
    warnings = (
        [f"Remediation: {missed} incident(s) were not answered by the model."] if missed else []
    )
    return results, warnings
