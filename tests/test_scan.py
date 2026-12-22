"""Scan document: reading a photo (with a stand-in for Tesseract), the bank comparison and the page."""
from datetime import date
import io

import numpy as np
import pytest

from core import records, scan
from core.text import Word
from db import store
from test_ui import env, run  # noqa: F401

CSV = b"Txn Date,Narration,UTR,Credit\n18/12/2026,UPI/vikram@demoupi,635204418273,5000.00\n19/12/2026,UPI/x@demoupi,635304419004,10.00\n"


def words(*lines):
    return [Word(w, 95, (j * 80, i * 30, 70, 20), (1, 1, i)) for i, ln in enumerate(lines) for j, w in enumerate(ln.split())]


@pytest.fixture
def case(tmp_path):
    conn = store.connect(tmp_path / "t.db")
    cid = store.create_case(conn, "Scan", "Officer X")
    t = records.read_table("b.csv", CSV)
    kind = records.guess_kind(t.columns)
    rows, _ = records.parse(t, kind, records.guess_columns(t.columns, kind))
    records.save(conn, cid, "b.csv", CSV, kind, rows, "Officer X")
    yield conn, cid
    conn.close()


def test_reads_the_values_and_turns_a_mirror_image():
    good = words("Paid to neha. kulkarni41@demoupi", "Amount 50,000", "UTR 635204418273", "Date 18 Dec 2026", "Payment successful from Demo Bank account savings Mumbai branch India")
    calls = []

    def ocr(img):
        calls.append(1)
        return words("x") if len(calls) == 1 else good
    r = scan.read(np.zeros((90, 160, 3), np.uint8), ocr)
    assert r["mirrored"] and r["usable"] and not r["unsure"]
    assert r["fields"] == {"utr": "635204418273", "amount": "50000.00", "day": "2026-12-18", "upi": "neha.kulkarni41@demoupi", "phone": None}
    assert not scan.read(np.zeros((90, 160, 3), np.uint8), lambda i: words("x"))["usable"]


@pytest.mark.parametrize("utr,amount,day,status", [("635204418273", "50,000", date(2026, 12, 18), "differ"), ("6352 0441 8273", "₹5,000", date(2026, 12, 18), "agree"),
                                                   ("999999999999", "5000", date(2026, 12, 18), "missing"), ("635204418273", "", None, "unclear")])
def test_compares_with_the_bank(case, utr, amount, day, status):
    v, wrong = scan.clean(utr, amount, day, "")
    assert not wrong
    assert scan.compare(*case, v)[0].status == status


def test_a_misread_digit_is_pointed_out(case):
    m, near = scan.compare(*case, scan.clean("635204418278", "5000", date(2026, 12, 18), "")[0])
    assert m.status == "missing" and near == ["635204418273"]
    assert scan.clean("63520", "abc", None, "")[1] and scan.compare(*case, scan.clean("", "", None, "")[0]) == (None, [])


INVOICE = """TAX INVOICE
Invoice No: INV-2026-0912 Date: 17.12.2026
GSTIN: 27AAPFU0939F1ZV
Customer: Neha Kulkarni Mobile: 9000000002
Vehicle DL 01 AB 1234, contact a.b@shop.example.com or pay vikram.rao27@demoupi.
Grand Total Rs. 50,000
Amount in words: Fifty Five Thousand only"""


def test_details_of_any_document():
    v, signs = scan.details(INVOICE)
    got = {(x.kind, x.value) for x in v}
    assert scan.kind_of(INVOICE) == "Invoice or bill"
    assert {("Invoice number", "INV-2026-0912"), ("Date", "17 Dec 2026"), ("GSTIN", "27AAPFU0939F1ZV"), ("Customer", "Neha Kulkarni"), ("Phone number", "9000000002"), ("Vehicle number", "DL 01 AB 1234"),
            ("Email", "a.b@shop.example.com"), ("UPI ID", "vikram.rao27@demoupi"), ("Amount", "₹50,000")} <= got
    assert len(signs) == 1 and "55,000" in signs[0]
    assert [x.value for x in scan.details("UPI neha. kulkarni41@demoupi")[0]] == ["neha.kulkarni41@demoupi"]
    assert scan.details("Meeting on Tuesday at the office") == ([], [])


def test_check_digits_and_masked_aadhaar():
    assert scan._verhoeff("2363") and not scan._verhoeff("2364") and scan._luhn("490154203237518") and not scan._luhn("490154203237519")
    v, signs = scan.details("Government of India Aadhaar\n2345 6789 0123")
    assert [x.value for x in v] == ["XXXX XXXX 0123"] and all("2345" not in s for s in signs)
    assert any("GSTIN" in s for s in scan.details("GSTIN 27AAPFU0939F1ZA")[1])


def test_checked_against_the_case_and_other_cases(case):
    conn, cid = case
    other = store.create_case(conn, "Older", "Officer X")
    for i, (c, name, text) in enumerate(((cid, "invoice.pdf", INVOICE), (other, "old.pdf", "Seller vehicle DL 01 AB 1234"))):
        conn.execute("INSERT INTO files (file_id, case_id, original_name, working_path, sha256, mime) VALUES (?,?,?,?,?,?)", (i + 1, c, name, name, f"{i}" * 64, "application/pdf"))
        store.save_page_text(conn, i + 1, 1, text)
    forged = INVOICE.replace("50,000", "90,000").replace("INV", "lNV")
    v = scan.look_up(conn, cid, scan.details(forged)[0])
    car = next(x for x in v if x.kind == "Vehicle number")
    assert car.here == ["invoice.pdf"] and car.cases == [f"#{other} Older"]
    name, share = scan.closest_file(conn, cid, forged)
    assert name == "invoice.pdf" and share > .8
    assert scan.differences(conn, cid, name, forged) == [("Grand Total Rs. 90,000", "Grand Total Rs. 50,000")]
    assert scan.differences(conn, cid, name, INVOICE.replace("Customer", "3 Customer").replace("rao27@", "a027@")) == []      # reading slips
    assert scan.differences(conn, cid, name, INVOICE) == [] and scan.closest_file(conn, cid, "nothing alike") is None


def test_page(env, monkeypatch):  # noqa: F811
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (640, 360), (200, 200, 200)).save(b, "PNG")
    monkeypatch.setattr("core.text.ocr", lambda *a, **k: words("UTR 680128713732", "Amount 12,000", "Date 12 Dec 2026"))
    at = run("12_Scan_Document.py", env, monkeypatch, scan_how="Photo files")
    assert not at.exception, at.exception
    at.get("file_uploader")[0].set_value([("r.png", b.getvalue(), "image/png")]).run(timeout=60)
    assert not at.exception, at.exception
    assert [t.value for t in at.text_input if t.label == "UTR"] == ["680128713732"]
    next(x for x in at.button if x.label == "Keep in the case").click().run(timeout=60)
    assert not at.exception and at.success, at.error
    conn = store.connect(env["db"])
    f = store.list_files(conn, env["case"])[-1]
    assert f.original_name.startswith("scan_") and any("document scan" in x["details"] for x in store.get_custody_log(conn, f.file_id))
