"""Review: original vs heatmap overlay, findings with bbox highlight, Accept/Reject/Correct, hash verification."""
import json
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import ui
from core import intake, render
from core.models import Review
from db import store

ui.header("Review", "Check each finding against the evidence and record your decision")
c, case, officer = ui.sidebar()
ui.require_case(case)

files = store.list_files(c, case.case_id)
if not files:
    st.info("No files yet. Upload evidence first.")
    st.stop()
res = {f.file_id: store.get_result(c, f.file_id) for f in files}
order = sorted(files, key=lambda f: -(res[f.file_id].score if res[f.file_id] else -1))
ids = [f.file_id for f in order]
cur = st.session_state.get("file_id")
names = {f.file_id: (f"{f.original_name}  ·  {res[f.file_id].score:.0f} {res[f.file_id].verdict}" if res[f.file_id]
                      else f.original_name) for f in files}
fid = st.selectbox("File", ids, index=ids.index(cur) if cur in ids else 0, format_func=names.get)
st.session_state["file_id"] = fid
f = store.get_file(c, fid)
r = res[fid]
findings = store.list_findings(c, fid)
reviews = store.list_reviews_for_file(c, fid)
latest = {}
for rv in reviews:
    latest[rv.finding_id] = rv
actionable = [x for x in findings if x.score > 0]

left, right = st.columns([3, 2], gap="large")

with right:
    if r:
        st.markdown(f'<div class="sp-card"><b>AI verdict</b> (triage aid, {ui.DISCLAIMER})<br>'
                    f'{ui.badge(r.verdict)} &nbsp; score <b>{r.score:.0f}/100</b> · confidence <b>{r.confidence}</b><br>'
                    f'<small>Modules: ' + ", ".join(f"{m} {s:.2f}" for m, s in sorted(r.module_scores.items())) +
                    '</small></div>', unsafe_allow_html=True)
    acc = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "accept")
    rej = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "reject")
    cor = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "correct")
    pend = len(actionable) - acc - rej - cor
    if not actionable:
        od = "No findings to review"
    elif pend == len(actionable):
        od = "Pending: no finding reviewed yet"
    elif acc and not pend:
        od = f"Officer accepted {acc} finding(s)"
    elif not acc and not cor and not pend:
        od = "Officer rejected all findings (judged false alarms)"
    else:
        od = f"In progress: {acc} accepted, {rej} rejected, {cor} corrected, {pend} pending"
    st.markdown(f'<div class="sp-card" style="border-left-color:#0B1F3A"><b>Officer decision</b><br>{od}</div>', unsafe_allow_html=True)

    st.markdown("**Findings**")
    if not findings:
        st.success("No findings were raised for this file.")
    sel_id = None
    if findings:
        def lab(x):
            rv = latest.get(x.finding_id)
            tag = {"accept": "✅", "reject": "❌", "correct": "✏️"}.get(rv.decision, "") if rv else ("ⓘ" if x.score == 0 else "•")
            return f"{tag} #{x.finding_id} · {x.module}:{x.type} · {x.score:.2f}"
        fids = [x.finding_id for x in findings]
        cur_f = st.session_state.get("finding_id")
        sel_id = st.selectbox("Finding", fids, index=fids.index(cur_f) if cur_f in fids else 0,
                              format_func=lambda i: lab(next(x for x in findings if x.finding_id == i)), key="finding_id")
        sel = next(x for x in findings if x.finding_id == sel_id)
        st.markdown(f'<div class="sp-card"><b>{sel.module}: {sel.type}</b> · score {sel.score:.2f} · page {sel.page}<br>{sel.reason}'
                    + (f"<br><small>Box: x={sel.bbox[0]}, y={sel.bbox[1]}, w={sel.bbox[2]}, h={sel.bbox[3]}</small>" if sel.bbox else "")
                    + "</div>", unsafe_allow_html=True)
        if sel.page != st.session_state.get("page", 1) and sel.page <= f.pages:
            st.session_state["page"] = sel.page
        with st.form(f"review_{sel_id}", clear_on_submit=True):
            dec = st.radio("Your decision", ["accept", "reject", "correct"], horizontal=True,
                           format_func={"accept": "Accept (valid concern)", "reject": "Reject (false alarm)", "correct": "Correct (needs fixing)"}.get)
            note = st.text_area("Note", placeholder="Why? (required for Correct)", height=80)
            if st.form_submit_button("Save decision", type="primary"):
                if not officer:
                    st.error("Enter the officer name in the sidebar first.")
                elif dec == "correct" and not note.strip():
                    st.error("Add a note describing the correction.")
                else:
                    store.add_review(c, Review(sel_id, officer, dec, note.strip()))
                    store.log_custody(c, fid, "review", officer, json.dumps({"finding_id": sel_id, "decision": dec, "note": note.strip()}))
                    st.rerun()
        hist = [rv for rv in reviews if rv.finding_id == sel_id]
        if hist:
            with st.expander(f"Decision history ({len(hist)})", expanded=True):
                for rv in hist:
                    st.write(f"**{rv.decision}** by {rv.officer} at {rv.timestamp}" + (f": {rv.note}" if rv.note else ""))

    st.markdown("**Integrity**")
    st.caption(f"SHA-256 at ingest: `{f.sha256}`")
    if st.button("Verify hash now"):
        ok = intake.verify_hash(fid, conn=c)
        (st.success if ok else st.error)("Hash matches the value recorded at ingest." if ok else "HASH MISMATCH: the working copy differs from ingest.")
    with st.expander("Chain of custody"):
        st.dataframe([{k: x[k] for k in ("timestamp", "action", "actor", "details")} for x in store.get_custody_log(c, fid)],
                     hide_index=True, width="stretch")

with left:
    pages = max(f.pages, 1)
    if st.session_state.get("page", 1) > pages:
        st.session_state["page"] = 1
    c1, c2, c3 = st.columns([1, 2, 2])
    page = c1.number_input("Page", 1, pages, key="page") if pages > 1 else 1
    mode = c2.radio("View", ["Original", "Heatmap overlay"], horizontal=True)
    heat = None
    if mode == "Heatmap overlay":
        av = render.available_heatmaps(f, int(page))
        if av:
            heat = c3.selectbox("Heatmap", av, format_func=render.HEATMAP_METHODS.get)
        else:
            c3.caption("No heatmaps for this page (PDF text edits leave no pixel trace).")
    boxes = st.checkbox("Show finding boxes", value=True)
    try:
        img = render.render(f, int(page), heat, findings if boxes else [x for x in findings if x.finding_id == sel_id], sel_id)
        st.image(img, width="stretch", caption=f"{f.original_name} · page {int(page)}" + (f" · {render.HEATMAP_METHODS[heat]} (bright = more unusual)" if heat else ""))
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not render the page: {e}")
