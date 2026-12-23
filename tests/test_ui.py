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


USER = {"username": "officer", "name": "Officer X", "title": "Investigating Officer", "role": "officer"}


def run(page, env, monkeypatch, user=USER, **state):
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / page), default_timeout=60)
    at.session_state["case_id"] = env["case"]
    if user:
        at.session_state["user"] = user
        at.session_state["officer"] = user["name"]
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def test_home(env, monkeypatch):
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=60)
    at.session_state["user"] = USER
    at.run()
    assert not at.exception
    assert any("UI test" in m.value for m in at.markdown)
    assert any("AI-assisted" in m.value for m in at.markdown)


def test_triage_lists_files_sorted(env, monkeypatch):
    at = run("2_Triage.py", env, monkeypatch)
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    pos = [html.find(n) for n in ("cert_copymove_03.jpg", "upi_genuine_02.jpg", "pdf_incremental_02.pdf")]
    assert all(p >= 0 for p in pos)
    assert pos[0] < min(pos[1], pos[2])                       # highest score first
    assert [b.label for b in at.button].count("Open") == 3   # one Open button per file


def test_review_and_decision_writes_review_and_custody(env, monkeypatch):
    fid = env["files"][0]
    at = run("3_Review.py", env, monkeypatch, file_id=fid)
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "AI verdict" in html and "officer decides" in html and "Chain of custody" in html
    at.text_area[0].input("clone of stamp confirmed")
    next(b for b in at.button if b.label == "Save decision").click().run()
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
    next(b for b in at.button if b.label == "Build case report").click().run()
    assert not at.exception
    assert at.session_state["case_pdf"][1].startswith(b"%PDF")


# ---- sign-in -------------------------------------------------------------------------------------------------------------
def test_entry_point_shows_only_the_login_page_when_signed_out(env, monkeypatch):
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=60).run()
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "Sign in" in html and "Demo accounts" in html and "UI test" not in html     # no case data before sign-in


def test_wrong_password_is_rejected_and_right_one_signs_in(env, monkeypatch):
    import auth
    monkeypatch.setenv("SATYAPATH_DB", env["db"])
    at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=60).run()
    at.text_input(key="login_user").input("officer")
    at.text_input(key="login_pass").input("not-the-password")
    next(b for b in at.button if b.label == "Sign in").click().run()
    assert "user" not in at.session_state and at.error
    at.text_input(key="login_pass").input(auth.demo_password())
    next(b for b in at.button if b.label == "Sign in").click().run()
    assert at.session_state["user"]["role"] == "officer" and not at.exception
    assert any("Cases" in m.value or "Demo" in m.value or "UI test" in m.value for m in at.markdown)


def test_page_opened_without_sign_in_is_gated(env, monkeypatch):
    at = run("3_Review.py", env, monkeypatch, user=None)
    assert not at.exception
    assert any("Sign in required" in m.value for m in at.markdown)


def test_read_only_auditor_cannot_decide_or_export(env, monkeypatch):
    viewer = dict(USER, username="auditor", name="Auditor Y", role="viewer")
    at = run("3_Review.py", env, monkeypatch, user=viewer, file_id=env["files"][0])
    assert not at.exception, at.exception
    assert not any(b.label == "Save decision" for b in at.button)
    at = run("4_Report.py", env, monkeypatch, user=viewer)
    assert all(b.disabled for b in at.button if b.label.startswith("Build"))
    at = run("1_Upload.py", env, monkeypatch, user=viewer)
    assert next(b for b in at.button if b.label == "Analyse these files").disabled


def test_timeline_page(env, monkeypatch):
    at = run("6_Timeline.py", env, monkeypatch)
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "12 Dec 2026" in html and "19:11" in html          # upi_genuine_02.jpg
    at.toggle[0].set_value(True).run()                         # "Show where" draws the crop
    assert not at.exception, at.exception


def test_records_page(env, monkeypatch):
    from core import records
    at = run("7_Records.py", env, monkeypatch)
    assert not at.exception, at.exception
    data = b"Date,UTR,Amount\n12/12/2026,680128713732,1200\n"      # upi_genuine_02.jpg shows 12,000 for this reference
    t = records.read_table("b.csv", data)
    rows, _ = records.parse(t, "bank", records.guess_columns(t.columns, "bank"))
    conn = store.connect(env["db"])
    rid = records.save(conn, env["case"], "b.csv", data, "bank", rows, "Officer X")
    for page in ("7_Records.py", "6_Timeline.py"):
        at = run(page, env, monkeypatch)
        assert not at.exception, at.exception
        assert "does not match the bank records" in " ".join(m.value for m in at.markdown)
    from core import report
    assert report.case_report_pdf(conn, env["case"], "Officer X")[:4] == b"%PDF"
    store.delete_record_file(conn, rid)


