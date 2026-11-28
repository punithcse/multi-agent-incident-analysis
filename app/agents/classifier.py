"""Classifier agent: labels each incident with a category and severity.

Uses the model when one is configured. Keyword rules are the fallback, and also set the
lowest severity allowed, so that text in a log cannot talk the model into hiding a problem.
"""

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

from app.agents.llm import MAX_LLM_INCIDENTS, ask, failure_warning
from app.schemas.models import Category, Incident, Severity, Source, highest

_RULES = [
    (Category.DISK_FULL, Severity.CRITICAL, ("no space left", "disk full")),
    (Category.OUT_OF_MEMORY, Severity.CRITICAL, ("out of memory", "oomkilled", "outofmemory")),
    (Category.DATABASE, Severity.HIGH, ("database", "connection pool", "deadlock")),
    (
        Category.AUTHENTICATION,
        Severity.MEDIUM,
        ("unauthorized", "authentication failed", "login failed"),
    ),
]

_LEVEL_SEVERITY = {
    "CRITICAL": Severity.CRITICAL,
    "FATAL": Severity.CRITICAL,
    "ERROR": Severity.MEDIUM,
    "WARNING": Severity.LOW,
}

_PROMPT = (
    "You are a site reliability engineer. Classify each incident. Return one item for every "
    "incident_id. Use critical only for an outage, data loss or a resource that is exhausted."
)


class Classification(BaseModel):
    incident_id: str
    category: Category
    severity: Severity


class ClassificationBatch(BaseModel):
    items: list[Classification]


def classify_with_rules(incident: Incident) -> Incident:
    level_severity = _LEVEL_SEVERITY[incident.level]
    title = incident.title.lower()
    for category, severity, keywords in _RULES:
        if any(keyword in title for keyword in keywords):
            return incident.model_copy(
                update={"category": category, "severity": highest(severity, level_severity)}
            )
    return incident.model_copy(update={"severity": level_severity})


def classify(
    incidents: list[Incident], llm: BaseChatModel | None
) -> tuple[list[Incident], list[str]]:
    """Return the classified incidents and any warnings."""
    results = [classify_with_rules(i) for i in incidents]
    if llm is None:
        return results, []

    ranked = sorted(results, key=lambda i: i.severity.rank, reverse=True)
    selected = ranked[:MAX_LLM_INCIDENTS]
    try:
        reply = ask(llm, ClassificationBatch, _PROMPT, selected)
    except Exception as error:  # any provider or format error falls back to the rules
        return results, [failure_warning("Classifier", error)]

    answers = {item.incident_id: item for item in reply.items}
    for index, incident in enumerate(results):
        answer = answers.get(incident.id)
        if answer:
            results[index] = incident.model_copy(
                update={
                    "category": answer.category,
                    "severity": highest(incident.severity, answer.severity),
                    "classified_by": Source.LLM,
                }
            )

    missed = sum(1 for i in results if i.classified_by == Source.RULES)
    warnings = [f"Classifier: {missed} incident(s) were classified by rules."] if missed else []
    return results, warnings
