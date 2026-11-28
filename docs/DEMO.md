# Demo script (2 to 3 minutes)

Record only what works on the day. Use the sample log or another made-up log.

## Before recording

- Use a test Slack channel and a test JIRA project. Close or delete old demo tickets, so that the
  first approval creates new ones.
- Check that no key, token, webhook URL, personal email or real log can appear on screen. This
  includes `.env`, terminals, browser tabs, bookmarks and notifications.
- Run the whole flow once. The first analysis after a start is slower.
- If a model is set, check that its results show `llm` and that there are no warnings.

## Script

| Time | On screen | Say |
|---|---|---|
| 0:00 | Title and the sample log | "During an outage, engineers read long logs by hand. This suite turns a log into reviewed actions." |
| 0:20 | Sign in, then analyze the sample log | "Private values are masked before the workflow sees the log." |
| 0:35 | Incident table | "Repeated lines are grouped. Each incident has a category, severity, service and time." |
| 0:55 | Open one fix | "Each fix has a reason, steps and the runbook section it cites, so you can check it." |
| 1:15 | Risk warning | "Code, not the model, flags steps that could cause harm. Approval needs an extra tick." |
| 1:35 | Approve, then show JIRA and Slack | "Nothing is sent before approval. Critical incidents become tickets, and Slack gets the summary." |
| 2:05 | Analyze and approve again | "The open tickets are reused, so there are no duplicates." |
| 2:20 | Agent trace and architecture | "LangGraph runs the agents and pauses for a person. The trace shows each step." |
| 2:40 | Evaluation table in the README | "We publish our test results, including where the rules fail." |

## A true story you can use

In our first run with a real model, the prompt said not to suggest deleting data. The model still
suggested truncating files. That is why the app also checks the advice in code.

## Do not claim

- That JIRA or Slack work, until you have seen them work with your test workspace.
- That the app is deployed, until the URL works in a private browser window.
- An accuracy figure. The evaluations are small smoke tests.
