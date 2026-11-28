# DevOps Incident Analysis Suite

Upload an operations log, review the incidents found, then approve or reject the follow-up actions.

**Status: early version.** With an OpenRouter key, LLM agents classify incidents and suggest
fixes. Without one, keyword rules classify, and fixes are copied from the closest runbook.
The runbooks in `runbooks/` are sample content. Replace or review them before real use.
JIRA and Slack are simulated unless you set them up. Both have been tested only against a
local stand-in server, not a real workspace.

## What works
- Masks common secrets, email addresses and IPv4 addresses before the log enters the workflow.
- Finds warning and error lines, and groups repeats that differ only by numbers.
- Runs a LangGraph flow that pauses for human approval.
- Searches runbook sections with a local embedding model (`BAAI/bge-small-en-v1.5`) and
  LanceDB. Each fix cites a section or shows that none was cited.
- Keeps a model's citation only if that section was retrieved for the incident.
- Flags suggested steps that could delete data, stop something or change access, using code
  rather than a model. Approving them needs an extra confirmation, which the API enforces.
- Uses a classifier agent and a remediation agent, with replies checked against a schema.
- Sends up to 20 incidents in one request per agent, and can use a cheaper model to classify.
- Falls back to rules and runbook text, with a visible warning, when a model call or its reply fails.
- Treats log text as untrusted, and never lets the model lower the severity set by the rules.
- After approval, creates a JIRA ticket for each critical incident (at most 5), then posts one
  Slack message with fixes, cited runbooks, risk warnings and ticket links.
- Reuses an open ticket for the same incident, so approving it again does not create another.
- Offers a FastAPI backend and a Streamlit UI.

## Run (Windows PowerShell, Python 3.13)

First-time setup:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

To use LLM agents, copy the example settings, then add your key and model to `.env`.
Skip this to run with fixed rules.

```powershell
Copy-Item .env.example .env
```

Start the API:

```powershell
.venv\Scripts\python -m uvicorn app.api.main:app --reload
```

If you created `.env`, add `--env-file .env` to that command.

In a second terminal, start the UI:

```powershell
.venv\Scripts\python -m streamlit run ui/streamlit_app.py
```

Open <http://localhost:8501>, tick **Use the sample log**, then click **Analyze**.
API docs are at <http://127.0.0.1:8000/docs>. If the API runs elsewhere, set `API_URL` for the UI.

## Connect JIRA and Slack (optional)

Use a test workspace and a test project. Add these settings to `.env`, then restart the API with
`--env-file .env`. The UI warns you before an approval that will send real messages.

| Setting | Value |
|---|---|
| `SLACK_WEBHOOK_URL` | An incoming webhook URL for a test channel. Treat it like a password |
| `JIRA_BASE_URL` | Your site, such as `https://your-name.atlassian.net` |
| `JIRA_EMAIL` | The email of the account that owns the token |
| `JIRA_API_TOKEN` | A JIRA Cloud API token |
| `JIRA_PROJECT_KEY` | The test project's key, such as `OPS` |
| `JIRA_ISSUE_TYPE` | Optional. Defaults to `Task` |

## Checks

```powershell
.venv\Scripts\python -m ruff check .
```

```powershell
.venv\Scripts\python -m ruff format --check .
```

```powershell
.venv\Scripts\python -m vulture app ui --min-confidence 80
```

```powershell
.venv\Scripts\python -m pytest -q
```

## Runbook search score

```powershell
.venv\Scripts\python -m evals.retrieval_eval
```

Result on 28 Nov 2026 with the runbooks in this repository:

| Cases | Passed | Note |
|---|---|---|
| Calibration | 12 of 13 | Used to choose the match limit and to edit one description |
| Held out | 9 of 10 | Not used for tuning |

A case passes if the closest section is the expected one, or nothing matches when no runbook
applies. These are a few hand-written messages, so they are a smoke test, not an accuracy claim.
Both misses were wrong matches: a password line matched the login section, and a connection pool
message matched a network section. This scores search only, not the fixes.

## Limits
- Duplicate tickets are prevented by searching for an open ticket with the incident's label,
  and by remembering recent tickets for 10 minutes. Run one API process. After a restart, only
  the search protects you, and a very new ticket may not be searchable yet.
- Incidents match when level and message are the same apart from numbers. Two services with the
  same message share one ticket, and an existing ticket is not updated.
- Each approved analysis posts its own Slack message. A failed send is not retried. Fix the cause,
  then analyze and approve again.
- A cited runbook can be the wrong match. With a model, a citation also does not prove that the
  steps follow it. Compare them before approving.
- The first search downloads the embedding model if it is not cached, so it needs a network
  connection. Restart the API after editing a runbook. Set `RUNBOOK_SEARCH=off` to skip search.
- Masking relies on patterns and will miss some private data. Use made-up logs for demos.
- Analyses are held in memory and are lost when the API restarts. Run one API process.
- The API has no sign-in or rate limit. With any key, token or webhook set, run it only on your
  own computer, and give the model key a spending limit. Add both before putting it online.
- With a key set, masked incident messages and matching runbook sections are sent to
  OpenRouter and the chosen model.
- Hidden instructions in a log can still affect the suggested text. Review it before approving.
- The risk check matches known wording. It misses some risks and flags some harmless text.
- Tests use a fake model or a local stand-in server. They do not measure answer quality.

See [ARCHITECTURE.md](ARCHITECTURE.md) for how the parts fit together.
