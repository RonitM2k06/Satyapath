import cv2
import numpy as np
import pymupdf
import pytest

from core import intake, tamper
from core.models import Finding
from db import store


def iou(a, b):
    iw = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    ih = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    return iw * ih / (a[2] * a[3] + b[2] * b[3] - iw * ih)


def textured_page(seed=0, size=(400, 300), noise=10.0):
    """Structured grey page (crossed gratings, so every block has edges) plus sensor-like noise."""
    rng = np.random.default_rng(seed)
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    fx, fy = rng.uniform(4.0, 6.0), rng.uniform(5.0, 8.0)
    img = 128 + 55 * np.sin(xx / fx) * np.cos(yy / fy) + 20 * np.sin((xx + yy) / 11.0)
    if noise:
        img = img + rng.normal(0, noise, img.shape)
    return cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)


PATCH = (160, 112, 96, 80)  # x, y, w, h  (multiples of 16)


def with_smooth_patch(img, seed=0):
    """Paste the same strokes re-rendered without sensor noise (what a freshly drawn edit looks like)."""
    x, y, w, h = PATCH
    out = img.copy()
    out[y:y + h, x:x + w] = textured_page(seed, noise=0)[y:y + h, x:x + w]  # same seed => same structure
    return out


def test_noise_detects_pasted_smooth_patch():
    r = tamper.noise_residual(with_smooth_patch(textured_page()))
    assert r.heatmap.dtype == np.uint8 and r.heatmap.shape == (300, 400)
    assert r.regions and r.score > 0.3
    assert max(iou(reg.bbox, PATCH) for reg in r.regions) > 0.3
    assert r.heatmap[PATCH[1]:PATCH[1] + PATCH[3], PATCH[0]:PATCH[0] + PATCH[2]].mean() > r.heatmap.mean()


def test_ela_detects_region_with_different_jpeg_history():
    base = textured_page(1)
    ok, buf = cv2.imencode(".jpg", base, [cv2.IMWRITE_JPEG_QUALITY, 70])
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)           # whole page has a q70 history
    x, y, w, h = PATCH
    img[y:y + h, x:x + w] = textured_page(2)[y:y + h, x:x + w]   # pasted from a never-compressed source
    r = tamper.ela(img, quality=90)
    assert r.regions, "ELA should flag the region with a different compression history"
    assert max(iou(reg.bbox, PATCH) for reg in r.regions) > 0.1 and r.score > 0.2


@pytest.mark.parametrize("fn", [tamper.ela, tamper.noise_residual])
def test_uniform_image_scores_low(fn):
    flat = np.full((300, 400, 3), 180, np.uint8)
    r = fn(flat)
    assert r.score == 0.0 and r.regions == []
    assert r.heatmap.dtype == np.uint8 and r.heatmap.max() == 0
    noisy = np.clip(180 + np.random.default_rng(0).normal(0, 2, flat.shape), 0, 255).astype(np.uint8)
    assert fn(noisy).score < 0.2


def test_untouched_texture_has_no_regions():
    r1, r2 = tamper.ela(textured_page(3)), tamper.noise_residual(textured_page(3))
    assert r1.score < 0.2 and r2.score < 0.2


def test_png_input_is_noted():
    img = textured_page(4)
    r = tamper.ela(img, source_png=True)
    assert "PNG" in r.note and "recompressed once as JPEG" in r.note
    assert tamper.ela(img).note == ""
    assert r.heatmap.shape == img.shape[:2]


def test_regions_merge_and_tiny_ones_dropped():
    z = np.zeros((20, 30), np.float32)
    mask = np.ones_like(z, bool)
    z[4:7, 4:7] = -20          # 3x3 blocks
    z[4:7, 8:11] = -20         # neighbour two blocks away -> merged (gap < MERGE_PX)
    z[15, 25] = -20            # a single block -> dropped
    regs = tamper._regions(z, mask, "noise", (320, 480), side=-1)
    assert len(regs) == 1
    x, y, w, h = regs[0].bbox
    assert (x, y) == (4 * 16, 4 * 16) and w == 7 * 16 and h == 3 * 16


