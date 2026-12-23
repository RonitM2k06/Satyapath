"""Home: portfolio stats, risk scores, what to look at first, recent cases, new case."""
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import crosscheck
from db import store

c, case, officer = ui.page("Home", "Check payment proofs, photos and voice notes before you rely on them")

cases = store.list_cases(c)
tot = {"files": 0, "analysed": 0, "flagged": 0, "pending": 0}
per_case = {}
for k in cases:
    per_case[k.case_id] = ui.case_overview(c, k.case_id)
    for key in tot:
        tot[key] += per_case[k.case_id][key]

def _wave() -> str:
    h = [6, 14, 26, 18, 34, 22, 12, 28, 46, 38, 52, 40, 30, 48, 36, 54, 42, 24, 44, 50, 32, 46, 28, 16, 22, 34, 20, 12, 26, 18, 10, 6]
    return '<svg viewBox="0 0 256 58" preserveAspectRatio="none">' + "".join(f'<rect x="{k * 8}" y="{29 - v / 2}" width="4" height="{v}" fill="{"#F0686B" if 7 <= k <= 22 else "#6C7B93"}"/>' for k, v in enumerate(h)) + "</svg>"


def _rows(cap: str, rows: list, before: str = "") -> str:
    """A sample result: rows of (text, text, ...), a cell starting with ! is red."""
    cell = lambda t: f'<span class="bad">{t[1:]}</span>' if t.startswith("!") else f"<span>{t}</span>"  # noqa: E731
    return f'<div class="sp-out"><div class="cap">{cap}</div>{before}' + "".join('<div class="r">' + "".join(map(cell, r)) + "</div>" for r in rows) + "</div>"


SIGNATURE = [("face", "Deepfake check", "Finds swapped faces and AI-made people in photos. Four models, one of them trained by our team.",
              _rows("Example: photo sent in a chat", [("Face 1", "!98 altered"), ("Face 2", "3 genuine"), ("Whole picture", "4 genuine")]), "11_Deepfake_Check.py", "Check a photo"),
             ("graphic_eq", "Voice clone check", "Finds AI-made voices in calls and voice notes, and compares them with a real recording of the person.",
              _rows("Example: voice note, 9 seconds", [("AI-made voice", "!0:02 to 0:06"), ("Same speaker", "81 of 100")], _wave()), "10_Voice_Check.py", "Check a recording"),
             ("compare_arrows", "Contradiction check", "Compares payment screenshots with the bank statement. It works even when the edit cannot be seen.",
              _rows("Example: UTR 6352 0441 8273", [("", "Receipt", "Bank"), ("Amount", "!₹50,000", "!₹5,000"), ("Date", "18 Dec", "18 Dec")]), "7_Records.py", "Compare records"),
             ("person_search", "Scammer leads", "Links cases that share a phone number, UPI ID, bank account or message, and lists what to request.",
              _rows("Example: shared between cases", [("90000 00011", "!2 cases"), ("A/c …0017", "!2 cases"), ("Same text", "2 cases")]), "9_Scammer_Leads.py", "See links")]
MORE = [("smart_toy", "AI-made images", "Finds pictures made by AI tools, and edited payment screenshots.", "8_AI_Checks.py"), ("timeline", "Timeline", "Payments, chats and calls in order.", "6_Timeline.py"),
        ("forum", "Case assistant", "Answers questions about the whole case, in plain words.", "13_Assistant.py"), ("description", "Report", "One PDF with decisions and custody log.", "4_Report.py")]
C.section("Signature features", "opens for the active case")
for start in (0, 2):
    for i, (col, (icon, name, text, sample, page, action)) in enumerate(zip(st.columns(2), SIGNATURE[start:start + 2]), start):
        with col.container(key=f"feat{i}"):
            st.markdown(f'<div class="sp-big"><div><div class="sp-ic">{C.ms(icon)}</div><b class="nm">{name}</b><p>{text}</p></div>{sample}</div>', unsafe_allow_html=True)
            if st.button(action, key=f"go{i}", type="primary"):
                ui.go(page)
for i, (col, (icon, name, text, page)) in enumerate(zip(st.columns(4), MORE)):
    with col.container(key=f"feat_s{i}"):
        st.markdown(f'<div class="sp-small"><div class="sp-ic s">{C.ms(icon)}</div><b>{name}</b><span>{text}</span></div>', unsafe_allow_html=True)
        if st.button("Open", key=f"more{i}"):
            ui.go(page)

C.section("Your cases")
C.stat_strip([C.stat_tile("Cases", len(cases), "folder", "navy"), C.stat_tile("Files analysed", tot["analysed"], "task_alt", "ok", f"of {C.fmt_int(tot['files'])} ingested"),
              C.stat_tile("Flagged for review", tot["flagged"], "flag", "warn", f"score ≥ {ui.flagged_threshold():.0f}, or contradicted"),
              C.stat_tile("Pending your review", tot["pending"], "pending_actions", "accent", "flagged, findings not yet decided")])

recent = []
for k in cases[:8]:
    clash = crosscheck.conflicts(c, k.case_id)
    for f in store.list_files(c, k.case_id):
        r = store.get_result(c, f.file_id)
        if r:
            recent.append((f, r, crosscheck.verdict(r.verdict, clash.get(f.file_id)), k))
recent.sort(key=lambda x: (x[2] != crosscheck.CONTRADICTED, -x[1].score, -x[0].file_id))
if recent:
    p, q = st.columns(2, gap="medium")
    with p:
        C.section("Risk scores", "image checks; red = contradicted by other evidence")
        with C.card():
            st.markdown(C.risk_bars((f.original_name, r.score, v) for f, r, v, _ in recent[:10]), unsafe_allow_html=True)
    with q:
        C.section("Look at these first")
        with C.card():
            st.markdown('<table class="sp-act">' + "".join(f'<tr><td><b>{escape(f.original_name)}</b><div class="sp-fsub">#{k.case_id} · {escape(k.title)}</div></td><td style="text-align:right">{C.verdict_badge(v)}</td></tr>'
                                                           for f, r, v, k in recent[:4]) + "</table>", unsafe_allow_html=True)

left, right = st.columns([3, 2], gap="large")
with left:
    C.section("Recent cases", f"{len(cases)} total")
    if not cases:
        C.empty_state("create_new_folder", "No cases yet", "Create your first case on the right, then upload the evidence.")
    for k in cases[:8]:
        o = per_case[k.case_id]
        active = k.case_id == st.session_state.get("case_id")
        with C.card():
            a, b = st.columns([5, 1.9], vertical_alignment="center")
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
