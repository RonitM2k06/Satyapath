"""Bank statements and call records: reading, column guessing, and comparison with the documents."""
import io

import pytest

from core import records as R
from core import timeline as TL
from core.models import EvidenceFile
from db import store

U = "123456789012"
BANK = b'''Demo Bank,,,,
Statement period,01/01/2026 to 31/01/2026,,,

Txn Date,Narration,UTR / Ref No,Debit,Credit
02/01/2026,UPI/x@demoupi,111111111111,"1,200.00",
05-Jan-2026,UPI/y@demoupi,123456789012,,"5,000.00"
30/01/2026,NEFT 222222222222,-,10.00,
,Total,,"1,210.00","5,000.00"
'''
CDR = b"Calling No,Called No,Date,Time,Dur(s),Call Type\n919000000001,09000000002,05-Jan-2026,10:49:02,74,Voice\n9000000003,9000000002,06/01/2026,09:00:00,00:01:05,SMS\n"


def load(data, name="a.csv"):
    t = R.read_table(name, data)
    k = R.guess_kind(t.columns)
    return k, *R.parse(t, k, R.guess_columns(t.columns, k))


@pytest.fixture
def conn():
    c = store.connect()
    yield c
    c.close()


def doc(conn, cid, name, day=None, clock=None, **ents):
    fid = store.add_file(conn, EvidenceFile(None, cid, name, name, name, "image/jpeg", 1))
    if day:
        store.add_event(conn, fid, 1, day, clock, name)
    for k, vs in ents.items():
        for v in vs:
            store.add_entity(conn, fid, k, v)
    return fid


def status(conn, cid):
    return {m.file_id: m.status for m in R.match_payments(conn, cid, TL.build(conn, cid))}


def test_bank_statement():
    kind, rows, warn = load(BANK)
    assert kind == "bank"
    assert [(r["day"], r["ref"], r["amount"], r["detail"]) for r in rows] == [
        ("2026-01-02", "111111111111", 1200.0, "out"), ("2026-01-05", U, 5000.0, "in"), ("2026-01-30", "222222222222", 10.0, "out")]
    assert warn == ["1 row(s) without a readable date were left out."]


def test_call_records():
    kind, rows, _ = load(CDR)
    assert kind == "calls"
    assert [(r["day"], r["clock"], r["party"], r["other"], r["seconds"]) for r in rows] == [
        ("2026-01-05", "10:49", "9000000001", "9000000002", 74), ("2026-01-06", "09:00", "9000000003", "9000000002", 65)]


def test_excel_and_rounded_utr():
    openpyxl = pytest.importorskip("openpyxl")
    from datetime import datetime
    wb = openpyxl.Workbook()
    for row in (["Bank"], ["Date", "UTR", "Amount"], [datetime(2026, 1, 5, 10, 51), 123456789012, 5000], [datetime(2026, 1, 6), "6.35204E+11", 7]):
        wb.active.append(row)
    b = io.BytesIO()
    wb.save(b)
    _, rows, warn = load(b.getvalue(), "a.xlsx")
    assert [(r["day"], r["clock"], r["ref"], r["amount"]) for r in rows] == [("2026-01-05", "10:51", U, 5000.0), ("2026-01-06", None, "", 7.0)]
    assert "rounded by Excel" in warn[0]


@pytest.mark.parametrize("data,name", [(b"", "a.csv"), (b"hello\nworld", "a.csv"), (b"x", "a.xls"), (b"x", "a.xlsx")])
def test_bad_files_give_a_message(data, name):
    with pytest.raises(R.RecordError):
        R.read_table(name, data)


def test_missing_column_is_named():
    t = R.read_table("a.csv", BANK)
    with pytest.raises(R.RecordError, match="UTR"):
        R.parse(t, "bank", {"date": "Txn Date", "credit": "Credit"})


def test_matching(conn):
    cid = store.create_case(conn, "t", "o")
    same = doc(conn, cid, "same", "2026-01-05", txn=[U], amount=["5000.00"])
    edited = doc(conn, cid, "edited", "2026-01-05", txn=[U], amount=["50000.00"])
    wrong_day = doc(conn, cid, "day", "2026-01-07", txn=[U], amount=["5000.00"])
    fake = doc(conn, cid, "fake", "2026-01-10", txn=["999999999999"], amount=["1.00"])
    outside = doc(conn, cid, "outside", "2026-03-10", txn=["888888888888"])
    unread = doc(conn, cid, "unread", "2026-01-05", txn=[U])
    assert status(conn, cid) == {}                       # no records imported: nothing is claimed
    k, rows, _ = load(BANK)
    R.save(conn, cid, "b.csv", BANK, k, rows, "o")
    assert status(conn, cid) == {same: "agree", edited: "differ", wrong_day: "differ", fake: "missing", outside: "unclear", unread: "unclear"}
    with pytest.raises(R.RecordError, match="already"):
        R.save(conn, cid, "b.csv", BANK, k, rows, "o")


def test_calls_near_payment_and_links(conn):
    cid = store.create_case(conn, "t", "o")
    doc(conn, cid, "receipt", "2026-01-05", "10:51", txn=[U], amount=["5000.00"])
    doc(conn, cid, "complaint", phone=["9000000001"])
    k, rows, _ = load(CDR)
    R.save(conn, cid, "c.csv", CDR, k, rows, "o")
    tl = TL.build(conn, cid)
    assert [(r["party"], r["gap"]) for r in R.calls_near_payments(conn, cid, tl)] == [("9000000001", -2)]
    first = R.call_summary(conn, cid, tl)[0]
    assert (first["number"], first["files"]) == ("9000000001", ["complaint"])
    assert [r["party"] for r in R.timeline_rows(conn, cid, tl)] == ["9000000001"]


def test_removing_a_file_removes_its_rows(conn):
    cid = store.create_case(conn, "t", "o")
    k, rows, _ = load(CDR)
    rid = R.save(conn, cid, "c.csv", CDR, k, rows, "o")
    store.delete_record_file(conn, rid)
    assert store.list_records(conn, cid) == []
