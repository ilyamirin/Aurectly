from __future__ import annotations

import html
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
    env_name = f"{name.upper()}_PUBLIC_URL"
    return os.environ.get(env_name, DEFAULT_LINKS[name])


def candidate_score(candidate: dict[str, Any]) -> int:
    return int(candidate.get("cv_screen", {}).get("score", 0))


def candidate_decision(candidate: dict[str, Any]) -> str:
    return str(candidate.get("cv_screen", {}).get("decision") or "pending")


def next_action(candidate: dict[str, Any]) -> str:
    state = candidate.get("state", "Unknown")
    decision = candidate_decision(candidate)
    if "rejected" in str(state).lower() or decision == "reject":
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


def css_class_for_state(state: str) -> str:
    lowered = state.lower()
    if "reject" in lowered:
        return "danger"
    if "screening" in lowered or "test" in lowered:
        return "warning"
    if "interview" in lowered or "advance" in lowered:
        return "success"
    return "neutral"


def css_class_for_score(score: int) -> str:
    if score >= 75:
        return "success"
    if score >= 50:
        return "warning"
    return "danger"


def badge(label: str, kind: str = "neutral") -> str:
    return f'<span class="badge badge-{kind}">{html.escape(label)}</span>'


def chip_list(items: list[str], empty: str = "none", limit: int = 4) -> str:
    if not items:
        return f'<span class="muted">{html.escape(empty)}</span>'
    visible = items[:limit]
    chips = "".join(f'<span class="chip">{html.escape(str(item))}</span>' for item in visible)
    if len(items) > limit:
        chips += f'<span class="chip chip-more">+{len(items) - limit}</span>'
    return chips


def render_candidate_table(candidates: list[dict[str, Any]]) -> None:
    if not candidates:
        st.info("No candidates yet. Run `docker compose exec recruiter-orchestrator python -m recruiter.seed`.")
        return

    rows = []
    for candidate in sorted(candidates, key=candidate_score, reverse=True):
        screen = candidate.get("cv_screen", {})
        score = candidate_score(candidate)
        state = str(candidate.get("state", "Unknown"))
        rows.append(
            "<tr>"
            f"<td>{badge(str(score), css_class_for_score(score))}</td>"
            f"<td><strong>{html.escape(str(candidate.get('name', 'Unknown')))}</strong><br>"
            f"<span class='muted'>{html.escape(str(candidate.get('email', '')))}</span></td>"
            f"<td>{badge(state, css_class_for_state(state))}</td>"
            f"<td>{badge(candidate_decision(candidate), css_class_for_state(candidate_decision(candidate)))}</td>"
            f"<td>{chip_list(list(screen.get('positive_signals') or []))}</td>"
            f"<td>{chip_list(list(screen.get('missing_signals') or []))}</td>"
            f"<td><span class='next-action'>{html.escape(next_action(candidate))}</span></td>"
            "</tr>"
        )

    table = (
        "<div class='panel table-panel'>"
        "<table class='candidate-table'>"
        "<thead><tr>"
        "<th>Score</th><th>Candidate</th><th>State</th><th>Decision</th>"
        "<th>Positive signals</th><th>Missing</th><th>Next</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table></div>"
    )
    st.markdown(table, unsafe_allow_html=True)


