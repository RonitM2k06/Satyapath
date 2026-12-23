"""SQLite access layer: plain functions, no ORM. Each takes an open connection."""
from __future__ import annotations

import json
import hashlib
import sqlite3
from pathlib import Path
from typing import Optional

from core.models import Case, EvidenceFile, FileResult, Finding, Review

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open a connection (rows as sqlite3.Row, FKs on) and ensure the schema exists."""
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


# ---- cases -----------------------------------------------------------------
def create_case(conn, title: str, officer_name: str) -> int:
    cur = conn.execute("INSERT INTO cases (title, officer_name) VALUES (?, ?)", (title, officer_name))
    conn.commit()
    return cur.lastrowid


def _case(row) -> Case:
    return Case(row["case_id"], row["title"], row["officer_name"], row["created_at"])


def get_case(conn, case_id: int) -> Optional[Case]:
    row = conn.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
    return _case(row) if row else None


def list_cases(conn) -> list[Case]:
    return [_case(r) for r in conn.execute("SELECT * FROM cases ORDER BY case_id DESC")]


# ---- files -----------------------------------------------------------------
def add_file(conn, f: EvidenceFile) -> int:
    cur = conn.execute(
        "INSERT INTO files (case_id, original_name, sha256, working_path, mime, pages) VALUES (?,?,?,?,?,?)",
        (f.case_id, f.original_name, f.sha256, f.working_path, f.mime, f.pages),
    )
    conn.commit()
    return cur.lastrowid


def _file(row) -> EvidenceFile:
    return EvidenceFile(row["file_id"], row["case_id"], row["original_name"], row["sha256"],
                        row["working_path"], row["mime"], row["pages"], row["ingested_at"])


def get_file(conn, file_id: int) -> Optional[EvidenceFile]:
    row = conn.execute("SELECT * FROM files WHERE file_id = ?", (file_id,)).fetchone()
    return _file(row) if row else None


def list_files(conn, case_id: int) -> list[EvidenceFile]:
    return [_file(r) for r in conn.execute("SELECT * FROM files WHERE case_id = ? ORDER BY file_id", (case_id,))]


# ---- custody log -----------------------------------------------------------
def log_custody(conn, file_id: int, action: str, actor: str, details: str = "") -> int:
    cur = conn.execute(
        "INSERT INTO custody_log (file_id, action, actor, details) VALUES (?,?,?,?)",
        (file_id, action, actor, details),
    )
    # inside the same transaction, so that two writers cannot seal on top of the same entry
    row = conn.execute("SELECT * FROM custody_log WHERE log_id = ?", (cur.lastrowid,)).fetchone()
    prev = conn.execute("SELECT s.hash FROM custody_log c JOIN custody_seals s USING (log_id) WHERE c.file_id = ? AND c.log_id < ? ORDER BY c.log_id DESC LIMIT 1", (file_id, cur.lastrowid)).fetchone()
    conn.execute("INSERT OR REPLACE INTO custody_seals (log_id, hash) VALUES (?,?)", (cur.lastrowid, _seal(prev["hash"] if prev else "", row)))
    conn.commit()
    return cur.lastrowid


def _seal(prev: str, row) -> str:
    return hashlib.sha256(json.dumps([prev, *(row[k] for k in ("log_id", "file_id", "action", "actor", "timestamp", "details"))], ensure_ascii=False).encode("utf-8")).hexdigest()


def verify_custody(conn, file_id: int) -> dict:
    """{ok, sealed, older, broken_at}. Entries written before sealing existed are counted as `older`. Someone who can rewrite the whole
    database could also rewrite the seals, and a removed last entry leaves no gap: this finds edits, not every possible attack."""
    prev, sealed, older = "", 0, 0
    for row in conn.execute("SELECT c.*, s.hash AS seal FROM custody_log c LEFT JOIN custody_seals s USING (log_id) WHERE c.file_id = ? ORDER BY c.log_id", (file_id,)):
        if row["seal"] is None and not sealed:
            older += 1
            continue
        if row["seal"] != _seal(prev, row):
            return dict(ok=False, sealed=sealed, older=older, broken_at=row["log_id"])
        prev, sealed = row["seal"], sealed + 1
    return dict(ok=True, sealed=sealed, older=older, broken_at=None)


def get_custody_log(conn, file_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM custody_log WHERE file_id = ? ORDER BY log_id", (file_id,))
    return [dict(r) for r in rows]


# ---- findings --------------------------------------------------------------
def add_finding(conn, f: Finding) -> int:
    x, y, w, h = f.bbox if f.bbox else (None, None, None, None)
    cur = conn.execute(
        "INSERT INTO findings (file_id, page, module, type, score, bbox_x, bbox_y, bbox_w, bbox_h, reason, evidence_ref)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (f.file_id, f.page, f.module, f.type, f.score, x, y, w, h, f.reason, f.evidence_ref),
    )
    conn.commit()
    return cur.lastrowid


def _finding(row) -> Finding:
    bbox = None if row["bbox_x"] is None else (row["bbox_x"], row["bbox_y"], row["bbox_w"], row["bbox_h"])
    return Finding(file_id=row["file_id"], module=row["module"], type=row["type"], score=row["score"],
                   reason=row["reason"] or "", page=row["page"], bbox=bbox,
                   evidence_ref=row["evidence_ref"] or "", finding_id=row["finding_id"])


def get_finding(conn, finding_id: int) -> Optional[Finding]:
    row = conn.execute("SELECT * FROM findings WHERE finding_id = ?", (finding_id,)).fetchone()
    return _finding(row) if row else None


def list_findings(conn, file_id: int, module: Optional[str] = None) -> list[Finding]:
    sql, args = "SELECT * FROM findings WHERE file_id = ?", [file_id]
    if module:
        sql += " AND module = ?"
        args.append(module)
    return [_finding(r) for r in conn.execute(sql + " ORDER BY score DESC, finding_id", args)]


def clear_findings(conn, file_id: int, module: Optional[str] = None) -> None:
    """Remove findings for a file (e.g. before re-analysis); only one module's if `module` is given."""
    if module:
        conn.execute("DELETE FROM findings WHERE file_id = ? AND module = ?", (file_id, module))
    else:
        conn.execute("DELETE FROM findings WHERE file_id = ?", (file_id,))
    conn.commit()


