"""Bank statements and call records (CSV / Excel): read them, then compare them with the documents of the case.
Nothing is looked up online: the bank's and the telecom company's own files are the reference. It reports differences; it does not decide who is right."""
from __future__ import annotations

import hashlib
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from core import timeline as TL
from db import store

KINDS = {"bank": "Bank statement", "calls": "Call records"}
FIELDS = {"bank": [("date", "Date"), ("time", "Time"), ("ref", "UTR / reference"), ("amount", "Amount"), ("credit", "Credit (money in)"),
                   ("debit", "Debit (money out)"), ("party", "Name, UPI ID or narration")],
          "calls": [("date", "Date"), ("time", "Time"), ("party", "Caller"), ("other", "Called number"), ("seconds", "Duration"), ("detail", "Call type")]}
REQUIRED = {"bank": ["date", "ref"], "calls": ["date", "party", "other"]}
_HINTS = {
    "bank": {"date": r"\b(txn|tran\w*|value|posting)?\s*date\b|\bdate\b", "time": r"\btime\b", "ref": r"\butr\b|\brrn\b|\bref\w*\b|\btxn id\b|\btransaction id\b",
             "amount": r"\bamount\b|\bamt\b", "credit": r"\bcredit\b|\bdeposit\w*|\bcr\b", "debit": r"\bdebit\b|\bwithdraw\w*|\bdr\b",
             "party": r"\bnarration\b|\bparticulars?\b|\bdescription\b|\bremarks?\b|\bupi id\b|\bname\b|\bparty\b"},
    "calls": {"date": r"\bdate\b", "time": r"\btime\b", "party": r"\bcalling\b|\bcaller\b|\ba.?party\b|\bfrom\b|\bmsisdn\b", "other": r"\bcalled\b|\bb.?party\b|\bto\b|\bdial\w*",
              "seconds": r"\bdur\w*|\bseconds?\b", "detail": r"\btype\b|\bdirection\b"}}
NEAR_MIN = 30


class RecordError(Exception):
    """A message that can be shown to the officer."""


# ---- reading a table ---------------------------------------------------------------------------------------------------
def read_table(name: str, data: bytes):
    """The table as text cells. Banks put address lines above the table, so the header row is searched for."""
    import pandas as pd
    ext = Path(name).suffix.lower()
    try:
        if ext in (".xlsx", ".xlsm"):
            raw = pd.read_excel(io.BytesIO(data), header=None, dtype=str)
        elif ext in (".csv", ".txt"):
            import csv
            text = next(data.decode(e) for e in ("utf-8-sig", "cp1252", "latin-1") if _decodes(data, e))
            sample = [l for l in text.splitlines() if l.strip()]
            sep = max(",;\t|", key=lambda s: sum(l.count(s) for l in sample[:60]))
            rows = list(csv.reader(io.StringIO(text), delimiter=sep))
            w = max((len(r) for r in rows), default=0)
            raw = pd.DataFrame([r + [""] * (w - len(r)) for r in rows])
        else:
            raise RecordError("Use a CSV or Excel (.xlsx) file. For .xls, open it in Excel and save it as .xlsx.")
    except ImportError:
        raise RecordError("Excel files need the 'openpyxl' package. Save the file as CSV, or install it with: pip install openpyxl") from None
    except RecordError:
        raise
    except Exception as e:  # noqa: BLE001
        raise RecordError(f"This file could not be read as a table ({type(e).__name__}).") from e
    raw = raw.fillna("").map(lambda v: str(v).strip())
    if raw.empty:
        raise RecordError("The file has no rows.")
    words = "|".join(p for k in _HINTS.values() for p in k.values())
    score = [sum(bool(c) and len(c) < 40 and bool(re.search(words, _clean(c))) for c in raw.iloc[i]) for i in range(min(40, len(raw)))]
    h = max(range(len(score)), key=lambda i: score[i])
    if score[h] < 2:
        raise RecordError("No header row found. The table needs column names such as Date, UTR and Amount.")
    cols, seen = [], Counter()
    for i, c in enumerate(raw.iloc[h]):
        c = c or f"Column {i + 1}"
        seen[c] += 1
        cols.append(c if seen[c] == 1 else f"{c} ({seen[c]})")
    t = raw.iloc[h + 1:].reset_index(drop=True)
    t.columns = cols
    return t[(t != "").sum(axis=1) >= 2].reset_index(drop=True)


