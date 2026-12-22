from datetime import date

import pytest
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas

from core import intake, text
from core.text import Word
from db import store

TODAY = date(2026, 12, 18)
HAS_TESS = text.find_tesseract() is not None


def line(*tokens, y=100, conf=95, lid=1):
    """Words on one line, 10 px per character."""
    out, x = [], 10
    for t in tokens:
        out.append(Word(t, conf, (x, y, 10 * len(t), 20), (1, 1, lid)))
        x += 10 * len(t) + 10
    return out


def kinds(found):
    return [t for _, _, t, _, _ in found]


# ---- entities ---------------------------------------------------------------------------
@pytest.mark.parametrize("tok,val", [("₹1,00,000", "100000.00"), ("=5,000", "5000.00"), ("~2,000", "2000.00"),
                                     ("Rs.450.50", "450.50"), ("INR 12,500", "12500.00"), ("Rs 1,000", "1000.00")])
def test_amount_prefixes_and_indian_grouping(tok, val):
    _, ents = text.rules(line(*tok.split()), TODAY)
    assert [e.value for e in ents if e.kind == "amount"] == [val]


def test_entity_kinds_and_bboxes():
    ws = (line("Paid", "to", "ravi.kumar42@okaxis", "on", "18/12/2026", lid=1, y=10)
          + line("Call", "+91", "9876543210", "or", "UTR", "123456789012", lid=2, y=40)
          + line("IFSC", "SBIN0001234", "A/c", "XXXXXXXX1234", "dated", "18", "Dec", "2026", lid=3, y=70))
    _, ents = text.rules(ws, TODAY)
    got = {(e.kind, e.value) for e in ents}
    assert {("UPI", "ravi.kumar42@okaxis"), ("date", "2026-12-18"), ("phone", "9876543210"),
            ("txn", "123456789012"), ("IFSC", "SBIN0001234"), ("account", "XXXXXXXX1234")} <= got
    upi = next(e for e in ents if e.kind == "UPI")
    assert upi.bbox == (90, 10, 190, 20)     # the box of exactly that word


# ---- rules ---------------------------------------------------------------------------------
def test_invalid_ifsc_is_high_with_its_box():
    found, _ = text.rules(line("IFSC:", "SBIN1001234"), TODAY)
    (s, r, t, bbox, ref), = [f for f in found if f[2] == "invalid_ifsc"]
    assert s == 0.8 and "SBIN1001234" in r and bbox == (70, 100, 110, 20)


def test_future_and_impossible_dates():
    found, _ = text.rules(line("Due", "25/12/2026", "and", "31/02/2026", "and", "18", "Dec", "2026"), TODAY)
    assert sorted(kinds(found)) == ["future_date", "impossible_date"]


def test_amount_words_mismatch_is_high():
    ws = line("Amount", "Rs.", "90,000.00", lid=1, y=10) + line("Eighteen", "thousand", "rupees", "only", lid=2, y=40)
    found, _ = text.rules(ws, TODAY)
    assert kinds(found) == ["amount_words_mismatch"] and found[0][0] == 0.8
    ok = line("Amount", "Rs.", "18,000.00", lid=1, y=10) + line("Eighteen", "thousand", "rupees", "only", lid=2, y=40)
    assert text.rules(ok, TODAY)[0] == []


def test_words_to_number():
    assert text.words_to_number("one lakh twenty five thousand three hundred") == 125300
    assert text.words_to_number("Twelve thousand five hundred") == 12500
    assert text.words_to_number("hello world") is None


def test_malformed_utr_label_on_previous_line():
    ws = line("UTR", "/", "Transaction", "ID", lid=1, y=10) + line("48873658570", lid=2, y=40)   # 11 digits
    found, _ = text.rules(ws, TODAY)
    assert kinds(found) == ["malformed_utr"] and found[0][0] == 0.5
    good = line("UTR", "/", "Transaction", "ID", lid=1, y=10) + line("488736585700", lid=2, y=40)
    assert text.rules(good, TODAY)[0] == []


def test_different_labels_do_not_conflict():
    # Only the same label with different values is a conflict; "Paid" and "Total" are different labels.
    ws = line("Paid", "₹5,000", lid=1, y=10) + line("Total", "₹50,000", lid=2, y=40)
    assert "conflicting_values" not in kinds(text.rules(ws, TODAY)[0])


def test_us_date_is_ambiguous_info_not_impossible():
    found, _ = text.rules(line("Date", "6/20/2007"), TODAY)
    assert kinds(found) == ["ambiguous_date_format"] and found[0][0] == 0.0


def test_truly_impossible_date_stays_medium():
    found, _ = text.rules(line("Date", "45/13/2026"), TODAY)
    assert kinds(found) == ["impossible_date"] and found[0][0] == 0.5


