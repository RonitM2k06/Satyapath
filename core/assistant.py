"""Evidence assistant: answers an officer's questions about one file, only from the results stored for it. Fixed rules, no language model, so it cannot invent facts."""
from __future__ import annotations

import re

from difflib import get_close_matches

from core import crosscheck
from db import store

QUESTIONS = ["Why is this file flagged?", "Where are the edits?", "What is in the metadata?", "What should I check next?"]
_META = re.compile(r"meta|exif|camera|software|when|date|time", re.I)
_WHERE = re.compile(r"where|part|region|area|edit", re.I)
_NEXT = re.compile(r"next|should|recommend|do now|advice", re.I)
_HASH = re.compile(r"hash|sha|integrity|same file|changed since", re.I)
_BANK = re.compile(r"bank|payment|amount|utr|contradict|match", re.I)
_WHY = re.compile(r"why|flag|risk|score|suspic|verdict|reason|fake|genuine|real", re.I)


def _clean(reason: str) -> str:
    return re.sub(r"^\[[A-Z]+\]\s*", "", reason).strip()


def _contradictions(items) -> list[str]:
    state = {None: "", "accept": " You confirmed this."}
    return [f"{x['title']}. {x['detail']}{state.get(x['decision'], '')}" for x in crosscheck.standing(items)]


def answer(conn, file_id: int, question: str) -> str:
    f, r, finds = store.get_file(conn, file_id), store.get_result(conn, file_id), store.list_findings(conn, file_id)
    if not r:
        return "This file has not been analysed yet, so there is nothing to explain."
    act = sorted((x for x in finds if x.score > 0), key=lambda x: -x.score)
    against = _contradictions(crosscheck.conflicts(conn, f.case_id).get(file_id))
    q = question or ""
    if _HASH.search(q):
        return f"The SHA-256 recorded at ingest is {f.sha256}. Any change to the file, even one byte, gives a different value. Use “Verify hash now” to compare. It shows the file has not changed since then, not that it was genuine."
    if _NEXT.search(q):
        steps = []
        if against:
            steps.append("Confirm the bank or telecom record with the company that issued it.")
        if any(x.bbox for x in act):
            steps.append("Look at each marked area at full size and compare it with the original.")
        steps += ["Get the original file from the phone or person it came from, not a forwarded copy.", "Record your decision on each point, so that it appears in the report.",
                  "Send it to the forensic lab if the case depends on it."]
        return "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    if _WHERE.search(q):
        spots = [x for x in act if x.bbox]
        if not spots:
            return "The checks did not mark any edited area." + (" The file is in question because other evidence contradicts it, not because of the picture itself." if against else " A clean edit can still be missed.")
        return "\n".join(f"- Page {x.page}, at x={x.bbox[0]}, y={x.bbox[1]} ({x.bbox[2]} × {x.bbox[3]} pixels): {_clean(x.reason)}" for x in spots[:5])
    if _META.search(q):
        rows = [_clean(x.reason) for x in finds if x.module == "C"]
        return "\n".join(f"- {t}" for t in rows[:6]) if rows else "The metadata check found nothing to report. Screenshots and messaging apps often remove metadata, so this proves nothing by itself."
    if _BANK.search(q):
        return "\n".join(f"- {t}" for t in against) if against else "Nothing in this case contradicts the file. This only covers the records and files that have been uploaded."
    if _WHY.search(q):
        out = [f"- Other evidence contradicts it: {t}" for t in against] + [f"- {_clean(x.reason)}" for x in act[:4]]
        head = f"The image checks give {r.score:.0f} out of 100 ({r.verdict})."
        return head + ("\n" + "\n".join(out) if out else " No finding was raised and nothing in the case contradicts it. That does not prove it is genuine.")
    return "I can explain why this file is flagged, where the edits are, what the metadata says, how it compares with the bank records, its hash, and what to check next."


