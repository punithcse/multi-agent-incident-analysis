"""Find problem lines in a log and group repeats into incidents."""

import hashlib
import re

from app.schemas.models import Incident, LogEvent

_LEVEL = re.compile(r"\b(CRITICAL|FATAL|ERROR|WARNING|WARN)\b[\s:\]-]*(.*)")
_VARIABLE = re.compile(r"0x[0-9a-fA-F]+|\d+")


def parse_events(text: str) -> list[LogEvent]:
    events = []
    for number, line in enumerate(text.splitlines(), start=1):
        match = _LEVEL.search(line)
        if match:
            level = "WARNING" if match[1] == "WARN" else match[1]
            message = match[2].strip() or line.strip()
            events.append(LogEvent(line_number=number, level=level, message=message))
    return events


def fingerprint(event: LogEvent) -> str:
    """Give messages that differ only by numbers the same id."""
    key = f"{event.level}|{_VARIABLE.sub('#', event.message)}"
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def group_incidents(events: list[LogEvent]) -> list[Incident]:
    incidents: dict[str, Incident] = {}
    for event in events:
        key = fingerprint(event)
        if key not in incidents:
            incidents[key] = Incident(
                id=key, title=event.message[:200], level=event.level, count=0, line_numbers=[]
            )
        incidents[key].count += 1
        incidents[key].line_numbers.append(event.line_number)
    return list(incidents.values())
