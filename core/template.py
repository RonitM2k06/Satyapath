"""Module A: reference-emblem verification (template matching, colour histogram, SSIM, issuer text; CLIP optional).

For every page: find the best match of any reference emblem (refs/refs.json) with cv2.matchTemplate over a range of
scales (coarse search on a half-size page, then refinement). A page with no match above NCC_FOUND has no emblem as far
as Module A can tell and gets no findings. A found emblem is then checked against the reference:
  * colour histogram (hue/saturation inside the emblem disc)   -> emblem_colour_mismatch   (recoloured emblem)
  * SSIM of the grayscale emblem                               -> emblem_structure_mismatch (altered/redrawn emblem)
  * issuer named in the header text vs. the emblem's issuer    -> emblem_issuer_mismatch   (emblem of another issuer)
  * position vs. the reference layout                          -> emblem_layout_shift      (weak)
An emblem that passes the colour and structure checks (and the issuer check when the header text names an issuer) is
"verified": an info finding `emblem_verified` records its box, and the pipeline then explains away Module B noise/ELA
findings that only overlap that emblem (genuine seals look "unusual" to pixel statistics).
Optional CLIP embedding check: config modules.A.use_clip (default false), lazily loaded, one image at a time.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

import cv2
import numpy as np

from core import intake
from core.config import load_config, resolve
from core.meta import noisy_or
from core.models import Finding, ModuleResult
from core.tamper import load_bgr
from db import store

log = logging.getLogger(__name__)

PAPER = (250, 252, 252)        # BGR paper colour of the synthetic notices (reference PNGs have transparency)
WORK_W = 800                   # pages are matched at this width
COARSE = 0.5                   # coarse-search factor
SCALES = np.geomspace(0.55, 1.7, 13)   # emblem size relative to the reference layout width
NCC_FOUND = 0.80               # below this there is no emblem we know
CMP = 96                       # emblem crops are compared at CMP x CMP
HIST_BAD = 0.35                # Bhattacharyya distance of hue/saturation histograms (0 = identical) above which colours differ
SSIM_BAD = 0.45                # grayscale SSIM below this: structure differs
ISSUER_CONF = 0.66             # share of an issuer's name tokens that must be readable in the header to name the issuer
LAYOUT_SHIFT = 0.08            # centre offset (fraction of page width) from the reference layout that is worth a note
SEVERITY = {"colour": 0.7, "structure": 0.6, "issuer": 0.8, "layout": 0.2, "embedding": 0.5}


@dataclass
class Ref:
    id: str
    issuer: str
    issuer_hi: str
    img: np.ndarray            # BGR on paper, original size
    mask: np.ndarray           # alpha > 0
    frac: tuple                # expected layout (x, y, w, h) as fractions of the page


@lru_cache(maxsize=1)
def load_refs() -> list[Ref]:
    cfg = load_config()
    entries = json.loads(resolve(cfg["paths"]["refs_index"]).read_text(encoding="utf-8"))
    out = []
    for e in entries:
        rgba = cv2.imdecode(np.fromfile(str(resolve(e["image"])), np.uint8), cv2.IMREAD_UNCHANGED)
        a = (rgba[..., 3:4].astype(np.float32) / 255.0) if rgba.shape[2] == 4 else np.ones(rgba.shape[:2] + (1,), np.float32)
        bgr = (rgba[..., :3] * a + np.array(PAPER, np.float32) * (1 - a)).astype(np.uint8)
        out.append(Ref(e["id"], e["issuer"], e.get("issuer_hi", ""), bgr, a[..., 0] > 0.5, tuple(e["expected_layout"]["bbox_frac"])))
    return out


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    """Mean structural similarity of two equal-size grayscale uint8 images (7x7 Gaussian window)."""
    a, b = a.astype(np.float64), b.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    g = lambda x: cv2.GaussianBlur(x, (7, 7), 1.5)
    ma, mb = g(a), g(b)
    va, vb, cab = g(a * a) - ma * ma, g(b * b) - mb * mb, g(a * b) - ma * mb
    s = ((2 * ma * mb + c1) * (2 * cab + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))
    return float(s[3:-3, 3:-3].mean())


def _disc(n: int) -> np.ndarray:
    yy, xx = np.mgrid[:n, :n]
    return (((xx - n / 2) ** 2 + (yy - n / 2) ** 2) <= (0.42 * n) ** 2).astype(np.uint8)


SAT_MIN, VAL_MIN, MIN_SAT_PIXELS = 60, 50, 40


def hue_hist(bgr: np.ndarray) -> tuple[np.ndarray, int]:
    """Smoothed hue histogram (36 bins, circular) of the saturated pixels inside the emblem disc, and their count.
    Hue is meaningless on white/grey pixels (JPEG noise makes it random), so those are left out."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = ((_disc(bgr.shape[0]) > 0) & (hsv[..., 1] >= SAT_MIN) & (hsv[..., 2] >= VAL_MIN)).astype(np.uint8)
    h = cv2.calcHist([hsv], [0], m, [36], [0, 180]).ravel().astype(np.float32)
    h = np.convolve(np.r_[h[-2:], h, h[:2]], np.array([1, 2, 3, 2, 1], np.float32) / 9, mode="valid")
    n = int(m.sum())
    return (h / h.sum() if h.sum() > 0 else h), n


