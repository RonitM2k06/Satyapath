"""Records: import bank statements and call records, then compare them with the documents of the case."""
import csv
import io
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import records, timeline
from db import store

c, case, officer = ui.page("Records", "Compare the documents with bank statements and call records")
ui.require_case(case)

TONE = {"differ": ("bad", "Does not match"), "missing": ("bad", "Not in the records"), "unclear": ("warn", "Check by eye"), "agree": ("ok", "Matches")}
if st.session_state.get("rec_msg"):
    for level, text in st.session_state.pop("rec_msg"):
        (st.success if level == "ok" else st.warning)(text)


def open_file(fid):
    st.session_state["file_id"] = fid
    st.session_state["page"] = 1
    ui.go("3_Review.py")


def importer():
    up = st.file_uploader("Bank statement or call records (CSV or Excel)", type=["csv", "xlsx", "xlsm", "txt"], key=f"rec_up{st.session_state.get('rec_n', 0)}")
    if not auth.can("upload"):
        ui.read_only_notice()
        return
    if not up:
        return
    data = up.getvalue()
    try:
        table = records.read_table(up.name, data)
    except records.RecordError as e:
        st.error(str(e), icon=":material/error:")
        return
    names, tag = list(table.columns), f"{case.case_id}_{up.file_id}"
    kinds = list(records.KINDS)
    kind = st.radio("What is this file?", kinds, index=kinds.index(records.guess_kind(names)), format_func=records.KINDS.get, horizontal=True, key=f"kind_{tag}")
    guess, chosen = records.guess_columns(names, kind), {}
    st.markdown('<div class="sp-caption">Check that each field uses the right column. They were filled in from the column names.</div>', unsafe_allow_html=True)
    grid = st.columns(3)
    for i, (f, label) in enumerate(records.FIELDS[kind]):
        need = " *" if f in records.REQUIRED[kind] else ""
        chosen[f] = grid[i % 3].selectbox(label + need, [None, *names], index=names.index(guess[f]) + 1 if f in guess else 0,
                                          format_func=lambda v: v or "Not in this file", key=f"col_{tag}_{kind}_{f}")
    st.dataframe(table.head(5), hide_index=True, width="stretch")
    if st.button(f"Import {len(table):,} rows", type="primary", icon=":material/download_done:"):
        try:
            rows, warn = records.parse(table, kind, chosen)
            records.save(c, case.case_id, up.name, data, kind, rows, officer)
        except records.RecordError as e:
            st.error(str(e), icon=":material/error:")
            return
        st.session_state["rec_msg"] = [("ok", f"Imported {len(rows):,} rows from {up.name}.")] + [("warn", w) for w in warn]
        st.session_state["rec_n"] = st.session_state.get("rec_n", 0) + 1      # empties the uploader
        st.rerun()


have = store.list_record_files(c, case.case_id)
if have:
    with st.expander("Add another bank statement or call record file"):
        importer()
else:
    with C.card():
        importer()
    C.empty_state("table_view", "No records yet", "Add the bank's statement or the telecom company's call records. They are compared with the UTRs, amounts, dates and phone numbers in the documents.")
    st.stop()

tl = timeline.build(c, case.case_id)
ms = records.match_payments(c, case.case_id, tl)
n = {s: sum(m.status == s for m in ms) for s in TONE}
near = records.calls_near_payments(c, case.case_id, tl)
C.stat_strip([C.stat_tile("Payments that match", n["agree"], "check_circle", "ok"),
              C.stat_tile("Do not match", n["differ"], "report", "bad" if n["differ"] else "ok"),
              C.stat_tile("Not in the records", n["missing"], "search_off", "bad" if n["missing"] else "ok"),
              C.stat_tile("Calls near a payment", len(near), "call", "accent", f"within {records.NEAR_MIN} minutes")])

if any(h["kind"] == "bank" for h in have):
    C.section("Payments", "documents compared with the bank's own records")
    if not ms:
        st.markdown('<div class="sp-caption">No document in this case shows a UTR to compare.</div>', unsafe_allow_html=True)
    for i, m in enumerate(ms):
        tone, label = TONE[m.status]
        with C.card():
            a, b = st.columns([4.6, 1.7], vertical_alignment="center")
            a.markdown(f'<span class="sp-badge {tone}"><i></i>{label}</span><div style="font-weight:650;margin-top:8px">{escape(m.title)}</div>'
                       f'<div class="sp-caption">{escape(m.detail)}</div>', unsafe_allow_html=True)
            if b.button(tl["files"][m.file_id].original_name, key=f"m{i}", icon=":material/open_in_new:", width="stretch"):
                open_file(m.file_id)
    if ms:
        safe = lambda s: "'" + s if s[:1] in "=+-@" else s      # a cell that starts like this would run as a formula in Excel  # noqa: E731
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Result", "Document", "Reference", "Details"])
        w.writerows([TONE[m.status][1], safe(tl["files"][m.file_id].original_name), "'" + m.ref, safe(m.detail)] for m in ms)
        st.download_button("Download this list", buf.getvalue().encode("utf-8-sig"), f"case_{case.case_id}_payments.csv", "text/csv", icon=":material/download:")

if any(h["kind"] == "calls" for h in have):
    C.section("Calls around the payments", f"within {records.NEAR_MIN} minutes of the time on a payment document")
    if near:
        st.dataframe([{"Date": f"{timeline.date.fromisoformat(r['day']):%d %b %Y}", "Time": r["clock"], "Caller": r["party"], "Called": r["other"], "Duration": records.duration(r["seconds"]),
                       "Compared with the payment": "same minute" if not r["gap"] else f"{abs(r['gap'])} min {'after' if r['gap'] > 0 else 'before'}", "Document": r["file_name"]} for r in near],
                     hide_index=True, width="stretch")
    else:
        st.markdown('<div class="sp-caption">No call falls near a payment time in the documents.</div>', unsafe_allow_html=True)
    C.section("Numbers in the call records", "numbers that also appear in the documents come first")
    st.dataframe([{"Number": s["number"], "In the documents": ", ".join(s["files"]) or "—", "Calls": s["calls"], "Total time": records.duration(s["seconds"]),
                   "First": f"{timeline.date.fromisoformat(s['first']):%d %b %Y}", "Last": f"{timeline.date.fromisoformat(s['last']):%d %b %Y}"}
                  for s in records.call_summary(c, case.case_id, tl)[:50]], hide_index=True, width="stretch")

C.section("Imported files")
for h in have:
    with C.card():
        a, b = st.columns([5, 1.3], vertical_alignment="center")
        a.markdown(f'<b>{escape(h["original_name"])}</b> <span class="sp-badge none">{records.KINDS[h["kind"]]}</span>'
                   f'<div class="sp-caption">{h["n"]:,} rows · {h["first_day"]} to {h["last_day"]} · added by {escape(h["added_by"])}, {C.fmt_dt(h["added_at"])}</div>{C.hash_pill(h["sha256"])}', unsafe_allow_html=True)
        if auth.can("upload") and b.button("Remove", key=f"rm{h['record_id']}", icon=":material/delete:", width="stretch", help="Removes the imported rows from this case. Your original file is not touched."):
            store.delete_record_file(c, h["record_id"])
            st.rerun()
st.markdown('<div class="sp-caption" style="margin-top:8px">A mismatch shows that two sources disagree, not which one is false. Confirm it with the bank or telecom company.</div>', unsafe_allow_html=True)
