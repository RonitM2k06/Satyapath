"""Any document held up to the camera: read its text, pick out the details that matter, and check them against the case.

A photo of a page or a screen has lost the traces that editing leaves in a file, so nothing here says whether the document was edited.
What can be checked is what the document says: against itself, the file in the case that it is a copy of, the other files, the bank's records and other cases."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from types import SimpleNamespace
from typing import Optional

import cv2
import numpy as np

from core import leads, records, text as T
from db import store

LONG_SIDE = 2400                 # small print is enlarged to this before reading
MIN_WORDS = 6                    # fewer clear words than this: the photo is not usable
RULES = {"amount_words_mismatch", "future_date", "impossible_date", "conflicting_values", "invalid_ifsc"}
_PLAIN_AMOUNT = re.compile(r"(?<![\d,.])(\d{1,3}(?:,\d{2})*,\d{3})(\.\d{1,2})?(?![\d,])")      # 50,000 when the rupee sign was not read


def decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a readable picture")
    return img


def _enlarge(img):
    k = LONG_SIDE / max(img.shape[:2])
    return cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)


def _even(img):
    """Grey with even lighting: helps with shadows and screen glare."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(cv2.createCLAHE(2.0, (8, 8)).apply(g), cv2.COLOR_GRAY2BGR)


def rows(words) -> str:
    """The text row by row. In a form the label and its value stand far apart and are read as separate lines: they are joined as "label | value"."""
    out: list = []
    for ln in T.to_lines([w for w in words if re.search(r"\w", w.text)]):
        x, y, w, h = ln.bbox
        for r in out:
            if all(min(y + h, b.bbox[1] + b.bbox[3]) - max(y, b.bbox[1]) >= .55 * min(h, b.bbox[3]) and (x >= b.bbox[0] + b.bbox[2] or x + w <= b.bbox[0]) for b in r):
                r.append(ln)
                break
        else:
            out.append([ln])
    text = []
    for r in sorted(out, key=lambda r: min(b.bbox[1] for b in r)):
        ws = [w for ln in sorted(r, key=lambda b: b.bbox[0]) for _, _, w in ln.spans]
        h = float(np.median([w.bbox[3] for w in ws]))
        line = ws[0].text
        for a, b in zip(ws, ws[1:]):
            line += (" | " if b.bbox[0] - a.bbox[0] - a.bbox[2] > 2.2 * h else " ") + b.text
        text.append(line)
    return "\n".join(text)


def _clear(words) -> int:
    return sum(w.conf >= 60 and len(re.sub(r"\W", "", w.text)) >= 3 for w in words)


def _fields(words) -> dict:
    lines = T.to_lines(words)
    for ln in lines:                            # "neha. kulkarni@bank": a gap read inside the ID would silently cut it short
        ln.text = re.sub(r"(?<=\w\.) (?=[\w.\-]+@)", "", ln.text)
    ents, _ = T.extract_entities(lines)
    by = lambda k: list(dict.fromkeys(e.value for e in ents if e.kind == k))      # noqa: E731
    utr = [e.value for e in sorted((e for e in ents if e.kind == "txn"), key=lambda e: not e.labelled)]
    amounts = by("amount") or [T._norm_amount(m.group(1), m.group(2)) for ln in lines for m in _PLAIN_AMOUNT.finditer(ln.text)]
    return {"utr": list(dict.fromkeys(utr)), "amount": list(dict.fromkeys(amounts)), "day": by("date"), "upi": by("UPI"), "phone": by("phone")}


def read(img: np.ndarray, ocr=None) -> dict:
    """{'image' (turned the right way round), 'mirrored', 'usable', 'fields' {name: best value or None}, 'unsure' [names read two ways], 'signs' [text]}"""
    ocr = ocr or T.ocr
    big = _enlarge(img)
    words, mirrored = ocr(big), False
    if _clear(words) < 15:                      # some browsers save the mirror image that the preview shows
        other = ocr(cv2.flip(big, 1))
        if _clear(other) > 1.5 * max(_clear(words), 1):
            words, mirrored, big, img = other, True, cv2.flip(big, 1), cv2.flip(img, 1)
    first, second = words, ocr(_even(big))
    a, b = _fields(words), _fields(second)
    if _clear(second) > _clear(words):
        a, b, words = b, a, second
    fields = {k: (a[k] or b[k] or [None])[0] for k in a}
    unsure = [k for k in a if a[k] and b[k] and a[k][0] not in b[k]]
    signs = list(dict.fromkeys(re.sub(r"^\[\w+\] ", "", r[1]) for r in T.rules(words)[0] if r[2] in RULES and r[0] > 0))
    return {"image": img, "mirrored": mirrored, "usable": bool(fields["utr"]) or _clear(words) >= MIN_WORDS, "fields": fields, "unsure": unsure, "text": rows(words), "second": rows(second if words is not second else first), "signs": signs}


