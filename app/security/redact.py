"""Mask common secrets and personal data before anything else reads a log.

Pattern matching cannot catch every secret, so treat this as one layer of protection.
"""

import re


def _mask_value(match: re.Match) -> str:
    # Keeping the quotes keeps a JSON line readable by the parser.
    quote = match[3][0] if match[3][0] in "\"'" else ""
    return f"{match[1]}{match[2]}{quote}[REDACTED]{quote}"


_PATTERNS = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [REDACTED]"),
    (
        re.compile(
            r"(?i)\b([\w-]*(?:password|passwd|secret|token|api[_-]?key))"
            # A quoted value may contain escaped quotes, as it does in JSON.
            r"([\"']?\s*[=:]\s*)(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|[^\s,;&]+)"
        ),
        _mask_value,
    ),
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\s/@]+@"), r"\1[REDACTED]@"),
    (re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"), "[EMAIL]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[IP]"),
]


def redact(text: str) -> tuple[str, int]:
    """Return the masked text and the number of replacements made."""
    total = 0
    for pattern, replacement in _PATTERNS:
        text, count = pattern.subn(replacement, text)
        total += count
    return text, total
