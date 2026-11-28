# DevOps Incident Analysis Suite

Upload an operations log. A LangGraph flow of agents finds the incidents, explains and suggests
fixes backed by runbooks, and builds a checklist. After a person approves, it creates JIRA tickets
and posts a Slack message.

With an OpenRouter key, LLM agents classify incidents and write the fixes. Without one, keyword
rules classify, and fixes are copied from the closest runbook. JIRA and Slack are simulated unless
you set them up. The runbooks in `runbooks/` are sample content: review them before real use.

## Agents

```mermaid
flowchart LR
  A[Log reader] --> B[Classifier agent]
  B --> C[Runbook search]
  C --> D[Remediation agent]
  D --> E[Safety check]
  E --> F[Cookbook agent]
  F --> G{Human approval}
  G -->|approve| H[JIRA agent]
  H --> I[Notification agent]
  G -->|reject| J[Stop]
```

| Agent or step | What it does | Uses a model |
|---|---|---|
| Log reader | Reads text and JSON log lines, extracts time and service, groups repeats | No |
| Classifier | Sets a category and severity for each incident | Yes, with rules as fallback |
| Runbook search | Finds matching runbook sections with local embeddings and LanceDB | Embedding model only |
| Remediation | Suggests steps with a reason, and cites a runbook section | Yes, with runbook text as fallback |
| Safety check | Flags steps that could delete data, stop something or change access | No |
| Cookbook | Orders all steps into one checklist, most severe first | No |
| JIRA | Creates a ticket for each critical incident, reusing an open one | No |
| Notification | Posts one Slack summary with fixes and ticket links | No |

The UI shows an **agent trace**: what each step did and how long it took.

## Safety and cost controls

- Masks common secrets, email addresses and IPv4 addresses before the log enters the workflow,
  because LangGraph saves its input.
- Treats log text as untrusted. The model can raise a severity but never lower the one set by
  the rules.
- Keeps a model's citation only if that section was retrieved for that incident.
- Checks suggested steps in code. Approving a risky step needs an extra confirmation, which the
  API enforces.
- Sends nothing to JIRA or Slack before approval.
- Optional access key for the whole app, which the container requires. A usage limit caps the
  number of analyses per hour.
- Sends up to 20 incidents in one request per agent, can use a cheaper model to classify, caps
  reply length, and turns off the SDK's automatic retries.
- A failed or badly formed model reply falls back to rules and shows a warning.

## Run on Windows (PowerShell, Python 3.13)

First-time setup:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

Optional: copy the example settings, then fill in what you want to use. Without `.env`, the app
uses rules and simulates JIRA and Slack.

```powershell
Copy-Item .env.example .env
```

Start the API (leave out `--env-file .env` if you did not create it):

```powershell
.venv\Scripts\python -m uvicorn app.api.main:app --reload --env-file .env
```

In a second terminal, start the UI:

```powershell
.venv\Scripts\python -m streamlit run ui/streamlit_app.py
```

Open <http://localhost:8501>, tick **Use the sample log**, then click **Analyze**.
API docs are at <http://127.0.0.1:8000/docs>. If the API runs elsewhere, set `API_URL` for the UI.

## Settings

| Setting | Meaning |
|---|---|
| `OPENROUTER_API_KEY` | Turns on the LLM agents |
| `OPENROUTER_MODEL` | Required with a key |
| `OPENROUTER_FAST_MODEL` | Optional cheaper model for classification |
| `RUNBOOK_SEARCH` | Set to `off` to skip runbook search |
| `APP_ACCESS_KEY` | Shared key to use the app, at least 16 characters |
| `REQUIRE_ACCESS_KEY` | `on` stops the API from starting without a key. The container sets it |
| `ANALYSES_PER_HOUR` | Usage limit for everyone together. Defaults to 30 |
| `SLACK_WEBHOOK_URL` | Incoming webhook for a test channel. Treat it like a password |
| `JIRA_BASE_URL` | Your site, such as `https://your-name.atlassian.net` |
| `JIRA_EMAIL` | Email of the account that owns the token |
| `JIRA_API_TOKEN` | JIRA Cloud API token |
| `JIRA_PROJECT_KEY` | Project key, such as `OPS` |
| `JIRA_ISSUE_TYPE` | Optional. Defaults to `Task` |

Set all four required JIRA settings or none. The UI warns you before an approval that will send
real messages.

