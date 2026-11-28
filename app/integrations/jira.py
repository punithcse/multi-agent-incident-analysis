"""JIRA Cloud tickets for critical incidents, without duplicates.

Without a client, tickets are only simulated.
"""

import time

import httpx

from app.integrations.common import TIMEOUT_SECONDS, describe_failure, fix_lines
from app.schemas.models import (
    Delivery,
    Incident,
    Notification,
    Remediation,
    RiskFlag,
    Severity,
)

# Caps how many tickets one approval can create.
MAX_TICKETS = 5
# A new ticket may not show up in JIRA search at once, so remember it for a while.
RECENT_SECONDS = 600


class JiraClient:
    def __init__(
        self, base_url: str, email: str, api_token: str, project_key: str, issue_type: str
    ):
        self.base_url = base_url.rstrip("/")
        self.project_key = project_key
        self.issue_type = issue_type
        self._http = httpx.Client(
            base_url=self.base_url, auth=(email, api_token), timeout=TIMEOUT_SECONDS
        )
        self._recent: dict[str, tuple[str, float]] = {}

    def ticket_url(self, key: str) -> str:
        return f"{self.base_url}/browse/{key}"

    def _find_open(self, label: str) -> str | None:
        jql = f'project = "{self.project_key}" AND labels = "{label}" AND statusCategory != Done'
        response = self._http.get(
            "/rest/api/3/search/jql", params={"jql": jql, "fields": "status", "maxResults": 1}
        )
        response.raise_for_status()
        issues = response.json()["issues"]
        return issues[0]["key"] if issues else None

    def _create(self, summary: str, lines: list[str], label: str) -> str:
        # Atlassian Document Format. Text nodes are always shown as plain text.
        paragraphs = [
            {"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in lines
        ]
        fields = {
            "project": {"key": self.project_key},
            "issuetype": {"name": self.issue_type},
            "summary": summary,
            "labels": [label],
            "description": {"type": "doc", "version": 1, "content": paragraphs},
        }
        response = self._http.post("/rest/api/3/issue", json={"fields": fields})
        response.raise_for_status()
        return response.json()["key"]

    def ensure_ticket(self, fingerprint: str, summary: str, lines: list[str]) -> tuple[str, bool]:
        """Return (ticket key, created). Reuses an open ticket for the same incident.

        Callers must not run this at the same time for one incident. The API's decision
        lock ensures that within one process.
        """
        label = f"incident-{fingerprint}"
        key, saved_at = self._recent.get(label, ("", 0.0))
        if key and time.monotonic() - saved_at < RECENT_SECONDS:
            return key, False
        key = self._find_open(label)
        created = key is None
        if created:
            key = self._create(summary, lines, label)
        self._recent[label] = (key, time.monotonic())
        return key, created


def _note(incident: Incident, delivery: Delivery, summary: str, url: str | None = None):
    return Notification(
        channel="jira", delivery=delivery, summary=summary, incident_id=incident.id, url=url
    )


def create_tickets(
    incidents: list[Incident],
    remediations: list[Remediation],
    risks: list[RiskFlag],
    client: JiraClient | None,
) -> list[Notification]:
    """Create or reuse one ticket for each critical incident."""
    critical = [i for i in incidents if i.severity == Severity.CRITICAL]
    if client is None:
        return [_note(i, Delivery.SIMULATED, f"Ticket for: {i.title}") for i in critical]

    fixes = {item.incident_id: item for item in remediations}
    notes = []
    failed = False
    for position, incident in enumerate(critical):
        if failed or position >= MAX_TICKETS:
            reason = "an earlier request failed" if failed else f"limit of {MAX_TICKETS}"
            notes.append(
                _note(incident, Delivery.SKIPPED, f"Not attempted ({reason}): {incident.title}")
            )
            continue
        lines = [
            f"Service: {incident.service or 'not in the log'}.",
            f"Category: {incident.category}. Seen {incident.count} time(s).",
            f"First seen: {incident.first_seen or 'unknown'}. "
            f"Last seen: {incident.last_seen or 'unknown'}.",
            f"Log line numbers: {', '.join(map(str, incident.line_numbers[:20]))}",
            f"Message: {incident.title}",
            *fix_lines(fixes[incident.id], risks),
        ]
        try:
            key, created = client.ensure_ticket(
                incident.id, f"[CRITICAL] {incident.title}"[:250], lines
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            failed = True
            reason = describe_failure("JIRA", error)
            notes.append(_note(incident, Delivery.FAILED, f"{reason}: {incident.title}"))
            continue
        delivery = Delivery.SENT if created else Delivery.EXISTING
        notes.append(_note(incident, delivery, f"{key}: {incident.title}", client.ticket_url(key)))
    return notes