def test_ai_checks_page(env, monkeypatch):
    at = run("8_AI_Checks.py", env, monkeypatch)
    assert not at.exception, at.exception
    html = " ".join(m.value for m in at.markdown)
    assert "No AI label found" in html and "does not mean they are genuine" in html


def test_scammer_leads_page(env, monkeypatch):
    from core.models import EvidenceFile
    at = run("9_Scammer_Leads.py", env, monkeypatch)
    assert not at.exception, at.exception
    assert "No linked cases" in " ".join(m.value for m in at.markdown)
    conn = store.connect(env["db"])
    new = [store.create_case(conn, t, "Officer X") for t in ("Second", "Third")]
    for cid in new:
        store.add_entity(conn, store.add_file(conn, EvidenceFile(None, cid, "x.jpg", str(cid), "x", "image/jpeg", 1)), "phone", "9000000001")
    try:
        at = run("9_Scammer_Leads.py", env, monkeypatch)
        assert not at.exception, at.exception
        assert "9000000001" in " ".join(m.value for m in at.markdown) and any("not proof" in i.value for i in at.info)
        next(b for b in at.button if b.label == "Not a suspect's").click().run()
        assert not at.exception and "No linked cases" in " ".join(m.value for m in at.markdown)
    finally:
        for cid in new:
            store.delete_case(conn, cid)


def test_voice_check_page(env, monkeypatch):
    at = run("10_Voice_Check.py", env, monkeypatch)
    assert not at.exception, at.exception


def test_contradiction_reaches_every_page_and_can_be_decided(env, monkeypatch):
    from core import crosscheck, records, report
    fid = env["files"][1]
    data = b"Date,UTR,Amount\n12/12/2026,680128713732,1200\n"
    t = records.read_table("k.csv", data)
    rows, _ = records.parse(t, "bank", records.guess_columns(t.columns, "bank"))
    conn = store.connect(env["db"])
    rid = records.save(conn, env["case"], "k.csv", data, "bank", rows, "Officer X")
    try:
        html = " ".join(m.value for m in run("2_Triage.py", env, monkeypatch).markdown)
        assert "Contradicted" in html and "does not match the bank records" in html
        assert html.find("upi_genuine_02.jpg") < html.find("cert_copymove_03.jpg")          # contradicted files come first
        for page in ("home_page.py", "4_Report.py", "6_Timeline.py"):
            assert not run(page, env, monkeypatch).exception
        assert "Contradicted" in " ".join(m.value for m in run("4_Report.py", env, monkeypatch).markdown)
        assert "contradiction" in report.result_text(store.get_result(conn, fid), crosscheck.conflicts(conn, env["case"])[fid]).lower().replace("contradicted", "contradiction")
        assert report.case_report_pdf(conn, env["case"], "Officer X")[:4] == b"%PDF"
        at = run("3_Review.py", env, monkeypatch, file_id=fid)
        assert not at.exception, at.exception
        next(b for b in at.button if b.label == "There is an explanation").click().run()
        assert not at.exception, at.exception
        assert not crosscheck.standing(crosscheck.conflicts(conn, env["case"])[fid])
        assert any("explained" in c["details"] for c in store.get_custody_log(conn, fid))
        next(b for b in at.button if b.label == "Confirm").click().run()
        x, = crosscheck.conflicts(conn, env["case"])[fid]
        assert (x["decision"], x["officer"]) == ("accept", "Officer X")
    finally:
        store.delete_record_file(conn, rid)


def test_deepfake_page_opens(env, monkeypatch):
    at = run("11_Deepfake_Check.py", env, monkeypatch)
    assert not at.exception, at.exception


