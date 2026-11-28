"""Upload a log, review the findings, then approve or reject the actions."""

import os
from pathlib import Path

import httpx
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")
SAMPLE_LOG = Path(__file__).parent.parent / "samples" / "incident.log"
# Matches the API's limit, so that an oversized file is refused with a clear message.
MAX_LOG_CHARS = 1_000_000
# A log with thousands of different errors would otherwise freeze the page.
MAX_FIX_BLOCKS = 25
MAX_CHECKLIST_LINES = 100
SEVERITY_ORDER = ["critical", "high", "medium", "low"]


def auth_headers() -> dict:
    key = st.session_state.get("access_key", "")
    return {"X-Access-Key": key} if key else {}


def require_sign_in() -> None:
    """Show only the sign-in form until the API accepts the access key."""
    if st.session_state.get("signed_in"):
        return
    try:
        response = httpx.get(f"{API_URL}/session", headers=auth_headers(), timeout=30)
    except httpx.HTTPError as error:
        st.error(f"Could not reach the API at {API_URL}: {type(error).__name__}")
        st.stop()
    if response.status_code == 200:
        st.session_state.signed_in = True
        return
    if response.status_code != 401:
        st.error(f"The API returned {response.status_code}.")
        st.stop()

    if "access_key" in st.session_state:
        st.error("That access key was not accepted.")
    with st.form("sign-in"):
        key = st.text_input("Access key", type="password")
        submitted = st.form_submit_button("Sign in")
    if submitted:
        if key and key.isascii():
            st.session_state.access_key = key.strip()
            st.rerun()
        st.error("Enter the access key you were given.")
    st.stop()


def call_api(path: str, payload: dict) -> bool:
    """Store the returned report. Show an error and return False if the call fails."""
    try:
        response = httpx.post(f"{API_URL}{path}", json=payload, headers=auth_headers(), timeout=120)
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        st.error(f"The API returned {error.response.status_code}: {error.response.text[:300]}")
        return False
    except httpx.HTTPError as error:
        st.error(f"Could not reach the API at {API_URL}: {error}")
        return False
    st.session_state.report = response.json()
    return True


def show_fixes(report: dict) -> None:
    """One expandable block for each incident: what happened, why and what to do."""
    st.subheader("Fixes and reasons")
    fixes = {fix["incident_id"]: fix for fix in report["remediations"]}
    sources = {section["ref"]: section for section in report["sources"]}
    if sources:
        st.caption("A cited runbook section can be the wrong match. Compare it with the incident.")
    ranked = sorted(report["incidents"], key=lambda i: SEVERITY_ORDER.index(i["severity"]))
    if len(ranked) > MAX_FIX_BLOCKS:
        st.caption(
            f"Showing the {MAX_FIX_BLOCKS} most severe of {len(ranked)}. "
            "The downloaded checklist has every step."
        )
    for incident in ranked[:MAX_FIX_BLOCKS]:
        fix = fixes[incident["id"]]
        with st.expander(f"Fix {incident['severity']}: {incident['category']} ({incident['id']})"):
            # st.text shows log and model output as plain text, never as markdown or HTML.
            seen = f"{incident['first_seen'] or 'unknown'} to {incident['last_seen'] or 'unknown'}"
            lines = ", ".join(map(str, incident["line_numbers"][:20]))
            st.text(
                f"{incident['title']}\nService: {incident['service'] or 'not in the log'}\n"
                f"Seen: {seen}\nLog lines: {lines}"
            )
            st.text(f"Why: {fix['rationale']}")
            st.text("\n".join(f"{n}. {step}" for n, step in enumerate(fix["steps"], 1)))
            st.text(f"Written by: {fix['generated_by']} | Cites: {fix['runbook'] or 'no runbook'}")
            if section := sources.get(fix["runbook"]):
                steps = "\n".join(f"{n}. {step}" for n, step in enumerate(section["steps"], 1))
                st.caption("Cited runbook section")
                st.text(f"{section['symptoms']}\n\n{steps}")


def show_trace(trace: list[dict]) -> None:
    st.subheader("Agent trace")
    st.dataframe(
        [
            {
                "agent": entry["agent"],
                "what it did": entry["summary"],
                # Text, so that the reviewer's row can be blank instead of "nan".
                "time (ms)": "-" if entry["duration_ms"] is None else str(entry["duration_ms"]),
            }
            for entry in trace
        ],
        hide_index=True,
    )


def show_report(report: dict) -> None:
    st.caption(f"Status: {report['status']} | Values masked: {report['redactions']}")
    for warning in report["warnings"]:
        st.warning(warning)
    if not report["incidents"]:
        st.info("No errors or warnings found.")
        return

    st.subheader("Incidents")
    columns = ("severity", "category", "service", "count", "first_seen", "classified_by", "title")
    st.dataframe([{k: item[k] for k in columns} for item in report["incidents"]], hide_index=True)
    if report["risks"]:
        st.error(f"{len(report['risks'])} suggested step(s) could cause harm. Check them first.")
        for flag in report["risks"]:
            st.text(f"{', '.join(flag['reasons']).upper()}\n{flag['step']}")

    show_fixes(report)

    st.subheader("Checklist")
    st.text("\n".join(f"- {step}" for step in report["checklist"][:MAX_CHECKLIST_LINES]))
    if len(report["checklist"]) > MAX_CHECKLIST_LINES:
        st.caption(f"Showing {MAX_CHECKLIST_LINES} steps. Download the checklist to see all.")
    from_model = sum(item["generated_by"] == "llm" for item in report["remediations"])
    st.caption(
        f"Fixes written by the model: {from_model} of {len(report['remediations'])}. "
        "Review every step before approving."
    )
    st.download_button(
        "Download checklist",
        data="".join(f"- [ ] {step}\n" for step in report["checklist"]),
        file_name=f"checklist-{report['analysis_id'][:8]}.md",
        mime="text/markdown",
    )

    if report["status"] == "awaiting_approval":
        show_decision(report)

    show_notifications(report["notifications"])
    show_trace(report["trace"])


def show_decision(report: dict) -> None:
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
require_sign_in()

uploaded = st.file_uploader("Log file", type=["log", "txt"])
use_sample = st.checkbox("Use the sample log")

if st.button("Analyze", disabled=not (uploaded or use_sample)):
    if uploaded:
        content = uploaded.getvalue().decode("utf-8", errors="replace")
    else:
        content = SAMPLE_LOG.read_text(encoding="utf-8")
    st.session_state.pop("report", None)
    if not content.strip():
        st.error("The file is empty.")
    elif len(content) > MAX_LOG_CHARS:
        st.error(f"The log is too large. The limit is {MAX_LOG_CHARS:,} characters.")
    else:
        call_api("/analyses", {"content": content})

if "report" in st.session_state:
    show_report(st.session_state.report)