def colour_distance(crop: np.ndarray, ref: np.ndarray) -> float:
    """Bhattacharyya distance (0 identical .. 1 disjoint) of the emblems' hue distributions."""
    (ha, na), (hb, nb) = hue_hist(crop), hue_hist(ref)
    if na < MIN_SAT_PIXELS and nb < MIN_SAT_PIXELS:
        return 0.0                       # both (nearly) colourless
    if na < MIN_SAT_PIXELS or nb < MIN_SAT_PIXELS:
        return 1.0                       # one is coloured, the other is not
    return float(cv2.compareHist(ha.reshape(-1, 1), hb.reshape(-1, 1), cv2.HISTCMP_BHATTACHARYYA))


@dataclass
class Match:
    ref: Ref
    bbox: tuple            # x, y, w, h in page-image pixels
    ncc: float
    scale: float           # emblem width / reference-layout width


def _ncc_search(gray: np.ndarray, ref: Ref, factor: float, scales) -> tuple[float, tuple, float]:
    """Best (ncc, (x, y, w, h) at `gray` resolution, scale) of one reference over the scales."""
    base_w = ref.frac[2] * gray.shape[1]
    rg = cv2.cvtColor(ref.img, cv2.COLOR_BGR2GRAY)
    best = (-1.0, (0, 0, 0, 0), 1.0)
    for s in scales:
        t = int(round(base_w * s))
        if t < 12 or t >= min(gray.shape[:2]):
            continue
        tpl = cv2.resize(rg, (t, t), interpolation=cv2.INTER_AREA)
        r = cv2.matchTemplate(gray, tpl, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx > best[0]:
            best = (float(mx), (loc[0], loc[1], t, t), float(s))
    return best


def find_emblem(img: np.ndarray) -> Optional[Match]:
    """Best reference-emblem match on a page image, or None if nothing reaches NCC_FOUND."""
    H, W = img.shape[:2]
    k = WORK_W / W
    page = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img
    k = page.shape[1] / W
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, None, fx=COARSE, fy=COARSE, interpolation=cv2.INTER_AREA)
    cands = []
    for ref in load_refs():
        ncc, _, s = _ncc_search(small, ref, COARSE, SCALES)
        cands.append((ncc, ref, s))
    cands.sort(key=lambda c: -c[0])
    best: Optional[Match] = None
    for ncc0, ref, s0 in cands[:2]:          # refine the two best coarse candidates at full working resolution
        if ncc0 < NCC_FOUND - 0.15:
            break
        ncc, (x, y, w, h), s = _ncc_search(gray, ref, 1.0, s0 * np.geomspace(0.93, 1.07, 7))
        if best is None or ncc > best.ncc:
            best = Match(ref, (int(x / k), int(y / k), int(w / k), int(h / k)), ncc, s)
    return best if best and best.ncc >= NCC_FOUND else None


def _norm(s: str) -> str:
    return re.sub(r"[^\w\u0900-\u097F ]+", " ", s.lower())