# ---- the whole case ------------------------------------------------------------------------------------------------
CASE_QUESTIONS = ["Summarise this case", "Which file should I open first?", "Do the payments match the bank?", "What happened, in order?", "Who is involved?", "Is anyone here in other cases?", "What is still pending?", "What should I do next?"]
HELP = ("I answer only from what is stored in this case. You can ask me to:\n- summarise the case, or say which file to open first\n- list contradictions, or compare payments with the bank\n- give the timeline, the calls, the amounts or the people\n"
        "- say what is pending or what to do next\n- find a phone number, UTR, UPI ID, name or word, for example “find 9000000001”\n- compare two files, or ask what happened on a day, for example “18 December”\n- explain one file: use its name, for example “why is buyer_receipt.jpg flagged?”\nHindi and Hinglish work too: “sabse pehle kaunsi file dekhu?”")
_STOP = set("what which where when who whom whose why how does did was were are the this that these those have has had there here with from about into your you please tell show give find search look mention mentions mentioned contain contains file files case evidence any all and for can could would should word name number say says said them they then thing things joke is it me in of to a an on today weather".split())
_ID = re.compile(r"[\w.+\-]+@[\w.\-]+|\+?\d[\d ]{5,}\d")


def _low(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower())


def _flat(s: str) -> str:
    return re.sub(r"[\s,₹]", "", s.lower())


def _named(files, q: str):
    """The file that the question names, with or without its extension."""
    low = _low(q)
    hits = [f for f in files if _low(f.original_name) in low or (len(stem := _low(f.original_name).rsplit(".", 1)[0]) >= 4 and (stem in low or re.sub(r"[_\-]+", " ", stem) in low))]
    return max(hits, key=lambda f: len(f.original_name), default=None)


def _find(conn, case_id: int, term: str) -> tuple[list[str], list[int]]:
    """Lines of the evidence and rows of the records that contain the term."""
    ids = {f.original_name: f.file_id for f in store.list_files(conn, case_id)}
    key, out, fids = _flat(term), [], []
    for r in store.list_page_text(conn, case_id):
        for ln in r["text"].splitlines():
            if key and key in _flat(ln):
                out.append(f"{r['original_name']}, page {r['page']}: “{ln.strip()[:140]}”")
                fids.append(ids.get(r["original_name"]))
    for r in store.list_records(conn, case_id):
        if key and key in _flat(" ".join(str(r[k] or "") for k in ("ref", "party", "other", "amount"))):
            out.append(f"{r['source']}, row {r['row_no']}: " + ", ".join(str(r[k]) for k in ("day", "clock", "party", "other", "ref", "amount") if r[k]))
    return out, list(dict.fromkeys(i for i in fids if i))


# Hindi and Hinglish words that officers type, as the English words that the rules look for. Longer phrases first.
_HINDI = [(r"क्या हुआ|kya hua|kya kya hua|घटनाक्रम", "what happened"), (r"सबसे पहले|sabse pehle|pehle kya|pehle kaun|पहले", "first"), (r"सारांश|saransh|case ke baare|केस के बारे|batao case", "summary"),
          (r"आगे क्या|aage kya|ab kya|अब क्या|kya kar(u|oo|na|ein)|क्या करूं|क्या करना", "what should i do next"), (r"विरोधाभास|virodh|farak|फर्क|अंतर|galat|गलत|jhooth|झूठ", "contradiction"),
          (r"भुगतान|bhugtan|payment|पेमेंट", "payment"), (r"बैंक", "bank"), (r"kitne? (paise|paisa|rupa?ye?|rakam)|कितने? (पैसे|पैसा|रुपये)|रकम|राशि|rakam|paise|paisa|पैसे|पैसा", "how much money"),
          (r"कौन|kaun|kon hai|किसका|kiska|kiski", "who is"), (r"दूसरे? केस|dusre? case|doosre? case|aur case|और केस|पुराने केस|purane case", "other case"), (r"बाकी|baa?ki|बचा|bacha", "pending"),
          (r"क्यों|kyon?|kyun|kyu", "why"), (r"नकली|nakli|फर्जी|farzi|farji|asli|असली", "fake"), (r"फोन|कॉल|call kab|kab call", "call"), (r"\bkab\b|कब|समय", "when did"), (r"ढूंढ(ो|ें|ना)?|dhoondo|dhundo|dhundho|khojo|खोजो|खोजें|kahan hai|कहां है|कहाँ है", "find"),
          (r"मदद|madad", "help"), (r"नमस्ते", "hello")]
