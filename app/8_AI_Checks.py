"""AI checks: pictures made by AI tools, AI labels inside files and the trained edit detectors, which are experimental and never change a verdict."""
import json
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import deepfake_view as V
import ui
from core import ai_label, deepfake, intake, learned, render
from db import store

c, case, officer = ui.page("AI checks", "Find pictures made by AI tools, and edited areas in payment screenshots")
ui.require_case(case)
added = ui.add_file(c, case, officer, "ai_up", "Add a file to check (JPG, PNG or PDF)", ["jpg", "jpeg", "png", "pdf"])
if added:
    st.session_state["ai_file"] = added
    if store.get_file(c, added).mime != "application/pdf":
        st.session_state["ai_img"] = added
    else:
        added = None
files = store.list_files(c, case.case_id)
can_run = auth.can("upload")


def result(tone, label, title, body):
    st.markdown(f'<span class="sp-badge {tone}"><i></i>{escape(label)}</span><div style="font-weight:650;margin-top:8px">{escape(title)}</div>'
                f'<div class="sp-caption">{escape(body)}</div>', unsafe_allow_html=True)


def experimental(text):
    st.info(f"**Experimental.** {text} It does not change the file's score or verdict.", icon=":material/science:")


def check_picture(f):
    """Run the check, keep the result for this visit and record it in the custody log."""
    img = render.page_image(f, 1)
    r = deepfake.check_image(img)
    try:
        labels = ai_label.scan(intake.file_path(f))
    except OSError:
        labels = []
    verdict = deepfake.conclude_image(r, labels)
    st.session_state[f"ai_pic_{f.file_id}"] = (img, r, verdict)
    store.log_custody(c, f.file_id, "analyse", officer, json.dumps({"module": "experimental AI image check", "result": verdict[1], **{k: round(r[k], 3) for k in ("picture", "newer") if r[k] is not None}}))


tab_image, tab_label, tab_edit = st.tabs(["AI-made image", "AI labels", "Edited areas"])

with tab_image:
    pics = {f.file_id: f for f in sorted(files, key=lambda f: -f.file_id) if f.mime != "application/pdf"}
    have_ai = deepfake.available()
    if not (have_ai["picture"] or have_ai["newer"]):
        C.empty_state("smart_toy", "The AI image models are not installed", "Run deepfake_model/export_models.py once. It saves them in models/deepfake.")
    elif not pics:
        C.empty_state("image", "No pictures in this case", "Add a JPG or PNG above. It is checked at once.")
    else:
        a, b, d = st.columns([4, 1.5, 1.5], vertical_alignment="bottom")
        pid = a.selectbox("Picture", list(pics), format_func=lambda i: pics[i].original_name, key="ai_img")
        one = b.button("Check picture", type="primary", icon=":material/search:", width="stretch", disabled=not can_run)
        every = d.button(f"Check all {len(pics)}", icon=":material/view_list:", width="stretch", disabled=not can_run)
        st.markdown('<div class="sp-caption">For any photo: places, vehicles, damage, goods or people. For a swapped face in a real photo, use Deepfake check.</div>', unsafe_allow_html=True)
        todo = list(pics.values()) if every else [pics[pid]] if one or added == pid else []
        if todo:
            bar = st.progress(0.0, "Checking on this computer…")
            for n, f in enumerate(todo, 1):
                try:
                    check_picture(f)
                except Exception as e:  # noqa: BLE001
                    st.error(f"{f.original_name} could not be checked ({type(e).__name__}).", icon=":material/error:")
                bar.progress(n / len(todo), f"Checked {n} of {len(todo)}")
            bar.empty()
        if got := st.session_state.get(f"ai_pic_{pid}"):
            html, height = V.panel(*got)
            st.iframe(html, height=height)
            C.section("What to do next")
            with C.card():
                st.markdown("\n".join(f"{i}. {s}" for i, s in enumerate(V.IMAGE_STEPS[got[2][0]], 1)))
        seen = [(f, st.session_state[f"ai_pic_{i}"]) for i, f in pics.items() if f"ai_pic_{i}" in st.session_state]
        if len(seen) > 1:
            C.section("Pictures checked", "highest first")
            top = lambda x: max(v for v in (x[1][1]["picture"], x[1][1]["newer"], 0) if v is not None)      # noqa: E731
            order = {"bad": 0, "warn": 1, "ok": 2}
            st.dataframe([{"Picture": f.original_name, "Result": g[2][1], "Score": f"{top((f, g)) * 100:.0f} / 100"} for f, g in sorted(seen, key=lambda x: (order[x[1][2][0]], -top(x)))], hide_index=True, width="stretch")
    experimental("In our widest test, of 57 AI pictures it called 23 AI-made, 9 undecided and missed 25. Of 168 real photos, most with a colour or beauty filter, it wrongly called 4 AI-made and 9 undecided.")