def test_a_photo_can_be_added_on_the_checking_pages(env, monkeypatch, tmp_path):
    from PIL import Image
    import io
    b = io.BytesIO()
    Image.new("RGB", (300, 200), (90, 120, 160)).save(b, "JPEG")
    for page in ("11_Deepfake_Check.py", "8_AI_Checks.py"):
        at = run(page, env, monkeypatch)
        if not at.get("file_uploader"):          # the deepfake models are not installed here
            continue
        n = len(store.list_files(store.connect(env["db"]), env["case"]))
        at.get("file_uploader")[0].set_value(("holiday.jpg", b.getvalue(), "image/jpeg")).run(timeout=90)
        assert not at.exception, at.exception
        after = store.list_files(store.connect(env["db"]), env["case"])
        assert any(f.original_name == "holiday.jpg" for f in after) and len(after) <= n + 1
        at.run(timeout=60)                                                                  # a rerun must not add it again
        assert len(store.list_files(store.connect(env["db"]), env["case"])) == len(after)


def test_ai_image_tab(env, monkeypatch):
    from core import deepfake
    monkeypatch.setattr(deepfake, "available", lambda: dict(face=False, picture=True, newer=True, photo=False))
    monkeypatch.setattr(deepfake, "picture_score", lambda im: .1)
    monkeypatch.setattr(deepfake, "newer_score", lambda im: .97)
    at = run("8_AI_Checks.py", env, monkeypatch)
    next(b for b in at.button if b.label.startswith("Check all")).click().run(timeout=90)
    assert not at.exception and not at.error, (at.exception, at.error)
    assert any("mistakes by eye" in m.value for m in at.markdown)
    f = next(x for x in store.list_files(store.connect(env["db"]), env["case"]) if x.mime != "application/pdf")
    assert any("AI image check" in x["details"] for x in store.get_custody_log(store.connect(env["db"]), f.file_id))


def test_case_assistant_page(env, monkeypatch):
    at = run("13_Assistant.py", env, monkeypatch)
    assert not at.exception, at.exception
    next(b for b in at.button if b.label == "Summarise this case").click().run(timeout=60)
    assert not at.exception and any("sp-bot" in m.value and "files" in m.value for m in at.markdown)
    at.chat_input[0].set_value("Which file should I open first?").run(timeout=60)
    assert not at.exception and sum("sp-bot" in m.value for m in at.markdown) >= 2


def test_remove_a_file_keeps_a_record(env, monkeypatch, tmp_path):
    from PIL import Image
    from core import intake, report
    conn = store.connect(env["db"])
    cid = store.create_case(conn, "Removal", "Officer X")
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    Image.new("RGB", (200, 100), (9, 90, 160)).save(a)
    Image.new("RGB", (200, 100), (160, 90, 9)).save(b)
    fa, fb = intake.ingest(cid, [a, b], "Officer X", conn=conn, workspace=tmp_path / "ws")
    copy = intake.file_path(fa)
    assert copy.exists()
    with pytest.raises(ValueError):
        intake.remove(fa.file_id, "Officer X", " ", conn)
    assert copy.exists() and store.get_file(conn, fa.file_id)
    intake.remove(fa.file_id, "Officer X", "Uploaded by mistake", conn)
    assert not copy.exists() and a.exists() and store.get_file(conn, fa.file_id) is None and intake.file_path(fb).exists()
    r, = store.list_removed(conn, cid)
    assert (r["original_name"], r["sha256"], r["removed_by"], r["reason"]) == ("a.jpg", fa.sha256, "Officer X", "Uploaded by mistake") and "ingest" in r["custody"]
    assert report.case_report_pdf(conn, cid, "Officer X")[:4] == b"%PDF"
    at = run("2_Triage.py", env, monkeypatch, case_id=cid)
    assert not at.exception, at.exception
    assert any("Removed files (1)" in e.label for e in at.expander) and any(x.key == f"del{fb.file_id}" for x in at.button)


def test_review_can_switch_case_by_number(env, monkeypatch):
    conn = store.connect(env["db"])
    other = store.create_case(conn, "Another case", "Officer X")
    at = run("3_Review.py", env, monkeypatch, file_id=env["files"][0])
    pick = next(x for x in at.selectbox if x.label == "Case number")
    assert pick.value == env["case"]
    pick.set_value(other).run(timeout=60)
    assert not at.exception and at.session_state["case_id"] == other
    next(x for x in at.selectbox if x.label == "Case number").set_value(env["case"]).run(timeout=60)
    assert not at.exception and at.session_state["case_id"] == env["case"] and any(x.label.startswith("File (") for x in at.selectbox)
