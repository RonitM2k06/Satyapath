"""Links between cases: identifiers, wording, copies of a case, and what must not link."""
import pytest

from core import leads as L
from core.models import EvidenceFile
from db import store


@pytest.fixture
def conn():
    c = store.connect()
    yield c
    c.close()


def case(conn, title, text="", mime="image/jpeg", sha=None, **ents):
    cid = store.create_case(conn, title, "o")
    fid = store.add_file(conn, EvidenceFile(None, cid, title + ".jpg", sha or title, title, mime, 1))
    for k, vs in ents.items():
        for v in vs:
            store.add_entity(conn, fid, k, v)
    if text:
        store.save_page_text(conn, fid, 1, text)
    return cid


def test_shared_identifiers_link_and_rank(conn):
    a = case(conn, "a", phone=["9000000001"], UPI=["x@demo"])
    b = case(conn, "b", phone=["9000000001"], account=["123456789"])
    d = case(conn, "d", phone=["9000000001"], account=["123456789"])
    e = case(conn, "e", phone=["9000000009"])
    r = L.analyse(conn)
    assert r["groups"] == [[a, b, d]] and e not in r["groups"][0]
    assert [(l.value, l.cases) for l in r["leads"]] == [("9000000001", [a, b, d]), ("123456789", [b, d])]
    assert L.describe(r["links"][0]) == ["Same phone number: 9000000001"]


def test_masked_accounts_amounts_and_references_do_not_link(conn):
    for t in "ab":
        case(conn, t, account=["XXXX1234"], amount=["500.00"], txn=["123456789012"], date=["2026-01-01"])
    assert L.analyse(conn)["links"] == []


MSG = "You are selected for the job\nPay the refundable fee of Rs 4,500 before 6 PM\nYour slot will be cancelled otherwise"


def test_wording_links_despite_ocr_errors_and_other_amounts(conn):
    a = case(conn, "a", MSG)
    b = case(conn, "b", "Hello\nPay the refundable fee of Rs 900 before 7 PM\nYour s1ot will be canceled otherwise")
    case(conn, "c", "Can we meet tomorrow at the office\nPlease bring the signed papers with you")
    x, = L.analyse(conn)["links"]
    assert (x.a, x.b, x.strong, len(x.wording)) == (a, b, False, 2)


def test_one_line_or_a_letter_is_not_enough(conn):
    case(conn, "a", MSG)
    case(conn, "b", "Your slot will be cancelled otherwise")
    case(conn, "c", MSG, mime="application/pdf")
    assert L.analyse(conn)["links"] == []


def test_cleared_identifier_is_ignored_and_can_come_back(conn):
    case(conn, "a", phone=["9000000001"])
    case(conn, "b", phone=["9000000001"])
    store.clear_identifier(conn, "phone", "9000000001", "o")
    r = L.analyse(conn)
    assert r["links"] == [] and r["cleared"][0]["marked_by"] == "o"
    store.unclear_identifier(conn, "phone", "9000000001")
    assert len(L.analyse(conn)["links"]) == 1


def test_a_case_entered_twice_is_not_a_link(conn):
    ids = []
    for t in ("one", "two"):
        cid = store.create_case(conn, t, "o")
        for s in ("s1", "s2"):
            store.add_entity(conn, store.add_file(conn, EvidenceFile(None, cid, s, s, s, "image/jpeg", 1)), "phone", "9000000001")
        ids.append(cid)
    r = L.analyse(conn)
    assert r["links"] == [] and r["copies"] == {ids[0]: ids[1]}


def test_call_records_and_bank_narrations_count(conn):
    a = case(conn, "a", phone=["9000000001"], UPI=["x.y@demo"])
    b = case(conn, "b")
    row = dict(row_no=1, day="2026-01-01", clock=None, ref="", amount=None, other="", seconds=None, detail="")
    store.add_record_file(conn, b, "calls", "c.csv", "1", "o", [dict(row, party="9000000001", other="9000000002")])
    store.add_record_file(conn, b, "bank", "b.csv", "2", "o", [dict(row, party="UPI/X.Y@demo")])
    r = L.analyse(conn)
    assert {l.value for l in r["leads"]} == {"9000000001", "x.y@demo"} and r["groups"] == [[a, b]]
