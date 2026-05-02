from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import streamlit as st


DEFAULT_LINKS = {
    "Kanboard": "https://kanboard.aurecly.localhost:8443",
    "Mailpit": "https://mail.aurecly.localhost:8443",
    "Grafana": "https://grafana.aurecly.localhost:8443",
    "Authelia": "https://auth.aurecly.localhost:8443",
}


def load_state() -> dict[str, Any]:
    path = Path(os.environ.get("ORCHESTRATOR_STATE_DIR", "/app/state")) / "pipeline_state.json"
    if not path.exists():
        return {
            "candidates": [],
            "columns": [],
            "events": [],
            "state_file_missing": True,
            "vacancy": {"title": "No vacancy seeded yet", "stack": ""},
        }
    return json.loads(path.read_text(encoding="utf-8"))


def service_url(name: str) -> str:
    return os.environ.get(f"{name.upper()}_PUBLIC_URL", DEFAULT_LINKS[name])


def candidate_score(candidate: dict[str, Any]) -> int:
    return int(candidate.get("cv_screen", {}).get("score", 0))


def candidate_decision(candidate: dict[str, Any]) -> str:
    return str(candidate.get("cv_screen", {}).get("decision") or "pending")


def next_action(candidate: dict[str, Any]) -> str:
    state = str(candidate.get("state", "Unknown"))
    decision = candidate_decision(candidate)
    if "rejected" in state.lower() or decision == "reject":
        return "Closed"
    if state == "Screening sent":
        return "Wait reply"
    if state == "Screening answered":
        return "Score answer"
    if state == "Test sent":
        return "Wait test"
    if state == "Test submitted":
        return "Evaluate test"
    if state == "Final interview":
        return "Schedule slot"
    return "Bot intake"


def pipeline_counts(state: dict[str, Any]) -> Counter[str]:
    return Counter(str(candidate.get("state", "Unknown")) for candidate in state.get("candidates", []))


def outbound_mail_count(candidates: list[dict[str, Any]]) -> int:
    return sum(1 for candidate in candidates if candidate.get("last_email", {}).get("sent_via_mailpit"))


def active_count(candidates: list[dict[str, Any]]) -> int:
    return sum(1 for candidate in candidates if "rejected" not in str(candidate.get("state", "")).lower())


def rejected_count(candidates: list[dict[str, Any]]) -> int:
    return sum(1 for candidate in candidates if "rejected" in str(candidate.get("state", "")).lower())


def avg_score(candidates: list[dict[str, Any]]) -> int:
    scored = [candidate_score(candidate) for candidate in candidates if candidate.get("cv_screen")]
    if not scored:
        return 0
    return round(sum(scored) / len(scored))


def summarize(text: str, limit: int = 220) -> str:
    compact = " ".join(str(text or "").split())
    if len(compact) <= limit:
        return compact or "Not generated yet."
    return compact[: limit - 1].rstrip() + "..."


def format_time(value: Optional[str]) -> str:
    if not value:
        return "-"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return value


def join_signals(items: list[str], limit: int = 4) -> str:
    if not items:
        return "none"
    visible = [str(item) for item in items[:limit]]
    if len(items) > limit:
        visible.append(f"+{len(items) - limit}")
    return ", ".join(visible)


