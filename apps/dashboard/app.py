from __future__ import annotations

import json
import os
from pathlib import Path

import streamlit as st


def load_state() -> dict:
    path = Path(os.environ.get("ORCHESTRATOR_STATE_DIR", "/app/state")) / "pipeline_state.json"
    if not path.exists():
        return {"candidates": [], "events": []}
    return json.loads(path.read_text(encoding="utf-8"))


st.set_page_config(page_title="Aurecly Recruiter", layout="wide")
st.title("Aurecly Recruiter")

state = load_state()
vacancy = state.get("vacancy", {})
st.caption(vacancy.get("title", "No vacancy seeded yet"))

cols = st.columns(4)
cols[0].metric("Candidates", len(state.get("candidates", [])))
cols[1].metric("Events", len(state.get("events", [])))
cols[2].metric("Nullclaw", "healthy" if state.get("nullclaw_healthy") else "unknown")
cols[3].metric("Last run", state.get("last_run_at", "-"))

st.subheader("Pipeline")
for candidate in state.get("candidates", []):
    with st.expander(f"{candidate.get('name')} · {candidate.get('state')}", expanded=False):
        st.write(candidate.get("email"))
        screen = candidate.get("cv_screen")
        if screen:
            st.json(screen)
        questions = candidate.get("screening_questions")
        if questions:
            st.write("Screening questions")
            for item in questions:
                st.write(f"- [{item['source']}] {item['question']}")
        email = candidate.get("last_email")
        if email:
            st.write("Last email")
            st.code(f"Subject: {email['subject']}\n\n{email['body']}")

st.subheader("Recent Events")
st.json(state.get("events", [])[-20:])

