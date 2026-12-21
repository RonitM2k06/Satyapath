"""Entities: identifiers extracted from the evidence (cards per type) and the ones that repeat across files."""
import sys
from collections import defaultdict
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import components as C
import ui
from core import text
from db import store

c, case, officer = ui.page("Entities", "Identifiers extracted from the evidence, and where they repeat")
ui.require_case(case)

KINDS = {"UPI": ("account_balance_wallet", "UPI IDs"), "phone": ("call", "Phone numbers"), "account": ("account_balance", "Account numbers"),
         "IFSC": ("domain", "IFSC codes"), "txn": ("receipt_long", "Transaction refs (UTR)"), "amount": ("currency_rupee", "Amounts"), "date": ("event", "Dates")}
files = store.list_files(c, case.case_id)
names = {f.file_id: f.original_name for f in files}
ents = store.list_entities_for_case(c, case.case_id)
if not ents:
    C.empty_state("hub", "No entities yet", "Entities appear after files are analysed (UPI IDs, phone numbers, amounts, dates, references).")
    st.stop()

links = text.link_entities(case.case_id, conn=c)
C.stat_strip([C.stat_tile("Entities extracted", len(ents), "hub", "navy"), C.stat_tile("Distinct values", len({(e["kind"], e["value"]) for e in ents}), "fingerprint", "accent"),
              C.stat_tile("Linked across files", len(links), "link", "bad" if links else "ok", "same value in 2+ files")])

C.section("Linked across files", "the same identifier in more than one file")
if not links:
    C.empty_state("link_off", "Nothing repeats", "No UPI ID, phone number, account or reference appears in more than one file of this case.")
for i, l in enumerate(links):
    with C.card():
        icon, label = KINDS.get(l["kind"], ("tag", l["kind"]))
        a, b = st.columns([2.4, 3.6], vertical_alignment="center")
        a.markdown(f'<div class="sp-caption" style="text-transform:uppercase;letter-spacing:.08em;font-weight:650">{C.ms(icon)} {escape(label)}</div>'
                   f'<div class="sp-ent" style="margin-top:6px;font-size:14px">{escape(l["value"])} <em>{len(l["file_ids"])} files</em></div>', unsafe_allow_html=True)
        cols = b.columns(min(len(l["file_ids"]), 3))
        for j, fid in enumerate(l["file_ids"]):
            if cols[j % len(cols)].button(names.get(fid, str(fid)), key=f"lk{i}_{fid}", icon=":material/open_in_new:", width="stretch"):
                st.session_state["file_id"] = fid
                ui.go("3_Review.py")

C.section("Everything extracted", "by type")
by = defaultdict(lambda: defaultdict(set))
for e in ents:
    by[e["kind"]][e["value"]].add(e["original_name"])
cols = st.columns(3)
for n, kind in enumerate(k for k in KINDS if k in by):
    icon, label = KINDS[kind]
    vals = by[kind]
    with cols[n % 3]:
        with C.card():
            chips = "".join(f'<span class="sp-ent">{escape(v)}' + (f' <em>×{len(fs)}</em>' if len(fs) > 1 else "") + "</span>"
                            for v, fs in sorted(vals.items(), key=lambda kv: -len(kv[1]))[:12])
            more = f'<div class="sp-caption">+{len(vals) - 12} more</div>' if len(vals) > 12 else ""
            st.markdown(f'<div style="display:flex;justify-content:space-between;align-items:center"><b>{C.ms(icon)} {label}</b>'
                        f'<span class="sp-badge none">{len(vals)}</span></div><div style="margin-top:10px">{chips}</div>{more}', unsafe_allow_html=True)
st.markdown('<div class="sp-caption" style="margin-top:8px">Extracted by OCR or the PDF text layer. Check values against the image before relying on them.</div>', unsafe_allow_html=True)
