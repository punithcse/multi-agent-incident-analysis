"""One Slack message per approved analysis, sent to an incoming webhook.

Without a client, the message is only simulated.
"""

import httpx

from app.integrations.common import TIMEOUT_SECONDS, describe_failure, fix_lines
from app.schemas.models import Delivery, Incident, Notification, Remediation, RiskFlag

MAX_LISTED = 5
MAX_CHARS = 3500


class SlackClient:
    def __init__(self, webhook_url: str):
        self._webhook_url = webhook_url
        self._http = httpx.Client(timeout=TIMEOUT_SECONDS)

    def post(self, text: str) -> None:
        body = {"text": text, "unfurl_links": False}
        self._http.post(self._webhook_url, json=body).raise_for_status()


def escape(text: str) -> str:
    """Stop text from becoming Slack mentions or links, such as <!channel>."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_message(
    incidents: list[Incident],
    remediations: list[Remediation],
    risks: list[RiskFlag],
    tickets: list[Notification],
) -> str:
    fixes = {item.incident_id: item for item in remediations}
    links = {note.incident_id: note.url for note in tickets if note.url}
    ranked = sorted(incidents, key=lambda i: i.severity.rank, reverse=True)

    lines = [f"Incident analysis approved: {len(incidents)} incident(s)."]
    if risks:
        lines.append(f"{len(risks)} suggested step(s) are marked risky. Check before running.")
    for incident in ranked[:MAX_LISTED]:
        lines.append("")
        service = f"{incident.service}: " if incident.service else ""
        lines.append(f"[{incident.severity.upper()}] {service}{incident.title} (x{incident.count})")
        if incident.id in links:
            lines.append(f"Ticket: {links[incident.id]}")
        lines.extend(fix_lines(fixes[incident.id], risks))
    if len(ranked) > MAX_LISTED:
        lines.append(f"\n{len(ranked) - MAX_LISTED} more incident(s) are not shown.")

    # Cut at whole lines, so that a risk marker is never separated from its step.
    message = ""
    for line in map(escape, lines):
        if len(message) + len(line) + 1 > MAX_CHARS:
            return message + "(Message shortened.)"
        message += line + "\n"
    return message.rstrip()


def send_summary(
    incidents: list[Incident],
    remediations: list[Remediation],
    risks: list[RiskFlag],
    tickets: list[Notification],
    client: SlackClient | None,
) -> Notification:
    summary = f"{len(incidents)} incident(s) reviewed"
    if client is None:
        return Notification(channel="slack", delivery=Delivery.SIMULATED, summary=summary)
    try:
        client.post(build_message(incidents, remediations, risks, tickets))
    except httpx.HTTPError as error:
        reason = describe_failure("Slack", error)
        return Notification(channel="slack", delivery=Delivery.FAILED, summary=reason)
    return Notification(channel="slack", delivery=Delivery.SENT, summary=summary)