_VOCAB = ["summary", "summarise", "summarize", "overview", "contradiction", "contradictions", "mismatch", "payment", "payments", "bank", "timeline", "sequence", "happened", "pending", "remaining", "suspicious", "forged", "genuine", "priority", "important",
          "phone", "number", "account", "people", "involved", "amount", "money", "custody", "integrity", "linked", "scammer", "metadata", "compare", "flagged", "calls", "recommend", "evidence", "first", "receipt", "complaint", "record", "records", "statement"]
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_ORDINAL = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2, "last": -1}


def understand(q: str, known: set) -> str:
    """The question with Hindi words turned into English ones and spelling mistakes in the usual question words corrected. known: words of the case, which are left alone."""
    for a, b in _HINDI:
        q = re.sub(r"(?<!\w)(?:" + a + r")(?!\w)", b, q, flags=re.I)

    def fix(m):
        w = m.group(0)
        if len(w) < 5 or w.lower() in _VOCAB or w.lower() in known or w.lower() in _STOP:
            return w
        return next(iter(get_close_matches(w.lower(), _VOCAB, 1, .8)), w)
    return re.sub(r"(?<![\w@.\-])[A-Za-z]+(?![\w@.\-])", fix, q)


def compare_files(conn, case_id: int, a, b) -> str:
    """What two files of the case say about the same things."""
    from core import records
    got = {f.file_id: {} for f in (a, b)}
    for e in store.list_entities_for_case(conn, case_id):
        if e["file_id"] in got:
            got[e["file_id"]].setdefault(e["kind"], []).append(e["value"])
    x, y, out = got[a.file_id], got[b.file_id], []
    show = lambda k, v: ", ".join(dict.fromkeys(f"₹{float(i):,.2f}".removesuffix(".00") if k == "amount" else records._d(i) if k == "date" else i for i in v)) or "not shown"      # noqa: E731
    for k, label in (("txn", "UTR"), ("amount", "Amount"), ("date", "Date"), ("UPI", "UPI ID"), ("phone", "Phone"), ("account", "Account")):
        p, r = x.get(k, []), y.get(k, [])
        if p or r:
            out.append(f"- {label}: " + (f"same in both ({show(k, [i for i in p if i in r])})" if set(p) & set(r) else f"{a.original_name} shows {show(k, p)}; {b.original_name} shows {show(k, r)}"))
    clash = [i for i in crosscheck.standing(crosscheck.conflicts(conn, case_id).get(a.file_id)) if b.original_name in i["detail"]] or [i for i in crosscheck.standing(crosscheck.conflicts(conn, case_id).get(b.file_id)) if a.original_name in i["detail"]]
    if clash:
        out.append(f"Contradiction: {clash[0]['title']}. {clash[0]['detail']}")
    return f"{a.original_name} compared with {b.original_name}:\n" + ("\n".join(out) if out else "No amounts, dates or numbers were read from either file.")


def suggest(conn, case_id: int, fids: list, asked: list) -> list[str]:
    """Up to three useful next questions."""
    out = ["Explain the first file", "Compare these two" if len(fids) == 2 else "Compare these files"] if len(fids) > 1 else ["Why is it flagged?"] if fids and not (asked and re.search(r"why|explain", asked[-1], re.I)) else []
    return [q for q in out + CASE_QUESTIONS if q not in asked[-1:] and (q in out or q not in asked)][:3]


