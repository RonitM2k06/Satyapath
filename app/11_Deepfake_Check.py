"""Deepfake check: swapped faces and AI-made pictures. Experimental, never changes a verdict."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import deepfake_view as V
import ui
from core import deepfake, render
from db import store

c, case, officer = ui.page("Deepfake check", "Find swapped faces and AI-made people in photos")
ui.require_case(case)
have = deepfake.available()

if not any(have.values()):
    C.empty_state("face", "The deepfake models are not installed", "Run deepfake_model/export_models.py once. It saves them in models/deepfake.")
    st.stop()
added = ui.add_file(c, case, officer, "df_up", "Add a photo to check (JPG or PNG)", ["jpg", "jpeg", "png"])
if added:
    st.session_state["df_file"] = added
files = sorted(store.list_files(c, case.case_id), key=lambda f: (f.mime == "application/pdf", -f.file_id))       # newest photos first, PDFs last
if not files:
    st.stop()

ids = {f.file_id: f for f in files}
a, b, d = st.columns([4, 1, 1.5], vertical_alignment="bottom")
fid = a.selectbox("Photo", list(ids), format_func=lambda i: ids[i].original_name, key="df_file")
page = int(b.number_input("Page", 1, max(ids[fid].pages, 1), key=f"df_page_{fid}", disabled=ids[fid].pages <= 1))
go = d.button("Check photo", type="primary", icon=":material/face:", width="stretch", disabled=not auth.can("upload"))
st.markdown('<div class="sp-caption">For photos of people: profile pictures, ID photos, pictures sent in a chat. Do not use it on frames taken from videos, where it often flags real people, or on receipts and chat screenshots.</div>', unsafe_allow_html=True)

slot = f"df_{fid}_{page}"
if go or added:
    try:
        with st.spinner("Checking on this computer…"):
            img = render.page_image(ids[fid], page)
            r = deepfake.check(img)
        st.session_state[slot] = (img, r)
        store.log_custody(c, fid, "analyse", officer, json.dumps({"module": "experimental deepfake check", "page": page, "result": deepfake.conclude(r)[1],
                          "faces": [{k: round(f[k], 3) for k in ("photo", "score") if f[k] is not None} for f in r["faces"] or []], **{k: round(r[k], 3) for k in ("picture", "newer") if r[k] is not None}}))
    except Exception as e:  # noqa: BLE001
        st.error(f"The check could not run ({type(e).__name__}). The other checks are not affected.", icon=":material/error:")

if slot in st.session_state:
    img, r = st.session_state[slot]
    html, height = V.panel(img, r)
    st.iframe(html, height=height)
    C.section("What to do next")
    with C.card():
        st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(V.STEPS[deepfake.conclude(r)[0]], 1)))
st.info("**Experimental.** The models can be wrong, more often on blurred photos, on people wearing glasses and on Asian faces, as the authors of the face model report. The result does not change the file's score or verdict.", icon=":material/science:")
