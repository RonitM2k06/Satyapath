"""Timeline: what the evidence says happened, in order, and where the files contradict each other."""
import sys
from datetime import date
from html import escape
from itertools import groupby
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import cv2
import streamlit as st

import components as C
import ui
from core import crosscheck, records, render, timeline

c, case, officer = ui.page("Timeline", "What the evidence says happened, in order. Every entry opens its file")
ui.require_case(case)

tl = timeline.build(c, case.case_id)
if not tl["files"]:
    C.empty_state("timeline", "No files yet", "Upload evidence to this case first.")
    st.stop()
if not tl["dated"] and not tl["undated"]:
    C.empty_state("timeline", "No dates or times found", "Entries appear after files are analysed.")
    st.stop()

a, b = st.columns([1.3, 3], vertical_alignment="bottom")
reported = a.date_input("Complaint made on (optional)", value=None, format="DD/MM/YYYY", key=f"reported_{case.case_id}")
b.markdown('<div class="sp-caption">Set this to flag files dated after the complaint. It is not saved with the case.</div>', unsafe_allow_html=True)
matches = records.match_payments(c, case.case_id, tl)
bad = records.as_conflicts(matches) + timeline.conflicts(tl, reported)
recs = records.timeline_rows(c, case.case_id, tl)
clashing = {fid for fid, v in crosscheck.conflicts(c, case.case_id, tl).items() if crosscheck.standing(v)}
n_files = len(tl["files"])
C.stat_strip([C.stat_tile("Entries with a date", len(tl["dated"]), "event", "navy"),
              C.stat_tile("Files placed", f"{len({e.file_id for e in tl['dated']})} of {n_files}", "folder_open", "accent"),
              C.stat_tile("Contradictions", len(bad), "report", "bad" if bad else "ok", "between files, or with the bank records")])


def open_file(fid, page=1):
    st.session_state["file_id"] = fid
    st.session_state["page"] = page
    ui.go("3_Review.py")


def spot(e):
    """The part of the page the entry was read from, outlined."""
    img = render.page_image(tl["files"][e.file_id], e.page).copy()
    x, y, w, h = e.bbox
    cv2.rectangle(img, (x - 5, y - 5), (x + w + 5, y + h + 5), (40, 140, 242), 2)
    pad_x, pad_y = max(140, w), max(60, 3 * h)
    crop = img[max(0, y - pad_y):y + h + pad_y, max(0, x - pad_x):x + w + pad_x]
    st.image(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))


def chips(fid):
    k = tl["facts"][fid]
    if len(k.get("txn", [])) > 1:      # a statement: its amounts can't be tied to one entry
        return ""
    vals = ([timeline.pretty(v) for v in k.get("amount", [])[:2]] + k.get("UPI", [])[:2] + [f"Ref {v}" for v in k.get("txn", [])])
    return "".join(f'<span class="sp-ent">{escape(v)}</span>' for v in vals)


def title(e):
    if any(ch.isalpha() for ch in timeline.without_dates(e.detail)):
        return e.detail
    return "Payment record" if tl["facts"][e.file_id].get("txn") else "Date on the document"


def row(e, key, first_of_file=True):
    with C.card():
        t, m, o = st.columns([0.8, 4.4, 1.5], vertical_alignment="center")
        t.markdown(f'<div style="font-weight:700;font-size:16px">{e.clock or "—"}</div>'
                   + ("" if e.clock else '<div class="sp-caption">no time</div>'), unsafe_allow_html=True)
        m.markdown(f'<div style="font-weight:600">{escape(title(e))}</div>'
                   f'<div class="sp-caption" style="margin:3px 0 6px">{escape(e.file_name)}' + (f" · page {e.page}" if e.page > 1 else "") + "</div>"
                   + (chips(e.file_id) if first_of_file else "") + (C.verdict_badge(e.verdict) if e.verdict and not (e.file_id in clashing and e.verdict == "Consistent") else "")
                   + (' <span class="sp-badge bad"><i></i>Contradicted</span>' if e.file_id in clashing else ""), unsafe_allow_html=True)
        if o.button("Open file", key=f"op{key}", icon=":material/open_in_new:", width="stretch"):
            open_file(e.file_id, e.page)
        if e.bbox and o.toggle("Show where", key=f"sp{key}"):
            try:
                with m:
                    spot(e)
            except Exception:  # noqa: BLE001 - working copy missing or unreadable
                m.caption("The page image is not available.")


if bad:
    C.section("Contradictions", "check these first")
    for i, x in enumerate(bad):
        with C.card():
            l, r = st.columns([4.4, 1.9], vertical_alignment="center")
            l.markdown(f'<span class="sp-badge {"bad" if x.kind.startswith("ref") else "warn"}"><i></i>Contradiction</span>'
                       f'<div style="font-weight:650;margin-top:8px">{escape(x.title)}</div><div class="sp-caption">{escape(x.detail)}</div>', unsafe_allow_html=True)
            for fid in x.file_ids:
                if r.button(tl["files"][fid].original_name, key=f"cf{i}_{fid}", icon=":material/open_in_new:", width="stretch"):
                    open_file(fid)

n = 0
seen = set()
merged = sorted([(e.sort_key[:2], 0, i, e) for i, e in enumerate(tl["dated"])] + [((r["day"], r["clock"] or ""), 1, i, r) for i, r in enumerate(recs)], key=lambda x: x[:3])
for day, group in groupby(merged, key=lambda x: x[0][0]):
    C.section(f"{date.fromisoformat(day):%d %b %Y}", f"{date.fromisoformat(day):%A}")
    for _, is_record, _, e in group:
        if is_record:
            with C.card():
                t, m = st.columns([0.8, 5.9], vertical_alignment="center")
                t.markdown(f'<div style="font-weight:700;font-size:16px">{e["clock"] or "—"}</div>' + ("" if e["clock"] else '<div class="sp-caption">no time</div>'), unsafe_allow_html=True)
                m.markdown(f'<div style="font-weight:600">{C.ms("account_balance" if e["kind"] == "bank" else "call")} {escape(e["text"])}</div>'
                           f'<div class="sp-caption">{escape(e["source"])} · row {e["row_no"]}</div>', unsafe_allow_html=True)
            continue
        row(e, f"d{n}", e.file_id not in seen)
        seen.add(e.file_id)
        n += 1

if tl["undated"]:
    C.section("Time shown, but no date", "for example a chat marked TODAY; kept in the order on the page")
    for fid, group in groupby(tl["undated"], key=lambda e: e.file_id):
        group = list(group)
        with st.expander(f"{group[0].file_name} · {len(group)} {'entry' if len(group) == 1 else 'entries'}"):
            for k, e in enumerate(group):
                row(e, f"u{fid}_{k}", k == 0)

if tl["silent"]:
    C.section("No date or time found")
    st.markdown("".join(f'<span class="sp-ent">{escape(f.original_name)}</span>' for f in tl["silent"]), unsafe_allow_html=True)

st.markdown('<div class="sp-caption" style="margin-top:8px">These are the dates and times written in the evidence, read by OCR or from the PDF text. '
            'A forged file can show a false time: check the verdict beside each entry.</div>', unsafe_allow_html=True)