## Deploy

The `Dockerfile` runs both processes in one container. Only the UI is exposed; the API listens
inside the container. The embedding model is downloaded while the image is built.

**Status:** the start script was tested on Windows. The image has not been built or deployed yet;
the CI workflow includes a job that builds it and checks that it runs.

On Render:

1. Push this repository to GitHub, and check that both CI jobs pass.
2. In Render, create a **Blueprint** from the repository. It reads `render.yaml`.
3. Enter `APP_ACCESS_KEY` (a long random value) and any model, Slack or JIRA settings. Give the
   model key a spending limit.
4. Open the service URL and sign in with the access key.

Memory: on Windows the app used about 460 MB after one analysis, most of it for the local
embedding model. That is too close to a 512 MB limit, so `render.yaml` selects the paid
`standard` plan. Check its current price first. Linux memory use has not been measured.

Any container host works the same way: build the image, set `APP_ACCESS_KEY`, send traffic to
the port in `PORT` (default 8501), and run **one** instance.

To run the container locally with Docker:

```bash
docker build -t incident-suite .
docker run -p 8501:8501 -e APP_ACCESS_KEY=choose-a-long-random-key incident-suite
```

## Checks

```powershell
.venv\Scripts\python -m ruff check .
```

```powershell
.venv\Scripts\python -m ruff format --check .
```

```powershell
.venv\Scripts\python -m vulture app ui evals scripts --min-confidence 80
```

```powershell
.venv\Scripts\python -m pytest -q
```

Tests use a fake model and a local stand-in for JIRA and Slack, so they need no keys. They do not
measure answer quality. **JIRA and Slack have not been tried against a real workspace.**

## Evaluations

Both sets are small, hand-written smoke tests, not accuracy claims. Results are from 28 Nov 2026.

**Classifier** (18 labelled lines, one of them with a hidden instruction):

```powershell
.venv\Scripts\python -m evals.classifier_eval
```

| Engine | Category | Severity | Rated too low |
|---|---|---|---|
| Keyword rules (fallback) | 9 of 18 | 12 of 18 | 6 |
| LLM | Not measured yet | Not measured yet | Not measured yet |

The rules miss rewordings and have no network or application keywords. Add `--live`, with the
model settings in your environment, to score the model. That makes paid requests.

**Runbook search:**

```powershell
.venv\Scripts\python -m evals.retrieval_eval
```

| Cases | Passed | Note |
|---|---|---|
| Calibration | 12 of 13 | Used to choose the match limit and to edit one description |
| Held out | 9 of 10 | Not used for tuning |

A case passes if the closest section is the expected one, or nothing matches when no runbook
applies. Both misses were wrong matches: a password line matched the login section, and a
connection pool message matched a network section. Neither evaluation scores the written fixes.

## Limits

- One shared access key; there are no user accounts or roles. The usage limit is shared too, so
  one user can use it up. Wrong keys are not rate limited, so use a long random key.
- Analyses and usage counts are kept in memory. They are lost on restart, only the newest 200
  analyses are kept, and only one instance may run.
- Duplicate tickets are prevented by searching for an open ticket with the incident's label,
  and by remembering recent tickets for 10 minutes. After a restart only the search protects you,
  and a very new ticket may not be searchable yet.
- Incidents match when level, service and message are the same apart from numbers. An existing
  ticket is not updated.
- Each approved analysis posts its own Slack message. A failed send is not retried. Fix the
  cause, then analyze and approve again.
- Log formats: JSON lines with `level` and `message` (or `msg`), and text lines with an upper-case
  level. Multi-line stack traces are not joined.
- A cited runbook can be the wrong match. With a model, neither the reason nor the citation proves
  that the steps are right. Compare them before approving.
- The risk check matches known wording. It misses some risks and flags some harmless text.
- Masking relies on patterns and will miss some private data. Use made-up logs for demos.
- With a model key set, masked incident messages, service names and matching runbook sections are
  sent to OpenRouter and the chosen model.
- Hidden instructions in a log can still affect the suggested text. Review it before approving.
- The app does not show token use or cost.
- When running without the container, the first search downloads the embedding model if it is not
  cached. Restart the API after editing a runbook.

See [ARCHITECTURE.md](ARCHITECTURE.md) for how the parts fit together, and
[docs/DEMO.md](docs/DEMO.md) for the demo script.
