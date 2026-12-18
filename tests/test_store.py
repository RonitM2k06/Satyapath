import pytest

from core.models import EvidenceFile, FileResult, Finding, Review
from db import store


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    yield c
    c.close()


@pytest.fixture
def file_id(conn):
    case_id = store.create_case(conn, "Case 1", "Insp. Rao")
    return store.add_file(conn, EvidenceFile(case_id=case_id, original_name="a.jpg", sha256="ab" * 32,
                                             working_path="w/a.jpg", mime="image/jpeg", pages=1))


def test_case_roundtrip(conn):
    cid = store.create_case(conn, "Fraud ring", "Insp. Rao")
    c = store.get_case(conn, cid)
    assert (c.title, c.officer_name) == ("Fraud ring", "Insp. Rao") and c.created_at
    assert [x.case_id for x in store.list_cases(conn)] == [cid]
    assert store.get_case(conn, 999) is None


def test_file_roundtrip(conn, file_id):
    f = store.get_file(conn, file_id)
    assert f.original_name == "a.jpg" and f.sha256 == "ab" * 32
    assert len(store.list_files(conn, f.case_id)) == 1


def test_custody_log_ordered(conn, file_id):
    store.log_custody(conn, file_id, "ingest", "system", "hash ok")
    store.log_custody(conn, file_id, "analyse", "system")
    assert [r["action"] for r in store.get_custody_log(conn, file_id)] == ["ingest", "analyse"]
    with pytest.raises(Exception):
        store.log_custody(conn, file_id, "bogus", "x")


def test_findings_with_and_without_bbox(conn, file_id):
    a = store.add_finding(conn, Finding(file_id, "B", "ela", 0.8, "hot", page=1, bbox=(1, 2, 3, 4)))
    b = store.add_finding(conn, Finding(file_id, "C", "software_tag", 0.5, "Photoshop"))
    assert store.get_finding(conn, a).bbox == (1, 2, 3, 4)
    assert store.get_finding(conn, b).bbox is None
    assert [f.finding_id for f in store.list_findings(conn, file_id)] == [a, b]  # score desc
    assert [f.finding_id for f in store.list_findings(conn, file_id, module="C")] == [b]
    store.clear_findings(conn, file_id)
    assert store.list_findings(conn, file_id) == []


def test_finding_score_validated():
    with pytest.raises(ValueError):
        Finding(1, "B", "ela", 1.5)


def test_results_triage_order(conn, file_id):
    case_id = store.get_file(conn, file_id).case_id
    f2 = store.add_file(conn, EvidenceFile(case_id=case_id, original_name="b.png", sha256="cd" * 32, working_path="w/b.png"))
    store.save_result(conn, FileResult(file_id, 20, "Consistent", "high", {"B": 0.2}))
    store.save_result(conn, FileResult(f2, 85, "Strong signs of tampering", "medium", {"B": 0.9}))
    assert [r.file_id for r in store.list_results(conn, case_id)] == [f2, file_id]
    assert store.get_result(conn, f2).module_scores == {"B": 0.9}
    store.save_result(conn, FileResult(f2, 10, "Consistent"))  # replace
    assert store.get_result(conn, f2).score == 10
    assert store.get_result(conn, 999) is None


def test_reviews(conn, file_id):
    fid = store.add_finding(conn, Finding(file_id, "B", "ela", 0.7))
    store.add_review(conn, Review(fid, "Insp. Rao", "reject", "compression artefact"))
    store.add_review(conn, Review(fid, "Insp. Rao", "accept"))
    revs = store.list_reviews(conn, fid)
    assert [r.decision for r in revs] == ["reject", "accept"] and revs[0].note == "compression artefact"
    with pytest.raises(ValueError):
        Review(fid, "x", "maybe")


def test_entities_and_links(conn, file_id):
    case_id = store.get_file(conn, file_id).case_id
    f2 = store.add_file(conn, EvidenceFile(case_id=case_id, original_name="b.png", sha256="cd" * 32, working_path="w/b.png"))
    store.add_entity(conn, file_id, "UPI", "scam@upi", page=1, bbox=(0, 0, 10, 10))
    store.add_entity(conn, f2, "UPI", "scam@upi")
    store.add_entity(conn, f2, "phone", "9999999999")
    assert len(store.list_entities(conn, f2)) == 2
    links = store.entity_links(conn, case_id)
    assert links == [{"kind": "UPI", "value": "scam@upi", "file_ids": [file_id, f2]}]


def test_cascade_delete_and_persistence(tmp_path):
    p = tmp_path / "sub" / "t.db"
    c = store.connect(p)
    cid = store.create_case(c, "x", "y")
    fid = store.add_file(c, EvidenceFile(case_id=cid, original_name="a", sha256="0" * 64, working_path="w"))
    store.add_finding(c, Finding(fid, "A", "logo", 0.3))
    c.execute("DELETE FROM cases WHERE case_id = ?", (cid,))
    c.commit()
    assert store.list_findings(c, fid) == []
    c.close()
    c2 = store.connect(p)  # reopening must not fail (schema is idempotent)
    assert store.list_cases(c2) == []
    c2.close()


def test_page_defaults_are_one_based(conn, file_id):
    assert Finding(file_id, "B", "ela", 0.1).page == 1
    fid = store.add_finding(conn, Finding(file_id, "B", "ela", 0.1))
    assert store.get_finding(conn, fid).page == 1
    # the SQL default (used if a row is inserted without a page) matches too
    conn.execute("INSERT INTO findings (file_id, module, type, score) VALUES (?, 'A', 'logo', 0.2)", (file_id,))
    conn.execute("INSERT INTO entities (file_id, kind, value) VALUES (?, 'UPI', 'x@upi')", (file_id,))
    assert conn.execute("SELECT MIN(page) FROM findings").fetchone()[0] == 1
    assert store.list_entities(conn, file_id)[0]["page"] == 1


def test_clear_findings_by_module(conn, file_id):
    store.add_finding(conn, Finding(file_id, "B", "ela_region", 0.5))
    store.add_finding(conn, Finding(file_id, "C", "software_tag", 0.5))
    store.clear_findings(conn, file_id, "B")
    assert [f.module for f in store.list_findings(conn, file_id)] == ["C"]
    store.clear_findings(conn, file_id)
    assert store.list_findings(conn, file_id) == []
