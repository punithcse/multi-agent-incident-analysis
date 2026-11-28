"""Upload a log, review the findings, then approve or reject the actions."""

import os
from pathlib import Path

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
SAMPLE_LOG = Path(__file__).parent.parent / "samples" / "incident.log"


def call_api(path: str, payload: dict) -> bool:
    """Store the returned report. Show an error and return False if the call fails."""
    try:
        response = httpx.post(f"{API_URL}{path}", json=payload, timeout=120)
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        st.error(f"The API returned {error.response.status_code}: {error.response.text[:300]}")
        return False
    except httpx.HTTPError as error:
        st.error(f"Could not reach the API at {API_URL}: {error}")
        return False
    st.session_state.report = response.json()
    return True


def show_sources(report: dict) -> None:
    st.subheader("Runbook sources")
    titles = {item["id"]: item["title"] for item in report["incidents"]}
    for fix in report["remediations"]:
        st.text(f"{titles[fix['incident_id']]}\n  Cites: {fix['runbook'] or 'no runbook'}")
    if report["sources"]:
        st.caption("A cited section can be the wrong match. Compare it with the incident.")
    for section in report["sources"]:
        with st.expander(section["ref"]):
            steps = "\n".join(f"{n}. {step}" for n, step in enumerate(section["steps"], 1))
            st.text(f"{section['symptoms']}\n\n{steps}")


def show_report(report: dict) -> None:
    st.caption(f"Status: {report['status']} | Values masked: {report['redactions']}")
    for warning in report["warnings"]:
        st.warning(warning)
    if not report["incidents"]:
        st.info("No errors or warnings found.")
        return

    st.subheader("Incidents")
    st.dataframe(
        [
            {k: item[k] for k in ("severity", "category", "classified_by", "count", "title")}
            for item in report["incidents"]
        ],
        hide_index=True,
    )
    if report["risks"]:
        st.error(f"{len(report['risks'])} suggested step(s) could cause harm. Check them first.")
        for flag in report["risks"]:
            # st.text shows model output as plain text, never as markdown or HTML.
            st.text(f"{', '.join(flag['reasons']).upper()}\n{flag['step']}")

    show_sources(report)

    st.subheader("Checklist")
    for step in report["checklist"]:
        st.text(f"- {step}")
    from_model = sum(item["generated_by"] == "llm" for item in report["remediations"])
    st.caption(
        f"Fixes written by the model: {from_model} of {len(report['remediations'])}. "
        "Review every step before approving."
    )

    if report["status"] == "awaiting_approval":
        live = " and ".join(name.upper() for name in report["live_channels"])
        if live:
            st.warning(f"Approving sends real messages to {live}.")
        else:
            st.info("JIRA and Slack are not set up, so approving only simulates them.")
        acknowledged = False
        if report["risks"]:
            # The key includes the analysis id, so a tick never carries over to a new one.
            acknowledged = st.checkbox(
                "I have reviewed the risky steps", key=f"ack-{report['analysis_id']}"
            )
        approve, reject = st.columns(2)
        decision = None
        blocked = bool(report["risks"]) and not acknowledged
        if approve.button("Approve", type="primary", disabled=blocked):
            decision = True
        if reject.button("Reject"):
            decision = False
        path = f"/analyses/{report['analysis_id']}/decision"
        payload = {"approved": decision, "risks_acknowledged": acknowledged}
        if decision is not None and call_api(path, payload):
            st.rerun()

    show_notifications(report["notifications"])


def show_notifications(notifications: list[dict]) -> None:
    for note in notifications:
        line = f"{note['delivery'].capitalize()} {note['channel']}: {note['summary']}"
        if note["delivery"] == "failed":
            st.error(line)
        else:
            st.text(line)
        if note["url"]:
            st.text(note["url"])
    if any(note["delivery"] in ("failed", "skipped") for note in notifications):
        st.caption(
            "Something was not sent. Fix the cause, then analyze and approve again. "
            "Open JIRA tickets are reused."
        )


st.title("DevOps Incident Analysis Suite")

uploaded = st.file_uploader("Log file", type=["log", "txt"])
use_sample = st.checkbox("Use the sample log")

if st.button("Analyze", disabled=not (uploaded or use_sample)):
    if uploaded:
        content = uploaded.getvalue().decode("utf-8", errors="replace")
    else:
        content = SAMPLE_LOG.read_text(encoding="utf-8")
    st.session_state.pop("report", None)
    call_api("/analyses", {"content": content})

if "report" in st.session_state:
    show_report(st.session_state.report)