# ---- results ---------------------------------------------------------------
def save_result(conn, r: FileResult) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO results (file_id, score, verdict, confidence, module_scores) VALUES (?,?,?,?,?)",
        (r.file_id, r.score, r.verdict, r.confidence, json.dumps(r.module_scores)),
    )
    conn.commit()


def get_result(conn, file_id: int) -> Optional[FileResult]:
    row = conn.execute("SELECT * FROM results WHERE file_id = ?", (file_id,)).fetchone()
    if not row:
        return None
    return FileResult(row["file_id"], row["score"], row["verdict"], row["confidence"] or "",
                      json.loads(row["module_scores"] or "{}"), list_findings(conn, file_id))


def list_results(conn, case_id: int) -> list[FileResult]:
    """Results for a case sorted by score, worst first (triage order)."""
    rows = conn.execute(
        "SELECT r.file_id FROM results r JOIN files f ON f.file_id = r.file_id"
        " WHERE f.case_id = ? ORDER BY r.score DESC", (case_id,))
    return [get_result(conn, r["file_id"]) for r in rows]


# ---- reviews ---------------------------------------------------------------
def add_review(conn, r: Review) -> int:
    cur = conn.execute(
        "INSERT INTO reviews (finding_id, officer, decision, note) VALUES (?,?,?,?)",
        (r.finding_id, r.officer, r.decision, r.note),
    )
    conn.commit()
    return cur.lastrowid


def list_reviews(conn, finding_id: int) -> list[Review]:
    rows = conn.execute("SELECT * FROM reviews WHERE finding_id = ? ORDER BY review_id", (finding_id,))
    return [Review(r["finding_id"], r["officer"], r["decision"], r["note"] or "", r["review_id"], r["timestamp"])
            for r in rows]


