"""Upload: files or zip -> intake -> analysis pipeline with progress."""
import sys
import tempfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import ui
from core import intake, pipeline
from db import store

ui.header("Upload", "Ingest evidence, then analyse it")
c, case, officer = ui.sidebar()
ui.require_case(case)
st.write(f"Case **#{case.case_id} · {case.title}**")

ups = st.file_uploader("Images (JPG/PNG), PDFs, or a ZIP of them", type=["jpg", "jpeg", "png", "pdf", "zip"],
                       accept_multiple_files=True)
folder = st.text_input("…or a folder on this computer", placeholder=r"C:\evidence\batch1")
if not officer:
    st.warning("Enter the officer name in the sidebar: it is written to the custody log.")

if st.button("Ingest and analyse", type="primary", disabled=not officer or not (ups or folder.strip())):
    skipped: list = []
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_upload_"))
    paths = []
    for u in ups or []:
        p = tmp / Path(u.name).name
        p.write_bytes(u.getbuffer())
        paths.append(p)
    if folder.strip():
        d = Path(folder.strip())
        if d.is_dir():
            paths += sorted(p for p in d.iterdir() if p.suffix.lower() in intake.SUPPORTED_EXT | {".zip"})
        else:
            st.error(f"Not a folder: {d}")
    try:
        with st.status("Ingesting…", expanded=True) as status:
            new = intake.ingest(case.case_id, paths, officer, conn=c, skipped=skipped)
            st.write(f"Ingested {len(new)} file(s) with SHA-256 recorded; {len(skipped)} skipped.")
            for name, why in skipped:
                st.warning(f"Skipped {name}: {why}")
            bar = st.progress(0.0)
            line = st.empty()

            def cb(done, total, msg):
                bar.progress(done / max(total, 1))
                line.write(msg)
            pipeline.analyse_case(case.case_id, conn=c, actor=officer, progress=cb, file_ids=[f.file_id for f in new])
            status.update(label=f"Analysed {len(new)} file(s)", state="complete")
        st.session_state["last_upload"] = len(new)
    except intake.IngestError as e:
        st.error(str(e))

pending = [f for f in store.list_files(c, case.case_id) if store.get_result(c, f.file_id) is None]
if pending:
    st.info(f"{len(pending)} file(s) in this case have not been analysed yet.")
    if st.button("Analyse pending files", disabled=not officer):
        bar, line = st.progress(0.0), st.empty()
        pipeline.analyse_case(case.case_id, conn=c, actor=officer, file_ids=[f.file_id for f in pending],
                              progress=lambda d, t, m: (bar.progress(d / max(t, 1)), line.write(m)))
        st.rerun()
if store.list_files(c, case.case_id):
    if st.button("Go to Triage →"):
        ui.go("2_Triage.py")
