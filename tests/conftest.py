import os

# Tests must never call a paid model or message a real workspace, even if this computer
# has keys set.
for name in (
    "OPENROUTER_API_KEY",
    "APP_ACCESS_KEY",
    "REQUIRE_ACCESS_KEY",
    "ANALYSES_PER_HOUR",
    "SLACK_WEBHOOK_URL",
    "JIRA_BASE_URL",
    "JIRA_EMAIL",
    "JIRA_API_TOKEN",
    "JIRA_PROJECT_KEY",
    "JIRA_ISSUE_TYPE",
):
    os.environ.pop(name, None)
os.environ["LANGSMITH_TRACING"] = "false"
# Tests must not download the embedding model.
os.environ["RUNBOOK_SEARCH"] = "off"
