"""One conclusion per file from its own checks and the other evidence."""
from core import crosscheck as X
from core.models import EvidenceFile
from db import store

U = "123456789012"


def setup():
    conn = store.connect()
    cid = store.create_case(conn, "t", "o")
    ids = []
    for name, amount in (("receipt", "50000.00"), ("advice", "5000.00")):
        fid = store.add_file(conn, EvidenceFile(None, cid, name, name, name, "image/jpeg", 1))
        store.add_event(conn, fid, 1, "2026-01-05", None, "")
        store.add_entity(conn, fid, "txn", U)
        store.add_entity(conn, fid, "amount", amount)
        ids.append(fid)
    return conn, cid, *ids


def bank(conn, cid, amount=5000.0):
    row = dict(row_no=1, day="2026-01-05", clock=None, ref=U, amount=amount, party="", other="", seconds=None, detail="in")
    store.add_record_file(conn, cid, "bank", "b.csv", "1", "o", [row])


def test_without_bank_records_both_sides_are_in_question():
    conn, cid, receipt, advice = setup()
    assert set(X.conflicts(conn, cid)) == {receipt, advice}


def test_the_bank_clears_the_file_that_agrees_with_it():
    conn, cid, receipt, advice = setup()
    bank(conn, cid)
    c = X.conflicts(conn, cid)
    assert set(c) == {receipt} and X.verdict("Consistent", c[receipt]) == "Contradicted" and X.verdict("Consistent", c.get(advice)) == "Consistent"


def test_explained_restores_the_own_verdict_and_confirmed_keeps_it():
    conn, cid, receipt, _ = setup()
    bank(conn, cid)
    titles = [x["title"] for x in X.conflicts(conn, cid)[receipt]]
    for t in titles:
        X.decide(conn, cid, receipt, t, "reject", "o")
    assert X.verdict("Consistent", X.conflicts(conn, cid)[receipt]) == "Consistent"
    X.decide(conn, cid, receipt, titles[0], "accept", "o")
    assert X.verdict("Consistent", X.conflicts(conn, cid)[receipt]) == "Contradicted"
