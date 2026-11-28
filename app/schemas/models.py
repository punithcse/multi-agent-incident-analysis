"""Data formats shared by every part of the app."""

from enum import StrEnum

from pydantic import BaseModel, Field

MAX_LOG_CHARS = 1_000_000


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        return list(Severity).index(self)


def highest(*severities: Severity) -> Severity:
    return max(severities, key=lambda severity: severity.rank)


class Category(StrEnum):
    DISK_FULL = "disk_full"
    OUT_OF_MEMORY = "out_of_memory"
    DATABASE = "database"
    AUTHENTICATION = "authentication"
    NETWORK = "network"
    APPLICATION = "application"
    UNKNOWN = "unknown"


class Source(StrEnum):
    """Which engine produced a result."""

    RULES = "rules"
    LLM = "llm"


class Status(StrEnum):
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    REJECTED = "rejected"
    NO_INCIDENTS = "no_incidents"


class LogEvent(BaseModel):
    line_number: int
    level: str
    message: str
    timestamp: str | None = None
    service: str | None = None


class Incident(BaseModel):
    """Log events that share a fingerprint. The id is that fingerprint."""

    id: str
    title: str
    level: str
    count: int
    line_numbers: list[int]
    service: str | None = None
    first_seen: str | None = None
    last_seen: str | None = None
    category: Category = Category.UNKNOWN
    severity: Severity = Severity.LOW
    classified_by: Source = Source.RULES


class RunbookSection(BaseModel):
    ref: str
    title: str
    symptoms: str
    steps: list[str]


class Remediation(BaseModel):
    incident_id: str
    steps: list[str]
    # Why these steps address the incident.
    rationale: str
    runbook: str | None = None
    generated_by: Source = Source.RULES


class RiskFlag(BaseModel):
    """A suggested step that could cause harm."""

    incident_id: str
    step: str
    reasons: list[str]


class Delivery(StrEnum):
    SIMULATED = "simulated"
    SENT = "sent"
    # An open ticket for the same incident was reused.
    EXISTING = "existing"
    FAILED = "failed"
    SKIPPED = "skipped"


class Notification(BaseModel):
    channel: str
    delivery: Delivery
    summary: str
    incident_id: str | None = None
    url: str | None = None


class TraceEntry(BaseModel):
    """What one agent did, so that a reviewer can follow the run."""

    agent: str
    summary: str
    duration_ms: int | None = None


class AnalyzeRequest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_LOG_CHARS)


class DecisionRequest(BaseModel):
    approved: bool
    # Must be true to approve an analysis that has risky steps.
    risks_acknowledged: bool = False


class AnalysisReport(BaseModel):
    analysis_id: str
    status: Status
    redactions: int
    incidents: list[Incident]
    remediations: list[Remediation]
    risks: list[RiskFlag]
    # The runbook sections that remediations cite, so a reviewer can check them.
    sources: list[RunbookSection]
    checklist: list[str]
    notifications: list[Notification]
    # Channels where approval sends real messages. Others are simulated.
    live_channels: list[str]
    warnings: list[str]
    trace: list[TraceEntry]