def issuer_from_text(words: list[str]) -> tuple[Optional[Ref], float]:
    """Issuer (reference) whose name is best readable in the OCR words, with its token coverage; (None, 0) if unclear."""
    toks = [t for w in words for t in _norm(w).split() if len(t) > 1]
    scored = []
    for ref in load_refs():
        cov = 0.0
        for name in (ref.issuer, ref.issuer_hi):
            nt = [t for t in _norm(name).split() if len(t) > 1]
            if not nt:
                continue
            hit = sum(1 for t in nt if any(difflib.SequenceMatcher(None, t, w).ratio() >= 0.8 for w in toks))
            cov = max(cov, hit / len(nt))
        scored.append((cov, ref))
    scored.sort(key=lambda c: -c[0])
    if not scored or scored[0][0] < ISSUER_CONF or (len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.01):
        return None, scored[0][0] if scored else 0.0
    return scored[0][1], scored[0][0]


def header_words(img: np.ndarray) -> list[str]:
    from core import text
    H = img.shape[0]
    return [w.text for w in text.ocr(img[: int(H * 0.32)]) if w.conf >= 40]


# ---- CLIP (optional, off by default) --------------------------------------------------------------
_clip = {}


def clip_embed(crop_bgr: np.ndarray) -> np.ndarray:
    """L2-normalised CLIP ViT-B-32 embedding of one crop. Loads the model lazily, once; fp16 on GPU; batch of 1."""
    import torch
    if "model" not in _clip:
        import open_clip
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        model, _, pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai")
        model = model.eval().to(dev)
        if dev == "cuda":
            model = model.half()
        _clip.update(model=model, pre=pre, dev=dev)
    from PIL import Image
    x = _clip["pre"](Image.fromarray(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB))).unsqueeze(0).to(_clip["dev"])
    if _clip["dev"] == "cuda":
        x = x.half()
    with torch.no_grad():
        e = _clip["model"].encode_image(x).float()
        e = (e / e.norm(dim=-1, keepdim=True)).cpu().numpy()[0]
    if _clip["dev"] == "cuda":
        torch.cuda.empty_cache()
    return e


CLIP_MIN_COS = 0.80


# ---- per-page analysis -------------------------------------------------------------------------------
def check_page(img: np.ndarray, use_clip: bool = False, embed=None) -> list[dict]:
    """Findings (dicts: type, score, reason, bbox, ref) for one page; [] when no known emblem is on it."""
    m = find_emblem(img)
    if m is None:
        return []
    H, W = img.shape[:2]
    x, y, w, h = m.bbox
    x0, y0 = max(x, 0), max(y, 0)
    crop = img[y0:y0 + h, x0:x0 + w]
    if crop.size == 0:
        return []
    cmp_ = cv2.resize(crop, (CMP, CMP), interpolation=cv2.INTER_AREA)
    ref_ = cv2.resize(m.ref.img, (CMP, CMP), interpolation=cv2.INTER_AREA)
    cd = colour_distance(cmp_, ref_)
    ss = ssim(cv2.cvtColor(cmp_, cv2.COLOR_BGR2GRAY), cv2.cvtColor(ref_, cv2.COLOR_BGR2GRAY))
    box = (x, y, w, h)
    metrics = f"template match {m.ncc:.2f}, colour distance {cd:.2f}, SSIM {ss:.2f}"
    out, ok = [], True
    if cd > HIST_BAD:
        ok = False
        out.append(dict(type="emblem_colour_mismatch", score=SEVERITY["colour"] * min(1.0, 0.5 + cd), bbox=box, ref=m.ref.id,
                        reason=f"The emblem matches the shape of the {m.ref.issuer} reference emblem but its colours differ from it "
                               f"(colour distance {cd:.2f} > {HIST_BAD}); a recoloured emblem can indicate editing."))
    if ss < SSIM_BAD:
        ok = False
        out.append(dict(type="emblem_structure_mismatch", score=SEVERITY["structure"] * min(1.0, (SSIM_BAD - ss) / 0.3 + 0.5), bbox=box, ref=m.ref.id,
                        reason=f"The emblem region differs structurally from the {m.ref.issuer} reference emblem (SSIM {ss:.2f} < {SSIM_BAD}); "
                               f"it may have been redrawn or altered."))
    issuer, cov = None, 0.0
    try:
        issuer, cov = issuer_from_text(header_words(img))
    except Exception as e:  # noqa: BLE001 - no OCR: skip the issuer check
        log.warning("issuer check skipped: %s", e)
    if issuer is not None and issuer.id != m.ref.id:
        ok = False
        out.append(dict(type="emblem_issuer_mismatch", score=SEVERITY["issuer"], bbox=box, ref=m.ref.id,
                        reason=f"The header text names {issuer.issuer} but the emblem is the reference emblem of {m.ref.issuer}; "
                               f"an emblem from another issuer can indicate a swapped logo."))
    ex, ey = (m.ref.frac[0] + m.ref.frac[2] / 2) * W, (m.ref.frac[1] + m.ref.frac[3] / 2) * H
    shift = float(np.hypot(x + w / 2 - ex, y + h / 2 - ey) / W)
    if shift > LAYOUT_SHIFT:
        out.append(dict(type="emblem_layout_shift", score=SEVERITY["layout"], bbox=box, ref=m.ref.id,
                        reason=f"The emblem sits {shift * 100:.0f}% of the page width away from where the {m.ref.issuer} template places it."))
    if use_clip:
        try:
            e1, e2 = (embed or clip_embed)(crop), (embed or clip_embed)(m.ref.img)
            cos = float(np.dot(e1, e2))
            metrics += f", CLIP cosine {cos:.2f}"
            if cos < CLIP_MIN_COS:
                ok = False
                out.append(dict(type="emblem_embedding_mismatch", score=SEVERITY["embedding"], bbox=box, ref=m.ref.id,
                                reason=f"CLIP embedding of the emblem differs from the {m.ref.issuer} reference (cosine {cos:.2f} < {CLIP_MIN_COS})."))
        except Exception as e:  # noqa: BLE001
            log.warning("CLIP check skipped: %s", e)
    if ok:
        out.append(dict(type="emblem_verified", score=0.0, bbox=box, ref=m.ref.id,
                        reason=f"[INFO] Emblem verified against the {m.ref.issuer} reference ({metrics}"
                               + (f"; header text names the same issuer" if issuer is not None else "; issuer text not readable") + ")."))
    return out


