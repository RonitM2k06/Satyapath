import hashlib
import io
import json
import os
import stat
import zipfile

import pymupdf
import pytest
from PIL import Image

from core import intake
from core.intake import IngestError, ingest, page_images, verify_hash
from db import store


@pytest.fixture
def conn():
    c = store.connect(":memory:")
    yield c
    c.close()


@pytest.fixture
def case_id(conn):
    return store.create_case(conn, "Test case", "Insp. Rao")


@pytest.fixture
def ws(tmp_path):
    return tmp_path / "ws"


def make_jpeg(path, color=(200, 30, 30), size=(64, 48)):
    Image.new("RGB", size, color).save(path, "JPEG", quality=90)
    return path


def make_png(path, color=(30, 200, 30)):
    Image.new("RGB", (40, 40), color).save(path, "PNG")
    return path


def make_pdf(path, pages=3):
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"page {i + 1}")
    doc.save(str(path))
    doc.close()
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_same_file_twice_same_hash(conn, case_id, ws, tmp_path):
    src = make_jpeg(tmp_path / "a.jpg")
    first = ingest(case_id, [src], "officer1", conn=conn, workspace=ws)[0]
    second = ingest(case_id, [src], "officer1", conn=conn, workspace=ws)[0]
    assert first.sha256 == second.sha256 == sha(src)
    assert first.file_id != second.file_id  # a second ingest is a separate custody event
    details = json.loads(store.get_custody_log(conn, second.file_id)[0]["details"])
    assert details["duplicate_of_file_id"] == first.file_id