def clean(utr: str, amount: str, day: Optional[date], upi: str) -> tuple[dict, list[str]]:
    """The values after the officer has corrected them, and what is wrong with them."""
    out, bad = {"utr": re.sub(r"\D", "", utr or ""), "amount": None, "day": day.isoformat() if day else None, "upi": (upi or "").strip().lower()}, []
    if out["utr"] and len(out["utr"]) != 12:
        bad.append(f"A UTR has 12 digits. This one has {len(out['utr'])}.")
    t = re.sub(r"[₹,\s]|^rs\.?", "", (amount or "").strip(), flags=re.I)
    if t:
        try:
            out["amount"] = f"{float(t):.2f}"
        except ValueError:
            bad.append("The amount is not a number.")
    return out, bad


def compare(conn, case_id: int, v: dict) -> tuple[Optional[records.Match], list[str]]:
    """(the bank comparison or None without a UTR or bank records, bank references that differ from the UTR in one or two digits)"""
    if not v["utr"]:
        return None, []
    doc = SimpleNamespace(original_name="The document")
    tl = {"dated": [SimpleNamespace(file_id=0, day=v["day"])] if v["day"] else [], "files": {0: doc},
          "facts": {0: {"txn": [v["utr"]], "amount": [v["amount"]] if v["amount"] else []}}}
    m = next(iter(records.match_payments(conn, case_id, tl)), None)
    near = []
    if m and m.record is None:
        refs = {r["ref"] for r in store.list_records(conn, case_id) if r["kind"] == "bank" and r["ref"]}
        near = sorted(r for r in refs if len(r) == len(v["utr"]) and 0 < sum(a != b for a, b in zip(r, v["utr"])) <= 2)
    return m, near


def seen_in(conn, v: dict, phone: Optional[str] = None) -> list[tuple[str, str, list[str]]]:
    """[(what, value, titles of the cases that already have it)]"""
    out = []
    for c in store.list_cases(conn):
        have = leads.identifiers(conn, c.case_id)
        for kind, value in (("UPI", v["upi"]), ("phone", phone)):
            if value and (kind, value) in have:
                out.append((kind, value, f"#{c.case_id} {c.title}"))
    group: dict = {}
    for kind, value, title in out:
        group.setdefault((kind, value), []).append(title)
    return [(leads.KINDS[k], val, t) for (k, val), t in group.items()]


# ---- any document ------------------------------------------------------------------------------------------------
KINDS = [("e-Stamp paper", r"e-?stamp\b|non.judicial|stamp duty|unique doc|purchased by"),
         ("Police report (FIR)", r"first information report|\bf\.?i\.?r\.?\b|police station|प्रथम सूचना"),
         ("Payment receipt", r"payment successful|transaction successful|upi ref|\butr\b|\brrn\b|paid to|money sent"),
         ("Bank document", r"credit advice|statement of account|account statement|\bifsc\b|debit advice|passbook|cheque"),
         ("Medical or lab report", r"patient|diagnosis|pathology|specimen collected|\bhospital\b|post.?mortem|haemoglobin|hemoglobin|prescription"),
         ("Forensic report", r"forensic|exhibits?\b.*examin|examiner.?s? opinion|\bfsl\b"),
         ("Invoice or bill", r"\binvoice\b|\bgstin\b|bill no|tax invoice|subtotal|grand total"),
         ("Delivery document", r"delivery note|consignment|waybill|\bawb\b|courier"),
         ("Identity document", r"aadhaar|unique identification|permanent account number|income tax department|driving licen[cs]e|passport|election commission|मेरा आधार"),
         ("Agreement", r"\bagreement\b|hereinafter|\baffidavit\b|\bdeponent\b"),
         ("Certificate", r"certificate|certify that|certified that"),
         ("Complaint", r"complaint|complainant|शिकायत"),
         ("Notice or letter", r"\bnotice\b|\bsummons\b|subject\s*:|dear (sir|madam)|yours (faithfully|sincerely)")]
