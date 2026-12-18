import pytest
from PIL import Image
from reportlab.pdfgen import canvas
from pypdf import PdfWriter

from core import intake, meta
from db import store

EXE = meta.find_exiftool()
needs_exiftool = pytest.mark.skipif(EXE is None, reason="ExifTool not installed")


def types(checks):
    return {t for *_, t in checks}


# ---- image rules on metadata dicts (no ExifTool needed) ----------------------------------
def test_editor_tag_is_high_and_benign_tags_are_ignored():
    hi = meta.image_checks({"EXIF:Software": "Adobe Photoshop 25.0"})
    assert types(hi) == {"editing_software"} and hi[0][0] == 0.8 and hi[0][1].startswith("[HIGH]")
    for benign in ("Android", "MIUI Screenshot", "Snipping Tool", "Samsung Gallery"):
        assert meta.image_checks({"EXIF:Software": benign}) == []


def test_date_gap_over_60s_is_medium():
    md = {"EXIF:DateTimeOriginal": "2026:11:28 10:02:11", "EXIF:ModifyDate": "2026:12:01 21:14:09"}
    (s, r, ref, t), = meta.image_checks(md)
    assert (t, s) == ("date_mismatch", 0.5) and "ModifyDate" in ref
    assert meta.image_checks({"EXIF:DateTimeOriginal": "2026:11:28 10:02:11", "EXIF:ModifyDate": "2026:11:28 10:02:50"}) == []


def test_camera_make_without_exposure_fields_is_low():
    md = {"EXIF:Make": "samsung", "EXIF:Model": "SM-S911B", "File:FileType": "JPEG"}
    assert types(meta.image_checks(md)) == {"camera_fields_missing"}
    md.update({"EXIF:ExposureTime": 0.01, "EXIF:FNumber": 1.8, "EXIF:ISO": 100, "EXIF:FocalLength": 6})
    assert meta.image_checks(md) == []


def test_no_exif_is_info_only():
    (s, r, _, t), = meta.image_checks({"File:FileType": "JPEG", "File:ImageWidth": 10})
    assert (t, s) == ("no_metadata", 0.0) and "Not suspicious" in r


def test_noisy_or():
    assert meta.noisy_or([]) == 0.0
    assert meta.noisy_or([0.8, 0.5]) == pytest.approx(0.9)
    assert meta.noisy_or([0.2]) == 0.2


# ---- PDFs ---------------------------------------------------------------------------------
def make_pdf(path, created="D:20250601100000+05'30'", modified=None):
    c = canvas.Canvas(str(path), invariant=1, pageCompression=0)
    stamps = iter([created, modified or created] * 4)
    c.setDateFormatter(lambda *_: next(stamps))
    c.drawString(72, 720, "Amount Rs. 5,000.00")
    c.save()
    return path


def incremental_edit(path, moddate=None, producer=None):
    w = PdfWriter(str(path), incremental=True)
    from pypdf.generic import NameObject, StreamObject
    stream = StreamObject()
    stream.set_data(w.pages[0].get_contents().get_data().replace(b"5,000", b"9,000"))
    w.pages[0][NameObject("/Contents")] = w._add_object(stream)
    md = {}
    if moddate:
        md["/ModDate"] = moddate
    if producer:
        md["/Producer"] = producer
    if md:
        w.add_metadata(md)
    w.write(str(path))


def test_pdf_genuine_has_no_findings(tmp_path):
    assert meta.pdf_checks(make_pdf(tmp_path / "a.pdf")) == []


def test_pdf_moddate_later_is_low(tmp_path):
    p = make_pdf(tmp_path / "a.pdf", modified="D:20250720100000+05'30'")
    assert [(t, s) for s, _, _, t in meta.pdf_checks(p)] == [("pdf_moddate_later", 0.2)]


def test_pdf_incremental_medium_and_with_moddate_high(tmp_path):
    p = make_pdf(tmp_path / "a.pdf")
    incremental_edit(p)
    assert types(meta.pdf_checks(p)) == {"pdf_incremental"}
    q = make_pdf(tmp_path / "b.pdf")
    incremental_edit(q, moddate="D:20250901100000+05'30'", producer="iLovePDF")
    got = {t: s for s, _, _, t in meta.pdf_checks(q)}
    assert got == {"pdf_edited_after_creation": 0.8, "pdf_editor": 0.2}


# ---- analyse() with the DB ------------------------------------------------------------------
@pytest.fixture
def env(tmp_path):
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "c", "o")
    yield conn, cid, tmp_path
    conn.close()


def jpeg_with_exif(path, **tags):
    ex = Image.Exif()
    for k, v in tags.items():
        ex[k] = v
    Image.new("RGB", (32, 32), (120, 30, 30)).save(path, "JPEG", exif=ex)
    return path


@needs_exiftool
def test_analyse_image_stores_findings_and_replaces_on_rerun(env):
    conn, cid, tmp = env
    ex = Image.Exif()
    ex[0x0131] = "Canva"
    ex[0x0132] = "2026:12:01 21:14:09"
    ex.get_ifd(0x8769)[0x9003] = "2026:11:28 10:02:11"
    Image.new("RGB", (32, 32)).save(tmp / "e.jpg", "JPEG", exif=ex)
    f = intake.ingest(cid, [tmp / "e.jpg"], "o", conn=conn, workspace=tmp / "ws")[0]
    res = meta.analyse(f.file_id, conn=conn, exiftool_exe=EXE)
    assert {x.type for x in res.findings} == {"editing_software", "date_mismatch"}
    assert res.score == pytest.approx(0.9)
    for x in store.list_findings(conn, f.file_id, "C"):
        assert x.module == "C" and x.page == 1 and x.bbox is None and x.evidence_ref and x.reason
    meta.analyse(f.file_id, conn=conn, exiftool_exe=EXE)
    assert len(store.list_findings(conn, f.file_id, "C")) == 2
    assert store.get_custody_log(conn, f.file_id)[-1]["action"] == "analyse"
    assert intake.verify_hash(f.file_id, conn=conn)


def test_missing_exiftool_skips_exif_checks_without_crashing(env):
    conn, cid, tmp = env
    Image.new("RGB", (32, 32)).save(tmp / "x.jpg", "JPEG")
    f = intake.ingest(cid, [tmp / "x.jpg"], "o", conn=conn, workspace=tmp / "ws")[0]
    res = meta.analyse(f.file_id, conn=conn, exiftool_exe=None)
    assert res.score == 0.0 and [x.type for x in res.findings] == ["exiftool_missing"]


def test_analyse_pdf(env):
    conn, cid, tmp = env
    p = make_pdf(tmp / "d.pdf")
    incremental_edit(p, moddate="D:20250901100000+05'30'")
    f = intake.ingest(cid, [p], "o", conn=conn, workspace=tmp / "ws")[0]
    res = meta.analyse(f.file_id, conn=conn)
    assert [x.type for x in res.findings] == ["pdf_edited_after_creation"] and res.score == pytest.approx(0.8)