# ---- analyse(file_id) with the DB -------------------------------------------------
@pytest.fixture
def env(tmp_path):
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "c", "o")
    yield conn, cid, tmp_path
    conn.close()


def test_analyse_image_stores_findings_and_heatmaps(env):
    conn, cid, tmp = env
    src = tmp / "edited.jpg"
    cv2.imwrite(str(src), with_smooth_patch(textured_page()), [cv2.IMWRITE_JPEG_QUALITY, 92])
    f = intake.ingest(cid, [src], "o", conn=conn, workspace=tmp / "ws")[0]
    res = tamper.analyse(f.file_id, conn=conn, actor="tester")
    assert res.module == "B" and res.score > 0.3 and res.findings
    stored = store.list_findings(conn, f.file_id, module="B")
    assert len(stored) == len(res.findings)
    fd = stored[0]
    assert fd.module == "B" and fd.page == 1 and fd.bbox and fd.reason and fd.type in ("ela_region", "noise_inconsistency")
    assert any(iou(s.bbox, PATCH) > 0.3 for s in stored)
    hm = intake.file_path(f).with_name(intake.file_path(f).name + ".heatmaps")
    assert {p.name for p in hm.glob("*.png")} == {"ela_p001.png", "noise_p001.png", "grid_p001.png", "copy_move_p001.png"}
    assert cv2.imread(str(hm / "noise_p001.png"), cv2.IMREAD_UNCHANGED).dtype == np.uint8
    assert intake.verify_hash(f.file_id, conn=conn)                       # working copy untouched
    assert store.get_custody_log(conn, f.file_id)[-1]["action"] == "analyse"
    tamper.analyse(f.file_id, conn=conn)                                   # re-run replaces, not duplicates
    assert len(store.list_findings(conn, f.file_id, module="B")) == len(stored)


def test_analyse_keeps_other_modules_findings(env):
    conn, cid, tmp = env
    src = tmp / "a.jpg"
    cv2.imwrite(str(src), textured_page(), [cv2.IMWRITE_JPEG_QUALITY, 92])
    f = intake.ingest(cid, [src], "o", conn=conn, workspace=tmp / "ws")[0]
    store.add_finding(conn, Finding(f.file_id, "C", "software_tag", 0.9, "Photoshop"))
    tamper.analyse(f.file_id, conn=conn)
    assert [x.module for x in store.list_findings(conn, f.file_id, module="C")] == ["C"]


def test_analyse_pdf_runs_per_page(env):
    conn, cid, tmp = env
    pdf = tmp / "two.pdf"
    doc = pymupdf.open()
    for i in range(2):
        pg = doc.new_page(width=300, height=300)
        pg.insert_text((20, 50), f"page {i + 1}")
    doc.save(str(pdf))
    f = intake.ingest(cid, [pdf], "o", conn=conn, workspace=tmp / "ws")[0]
    res = tamper.analyse(f.file_id, conn=conn)
    hm = intake.file_path(f).with_name(intake.file_path(f).name + ".heatmaps")
    assert {p.name for p in hm.glob("*.png")} == {f"{m}_p00{i}.png" for m in ("ela", "noise", "grid", "copy_move") for i in (1, 2)}
    assert all(x.page in (1, 2) for x in res.findings)
    assert 0.0 <= res.score <= 1.0


# ---- jpeg_grid and the flat-banner filter -------------------------------------------
def jpeg(img, q):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def jpeg_with_foreign_patch(offset=(5, 3), patch_q=60, final_q=92):
    """Page saved at q92; a patch compressed earlier at another quality is pasted at a non-multiple-of-8 position
    and the whole file is saved again at the *same* quality (so every block is on the final lattice)."""
    base = jpeg(textured_page(5), 92)
    donor = jpeg(textured_page(6), patch_q)
    x, y = 160 + offset[0], 112 + offset[1]
    out = base.copy()
    out[y:y + 80, x:x + 96] = donor[y:y + 80, x:x + 96]
    return jpeg(out, final_q), (x, y, 96, 80)