LABEL = {"txn": "UTR", "amount": "Amount", "date": "Date", "UPI": "UPI ID", "phone": "Phone number", "account": "Bank account", "IFSC": "IFSC code"}
_REF = re.compile(r"\b(F\.?I\.?R\.?|Case|Crime|Report|Invoice|Bill|Receipt|Policy|Certificate|Registration|Regn?|Roll|Order|Complaint|Acknowledge?ment|Reference|Ref|File|Serial|Licen[cs]e|Patient|UHID|Sample|Lab|Passport|Consignment|Tracking|Exhibit|Diary|GD)"
                  r"\.?\s*(?:No|Number|ID|#)?\b\s*[.:#\-]*\s*((?=[A-Z0-9/\-]*\d)[A-Z0-9][A-Z0-9/\-]{1,24})\b", re.I)
_PERSON = re.compile(r"\b(Name|Complainant|Accused|Victim|Patient(?: Name)?|Account holder|Received by|Issued to|Issued by|Customer|Father'?s? name|Investigating Officer|Witness|Deponent|Signed by|Seller|Buyer|Doctor)"
                     r"\s*[:\-]\s*((?:(?:Dr|Mr|Mrs|Ms|Shri|Smt)\.?\s+)?[A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,3})")
_EMAIL = re.compile(r"(?<![\w.])[\w.+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b")
_VEHICLE = re.compile(r"\b[A-Z]{2}[ \-]?\d{1,2}[ \-]?[A-Z]{1,3}[ \-]?\d{4}\b")
_IMEI = re.compile(r"(?<!\d)\d{15}(?!\d)")
_AADHAAR = re.compile(r"(?<!\d)([2-9]\d{3}) (\d{4}) (\d{4})(?! ?\d)")
_DOT_DATE = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?![\d.])")
_DASH_DATE = re.compile(r"(?<!\d)(\d{1,2})[- ]*-[- ]*(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[- ]*-[- ]*(\d{4})(?!\d)", re.I)
_RS_LABEL = re.compile(r"\((?:Rs\.?|INR|₹)\)\s*[:|]?\s*(\d[\d,]*(?:\.\d{1,2})?)(?!\d)", re.I)
_PAIR_LABEL = re.compile(r"[A-Z][A-Za-z.'/()\- ]{2,40}")
_EMPTY = {"", "na", "nil", "none", "notapplicable"}
ESTAMP = re.compile(r"\bIN-([A-Z]{2})(\d{14})([A-Z])\b")
STATES = {"AP": "andhra pradesh", "AR": "arunachal pradesh", "AS": "assam", "BR": "bihar", "CH": "chandigarh", "CG": "chhattisgarh", "DL": "delhi", "GJ": "gujarat", "HP": "himachal pradesh", "HR": "haryana", "JH": "jharkhand",
          "JK": "jammu", "KA": "karnataka", "LA": "ladakh", "MN": "manipur", "MZ": "mizoram", "OD": "odisha", "PB": "punjab", "PY": "puducherry", "RJ": "rajasthan", "TN": "tamil nadu", "TR": "tripura", "UK": "uttarakhand", "UP": "uttar pradesh"}
CONFIRM = {"e-Stamp paper": "Check the certificate number with the issuer: the Stock Holding e-Stamp website or its mobile app. The certificate shown there must have the same names, date and amount.",
           "Police report (FIR)": "Ask the police station named on it for the FIR of this number and date.", "Invoice or bill": "Look up the GSTIN on the GST portal and ask the seller for their copy of this invoice.",
           "Medical or lab report": "Ask the hospital or laboratory for its copy under this report or patient number.", "Forensic report": "Ask the laboratory for its copy under this report number.",
           "Bank document": "Ask the bank to confirm it, or import the bank's own statement on the Records page.", "Payment receipt": "Import the bank statement on the Records page, or ask the bank about this UTR.",
           "Identity document": "Ask the issuing authority through the official verification route.", "Certificate": "Ask the institution that issued it to confirm the certificate number and name.",
           "Agreement": "Ask the notary, the witnesses or the registrar's office for their record of it.", "Delivery document": "Ask the courier company about the consignment number.",
           "Complaint": "Ask the person who signed it, and the office that received it.", "Notice or letter": "Contact the office named on it, using contact details you find yourself, not the ones on the letter."}
