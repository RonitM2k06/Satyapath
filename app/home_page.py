"""Home: hero, portfolio stats, recent cases, new case."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from db import store

c, case, officer = ui.page("Home", "Your cases at a glance")

cases = store.list_cases(c)
tot = {"files": 0, "analysed": 0, "flagged": 0, "pending": 0}
per_case = {}
for k in cases:
    per_case[k.case_id] = ui.case_overview(c, k.case_id)
    for key in tot:
        tot[key] += per_case[k.case_id][key]

st.markdown('<div class="sp-hero"><h2>Spot tampered evidence, then decide.</h2>'
            '<p>Satyapath checks images and PDFs for edited regions, swapped emblems, altered metadata and inconsistent text, then points you to what to look at. '
            'Every finding is explained in plain language and nothing is final until an officer accepts or rejects it.</p>'
            '<div class="chips"><span>Runs offline</span><span>Originals never modified</span><span>SHA-256 + chain of custody</span><span>English &amp; Hindi</span></div></div>',
            unsafe_allow_html=True)

C.stat_strip([C.stat_tile("Cases", len(cases), "folder", "navy"), C.stat_tile("Files analysed", tot["analysed"], "task_alt", "ok", f"of {C.fmt_int(tot['files'])} ingested"),
              C.stat_tile("Flagged for review", tot["flagged"], "flag", "warn", f"score ≥ {ui.flagged_threshold():.0f}, or contradicted"),
              C.stat_tile("Pending your review", tot["pending"], "pending_actions", "accent", "flagged, findings not yet decided")])

left, right = st.columns([3, 2], gap="large")
with left:
    C.section("Recent cases", f"{len(cases)} total")
    if not cases:
        C.empty_state("create_new_folder", "No cases yet", "Create your first case on the right, then upload the evidence.")
    for k in cases[:8]:
        o = per_case[k.case_id]
        active = k.case_id == st.session_state.get("case_id")
        with C.card():
            a, b = st.columns([5, 1.3], vertical_alignment="center")
            a.markdown(f'<div class="sp-fname" style="font-size:15px">#{k.case_id} · {k.title}'
                       + (' <span class="sp-badge none" style="margin-left:6px">Active</span>' if active else "") + "</div>"
                       f'<div class="sp-fsub">Officer {k.officer_name} · created {C.fmt_dt(k.created_at)}</div>'
                       f'<div style="margin-top:8px;font-size:13px;color:var(--ink-600)">{C.fmt_int(o["files"])} files · {C.fmt_int(o["analysed"])} analysed · '
                       f'<b style="color:var(--warn)">{C.fmt_int(o["flagged"])} flagged</b> · {C.fmt_int(o["pending"])} pending review</div>', unsafe_allow_html=True)
            if b.button("Open case", key=f"open{k.case_id}", icon=":material/arrow_forward:", type="primary" if active else "secondary"):
                st.session_state["case_id"] = k.case_id
                ui.go("2_Triage.py")
with right:
    C.section("New case")
    with C.card():
        with st.form("new_case", clear_on_submit=True, border=False):
            title = st.text_input("Case title", placeholder="FIR 123/2026 · UPI fraud")
            st.text_input("Officer in charge", value=officer, disabled=True)
            if st.form_submit_button("Create case", type="primary", icon=":material/add:", width="stretch", disabled=not auth.can("upload")):
                if not title.strip():
                    st.error("Give the case a title.")
                else:
                    st.session_state["case_id"] = store.create_case(c, title.strip(), officer)
                    st.rerun()
    with C.card():
        st.markdown('<b style="font-size:14px">How it works</b>', unsafe_allow_html=True)
        st.markdown("".join(f'<div style="display:flex;gap:10px;margin-top:10px;font-size:13.5px;color:var(--ink-700)"><span class="sp-chip wide">{i}</span><span>{t}</span></div>'
                            for i, t in enumerate(["Upload photos, screenshots, PDFs or a ZIP.", "Four checks run offline: template, tamper, metadata, text.",
                                                   "Every file is compared with the others, bank statements and call records.", "You decide on each finding, then export a PDF with the custody log."], 1)),
                    unsafe_allow_html=True)