# ---- entities --------------------------------------------------------------
def add_entity(conn, file_id: int, kind: str, value: str, page: int = 1, bbox=None) -> int:
    x, y, w, h = bbox if bbox else (None, None, None, None)
    cur = conn.execute(
        "INSERT INTO entities (file_id, page, kind, value, bbox_x, bbox_y, bbox_w, bbox_h) VALUES (?,?,?,?,?,?,?,?)",
        (file_id, page, kind, value, x, y, w, h),
    )
    conn.commit()
    return cur.lastrowid


def clear_entities(conn, file_id: int) -> None:
    conn.execute("DELETE FROM entities WHERE file_id = ?", (file_id,))
    conn.commit()


def list_entities(conn, file_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM entities WHERE file_id = ? ORDER BY entity_id", (file_id,))]


# ---- timeline events -------------------------------------------------------
def add_event(conn, file_id: int, page: int, day: Optional[str], clock: Optional[str], detail: str = "", bbox=None) -> int:
    x, y, w, h = (int(v) for v in bbox) if bbox else (None, None, None, None)
    cur = conn.execute(
        "INSERT INTO events (file_id, page, day, clock, detail, bbox_x, bbox_y, bbox_w, bbox_h) VALUES (?,?,?,?,?,?,?,?,?)",
        (file_id, page, day, clock, detail, x, y, w, h),
    )
    conn.commit()
    return cur.lastrowid


def clear_events(conn, file_id: int) -> None:
    conn.execute("DELETE FROM events WHERE file_id = ?", (file_id,))
    conn.commit()


def list_events(conn, file_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM events WHERE file_id = ? ORDER BY event_id", (file_id,))]


# ---- decisions on contradictions -------------------------------------------
def save_conflict_review(conn, case_id: int, file_id: int, title: str, decision: str, officer: str) -> None:
    conn.execute("INSERT OR REPLACE INTO conflict_reviews (case_id, file_id, title, decision, officer) VALUES (?,?,?,?,?)", (case_id, file_id, title, decision, officer))
    conn.commit()


def list_conflict_reviews(conn, case_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM conflict_reviews WHERE case_id = ?", (case_id,))]


# ---- links between cases ---------------------------------------------------
def save_page_text(conn, file_id: int, page: int, text: str) -> None:
    conn.execute("INSERT OR REPLACE INTO page_text (file_id, page, text) VALUES (?,?,?)", (file_id, page, text))
    conn.commit()


def list_page_text(conn, case_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT t.*, f.mime, f.original_name FROM page_text t JOIN files f ON f.file_id = t.file_id WHERE f.case_id = ? ORDER BY t.file_id, t.page", (case_id,))]


def clear_identifier(conn, kind: str, value: str, actor: str) -> None:
    conn.execute("INSERT OR IGNORE INTO cleared_ids (kind, value, marked_by) VALUES (?,?,?)", (kind, value, actor))
    conn.commit()


def unclear_identifier(conn, kind: str, value: str) -> None:
    conn.execute("DELETE FROM cleared_ids WHERE kind = ? AND value = ?", (kind, value))
    conn.commit()


def list_cleared(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM cleared_ids ORDER BY marked_at DESC")]


# ---- bank statements and call records -------------------------------------
_REC = ("row_no", "day", "clock", "ref", "amount", "party", "other", "seconds", "detail")


def add_record_file(conn, case_id: int, kind: str, name: str, sha256: str, actor: str, rows: list[dict]) -> int:
    """The file and all its rows, or nothing if a row fails."""
    with conn:
        rid = conn.execute("INSERT INTO record_files (case_id, kind, original_name, sha256, added_by) VALUES (?,?,?,?,?)",
                           (case_id, kind, name, sha256, actor)).lastrowid
        conn.executemany(f"INSERT INTO records (record_id, {', '.join(_REC)}) VALUES (?{',?' * len(_REC)})",
                         [(rid, *(r[k] for k in _REC)) for r in rows])
    return rid


def list_record_files(conn, case_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT f.*, COUNT(r.row_id) AS n, MIN(r.day) AS first_day, MAX(r.day) AS last_day FROM record_files f"
        " LEFT JOIN records r ON r.record_id = f.record_id WHERE f.case_id = ? GROUP BY f.record_id ORDER BY f.record_id", (case_id,))]


def list_records(conn, case_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT r.*, f.kind, f.original_name AS source FROM records r JOIN record_files f ON f.record_id = r.record_id"
        " WHERE f.case_id = ? ORDER BY r.day, r.clock, r.row_id", (case_id,))]


def delete_record_file(conn, record_id: int) -> None:
    conn.execute("DELETE FROM record_files WHERE record_id = ?", (record_id,))
    conn.commit()


def entity_links(conn, case_id: int) -> list[dict]:
    """Entities (kind, value) that appear in 2+ files of the case, with the file ids."""
    rows = conn.execute(
        "SELECT e.kind, e.value, GROUP_CONCAT(DISTINCT e.file_id) AS file_ids, COUNT(DISTINCT e.file_id) AS n"
        " FROM entities e JOIN files f ON f.file_id = e.file_id WHERE f.case_id = ?"
        " GROUP BY e.kind, e.value HAVING n > 1 ORDER BY n DESC", (case_id,))
    return [{"kind": r["kind"], "value": r["value"], "file_ids": [int(i) for i in r["file_ids"].split(",")]}
            for r in rows]


# ---- case-level queries used by the UI and reports ---------------------------
def list_reviews_for_file(conn, file_id: int) -> list[Review]:
    rows = conn.execute(
        "SELECT r.* FROM reviews r JOIN findings f ON f.finding_id = r.finding_id WHERE f.file_id = ?"
        " ORDER BY r.review_id", (file_id,))
    return [Review(r["finding_id"], r["officer"], r["decision"], r["note"] or "", r["review_id"], r["timestamp"])
            for r in rows]


def list_entities_for_case(conn, case_id: int) -> list[dict]:
    rows = conn.execute(
        "SELECT e.*, f.original_name FROM entities e JOIN files f ON f.file_id = e.file_id"
        " WHERE f.case_id = ? ORDER BY e.kind, e.value, e.file_id", (case_id,))
    return [dict(r) for r in rows]


def remove_file(conn, file_id: int, actor: str, reason: str) -> bool:
    """Take a file and its results out of its case. What it was, its hash, its custody log, who removed it and why are kept in removed_files.
    Returns whether another entry still uses the same working copy on disk."""
    f = get_file(conn, file_id)
    if not f:
        raise ValueError(f"no file {file_id}")
    if not (reason or "").strip():
        raise ValueError("a reason is needed")
    with conn:                                      # both or neither
        conn.execute("INSERT INTO removed_files (case_id, file_id, original_name, sha256, ingested_at, removed_by, reason, custody) VALUES (?,?,?,?,?,?,?,?)",
                     (f.case_id, file_id, f.original_name, f.sha256, f.ingested_at, actor, reason.strip(), json.dumps(get_custody_log(conn, file_id), ensure_ascii=False)))
        conn.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
    return conn.execute("SELECT 1 FROM files WHERE working_path = ? LIMIT 1", (f.working_path,)).fetchone() is not None


def list_removed(conn, case_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM removed_files WHERE case_id = ? ORDER BY removed_id DESC", (case_id,))]


def delete_case(conn, case_id: int) -> None:
    conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
    conn.commit()


def update_finding(conn, finding_id: int, *, score: Optional[float] = None, reason: Optional[str] = None,
                   type: Optional[str] = None) -> None:
    """Change a finding in place (used when a later module explains an earlier one away; nothing is deleted)."""
    sets, args = [], []
    for col, v in (("score", score), ("reason", reason), ("type", type)):
        if v is not None:
            sets.append(f"{col} = ?")
            args.append(v)
    if sets:
        conn.execute(f"UPDATE findings SET {', '.join(sets)} WHERE finding_id = ?", (*args, finding_id))
        conn.commit()
