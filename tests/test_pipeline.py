from pathlib import Path

import pytest

from core import pipeline, tamper, text
from core import intake
from db import store

SYN = Path(__file__).resolve().parents[1] / "data" / "synthetic"


@pytest.fixture()
def case(tmp_path):
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "t", "officer")
    files = intake.ingest(cid, [SYN / "notice_genuine_01.jpg", SYN / "upi_genuine_01.jpg"], "officer",
                          conn=conn, workspace=tmp_path)
    return conn, cid, files


def test_analyse_case_stores_results_and_custody(case):
    conn, cid, files = case
    seen = []
    results = pipeline.analyse_case(cid, conn=conn, actor="officer", progress=lambda d, t, m: seen.append((d, t)))
    assert len(results) == 2
    assert seen[-1] == (2, 2)
    for f in files:
        r = store.get_result(conn, f.file_id)
        assert r is not None and set(r.module_scores) == {"A", "B", "C", "D"}
        assert 0 <= r.score <= 100 and r.verdict
        actions = [c["action"] for c in store.get_custody_log(conn, f.file_id)]
        assert actions.count("analyse") >= 5   # A, B, C, D + the pipeline summary


def test_module_crash_is_logged_and_others_continue(case, monkeypatch):
    conn, cid, files = case

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(tamper, "analyse", boom)
    results = pipeline.analyse_case(cid, conn=conn)
    assert len(results) == 2
    for f in files:
        fnds = store.list_findings(conn, f.file_id)
        errs = [x for x in fnds if x.type == "module_error"]
        assert len(errs) == 1 and errs[0].module == "B" and errs[0].score == 0 and "boom" in errs[0].reason
        r = store.get_result(conn, f.file_id)
        assert r.module_scores["B"] == 0.0 and "C" in r.module_scores and "D" in r.module_scores


def test_missing_working_copy_does_not_stop_the_case(case):
    conn, cid, files = case
    intake.file_path(files[0]).unlink()
    results = pipeline.analyse_case(cid, conn=conn)
    assert len(results) == 2


def test_module_a_skipped_when_disabled():
    assert "A" not in pipeline.enabled_modules({"modules": {"A": {"enabled": False}, "B": {"enabled": True}}})
