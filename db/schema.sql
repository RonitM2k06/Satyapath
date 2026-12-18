PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS cases (
    case_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    officer_name TEXT NOT NULL,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS files (
    file_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    working_path  TEXT NOT NULL,
    mime          TEXT,
    pages         INTEGER NOT NULL DEFAULT 1,
    ingested_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS custody_log (
    log_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id   INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    action    TEXT NOT NULL CHECK (action IN ('ingest','analyse','review','export')),
    actor     TEXT NOT NULL,
    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    details   TEXT
);

CREATE TABLE IF NOT EXISTS findings (
    finding_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id      INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    page         INTEGER NOT NULL DEFAULT 1,
    module       TEXT NOT NULL CHECK (module IN ('A','B','C','D')),
    type         TEXT NOT NULL,
    score        REAL NOT NULL CHECK (score >= 0 AND score <= 1),
    bbox_x       INTEGER,
    bbox_y       INTEGER,
    bbox_w       INTEGER,
    bbox_h       INTEGER,
    reason       TEXT,
    evidence_ref TEXT
);

CREATE TABLE IF NOT EXISTS results (
    file_id       INTEGER PRIMARY KEY REFERENCES files(file_id) ON DELETE CASCADE,
    score         REAL NOT NULL CHECK (score >= 0 AND score <= 100),
    verdict       TEXT NOT NULL,
    confidence    TEXT,
    module_scores TEXT  -- JSON
);

CREATE TABLE IF NOT EXISTS reviews (
    review_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    finding_id INTEGER NOT NULL REFERENCES findings(finding_id) ON DELETE CASCADE,
    officer    TEXT NOT NULL,
    decision   TEXT NOT NULL CHECK (decision IN ('accept','reject','correct')),
    note       TEXT,
    timestamp  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS entities (
    entity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id   INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    page      INTEGER NOT NULL DEFAULT 1,
    kind      TEXT NOT NULL CHECK (kind IN ('UPI','IFSC','phone','amount','date','txn','account')),
    value     TEXT NOT NULL,
    bbox_x    INTEGER,
    bbox_y    INTEGER,
    bbox_w    INTEGER,
    bbox_h    INTEGER
);

CREATE INDEX IF NOT EXISTS idx_files_case     ON files(case_id);
CREATE INDEX IF NOT EXISTS idx_findings_file  ON findings(file_id);
CREATE INDEX IF NOT EXISTS idx_custody_file   ON custody_log(file_id);
CREATE INDEX IF NOT EXISTS idx_entities_value ON entities(kind, value);
