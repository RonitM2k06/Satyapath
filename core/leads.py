"""Links between cases: the same phone number, UPI ID, account or file, and near-identical messages. Everything comes from this computer's own cases.
A link is a lead for the officer. An identifier can belong to a victim, or to a person whose account was misused; it never proves who committed the fraud."""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import combinations

from core import records, text as T
from db import store

KINDS = {"phone": "Phone number", "UPI": "UPI ID", "account": "Bank account"}
ASK = {"phone": ("Telecom company", "Subscriber details (KYC), activation date and call records for the case period"),
       "UPI": ("Bank or payment app", "Account holder's KYC, linked bank account and phone number, and transactions for the case period"),
       "account": ("Bank", "Account holder's KYC, statement for the case period, and where the money went next")}
MIN_WORDS, SAME = 5, 0.88      # a message counts as the same wording from 5 words on, allowing for small OCR mistakes


@dataclass
class Lead:
    kind: str
    value: str
    places: dict = field(default_factory=dict)      # case_id -> [(source name, file_id or None)]

    @property
    def cases(self):
        return sorted(self.places)


@dataclass
class Link:
    a: int
    b: int
    leads: list = field(default_factory=list)
    wording: list = field(default_factory=list)      # [(line in a, line in b)]
    files: list = field(default_factory=list)        # names of identical files

    @property
    def strong(self):
        return bool(self.leads or self.files)


def _plain(kind: str, v: str) -> bool:
    return not (kind == "account" and re.search(r"[Xx*]", v))      # XXXX1234 fits many accounts


def identifiers(conn, case_id: int) -> dict:
    """{(kind, value): [(source name, file_id or None)]} from the documents, call records and bank narrations of one case."""
    out = defaultdict(list)

    def add(kind, value, name, fid):
        if value and _plain(kind, value) and (name, fid) not in out[kind, value]:
            out[kind, value].append((name, fid))
    for e in store.list_entities_for_case(conn, case_id):
        if e["kind"] in KINDS:
            add(e["kind"], e["value"], e["original_name"], e["file_id"])
    for r in store.list_records(conn, case_id):
        if r["kind"] == "calls":
            for p in (r["party"], r["other"]):
                if re.fullmatch(r"[6-9]\d{9}", p or ""):
                    add("phone", p, r["source"], None)
        else:
            for m in T._UPI.finditer((r["party"] or "").replace("/", " ")):
                add("UPI", m.group(0).lower(), r["source"], None)
    return {k: v for k, v in out.items() if v}


def _norm(line: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w# ]+", " ", re.sub(r"\d[\d,.]*", "#", line.lower()))).strip()


def messages(conn, case_id: int) -> list[tuple[str, str]]:
    """(normalised, original) lines of 5+ words from the pictures of a case. PDFs are left out: letters share official phrases."""
    seen = {}
    for r in store.list_page_text(conn, case_id):
        if r["mime"] != "application/pdf":
            for line in r["text"].splitlines():
                n = _norm(line)
                if len([w for w in n.split() if len(w) > 1]) >= MIN_WORDS and "synthetic specimen" not in n:
                    seen.setdefault(n, line.strip())
    return list(seen.items())


def same_wording(a: list, b: list) -> list[tuple[str, str]]:
    out = []
    for na, la in a:
        best = max(((SequenceMatcher(None, na, nb).ratio(), lb) for nb, lb in b if abs(len(na) - len(nb)) <= .25 * max(len(na), len(nb))), default=(0, ""))
        if best[0] >= SAME:
            out.append((la, best[1]))
    return out


def analyse(conn) -> dict:
    """{'cases', 'leads' (seen in 2+ cases, most cases first), 'links', 'groups' (lists of case ids), 'copies' {case_id: newer copy}, 'cleared'}"""
    cases = {c.case_id: c for c in store.list_cases(conn)}
    shas = {i: {f.sha256: f.original_name for f in store.list_files(conn, i)} for i in cases}
    copies = {}
    for old, new in combinations(sorted(cases), 2):         # the same case entered twice would "link" everything
        both = shas[old].keys() & shas[new].keys()
        if both and len(both) >= .5 * min(len(shas[old]), len(shas[new])) and len(both) >= 2:
            copies[old] = new
    use = [i for i in sorted(cases) if i not in copies and shas[i]]
    cleared = {(k["kind"], k["value"]): k for k in store.list_cleared(conn)}
    ids, msgs, where = {i: identifiers(conn, i) for i in use}, {i: messages(conn, i) for i in use}, defaultdict(dict)
    for i in use:
        for k, places in ids[i].items():
            where[k][i] = places
    leads = sorted((Lead(k[0], k[1], p) for k, p in where.items() if len(p) > 1 and k not in cleared), key=lambda l: (-len(l.places), list(KINDS).index(l.kind), l.value))
    links = []
    for a, b in combinations(use, 2):
        w = same_wording(msgs[a], msgs[b])
        x = Link(a, b, [l for l in leads if a in l.places and b in l.places], w if len(w) >= 2 else [], [shas[a][s] for s in shas[a].keys() & shas[b].keys()])
        if x.strong or x.wording:
            links.append(x)
    parent = {i: i for i in use}

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for x in links:
        parent[root(x.b)] = root(x.a)
    groups = defaultdict(list)
    for i in use:
        groups[root(i)].append(i)
    return dict(cases=cases, leads=leads, links=links, groups=sorted((g for g in groups.values() if len(g) > 1), key=lambda g: -len(g)), copies=copies, cleared=list(cleared.values()))


_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"']+|\b(?:bit\.ly|tinyurl\.com|t\.me|wa\.me|cutt\.ly|is\.gd)/[^\s<>\"']+", re.I)
_SHORT = re.compile(r"^(?:https?://)?(?:www\.)?(?:bit\.ly|tinyurl\.com|cutt\.ly|is\.gd|t\.co|rb\.gy)/", re.I)


def from_text(conn, message: str) -> dict:
    """What a pasted message contains: {'found': [(kind, value, [cases that already have it])], 'urls': [(url, warning)], 'phrases'}. Nothing is saved."""
    lines = [T.Line(t.strip(), [], (0, 0, 0, 0)) for t in message.splitlines() if t.strip()]
    ents, _ = T.extract_entities(lines)
    known = defaultdict(list)
    for case in store.list_cases(conn):
        for k in identifiers(conn, case.case_id):
            known[k].append(case.case_id)
    found = []
    for e in ents:
        if e.kind in KINDS and _plain(e.kind, e.value) and (e.kind, e.value) not in [f[:2] for f in found]:
            found.append((e.kind, e.value, sorted(known.get((e.kind, e.value), []))))
    urls = []
    for u in dict.fromkeys(m.group(0).rstrip(".,)") for m in _URL.finditer(message)):
        why = "Short link: hides the real address" if _SHORT.match(u) else "Not a secure (https) address" if u.lower().startswith("http://") else "Number instead of a site name" if re.match(r"https?://\d+\.\d+", u) else ""
        urls.append((u, why))
    low = message.lower()
    return dict(found=found, urls=urls, phrases=[p for p in T.SCAM_PHRASES if p in low])


def describe(x: Link) -> list[str]:
    out = [f"Same {KINDS[l.kind][0].lower() + KINDS[l.kind][1:] if l.kind != 'UPI' else 'UPI ID'}: {l.value}" for l in x.leads]
    if x.files:
        out.append("Identical file: " + ", ".join(x.files))
    if x.wording:
        out.append(f"{len(x.wording)} messages with almost the same wording")
    return out