def _decodes(data, enc):
    try:
        data.decode(enc)
        return True
    except UnicodeDecodeError:
        return False


def _clean(c: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(c).lower()).strip()


def guess_kind(cols) -> str:
    n = {k: sum(any(re.search(p, _clean(c)) for c in cols) for f, p in _HINTS[k].items() if f not in ("date", "time")) for k in KINDS}
    return "calls" if n["calls"] > n["bank"] else "bank"


def guess_columns(cols, kind: str) -> dict:
    out, used = {}, set()
    for f, _ in FIELDS[kind]:
        for c in cols:
            if c not in used and re.search(_HINTS[kind][f], _clean(c)):
                if f == "ref" and re.search(r"\bdate\b", _clean(c)):
                    continue
                out[f] = c
                used.add(c)
                break
    return out


# ---- reading one row ---------------------------------------------------------------------------------------------------
_DMON = re.compile(r"(?<!\d)(\d{1,2})[-/ ]([A-Za-z]{3})[a-z]*[-/ ,]+(\d{4}|\d{2})(?!\d)")


def _day(s: str) -> Optional[str]:
    m = _DMON.search(s)
    if m and m.group(2).lower() in TL.T._MONTHS:
        d = TL.T._parse_date(m.group(1), TL.T._MONTHS[m.group(2).lower()], m.group(3))
        return d.isoformat() if d else None
    ds = TL._dates(s)
    return ds[0][2] if ds else None


def _time(s: str) -> Optional[str]:
    m = TL._CLOCK.search(s)
    return TL._clock(m) if m else None


def _amount(s: str) -> Optional[float]:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s)
    return float(m.group(0).replace(",", "")) if m else None


def phone(s: str) -> str:
    d = re.sub(r"\D", "", re.sub(r"\.0$", "", s))
    return d[-10:] if len(d) >= 10 else d


def _seconds(s: str) -> Optional[int]:
    p = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})", s)
    if p:
        return int(p.group(1) or 0) * 3600 + int(p.group(2)) * 60 + int(p.group(3))
    v = _amount(s)
    return int(v) if v is not None else None


def parse(table, kind: str, cols: dict) -> tuple[list[dict], list[str]]:
    """(rows, warnings). Rows without a date are left out and counted."""
    missing = [dict(FIELDS[kind])[f] for f in REQUIRED[kind] if not cols.get(f)]
    if kind == "bank" and not any(cols.get(f) for f in ("amount", "credit", "debit")):
        missing.append("Amount, Credit or Debit")
    if missing:
        raise RecordError("Choose the column for: " + ", ".join(missing) + ".")
    rows, no_date, rounded = [], 0, 0
    for n, (_, r) in enumerate(table.iterrows(), 1):
        g = {f: (r[c] if c else "") for f, c in ((f, cols.get(f)) for f, _ in FIELDS[kind])}
        day = _day(g["date"])
        if not day:
            no_date += 1
            continue
        x = dict(row_no=n, day=day, clock=_time(g["time"]) if g["time"] else _time(re.sub(r"^\S*\d{4}\S*| 00:00:00$", "", g["date"])), ref="", amount=None,
                 party=g["party"], other="", seconds=None, detail="")
        if kind == "bank":
            ref = re.sub(r"\.0$", "", g["ref"])
            if re.fullmatch(r"\d(\.\d+)?[eE]\+?\d+", ref):      # Excel turned the UTR into 6.35E+11: its digits are lost
                rounded += 1
                ref = ""
            m = re.search(r"(?<!\d)\d{12}(?!\d)", ref) or re.search(r"(?<!\d)\d{12}(?!\d)", g["party"])
            x["ref"] = m.group(0) if m else ref
            for f, sign in (("credit", "in"), ("debit", "out"), ("amount", "")):
                v = _amount(g[f]) if g[f] else None
                if v:
                    x["amount"], x["detail"] = v, sign
                    break
        else:
            x.update(party=phone(g["party"]), other=phone(g["other"]), seconds=_seconds(g["seconds"]) if g["seconds"] else None, detail=g["detail"])
        rows.append(x)
    if not rows:
        raise RecordError("No row has a date that can be read. Check the Date column.")
    warn = []
    if no_date:
        warn.append(f"{no_date} row(s) without a readable date were left out.")
    if rounded:
        warn.append(f"{rounded} reference number(s) were rounded by Excel (like 6.35E+11) and cannot be matched. Ask for a file where the UTR column is text.")
    return rows, warn