def test_jpeg_grid_finds_patch_with_other_quality_at_shifted_grid():
    img, box = jpeg_with_foreign_patch()
    r = tamper.jpeg_grid(img)
    assert r.regions and r.score > 0.3
    assert max(iou(reg.bbox, box) for reg in r.regions) > 0.1
    assert r.heatmap.dtype == np.uint8 and r.heatmap.shape == img.shape[:2]


def test_jpeg_grid_clean_jpeg_has_no_regions():
    r = tamper.jpeg_grid(jpeg(textured_page(5), 92))
    assert r.regions == [] and r.score == 0.0


def test_jpeg_grid_skips_non_jpeg_sources():
    r = tamper.jpeg_grid(textured_page(5), source_jpeg=False)
    assert r.score == 0.0 and r.regions == [] and "Not a JPEG" in r.note


def test_flat_colour_bars_are_ignored_by_noise_detector():
    img = np.full((300, 400, 3), (236, 240, 244), np.uint8)       # paper
    img[16:96, :] = (84, 94, 7)                                   # flat teal header bar (BGR)
    banner = tamper._banner_blocks(img)
    assert banner[1:6].all() and not banner[8:].any()             # bar rows flagged, paper not
    bar = tamper.Region((0, 16, 400, 80), 0.9, 18.0)
    paper = tamper.Region((100, 160, 96, 80), 0.9, 18.0)
    assert tamper._drop_banner_regions([bar, paper], banner) == [paper]


# ---- copy-move -------------------------------------------------------------------------
def stamp_page(seed=0):
    rng = np.random.default_rng(seed)
    img = np.full((480, 640, 3), 250, np.uint8)
    for i in range(5):
        cv2.putText(img, f"Line {i} of an ordinary certificate text {rng.integers(1000, 9999)}", (30, 40 + 30 * i),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 40, 40), 1, cv2.LINE_AA)
    c = (480, 360)                                   # a textured round stamp
    cv2.circle(img, c, 70, (40, 30, 170), 5)
    cv2.circle(img, c, 55, (40, 30, 170), 2)
    pts = np.array([[c[0] + 40 * np.cos(a) * (1 if k % 2 == 0 else 0.45), c[1] + 40 * np.sin(a) * (1 if k % 2 == 0 else 0.45)]
                    for k, a in enumerate(np.linspace(-np.pi / 2, 1.5 * np.pi, 11)[:-1])], np.int32)
    cv2.fillPoly(img, [pts], (40, 30, 170))
    cv2.putText(img, "VERIFIED", (c[0] - 52, c[1] + 62), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 30, 170), 2, cv2.LINE_AA)
    noise = rng.normal(0, 3, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)


def test_copy_move_detects_cloned_stamp():
    img = stamp_page()
    src = (400, 280, 160, 160)
    dst = (130, 250)
    out = img.copy()
    out[dst[1]:dst[1] + 160, dst[0]:dst[0] + 160] = img[src[1]:src[1] + 160, src[0]:src[0] + 160]
    out = jpeg(out, 90)
    r = tamper.copy_move(out)
    assert r.regions and r.score > 0.3
    reg = r.regions[0]
    boxes = [reg.bbox, reg.pair]
    assert max(iou(b, (dst[0], dst[1], 160, 160)) for b in boxes) > 0.3      # clone found...
    assert max(iou(b, src) for b in boxes) > 0.3                              # ...linked to its source
    assert r.heatmap.dtype == np.uint8 and r.heatmap.max() == 255             # match lines drawn


