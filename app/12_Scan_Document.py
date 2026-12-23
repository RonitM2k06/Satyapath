"""Scan document: hold any document up to the camera, read it, and check what it says against itself, the case, the bank and other cases."""
import hashlib
import importlib
import json
import sys
import tempfile
from datetime import date, datetime
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import cv2
import streamlit as st

import auth
import components as C
import ui
from core import intake, pipeline, scan
from db import store

if not hasattr(scan, "checks"):      # the app was left running while the code was updated: load the new version
    scan = importlib.reload(scan)

TONE = {"differ": ("bad", "Contradicted by the bank"), "missing": ("bad", "Not in the bank records"), "unclear": ("warn", "Check by eye"), "agree": ("ok", "Matches the bank")}
SS = st.session_state


def result(tone: str, label: str, title: str, body: str = "") -> None:
    with C.card():
        st.markdown(f'<span class="sp-badge {tone}"><i></i>{label}</span><div style="font-weight:650;margin-top:8px">{title}</div>'
                    f'<div class="sp-caption">{body}</div>', unsafe_allow_html=True)


c, case, officer = ui.page("Scan document", "Hold any document up to the camera: FIR, report, invoice, letter, ID, receipt")
ui.require_case(case)
cid = case.case_id
if SS.get("scan_case") != cid:
    SS.update(scan_case=cid, scan_pages=[], scan_n=SS.get("scan_n", 0) + 1)
turn = SS["scan_n"]

left, right = st.columns([1.15, 1], gap="large")
with left:
    how = st.segmented_control("Picture from", ["Camera", "Photo files"], default="Camera", key="scan_how") or "Camera"
    if how == "Camera":
        one = st.camera_input("Fill the frame with the document, hold it flat and well lit, then press Take Photo", key=f"scan_cam_{turn}", resolution="1080p")
        shots = [one] if one else []
    else:
        shots = st.file_uploader("Photos of the document, one per page (JPG or PNG)", type=["jpg", "jpeg", "png"], accept_multiple_files=True, key=f"scan_up_{turn}")
    pages = [p for p in SS["scan_pages"] if "second" in p[1]]
    for s in shots:
        data = s.getvalue()
        sha = hashlib.sha256(data).hexdigest()
        cache = SS.setdefault("scan_cache", {})
        if "second" not in cache.get(sha, {}):
            try:
                with st.spinner("Reading the document…"):
                    cache[sha] = scan.read(scan.decode(data))
            except Exception as e:  # noqa: BLE001 - never show a traceback to the officer
                st.error(f"The photo could not be read ({type(e).__name__}). Take it again.", icon=":material/error:")
                continue
        if sha not in [p[0] for p in pages]:
            pages.append((sha, cache[sha]))
    if pages:
        a, b = st.columns(2)
        if a.button("Scan the next page", icon=":material/add_a_photo:", width="stretch", disabled=not shots, help="For long documents, or small print: scan it in parts."):
            SS.update(scan_pages=pages, scan_n=turn + 1)
            st.rerun()
        if b.button("New document", icon=":material/restart_alt:", width="stretch"):
            SS.update(scan_pages=[], scan_n=turn + 1, scan_cache={})
            st.rerun()
    st.markdown('<div class="sp-caption">Nothing is saved until you press Keep in the case.</div>', unsafe_allow_html=True)

if not pages:
    with right:
        C.empty_state("photo_camera", "Waiting for a photo", "The text is read on this computer. Names, numbers, dates and amounts are then checked against the case, the bank records and other cases.")
    st.stop()

k = hashlib.sha256("".join(p[0] for p in pages).encode()).hexdigest()[:12]
with left:
    with st.expander("Text that was read" + (f" ({len(pages)} pages)" if len(pages) > 1 else ""), expanded=False):
        text = st.text_area("Correct any misread text. The checks run again when you click outside the box.", "\n".join(p[1]["text"] for p in pages), height=320, key=f"scan_text_{k}")