def render_sidebar(state: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    counts = pipeline_counts(state)
    columns = state.get("columns") or sorted(counts.keys())

    st.sidebar.markdown("### Pipeline")
    for column in columns:
        count = counts.get(column, 0)
        kind = css_class_for_state(str(column))
        st.sidebar.markdown(
            f"<div class='side-row'><span>{html.escape(str(column))}</span>{badge(str(count), kind)}</div>",
            unsafe_allow_html=True,
        )

    st.sidebar.markdown("### Services")
    service_rows = [
        ("Kanboard", "linked", "success"),
        ("Mailpit", f"{outbound_mail_count(candidates)} mail", "success" if outbound_mail_count(candidates) else "neutral"),
        ("Nullclaw", "healthy" if state.get("nullclaw_healthy") else "unknown", "success" if state.get("nullclaw_healthy") else "warning"),
        ("Test runner", "watching", "success"),
        ("Grafana", "linked", "success"),
    ]
    for name, status, kind in service_rows:
        st.sidebar.markdown(
            f"<div class='side-row'><span>{html.escape(name)}</span>{badge(status, kind)}</div>",
            unsafe_allow_html=True,
        )

    st.sidebar.markdown("### Quick links")
    for name in ("Kanboard", "Mailpit", "Grafana", "Authelia"):
        st.sidebar.link_button(f"Open {name}", service_url(name), use_container_width=True)


def render_kpis(state: dict[str, Any], candidates: list[dict[str, Any]]) -> None:
    total = len(candidates)
    rejected = sum(1 for candidate in candidates if "rejected" in str(candidate.get("state", "")).lower())
    kpis = [
        ("Total", total, "Candidates tracked"),
        ("Active", active_count(candidates), "Still in funnel"),
        ("Rejected", rejected, "Closed by bot"),
        ("Avg score", avg_score(candidates), "CV fit score"),
        ("Mail", outbound_mail_count(candidates), "Sent via Mailpit"),
        ("Last run", format_time(state.get("last_run_at")), "Worker heartbeat"),
    ]
    cols = st.columns(len(kpis))
    for col, (label, value, caption) in zip(cols, kpis):
        col.markdown(
            "<div class='kpi-card'>"
            f"<div class='kpi-label'>{html.escape(label)}</div>"
            f"<div class='kpi-value'>{html.escape(str(value))}</div>"
            f"<div class='kpi-caption'>{html.escape(caption)}</div>"
            "</div>",
            unsafe_allow_html=True,
        )


def render_candidate_detail(candidate: dict[str, Any] | None) -> None:
    if not candidate:
        st.markdown("<div class='panel empty-panel'>No candidate selected.</div>", unsafe_allow_html=True)
        return

    screen = candidate.get("cv_screen", {})
    score = candidate_score(candidate)
    state = str(candidate.get("state", "Unknown"))

    st.markdown(
        "<div class='panel detail-panel'>"
        f"<div class='detail-title'>{html.escape(str(candidate.get('name', 'Unknown')))}</div>"
        f"<div class='muted'>{html.escape(str(candidate.get('email', '')))}</div>"
        "<div class='detail-badges'>"
        f"{badge(str(score), css_class_for_score(score))}"
        f"{badge(state, css_class_for_state(state))}"
        f"{badge(candidate_decision(candidate), css_class_for_state(candidate_decision(candidate)))}"
        "</div>"
        f"<p class='summary'>{html.escape(summarize(str(candidate.get('cv_text', ''))))}</p>"
        "<div class='two-col'>"
        f"<div><div class='section-label'>Positive</div>{chip_list(list(screen.get('positive_signals') or []), limit=8)}</div>"
        f"<div><div class='section-label'>Missing</div>{chip_list(list(screen.get('missing_signals') or []), limit=8)}</div>"
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )

    questions = candidate.get("screening_questions") or []
    with st.container(border=True):
        st.markdown("#### Screening questions")
        if questions:
            for index, item in enumerate(questions, start=1):
                source = str(item.get("source", "question"))
                question = str(item.get("question", ""))
                st.markdown(f"{index}. `{source}` {question}")
        else:
            st.caption("Not generated yet.")

    email = candidate.get("last_email")
    with st.container(border=True):
        st.markdown("#### Last email")
        if email:
            st.markdown(f"**Subject:** {email.get('subject', '-')}")
            st.code(str(email.get("body", "")), language="text")
        else:
            st.caption("Not generated yet.")

    with st.container(border=True):
        st.markdown("#### Kanboard comment")
        comment = candidate.get("kanboard_comment")
        if comment:
            st.markdown(str(comment))
        else:
            st.caption("Not generated yet.")


def render_activity(events: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> None:
    st.markdown("<div class='panel-title'>Activity</div>", unsafe_allow_html=True)
    if not events:
        st.caption("No events yet.")
    for event in reversed(events[-12:]):
        title = event.get("candidate") or event.get("message") or event.get("type", "event")
        state = event.get("state") or event.get("type", "")
        timestamp = format_time(event.get("timestamp"))
        st.markdown(
            "<div class='timeline-row'>"
            f"<div class='timeline-dot'></div><div><strong>{html.escape(str(title))}</strong>"
            f"<div class='muted'>{html.escape(str(state))} - {html.escape(timestamp)}</div></div>"
            "</div>",
            unsafe_allow_html=True,
        )

    st.markdown("<div class='panel-title mail-title'>Outbound mail</div>", unsafe_allow_html=True)
    sent = [candidate for candidate in candidates if candidate.get("last_email")]
    if not sent:
        st.caption("No outbound mail yet.")
        return
    for candidate in sent[-6:]:
        email = candidate.get("last_email", {})
        st.markdown(
            "<div class='mail-row'>"
            f"<strong>{html.escape(str(candidate.get('name', 'Unknown')))}</strong>"
            f"<div class='muted'>{html.escape(str(email.get('subject', '-')))}</div>"
            "</div>",
            unsafe_allow_html=True,
        )


def inject_css() -> None:
    st.markdown(
        """
        <style>
        :root {
            --text-strong: #111827;
            --text-muted: #667085;
            --line: #d9dee8;
            --surface: #ffffff;
            --surface-soft: #f6f8fb;
            --green: #067647;
            --green-bg: #dcfae6;
            --amber: #b54708;
            --amber-bg: #fffaeb;
            --red: #b42318;
            --red-bg: #fef3f2;
            --blue: #175cd3;
            --blue-bg: #eff4ff;
        }
        .block-container { padding-top: 1.3rem; padding-bottom: 2rem; max-width: 1500px; }
        h1, h2, h3 { letter-spacing: 0 !important; }
        .topbar {
            border: 1px solid var(--line);
            background: var(--surface);
            padding: 18px 20px;
            border-radius: 8px;
            margin-bottom: 16px;
        }
        .topbar-title { font-size: 26px; line-height: 1.15; font-weight: 750; color: var(--text-strong); }
        .topbar-subtitle { color: var(--text-muted); margin-top: 4px; font-size: 14px; }
        .kpi-card {
            border: 1px solid var(--line);
            border-radius: 8px;
            background: var(--surface);
            padding: 13px 14px;
            min-height: 94px;
        }
        .kpi-label, .section-label { color: var(--text-muted); font-size: 12px; text-transform: uppercase; letter-spacing: 0; }
        .kpi-value { color: var(--text-strong); font-size: 25px; line-height: 1.2; font-weight: 750; margin-top: 4px; }
        .kpi-caption, .muted { color: var(--text-muted); font-size: 12px; }
        .panel {
            border: 1px solid var(--line);
            border-radius: 8px;
            background: var(--surface);
            padding: 14px;
        }
        .table-panel { padding: 0; overflow: hidden; }
        .candidate-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 13px; }
        .candidate-table th {
            background: var(--surface-soft);
            color: var(--text-muted);
            text-align: left;
            font-size: 11px;
            text-transform: uppercase;
            letter-spacing: 0;
            padding: 10px 12px;
            border-bottom: 1px solid var(--line);
        }
        .candidate-table td { padding: 11px 12px; border-bottom: 1px solid #eef1f6; vertical-align: top; }
        .candidate-table tr:last-child td { border-bottom: 0; }
        .badge, .chip {
            display: inline-flex;
            align-items: center;
            min-height: 22px;
            padding: 2px 8px;
            border-radius: 999px;
            font-size: 12px;
            font-weight: 650;
            margin: 1px 4px 3px 0;
            white-space: nowrap;
        }
        .badge-success { background: var(--green-bg); color: var(--green); }
        .badge-warning { background: var(--amber-bg); color: var(--amber); }
        .badge-danger { background: var(--red-bg); color: var(--red); }
        .badge-neutral { background: var(--blue-bg); color: var(--blue); }
        .chip { background: #f2f4f7; color: #344054; font-weight: 560; }
        .chip-more { color: var(--text-muted); }
        .next-action { font-weight: 650; color: #344054; }
        .side-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
            border-bottom: 1px solid #eef1f6;
            padding: 6px 0;
            font-size: 13px;
        }
        .detail-panel { margin-bottom: 10px; }
        .detail-title { color: var(--text-strong); font-size: 22px; font-weight: 750; line-height: 1.2; }
        .detail-badges { margin: 10px 0; }
        .summary { color: #344054; font-size: 13px; line-height: 1.45; margin-bottom: 12px; }
        .two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
        .panel-title { font-size: 15px; font-weight: 750; color: var(--text-strong); margin-bottom: 8px; }
        .timeline-row {
            display: grid;
            grid-template-columns: 12px 1fr;
            gap: 9px;
            padding: 8px 0;
            border-bottom: 1px solid #eef1f6;
        }
        .timeline-dot {
            width: 8px;
            height: 8px;
            border-radius: 999px;
            background: var(--blue);
            margin-top: 6px;
        }
        .mail-title { margin-top: 16px; }
        .mail-row { padding: 8px 0; border-bottom: 1px solid #eef1f6; }
        .empty-panel { color: var(--text-muted); }
        div[data-testid="stSidebar"] { background: #fbfcfe; }
        div[data-testid="stButton"] button:disabled { opacity: .55; }
        </style>
        """,
        unsafe_allow_html=True,
    )


st.set_page_config(page_title="Aurecly Recruiter", layout="wide")
inject_css()

state = load_state()
candidates = list(state.get("candidates") or [])
vacancy = state.get("vacancy") or {}
vacancy_title = str(vacancy.get("title") or "No vacancy seeded yet")
stack = str(vacancy.get("stack") or "")
stack_status = "Healthy" if state.get("nullclaw_healthy") else "Attention"
stack_kind = "success" if state.get("nullclaw_healthy") else "warning"

render_sidebar(state, candidates)

top_left, top_right = st.columns([5, 1.2])
with top_left:
    st.markdown(
        "<div class='topbar'>"
        f"<div class='topbar-title'>Aurecly Recruiter</div>"
        f"<div class='topbar-subtitle'>{html.escape(vacancy_title)}</div>"
        f"<div class='topbar-subtitle'>{html.escape(stack)}</div>"
        "</div>",
        unsafe_allow_html=True,
    )
with top_right:
    st.markdown(f"{badge('Stack ' + stack_status, stack_kind)}", unsafe_allow_html=True)
    st.caption(f"Last run: {format_time(state.get('last_run_at'))}")
    if st.button("Refresh", use_container_width=True):
        st.rerun()

if state.get("state_file_missing"):
    st.warning("No pipeline state found. Seed data with `docker compose exec recruiter-orchestrator python -m recruiter.seed`.")

render_kpis(state, candidates)

st.markdown("### Candidates")
render_candidate_table(candidates)

labels = [str(candidate.get("name", "Unknown")) for candidate in candidates]
selected_label = st.selectbox("Selected candidate", labels, index=0 if labels else None, placeholder="Select candidate")
selected_candidate = next((candidate for candidate in candidates if candidate.get("name") == selected_label), None)

detail_col, activity_col = st.columns([2.1, 1])
with detail_col:
    render_candidate_detail(selected_candidate)
    action_cols = st.columns(4)
    action_cols[0].link_button("Open Kanboard", service_url("Kanboard"), use_container_width=True)
    action_cols[1].link_button("Open Mailpit", service_url("Mailpit"), use_container_width=True)
    action_cols[2].button("Retry candidate", disabled=True, use_container_width=True)
    action_cols[3].button("Run once", disabled=True, use_container_width=True)
    st.caption("Manual actions are planned for next iteration.")

with activity_col:
    render_activity(list(state.get("events") or []), candidates)
    action_cols = st.columns(2)
    action_cols[0].button("Advance", disabled=True, use_container_width=True)
    action_cols[1].button("Reject", disabled=True, use_container_width=True)
