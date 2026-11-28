"""Find problem lines in a log, extract their fields and group repeats into incidents.

Two line formats are read: JSON objects, and plain text containing an upper-case level.
"""

import hashlib
import json
import re

from app.schemas.models import Incident, LogEvent
from app.security.redact import redact

_LEVEL = re.compile(r"\b(CRITICAL|FATAL|ERROR|WARNING|WARN)\b[\s:\]-]*(.*)")
_VARIABLE = re.compile(r"0x[0-9a-fA-F]+|\d+")
_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:?\d\d)?")
# "[payments] message" right after the level, or "service=payments" anywhere in the line.
_BRACKET_SERVICE = re.compile(r"^\[([A-Za-z][\w.-]{0,63})\]\s*(.+)$")
_KEY_SERVICE = re.compile(r"\b(?:service|app|component)=([\w.-]{1,64})")
# For JSON-like lines that cannot be decoded, so that a problem is never dropped silently.
_JSON_LEVEL = re.compile(
    r'"(?:level|severity)"\s*:\s*"(critical|fatal|error|warning|warn)"', re.IGNORECASE
)
_PROBLEM_LEVELS = {
    "CRITICAL": "CRITICAL",
    "FATAL": "FATAL",
    "ERROR": "ERROR",
    "WARNING": "WARNING",
    "WARN": "WARNING",
}


def _clean(value: object) -> str:
    """Make a decoded JSON value safe to use, or return "" if there is no usable text.

    Line breaks are removed, so that a value cannot fake extra lines in a ticket or alert.
    Characters that cannot be encoded are replaced.
    """
    if not isinstance(value, str):
        return ""
    return " ".join(value.encode("utf-8", "replace").decode("utf-8").split())


def _first_text(data: dict, *names: str) -> str | None:
    return next((text for name in names if (text := _clean(data.get(name)))), None)


def _mask(value: str | None) -> str | None:
    # JSON escapes can hide a private value until the line is decoded, so mask again.
    return redact(value)[0] if value else None


def _parse_json(line: str, number: int) -> tuple[bool, LogEvent | None]:
    """Return (handled, event). A JSON line with a level is trusted about that level."""
    try:
        data = json.loads(line)
    except (ValueError, RecursionError):
        return False, None
    if not isinstance(data, dict):
        return False, None
    level = _first_text(data, "level", "severity")
    message = _first_text(data, "message", "msg")
    if not level or not message:
        return False, None
    if level.upper() not in _PROBLEM_LEVELS:
        return True, None
    return True, LogEvent(
        line_number=number,
        level=_PROBLEM_LEVELS[level.upper()],
        message=_mask(message),
        timestamp=_mask(_first_text(data, "timestamp", "time", "ts", "@timestamp")),
        service=_mask(_first_text(data, "service", "app", "component")),
    )


def _parse_text(line: str, number: int) -> LogEvent | None:
    match = _LEVEL.search(line)
    if not match:
        broken = _JSON_LEVEL.search(line) if line.lstrip().startswith("{") else None
        if not broken:
            return None
        level = _PROBLEM_LEVELS[broken[1].upper()]
        return LogEvent(line_number=number, level=level, message=line.strip())
    message = match[2].strip() or line.strip()
    service = None
    if bracket := _BRACKET_SERVICE.match(message):
        service, message = bracket[1], bracket[2]
    elif key := _KEY_SERVICE.search(line):
        service = key[1]
    time = _TIMESTAMP.search(line[: match.start()])
    return LogEvent(
        line_number=number,
        level=_PROBLEM_LEVELS[match[1]],
        message=message,
        timestamp=time[0] if time else None,
        service=service,
    )


def parse_events(text: str) -> list[LogEvent]:
    events = []
    for number, line in enumerate(text.splitlines(), start=1):
        handled, event = False, None
        if line.lstrip().startswith("{"):
            handled, event = _parse_json(line.strip(), number)
        if not handled:
            event = _parse_text(line, number)
        if event:
            events.append(event)
    return events


def fingerprint(event: LogEvent) -> str:
    """Give events that differ only by numbers the same id. Services stay separate."""
    key = f"{event.level}|{_VARIABLE.sub('#', event.message)}"
    if event.service:
        key += f"|{event.service}"
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def group_incidents(events: list[LogEvent]) -> list[Incident]:
    incidents: dict[str, Incident] = {}
    for event in events:
        key = fingerprint(event)
        if key not in incidents:
            incidents[key] = Incident(
                id=key,
                title=event.message[:200],
                level=event.level,
                service=event.service[:64] if event.service else None,
                count=0,
                line_numbers=[],
            )
        incident = incidents[key]
        incident.count += 1
        incident.line_numbers.append(event.line_number)
        if event.timestamp:
            # First and last in file order, which is time order in a normal log.
            incident.first_seen = incident.first_seen or event.timestamp[:40]
            incident.last_seen = event.timestamp[:40]
    return list(incidents.values())
