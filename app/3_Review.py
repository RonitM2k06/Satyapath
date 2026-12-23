"""Review: image viewer (original / heatmap overlay, finding boxes) + verdict, findings by module, decisions, integrity, custody."""
import json
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import ui
from core import assistant, crosscheck, intake, render
from core.models import Review
from db import store

c, case, officer = ui.page("Review", "Check each finding against the evidence, then record your decision")
ui.require_case(case)

by_case, by_file = st.columns([1.2, 2], gap="medium")
cases = {k.case_id: k for k in store.list_cases(c)}
st.session_state["review_case"] = case.case_id        # always show the active case; a choice made here becomes the active case everywhere
by_case.selectbox("Case number", list(cases), format_func=lambda i: f"#{i} · {cases[i].title}", key="review_case", on_change=ui.choose_case, args=("review_case",), help="Type a case number or a word of the title")

files = store.list_files(c, case.case_id)
if not files:
    C.empty_state("search_off", "Nothing to review", "Upload evidence to this case first.")
    st.stop()
res = {f.file_id: store.get_result(c, f.file_id) for f in files}
clash = crosscheck.conflicts(c, case.case_id)
order = sorted(files, key=lambda f: (not crosscheck.standing(clash.get(f.file_id)), -(res[f.file_id].score if res[f.file_id] else -1)))
ids = [f.file_id for f in order]
names = {f.file_id: (f"{f.original_name}  ·  {res[f.file_id].score:.0f}  {crosscheck.verdict(res[f.file_id].verdict, clash.get(f.file_id))}" if res[f.file_id] else f.original_name) for f in files}
cur = st.session_state.get("file_id")
fid = by_file.selectbox(f"File ({len(ids)} in this case)", ids, index=ids.index(cur) if cur in ids else 0, format_func=names.get)
if fid != cur:
    st.session_state.pop("finding_id", None)
st.session_state["file_id"] = fid
f, r = store.get_file(c, fid), res[fid]
findings = store.list_findings(c, fid)
reviews = store.list_reviews_for_file(c, fid)
latest = {rv.finding_id: rv for rv in reviews}
actionable = [x for x in findings if x.score > 0]
sel_id = st.session_state.get("finding_id")
if sel_id not in {x.finding_id for x in findings}:
    sel_id = None

if r:
    st.markdown(C.status_bar(crosscheck.verdict(r.verdict, clash.get(fid)), r.score, f.original_name), unsafe_allow_html=True)
left, right = st.columns([3, 2.3], gap="large")

# ---------------------------------------------------------------- left: viewer
with left:
    with st.container(key="viewer"):
        C.section("Visual evidence comparison")
        with C.card():
            pages = max(f.pages, 1)
            if st.session_state.get("page", 1) > pages:
                st.session_state["page"] = 1
            k1, k2, k4 = st.columns([.8, 3.6, 1.7], vertical_alignment="bottom")
            page = k1.number_input("Page", 1, pages, key="page", disabled=pages == 1)
            mode = k2.segmented_control("View", ["Original", "Heatmap", "Side by side"], default="Side by side", key="view_mode") or "Original"
            boxes = k4.toggle("Show boxes", value=True)
            heat = None
            if mode != "Original":
                av = render.available_heatmaps(f, int(page))
                if av:
                    heat = st.segmented_control("Heatmap method", av, default=av[0], format_func=lambda m: render.HEATMAP_METHODS[m], key=f"heat_{fid}") or av[0]
                else:
                    st.caption("No heatmap for this page (PDF text edits leave no pixel trace).")
            try:
                shown = findings if boxes else [x for x in findings if x.finding_id == sel_id]
                if mode == "Side by side" and heat:
                    for col, label, method in zip(st.columns(2), ("Original evidence", "Tampering heatmap"), (None, heat)):
                        col.markdown(f'<div class="sp-cmp">{label}</div>', unsafe_allow_html=True)
                        col.image(render.render(f, int(page), method, shown, sel_id), width="stretch")
                else:
                    st.image(render.render(f, int(page), heat, shown, sel_id), width="stretch")
            except Exception:  # noqa: BLE001
                C.empty_state("broken_image", "Could not draw this page", "The working copy may be missing or unreadable.")
            st.markdown(f'<div class="sp-caption">{f.original_name} · page {int(page)} of {pages}'
                        + (f' · {render.HEATMAP_METHODS[heat]} (brighter = more unusual)' if heat else "")
                        + (" · selected finding outlined in orange" if sel_id else "") + "</div>", unsafe_allow_html=True)

