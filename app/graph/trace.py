"""Record what each agent did, so that a run can be followed afterwards."""

import time
from collections import Counter
from collections.abc import Callable

from app.schemas.models import Source


def _log_reader(update: dict, state: dict) -> str:
    incidents = update["incidents"]
    lines = sum(item["count"] for item in incidents)
    return f"Grouped {lines} problem line(s) into {len(incidents)} incident(s)."


def _classifier(update: dict, state: dict) -> str:
    by_model = sum(item["classified_by"] == Source.LLM for item in update["incidents"])
    return f"Labelled {len(update['incidents'])}: {by_model} by the model, the rest by rules."


def _retriever(update: dict, state: dict) -> str:
    found = sum(1 for sections in update["matches"].values() if sections)
    return f"Found runbook sections for {found} of {len(state['incidents'])} incident(s)."


def _remediation(update: dict, state: dict) -> str:
    fixes = update["remediations"]
    by_model = sum(item["generated_by"] == Source.LLM for item in fixes)
    cited = sum(1 for item in fixes if item["runbook"])
    return f"Wrote {len(fixes)} fix(es): {by_model} by the model. {cited} cite a runbook."


def _safety(update: dict, state: dict) -> str:
    return f"Flagged {len(update['risks'])} risky step(s)."


def _cookbook(update: dict, state: dict) -> str:
    return f"Built a checklist of {len(update['checklist'])} step(s)."


def _approval(update: dict, state: dict) -> str:
    return "A person approved the actions." if update["approved"] else "A person rejected them."


def _sender(update: dict, state: dict) -> str:
    # Each sending step adds to the list, so count only what this step added.
    added = update["notifications"][len(state.get("notifications", [])) :]
    counts = Counter(item["delivery"] for item in added)
    detail = ", ".join(f"{number} {delivery}" for delivery, number in counts.items())
    return f"Results: {detail}." if detail else "Nothing to send."


_DESCRIBE = {
    "ingest": ("Log reader", _log_reader),
    "classify": ("Classifier agent", _classifier),
    "retrieve": ("Runbook search", _retriever),
    "remediate": ("Remediation agent", _remediation),
    "safety_check": ("Safety check", _safety),
    "cookbook": ("Cookbook agent", _cookbook),
    "approval": ("Reviewer", _approval),
    "jira": ("JIRA agent", _sender),
    "slack": ("Notification agent", _sender),
}


def traced(name: str, node: Callable[[dict], dict]) -> Callable[[dict], dict]:
    """Wrap a graph node so that it adds one trace entry when it finishes."""
    agent, describe = _DESCRIBE[name]

    def run(state: dict) -> dict:
        started = time.perf_counter()
        update = node(state)
        entry = {"agent": agent, "summary": describe(update, state)}
        # The approval step waits for a person, so its duration means nothing.
        if name != "approval":
            entry["duration_ms"] = round((time.perf_counter() - started) * 1000)
        return {**update, "trace": [entry]}

    return run
