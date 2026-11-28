"""Helpers shared by the JIRA and Slack clients."""

import logging

import httpx

from app.schemas.models import Remediation, RiskFlag, Source

TIMEOUT_SECONDS = 10

logger = logging.getLogger(__name__)


def describe_failure(channel: str, error: Exception) -> str:
    """Describe an error without its message.

    httpx messages include the request URL, and a Slack webhook URL is a secret. So neither
    the returned text nor the log contains the message or a traceback.
    """
    if isinstance(error, httpx.HTTPStatusError):
        reason = f"HTTP {error.response.status_code}"
    else:
        reason = type(error).__name__
    logger.warning("%s request failed: %s", channel, reason)
    return reason


def fix_lines(remediation: Remediation, risks: list[RiskFlag]) -> list[str]:
    """Turn a fix into plain lines that keep the source and any risk warnings."""
    risky = {flag.step for flag in risks if flag.incident_id == remediation.incident_id}
    origin = "an AI model" if remediation.generated_by == Source.LLM else "built-in rules"
    lines = [
        f"Suggested by {origin}. Runbook cited: {remediation.runbook or 'none'}.",
        f"Why: {remediation.rationale}",
    ]
    for number, step in enumerate(remediation.steps, start=1):
        marker = "RISKY, check first: " if step in risky else ""
        lines.append(f"{number}. {marker}{step}")
    return lines