def test_same_bytes_different_name_same_hash(conn, case_id, ws, tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    b = tmp_path / "copy_of_a.jpg"
    b.write_bytes(a.read_bytes())
    fa, fb = ingest(case_id, [a, b], "o", conn=conn, workspace=ws)
    assert fa.sha256 == fb.sha256 and fa.working_path != fb.working_path


def test_original_untouched_even_if_read_only(conn, case_id, ws, tmp_path):
    src = make_jpeg(tmp_path / "ev.jpg")
    before = (src.read_bytes(), src.stat().st_mtime_ns)
    os.chmod(src, stat.S_IREAD)  # ingest must only read: this would fail if it tried to write
    try:
        f = ingest(case_id, [src], "o", conn=conn, workspace=ws)[0]
        assert (src.read_bytes(), src.stat().st_mtime_ns) == before
        assert sha(src) == f.sha256
        assert intake.file_path(f).read_bytes() == before[0]
        assert intake.file_path(f) != src
        assert ws in intake.file_path(f).parents
    finally:
        os.chmod(src, stat.S_IWRITE | stat.S_IREAD)


def test_pdf_pages_rendered_at_200_dpi(conn, case_id, ws, tmp_path):
    src = make_pdf(tmp_path / "doc.pdf", pages=3)
    original = src.read_bytes()
    f = ingest(case_id, [src], "o", conn=conn, workspace=ws)[0]
    assert (f.pages, f.mime) == (3, "application/pdf")
    imgs = page_images(f)
    assert [p.name for p in imgs] == ["page_001.png", "page_002.png", "page_003.png"]
    w, h = Image.open(imgs[0]).size
    assert abs(w - 595 * 200 / 72) <= 1 and abs(h - 842 * 200 / 72) <= 1
    assert src.read_bytes() == original
    assert store.get_file(conn, f.file_id).pages == 3


def test_image_is_single_page(conn, case_id, ws, tmp_path):
    f = ingest(case_id, [make_png(tmp_path / "s.png")], "o", conn=conn, workspace=ws)[0]
    assert (f.pages, f.mime) == (1, "image/png")
    assert page_images(f) == [intake.file_path(f)]


def build_zip(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path


def test_zip_extraction(conn, case_id, ws, tmp_path):
    jpg = make_jpeg(tmp_path / "x.jpg").read_bytes()
    png = make_png(tmp_path / "y.png").read_bytes()
    pdf = make_pdf(tmp_path / "z.pdf", pages=2).read_bytes()
    z = build_zip(tmp_path / "seized.zip", {
        "folder/x.jpg": jpg, "y.png": png, "docs/z.pdf": pdf,
        "notes.txt": b"hello", "__MACOSX/._x.jpg": b"junk", "../evil.jpg": jpg, "fake.jpg": b"not an image at all",
    })
    zbefore = z.read_bytes()
    skipped = []
    files = ingest(case_id, [z], "o", conn=conn, workspace=ws, skipped=skipped)
    assert sorted(f.original_name for f in files) == ["seized.zip/docs/z.pdf", "seized.zip/folder/x.jpg", "seized.zip/y.png"]
    assert {f.sha256 for f in files} == {hashlib.sha256(b).hexdigest() for b in (jpg, png, pdf)}
    assert next(f for f in files if f.mime == "application/pdf").pages == 2
    reasons = dict(skipped)
    assert "seized.zip/notes.txt" in reasons and "seized.zip/../evil.jpg" in reasons and "seized.zip/fake.jpg" in reasons
    assert not (tmp_path / "evil.jpg").exists() and not (ws.parent / "evil.jpg").exists()  # no zip-slip
    assert z.read_bytes() == zbefore
    d = json.loads(store.get_custody_log(conn, files[0].file_id)[0]["details"])
    assert d["source"] == "zip" and d["archive_sha256"] == hashlib.sha256(zbefore).hexdigest()


def test_custody_rows(conn, case_id, ws, tmp_path):
    f = ingest(case_id, [make_jpeg(tmp_path / "a.jpg")], "Insp. Rao", conn=conn, workspace=ws)[0]
    rows = store.get_custody_log(conn, f.file_id)
    assert len(rows) == 1 and rows[0]["action"] == "ingest" and rows[0]["actor"] == "Insp. Rao"
    d = json.loads(rows[0]["details"])
    assert d["sha256"] == f.sha256 and d["mime"] == "image/jpeg" and d["pages"] == 1 and rows[0]["timestamp"]


def test_verify_hash(conn, case_id, ws, tmp_path):
    src = make_jpeg(tmp_path / "a.jpg")
    f = ingest(case_id, [src], "o", conn=conn, workspace=ws)[0]
    assert verify_hash(f.file_id, conn=conn)
    assert verify_hash(f.file_id, conn=conn, original_path=src)
    src.write_bytes(src.read_bytes() + b"x")  # original changed later
    assert not verify_hash(f.file_id, conn=conn, original_path=src)
    assert verify_hash(f.file_id, conn=conn)   # working copy still intact
    wc = intake.file_path(f)
    wc.write_bytes(wc.read_bytes() + b"x")      # working copy tampered with
    assert not verify_hash(f.file_id, conn=conn)
    wc.unlink()
    assert not verify_hash(f.file_id, conn=conn)  # missing


def test_content_sniffing_beats_extension(conn, case_id, ws, tmp_path):
    p = tmp_path / "actually_png.jpg"
    make_png(tmp_path / "t.png")
    p.write_bytes((tmp_path / "t.png").read_bytes())
    assert ingest(case_id, [p], "o", conn=conn, workspace=ws)[0].mime == "image/png"
    fake = tmp_path / "fake.jpg"
    fake.write_bytes(b"MZ\x90\x00 not a jpeg")
    skipped = []
    assert ingest(case_id, [fake], "o", conn=conn, workspace=ws, skipped=skipped) == []
    assert skipped and "content check" in skipped[0][1]


def test_bad_inputs_write_nothing(conn, case_id, ws, tmp_path):
    good = make_jpeg(tmp_path / "ok.jpg")
    bad = tmp_path / "x.txt"
    bad.write_text("hi")
    with pytest.raises(IngestError):
        ingest(case_id, [good, bad], "o", conn=conn, workspace=ws)  # validated before anything is ingested
    assert store.list_files(conn, case_id) == []
    with pytest.raises(IngestError):
        ingest(case_id, [tmp_path / "missing.jpg"], "o", conn=conn, workspace=ws)
    with pytest.raises(IngestError):
        ingest(9999, [good], "o", conn=conn, workspace=ws)


def test_corrupt_pdf_skipped_and_cleaned_up(conn, case_id, ws, tmp_path):
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4\nthis is not really a pdf")
    good = make_jpeg(tmp_path / "ok.jpg")
    skipped = []
    files = ingest(case_id, [bad, good], "o", conn=conn, workspace=ws, skipped=skipped)
    assert [f.original_name for f in files] == ["ok.jpg"] and skipped[0][0] == "broken.pdf"
    leftovers = [p.name for p in (ws / str(case_id) / "working").iterdir()]
    assert len(leftovers) == 1 and leftovers[0].endswith("_ok.jpg")  # no temp or half-made files
    assert len(store.list_files(conn, case_id)) == 1


def test_zip_member_size_limit(conn, case_id, ws, tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "MAX_MEMBER_BYTES", 100)
    z = build_zip(tmp_path / "big.zip", {"a.jpg": make_jpeg(tmp_path / "a.jpg").read_bytes()})
    skipped = []
    assert ingest(case_id, [z], "o", conn=conn, workspace=ws, skipped=skipped) == []
    assert skipped[0][1] == "too large"