def test_multi_item_receipt_has_no_conflict():
    ws = (line("Rice", "Rs", "120.00", lid=1, y=10) + line("Dal", "Rs", "80.00", lid=2, y=40)
          + line("Tea", "Rs", "20.00", lid=3, y=70) + line("Subtotal", "Rs", "220.00", lid=4, y=100)
          + line("Tax", "Rs", "11.00", lid=5, y=130) + line("Cash", "Rs", "300.00", lid=6, y=160)
          + line("Change", "Rs", "69.00", lid=7, y=190))
    found, ents = text.rules(ws, TODAY)
    assert len([e for e in ents if e.kind == "amount"]) >= 7
    assert "conflicting_values" not in kinds(found)


def test_two_different_total_lines_conflict():
    ws = line("Total", "₹500", lid=1, y=10) + line("Total", "₹900", lid=2, y=40)
    found = text.rules(ws, TODAY)[0]
    assert kinds(found) == ["conflicting_values"] and found[0][0] == 0.5


def test_two_unlabelled_12_digit_numbers_do_not_conflict():
    ws = line("488736585700", lid=1, y=10) + line("123456789012", lid=2, y=40)
    assert "conflicting_values" not in kinds(text.rules(ws, TODAY)[0])


def test_two_labelled_utrs_conflict():
    ws = line("UTR", "488736585700", lid=1, y=10) + line("RRN", "123456789012", lid=2, y=40)
    assert kinds(text.rules(ws, TODAY)[0]) == ["conflicting_values"]


def test_scam_phrase_low_and_low_confidence_is_info_only():
    found, _ = text.rules(line("Share", "OTP", "or", "account", "will", "be", "blocked"), TODAY)
    assert set(kinds(found)) == {"scam_phrase"} and all(s == 0.2 for s, *_ in found)
    found, _ = text.rules(line("blurry", "wrds", "here", conf=20), TODAY)
    assert kinds(found) == ["uncertain_ocr"] and found[0][0] == 0.0


# ---- PDF text layer, OCR, analyse, links ------------------------------------------------------
@pytest.fixture
def env(tmp_path):
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "c", "o")
    yield conn, cid, tmp_path
    conn.close()


def test_pdf_uses_text_layer_with_page_pixel_boxes(env):
    conn, cid, tmp = env
    p = tmp / "r.pdf"
    c = canvas.Canvas(str(p), pagesize=(595, 842))
    c.drawString(72, 700, "Amount Rs. 90,000.00")
    c.drawString(72, 680, "Eighteen thousand rupees only")
    c.save()
    f = intake.ingest(cid, [p], "o", conn=conn, workspace=tmp / "ws")[0]
    res = text.analyse(f.file_id, conn=conn, today=TODAY)
    fd, = [x for x in res.findings if x.type == "amount_words_mismatch"]
    x, y, w, h = fd.bbox
    assert fd.module == "D" and fd.page == 1 and x == 200 and 340 < y < 380   # 72 pt -> 200 px at 200 dpi
    assert res.score == pytest.approx(0.8)
    assert any(e["kind"] == "amount" and e["value"] == "90000.00" for e in store.list_entities(conn, f.file_id))
    text.analyse(f.file_id, conn=conn, today=TODAY)                       # re-run replaces
    assert len(store.list_findings(conn, f.file_id, "D")) == len(res.findings)
    assert store.get_custody_log(conn, f.file_id)[-1]["action"] == "analyse"


@pytest.mark.skipif(not HAS_TESS, reason="Tesseract not installed")
def test_ocr_reads_a_rendered_screenshot(env):
    conn, cid, tmp = env
    img = Image.new("RGB", (540, 300), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 26)
    d.text((30, 40), "UTR 488736585700", font=font, fill="black")
    d.text((30, 110), "Paid to ravi.kumar42@okaxis", font=font, fill="black")
    img.save(tmp / "s.png")
    f = intake.ingest(cid, [tmp / "s.png"], "o", conn=conn, workspace=tmp / "ws")[0]
    text.analyse(f.file_id, conn=conn, today=TODAY)
    got = {(e["kind"], e["value"]) for e in store.list_entities(conn, f.file_id)}
    assert ("txn", "488736585700") in got and ("UPI", "ravi.kumar42@okaxis") in got


def test_link_entities_across_files(env):
    conn, cid, tmp = env
    from core.models import EvidenceFile
    a = store.add_file(conn, EvidenceFile(case_id=cid, original_name="a", sha256="0" * 64, working_path="w/a"))
    b = store.add_file(conn, EvidenceFile(case_id=cid, original_name="b", sha256="1" * 64, working_path="w/b"))
    store.add_entity(conn, a, "UPI", "scam@okaxis")
    store.add_entity(conn, b, "UPI", "scam@okaxis")
    store.add_entity(conn, a, "amount", "500.00")
    store.add_entity(conn, b, "amount", "500.00")       # amounts are not linkable identifiers
    assert text.link_entities(cid, conn=conn) == [{"kind": "UPI", "value": "scam@okaxis", "file_ids": [a, b]}]
