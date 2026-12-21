"""Triage: all files of the case, worst first, with verdict badges and filters."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import pandas as pd
import streamlit as st

import ui
from db import store

ui.header("Triage", "Files sorted by tampering score, highest first")
c, case, officer = ui.sidebar()
ui.require_case(case)

rows = []
for f in store.list_files(c, case.case_id):
    r = store.get_result(c, f.file_id)
    fnds = store.list_findings(c, f.file_id)
    actionable = [x for x in fnds if x.score > 0]
    reviewed = {rv.finding_id for rv in store.list_reviews_for_file(c, f.file_id)}
    rows.append({"file_id": f.file_id, "File": f.original_name, "Pages": f.pages,
                 "Score": r.score if r else None, "Verdict": r.verdict if r else "Not analysed",
                 "Confidence": r.confidence if r else "", **{m: (r.module_scores.get(m) if r else None) for m in "BCD"},
                 "Findings": len(actionable), "Reviewed": f"{len(reviewed & {x.finding_id for x in actionable})}/{len(actionable)}"})
if not rows:
    st.info("No files yet. Upload evidence first.")
    st.stop()
df = pd.DataFrame(rows).sort_values("Score", ascending=False, na_position="last").reset_index(drop=True)

counts = df["Verdict"].value_counts()
cols = st.columns(4)
cols[0].markdown(ui.tile("files", len(df)), unsafe_allow_html=True)
for col, v in zip(cols[1:], ["Strong signs of tampering", "Needs review", "Consistent"]):
    col.markdown(ui.tile(f"{ui.VERDICT_EMOJI[v]} {v}", int(counts.get(v, 0))), unsafe_allow_html=True)

with st.expander("Filters", expanded=True):
    f1, f2, f3 = st.columns([2, 2, 2])
    verdicts = f1.multiselect("Verdict", ["Strong signs of tampering", "Needs review", "Consistent", "Not analysed"],
                              default=["Strong signs of tampering", "Needs review", "Consistent", "Not analysed"])
    min_score = f2.slider("Minimum score", 0, 100, 0)
    q = f3.text_input("File name contains")
    f4, f5 = st.columns(2)
    only_unreviewed = f4.checkbox("Only files with unreviewed findings")
    module = f5.selectbox("Module flagged (≥ 0.3)", ["any", "B tamper", "C metadata", "D text"])

view = df[df["Verdict"].isin(verdicts) & (df["Score"].fillna(0) >= min_score)]
if q:
    view = view[view["File"].str.contains(q, case=False)]
if only_unreviewed:
    view = view[view["Reviewed"].map(lambda s: s.split("/")[0] != s.split("/")[1])]
if module != "any":
    view = view[view[module[0]].fillna(0) >= 0.3]
view = view.reset_index(drop=True)

show = view.assign(Verdict=view["Verdict"].map(ui.verdict_label)).drop(columns=["file_id"])
ev = st.dataframe(show, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                  column_config={"Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%.0f"),
                                 **{m: st.column_config.NumberColumn(m, format="%.2f", help={"B": "Tamper", "C": "Metadata", "D": "Text"}[m]) for m in "BCD"}})
st.caption(f"{len(view)} of {len(df)} file(s). Verdicts are a triage aid: {ui.DISCLAIMER}.")
sel = ev.selection.rows
if sel:
    fid = int(view.iloc[sel[0]]["file_id"])
    if st.button(f"Open “{view.iloc[sel[0]]['File']}” in Review →", type="primary"):
        st.session_state["file_id"] = fid
        ui.go("3_Review.py")
else:
    st.caption("Select a row to open it in Review.")
