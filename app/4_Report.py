"""Report: generate and download PDF reports (per file or whole case)."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import ui
from core import report
from db import store

ui.header("Report", "PDF with hash, verdict, images, findings, officer decisions and chain of custody")
c, case, officer = ui.sidebar()
ui.require_case(case)
files = store.list_files(c, case.case_id)
if not files:
    st.info("No files yet. Upload evidence first.")
    st.stop()
if not officer:
    st.warning("Enter the officer name in the sidebar: it is printed on the report and logged as the exporter.")

st.subheader("Whole case")
if st.button("Prepare case report", type="primary", disabled=not officer):
    with st.spinner("Building PDF…"):
        st.session_state["case_pdf"] = (case.case_id, report.case_report_pdf(c, case.case_id, officer))
cp = st.session_state.get("case_pdf")
if cp and cp[0] == case.case_id:
    st.download_button("⬇ Download case report (PDF)", cp[1], file_name=f"satyapath_case_{case.case_id}.pdf", mime="application/pdf")

st.subheader("One file")
names = {f.file_id: f.original_name for f in files}
fid = st.selectbox("File", list(names), format_func=names.get, index=list(names).index(st.session_state["file_id"]) if st.session_state.get("file_id") in names else 0)
if st.button("Prepare file report", disabled=not officer):
    with st.spinner("Building PDF…"):
        st.session_state["file_pdf"] = (fid, report.file_report_pdf(c, fid, officer))
fp = st.session_state.get("file_pdf")
if fp and fp[0] == fid:
    st.download_button("⬇ Download file report (PDF)", fp[1], file_name=f"satyapath_file_{fid}.pdf", mime="application/pdf")
st.caption(report.DISCLAIMER + " Each export is recorded in the chain of custody.")
