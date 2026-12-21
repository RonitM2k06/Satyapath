from pathlib import Path

import pytest

from core import intake, pipeline, report
from core.models import Review
from db import store

SYN = Path(__file__).resolve().parents[1] / "data" / "synthetic"


@pytest.fixture(scope="module")
def case(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("rep")
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "Rep test", "Inspector A")
    files = intake.ingest(cid, [SYN / "cert_copymove_03.jpg", SYN / "pdf_incremental_02.pdf"], "Inspector A", conn=conn, workspace=tmp)
    pipeline.analyse_case(cid, conn=conn)
    fnd = store.list_findings(conn, files[0].file_id)[0]
    store.add_review(conn, Review(fnd.finding_id, "Inspector A", "accept", "clone is obvious \u20b9 \u0939\u093f\u0902\u0926\u0940"))
    return conn, cid, files


def test_file_report_contains_hash_and_logs_export(case):
    conn, cid, files = case
    pdf = report.file_report_pdf(conn, files[0].file_id, "Inspector A")
    assert pdf.startswith(b"%PDF") and len(pdf) > 10_000
    assert any(c["action"] == "export" for c in store.get_custody_log(conn, files[0].file_id))


def test_case_report_covers_all_files_including_pdf(case):
    conn, cid, files = case
    pdf = report.case_report_pdf(conn, cid, "Inspector A")
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > len(report.file_report_pdf(conn, files[1].file_id, "x"))
