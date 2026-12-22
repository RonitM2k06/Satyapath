"""Case timeline: every date and time read from the evidence, in order, linked to its file and exact spot, plus
contradictions between files. It reports what the documents SAY; it does not decide whether they are genuine."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional

from core import text as T
from db import store

_CLOCK = re.compile(r"(?<![\d:.])([01]?\d|2[0-3])[:.]([0-5]\d)(?::[0-5]\d)?\s*([ap])\.?\s?m\b\.?|(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?![\d:])", re.I)
_ISO = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_MDY = re.compile(r"(?<![A-Za-z])(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})(?!\d)", re.I)
_RELATIVE = re.compile(r"^\W*(today|yesterday)\W*$", re.I)
MAX_PER_PAGE = 60


@dataclass
class Event:
    file_id: int
    page: int
    day: Optional[str]            # ISO date, or None when the evidence shows only a time
    clock: Optional[str]          # "HH:MM" (24 h), or None when it shows only a date
    detail: str = ""              # the words next to it
    bbox: Optional[tuple] = None
    file_name: str = ""
    verdict: str = ""

    @property
    def sort_key(self):
        return (self.day or "9999", self.clock or "", self.file_id, self.page, self.bbox[1] if self.bbox else 0)


@dataclass
class Conflict:
    kind: str
    title: str
    detail: str
    file_ids: list = field(default_factory=list)


# ---- reading one page -------------------------------------------------------------------------------------------------
def _clock(m) -> Optional[str]:
    if m.group(3):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 12:                                   # "19:11 PM": the 24-hour reading is the only possible one
            return f"{h:02d}:{mi:02d}" if m.group(3).lower() == "p" else None
        if h == 0 and m.group(3).lower() == "p":
            return None
        return f"{h % 12 + (12 if m.group(3).lower() == 'p' else 0):02d}:{mi:02d}"
    return f"{int(m.group(4)):02d}:{m.group(5)}"


def _dates(t: str) -> list[tuple[int, int, str]]:
    out = []
    for m in T._DATE_NUM.finditer(t):
        out.append((*m.span(), T._parse_date(*m.groups())))
    for m in T._DATE_TXT.finditer(t):
        out.append((*m.span(), T._parse_date(m.group(1), T._MONTHS[m.group(2)[:3].lower()], m.group(3))))
    for m in _ISO.finditer(t):
        out.append((*m.span(), T._parse_date(m.group(3), m.group(2), m.group(1))))
    for m in _MDY.finditer(t):
        out.append((*m.span(), T._parse_date(m.group(2), T._MONTHS[m.group(1)[:3].lower()], m.group(3))))
    return sorted((a, b, d.isoformat()) for a, b, d in out if d)


def without_dates(t: str) -> str:
    """The words left once dates, times and bare labels such as "Date:" are taken out."""
    for a, b, _ in reversed(_dates(t)):
        t = t[:a] + t[b:]
    return re.sub(r"\b(date|time|at|on|and)\b", "", _CLOCK.sub("", t), flags=re.I)


def page_events(lines: list) -> list[tuple]:
    """(day, clock, detail, bbox) for each date/time on a page. A date standing alone on a line (a chat's date header) also
    dates the times below it, until the next header; TODAY / YESTERDAY headers give no calendar date, so those stay undated."""
    out, header = [], None        # header = [day, bbox, text, used]
    bottom = max((l.bbox[1] + l.bbox[3] for l in lines), default=1)

    def flush():
        if header and not header[3]:
            out.append((header[0], None, header[2], header[1]))

    for i, ln in enumerate(lines):
        t = ln.text
        if _RELATIVE.match(t):
            flush()
            header = None
            continue
        ds = _dates(t)
        cs = [(*m.span(), _clock(m)) for m in _CLOCK.finditer(t)]
        cs = [c for c in cs if c[2] and not any(a < c[1] and b > c[0] for a, b, _ in ds)]
        prev = lines[i - 1].text if i else ""
        if ds and cs:
            for a, b, d in ds:                       # pair each date with the nearest time on its line
                ca, cb, c = min(cs, key=lambda c: min(abs(c[0] - b), abs(a - c[1])))
                near = min(abs(ca - b), abs(a - cb)) <= 14
                out.append((d, c if near else None, t, T._span_bbox(ln, min(a, ca), max(b, cb)) if near else T._span_bbox(ln, a, b)))
        elif ds:
            a, b, d = ds[0]
            if len(ds) == 1 and not re.search(r"\w", t[:a] + t[b:]):
                flush()
                header = [d, T._span_bbox(ln, a, b), (prev + " " + t).strip() if prev else t, False]
            else:
                out += [(d, None, t, T._span_bbox(ln, a, b)) for a, b, d in ds]
        elif cs:
            if header is None and ln.bbox[1] < 0.05 * bottom:      # the phone's own clock in the status bar
                continue
            for a, b, c in cs:
                alone = not re.search(r"\w", t[:a] + t[b:])
                out.append((header[0] if header else None, c, prev if alone and prev else t, T._span_bbox(ln, a, b)))
                if header:
                    header[3] = True
    flush()
    return out[:MAX_PER_PAGE]


def record_page(conn, file_id: int, page: int, words: list) -> int:
    evs = page_events(T.to_lines(words))
    for day, clock, detail, bbox in evs:
        store.add_event(conn, file_id, page, day, clock, detail[:200], bbox)
    return len(evs)


# ---- the case ---------------------------------------------------------------------------------------------------------
def pretty(v: str) -> str:
    """'12000.00' -> '₹12,000' with Indian grouping."""
    n, dec = v.split(".")
    head, tail = n[:-3], n[-3:]
    while len(head) > 2:
        tail, head = head[-2:] + "," + tail, head[:-2]
    return "₹" + (head + "," if head else "") + tail + ("" if dec == "00" else "." + dec)


def build(conn, case_id: int) -> dict:
    """{'dated': events in order, 'undated': events with a time but no date, 'silent': files with neither, 'facts': ...}"""
    files = {f.file_id: f for f in store.list_files(conn, case_id)}
    facts = {i: defaultdict(list) for i in files}
    for e in store.list_entities_for_case(conn, case_id):
        if e["value"] not in facts[e["file_id"]][e["kind"]]:
            facts[e["file_id"]][e["kind"]].append(e["value"])
    evs = []
    for fid, f in files.items():
        r = store.get_result(conn, fid)
        rows = store.list_events(conn, fid)
        if not rows:   # analysed before the timeline existed: fall back to the extracted dates (no times)
            rows = [dict(e, day=e["value"], clock=None, detail="") for e in store.list_entities(conn, fid) if e["kind"] == "date"]
        seen = set()
        for e in rows:
            k = (e["page"], e["day"], e["clock"], e["detail"])
            if k in seen:
                continue
            seen.add(k)
            box = None if e["bbox_x"] is None else (e["bbox_x"], e["bbox_y"], e["bbox_w"], e["bbox_h"])
            evs.append(Event(fid, e["page"], e["day"], e["clock"], e["detail"] or "", box, f.original_name, r.verdict if r else ""))
    dated = sorted((e for e in evs if e.day), key=lambda e: e.sort_key)
    undated = sorted((e for e in evs if not e.day), key=lambda e: (e.file_id, e.page, e.bbox[1] if e.bbox else 0))
    have = {e.file_id for e in evs}
    return {"dated": dated, "undated": undated, "silent": [f for i, f in files.items() if i not in have], "facts": facts, "files": files}


def _local_day(ts: Optional[str]) -> Optional[date]:
    if not ts:
        return None
    d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone().date()


def conflicts(tl: dict, reported: Optional[date] = None) -> list[Conflict]:
    """Contradictions between the files' own statements. `reported` = the day the complaint was made, if the officer gives it."""
    files, facts, out = tl["files"], tl["facts"], []
    by_file = defaultdict(list)
    for e in tl["dated"]:
        by_file[e.file_id].append(e)

    refs = defaultdict(list)
    for fid, k in facts.items():
        for u in k.get("txn", []):
            refs[u].append(fid)
    for u, ids in refs.items():
        # Files listing several transactions (a statement) can't be tied to one amount or date, so they are left out.
        one = [i for i in ids if len(facts[i]["txn"]) == 1]
        for label, vals in (("amounts", {i: set(facts[i].get("amount", [])) for i in one}),
                            ("dates", {i: {e.day for e in by_file[i]} for i in one})):
            vals = {i: v for i, v in vals.items() if v}
            clash = [(a, b) for n, a in enumerate(vals) for b in list(vals)[n + 1:] if not vals[a] & vals[b]]
            if clash:
                ids_ = sorted({i for p in clash for i in p})
                show = pretty if label == "amounts" else (lambda d: f"{date.fromisoformat(d):%d %b %Y}")
                out.append(Conflict(f"ref_{label}", f"Reference {u} has different {label}",
                                    "; ".join(f"{files[i].original_name}: {', '.join(show(v) for v in sorted(vals[i]))}" for i in ids_)
                                    + ". One transaction can have only one of each.", ids_))

    for fid, es in by_file.items():
        got = _local_day(files[fid].ingested_at)
        late = sorted({e.day for e in es if got and date.fromisoformat(e.day) > got})
        if late:
            out.append(Conflict("future", f"{files[fid].original_name} shows a date after it was received",
                                f"Received on {got:%d %b %Y}, shows {', '.join(f'{date.fromisoformat(d):%d %b %Y}' for d in late)}. "
                                "It may be a due date or appointment; a payment cannot be in the future.", [fid]))
        if reported:
            after = sorted({e.day for e in es if date.fromisoformat(e.day) > reported and e.day not in late})
            if after:
                out.append(Conflict("after_report", f"{files[fid].original_name} is dated after the complaint",
                                    f"Complaint made on {reported:%d %b %Y}, file shows {', '.join(f'{date.fromisoformat(d):%d %b %Y}' for d in after)}.", [fid]))
    return out
