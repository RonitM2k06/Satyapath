"""Case timeline: reading dates and times, ordering, and contradictions between files."""
from datetime import date

import pytest

from core import timeline as TL
from core.models import EvidenceFile
from core.text import Word, to_lines
from db import store


def lines(*rows):
    """One Word per token, one line per row, 40 px apart starting at y=100."""
    out = []
    for i, r in enumerate(rows):
        x = 20
        for w in r.split():
            out.append(Word(w, 95.0, (x, 100 + 40 * i, 10 * len(w), 20), (i, 0, 0)))
            x += 10 * len(w) + 8
    return to_lines(out)


def when(*rows):
    return [(d, c) for d, c, _, _ in TL.page_events(lines(*rows))]


@pytest.mark.parametrize("line,expect", [
    ("22 Dec 2026, 12:54 pm", ("2026-12-22", "12:54")),
    ("25 Dec 2026 at 03:47 AM", ("2026-12-25", "03:47")),
    ("14/12/2026 07:23 PM", ("2026-12-14", "19:23")),
    ("12:05 am on 1 Jan 2027", ("2027-01-01", "00:05")),
    ("Paid 2026-12-20 18:30", ("2026-12-20", "18:30")),
    ("Dec 21, 2026 9:05 AM", ("2026-12-21", "09:05")),
    ("Date: 13/01/2025", ("2025-01-13", None)),
])
def test_formats(line, expect):
    assert when(line) == [expect]


def test_not_times():
    assert when("Ratio 16:95 and Rs 12.50 ref 680128713732") == []


def test_chat_date_header_dates_the_messages_below_and_today_does_not():
    got = TL.page_events(lines("21 December 2026", "Send the money", "10:42 AM", "Done", "10:51 AM", "TODAY", "Hello", "9:00 AM"))
    assert [(d, c, t) for d, c, t, _ in got] == [("2026-12-21", "10:42", "Send the money"), ("2026-12-21", "10:51", "Done"), (None, "09:00", "Hello")]


def test_status_bar_clock_ignored():
    assert when("12:57", *["text"] * 60, "22 Dec 2026, 12:54 pm") == [("2026-12-22", "12:54")]


@pytest.fixture
def conn():
    c = store.connect()
    yield c
    c.close()


def add(conn, cid, name, day, clock=None, **ents):
    fid = store.add_file(conn, EvidenceFile(None, cid, name, name, name, "image/jpeg", 1))
    if day:
        store.add_event(conn, fid, 1, day, clock, name, (1, 2, 3, 4))
    for k, vs in ents.items():
        for v in vs:
            store.add_entity(conn, fid, k, v)
    return fid


def test_order_and_silent(conn):
    cid = store.create_case(conn, "t", "o")
    add(conn, cid, "late", "2026-01-02", "09:00")
    add(conn, cid, "early", "2026-01-01", "23:00")
    add(conn, cid, "noon", "2026-01-02", "12:00")
    add(conn, cid, "none", None)
    tl = TL.build(conn, cid)
    assert [e.file_name for e in tl["dated"]] == ["early", "late", "noon"]
    assert [f.original_name for f in tl["silent"]] == ["none"]


def test_conflicts(conn):
    cid = store.create_case(conn, "t", "o")
    u = ["123456789012"]
    a = add(conn, cid, "a", "2026-01-01", txn=u, amount=["5000.00"])
    b = add(conn, cid, "b", "2026-01-01", txn=u, amount=["50000.00"])
    tl = TL.build(conn, cid)
    got = TL.conflicts(tl)
    assert [(x.kind, x.file_ids) for x in got] == [("ref_amounts", [a, b])]
    assert "₹50,000" in got[0].detail
    assert [x.kind for x in TL.conflicts(tl, date(2025, 12, 31))] == ["ref_amounts", "after_report", "after_report"]


def test_agreeing_files_and_statements_do_not_conflict(conn):
    cid = store.create_case(conn, "t", "o")
    add(conn, cid, "a", "2026-01-01", txn=["123456789012"], amount=["5000.00"])
    add(conn, cid, "same", "2026-01-01", txn=["123456789012"], amount=["5000.00", "10.00"])
    add(conn, cid, "statement", "2026-02-01", txn=["123456789012", "999999999999"], amount=["7.00"])
    assert TL.conflicts(TL.build(conn, cid)) == []


def test_future_date(conn):
    cid = store.create_case(conn, "t", "o")
    add(conn, cid, "f", "2099-01-01")
    assert [x.kind for x in TL.conflicts(TL.build(conn, cid))] == ["future"]