kind = scan.kind_of(text)
values, signs = scan.details(text)
scan.look_up(c, cid, values)
scan.second_reading(values, "\n".join(p[1]["second"] for p in pages))
found = scan.checks(text, values, signs)
twin = scan.closest_file(c, cid, text)
diff = scan.differences(c, cid, twin[0], text) if twin else []
pay = scan.payment_fields(text)
payment = kind != "Identity document" and (pay["utr"] or kind == "Payment receipt")
bank = None

with right:
    C.section(kind, f"{len(values)} details found")
    if not all(p[1]["usable"] for p in pages):
        st.warning("The photo is not clear enough to read. Move closer, hold still and avoid glare, scan the page in parts, or use Photo files with a picture from a phone.", icon=":material/warning:")

    if payment:
        read = [p[1]["fields"] for p in pages]
        first = lambda name: pay[name] or next((r[name] for r in read if r[name]), None)      # noqa: E731
        a, b = st.columns(2)
        kk = f"{k}_{hashlib.md5(text.encode()).hexdigest()[:6]}"
        amt, dy = first("amount"), first("day")
        utr = a.text_input("UTR", first("utr") or "", key=f"scan_utr_{kk}")
        amount = b.text_input("Amount (₹)", f"{float(amt):.2f}" if amt else "", key=f"scan_amt_{kk}")
        day = a.date_input("Date", date.fromisoformat(dy) if dy else None, min_value=date(2000, 1, 1), max_value=date(2099, 12, 31), format="DD/MM/YYYY", key=f"scan_day_{kk}")
        upi = b.text_input("UPI ID", first("upi") or "", key=f"scan_upi_{kk}")
        v, wrong = scan.clean(utr, amount, day, upi)
        for w in wrong:
            st.warning(w, icon=":material/warning:")
        bank, near = scan.compare(c, cid, v) if not wrong else (None, [])
        if bank:
            result(*TONE[bank.status], escape(bank.title), escape(bank.detail))
            if near:
                st.warning(f"The bank has {' and '.join(near)}, which is almost the same number. Check the digits on the document: the photo may have been misread.", icon=":material/search:")
        elif not any(h["kind"] == "bank" for h in store.list_record_files(c, cid)):
            st.info("This case has no bank statement yet. Import one on the Records page to compare the payment.", icon=":material/table_view:")

    if diff:
        rows = "".join(f'<div style="margin-top:8px"><b>This scan:</b> {escape(x)}<br><b>File in the case:</b> {escape(y)}</div>' for x, y in diff[:8])
        result("bad", "Differs from the file in the case", f"Looks like {escape(twin[0])}, but {len(diff)} line{'s are' if len(diff) > 1 else ' is'} different", rows + '<div style="margin-top:8px">Check these by eye: a misread photo can also cause a difference.</div>')
    elif twin:
        result("ok", "Same as a file in the case", f"Reads the same as {escape(twin[0])}", f"{twin[1]:.0%} of the file's words were found in the photo and no number was read differently.")
    others = [v for v in values if v.cases]
    if others:
        result("warn", "Seen in other cases", f"{len(others)} detail{'s' if len(others) > 1 else ''} also appear{'' if len(others) > 1 else 's'} in another case",
               "".join(f"<div>• {escape(v.kind)} <b>{escape(v.value)}</b>: {escape(', '.join(v.cases))}</div>" for v in others))
    bad, warn, ok = ([t for s, t in found if s == x] for x in ("bad", "warn", "ok"))
    here = [v for v in values if any(n for n in v.here if twin is None or n != twin[0])]
    warn += [f"{v.kind} was read two ways: {v.value} and {v.unsure}. Compare it with the paper." for v in values if v.unsure]
    if here:
        ok.append(f"{len(here)} detail{'s' if len(here) > 1 else ''} also appear{'' if len(here) > 1 else 's'} in other files of this case. See the table below.")
    todo = [] if twin else ["No file in this case looks like the same document. Upload the original or the issuer's copy to compare them line by line."]
    if not here and not twin:
        todo.append("None of its details appear in the other files of this case.")
    mark = lambda sign, colour, rows: "".join(f'<div style="display:flex;gap:10px;margin-top:7px"><b style="color:{colour};min-width:12px">{sign}</b><span>{escape(t)}</span></div>' for t in rows)      # noqa: E731
    tone, label, title = (("bad", "Problem found", f"{len(bad)} check{'s' if len(bad) > 1 else ''} failed") if bad else ("warn", "Check by eye", f"{len(warn)} point{'s' if len(warn) > 1 else ''} to look at") if warn else
                          ("ok", "No problem found", f"{len(ok)} check{'s' if len(ok) != 1 else ''} passed") if ok else ("none", "Not enough to check", "No date, amount or number that can be checked was read"))
    result(tone, label, title, mark("✕", "#F87171", bad) + mark("!", "#FBBF24", warn) + mark("✓", "#4ADE80", ok) + mark("–", "#94A3B8", todo))
    with C.card():
        st.markdown(f'<div style="font-weight:650">To confirm it is genuine</div><div class="sp-caption">{escape(scan.CONFIRM.get(kind, "Ask whoever issued it for their own copy, and compare the two."))} '
                    'Compare the numbers with the paper first: one misread digit gives a wrong answer.</div>', unsafe_allow_html=True)