_US_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)([a-z]*)\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)


@dataclass
class Value:
    kind: str                    # shown to the officer
    value: str                   # as shown (an Aadhaar number is masked)
    key: str                     # for matching: normalised amount/date, or letters and digits only
    here: list = field(default_factory=list)       # names of files in this case that also have it
    cases: list = field(default_factory=list)      # titles of other cases that also have it
    unsure: str = ""             # the other reading of the photo, when the two differ


def words_of(text: str) -> list:
    """The text as OCR words, so that a text corrected by the officer goes through the same rules."""
    out = []
    for i, ln in enumerate(text.splitlines()):
        ln = re.sub(r"(?<=\w\.) (?=[\w.\-]+@)", "", ln)                       # "neha. kulkarni41@bank"
        ln = re.sub(r"[=~%] ?(?=\d{1,2}(?![\d,.]))", "", ln)                     # a stray sign before a small number is not a rupee sign
        ln = _RS_LABEL.sub(lambda m: m.group(0).replace(m.group(1), "Rs " + m.group(1)), ln)          # Amount (Rs.) | 10
        ln = _DASH_DATE.sub(r"\1 \2 \3", ln)
        ln = _DOT_DATE.sub(r"\1/\2/\3", ln)
        ln = _US_DATE.sub(lambda m: f"{m.group(3)} {m.group(1)}{m.group(2)} {m.group(4)}", ln)
        ln = re.sub(r"(@[A-Za-z]{2,20})[.,;:](?=\s|$)", r"\1", ln)            # a full stop after a UPI ID
        out += [T.Word(w, 100.0, (j * 100, i * 30, 90, 20), (1, 1, i)) for j, w in enumerate(ln.split())]
    return out


def kind_of(text: str) -> str:
    low = text.lower()
    hits = [(len(re.findall(p, low)), -i, k) for i, (k, p) in enumerate(KINDS)]
    n, _, k = max(hits)
    return k if n else "Document"


