"""One conclusion per file: what its own checks say, and whether other evidence of the case contradicts it.
The tampering score stays as it is. A contradiction is shown beside it, because an edited image can look perfectly clean."""
from __future__ import annotations

import json

from core import records, timeline
from db import store

CONTRADICTED = "Contradicted"


def conflicts(conn, case_id: int, tl: dict | None = None) -> dict[int, list[dict]]:
    """{file_id: [{'title', 'detail', 'decision', 'officer'}]}. decision: None (open), 'accept' (confirmed) or 'reject' (explained)."""
    tl = tl or timeline.build(conn, case_id)
    matches = records.match_payments(conn, case_id, tl)
    cleared = {m.file_id for m in matches if m.status == "agree"}          # the bank confirms this file: the other one is in question
    done = {(d["file_id"], d["title"]): d for d in store.list_conflict_reviews(conn, case_id)}
    out: dict[int, list[dict]] = {}
    for x in records.as_conflicts(matches) + [k for k in timeline.conflicts(tl) if k.kind.startswith("ref_")]:
        for fid in x.file_ids:
            if x.kind in ("ref_amounts", "ref_dates") and fid in cleared:
                continue
            d = done.get((fid, x.title))
            out.setdefault(fid, []).append(dict(title=x.title, detail=x.detail, decision=d["decision"] if d else None, officer=d["officer"] if d else None))
    return out


def standing(items: list[dict] | None) -> list[dict]:
    """Contradictions that the officer has not explained away."""
    return [x for x in items or [] if x["decision"] != "reject"]


def verdict(own: str, items: list[dict] | None) -> str:
    return CONTRADICTED if standing(items) else own


def decide(conn, case_id: int, file_id: int, title: str, decision: str, officer: str) -> None:
    if decision not in ("accept", "reject"):
        raise ValueError(decision)
    store.save_conflict_review(conn, case_id, file_id, title, decision, officer)
    store.log_custody(conn, file_id, "review", officer, json.dumps({"finding_id": "contradiction", "decision": "confirmed" if decision == "accept" else "explained", "note": title}))