def test_copy_move_ignores_repeated_identical_text_lines():
    img = np.full((480, 640, 3), 250, np.uint8)
    for i in range(10):  # the same line repeated, plus repeated rupee-style amounts on one line
        cv2.putText(img, "Amount: Rs 5,000  Rs 5,000  Rs 5,000", (30, 40 + 40 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (30, 30, 30), 2, cv2.LINE_AA)
    r = tamper.copy_move(jpeg(img, 90))
    assert r.regions == [] and r.score == 0.0


def test_copy_move_on_clean_page_and_symmetric_emblem():
    assert tamper.copy_move(jpeg(stamp_page(1), 90)).regions == []
    emb = cv2.imread("refs/emblem_04.png")  # 8-fold symmetric lotus: self-similar by design
    page = np.full((600, 600, 3), 250, np.uint8)
    page[150:406, 150:406] = emb
    assert tamper.copy_move(page).regions == []


def test_analyse_stores_linked_copy_move_findings(env):
    conn, cid, tmp = env
    img = stamp_page()
    img[250:410, 130:290] = img[280:440, 400:560]
    src_path = tmp / "cm.jpg"
    cv2.imwrite(str(src_path), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    f = intake.ingest(cid, [src_path], "o", conn=conn, workspace=tmp / "ws")[0]
    tamper.analyse(f.file_id, conn=conn)
    tgt = store.list_findings(conn, f.file_id, module="B")
    types = {x.type for x in tgt}
    assert {"copy_move", "copy_move_source"} <= types
    t = next(x for x in tgt if x.type == "copy_move")
    s = next(x for x in tgt if x.type == "copy_move_source")
    assert t.bbox != s.bbox and str(t.finding_id) in s.reason and "duplicates another part" in t.reason


# ---- line structures must not be reported as pasted regions -------------------------------------
def test_header_rule_is_not_a_noise_or_ela_region():
    import cv2
    import numpy as np
    from core import tamper
    rng = np.random.default_rng(3)
    img = np.full((600, 800, 3), 250, np.uint8)
    cv2.putText(img, "NOTICE OF HEARING", (200, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (30, 30, 30), 3)
    cv2.line(img, (60, 130), (740, 130), (90, 40, 20), 3)                   # header rule
    for y in range(180, 520, 40):
        cv2.putText(img, "Lorem ipsum dolor sit amet consectetur adipiscing", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (40, 40, 40), 1)
    img = cv2.add(img, rng.integers(0, 3, img.shape, dtype=np.uint8))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ink, strokes = tamper.line_masks(gray)
    assert strokes[128:133, 100:700].mean() > 0.9                           # the rule is a stroke
    assert strokes[60:90, 200:600].sum() < 0.1 * ink[60:90, 200:600].sum()   # letters are not
    assert tamper._is_line_region((60, 100, 680, 48), (ink, strokes))         # elongated box
    assert tamper._is_line_region((60, 124, 200, 14), (ink, strokes))         # thinner than 12 px or mostly stroke
    assert not tamper._is_line_region((190, 40, 420, 60), (ink, strokes))     # a text-block-sized box with letters only


def test_emblem_sized_region_is_not_a_line_region():
    import numpy as np
    from core import tamper
    ink = np.zeros((300, 300), np.uint8)
    strokes = np.zeros((300, 300), np.uint8)
    ink[40:200, 40:200] = 1
    strokes[100:104, 40:200] = 1                                              # one rule through a filled emblem-like blob
    assert not tamper._is_line_region((32, 32, 176, 176), (ink, strokes))


# ---- signature-like regions ---------------------------------------------------------------------
def _page_with(draw):
    import cv2
    import numpy as np
    img = np.full((1000, 800, 3), 250, np.uint8)
    draw(img, cv2)
    return img


def test_handwritten_signature_at_page_foot_is_signature_like():
    import numpy as np
    from core import tamper

    def draw(img, cv2):
        pts = np.array([[540 + i * 12, 880 + int(22 * np.sin(i * 1.3) * (0.4 + 0.6 * np.cos(i * .5)))] for i in range(15)], np.int32)
        cv2.polylines(img, [pts], False, (120, 40, 25), 3, cv2.LINE_AA)       # dark blue pen (BGR)
    img = _page_with(draw)
    assert tamper.signature_like(img, (530, 840, 190, 80))


def test_typed_text_and_upper_page_ink_are_not_signature_like():
    import numpy as np
    from core import tamper

    def draw(img, cv2):
        cv2.putText(img, "Authorised Signatory", (500, 900), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (60, 60, 60), 2)
        pts = np.array([[540 + i * 12, 200 + int(22 * np.sin(i * 1.3))] for i in range(15)], np.int32)
        cv2.polylines(img, [pts], False, (120, 40, 25), 3, cv2.LINE_AA)       # same stroke, but at the top of the page
    img = _page_with(draw)
    assert not tamper.signature_like(img, (490, 860, 280, 60))                  # typed letters: many separate parts
    assert not tamper.signature_like(img, (530, 160, 190, 80))                  # not in the bottom 35%


# ---- time budgets: a check that stops early says so (never a silent clean result) -------------
def test_grid_budget_stop_is_marked_incomplete(monkeypatch):
    img = jpeg(textured_page(size=(800, 600)), 85)
    assert not tamper.jpeg_grid(img).incomplete
    monkeypatch.setattr(tamper, "GRID_BUDGET_S", 0.0)
    assert tamper.jpeg_grid(img).incomplete


def test_copy_move_budget_stop_is_marked_incomplete(monkeypatch):
    img = stamp_page()
    img[250:410, 130:290] = img[280:440, 400:560]
    assert not tamper.copy_move(img).incomplete
    monkeypatch.setattr(tamper, "CM_BUDGET_S", 0.0)
    assert tamper.copy_move(img).incomplete


def test_budget_stop_is_recorded_as_info_not_evidence(env, monkeypatch):
    conn, cid, tmp = env
    p = tmp / "scan.jpg"
    cv2.imwrite(str(p), textured_page(size=(800, 600)), [cv2.IMWRITE_JPEG_QUALITY, 85])
    f = intake.ingest(cid, [p], "o", conn=conn, workspace=tmp / "ws")[0]
    monkeypatch.setattr(tamper, "GRID_BUDGET_S", 0.0)
    tamper.analyse(f.file_id, conn=conn)
    inc = [x for x in store.list_findings(conn, f.file_id, "B") if x.type == "check_incomplete"]
    assert len(inc) == 1 and inc[0].score == 0.0 and "incomplete" in inc[0].reason



def test_repeated_words_are_not_a_copied_area_but_a_copied_stamp_is():
    import cv2
    rng = np.random.default_rng(4)
    page = np.clip(rng.normal(205, 4, (1600, 1123, 3)), 0, 255).astype(np.uint8)
    for i, (x, y) in enumerate(((130, 300), (420, 430), (240, 560), (510, 690))):
        cv2.putText(page, "during Terrorist/Insurgency Incident", (x, y), cv2.FONT_HERSHEY_TRIPLEX, .8 + .006 * i, (35, 35, 35), 1, cv2.LINE_AA)
    page = np.clip(cv2.GaussianBlur(page, (0, 0), .8) + rng.normal(0, 5, page.shape), 0, 255).astype(np.uint8)
    assert tamper.copy_move(page).score < .36
    for _ in range(60):
        a = rng.integers(0, 150, 4)
        cv2.line(page, (700 + int(a[0]), 1000 + int(a[1])), (700 + int(a[2]), 1000 + int(a[3])), (120, 40, 40), 2, cv2.LINE_AA)
    page[1200:1350, 200:350] = page[1000:1150, 700:850]
    assert tamper.copy_move(page).score > .5


def test_one_weak_pixel_finding_does_not_raise_the_verdict():
    from core import fusion
    from core.models import Finding
    f = lambda v: [Finding(1, "B", "noise_inconsistency", v, "x", 1, (1, 1, 9, 9))]      # noqa: E731
    zero = dict(A=0.0, C=0.0, D=0.0)
    r = fusion.fuse(1, dict(zero, B=.4), f(.4))
    assert r.verdict == "Consistent" and r.confidence == "low"
    assert fusion.fuse(1, dict(zero, B=.46), [Finding(1, "B", "copy_move", .46, "x", 1, (1, 1, 9, 9))]).verdict == "Needs review"
    assert fusion.fuse(1, dict(zero, B=.7), f(.7)).verdict == "Needs review" and fusion.fuse(1, dict(zero, B=.4, C=.8), f(.8)).verdict != "Consistent"
