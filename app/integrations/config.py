"""Read JIRA and Slack settings from the environment.

Error messages name the setting but never show its value.
"""

import os
import re
from urllib.parse import urlsplit

from app.integrations.jira import JiraClient
from app.integrations.slack import SlackClient

_JIRA_SETTINGS = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY")


def _require_safe_url(name: str, url: str) -> None:
    """Credentials may only travel over HTTPS, or to this computer for testing."""
    parts = urlsplit(url)
    local = parts.hostname in ("127.0.0.1", "localhost")
    if not parts.hostname or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise RuntimeError(f"{name} must be an https:// URL.")


def load_jira() -> JiraClient | None:
    values = {name: os.getenv(name, "").strip() for name in _JIRA_SETTINGS}
    if not any(values.values()):
        return None
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise RuntimeError(f"JIRA is only partly set up. Missing: {', '.join(missing)}")
    _require_safe_url("JIRA_BASE_URL", values["JIRA_BASE_URL"])
    if not re.fullmatch(r"[A-Z][A-Z0-9_]+", values["JIRA_PROJECT_KEY"]):
        raise RuntimeError("JIRA_PROJECT_KEY must look like OPS: capitals and digits.")
    return JiraClient(
        base_url=values["JIRA_BASE_URL"],
        email=values["JIRA_EMAIL"],
        api_token=values["JIRA_API_TOKEN"],
        project_key=values["JIRA_PROJECT_KEY"],
        issue_type=os.getenv("JIRA_ISSUE_TYPE", "").strip() or "Task",
    )


def load_slack() -> SlackClient | None:
    url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not url:
        return None
    _require_safe_url("SLACK_WEBHOOK_URL", url)
    return SlackClient(url)