def analyse(file_id: int, conn=None, actor: str = "system", use_clip: Optional[bool] = None) -> ModuleResult:
    cfg = load_config()
    use_clip = cfg.get("modules", {}).get("A", {}).get("use_clip", False) if use_clip is None else use_clip
    own = conn is None
    if own:
        conn = store.connect(resolve(cfg["paths"]["db"]))
    try:
        f = intake.get_file_row(conn, file_id)
        store.clear_findings(conn, file_id, "A")
        findings = []
        for page_no, p in enumerate(intake.page_images(f), start=1):
            for d in check_page(load_bgr(p), use_clip):
                fd = Finding(file_id, "A", d["type"], round(float(d["score"]), 4), d["reason"], page_no, tuple(int(v) for v in d["bbox"]), d["ref"])
                fd.finding_id = store.add_finding(conn, fd)
                findings.append(fd)
        score = noisy_or(x.score for x in findings)
        store.log_custody(conn, file_id, "analyse", actor, json.dumps(
            {"module": "A", "score": round(score, 4), "findings": [x.type for x in findings], "clip": bool(use_clip)}))
        return ModuleResult("A", float(score), findings)
    finally:
        if own:
            conn.close()


def explain_away_noise(conn, file_id: int) -> int:
    """Turn Module B noise/ELA findings that lie on a verified emblem into info notes (score 0). Returns how many.
    Nothing is deleted; the original reason is kept in the note. Copy-move and JPEG-grid findings are never touched."""
    ver = [x for x in store.list_findings(conn, file_id, "A") if x.type == "emblem_verified" and x.bbox]
    n = 0
    for b in store.list_findings(conn, file_id, "B"):
        if b.type not in ("noise_inconsistency", "ela_region") or not b.bbox or b.score <= 0:
            continue
        bx, by, bw, bh = b.bbox
        for v in ver:
            if v.page != b.page:
                continue
            vx, vy, vw, vh = v.bbox
            iw, ih = min(bx + bw, vx + vw) - max(bx, vx), min(by + bh, vy + vh) - max(by, vy)
            if iw > 0 and ih > 0 and iw * ih >= 0.5 * bw * bh:
                store.update_finding(conn, b.finding_id, score=0.0, reason="[INFO] Explained by a verified reference emblem (Module A): "
                                     "the unusual noise/compression statistics lie on a genuine emblem. Original note: " + b.reason)
                n += 1
                break
    return n
