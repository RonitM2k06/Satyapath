"""Report: preview of what the PDF contains, then download buttons (case report, file report)."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import crosscheck, render, report
from db import store

c, case, officer = ui.page("Report", "Hash, verdict, images, findings, your decisions and the custody log in one PDF")
ui.require_case(case)
files = store.list_files(c, case.case_id)
if not files:
    C.empty_state("description", "Nothing to report yet", "Upload and analyse evidence first.")
    st.stop()
res = {f.file_id: store.get_result(c, f.file_id) for f in files}
ov = ui.case_overview(c, case.case_id)
clash = crosscheck.conflicts(c, case.case_id)
ranked = sorted((f for f in files if res[f.file_id]), key=lambda f: (not crosscheck.standing(clash.get(f.file_id)), -res[f.file_id].score))

C.stat_strip([C.stat_tile("Files", ov["files"], "description", "navy"), C.stat_tile("Analysed", ov["analysed"], "task_alt", "ok"),
              C.stat_tile("Flagged", ov["flagged"], "flag", "warn"), C.stat_tile("Pending your review", ov["pending"], "pending_actions", "accent")])
if not auth.can("export"):
    ui.read_only_notice()

left, right = st.columns([3, 2], gap="large")
with left:
    C.section("Preview", "first page of the highest-scoring file")
    with C.card():
        if ranked:
            top = ranked[0]
            fnd = store.list_findings(c, top.file_id)
            a, b = st.columns([1, 1.5], vertical_alignment="center")
            try:
                a.image(render.render(top, 1, None, fnd, None, max_side=700), width="stretch")
            except Exception:  # noqa: BLE001
                a.caption("Preview not available.")
            r = res[top.file_id]
            b.markdown(f'<div class="sp-fname" style="font-size:15px">{top.original_name}</div><div style="margin:8px 0">{C.verdict_badge(crosscheck.CONTRADICTED) + '<span class="sp-conf">by other evidence</span>' if crosscheck.standing(clash.get(top.file_id)) else C.verdict_badge(r.verdict, r.confidence)}</div>'
                       f'{C.score_bar(r.score, r.verdict)}<div style="margin-top:10px">{C.hash_pill(top.sha256)}</div>'
                       f'<div class="sp-fsub" style="margin-top:8px">{len([x for x in fnd if x.score > 0])} finding(s) · modules {C.module_chips(r.module_scores)}</div>', unsafe_allow_html=True)
        st.markdown('<div style="margin-top:12px;font-size:13.5px;color:var(--ink-700);line-height:1.9">'
                    + "".join(f'<div>{C.ms("check_circle")} {t}</div>' for t in [
                        "File hash (SHA-256) and ingest time", "AI verdict, score and confidence, with the reason for every finding",
                        "Page images with finding boxes and heatmap", "Your Accept / Reject / Correct decisions and notes",
                        "Full chain-of-custody log", "Limitations of the method"]) + "</div>", unsafe_allow_html=True)
with right:
    C.section("Download")
    with C.card():
        st.markdown("**Case report**")
        st.caption("Summary table, cross-file links, then every file in turn.")
        if st.button("Build case report", type="primary", icon=":material/picture_as_pdf:", disabled=not auth.can("export"), width="stretch"):
            with st.spinner("Building PDF…"):
                st.session_state["case_pdf"] = (case.case_id, report.case_report_pdf(c, case.case_id, officer))
        cp = st.session_state.get("case_pdf")
        if cp and cp[0] == case.case_id:
            st.download_button("Download case report (PDF)", cp[1], file_name=f"satyapath_case_{case.case_id}.pdf", mime="application/pdf",
                               icon=":material/download:", width="stretch")
    with C.card():
        st.markdown("**One file**")
        names = {f.file_id: f.original_name for f in files}
        ids = list(names)
        fid = st.selectbox("File", ids, format_func=names.get, index=ids.index(st.session_state["file_id"]) if st.session_state.get("file_id") in names else 0,
                           label_visibility="collapsed")
        if st.button("Build file report", icon=":material/picture_as_pdf:", disabled=not auth.can("export"), width="stretch"):
            with st.spinner("Building PDF…"):
                st.session_state["file_pdf"] = (fid, report.file_report_pdf(c, fid, officer))
        fp = st.session_state.get("file_pdf")
        if fp and fp[0] == fid:
            st.download_button("Download file report (PDF)", fp[1], file_name=f"satyapath_file_{fid}.pdf", mime="application/pdf",
                               icon=":material/download:", width="stretch")
    st.caption(f"{report.DISCLAIMER} Each export is recorded in the chain of custody.")