# ---------------------------------------------------------------- right: verdict, findings, integrity
with right:
    if clash.get(fid):
        C.section("Contradictions", "decide on each one")
        with C.card():
            live = crosscheck.standing(clash[fid])
            st.markdown(C.verdict_badge(crosscheck.CONTRADICTED) if live else '<span class="sp-badge none"><i></i>Contradiction explained</span>', unsafe_allow_html=True)
            st.markdown('<div style="font-weight:700;font-size:16px;margin-top:2px">' + ("Other evidence says something different" if live else "You marked this as explained") + "</div>", unsafe_allow_html=True)
            for k, x in enumerate(clash[fid]):
                st.markdown(f'<div style="border-top:1px solid var(--line);padding-top:10px"><b>{escape(x["title"])}</b><div class="sp-caption" style="margin-top:3px">{escape(x["detail"])}</div>'
                            + (f'<div style="margin-top:6px">{C.status_dot(("Confirmed" if x["decision"] == "accept" else "Explained") + " by " + x["officer"], "var(--bad)" if x["decision"] == "accept" else "var(--ink-500)")}</div>' if x["decision"] else "") + "</div>",
                            unsafe_allow_html=True)
                y, n = st.columns(2)
                if auth.can("decide") and x["decision"] != "accept" and y.button("Confirm", key=f"cx_y{fid}_{k}", width="stretch"):
                    crosscheck.decide(c, case.case_id, fid, x["title"], "accept", officer)
                    st.rerun()
                if auth.can("decide") and x["decision"] != "reject" and n.button("There is an explanation", key=f"cx_n{fid}_{k}", width="stretch", help="For example a part payment, or the statement of another account."):
                    crosscheck.decide(c, case.case_id, fid, x["title"], "reject", officer)
                    st.rerun()
    if r:
        acc = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "accept")
        rej = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "reject")
        cor = sum(1 for x in actionable if latest.get(x.finding_id) and latest[x.finding_id].decision == "correct")
        pend = len(actionable) - acc - rej - cor
        if not actionable:
            od, odc = "No findings to review", "var(--ink-300)"
        elif pend == len(actionable):
            od, odc = "Pending: nothing decided yet", "var(--accent)"
        elif not pend and acc:
            od, odc = f"You accepted {acc} finding(s)", "var(--ok)"
        elif not pend and not acc and not cor:
            od, odc = "You rejected every finding (false alarms)", "var(--ink-500)"
        else:
            od, odc = f"In progress: {acc} accepted, {rej} rejected, {cor} corrected, {pend} pending", "var(--warn)"
        C.section("Image checks")
        with C.card():
            st.markdown(f'<div class="sp-caption" style="text-transform:uppercase;letter-spacing:.08em;font-weight:650">{"Image checks only" if crosscheck.standing(clash.get(fid)) else "AI verdict"} · {C.DISCLAIMER}</div>'
                        f'<div class="sp-gauge" style="margin-top:8px">{C.gauge(r.score, r.verdict)}<div class="meta">'
                        f'<div>{C.verdict_badge(r.verdict)}</div><div class="sp-caption">Confidence <b style="color:var(--ink-800)">{r.confidence}</b> · based on how well the modules agree</div>'
                        f'<div>{C.module_chips(r.module_scores)}<span class="sp-caption" style="margin-left:4px">'
                        + " · ".join(f"{m} {s:.2f}" for m, s in sorted(r.module_scores.items())) + '</span></div></div></div>'
                        f'<div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line)"><span class="sp-caption" style="text-transform:uppercase;letter-spacing:.08em;font-weight:650">Officer decision</span><br>'
                        f'{C.status_dot(od, odc)}</div>', unsafe_allow_html=True)

    C.section("Extracted information")
    with C.card():
        seen: dict[str, list[str]] = {}
        for e in store.list_entities(c, fid):
            v = f"₹{float(e['value']):,.0f}" if e["kind"] == "amount" and e["value"].replace(".", "", 1).isdigit() else e["value"]
            if v not in seen.setdefault(e["kind"], []):
                seen[e["kind"]].append(v)
        label = {"upi": "UPI ID", "txn": "UTR / reference", "amount": "Amount", "date": "Date", "phone": "Phone", "account": "Account"}
        st.markdown(C.info_table([("Document type", f"{f.mime} · {f.pages} page{'s' if f.pages != 1 else ''}"), ("Received", C.fmt_dt(f.ingested_at))]
                                 + [(label.get(k.lower(), k.replace("_", " ").capitalize()), ", ".join(v[:4])) for k, v in seen.items()]
                                 + [("SHA-256", f.sha256)]), unsafe_allow_html=True)

    C.section("Findings", f"{len(actionable)} to review" if actionable else "")
    if not findings:
        st.success("No findings were raised for this file.", icon=":material/check_circle:")
    for m in "ABCD":
        group = [x for x in findings if x.module == m]
        if not group:
            continue
        name, desc = C.MODULES[m]
        st.markdown(f'<div class="sp-modhead">{C.module_chip(m, max(x.score for x in group))}{name} <small>{desc}</small></div>', unsafe_allow_html=True)
        notes = [x for x in group if x.score <= 0]
        for x in [x for x in group if x.score > 0]:
            with C.card():
                st.markdown(C.finding_row(x, latest.get(x.finding_id)), unsafe_allow_html=True)
                with st.expander("Details and decision", expanded=x.finding_id == sel_id):
                    st.markdown(x.reason)
                    meta = f"Page {x.page}" + (f" · box x={x.bbox[0]}, y={x.bbox[1]}, w={x.bbox[2]}, h={x.bbox[3]}" if x.bbox else " · no location")
                    st.caption(meta)
                    if x.bbox and st.button("Show on image", key=f"loc{x.finding_id}", icon=":material/my_location:"):
                        st.session_state["finding_id"] = x.finding_id
                        st.session_state["page"] = x.page
                        st.rerun()
                    if auth.can("decide"):
                        with st.form(f"rv{x.finding_id}", border=False, clear_on_submit=True):
                            dec = st.segmented_control("Your decision", ["accept", "reject", "correct"], default="accept", key=f"dec{x.finding_id}",
                                                       format_func={"accept": ":material/check: Accept", "reject": ":material/close: Reject",
                                                                    "correct": ":material/edit: Correct"}.get)
                            note = st.text_area("Note", key=f"note{x.finding_id}", placeholder="Why? (required for Correct)", height=70)
                            if st.form_submit_button("Save decision", type="primary", icon=":material/save:"):
                                if not officer:
                                    st.error("Enter your name in the sidebar first.")
                                elif not dec:
                                    st.error("Choose Accept, Reject or Correct.")
                                elif dec == "correct" and not note.strip():
                                    st.error("Add a note describing the correction.")
                                else:
                                    store.add_review(c, Review(x.finding_id, officer, dec, note.strip()))
                                    store.log_custody(c, fid, "review", officer, json.dumps({"finding_id": x.finding_id, "decision": dec, "note": note.strip()}))
                                    st.session_state["finding_id"] = x.finding_id
                                    st.rerun()
                    else:
                        st.caption("Read-only account: decisions can be recorded by an officer or supervisor.")
                    hist = [rv for rv in reviews if rv.finding_id == x.finding_id]
                    for rv in hist:
                        txt, col, bg = C.DECISION_STYLE[rv.decision]
                        st.markdown(f'<div class="sp-caption"><span class="sp-decided" style="color:{col};background:{bg}">{txt}</span> {rv.officer} · {C.fmt_dt(rv.timestamp)}'
                                    + (f' — {rv.note}' if rv.note else "") + "</div>", unsafe_allow_html=True)
        if notes:
            with st.expander(f"{len(notes)} note(s) from {name}"):
                for x in notes:
                    st.markdown(C.finding_row(x), unsafe_allow_html=True)

    C.section("Evidence assistant", "answers from this file's results only")
    with C.card():
        key = f"ask_{fid}"
        cols = st.columns(2)
        for i, t in enumerate(assistant.QUESTIONS):
            if cols[i % 2].button(t, key=f"q{fid}_{i}", width="stretch"):
                st.session_state[key] = t
        with st.form(f"askf{fid}", border=False, clear_on_submit=True):
            a, b = st.columns([4, 1.2], vertical_alignment="bottom")
            own = a.text_input("Your question", placeholder="Does it match the bank record?", key=f"askt{fid}")
            if b.form_submit_button("Ask", width="stretch") and own.strip():
                st.session_state[key] = own.strip()
        if st.session_state.get(key):
            st.markdown(f'<div class="sp-q">{escape(st.session_state[key])}</div><div class="sp-a">{escape(assistant.answer(c, fid, st.session_state[key]))}</div>', unsafe_allow_html=True)
        st.markdown('<div class="sp-caption">Rule-based: it repeats what the checks found and never guesses.</div>', unsafe_allow_html=True)

    C.section("Evidence integrity")
    with C.card():
        st.markdown(C.hash_pill(f.sha256, short=False), unsafe_allow_html=True)
        st.caption("Recorded when the file was ingested. Analysis only ever reads the working copy.")
        if st.button("Verify hash now", icon=":material/fingerprint:"):
            if intake.verify_hash(fid, conn=c):
                st.success("Hash matches the value recorded at ingest.", icon=":material/verified:")
            else:
                st.error("HASH MISMATCH: the working copy differs from what was ingested.", icon=":material/gpp_bad:")

C.section("Chain of custody", "every ingest, analysis, review and export")
with C.card():
    if st.button("Verify custody log", key=f"seal{fid}", icon=":material/link:", help="Every entry is sealed with the one before it, so editing an old entry breaks the chain."):
        v = store.verify_custody(c, fid)
        old = f" {v['older']} older entries were written before sealing was added." if v["older"] else ""
        if not v["ok"]:
            st.error(f"The log was changed: entry {v['broken_at']} does not fit the chain.", icon=":material/gpp_bad:")
        elif v["sealed"]:
            st.success(f"Log intact: {v['sealed']} linked entries, none edited.{old}", icon=":material/verified:")
        else:
            st.info("No sealed entries yet. New actions on this file are sealed." + old, icon=":material/info:")
    st.markdown(C.custody_timeline(store.get_custody_log(c, fid)), unsafe_allow_html=True)
