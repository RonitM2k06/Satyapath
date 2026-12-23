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

-- Seals of the custody log: each entry's hash includes the hash of the entry before it, so a later edit breaks the chain.
CREATE TABLE IF NOT EXISTS custody_seals (
    log_id INTEGER PRIMARY KEY,
    hash   TEXT NOT NULL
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

-- Dates and times read from the evidence, for the case timeline. day is NULL when only a time is shown (e.g. a chat marked TODAY).
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id  INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    page     INTEGER NOT NULL DEFAULT 1,
    day      TEXT,
    clock    TEXT,
    detail   TEXT,
    bbox_x   INTEGER,
    bbox_y   INTEGER,
    bbox_w   INTEGER,
    bbox_h   INTEGER
);

-- Bank statements and call records (CSV / Excel) imported into a case, and their rows.
CREATE TABLE IF NOT EXISTS record_files (
    record_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('bank','calls')),
    original_name TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    added_by      TEXT NOT NULL,
    added_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE IF NOT EXISTS records (
    row_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id INTEGER NOT NULL REFERENCES record_files(record_id) ON DELETE CASCADE,
    row_no    INTEGER NOT NULL,
    day       TEXT NOT NULL,
    clock     TEXT,
    ref       TEXT,
    amount    REAL,
    party     TEXT,
    other     TEXT,
    seconds   INTEGER,
    detail    TEXT
);

-- Text of each page, for comparing messages between cases.
CREATE TABLE IF NOT EXISTS page_text (
    file_id INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    page    INTEGER NOT NULL,
    text    TEXT NOT NULL,
    PRIMARY KEY (file_id, page)
);

-- Identifiers that an officer marked as not a suspect's (for example the victim's own number).
CREATE TABLE IF NOT EXISTS cleared_ids (
    kind      TEXT NOT NULL,
    value     TEXT NOT NULL,
    marked_by TEXT NOT NULL,
    marked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (kind, value)
);

-- The officer's decision on a contradiction between a file and other evidence.
CREATE TABLE IF NOT EXISTS conflict_reviews (
    case_id   INTEGER NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    file_id   INTEGER NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
    title     TEXT NOT NULL,
    decision  TEXT NOT NULL CHECK (decision IN ('accept','reject')),
    officer   TEXT NOT NULL,
    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (file_id, title)
);

CREATE INDEX IF NOT EXISTS idx_records_file   ON records(record_id);
CREATE INDEX IF NOT EXISTS idx_events_file    ON events(file_id);
CREATE INDEX IF NOT EXISTS idx_files_case     ON files(case_id);
CREATE INDEX IF NOT EXISTS idx_findings_file  ON findings(file_id);
CREATE INDEX IF NOT EXISTS idx_custody_file   ON custody_log(file_id);
CREATE INDEX IF NOT EXISTS idx_entities_value ON entities(kind, value);

-- Files that an officer removed from a case. The file and its results are gone; this record of it stays, with its custody log.
CREATE TABLE IF NOT EXISTS removed_files (
    removed_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id       INTEGER NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
    file_id       INTEGER NOT NULL,
    original_name TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    ingested_at   TEXT,
    removed_by    TEXT NOT NULL,
    removed_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    reason        TEXT NOT NULL,
    custody       TEXT NOT NULL  -- JSON: the file's custody log at the time
);
