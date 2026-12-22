"""Module D: OCR, entity extraction, rule checks, cross-file linking.

Text comes from the PDF text layer (PyMuPDF, with word boxes) when there is one, else from Tesseract (eng+hin) on
the page image. Boxes are always in page-image pixels (PDF pages at intake's 200 dpi), so findings line up with
the images the officer sees.

Rules produce Findings(module="D") with the bbox of the offending text; their score is the severity weight
(high .8, medium .5, low .2, info 0). Low-confidence OCR is reported as "uncertain" (info, score 0), never as fraud.
Module score = noisy-OR of rule scores. link_entities(case_id) links identical UPI IDs / phones / accounts / UTRs
across different files (link records, not findings).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

import cv2
import numpy as np
import pymupdf

from core import intake
from core.config import find_binary, load_config, resolve
from core.meta import noisy_or
from core.models import Finding, ModuleResult
from db import store

log = logging.getLogger(__name__)

SEVERITY = {"high": 0.8, "medium": 0.5, "low": 0.2, "info": 0.0}
LOW_CONF = 50
UPSCALE_BELOW = 1000          # screenshots narrower than this are upscaled 2x before OCR
SCAM_PHRASES = ["lottery", "you have won", "kyc update", "update your kyc", "account will be blocked",
                "account will be suspended", "share otp", "share the otp", "processing fee", "refund fee",
                "click the link", "anydesk", "teamviewer", "customs duty", "digital arrest", "income tax refund",
                "electricity will be disconnected", "work from home job", "pay to receive", "scan to receive"]


@dataclass
class Word:
    text: str
    conf: float                      # 0-100 (100 for the PDF text layer)
    bbox: tuple[int, int, int, int]  # x, y, w, h in page-image pixels
    line: tuple                      # line id (block, paragraph, line)
    source: str = "ocr"


@dataclass
class Entity:
    kind: str                        # UPI / IFSC / phone / amount / date / txn / account (entities.kind)
    value: str                       # normalised value
    raw: str
    bbox: tuple[int, int, int, int]
    line_text: str = ""
    label: str = ""                  # amounts: the text right before the amount on its line, normalised
    labelled: bool = False           # txn: a UTR/RRN label is on the same line or the line above


# ---- text acquisition ----------------------------------------------------------------
def find_tesseract() -> Optional[str]:
    return find_binary("tesseract_cmd", ("tesseract",))


def ocr(img: np.ndarray, langs: Optional[str] = None) -> list[Word]:
    """Tesseract word boxes. Narrow screenshots are upscaled 2x first; boxes are mapped back to the input."""
    import pytesseract
    exe = find_tesseract()
    if not exe:
        raise RuntimeError("Tesseract not found (config paths.tesseract_cmd, PATH or the saved Windows PATH)")
    pytesseract.pytesseract.tesseract_cmd = exe
    langs = langs or load_config().get("ocr_languages", "eng+hin")
    scale = 2 if img.shape[1] < UPSCALE_BELOW else 1
    im = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1 else img
    d = pytesseract.image_to_data(cv2.cvtColor(im, cv2.COLOR_BGR2RGB), lang=langs, config="--psm 3",
                                  output_type=pytesseract.Output.DICT)
    out = []
    for i, t in enumerate(d["text"]):
        t = (t or "").strip()
        conf = float(d["conf"][i])
        if not t or conf < 0:
            continue
        x, y, w, h = (int(round(d[k][i] / scale)) for k in ("left", "top", "width", "height"))
        out.append(Word(t, conf, (x, y, w, h), (d["block_num"][i], d["par_num"][i], d["line_num"][i])))
    return out


def pdf_words(pdf_path, page_no: int, dpi: int = intake.PDF_DPI) -> list[Word]:
    """Words from the PDF text layer (page_no is 1-based), boxes scaled to the rendered page image."""
    k = dpi / 72.0
    with pymupdf.open(str(pdf_path)) as doc:
        page = doc[page_no - 1]
        return [Word(w[4], 100.0, (int(w[0] * k), int(w[1] * k), max(int((w[2] - w[0]) * k), 1), max(int((w[3] - w[1]) * k), 1)),
                     (w[5], 0, w[6]), "pdf") for w in page.get_text("words")]


# ---- lines -------------------------------------------------------------------------------
@dataclass
class Line:
    text: str
    spans: list[tuple[int, int, Word]]
    bbox: tuple[int, int, int, int]


def _union(bs):
    x0 = min(b[0] for b in bs); y0 = min(b[1] for b in bs)
    x1 = max(b[0] + b[2] for b in bs); y1 = max(b[1] + b[3] for b in bs)
    return (x0, y0, x1 - x0, y1 - y0)


def to_lines(words: list[Word]) -> list[Line]:
    groups: dict = {}
    for w in words:
        groups.setdefault(w.line, []).append(w)
    lines = []
    for ws in groups.values():
        ws.sort(key=lambda w: w.bbox[0])
        text, spans = "", []
        for w in ws:
            if text:
                text += " "
            spans.append((len(text), len(text) + len(w.text), w))
            text += w.text
        lines.append(Line(text, spans, _union([w.bbox for w in ws])))
    lines.sort(key=lambda l: (l.bbox[1], l.bbox[0]))
    return lines


def _span_bbox(line: Line, a: int, b: int):
    ws = [w.bbox for s, e, w in line.spans if s < b and e > a]
    return _union(ws) if ws else line.bbox


# ---- entities ------------------------------------------------------------------------------
# Tesseract misreads the rupee sign as "=" (native size) or "~" / "%" (after 2x upscaling): accept all of them.
_AMOUNT = re.compile(r"(?:₹|(?<![\w=~%])[=~%]|\bRs\.?|\bINR)\s?(\d{1,3}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(\.\d{1,2})?(?!\d)", re.I)
_DATE_NUM = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-](\d{4}|\d{2})(?!\d)")
_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_DATE_TXT = re.compile(r"(?<!\d)(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?,?\s+(\d{4})", re.I)
_UPI = re.compile(r"(?<![\w.@])([A-Za-z0-9][\w.\-]{1,60})@([A-Za-z][A-Za-z]{1,20})(?![\w.@])")
_IFSC_ANY = re.compile(r"\b[A-Z0-9]{4}[A-Z0-9]{7}\b")
_IFSC_OK = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
_PHONE = re.compile(r"(?<![\d+])(?:\+91[\s-]?|0)?([6-9]\d{9})(?!\d)")
_UTR = re.compile(r"(?<!\d)(\d{12})(?!\d)")
_ACCOUNT = re.compile(r"(?<![\w])((?:[Xx*]{2,}\d{3,6})|\d{9,18})(?!\d)")
_UTR_LABEL = re.compile(r"\b(UTR|RRN|UPI\s*Ref|Transaction\s*ID|Txn\s*ID)\b", re.I)
_IFSC_LABEL = re.compile(r"\bIFSC\b", re.I)


def _norm_amount(digits: str, dec: Optional[str]) -> str:
    v = float(digits.replace(",", "") + (dec or ""))
    return f"{v:.2f}"


def _parse_date(d, m, y) -> Optional[date]:
    y = int(y)
    y = y + 2000 if y < 100 else y
    try:
        return date(y, int(m), int(d))
    except ValueError:
        return None


def extract_entities(lines: list[Line]) -> tuple[list[Entity], list[tuple]]:
    """Entities with bboxes, plus (kind, raw, bbox, line_text, problem) for malformed candidates the rules use."""
    ents, bad = [], []
    for i, ln in enumerate(lines):
        t = ln.text
        for m in _AMOUNT.finditer(t):
            label = re.sub(r"[^a-z]+", " ", t[:m.start()].lower()).strip()
            ents.append(Entity("amount", _norm_amount(m.group(1), m.group(2)), m.group(0), _span_bbox(ln, *m.span()), t, label=label))
        for m in _DATE_NUM.finditer(t):
            d = _parse_date(*m.groups())
            if d:
                ents.append(Entity("date", d.isoformat(), m.group(0), _span_bbox(ln, *m.span()), t))
            elif _parse_date(m.group(2), m.group(1), m.group(3)):
                # valid only as month/day (e.g. 6/20/2007 in US format): ambiguous, not impossible
                bad.append(("date_ambiguous", m.group(0), _span_bbox(ln, *m.span()), t, "valid only as month/day"))
            elif 1 <= int(m.group(1)) <= 99:
                bad.append(("date", m.group(0), _span_bbox(ln, *m.span()), t, "impossible calendar date"))
        for m in _DATE_TXT.finditer(t):
            d = _parse_date(m.group(1), _MONTHS[m.group(2)[:3].lower()], m.group(3))
            if d:
                ents.append(Entity("date", d.isoformat(), m.group(0), _span_bbox(ln, *m.span()), t))
            else:
                bad.append(("date", m.group(0), _span_bbox(ln, *m.span()), t, "impossible calendar date"))
        for m in _UPI.finditer(t):
            ents.append(Entity("UPI", m.group(0).lower(), m.group(0), _span_bbox(ln, *m.span()), t))
        upi_spans = [m.span() for m in _UPI.finditer(t)]
        for m in _PHONE.finditer(t):
            if not any(a <= m.start() < b for a, b in upi_spans):
                ents.append(Entity("phone", m.group(1), m.group(0), _span_bbox(ln, *m.span()), t))
        # UTR / RRN: 12 digits; label lines (or the line right below a label) with other digit counts are malformed
        labelled = bool(_UTR_LABEL.search(t)) or (i > 0 and _UTR_LABEL.search(lines[i - 1].text) and not re.search(r"\d", lines[i - 1].text))
        for m in _UTR.finditer(t):
            ents.append(Entity("txn", m.group(1), m.group(0), _span_bbox(ln, *m.span()), t, labelled=labelled))
        if labelled:
            joined = re.sub(r"(?<=\d)[ \-](?=\d)", "", t)
            for m in re.finditer(r"(?<![\w])([0-9OIl|]{6,20}|\d[\dA-Za-z]{5,19})(?![\w])", joined):
                tok = m.group(1)
                if not (tok.isdigit() and len(tok) == 12) and sum(c.isdigit() for c in tok) >= 6:
                    bad.append(("txn", tok, ln.bbox, t, f"{len(tok)} characters, expected 12 digits"))
        for m in _ACCOUNT.finditer(t):
            v = m.group(1)
            if len(v) in (10, 12) and v.isdigit():
                continue  # phone numbers and UTRs are handled above
            if not v.isdigit() or "a/c" in t.lower() or "account" in t.lower():
                ents.append(Entity("account", v.upper(), v, _span_bbox(ln, *m.span()), t))
        for m in _IFSC_ANY.finditer(t):
            v = m.group(0)
            if _IFSC_OK.match(v):
                ents.append(Entity("IFSC", v, v, _span_bbox(ln, *m.span()), t))
        if _IFSC_LABEL.search(t):
            after = t[_IFSC_LABEL.search(t).end():]
            m = re.search(r"[A-Za-z0-9]{8,14}", after)
            if m and not _IFSC_OK.match(m.group(0)):
                a = _IFSC_LABEL.search(t).end() + m.start()
                bad.append(("IFSC", m.group(0), _span_bbox(ln, a, a + len(m.group(0))), t, "not 4 letters + 0 + 6 characters"))
    return ents, bad


# ---- amount in words ------------------------------------------------------------------------
_W = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
                                  "fifteen sixteen seventeen eighteen nineteen".split())}
_W.update({w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"})
_SCALE = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "crore": 10 ** 7, "crores": 10 ** 7}


def words_to_number(s: str) -> Optional[int]:
    toks = [t for t in re.split(r"[\s\-,]+", s.lower()) if t and t != "and"]
    if not toks or not all(t in _W or t in _SCALE for t in toks):
        return None
    total, cur = 0, 0
    for t in toks:
        if t in _W:
            cur += _W[t]
        elif t == "hundred":
            cur = max(cur, 1) * 100
        else:
            total += max(cur, 1) * _SCALE[t]
            cur = 0
    return total + cur


SAME_LABEL_AMOUNT_LABELS = {"total", "grand total", "total amount", "amount", "amt", "net amount",
                            "amount due", "amount payable"}
_WORDS_AMT = re.compile(r"(?:rupees\s+)?((?:[A-Za-z]+[\s\-]+)*?[A-Za-z]+)\s+(?:rupees\s+)?only\b", re.I)


# ---- rules -----------------------------------------------------------------------------------
def _f(level, typ, reason, bbox, ref):
    return (SEVERITY[level], f"[{level.upper()}] {reason}", typ, bbox, ref)


def rules(words: list[Word], today: Optional[date] = None) -> tuple[list[tuple], list[Entity]]:
    """Return (findings as (score, reason, type, bbox, evidence_ref), entities) for one page."""
    today = today or date.today()
    lines = to_lines(words)
    ents, bad = extract_entities(lines)
    out = []
    for kind, raw, bbox, lt, why in bad:
        if kind == "IFSC":
            out.append(_f("high", "invalid_ifsc", f"IFSC '{raw}' is not a valid format ({why}).", bbox, "IFSC"))
        elif kind == "txn":
            out.append(_f("medium", "malformed_utr", f"UTR/transaction reference '{raw}' is malformed ({why}).", bbox, "UTR"))
        elif kind == "date":
            out.append(_f("medium", "impossible_date", f"'{raw}' is not a real calendar date.", bbox, "date"))
        elif kind == "date_ambiguous":
            out.append(_f("info", "ambiguous_date_format",
                          f"'{raw}' is ambiguous: it is a real date only if read as month/day, so the day and month order is unclear.",
                          bbox, "date"))
    for e in ents:
        if e.kind == "date" and date.fromisoformat(e.value) > today:
            out.append(_f("medium", "future_date", f"Date '{e.raw}' is after today ({today:%d %b %Y}).", e.bbox, "date"))
    amounts = [e for e in ents if e.kind == "amount"]
    for ln in lines:
        for m in _WORDS_AMT.finditer(ln.text):
            n = words_to_number(m.group(1))
            if n is None or n == 0:
                continue
            if amounts and not any(abs(float(a.value) - n) < 0.5 for a in amounts):
                shown = ", ".join(sorted({a.raw for a in amounts}))
                out.append(_f("high", "amount_words_mismatch",
                              f"Amount in words '{m.group(0)}' = {n:,} does not match the amount in digits ({shown}).",
                              _union([_span_bbox(ln, *m.span())] + [a.bbox for a in amounts]), "amount"))
    # Same label, different value (e.g. two "Total" lines). Line items, subtotal, tax, cash and change never qualify.
    by_label: dict[str, dict[str, Entity]] = {}
    for a in amounts:
        if a.label in SAME_LABEL_AMOUNT_LABELS:
            by_label.setdefault(a.label, {}).setdefault(a.value, a)
    for label, vals in by_label.items():
        if len(vals) > 1:
            shown = ", ".join(a.raw for a in vals.values())
            out.append(_f("medium", "conflicting_values",
                          f"The document shows two different '{label}' amounts ({shown}).",
                          _union([a.bbox for a in vals.values()]), "amount"))
    # UTR/RRN: only numbers that carry a UTR/RRN label count.
    utrs: dict[str, Entity] = {}
    for e in ents:
        if e.kind == "txn" and e.labelled:
            utrs.setdefault(e.value, e)
    if len(utrs) > 1:
        out.append(_f("medium", "conflicting_values",
                      f"The document shows {len(utrs)} different UTR/RRN numbers ({', '.join(sorted(utrs))}).",
                      _union([e.bbox for e in utrs.values()]), "UTR"))
    for ln in lines:
        low = ln.text.lower()
        for p in SCAM_PHRASES:
            if p in low:
                out.append(_f("low", "scam_phrase", f"Known scam phrase '{p}' in: \"{ln.text}\".", ln.bbox, "text"))
    for ln in lines:  # uncertain OCR: one info finding per line region, never a fraud flag
        weak = [w for _, _, w in ln.spans if w.conf < LOW_CONF]
        if weak:
            out.append((0.0, f"[INFO] Uncertain OCR ({len(weak)} word(s) below {LOW_CONF}% confidence) in this region; "
                             f"check it by eye: \"{' '.join(w.text for w in weak)}\".", "uncertain_ocr", _union([w.bbox for w in weak]), "ocr"))
    return out, ents


# ---- file-level ------------------------------------------------------------------------------
def page_words(f, page_no: int, page_img_path) -> list[Word]:
    if f.mime == "application/pdf":
        ws = pdf_words(intake.file_path(f), page_no)
        if ws:
            return ws
    from core.tamper import load_bgr
    return ocr(load_bgr(page_img_path))


def analyse(file_id: int, conn=None, actor: str = "system", today: Optional[date] = None) -> ModuleResult:
    from core import timeline   # imported here because timeline uses this module
    own = conn is None
    if own:
        conn = store.connect(resolve(load_config()["paths"]["db"]))
    try:
        f = intake.get_file_row(conn, file_id)
        store.clear_findings(conn, file_id, "D")
        store.clear_entities(conn, file_id)
        store.clear_events(conn, file_id)
        findings, n_ent, sources = [], 0, set()
        for page_no, img_path in enumerate(intake.page_images(f), start=1):
            try:
                words = page_words(f, page_no, img_path)
            except RuntimeError as e:
                log.warning("%s", e)
                fd = Finding(file_id, "D", "ocr_unavailable", 0.0, f"[INFO] {e}: text checks skipped.", page_no, None, "ocr")
                fd.finding_id = store.add_finding(conn, fd)
                findings.append(fd)
                continue
            sources |= {w.source for w in words}
            found, ents = rules(words, today)
            timeline.record_page(conn, file_id, page_no, words)
            store.save_page_text(conn, file_id, page_no, "\n".join(l.text for l in to_lines(words)))
            for e in ents:
                store.add_entity(conn, file_id, e.kind, e.value, page=page_no, bbox=e.bbox)
                n_ent += 1
            for score, reason, typ, bbox, ref in found:
                fd = Finding(file_id, "D", typ, score, reason, page_no, tuple(int(v) for v in bbox) if bbox else None, ref)
                fd.finding_id = store.add_finding(conn, fd)
                findings.append(fd)
        score = noisy_or(x.score for x in findings)
        store.log_custody(conn, file_id, "analyse", actor, json.dumps(
            {"module": "D", "score": round(score, 4), "findings": [x.type for x in findings], "entities": n_ent,
             "text_source": sorted(sources)}))
        return ModuleResult("D", float(score), findings)
    finally:
        if own:
            conn.close()


def link_entities(case_id: int, conn=None) -> list[dict]:
    """Identical UPI IDs, phone numbers, accounts and UTRs that appear in more than one file of the case."""
    own = conn is None
    if own:
        conn = store.connect(resolve(load_config()["paths"]["db"]))
    try:
        return [l for l in store.entity_links(conn, case_id) if l["kind"] in ("UPI", "phone", "account", "txn")]
    finally:
        if own:
            conn.close()
