"""Build one checklist from all fixes, most severe incident first."""

from app.schemas.models import Incident, Remediation


def build_checklist(incidents: list[Incident], remediations: list[Remediation]) -> list[str]:
    steps_by_id = {item.incident_id: item.steps for item in remediations}
    ranked = sorted(incidents, key=lambda i: i.severity.rank, reverse=True)
    return [
        f"[{incident.severity.upper()}] {step}"
        for incident in ranked
        for step in steps_by_id[incident.id]
    ]
