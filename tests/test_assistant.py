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


def test_case_chat_answers_from_the_case_only():
    conn, cid, a, b = setup()
    ask = lambda q: A.answer_case(conn, cid, q)      # noqa: E731
    store.save_result(conn, FileResult(a, 27, "Consistent", "medium", {"C": .2}))
    assert "No bank statement has been imported" in ask("do the payments match the bank?")[0] and "Import the bank statement" in ask("what should I do next?")[0]
    bank(conn, cid)
    text, fids = ask("Do the payments match the bank?")
    assert "5,000" in text and a in fids
    name = store.get_file(conn, a).original_name
    assert "contradicted" in ask("Which file should I open first?")[0] and ask("Which file should I open first?")[1][0] == a
    assert ask(f"why is {name} flagged?")[0].startswith(name) and "Not decided yet" in ask("What is still pending?")[0]
    assert "was not found" in ask("find 9999999999")[0] and "do not guess" in ask("who won the cricket match")[0] and "I answer only" in ask("hello")[0]
    for q in A.CASE_QUESTIONS + ["any calls?", "how much money?", "is the custody log intact?"]:
        assert ask(q)[0]
    empty = store.create_case(conn, "Empty", "o")
    assert "no files yet" in A.answer_case(conn, empty, "summary")[0]


def test_chat_understands_hindi_typos_and_follow_ups():
    conn, cid, a, b = setup()
    store.save_result(conn, FileResult(a, 27, "Consistent", "medium", {"C": .2}))
    bank(conn, cid)
    ask = lambda q, last=None: A.answer_case(conn, cid, q, last)      # noqa: E731
    same = lambda x, y: ask(x)[0] == ask(y)[0]      # noqa: E731
    assert same("sabse pehle kaunsi file dekhu?", "which first") and same("ab kya karna hai", "what should i do next") and same("कितने पैसे", "how much money") and same("क्या बाकी है", "pending")
    assert same("sumary of the case", "summary of the case") and same("contradictons?", "contradictions?")
    n = store.get_file(conn, a).original_name
    assert ask("why?", [a, b])[0].startswith(n) and ask("explain the second one", [b, a])[0].startswith(n)
    text, fids = ask(f"compare {n} and {store.get_file(conn, b).original_name}")
    assert "compared with" in text and set(fids) == {a, b} and "Amount" in text
    assert "Nothing in this case is dated 3 Jan" in ask("what happened on 3 january")[0]
    assert len(A.suggest(conn, cid, [a, b], [])) == 3
