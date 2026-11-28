"""Flag suggested steps that could cause harm if someone runs them.

This runs in code, so it does not depend on a model following its instructions. It matches
known wording only: it misses some risks, and it errs towards flagging (for example,
"do not delete logs" is flagged too). A person must still review every step.
"""

import re

from app.schemas.models import Remediation, RiskFlag

_RULES = {
    "may delete or overwrite data": (
        r"\b(delet(e|es|ed|ing|ion)|remov(e|es|ed|ing|al)|truncat\w*|purg\w*|wip(e|es|ed|ing)"
        r"|eras\w*|shred|prun(e|es|ed|ing)|scrub\w*|mkfs\w*|rm\s+-\w+"
        r"|drop\s+(the\s+)?(table|database|schema|index|collection)"
        r"|flush(all|db)|reset\s+--hard)\b"
    ),
    "may stop or restart something": (
        r"\b(kill|kills|killing|pkill|killall|pg_(terminate|cancel)_backend|terminat\w*"
        r"|restart\w*|reboot\w*|shut\s*down|recycl(e|es|ing)|drain\w*"
        r"|stop\s+(the\s+|all\s+)?\w*\s*(service|worker|process|server|pod|container|database))\b"
    ),
    "may block or change access": (
        r"\b(block|ban|revok\w*|deny|disabl\w*|iptables|firewall|chmod|chown"
        r"|lock\s+(the\s+|out\s+)?(user|account))\b"
    ),
    "may change credentials": (
        r"\b(rotat\w*|reset\w*|chang\w*)\b[^.;]{0,40}?\b(credential|password|secret|token|key)s?\b"
        r"|\b(credential|password|secret|token|key)\s+(reset|rotation|change)s?\b"
    ),
}

_PATTERNS = {reason: re.compile(rule, re.IGNORECASE) for reason, rule in _RULES.items()}


def risk_reasons(step: str) -> list[str]:
    return [reason for reason, pattern in _PATTERNS.items() if pattern.search(step)]


def find_risks(remediations: list[Remediation]) -> list[RiskFlag]:
    return [
        RiskFlag(incident_id=item.incident_id, step=step, reasons=reasons)
        for item in remediations
        for step in item.steps
        if (reasons := risk_reasons(step))
    ]