def save(conn, case_id: int, name: str, data: bytes, kind: str, rows: list[dict], actor: str) -> int:
    sha = hashlib.sha256(data).hexdigest()
    if any(r["sha256"] == sha for r in store.list_record_files(conn, case_id)):
        raise RecordError("This file is already in the case.")
    return store.add_record_file(conn, case_id, kind, name, sha, actor, rows)


# ---- comparing with the documents ---------------------------------------------------------------------------------------
@dataclass
class Match:
    status: str                 # agree | differ | missing | unclear
    file_id: int
    ref: str
    title: str
    detail: str
    record: Optional[dict] = None


def _d(day: str) -> str:
    return f"{datetime.fromisoformat(day):%d %b %Y}"


def _rs(v: float) -> str:
    return TL.pretty(f"{v:.2f}")


def match_payments(conn, case_id: int, tl: dict) -> list[Match]:
    recs = [r for r in store.list_records(conn, case_id) if r["kind"] == "bank"]
    if not recs:
        return []
    by_ref = defaultdict(list)
    for r in recs:
        if r["ref"]:
            by_ref[r["ref"]].append(r)
    lo, hi = min(r["day"] for r in recs), max(r["day"] for r in recs)
    days = defaultdict(set)
    for e in tl["dated"]:
        days[e.file_id].add(e.day)
    out = []
    for fid, f in tl["files"].items():
        k = tl["facts"][fid]
        refs = k.get("txn", [])
        for u in refs:
            name, hits = f.original_name, by_ref.get(u)
            if not hits:
                inside = any(lo <= d <= hi for d in days[fid]) if days[fid] else None
                if inside:
                    out.append(Match("missing", fid, u, f"Reference {u} is not in the bank records",
                                     f"{name} is dated inside the period of the records ({_d(lo)} to {_d(hi)}), but no entry has this reference. "
                                     "Check that the statement is for the right account."))
                else:
                    out.append(Match("unclear", fid, u, f"Reference {u} could not be checked",
                                     f"{name} is outside the period of the bank records ({_d(lo)} to {_d(hi)})." if days[fid] else f"{name} shows no date."))
                continue
            r = hits[0]
            if len(refs) > 1:           # a list of payments: only the presence of each reference can be compared
                out.append(Match("agree", fid, u, f"Reference {u} is in the bank records", f"{name}; {r['source']}, row {r['row_no']}.", r))
                continue
            amts = [float(v) for v in k.get("amount", [])]
            bank = [h["amount"] for h in hits if h["amount"] is not None]
            bad, read = [], []
            if amts and bank:
                read.append("amount")
                if not any(abs(a - b) < .005 for a in amts for b in bank):
                    bad.append(f"{name} shows {', '.join(_rs(a) for a in amts)}, the bank shows {_rs(bank[0])}")
            if days[fid]:
                read.append("date")
                if not days[fid] & {h["day"] for h in hits}:
                    bad.append(f"{name} shows {', '.join(_d(d) for d in sorted(days[fid]))}, the bank shows {_d(r['day'])}")
            where = f" Source: {r['source']}, row {r['row_no']}."
            if bad:
                out.append(Match("differ", fid, u, f"Payment {u} does not match the bank records", "; ".join(bad) + "." + where, r))
            elif "amount" in read:
                out.append(Match("agree", fid, u, f"Payment {u} matches the bank records", f"{name}: same {' and '.join(read)}." + where, r))
            else:
                out.append(Match("unclear", fid, u, f"Payment {u} is in the bank records, but its amount could not be read", f"Compare {name} by eye." + where, r))
    rank = {"differ": 0, "missing": 1, "unclear": 2, "agree": 3}
    return sorted(out, key=lambda m: (rank[m.status], m.file_id))


