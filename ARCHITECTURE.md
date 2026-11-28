# Architecture

```
Streamlit UI -> FastAPI -> mask log -> LangGraph
  ingest -> classify -> retrieve -> remediate -> safety_check -> cookbook
  -> approval (pause) -> jira -> slack
```

- A log with no warnings or errors ends after `ingest`.
- A rejected analysis ends after `approval`, with no actions.

| Path | Responsibility |
|---|---|
| `app/schemas/models.py` | Shared data formats |
| `app/security/redact.py` | Masking |
| `app/security/risk.py` | Flags risky suggested steps |
| `app/security/access.py` | Access key and usage limit |
| `app/ingest/parser.py` | Log parsing and grouping |
| `app/rag/index.py` | Runbook chunks, local embeddings and LanceDB search |
| `runbooks/` | Sample runbooks, one chunk per `##` section |
| `evals/` | Classifier and runbook search cases with scoring scripts |
| `app/agents/llm.py` | Model setup, safe prompt format and checked replies |
| `app/agents/classifier.py` | Classifier agent, with keyword rules as fallback |
| `app/agents/remediation.py` | Remediation agent, with fixed advice as fallback |
| `app/agents/cookbook.py` | Checklist (no model) |
| `app/integrations/` | JIRA and Slack clients, with simulation when not set up |
| `app/graph/workflow.py` | Workflow and approval pause |
| `app/graph/trace.py` | Records what each step did |
| `app/api/main.py` | HTTP endpoints |
| `ui/streamlit_app.py` | User interface |
| `scripts/start.py`, `Dockerfile`, `render.yaml` | One-container deployment |

## API
| Method and path | Purpose |
|---|---|
| `GET /health` | Health check, always open |
| `GET /session` | Check an access key |
| `POST /analyses` | Send `{"content": "..."}` and get a report |
| `GET /analyses/{id}` | Read a report |
| `POST /analyses/{id}/decision` | Send `{"approved": true}` or `false`, once |

When `APP_ACCESS_KEY` is set, every route except `/health` needs it in the `X-Access-Key` header
(the API's generated docs pages stay readable). `POST /analyses` returns 429 above the usage limit.

If the report lists `risks`, approving also needs `"risks_acknowledged": true`.

## Design decisions
- **Mask first.** LangGraph checkpoints its input, so masking happens before the graph starts.
  Start every run with `start_analysis` in `app/graph/workflow.py`.
- **Approve before acting.** JIRA and Slack steps are only reachable after approval.
- **Check advice in code.** A prompt asked the model not to suggest deleting data, but a real run
  still suggested truncating files. `safety_check` flags such steps whichever engine wrote them.
  It flags rather than removes them, and cannot catch every risk.
- **One chunk per section.** Each section covers one problem, so a citation names something a
  reader can check. The title and symptoms are embedded; the steps are returned with them.
- **Local embeddings.** Searching sends no log text to an outside service.
- **No match is a valid result.** Sections beyond a cosine distance of 0.35 are dropped. Up to
  two candidates reach the model, which may reject both.
- **Checked citations.** Code removes any citation that was not retrieved for that incident.
- **Index rebuilt on start.** It lives in a temporary folder, so it matches the files.
- **Nothing leaves before approval.** Only the `jira` and `slack` steps send messages.
- **One ticket per open incident.** Each ticket is labelled `incident-<fingerprint>`. JIRA is
  searched for an open one before creating. If the search fails, nothing is created.
- **No automatic retries.** A request that timed out may still have succeeded. After a JIRA
  failure, the remaining tickets are skipped, and Slack is still told.
- **Safe errors.** Error text and logs from these clients hold only a status code or error type,
  because a webhook URL is a secret.
- **Safe content.** Slack text is escaped so log text cannot create mentions or links. JIRA
  descriptions use plain text nodes. Risky steps are marked in both.
- **One decision per analysis.** A lock in the API blocks simultaneous approvals within one process.
- **Rules as fallback.** A failed or badly formed model reply never stops an analysis. The report
  lists a warning, and each result records whether a model or the rules produced it.
- **Severity floor.** The model may raise an incident's severity but never lower it, so log text
  cannot talk it into skipping a ticket.
- **Untrusted input.** Incidents are sent as escaped JSON inside a data block, and the prompt says
  not to follow instructions in it. This lowers the risk of prompt injection but cannot remove it.
- **Cost limits.** One request per agent covers at most 20 incidents, most severe first, with a
  capped reply length. `OPENROUTER_FAST_MODEL` can route classification to a cheaper model.
- **Traceable.** Each node is wrapped to add one entry to the run's trace: the agent, what it
  did and how long it took.
- **Public UI, private API.** In the container only the UI listens publicly. The UI sends the
  user's access key to the API, which makes the check, so the UI cannot skip it.
- **Bounded memory.** Only the newest 200 analyses are kept, including their checkpoints.
- **No retries.** Each request has a 30-second timeout setting. The OpenRouter SDK's default
  retries are turned off in `app/agents/llm.py`, because they can last up to an hour.
