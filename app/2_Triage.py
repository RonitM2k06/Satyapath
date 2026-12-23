"""Triage: every file of the case, worst first, with thumbnail, verdict, score bar, module chips and review status."""
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import crosscheck, intake
from db import store

c, case, officer = ui.page("Triage", "Contradicted files first, then by tampering score")
ui.require_case(case)


def show_removed():
    if removed := store.list_removed(c, case.case_id):
        with st.expander(f"Removed files ({len(removed)})", icon=":material/delete:"):
            st.dataframe([{"File": r["original_name"], "Removed by": r["removed_by"], "When": C.fmt_dt(r["removed_at"]), "Reason": r["reason"], "SHA-256": r["sha256"]} for r in removed], hide_index=True, width="stretch")


if gone := st.session_state.pop("removed_note", None):
    st.success(f"{gone} was removed from the case.", icon=":material/check_circle:")
rows, clash = [], crosscheck.conflicts(c, case.case_id)
for f in store.list_files(c, case.case_id):
    r = store.get_result(c, f.file_id)
    act = {x.finding_id for x in store.list_findings(c, f.file_id) if x.score > 0}
    done = {rv.finding_id for rv in store.list_reviews_for_file(c, f.file_id)} & act
    imgs = intake.page_images(f)
    rows.append(dict(f=f, r=r, score=r.score if r else -1, verdict=crosscheck.verdict(r.verdict, clash.get(f.file_id)) if r else "Not analysed", against=crosscheck.standing(clash.get(f.file_id)), n_act=len(act), n_done=len(done),
                     thumb=imgs[0] if imgs else intake.file_path(f)))
if not rows:
    C.empty_state("view_list", "No files to triage", "Upload evidence to this case first.")
    show_removed()
    st.stop()
rows.sort(key=lambda x: (not x["against"], -x["score"]))

counts = {v: sum(1 for x in rows if x["verdict"] == v) for v in (crosscheck.CONTRADICTED, "Strong signs of tampering", "Needs review", "Consistent")}
C.stat_strip([C.stat_tile("Files", len(rows), "description", "navy"),
              C.stat_tile("Contradicted", counts[crosscheck.CONTRADICTED], "compare_arrows", "bad", "by other evidence"),
              C.stat_tile("Strong signs of tampering", counts["Strong signs of tampering"], "gpp_maybe", "bad"),
              C.stat_tile("Needs review", counts["Needs review"], "visibility", "warn"),
              C.stat_tile("Consistent", counts["Consistent"], "check_circle", "ok")])

with C.card():
    f1, f2, f3, f4 = st.columns([2, 5.2, 1.5, 1.6], vertical_alignment="bottom")
    q = f1.text_input("Search", placeholder="File name…", icon=":material/search:")
    verdicts = f2.pills("Verdict", list(counts), selection_mode="multi", default=list(counts))
    module = f3.selectbox("Module flagged", ["Any", "A · Template", "B · Tamper", "C · Metadata", "D · Text"])
    only_open = f4.toggle("To review", help="Files with findings you have not decided on yet")

view = [x for x in rows if (x["verdict"] in verdicts or x["verdict"] == "Not analysed") and (not q or q.lower() in x["f"].original_name.lower())]
if module != "Any":
    view = [x for x in view if x["r"] and x["r"].module_scores.get(module[0], 0) >= C.FLAG]
if only_open:
    view = [x for x in view if x["n_act"] > x["n_done"] or any(a["decision"] is None for a in x["against"])]

C.section("Files", f"{len(view)} of {len(rows)}")
W = [0.8, 2.8, 3.1, 1.8, 1.9, 1.7, 1.2, 0.7]
REASONS = ["Uploaded by mistake", "Duplicate file", "Belongs to another case", "Contains personal data that is not needed", "Other"]


@st.dialog("Remove this file from the case?")
def confirm_remove(f):
    st.markdown(f"**{escape(f.original_name)}** and its findings, decisions and results will be removed. This cannot be undone.")
    why = st.selectbox("Reason", REASONS, key=f"why{f.file_id}")
    note = st.text_input("Details" + ("" if why == "Other" else " (optional)"), key=f"whyn{f.file_id}")
    st.markdown('<div class="sp-caption">The file name, SHA-256, custody log, your name and the reason are kept. Your own original file is not touched.</div>', unsafe_allow_html=True)
    a, b = st.columns(2)
    if a.button("Cancel", key=f"cx{f.file_id}", width="stretch"):
        st.rerun()
    if b.button("Remove file", key=f"rm{f.file_id}", type="primary", icon=":material/delete:", width="stretch", disabled=why == "Other" and not note.strip()):
        try:
            intake.remove(f.file_id, officer, note.strip() if why == "Other" else why + (f": {note.strip()}" if note.strip() else ""), ui.conn())      # a new connection: the pop-up runs in another thread than the page
        except Exception as e:  # noqa: BLE001
            st.error(f"The file could not be removed ({type(e).__name__}).", icon=":material/error:")
        else:
            if st.session_state.get("file_id") == f.file_id:
                st.session_state.pop("file_id")
            st.session_state["removed_note"] = f.original_name
            st.rerun()


with C.card():
    hd = st.columns(W)
    for col, t in zip(hd, ["", "File", "Verdict", "Score", "Modules", "Review", "", ""]):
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
            if x["against"]:
                cols[2].markdown(C.verdict_badge(x["verdict"]) + f'<div class="sp-fsub" style="margin-top:5px">{escape(x["against"][0]["title"])}'
                                 + (f' (+{len(x["against"]) - 1} more)' if len(x["against"]) > 1 else "") + f'</div><div class="sp-fsub">Image checks: {r.verdict}</div>', unsafe_allow_html=True)
            else:
                cols[2].markdown(C.verdict_badge(x["verdict"], r.confidence if r else ""), unsafe_allow_html=True)
            cols[3].markdown(C.score_bar(r.score, r.verdict) if r else '<span class="sp-caption">—</span>', unsafe_allow_html=True)
            cols[4].markdown(C.module_chips(r.module_scores) if r else "", unsafe_allow_html=True)
            left = sum(a["decision"] is None for a in x["against"])
            if left:
                rev = C.status_dot(f'{left} contradiction{"s" if left > 1 else ""} to decide', "var(--bad)")
            elif not x["n_act"]:
                rev = C.status_dot("Nothing to review", "var(--ink-300)")
            elif x["n_done"] == x["n_act"]:
                rev = C.status_dot(f'Reviewed {x["n_done"]}/{x["n_act"]}', "var(--ok)")
            elif x["n_done"]:
                rev = C.status_dot(f'{x["n_done"]}/{x["n_act"]} reviewed', "var(--warn)")
            else:
                rev = C.status_dot(f'{x["n_act"]} to review', "var(--accent)")
            cols[5].markdown(rev, unsafe_allow_html=True)
            if cols[6].button("Open", key=f"open{f.file_id}", width="stretch"):
                st.session_state["file_id"] = f.file_id
                st.session_state.pop("finding_id", None)
                ui.go("3_Review.py")
            if auth.can("upload") and cols[7].button("", key=f"del{f.file_id}", icon=":material/delete:", help="Remove from the case", width="stretch"):
                confirm_remove(f)
st.markdown('<div class="sp-caption" style="margin-top:8px">Modules: A template · B tamper · C metadata · D text. Green = clean, amber = flagged, red = strong. '
            f'Verdicts are a triage aid: {C.DISCLAIMER}.</div>', unsafe_allow_html=True)
show_removed()