def _key(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def _verhoeff(num: str) -> bool:
    d = [[(i + j) % 5 if i < 5 and j < 5 else 0 for j in range(10)] for i in range(10)]
    for i in range(10):
        for j in range(10):
            a, b = i % 5, j % 5
            d[i][j] = (a + b) % 5 if i < 5 and j < 5 else (a + b) % 5 + 5 if i < 5 else (a - b) % 5 + 5 if j < 5 else (a - b) % 5
    p = [list(range(10)), [1, 5, 7, 6, 2, 8, 3, 0, 9, 4]]
    for i in range(2, 8):
        p.append([p[i - 1][p[1][j]] for j in range(10)])
    c = 0
    for i, ch in enumerate(reversed(num)):
        c = d[c][p[i % 8][int(ch)]]
    return c == 0


def _luhn(num: str) -> bool:
    return sum(sum(divmod(int(ch) * (1 + i % 2), 10)) for i, ch in enumerate(reversed(num))) % 10 == 0


def _gstin_ok(g: str) -> bool:
    abc = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    t = sum(sum(divmod(abc.index(ch) * (1 + i % 2), 36)) for i, ch in enumerate(g[:14]))
    return abc[(36 - t % 36) % 36] == g[14]


def details(text: str) -> tuple[list[Value], list[str]]:
    """(the details worth checking, what is wrong inside the document itself)"""
    ws = words_of(text)
    found, ents = T.rules(ws)
    lines = [ln.text for ln in T.to_lines(ws)]
    signs = [re.sub(r"^\[\w+\] ", "", r[1]) for r in found if r[2] in RULES and r[0] > 0]
    out: dict = {}

    def add(kind, value, key=None):
        out.setdefault((kind, key or _key(value)), Value(kind, value, key or _key(value)))
    ids = kind_of(text) == "Identity document"
    for ln in lines:
        for m in _REF.finditer(ln):
            if not re.fullmatch(r"\d{12}|[\d/\-]*[/\-]\d{4}", m.group(2)) or re.match(r"f", m.group(1), re.I):
                add(f"{m.group(1).rstrip('.')} number", m.group(2))
        for m in _PERSON.finditer(ln):
            name = m.group(2).strip()
            if re.match(r"\s*:", ln[m.end():]):        # "Neha Kulkarni Mobile: 90..." the last word is the next label
                name = name.rpartition(" ")[0]
            if name:
                add(m.group(1).capitalize(), name)
        for m in _EMAIL.finditer(ln):
            add("Email", m.group(0).lower())
        for m in _GSTIN.finditer(ln):
            add("GSTIN", m.group(0))
            if not _gstin_ok(m.group(0)):
                signs.append(f"GSTIN {m.group(0)} fails its own check digit.")
        for m in _PAN.finditer(ln):
            add("PAN", m.group(0))
        for m in _VEHICLE.finditer(ln):
            add("Vehicle number", m.group(0))
        for m in _IMEI.finditer(ln):
            if re.search(r"imei", ln, re.I):
                add("IMEI", m.group(0))
                if not _luhn(m.group(0)):
                    signs.append(f"IMEI {m.group(0)} fails its own check digit.")
        for m in _AADHAAR.finditer(ln):
            num = "".join(m.groups())
            add("Aadhaar number", f"XXXX XXXX {num[-4:]}", num)
            if not _verhoeff(num):
                signs.append(f"The Aadhaar number ending {num[-4:]} fails its own check digit.")
    typed = {v.key for v in out.values()}
    for label, value in pairs(text):
        k = _key(value)
        if k not in _EMPTY and k not in typed and not any(len(t) > 5 and t in k and len(k) < len(t) + 4 for t in typed):
            add(label, value)
    emails = {v.key for v in out.values() if v.kind == "Email"}
    for e in ents:
        if e.kind == "txn" and (ids or any(e.value in v.key for v in out.values())):
            continue
        if e.kind == "UPI" and any(_key(e.value) in k for k in emails):
            continue
        shown = f"₹{float(e.value):,.2f}".removesuffix(".00") if e.kind == "amount" else f"{date.fromisoformat(e.value):%d %b %Y}" if e.kind == "date" else e.value
        add(LABEL.get(e.kind, e.kind), shown, e.value if e.kind in ("amount", "date") else None)
    known = {v.key for (k, _), v in out.items() if k in ("Phone number", "UPI ID", "UTR")}
    keep = [v for v in out.values() if v.kind in LABEL.values() or not (v.key in known or re.fullmatch(r"(?:Rs\.?|₹|INR)\s*[\d,]+(?:\.\d+)?", v.value))]
    return keep, list(dict.fromkeys(signs))


def pairs(text: str) -> list[tuple[str, str]]:
    """Every "label: value" or "label | value" of a form, whatever the label is."""
    out = []
    for ln in text.splitlines():
        parts = [p.strip(" :|") for p in ln.split("|")]
        i = 0
        while i < len(parts):
            label, colon, value = parts[i].partition(":")
            if not (colon and value.strip()) and i + 1 < len(parts) and ":" not in parts[i + 1]:
                label, value, i = parts[i], parts[i + 1], i + 1
            i += 1
            label, value = label.strip(), value.strip()
            if _PAIR_LABEL.fullmatch(label) and len(label.split()) <= 5 and 0 < len(value) <= 80 and re.search(r"\w", value) and not re.search(r"\((?:Rs|INR)", label) and "date" not in label.lower():
                out.append((label.rstrip("."), value))
    return out


def second_reading(values: list[Value], second: str) -> list[Value]:
    """Mark numbers that the second reading of the photo shows differently: one of the two is a reading mistake."""
    other = details(second)[0] if second else []
    for v in values:
        if v.kind in ("Date", "Amount") or not re.search(r"\d{4}", v.key) or any(o.key == v.key for o in other):
            continue
        near = [o for o in other if o.kind == v.kind and SequenceMatcher(None, o.key, v.key).ratio() >= .75]
        digits = lambda x: re.sub(r"\D", "", x)      # noqa: E731
        if near and "X" not in near[0].value[:4] and digits(near[0].value) != digits(v.value):
            v.unsure = near[0].value
    return values


def _name(s: str) -> str:
    """A name for comparison: S/O and spacing do not matter, and 5/0 read for S/O are put back."""
    s = re.sub(r"\b[S5]\s*/?\s*[O0]\b", " ", s.upper())
    return re.sub(r"[^A-Z]", "", s.replace("0", "O").replace("5", "S"))


def checks(text: str, values: list[Value], signs: list[str], today: Optional[date] = None) -> list[tuple[str, str]]:
    """[('ok' | 'bad' | 'warn', what was checked)] for the document on its own. Only checks that could really be made are listed."""
    today, out = today or date.today(), []
    low = text.lower()
    days = [v for v in values if v.kind == "Date"]
    out += [("bad", s) for s in signs]
    if days and not any("date" in s.lower() for s in signs):
        out.append(("ok", f"{'The date is' if len(days) == 1 else f'All {len(days)} dates are'} real and not in the future ({', '.join(v.value for v in days[:3])})."))
    said = [n for ln in text.splitlines() for m in T._WORDS_AMT.finditer(ln) if (n := T.words_to_number(m.group(1)))]
    if said and any(v.kind == "Amount" and abs(float(v.key) - said[0]) < .5 for v in values):
        out.append(("ok", f"The amount in words matches the amount in figures (₹{said[0]:,})."))
    for kind in ("GSTIN", "IMEI", "Aadhaar number"):
        if any(v.kind == kind for v in values) and not any(kind in s for s in signs):
            out.append(("ok", f"The {kind} passes its check digit."))
    if kind_of(text) == "e-Stamp paper":
        m = ESTAMP.search(text)
        if m:
            out.append(("ok", f"The certificate number {m.group(0)} has the right format."))
            state = STATES.get(m.group(1))
            named = next((n for n in STATES.values() if re.search(r"government of\s+(?:nct of\s+)?" + n, low)), None)
            if state and named:
                out.append(("ok", f"Its state code {m.group(1)} matches Government of {named.title()}.") if state == named else ("bad", f"Its state code {m.group(1)} does not match Government of {named.title()}."))
        elif re.search(r"\bIN-[A-Z]{2}", text):
            out.append(("warn", "The certificate number does not have the usual format (IN, state code, 14 digits, a letter). It may be misread."))
        form = {_key(k): v for k, v in pairs(text)}
        acc = re.search(r"\b([a-z]{2}\w*\d{4,})\b", form.get("accountreference", ""), re.I)
        ref = _key(form.get("uniquedocreference", ""))
        if acc and ref:
            out.append(("ok", f"The unique document reference contains the vendor's account code {acc.group(1).upper()}.") if _key(acc.group(1)) in ref
                       else ("warn", f"The unique document reference does not contain the vendor's account code {acc.group(1).upper()}. Check both by eye."))
        buyer = form.get("purchasedby")
        if buyer:
            parties = [form[k] for k in ("firstparty", "secondparty") if _key(form.get(k, "")) not in _EMPTY]
            if parties:
                ok = any(SequenceMatcher(None, _name(buyer), _name(p)).ratio() >= .9 for p in parties)
                out.append(("ok", "The buyer of the stamp is one of the parties.") if ok else ("warn", f"The stamp was bought by {buyer}, who is not one of the parties. Ask why."))
            m = re.search(r"\bI,?\s+((?:[A-Z][A-Za-z./]*\s+){1,8}?)(?:aged|son|daughter|wife|resident|do hereby|\d)", text)
            if m:
                ok = SequenceMatcher(None, _name(m.group(1)), _name(buyer)).ratio() >= .85
                out.append(("ok", f"The person making the statement ({m.group(1).strip()}) is the buyer of the stamp.") if ok
                           else ("bad", f"The statement is made by {m.group(1).strip()}, but the stamp was bought by {buyer}."))
    return out


def look_up(conn, case_id: int, values: list[Value]) -> list[Value]:
    """Fill in where else each value appears: other files and records of this case, and other cases. Amounts, dates and names only count inside this case."""
    for c in store.list_cases(conn):
        mine = c.case_id == case_id
        texts: dict = {}
        for r in store.list_page_text(conn, c.case_id):
            texts[r["original_name"]] = texts.get(r["original_name"], "") + _key(r["text"]) + "|"
        ents = {(e["kind"], e["value"], e["original_name"]) for e in store.list_entities_for_case(conn, c.case_id)} if mine else set()
        recs = store.list_records(conn, c.case_id)
        for v in values:
            if v.kind in ("Amount", "Date"):
                k = v.kind.lower()
                names = {n for kind, val, n in ents if kind == k and val == v.key} | \
                        ({r["source"] for r in recs if (r["day"] == v.key if k == "date" else r["amount"] is not None and f"{r['amount']:.2f}" == v.key)} if mine else set())
            elif len(v.key) < 5 or (not mine and not re.search(r"\d|@", v.key + v.value)):
                continue
            else:
                names = {n for n, t in texts.items() if v.key in t} | {r["source"] for r in recs if v.key in _key(" ".join(str(r[x] or "") for x in ("ref", "party", "other")))}
            if names and mine:
                v.here = sorted(names)
            elif names:
                v.cases.append(f"#{c.case_id} {c.title}")
    return values


def _tokens(line: str, digits: bool) -> list[str]:
    return [w.strip(".,:;()") for w in line.split() if "@" not in w and bool(re.search(r"\d", w)) == digits and len(w.strip(".,:;()")) >= (1 if digits else 4)]


def _num(w: str) -> str:
    return re.sub(r"\D", "", re.sub(r"\.00$", "", w))              # digits only: l/I and O/0 mix-ups in letters are reading slips


def closest_file(conn, case_id: int, text: str) -> Optional[tuple[str, float]]:
    """(name, share of its words that the scan also has) of the file in the case that this looks like a copy of."""
    mine = {_key(w) for w in text.split()}
    pages: dict = {}
    for r in store.list_page_text(conn, case_id):
        if not r["original_name"].startswith("scan_"):
            pages.setdefault(r["original_name"], []).append({k for k in (_key(w) for w in r["text"].split()) if len(k) >= 4})
    best = None
    for name, ps in pages.items():
        for p in ps:
            if len(p) >= 6 and (best is None or len(p & mine) / len(p) > best[1]):
                best = (name, len(p & mine) / len(p))
    return best if best and best[1] >= .55 else None


def differences(conn, case_id: int, name: str, text: str) -> list[tuple[str, str]]:
    """[(line in the scan, the same line in the file)] where a number or a word differs. Small OCR slips in words are ignored."""
    theirs = [ln.strip() for r in store.list_page_text(conn, case_id) if r["original_name"] == name for ln in r["text"].splitlines() if ln.strip()]
    theirs += [f"{a} | {b}" for x, y in zip(theirs, theirs[1:]) for a, b in ((x, y), (y, x)) if len(x) + len(y) < 120]      # a label and its value stored as two lines
    out = []
    mask = lambda s: re.sub(r"\d", "#", re.sub(r"\s+", " ", s.lower()))      # noqa: E731
    everything = {_num(w) for ln in theirs for w in _tokens(ln, True)}
    for a in (ln.strip() for ln in text.splitlines()):
        if len(_key(a)) < 4 or _key(a) in {_key(t) for t in theirs} or not theirs:
            continue
        r, b = max((SequenceMatcher(None, mask(a), mask(t)).ratio() + .01 * (a == t), t) for t in theirs)
        if r < .7 or _key(a) == _key(b):
            continue
        na, nb = [_num(w) for w in _tokens(a, True)], [_num(w) for w in _tokens(b, True)]
        number = nb and any(len(x) >= 2 and x not in everything for x in na)      # one digit alone is usually a misread letter
        wa, wb = [_key(w) for w in _tokens(a, False)], [_key(w) for w in _tokens(b, False)]
        word = len(wa) == len(wb) and any(SequenceMatcher(None, x, y).ratio() < .6 for x, y in zip(wa, wb))
        if number or word:
            out.append((a, b))
    return out


def payment_fields(text: str) -> dict:
    """Best UTR, amount, date and UPI ID of the text, for the comparison with the bank."""
    return {k: (v or [None])[0] for k, v in _fields(words_of(text)).items()}
