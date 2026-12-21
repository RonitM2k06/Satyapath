"""Triage: every file of the case, worst first, with thumbnail, verdict, score bar, module chips and review status."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import components as C
import ui
from core import intake
from db import store

c, case, officer = ui.page("Triage", "Files sorted by tampering score, highest first")
ui.require_case(case)

rows = []
for f in store.list_files(c, case.case_id):
    r = store.get_result(c, f.file_id)
    act = {x.finding_id for x in store.list_findings(c, f.file_id) if x.score > 0}
    done = {rv.finding_id for rv in store.list_reviews_for_file(c, f.file_id)} & act
    imgs = intake.page_images(f)
    rows.append(dict(f=f, r=r, score=r.score if r else -1, verdict=r.verdict if r else "Not analysed", n_act=len(act), n_done=len(done),
                     thumb=imgs[0] if imgs else intake.file_path(f)))
if not rows:
    C.empty_state("view_list", "No files to triage", "Upload evidence to this case first.")
    st.stop()
rows.sort(key=lambda x: -x["score"])

counts = {v: sum(1 for x in rows if x["verdict"] == v) for v in ("Strong signs of tampering", "Needs review", "Consistent")}
C.stat_strip([C.stat_tile("Files", len(rows), "description", "navy"),
              C.stat_tile("Strong signs of tampering", counts["Strong signs of tampering"], "gpp_maybe", "bad"),
              C.stat_tile("Needs review", counts["Needs review"], "visibility", "warn"),
              C.stat_tile("Consistent", counts["Consistent"], "check_circle", "ok")])

with C.card():
    f1, f2, f3, f4 = st.columns([2.6, 3.4, 1.8, 1.8], vertical_alignment="bottom")
    q = f1.text_input("Search", placeholder="File name…", icon=":material/search:")
    verdicts = f2.pills("Verdict", ["Strong signs of tampering", "Needs review", "Consistent"], selection_mode="multi",
                        default=["Strong signs of tampering", "Needs review", "Consistent"])
    module = f3.selectbox("Module flagged", ["Any", "A · Template", "B · Tamper", "C · Metadata", "D · Text"])
    only_open = f4.toggle("Unreviewed only", help="Files with findings you have not decided on yet")

view = [x for x in rows if (x["verdict"] in verdicts or x["verdict"] == "Not analysed") and (not q or q.lower() in x["f"].original_name.lower())]
if module != "Any":
    view = [x for x in view if x["r"] and x["r"].module_scores.get(module[0], 0) >= C.FLAG]
if only_open:
    view = [x for x in view if x["n_act"] > x["n_done"]]

C.section("Files", f"{len(view)} of {len(rows)}")
W = [0.8, 2.9, 3.4, 2.0, 1.6, 1.7, 1.4]
with C.card():
    hd = st.columns(W)
    for col, t in zip(hd, ["", "File", "Verdict", "Score", "Modules", "Review", ""]):
        col.markdown(f'<div class="sp-th">{t}</div>', unsafe_allow_html=True)
    if not view:
        C.empty_state("filter_alt_off", "No files match these filters", "Clear the search or select more verdicts.")
    with st.container(key="rows"):
        for x in view:
            f, r = x["f"], x["r"]
            cols = st.columns(W, vertical_alignment="center")
            cols[0].markdown(C.thumbnail(x["thumb"]), unsafe_allow_html=True)
            cols[1].markdown(f'<div class="sp-fname">{f.original_name}</div><div class="sp-fsub">{f.pages} page{"s" if f.pages != 1 else ""} · {f.mime.split("/")[-1].upper()} · {C.fmt_dt(f.ingested_at)}</div>',
                             unsafe_allow_html=True)
            cols[2].markdown(C.verdict_badge(x["verdict"], r.confidence if r else ""), unsafe_allow_html=True)
            cols[3].markdown(C.score_bar(r.score, x["verdict"]) if r else '<span class="sp-caption">—</span>', unsafe_allow_html=True)
            cols[4].markdown(C.module_chips(r.module_scores) if r else "", unsafe_allow_html=True)
            if not x["n_act"]:
                rev = C.status_dot("Nothing to review", "var(--ink-300)")
            elif x["n_done"] == x["n_act"]:
                rev = C.status_dot(f'Reviewed {x["n_done"]}/{x["n_act"]}', "var(--ok)")
            elif x["n_done"]:
                rev = C.status_dot(f'{x["n_done"]}/{x["n_act"]} reviewed', "var(--warn)")
            else:
                rev = C.status_dot(f'{x["n_act"]} to review', "var(--accent)")
            cols[5].markdown(rev, unsafe_allow_html=True)
            if cols[6].button("Review", key=f"open{f.file_id}", icon=":material/arrow_forward:"):
                st.session_state["file_id"] = f.file_id
                st.session_state.pop("finding_id", None)
                ui.go("3_Review.py")
st.markdown('<div class="sp-caption" style="margin-top:8px">Modules: A template · B tamper · C metadata · D text. Green = clean, amber = flagged, red = strong. '
            f'Verdicts are a triage aid: {C.DISCLAIMER}.</div>', unsafe_allow_html=True)
