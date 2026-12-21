"""Satyapath entry point: navigation + Home page (cases)."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import ui
from db import store


def home():
    ui.header("Cases", "Digital-evidence authenticity triage for officers")
    c, case, officer = ui.sidebar()
    left, right = st.columns([3, 2])
    with right:
        st.subheader("New case")
        with st.form("new_case", clear_on_submit=True):
            title = st.text_input("Case title", placeholder="FIR 123/2026 · UPI fraud")
            who = st.text_input("Officer", value=officer)
            if st.form_submit_button("Create case", type="primary"):
                if not title.strip() or not who.strip():
                    st.error("Title and officer name are required.")
                else:
                    cid = store.create_case(c, title.strip(), who.strip())
                    st.session_state["case_id"] = cid
                    st.session_state["officer"] = who.strip()
                    st.rerun()
    with left:
        st.subheader("Cases")
        cases = store.list_cases(c)
        if not cases:
            st.info("No cases yet. Create one, then upload evidence.")
        for k in cases:
            files = store.list_files(c, k.case_id)
            done = sum(1 for f in files if store.get_result(c, f.file_id))
            active = k.case_id == st.session_state.get("case_id")
            with st.container(border=True):
                a, b = st.columns([4, 1])
                a.markdown(f"**#{k.case_id} · {k.title}**" + ("  ← active" if active else ""))
                a.caption(f"Officer {k.officer_name} · created {k.created_at} · {len(files)} file(s), {done} analysed")
                if b.button("Open", key=f"open{k.case_id}"):
                    st.session_state["case_id"] = k.case_id
                    ui.go("2_Triage.py")
    st.caption("Everything runs offline on this machine. Originals are never modified; every action is written to the custody log.")


pages = [st.Page(home, title="Home", icon="🏠", default=True),
         st.Page("1_Upload.py", title="Upload", icon="📤"),
         st.Page("2_Triage.py", title="Triage", icon="📋"),
         st.Page("3_Review.py", title="Review", icon="🔍"),
         st.Page("4_Report.py", title="Report", icon="📄"),
         st.Page("5_Entities.py", title="Entities", icon="🔗")]
st.set_page_config(page_title="Satyapath", page_icon="🛡️", layout="wide")
st.navigation(pages).run()
