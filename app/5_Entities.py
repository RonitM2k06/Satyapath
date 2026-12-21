"""Entities: extracted UPI IDs, phones, amounts, ... and links between files of the case."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import pandas as pd
import streamlit as st

import ui
from core import text
from db import store

ui.header("Entities", "Identifiers extracted from the evidence and where they repeat")
c, case, officer = ui.sidebar()
ui.require_case(case)

names = {f.file_id: f.original_name for f in store.list_files(c, case.case_id)}
st.subheader("Cross-file links")
links = text.link_entities(case.case_id, conn=c)
if links:
    st.caption("The same UPI ID, phone number, account or transaction reference appears in more than one file.")
    st.dataframe(pd.DataFrame([{"Kind": l["kind"], "Value": l["value"], "Files": len(l["file_ids"]),
                                "Appears in": ", ".join(names.get(i, str(i)) for i in l["file_ids"])} for l in links]),
                 hide_index=True, width="stretch")
else:
    st.info("No identifier appears in more than one file of this case.")

st.subheader("All extracted entities")
ents = store.list_entities_for_case(c, case.case_id)
if not ents:
    st.info("No entities extracted yet. Analyse files first.")
    st.stop()
df = pd.DataFrame([{"Kind": e["kind"], "Value": e["value"], "File": e["original_name"], "Page": e["page"]} for e in ents])
kinds = st.multiselect("Kind", sorted(df["Kind"].unique()), default=sorted(df["Kind"].unique()))
q = st.text_input("Value contains")
view = df[df["Kind"].isin(kinds)]
if q:
    view = view[view["Value"].str.contains(q, case=False, regex=False)]
st.dataframe(view, hide_index=True, width="stretch")
st.caption("Extracted by OCR / the PDF text layer; check values against the image before relying on them.")
