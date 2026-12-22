"""Evidence assistant: answers an officer's questions about one file, only from the results stored for it. Fixed rules, no language model, so it cannot invent facts."""
from __future__ import annotations

import re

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