def _calls(conn, case_id):
    return [r for r in store.list_records(conn, case_id) if r["kind"] == "calls"]


def case_numbers(tl: dict) -> dict:
    """{phone number: names of the documents that show it}"""
    out = defaultdict(list)
    for fid, k in tl["facts"].items():
        for p in k.get("phone", []):
            out[p].append(tl["files"][fid].original_name)
    return dict(out)


def call_summary(conn, case_id: int, tl: dict) -> list[dict]:
    """Numbers in the call records, those that also appear in the documents first."""
    nums, known = defaultdict(lambda: [0, 0, set()]), case_numbers(tl)
    for r in _calls(conn, case_id):
        for p in {r["party"], r["other"]} - {""}:
            nums[p][0] += 1
            nums[p][1] += r["seconds"] or 0
            nums[p][2].add(r["day"])
    out = [dict(number=p, calls=n, seconds=s, first=min(d), last=max(d), files=known.get(p, [])) for p, (n, s, d) in nums.items()]
    return sorted(out, key=lambda x: (not x["files"], -x["calls"], x["number"]))


def calls_near_payments(conn, case_id: int, tl: dict, minutes: int = NEAR_MIN) -> list[dict]:
    """Calls within `minutes` of a payment document's own time. Only a coincidence in time; the officer judges what it means."""
    calls, out, seen = [r for r in _calls(conn, case_id) if r["clock"]], [], set()
    for e in tl["dated"]:
        if not e.clock or len(tl["facts"][e.file_id].get("txn", [])) != 1:
            continue
        t = datetime.fromisoformat(f"{e.day}T{e.clock}")
        for r in calls:
            gap = round((datetime.fromisoformat(f"{r['day']}T{r['clock']}") - t).total_seconds() / 60)
            if abs(gap) <= minutes and (r["row_id"], e.day, e.clock) not in seen:
                seen.add((r["row_id"], e.day, e.clock))
                out.append(dict(r, gap=gap, file_id=e.file_id, file_name=e.file_name, pay_clock=e.clock))
    return sorted(out, key=lambda r: (r["day"], r["clock"]))


def as_conflicts(matches: list[Match]) -> list[TL.Conflict]:
    return [TL.Conflict("ref_bank" if m.status == "differ" else "bank_missing", m.title, m.detail, [m.file_id]) for m in matches if m.status in ("differ", "missing")]


def duration(sec: Optional[int]) -> str:
    return "" if sec is None else f"{sec // 60} min {sec % 60} s" if sec >= 60 else f"{sec} s"


def timeline_rows(conn, case_id: int, tl: dict) -> list[dict]:
    """Record rows that belong on the timeline: payments whose reference is in a document, and calls with a number in a document."""
    refs = {u for k in tl["facts"].values() for u in k.get("txn", [])}
    known, out = case_numbers(tl), []
    for r in store.list_records(conn, case_id):
        if r["kind"] == "bank" and r["ref"] in refs:
            what = {"in": "received", "out": "paid"}.get(r["detail"], "recorded")
            out.append(dict(r, text=f"Bank: {_rs(r['amount']) if r['amount'] is not None else 'amount'} {what}, reference {r['ref']}"))
        elif r["kind"] == "calls" and (r["party"] in known or r["other"] in known):
            out.append(dict(r, text=f"Call: {r['party']} to {r['other']}" + (f", {duration(r['seconds'])}" if r["seconds"] is not None else "")))
    return out