C.section("Details in the document", "and where else they appear in this case")
if values:
    st.dataframe([{"Detail": v.kind, "Value": v.value, "Also in this case": ", ".join(v.here) or "—", "Other cases": ", ".join(v.cases) or "—"} for v in values], hide_index=True, width="stretch")
else:
    st.markdown('<div class="sp-caption">No names, numbers, dates or amounts were recognised.</div>', unsafe_allow_html=True)

if auth.can("upload"):
    if SS.get("scan_kept") == (cid, k):
        st.success("The scan is in the case. Open it from Triage or Review.", icon=":material/check_circle:")
    elif st.button("Keep in the case", type="primary", icon=":material/create_new_folder:"):
        try:
            with st.spinner("Adding the scan to the case…"):
                tmp, stamp = Path(tempfile.mkdtemp(prefix="satyapath_scan_")), f"{datetime.now():%Y%m%d_%H%M%S}"
                for i, (sha, r) in enumerate(pages, 1):
                    path = tmp / (f"scan_{stamp}_page{i}.png" if len(pages) > 1 else f"scan_{stamp}.png")
                    path.write_bytes(cv2.imencode(".png", r["image"])[1].tobytes())
                    new = intake.ingest(cid, [path], officer, conn=c, skipped=[])
                    if not new:
                        raise intake.IngestError("the photo could not be stored")
                    fid = new[0].file_id
                    pipeline.analyse_file(fid, c, officer, modules=["D"])        # text only: a photo of a document cannot be checked for editing
                    store.log_custody(c, fid, "analyse", officer, json.dumps({"module": "document scan", "source": how.lower(), "photo_sha256": sha, "turned_from_mirror_image": r["mirrored"], "kind": kind, "page": i,
                                      "text_corrected_by_officer": text != "\n".join(p[1]["text"] for p in pages), "payment_confirmed_by_officer": v if payment else None, "bank": bank.status if bank else None,
                                      "compared_with": twin[0] if twin else None, "different_lines": len(diff), "checks": [f"{a}: {b}" for a, b in found if a != "ok"]}))
            SS["scan_kept"] = (cid, k)
            st.rerun()
        except Exception as e:  # noqa: BLE001
            st.error(f"The scan could not be added ({type(e).__name__}).", icon=":material/error:")

st.info("**This does not detect editing.** A photo of a page or screen loses the traces that editing leaves in a file. It checks what the document says. To look for editing, get the original file and use Upload.", icon=":material/info:")
