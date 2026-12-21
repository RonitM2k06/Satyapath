"""Headless smoke tests of the Streamlit pages (streamlit.testing), on a temporary DB with real synthetic files."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import intake, pipeline
from db import store

ROOT = Path(__file__).resolve().parents[1]
SYN = ROOT / "data" / "synthetic"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ui")
    db = tmp / "t.db"
    conn = store.connect(db)
    cid = store.create_case(conn, "UI test", "Officer X")
    files = intake.ingest(cid, [SYN / "cert_copymove_03.jpg", SYN / "upi_genuine_02.jpg", SYN / "pdf_incremental_02.pdf"],
                          "Officer X", conn=conn, workspace=tmp)
    pipeline.analyse_case(cid, conn=conn, actor="Officer X")
    conn.close()
    return {"db": str(db), "case": cid, "files": [f.file_id for f in files]}


def run(page, env, monkeypatch, **state):
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / page), default_timeout=60)
    at.session_state["case_id"] = env["case"]
    at.session_state["officer"] = "Officer X"
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def test_home(env, monkeypatch):
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=60).run()
    assert not at.exception
    assert any("UI test" in m.value for m in at.markdown)


def test_triage_lists_files_sorted(env, monkeypatch):
    at = run("2_Triage.py", env, monkeypatch)
    assert not at.exception
    assert len(at.dataframe) == 1
    df = at.dataframe[0].value
    assert list(df["File"])[0] == "cert_copymove_03.jpg" and len(df) == 3
    assert df["Score"].is_monotonic_decreasing


def test_review_and_decision_writes_review_and_custody(env, monkeypatch):
    fid = env["files"][0]
    at = run("3_Review.py", env, monkeypatch, file_id=fid)
    assert not at.exception, at.exception
    assert any("AI verdict" in m.value for m in at.markdown)
    assert any("officer decides" in m.value for m in at.markdown)
    at.text_area[0].input("clone of stamp confirmed")
    at.button[0].click().run()          # first button = "Save decision" form submit
    assert not at.exception
    conn = store.connect(env["db"])
    assert store.list_reviews_for_file(conn, fid)
    assert any(c["action"] == "review" and c["actor"] == "Officer X" for c in store.get_custody_log(conn, fid))


def test_review_of_pdf_and_entities(env, monkeypatch):
    at = run("3_Review.py", env, monkeypatch, file_id=env["files"][2])
    assert not at.exception, at.exception
    at = run("5_Entities.py", env, monkeypatch)
    assert not at.exception


def test_upload_page_renders(env, monkeypatch):
    at = run("1_Upload.py", env, monkeypatch)
    assert not at.exception


def test_report_page_builds_pdf(env, monkeypatch):
    at = run("4_Report.py", env, monkeypatch)
    assert not at.exception
    at.button[0].click().run()   # "Prepare case report"
    assert not at.exception
    assert at.session_state["case_pdf"][1].startswith(b"%PDF")