with tab_label:
    st.markdown('<div class="sp-caption">Some AI tools write a label into the pictures they make. This reads it.</div>', unsafe_allow_html=True)
    images = [f for f in files if f.mime != "application/pdf"]
    if not images:
        C.empty_state("image", "No images in this case", "Labels are read from JPG and PNG files.")
    found, clean = [], []
    for f in images:
        try:
            hits = ai_label.scan(intake.file_path(f))
        except OSError:
            hits = []
        (found if hits else clean).append((f, hits))
    for f, hits in found:
        with C.card():
            for kind, why in hits:
                result("warn" if kind != "credentials" else "none", {"made": "Labelled as AI-made", "edited": "Labelled as partly AI", "credentials": "Content Credentials"}[kind], f.original_name, why)
    if clean:
        with C.card():
            result("none", "No AI label found", f"{len(clean)} of {len(images)} images", "This does not mean they are genuine. WhatsApp, screenshots and re-saving usually remove labels.")
            st.markdown("".join(f'<span class="sp-ent">{escape(f.original_name)}</span>' for f, _ in clean), unsafe_allow_html=True)

with tab_edit:
    experimental("A model trained by the team marks areas that look edited.")
    have = learned.available()
    if not have:
        C.empty_state("model_training", "No trained model installed", "Copy upi_tamper.onnx, upi_tamper.json and val_results.md into models/upi (payment screenshots) or models/receipt (receipts).")
    elif not files:
        C.empty_state("image", "No files in this case", "Upload evidence first.")
    else:
        a, b, d = st.columns([3, 2.4, 1], vertical_alignment="bottom")
        ids = {f.file_id: f for f in files}
        fid = a.selectbox("File", list(ids), format_func=lambda i: ids[i].original_name, key="ai_file")
        has_ref = any(e["kind"] == "txn" for e in store.list_entities(c, fid)) and ids[fid].mime != "application/pdf"
        key = b.selectbox("Trained on", have, index=have.index("upi") if has_ref and "upi" in have else have.index("receipt") if "receipt" in have else 0,
                          format_func=learned.MODELS.get, key=f"ai_model_{fid}")
        page = int(d.number_input("Page", 1, max(ids[fid].pages, 1), key=f"ai_page_{fid}", disabled=ids[fid].pages <= 1))
        note = learned.measured(key)
        st.markdown(f'<div class="sp-caption">{escape(note + " " if note else "")}Use it only for {learned.MODELS[key].lower()}; on other files its result means little.</div>', unsafe_allow_html=True)
        slot = f"ai_res_{fid}_{page}_{key}"
        if st.button("Check this file", type="primary", icon=":material/search:", disabled=not can_run):
            try:
                with st.spinner("Checking on this computer…"):
                    st.session_state[slot] = learned.check(key, render.page_image(ids[fid], page))
                store.log_custody(c, fid, "analyse", officer, json.dumps({"module": f"experimental edit check ({key})", "score": round(st.session_state[slot]["score"], 4), "page": page}))
            except Exception as e:  # noqa: BLE001
                st.error(f"The check could not run ({type(e).__name__}). The other checks are not affected.", icon=":material/error:")
        r = st.session_state.get(slot)
        if r:
            with C.card():
                if r["flagged"]:
                    result("warn", "Edit suspected", f"{len(r['boxes'])} marked area(s)", f"Score {r['score']:.2f}. Compare the marked areas with the original by eye.")
                else:
                    result("none", "No edit found", ids[fid].original_name, f"Score {r['score']:.2f}. The model misses some edits, so this does not mean that the file is genuine.")
                if r["resized"]:
                    st.caption("This large scan was made smaller before the check, which can hide small edits.")
                st.image(r["overlay"], width=min(r["overlay"].shape[1], 620))
