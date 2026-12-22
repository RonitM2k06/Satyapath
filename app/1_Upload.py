"""Upload: drop files or a ZIP -> intake (SHA-256, working copy) -> pipeline with per-file module steps."""
import re
import sys
import tempfile
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import intake, pipeline
from db import store

c, case, officer = ui.page("Upload", "Add evidence to the case and analyse it")
ui.require_case(case)

MODS = pipeline.enabled_modules()


def steps_html(rows: list[dict]) -> str:
    out = []
    for r in rows:
        chips = "".join(C.module_chip(m, state=("done" if m in r["done"] else "run" if r["run"] == m else "pend")) for m in MODS)
        state = '<span class="sp-status"><i style="background:var(--ok)"></i>Done</span>' if r["finished"] else (
            '<span class="sp-status"><i style="background:var(--accent)"></i>Analysing</span>' if r["run"] else '<span class="sp-caption">Waiting</span>')
        out.append(f'<div class="sp-file"><div><div class="sp-fname">{escape(r["name"])}</div></div><div style="display:flex;align-items:center;gap:14px">{chips}{state}</div></div>')
    return "".join(out)


analysis_area = st.container()   # progress appears above the drop zone so it is visible while it runs

with C.card():
    ups = st.file_uploader("Drop images (JPG, PNG), PDFs or a ZIP here", type=["jpg", "jpeg", "png", "pdf", "zip"], accept_multiple_files=True,
                           label_visibility="visible")
    with st.expander("…or ingest a folder on this computer"):
        folder = st.text_input("Folder path", placeholder=r"C:\evidence\batch1", label_visibility="collapsed")
    if not auth.can("upload"):
        ui.read_only_notice()
    else:
        st.caption(f"Choose the files, then press the button below. Everything is recorded in the chain of custody as {officer}.")
    go = st.button("Analyse these files", type="primary", icon=":material/play_arrow:", disabled=not auth.can("upload") or not (ups or folder.strip()))

if go:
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
            st.error(f"“{d}” is not a folder.")
    try:
        with analysis_area, C.card():
            C.section("Analysis", "runs on this computer, one file at a time")
            with st.spinner("Computing SHA-256 and making working copies…"):
                new = intake.ingest(case.case_id, paths, officer, conn=c, skipped=skipped)
            for name, why in skipped:
                st.warning(f"Skipped {name}: {why}", icon=":material/warning:")
            rows = [{"name": f.original_name, "done": set(), "run": None, "finished": False} for f in new]
            bar, holder = st.progress(0.0), st.empty()
            holder.markdown(steps_html(rows), unsafe_allow_html=True)

            def cb(done, total, msg):
                if msg.endswith(": done"):          # `done` already counts this file: it is row done-1
                    r = rows[done - 1]
                    r["done"] |= set(MODS)
                    r["run"], r["finished"] = None, True
                elif done < len(rows):               # "<file>: module X (...)" about row `done`
                    r = rows[done]
                    m = re.search(r"module ([A-D])", msg)
                    if m:
                        if r["run"]:
                            r["done"].add(r["run"])
                        r["run"] = m.group(1)
                bar.progress(min(done / max(total, 1), 1.0))
                holder.markdown(steps_html(rows), unsafe_allow_html=True)
            if new:
                pipeline.analyse_case(case.case_id, conn=c, actor=officer, progress=cb, file_ids=[f.file_id for f in new])
                bar.progress(1.0)
        if new:
            st.success(f"Analysed {C.fmt_int(len(new))} file(s).", icon=":material/check_circle:")
            st.session_state["just_uploaded"] = True
    except intake.IngestError as e:
        st.error(f"Could not ingest: {e}", icon=":material/error:")
    except Exception as e:  # noqa: BLE001 - never show a traceback to the officer
        st.error(f"Something went wrong while analysing ({type(e).__name__}). The files already ingested are kept; try “Analyse pending files”.", icon=":material/error:")

files = store.list_files(c, case.case_id)
pending = [f for f in files if store.get_result(c, f.file_id) is None]
if pending:
    with C.card():
        st.markdown(f"**{len(pending)} file(s)** in this case have not been analysed yet.")
        if st.button("Analyse pending files", icon=":material/play_arrow:", disabled=not auth.can("upload")):
            bar = st.progress(0.0)
            with st.spinner("Analysing…"):
                pipeline.analyse_case(case.case_id, conn=c, actor=officer, file_ids=[f.file_id for f in pending],
                                      progress=lambda d, t, m: bar.progress(min(d / max(t, 1), 1.0)))
            st.rerun()
if files:
    try:
        st.page_link("2_Triage.py", label="Go to Triage", icon=":material/arrow_forward:")
    except Exception:  # noqa: BLE001 - page run on its own
        pass
else:
    C.empty_state("upload_file", "Nothing uploaded yet", "Drop files above. Originals are copied, hashed and never modified.")