def table_rows(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for candidate in sorted(candidates, key=candidate_score, reverse=True):
        screen = candidate.get("cv_screen", {})
        rows.append(
            {
                "Score": candidate_score(candidate),
                "Candidate": candidate.get("name", "Unknown"),
                "State": candidate.get("state", "Unknown"),
                "Decision": candidate_decision(candidate),
                "Positive signals": join_signals(list(screen.get("positive_signals") or [])),
                "Missing": join_signals(list(screen.get("missing_signals") or [])),
                "Next": next_action(candidate),
            }
        )
    return rows


def render_sidebar(state: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    counts = pipeline_counts(state)
    columns = state.get("columns") or sorted(counts.keys())

    st.sidebar.header("Pipeline")
    if columns:
        for column in columns:
            st.sidebar.metric(str(column), counts.get(column, 0))
    else:
        st.sidebar.caption("No pipeline columns yet.")

    st.sidebar.header("Services")
    st.sidebar.write(f"Kanboard: linked")
    st.sidebar.write(f"Mailpit: {outbound_mail_count(candidates)} mail")
    st.sidebar.write(f"Nullclaw: {'healthy' if state.get('nullclaw_healthy') else 'unknown'}")
    st.sidebar.write("Test runner: watching")
    st.sidebar.write("Grafana: linked")

    st.sidebar.header("Quick links")
    for name in ("Kanboard", "Mailpit", "Grafana", "Authelia"):
        st.sidebar.link_button(f"Open {name}", service_url(name), width="stretch")


def render_kpis(state: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    cols = st.columns(6)
    cols[0].metric("Total", len(candidates), help="Candidates tracked")
    cols[1].metric("Active", active_count(candidates), help="Still in funnel")
    cols[2].metric("Rejected", rejected_count(candidates), help="Closed by bot")
    cols[3].metric("Avg score", avg_score(candidates), help="Average CV fit score")
    cols[4].metric("Mail", outbound_mail_count(candidates), help="Sent via Mailpit")
    cols[5].metric("Last run", format_time(state.get("last_run_at")), help="Worker heartbeat")


def render_candidate_table(candidates: list[dict[str, Any]]) -> None:
    if not candidates:
        st.info("No candidates yet. Run `docker compose exec recruiter-orchestrator python -m recruiter.seed`.")
        return

    st.dataframe(
        table_rows(candidates),
        width="stretch",
        hide_index=True,
        column_config={
            "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d"),
            "Candidate": st.column_config.TextColumn("Candidate"),
            "State": st.column_config.TextColumn("State"),
            "Decision": st.column_config.TextColumn("Decision"),
            "Positive signals": st.column_config.TextColumn("Positive signals"),
            "Missing": st.column_config.TextColumn("Missing"),
            "Next": st.column_config.TextColumn("Next"),
        },
    )


def render_candidate_detail(candidate: Optional[dict[str, Any]]) -> None:
    if not candidate:
        st.info("No candidate selected.")
        return

    screen = candidate.get("cv_screen", {})

    st.subheader(str(candidate.get("name", "Unknown")))
    st.caption(str(candidate.get("email", "")))

    cols = st.columns(4)
    cols[0].metric("Score", candidate_score(candidate))
    cols[1].metric("State", candidate.get("state", "Unknown"))
    cols[2].metric("Decision", candidate_decision(candidate))
    cols[3].metric("Next", next_action(candidate))

    st.write("CV summary")
    st.info(summarize(str(candidate.get("cv_text", ""))))

    signal_cols = st.columns(2)
    signal_cols[0].write("Positive signals")
    signal_cols[0].write(join_signals(list(screen.get("positive_signals") or []), limit=20))
    signal_cols[1].write("Missing signals")
    signal_cols[1].write(join_signals(list(screen.get("missing_signals") or []), limit=20))

    questions_tab, email_tab, comment_tab = st.tabs(["Screening questions", "Last email", "Kanboard comment"])

    with questions_tab:
        questions = candidate.get("screening_questions") or []
        if questions:
            for index, item in enumerate(questions, start=1):
                st.write(f"{index}. [{item.get('source', 'question')}] {item.get('question', '')}")
        else:
            st.caption("Not generated yet.")

    with email_tab:
        email = candidate.get("last_email")
        if email:
            st.write(f"Subject: {email.get('subject', '-')}")
            st.code(str(email.get("body", "")), language="text")
        else:
            st.caption("Not generated yet.")

    with comment_tab:
        comment = candidate.get("kanboard_comment")
        if comment:
            st.markdown(str(comment))
        else:
            st.caption("Not generated yet.")


def render_activity(events: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> None:
    st.subheader("Activity")
    if not events:
        st.caption("No events yet.")
    for event in reversed(events[-12:]):
        title = event.get("candidate") or event.get("message") or event.get("type", "event")
        state = event.get("state") or event.get("type", "")
        st.write(f"{format_time(event.get('timestamp'))} - {title}")
        st.caption(str(state))

    st.subheader("Outbound mail")
    sent = [candidate for candidate in candidates if candidate.get("last_email")]
    if not sent:
        st.caption("No outbound mail yet.")
        return
    for candidate in sent[-6:]:
        email = candidate.get("last_email", {})
        st.write(str(candidate.get("name", "Unknown")))
        st.caption(str(email.get("subject", "-")))


st.set_page_config(page_title="Aurecly Recruiter", layout="wide")

state = load_state()
candidates = list(state.get("candidates") or [])
vacancy = state.get("vacancy") or {}
vacancy_title = str(vacancy.get("title") or "No vacancy seeded yet")
stack = str(vacancy.get("stack") or "")

render_sidebar(state, candidates)

header_left, header_right = st.columns([5, 1])
with header_left:
    st.title("Aurecly Recruiter")
    st.caption(vacancy_title)
    if stack:
        st.caption(stack)
with header_right:
    st.metric("Stack", "healthy" if state.get("nullclaw_healthy") else "attention")
    if st.button("Refresh", width="stretch"):
        st.rerun()

if state.get("state_file_missing"):
    st.warning("No pipeline state found. Seed data with `docker compose exec recruiter-orchestrator python -m recruiter.seed`.")

render_kpis(state, candidates)

st.divider()
st.subheader("Candidates")
render_candidate_table(candidates)

labels = [str(candidate.get("name", "Unknown")) for candidate in candidates]
selected_label = st.selectbox("Selected candidate", labels, index=0 if labels else None, placeholder="Select candidate")
selected_candidate = next((candidate for candidate in candidates if candidate.get("name") == selected_label), None)

detail_col, activity_col = st.columns([2, 1])
with detail_col:
    render_candidate_detail(selected_candidate)
    action_cols = st.columns(4)
    action_cols[0].link_button("Open Kanboard", service_url("Kanboard"), width="stretch")
    action_cols[1].link_button("Open Mailpit", service_url("Mailpit"), width="stretch")
    action_cols[2].button("Retry candidate", disabled=True, width="stretch")
    action_cols[3].button("Run once", disabled=True, width="stretch")
    st.caption("Manual actions are planned for next iteration.")

with activity_col:
    render_activity(list(state.get("events") or []), candidates)
    action_cols = st.columns(2)
    action_cols[0].button("Advance", disabled=True, width="stretch")
    action_cols[1].button("Reject", disabled=True, width="stretch")