def answer_case(conn, case_id: int, question: str, last: list | None = None, listed: list | None = None) -> tuple[str, list[int]]:
    """last: ids of the files in the answer before; listed: ids in the last answer that named several files (both for follow-up questions). (answer, ids of the files it is about). Fixed rules over the stored results: every sentence can be traced to a file or a record."""
    from core import leads, records, timeline
    q, low = (question or "").strip(), _low(question or "")
    files = [f for f in store.list_files(conn, case_id)]
    if not files:
        return "This case has no files yet. Add evidence on the Upload page, then ask me again.", []
    known = {w for r in store.list_page_text(conn, case_id) for w in re.findall(r"[a-z]+", r["text"].lower())}
    q = understand(q, known)
    low = _low(q)
    if not q or re.search(r"^(hi|hello|hey|help|namaste)\b|what can you", low):
        return HELP, []
    if re.search(r"compare|difference|differ|versus|\bvs\b", low):
        two, rest = [], q
        while len(two) < 2 and (f := _named([k for k in files if k not in two], rest)):
            two.append(f)
        if len(two) == 1 and last and (o := next((k for k in files if k.file_id in last and k not in two), None)):
            two.append(o)
        group = listed or last or []
        if not two and len(group) > 1 and re.search(r"them|these|both|those", low):
            two = [k for i in group[:2] for k in files if k.file_id == i]
        if len(two) == 2:
            return compare_files(conn, case_id, *two), [k.file_id for k in two]
    back = [k for i in last or listed or [] for k in files if k.file_id == i]
    row = [k for i in listed or last or [] for k in files if k.file_id == i]
    if back and not _named(files, q):
        m = re.search(r"\b(first|1st|second|2nd|third|3rd|last)\s+(one|file)\b", low)
        n = _ORDINAL[m.group(1)] if m else 0
        if (m and n < len(row)) or re.fullmatch(r"\W*(but |and |so )?(why|how so|explain|explain more|tell me more|more|details?|where|reason)( (is )?(it|that|this)( flagged| fake)?)?\W*", low) or re.search(r"\b(this|that) file\b|\bis it (fake|genuine|real|edited|forged)|\babout it\b", low):
            q = f"{q} {(row[n] if m else back[0]).original_name}"
            low = _low(q)
    if f := _named(files, q):
        return f"{f.original_name}\n{answer(conn, f.file_id, q if any(p.search(q) for p in (_HASH, _NEXT, _WHERE, _META, _BANK, _WHY)) else 'why')}", [f.file_id]
    m = _ID.search(q)
    quoted = re.search(r"[\"“'‘](.+?)[\"”'’]", q)
    asked = re.search(r"\b(?:find|search(?: for)?|look for|where is|mentions?)\s+(?:the\s+)?(?:word\s+|name\s+|number\s+)?(.+?)\??$", low)
    term = m.group(0).strip() if m else quoted.group(1) if quoted else asked.group(1) if asked else ""
    if term:
        hits, fids = _find(conn, case_id, term)
        extra = [f"Also in case #{c.case_id} {c.title}." for c in store.list_cases(conn) if m and c.case_id != case_id and _find(conn, c.case_id, term)[0]]
        if not hits and not extra:
            return f"“{term}” was not found in the text of the files or in the imported records. It may still be there if it was misread or handwritten.", []
        return f"“{term}” appears {len(hits)} time{'s' if len(hits) != 1 else ''} in this case:\n" + "\n".join(f"- {h}" for h in hits[:8]) + (f"\n- and {len(hits) - 8} more" if len(hits) > 8 else "") + "".join(f"\n{x}" for x in extra[:3]), fids

    tl = timeline.build(conn, case_id)
    clash = {i: s for i, x in crosscheck.conflicts(conn, case_id, tl).items() if (s := crosscheck.standing(x))}
    res = {f.file_id: store.get_result(conn, f.file_id) for f in files}
    name = {f.file_id: f.original_name for f in files}
    order = sorted((i for i in res if res[i]), key=lambda i: (i not in clash, -res[i].score))
    points = list({x["title"]: x for s in clash.values() for x in s}.values())
    open_points = [(i, x) for i, s in clash.items() for x in s if x["decision"] is None]
    todo = [i for i in order if any(x.score > 0 and not store.list_reviews(conn, x.finding_id) for x in store.list_findings(conn, i))]
    recs = store.list_record_files(conn, case_id)
    bank = any(r["kind"] == "bank" for r in recs)
    say = lambda x: f"- {x['title']}. {x['detail']}"      # noqa: E731

    if re.search(r"hash|custody|integrity|tamper.*log|log.*(intact|chang)", low):
        v = {i: store.verify_custody(conn, i) for i in name}
        bad = [name[i] for i in v if not v[i]["ok"]]
        if bad:
            return "The custody log was changed for: " + ", ".join(bad) + ".", [i for i in v if not v[i]["ok"]]
        return f"The custody log of all {len(v)} files is intact: {sum(x['sealed'] for x in v.values())} sealed entries, none edited. Open a file in Review and press “Verify hash now” to check the file itself.", []
    if re.search(r"other case|another case|linked|scammer|repeat|seen before|earlier case|previous", low):
        links = [x for x in leads.analyse(conn)["links"] if case_id in (x.a, x.b)]
        if not links:
            return "Nothing in this case is shared with another case on this computer. Only cases entered here are compared.", []
        title = {c.case_id: c.title for c in store.list_cases(conn)}
        return "Shared with other cases:\n" + "\n".join(f"- #{o} {title[o]}: {'; '.join(leads.describe(x))}" for x in links for o in [x.b if x.a == case_id else x.a]) + "\nThis is a lead, not proof. A number can belong to a victim.", []
    if re.search(r"next|should i do|recommend|advice|what now", low):
        steps = []
        if not bank:
            steps.append("Import the bank statement on the Records page, so that payments can be compared.")
        if open_points:
            steps.append(f"Decide on {len(open_points)} open contradiction{'s' if len(open_points) > 1 else ''}, starting with {name[open_points[0][0]]}.")
        if bank and points:
            steps.append("Ask the bank to confirm the entries that contradict the documents.")
        if todo:
            steps.append(f"Review the findings of {len(todo)} file{'s' if len(todo) > 1 else ''}.")
        steps += ["Get the original files from the phone they were received on.", "Build the case report. It includes your decisions and the custody log."]
        return "\n".join(f"{n}. {s}" for n, s in enumerate(steps, 1)), list(dict.fromkeys(i for i, _ in open_points))[:3]
    if re.search(r"pending|undecided|remaining|left to|still", low):
        if not open_points and not todo:
            return "Nothing is pending. Every contradiction and finding has a decision.", []
        return "\n".join([f"- {name[i]}: {x['title']}. Not decided yet." for i, x in open_points] + [f"- {name[i]}: findings to review." for i in todo]), list(dict.fromkeys([i for i, _ in open_points] + todo))[:4]
    day = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?" + _MONTH, low) or re.search(_MONTH + r"\s+(\d{1,2})(?!\d)", low)
    if day:
        num, mon = sorted(day.groups(), key=lambda v: not v.isdigit())
        want = [e for e in tl["dated"] if int(e.day[8:]) == int(num) and int(e.day[5:7]) == "jan feb mar apr may jun jul aug sep oct nov dec".split().index(mon) + 1]
        rows = [r for r in store.list_records(conn, case_id) if int(r["day"][8:]) == int(num) and int(r["day"][5:7]) == "jan feb mar apr may jun jul aug sep oct nov dec".split().index(mon) + 1]
        lines = sorted([(e.clock or "", f"{e.clock or 'no time'}: {e.detail or 'date shown'} ({name.get(e.file_id, '')})") for e in want]
                       + [(r["clock"] or "", f"{r['clock'] or 'no time'}: " + (f"bank entry {r['party']}" + (f", ₹{r['amount']:,.0f}" if r["amount"] else "") if r["kind"] == "bank" else f"call from {r['party']} to {r['other']}") + f" ({r['source']}, row {r['row_no']})") for r in rows])
        if not lines:
            return f"Nothing in this case is dated {num} {mon.title()}.", []
        return f"{num} {mon.title()}, in order:\n" + "\n".join(f"- {t}" for _, t in lines[:16]), list(dict.fromkeys(e.file_id for e in want))[:3]
    if re.search(r"timeline|in order|sequence|what happened|when did|chronolog", low):
        ev = tl["dated"]
        if not ev:
            return "No dates were found in the files.", []
        out = [f"- {records._d(e.day)}{', ' + e.clock if e.clock else ''}: {e.detail or 'date shown'} ({name.get(e.file_id, '')})" for e in ev[:14]]
        return f"{len(ev)} dated entries, in order:\n" + "\n".join(out) + (f"\n- and {len(ev) - 14} more on the Timeline page" if len(ev) > 14 else ""), []
    if re.search(r"\bcall(s|ed)?\b|phone record|cdr", low):
        near = records.calls_near_payments(conn, case_id, tl)
        calls = [r for r in store.list_records(conn, case_id) if r["kind"] != "bank"]
        if not calls:
            return "No call records have been imported. Add them on the Records page.", []
        return f"{len(calls)} calls are in the imported records. {len(near)} of them {'was' if len(near) == 1 else 'were'} close to a payment." + "\n" + "\n".join(f"- {records._d(r['day']) if r['day'] else ''} {r['clock'] or ''}: {r['party']} to {r['other']}" for r in calls[:8]), []
    if re.search(r"contradict|mismatch|match.*(bank|record|file|evidence|each other|statement)|bank|payment|utr|paid|agree|differ", low):
        if points:
            return f"{len(points)} contradiction{'s' if len(points) > 1 else ''} found:\n" + "\n".join(map(say, points)) + ("" if bank else "\nNo bank statement has been imported, so only the files were compared with each other."), list(clash)[:4]
        return ("Nothing contradicts the bank statement or the other files." if bank else "The files do not contradict each other. No bank statement has been imported, so payments were not checked with the bank.") + " That does not prove that they are genuine.", []
    if re.search(r"amount|money|how much|total|rupee|\brs\b", low):
        amt = {}
        for e in store.list_entities_for_case(conn, case_id):
            if e["kind"] == "amount":
                amt.setdefault(float(e["value"]), []).append(e["original_name"])
        return ("Amounts read from the files:\n" + "\n".join(f"- ₹{a:,.2f}".removesuffix(".00") + f": {', '.join(dict.fromkeys(n))}" for a, n in sorted(amt.items(), reverse=True)[:10])) if amt else "No amounts were read from the files.", []
    if re.search(r"who (is|are|was|were)|people|person|suspect|phone|number|upi|account|involved|contact", low):
        ids = {}
        for e in store.list_entities_for_case(conn, case_id):
            if e["kind"] in ("phone", "UPI", "account"):
                ids.setdefault((e["kind"], e["value"]), []).append(e["original_name"])
        if not ids:
            return "No phone numbers, UPI IDs or accounts were read from the files.", []
        lab = {"phone": "Phone", "UPI": "UPI ID", "account": "Account"}
        return "Contact and payment details in the files:\n" + "\n".join(f"- {lab[k]} {v}: {', '.join(dict.fromkeys(n))}" for (k, v), n in sorted(ids.items(), key=lambda x: -len(set(x[1])))[:12]) + "\nI cannot say who is a suspect. The bank or telecom company can say who holds a number or account.", []
    if re.search(r"first|priorit|important|suspicious|fake|forged|edited|flag|risk|genuine|real", low):
        if not order:
            return "The files have not been analysed yet.", []
        top = order[:3]
        line = lambda i: f"{name[i]}: " + ("contradicted. " + clash[i][0]["title"] if i in clash else f"{res[i].verdict.lower()}, image score {res[i].score:.0f} out of 100") + "."      # noqa: E731
        return "Open these first:\n" + "\n".join(f"{n}. {line(i)}" for n, i in enumerate(top, 1)) + "\nA low image score does not prove that a file is genuine.", top
    if re.search(r"summar|overview|about (this|the) case|brief|explain (this|the) case|tell me about (this|the) case", low):
        days = [e.day for e in tl["dated"]]
        out = [f"{len(files)} files, {sum(r is not None for r in res.values())} analysed. " + (f"The dates run from {records._d(min(days))} to {records._d(max(days))}." if days else "No dates were found."),
               f"- {len(clash)} contradicted, {sum(1 for i, r in res.items() if r and i not in clash and r.verdict != 'Consistent')} to review for other reasons, {sum(1 for i, r in res.items() if r and i not in clash and r.verdict == 'Consistent')} with no problem found",
               "- Records imported: " + (", ".join(r["original_name"] for r in recs) if recs else "none")]
        out += [say(x) for x in points[:3]] + [f"- Still to decide: {len(open_points)} contradiction{'s' if len(open_points) != 1 else ''} and the findings of {len(todo)} file{'s' if len(todo) != 1 else ''}"]
        return "\n".join(out), order[:2] if clash else []
    words = [w for w in re.findall(r"[\w\-]{4,}", low) if w not in _STOP]
    for w in sorted(words, key=len, reverse=True):
        hits, fids = _find(conn, case_id, w)
        if hits:
            return f"I found “{w}” in this case:\n" + "\n".join(f"- {h}" for h in hits[:6]), fids[:4]
    return "I could not find an answer to that in this case, and I do not guess.\n" + HELP, []
