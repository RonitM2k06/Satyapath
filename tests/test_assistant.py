"""Evidence assistant, sealed custody log and leads from a pasted message."""
from core import assistant as A, leads
from core.models import FileResult, Finding
from db import store
from test_crosscheck import bank, setup


def test_custody_chain_finds_an_edit_and_a_removed_entry():
    conn, cid, a, b = setup()
    ids = [store.log_custody(conn, f, "review", "o", d) for f, d in ((a, "1"), (b, "x"), (a, "2"), (a, "3"))]
    assert store.verify_custody(conn, a) == dict(ok=True, sealed=3, older=0, broken_at=None)
    conn.execute("UPDATE custody_log SET actor = 'someone else' WHERE log_id = ?", (ids[2],))
    assert store.verify_custody(conn, a)["broken_at"] == ids[2] and store.verify_custody(conn, b)["ok"]
    conn.execute("UPDATE custody_log SET actor = 'o' WHERE log_id = ?", (ids[2],))
    conn.execute("DELETE FROM custody_log WHERE log_id = ?", (ids[2],))
    assert store.verify_custody(conn, a)["broken_at"] == ids[3]


def test_entries_from_before_sealing_are_reported_not_failed():
    conn, _, a, _ = setup()
    conn.execute("INSERT INTO custody_log (file_id, action, actor) VALUES (?, 'ingest', 'o')", (a,))
    assert store.verify_custody(conn, a) == dict(ok=True, sealed=0, older=1, broken_at=None)
    store.log_custody(conn, a, "review", "o")
    assert store.verify_custody(conn, a) == dict(ok=True, sealed=1, older=1, broken_at=None)


def test_pasted_message():
    conn, cid, a, _ = setup()
    store.add_entity(conn, a, "phone", "9000000011")
    t = leads.from_text(conn, "Your KYC update is pending.\nPay Rs 500 to fake.help@demoupi or call +91 9000000011\nhttp://bit.ly/abc, https://example.com/x")
    assert ("phone", "9000000011", [cid]) in t["found"] and ("UPI", "fake.help@demoupi", []) in t["found"]
    assert [u for u, _ in t["urls"]] == ["http://bit.ly/abc", "https://example.com/x"] and t["urls"][0][1].startswith("Short link") and t["phrases"]


def test_assistant_uses_only_stored_results():
    conn, cid, a, _ = setup()
    assert "not been analysed" in A.answer(conn, a, "why?")
    store.save_result(conn, FileResult(a, 27, "Consistent", "medium", {"C": .2}))
    bank(conn, cid)
    assert "27 out of 100" in A.answer(conn, a, "Why is this file flagged?") and "does not match the bank records" in A.answer(conn, a, "Why is this file flagged?")
    assert "did not mark any edited area" in A.answer(conn, a, "Where are the edits?") and "contradicts" in A.answer(conn, a, "Where are the edits?")
    store.add_finding(conn, Finding(a, "B", "ela_region", .8, "[HIGH] Looks different.", 1, (5, 6, 70, 80)))
    assert "x=5, y=6" in A.answer(conn, a, "Where are the edits?") and "marked area" in A.answer(conn, a, "What should I check next?")
    assert "5,000" in A.answer(conn, a, "does it match the bank?") and "SHA-256" in A.answer(conn, a, "hash?") and "I can explain" in A.answer(conn, a, "hello")
