"""Module B: tamper detection (ELA, noise residual, JPEG lattice/grid, copy-move).

Both detectors work on uint8 BGR images (OpenCV) and return a MapResult: a uint8 heatmap, a 0-1 score and
bounding-box regions. Raw ELA / noise energy is dominated by text and edges, so each block's signal is
normalised by its own edge energy and compared only with other *textured* blocks of the same image
(robust z-score). Flat background blocks never vote. A region is a cluster of blocks whose normalised
signal differs from the rest of the page, i.e. content with a different processing history.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from core import intake
from core.config import resolve
from core.models import Finding, ModuleResult
from db import store

BLOCK = 16
GRAD_MIN = 8.0        # mean Sobel magnitude a block needs to count as "textured"
Z_FLOOR = 0.15        # minimum spread (log units) so near-uniform pages do not blow up z
LOG_EPS_SIG, LOG_EPS_GRAD = 0.05, 5.0
MIN_TEXTURED = 12     # fewer textured blocks than this -> no statistics, no regions
MERGE_PX = 24         # boxes closer than this are merged
MIN_SIDE = 2 * BLOCK   # regions thinner than this (rules, underlines) are not plausible paste patches
MIN_BLOCKS = 4        # a region needs at least this many anomalous blocks
NOISE_MEDIAN = 5       # median-filter kernel for the noise residual
NOISE_SIDE = -1        # 0: flag both directions, -1: only blocks that are smoother than expected
LINE_MAX_ASPECT = 8      # ELA/noise regions more elongated than this are rules/table lines, not paste patches
LINE_MIN_SIDE = 12       # ...as are regions thinner than this in either direction
LINE_ON_FRAC = 0.7       # a region whose ink pixels lie >= this fraction on straight strokes is a line artefact
LINE_KERNEL = 45         # a stroke at least this long (px) in one direction counts as a straight line
LINE_MIN_INK = 30        # fewer ink pixels than this in a region: nothing to say about lines
SIG_BOTTOM = 0.65        # signature-like regions must lie in the bottom 35% of the page (centre y >= this fraction)
SIG_MAX_FILL = 0.25      # ink pixels / box area: handwriting is sparse
SIG_MIN_SKEL = 0.2       # skeleton length / ink pixels: thin strokes (<= ~5 px wide)
SIG_DARK = 150           # ink = pixels darker than this (gray); mean ink colour must be dark (blue or black pen)
SIG_MAX_PARTS = 4        # a signature is one or a few connected strokes; typed text breaks into many letters
SIG_MIN_SPAN = 0.5       # the ink must span at least this fraction of the box width
SIG_MIN_INK = 40
Z_THRESH = {"ela": 6.0, "noise": 8.0}
Z_SCALE = {"ela": 6.0, "noise": 6.0}   # z above threshold at which a region's score reaches ~0.63
PNG_PRESAVE_QUALITY = 95
FLAT_STD = 1.5          # block gray std below this = uniform colour
BANNER_DIST = 30        # ...and colour farther than this from the page's dominant colour = a bar/banner, not paper
BANNER_FRAC = 0.4       # a noise region whose box is >= this fraction banner blocks is dropped (header bars, rules)
# JPEG lattice / grid search (double-quantisation traces at a shifted 8x8 grid)
GRID_QS = tuple(range(50, 90, 5))   # earlier-compression qualities tried (standard IJG luminance tables)
GRID_NCO = 15                       # first AC coefficients in zig-zag order used per block
GRID_MIN_BIG = 4                    # a block needs this many coefficients with |c/Q| >= 1 to be informative
GRID_Z = 2.0                        # per-block z (vs uniform rounding error) to count as "conforming"
GRID_OWN_FRAC = 0.3                 # a lattice that fits >30% of blocks is the file's own: ignored
GRID_MIN_BLOCKS = 8                 # smallest cluster of conforming blocks
GRID_MIN_MEANZ = 3.3
GRID_MIN_FILL = 0.35                # cluster blocks / bounding-box blocks: rejects lines along edges
GRID_E0, GRID_ES = 7.0, 8.0         # cluster statistic sum(z)/sqrt(n): score reaches ~0.63 at E0 + ES


@dataclass
class Region:
    bbox: tuple[int, int, int, int]   # x, y, w, h in page-image pixels
    score: float                      # 0-1
    z: float                          # mean robust z of its blocks (copy-move: number of inlier matches)
    pair: Optional[tuple[int, int, int, int]] = None   # copy-move: the linked source box


@dataclass
class MapResult:
    name: str
    heatmap: np.ndarray               # uint8, same size as the input; brighter = more anomalous
    score: float                      # 0-1
    regions: list[Region] = field(default_factory=list)
    note: str = ""
    incomplete: bool = False          # the check hit its time budget and stopped early


# ---- io ---------------------------------------------------------------------
def load_bgr(path: str | Path) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot decode image: {path}")
    return img


def _jpeg_roundtrip(img: np.ndarray, quality: int) -> np.ndarray:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


# ---- block statistics ---------------------------------------------------------
def _block_mean(a: np.ndarray, B: int = BLOCK) -> np.ndarray:
    """Mean over exact BxB blocks (the ragged bottom/right edge is ignored), so block (i, j) = pixels [i*B, j*B]."""
    h, w = a.shape
    h2, w2 = max(h // B, 1) * B, max(w // B, 1) * B
    if h < B or w < B:
        return np.array([[a.mean()]], np.float32)
    return a[:h2, :w2].reshape(h2 // B, B, w2 // B, B).mean(axis=(1, 3), dtype=np.float32)


def _gradient(gray: np.ndarray) -> np.ndarray:
    g = gray.astype(np.float32)
    return cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)) / 4.0


def _norm_z(signal: np.ndarray, gray: np.ndarray, blocked: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Per-block robust z of log(signal / edge energy), and the textured-block mask.
    `signal` is full-resolution unless `blocked` (already one value per block)."""
    sig, grad = (signal if blocked else _block_mean(signal)), _block_mean(_gradient(gray))
    mask = grad > GRAD_MIN
    z = np.zeros_like(sig, dtype=np.float32)
    if mask.sum() < MIN_TEXTURED:
        return z, np.zeros_like(mask)
    lr = np.log((sig + LOG_EPS_SIG) / (grad + LOG_EPS_GRAD))
    med = np.median(lr[mask])
    spread = max(1.4826 * np.median(np.abs(lr[mask] - med)), Z_FLOOR)
    z[mask] = (lr[mask] - med) / spread
    return z, mask


def _merge_boxes(boxes: list[list[float]], gap: int) -> list[list[float]]:
    """boxes: [x0, y0, x1, y1, weight_sum, zsum, n]. Merge boxes closer than `gap` until stable."""
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]:
                    boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]),
                                a[4] + b[4], a[5] + b[5], a[6] + b[6]]
                    del boxes[j]
                    changed = True
                    break
            if changed:
                break
    return boxes


def line_masks(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(ink, strokes) pixel masks. Ink = clearly darker than the page's median. Strokes = the ink pixels that belong to
    long straight horizontal/vertical runs (header rules, table lines, underlines): morphological opening with a long
    1-px kernel, so letters and curved emblem rings never qualify."""
    ink = (cv2.GaussianBlur(gray, (3, 3), 0) < float(np.median(gray)) - 40).astype(np.uint8)
    h = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (LINE_KERNEL, 1)))
    v = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, LINE_KERNEL)))
    return ink, cv2.dilate(np.maximum(h, v), np.ones((3, 3), np.uint8)) & ink


def _is_line_region(box: tuple, masks: Optional[tuple]) -> bool:
    """Thin/elongated boxes, or boxes whose ink is mostly straight strokes, are line artefacts, not pasted patches."""
    x, y, w, h = box
    if min(w, h) < LINE_MIN_SIDE or max(w, h) / max(min(w, h), 1) > LINE_MAX_ASPECT:
        return True
    if masks is None:
        return False
    ink, strokes = masks[0][y:y + h, x:x + w], masks[1][y:y + h, x:x + w]
    n = int(ink.sum())
    return n >= LINE_MIN_INK and strokes.sum() >= LINE_ON_FRAC * n


def _skeleton_length(mask: np.ndarray) -> int:
    """Pixels in the morphological skeleton of a small binary mask."""
    m, skel = mask.astype(np.uint8).copy(), np.zeros_like(mask, np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))
    for _ in range(40):
        if not m.any():
            break
        er = cv2.erode(m, k)
        skel |= m & ~cv2.dilate(er, k)
        m = er
    return int(skel.sum())


def signature_like(img: np.ndarray, box: tuple) -> bool:
    """A region that looks like handwriting: bottom of the page, sparse thin dark curvy ink forming one or a few connected
    strokes that run across the box. Pen strokes are not straight lines (line filter) and are not text (many separate letters)."""
    x, y, w, h = box
    if (y + h / 2) < SIG_BOTTOM * img.shape[0] or w * h > 400 * 400:
        return False
    crop = img[y:y + h, x:x + w]
    if crop.size == 0:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    ink = (gray < SIG_DARK).astype(np.uint8)
    n_ink = int(ink.sum())
    if n_ink < SIG_MIN_INK or n_ink / (w * h) > SIG_MAX_FILL:
        return False
    if crop[ink > 0].max(axis=1).mean() > SIG_DARK:      # brightest channel of the ink pixels: dark blue / black pen
        return False
    if _skeleton_length(ink) / n_ink < SIG_MIN_SKEL:
        return False
    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    parts = [stats[i] for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= 10]
    if not parts or len(parts) > SIG_MAX_PARTS:
        return False
    span = max(p[cv2.CC_STAT_LEFT] + p[cv2.CC_STAT_WIDTH] for p in parts) - min(p[cv2.CC_STAT_LEFT] for p in parts)
    return span >= SIG_MIN_SPAN * w


def _regions(z: np.ndarray, mask: np.ndarray, kind: str, shape: tuple[int, int], side: int = 0,
             lines: Optional[tuple] = None) -> list[Region]:
    H, W = shape
    hit = ((np.abs(z) if side == 0 else -z) > Z_THRESH[kind]) & mask
    if not hit.any():
        return []
    n, labels = cv2.connectedComponents(cv2.dilate(hit.astype(np.uint8), np.ones((3, 3), np.uint8)))
    boxes = []
    for lab in range(1, n):
        ys, xs = np.nonzero((labels == lab) & hit)
        if len(xs) < MIN_BLOCKS:
            continue
        boxes.append([xs.min() * BLOCK, ys.min() * BLOCK, min((xs.max() + 1) * BLOCK, W), min((ys.max() + 1) * BLOCK, H),
                      0.0, float(np.abs(z[ys, xs]).sum()), len(xs)])
    out = []
    for x0, y0, x1, y1, _, zsum, cnt in _merge_boxes(boxes, MERGE_PX):
        zmean = zsum / cnt
        score = 1.0 - math.exp(-max(zmean - Z_THRESH[kind] + 1.0, 0.0) / Z_SCALE[kind])
        if min(x1 - x0, y1 - y0) < MIN_SIDE:
            continue
        box = (int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        if _is_line_region(box, lines):
            continue
        out.append(Region(box, float(score), float(zmean)))
    out.sort(key=lambda r: -r.score)
    return out


def _heatmap(z: np.ndarray, mask: np.ndarray, shape: tuple[int, int], kind: str) -> np.ndarray:
    cap = 2.5 * Z_THRESH[kind]
    small = np.clip(np.abs(z) * mask / cap, 0, 1) * 255
    return cv2.resize(small.astype(np.uint8), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _banner_blocks(img: np.ndarray) -> np.ndarray:
    """Block mask: uniform-colour blocks whose colour is not the page's dominant (paper) colour, e.g. header bars."""
    f = img.astype(np.float32)
    small = np.stack([_block_mean(f[..., c]) for c in range(3)], axis=-1)
    std = np.zeros(small.shape[:2], np.float32)
    for c in range(3):  # per-channel block std; flat = every channel uniform
        ch = f[..., c]
        std = np.maximum(std, np.sqrt(np.maximum(_block_mean(ch * ch) - _block_mean(ch) ** 2, 0)))
    flat = std < FLAT_STD
    q = (small // 16).astype(np.int32)                       # dominant colour = mode of coarsely quantised colours
    key = q[..., 0] * 256 + q[..., 1] * 16 + q[..., 2]
    dom = np.bincount(key.ravel()).argmax()
    dom_col = np.array([dom // 256, (dom // 16) % 16, dom % 16]) * 16 + 8
    far = np.abs(small.astype(np.int32) - dom_col).sum(axis=2) > BANNER_DIST
    return flat & far


def _drop_banner_regions(regions: list[Region], banner: np.ndarray) -> list[Region]:
    keep = []
    for r in regions:
        x, y, w, h = r.bbox
        sub = banner[y // BLOCK:(y + h + BLOCK - 1) // BLOCK, x // BLOCK:(x + w + BLOCK - 1) // BLOCK]
        if sub.size and sub.mean() >= BANNER_FRAC:
            continue
        keep.append(r)
    return keep


def _finish(name: str, kind: str, signal: np.ndarray, gray: np.ndarray, note: str = "") -> MapResult:
    z, mask = _norm_z(signal, gray)
    regions = _regions(z, mask, kind, gray.shape, lines=line_masks(gray))
    score = regions[0].score if regions else 0.0
    return MapResult(name, _heatmap(z, mask, gray.shape, kind), float(score), regions, note)


# ---- detectors ----------------------------------------------------------------
def ela(img: np.ndarray, quality: int = 90, source_png: bool = False) -> MapResult:
    """Error Level Analysis. If the source is a PNG (or a rendered PDF page) it has no JPEG history, so it is
    first saved once as JPEG (quality 95); ELA then only shows how that single save treats each region."""
    note = ""
    if source_png:
        img = _jpeg_roundtrip(img, PNG_PRESAVE_QUALITY)
        note = "Source is a PNG/rendered page: recompressed once as JPEG before ELA, so results are weaker evidence."
    diff = cv2.absdiff(img, _jpeg_roundtrip(img, quality)).max(axis=2).astype(np.float32)
    return _finish("ela", "ela", diff, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), note)


def noise_residual(img: np.ndarray) -> MapResult:
    """Median-filter residual; per-block residual variance compared with similarly textured blocks."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    res = gray.astype(np.float32) - cv2.medianBlur(gray, NOISE_MEDIAN).astype(np.float32)
    var = _block_mean(res * res) - _block_mean(res) ** 2          # block variance of the residual
    z, mask = _norm_z(np.maximum(var, 0), gray, blocked=True)
    regions = _drop_banner_regions(_regions(z, mask, "noise", gray.shape, NOISE_SIDE, lines=line_masks(gray)),
                                  _banner_blocks(img))
    return MapResult("noise", _heatmap(z, mask, gray.shape, "noise"), float(regions[0].score if regions else 0.0), regions)


# ---- JPEG lattice / grid (double quantisation at a shifted 8x8 grid) ---------------------------------
_IJG_LUMA = np.array([16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56,
                      14, 17, 22, 29, 51, 87, 80, 62, 18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92,
                      49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99], np.float32).reshape(8, 8)


def _zigzag(n: int) -> list[tuple[int, int]]:
    order = sorted(((u, v) for u in range(8) for v in range(8)), key=lambda t: (t[0] + t[1], t[1] if (t[0] + t[1]) % 2 else t[0]))
    return order[1:n + 1]  # skip DC


_ZZ = _zigzag(GRID_NCO)
_ZZ_U, _ZZ_V = np.array([u for u, _ in _ZZ]), np.array([v for _, v in _ZZ])
_DCT_M = np.array([[(math.sqrt(1 / 8) if k == 0 else math.sqrt(2 / 8)) * math.cos((2 * n + 1) * k * math.pi / 16)
                    for n in range(8)] for k in range(8)], np.float32)


def _qtable(q: int) -> np.ndarray:
    s = 5000 / q if q < 50 else 200 - 2 * q
    return np.clip(np.floor((_IJG_LUMA * s + 50) / 100), 1, 255)


def jpeg_grid(img: np.ndarray, source_jpeg: bool = True) -> MapResult:
    """Find regions that carry an earlier JPEG quantisation lattice at a different 8x8 grid offset and/or quality
    (the trace of content pasted in from another JPEG, even when the whole file was saved again at a higher quality).
    For every grid offset (64) and earlier quality (GRID_QS) each block's DCT coefficients are tested for closeness to
    multiples of that quality's quantiser; clusters of conforming blocks that are not the file's own lattice are regions.
    Meaningless for PNGs / rendered pages, which have no JPEG history: returns an empty result with a note."""
    t0 = time.perf_counter()
    incomplete = False
    H, W = img.shape[:2]
    heat = np.zeros((H, W), np.uint8)
    if not source_jpeg:
        return MapResult("grid", heat, 0.0, [], "Not a JPEG: no quantisation history to analyse.")
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) - 128.0
    cands: list[tuple[float, int, int, int, int, float]] = []   # (E, x, y, w, h, meanz)
    bz = np.zeros((H // 8, W // 8), np.float32)
    # A block is only ever used if GRID_MIN_BIG coefficients reach the finest table, so blocks without them (blank paper)
    # are skipped. This changes the cost, not the result.
    qmin = _qtable(max(GRID_QS))[_ZZ_U, _ZZ_V]
    for oy in range(8):
        for ox in range(8):
            if time.perf_counter() - t0 > GRID_BUDGET_S:
                incomplete = True
                break
            nby, nbx = (H - oy) // 8, (W - ox) // 8
            if nby < 2 or nbx < 2:
                continue
            blk = gray[oy:oy + nby * 8, ox:ox + nbx * 8].reshape(nby, 8, nbx, 8).transpose(0, 2, 1, 3)
            ay, ax = np.nonzero(np.ptp(blk.reshape(nby, nbx, 64), axis=-1) >= 2)      # flat blocks have no AC energy
            coef = (_DCT_M @ blk[ay, ax] @ _DCT_M.T)[:, _ZZ_U, _ZZ_V]     # (active blocks, GRID_NCO)
            act = (np.abs(coef) >= qmin).sum(-1) >= GRID_MIN_BIG
            ay, ax, coef = ay[act], ax[act], coef[act]
            if len(ay) < MIN_TEXTURED:
                continue
            for q in GRID_QS:
                r = coef / _qtable(q)[_ZZ_U, _ZZ_V].astype(np.float32)
                big = np.abs(r) >= 1.0
                cnt = big.sum(-1)
                valid = cnt >= GRID_MIN_BIG
                if valid.sum() < MIN_TEXTURED:
                    continue
                err = (np.abs(r - np.round(r)) * big).sum(-1) / np.maximum(cnt, 1)
                z = np.where(valid, (0.25 - err) * np.sqrt(cnt) / 0.1443, 0.0)
                conf = z > GRID_Z
                if conf.sum() / valid.sum() > GRID_OWN_FRAC:               # the file's own lattice
                    continue
                if conf.sum() < GRID_MIN_BLOCKS:
                    continue
                zmap = np.zeros((nby, nbx), np.float32)
                zmap[ay, ax] = z
                z, conf = zmap, zmap > GRID_Z
                n, lab, stats, _ = cv2.connectedComponentsWithStats(conf.astype(np.uint8), connectivity=8)
                # One pass over the image gives every component's pixels (row-major, as np.nonzero(lab == c) would).
                keep = [c for c in range(1, n) if stats[c, cv2.CC_STAT_AREA] >= GRID_MIN_BLOCKS]
                if not keep:
                    continue
                ys_all, xs_all = np.nonzero(lab)
                labs = lab[ys_all, xs_all]
                order = np.argsort(labs, kind="stable")
                ys_all, xs_all, labs = ys_all[order], xs_all[order], labs[order]
                starts = np.searchsorted(labs, np.arange(n), side="left")
                ends = np.searchsorted(labs, np.arange(n), side="right")
                for c in keep:
                    ys, xs = ys_all[starts[c]:ends[c]], xs_all[starts[c]:ends[c]]
                    if len(xs) < GRID_MIN_BLOCKS:
                        continue
                    zz = z[ys, xs]
                    nbw, nbh = int(xs.max()) - int(xs.min()) + 1, int(ys.max()) - int(ys.min()) + 1
                    if zz.mean() < GRID_MIN_MEANZ or min(nbw, nbh) < 2 or len(xs) / (nbw * nbh) < GRID_MIN_FILL:
                        continue
                    cands.append((float(zz.sum() / math.sqrt(len(xs))), ox + int(xs.min()) * 8, oy + int(ys.min()) * 8,
                                  (int(xs.max()) - int(xs.min()) + 1) * 8, (int(ys.max()) - int(ys.min()) + 1) * 8, float(zz.mean())))
                    by, bx = (np.clip((ys * 8 + oy) // 8, 0, bz.shape[0] - 1), np.clip((xs * 8 + ox) // 8, 0, bz.shape[1] - 1))
                    bz[by, bx] = np.maximum(bz[by, bx], zz)
    cands.sort(reverse=True)
    regions: list[Region] = []
    for E, x, y, w, h, mz in cands:                        # greedy: strongest first, drop heavy overlaps
        if any(_iou((x, y, w, h), r.bbox) > 0.3 for r in regions):
            continue
        regions.append(Region((x, y, w, h), float(1.0 - math.exp(-max(E - GRID_E0, 0.0) / GRID_ES)), mz))
    regions = _merge_regions([r for r in regions if r.score > 0], MERGE_PX)
    heat = cv2.resize(np.clip(bz / 6.0, 0, 1) * 255, (W, H), interpolation=cv2.INTER_NEAREST).astype(np.uint8)
    return MapResult("grid", heat, float(regions[0].score if regions else 0.0), regions, incomplete=incomplete)


def _merge_regions(regions: list[Region], gap: int) -> list[Region]:
    """Merge regions whose boxes are closer than `gap`; the merged region keeps the best score."""
    regs = [[r.bbox[0], r.bbox[1], r.bbox[0] + r.bbox[2], r.bbox[1] + r.bbox[3], r.score, r.z] for r in regions]
    changed = True
    while changed:
        changed = False
        for i in range(len(regs)):
            for j in range(i + 1, len(regs)):
                a, b = regs[i], regs[j]
                if a[0] - gap <= b[2] and b[0] - gap <= a[2] and a[1] - gap <= b[3] and b[1] - gap <= a[3]:
                    regs[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), max(a[4], b[4]), max(a[5], b[5])]
                    del regs[j]
                    changed = True
                    break
            if changed:
                break
    out = [Region((x0, y0, x1 - x0, y1 - y0), sc, z) for x0, y0, x1, y1, sc, z in regs]
    return sorted(out, key=lambda r: -r.score)


# ---- copy-move (SIFT self-matching) ---------------------------------------------------
CM_MAX_KP = 20000     # SIFT keypoints kept per page; 5000 starved dense scans (the clone region lost its keypoints)
CM_RATIO = 0.72          # 0.6 missed rescaled clones; chosen on DEV clones + genuine pages
CM_MIN_DIST = 20
CM_EPS = 10.0            # DBSCAN radius on offset vectors (px); allows ~0.9-1.1x rescaled clones
CM_MIN_MATCHES = 8
CM_MIN_AREA_FRAC = 0.0   # off: a share-of-page limit threw away small edits on large scans (CM_MIN_SIDE still applies)
CM_MIN_SIDE = 32         # thinner clusters are repeated glyphs on a text line
CM_MIN_SIDE_PDF = 48     # rendered PDF pages: a repeated word is pixel-identical by construction, so one text line is no evidence
CM_PAD = 8
CM_TEXT_H = 120         # a purely horizontal shift with boxes shorter than this = the same words on one text line
CM_MAX_ASPECT = 5.0     # long thin strips = repeated text columns/lines (looser matching finds more of them)
CM_LONG_SIDE = 2400     # SIFT runs on the page scaled to this long side; a 35 MP scan needed over 7 GB otherwise
CM_BUDGET_S = 4.0       # copy-move stops after this many seconds and says so (never a silent clean result)
GRID_BUDGET_S = 8.0     # JPEG grid check stops after this many seconds and says so


def _self_match(des: np.ndarray, chunk: int = 1024) -> tuple[np.ndarray, np.ndarray]:
    """(indices, distances) of the two nearest OTHER descriptors of every descriptor, in blocks so memory stays small."""
    d = des.astype(np.float32)
    sq = (d * d).sum(1)
    idx, dist = np.empty((len(d), 2), np.int64), np.empty((len(d), 2), np.float32)
    for i in range(0, len(d), chunk):
        D = sq[i:i + chunk, None] + sq[None] - 2.0 * (d[i:i + chunk] @ d.T)
        n = len(D)
        D[np.arange(n), i + np.arange(n)] = np.inf                # skip the self-match
        part = np.argpartition(D, 1, axis=1)[:, :2]
        v = np.take_along_axis(D, part, 1)
        o = np.argsort(v, axis=1)
        idx[i:i + n] = np.take_along_axis(part, o, 1)
        dist[i:i + n] = np.sqrt(np.maximum(np.take_along_axis(v, o, 1), 0))
    return idx, dist


CM_MIN_SAME = 0.5       # a real copy keeps its pixels: 0.61 or more on 34 known copies; repeated printed words are often far below
CM_MIN_SAME_TEXT = 0.9  # a strip as low as a line or two of print must be nearly identical, or it is the same phrase printed twice
CM_LINE_H = 48          # height (px on a page of 1600 px) of such a strip


def _sameness(gray: np.ndarray, M: np.ndarray, s: float, dst: tuple) -> float:
    """-1..1: how alike the fine detail of the two areas is, once the source is laid over the target."""
    x, y, w, h = (max(int(round(v * s)), 0) for v in dst)
    A = M.astype(np.float64).copy()
    A[:, 2] = A[:, 2] * s - (x, y)
    g = gray.astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 3)
    b = hp[y:y + h, x:x + w]
    if b.size < 64:
        return 1.0
    a = cv2.warpAffine(hp, A, (b.shape[1], b.shape[0]), flags=cv2.INTER_LINEAR)
    return float(((a - a.mean()) * (b - b.mean())).mean() / (a.std() * b.std() + 1e-6))


def copy_move(img: np.ndarray, rendered_pdf: bool = False) -> MapResult:
    """Copy-move: SIFT keypoints matched against the same image; pairs clustered by offset (DBSCAN) and verified
    with a RANSAC similarity transform. Each region is a target box linked to its source box (Region.pair).
    Repeated glyphs (thin clusters), self-similar emblems (source and target overlap) and tiny areas are ignored."""
    from sklearn.cluster import DBSCAN
    min_side = CM_MIN_SIDE_PDF if rendered_pdf else CM_MIN_SIDE
    t0 = time.perf_counter()
    incomplete = False
    H, W = img.shape[:2]
    heat = np.zeros((H, W), np.uint8)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    s = min(1.0, CM_LONG_SIDE / max(H, W))
    if s < 1.0:
        gray = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    kps, des = cv2.SIFT_create(nfeatures=CM_MAX_KP).detectAndCompute(gray, None)
    if des is None or len(kps) < CM_MIN_MATCHES * 2:
        return MapResult("copy_move", heat, 0.0, [])
    pairs = set()
    pts = np.array([k.pt for k in kps], np.float64) / s          # back to page pixels
    idx, dist = _self_match(des)
    for i in np.nonzero(dist[:, 0] < CM_RATIO * dist[:, 1])[0]:
        a, b = tuple(pts[i]), tuple(pts[idx[i, 0]])
        if math.hypot(a[0] - b[0], a[1] - b[1]) < CM_MIN_DIST:
            continue
        if (b[0], b[1]) < (a[0], a[1]):                           # canonical direction so offsets cluster
            a, b = b, a
        pairs.add((round(a[0], 1), round(a[1], 1), round(b[0], 1), round(b[1], 1)))
    if len(pairs) < CM_MIN_MATCHES:
        return MapResult("copy_move", heat, 0.0, [])
    P = np.array(sorted(pairs), np.float32)
    labels = DBSCAN(eps=CM_EPS / s, min_samples=4).fit(P[:, 2:] - P[:, :2]).labels_
    regions: list[Region] = []
    for lab in set(labels) - {-1}:
        if time.perf_counter() - t0 > CM_BUDGET_S:
            incomplete = True
            break
        c = P[labels == lab]
        if len(c) < CM_MIN_MATCHES:
            continue
        M, inl = cv2.estimateAffinePartial2D(np.ascontiguousarray(c[:, :2]).reshape(-1, 1, 2), np.ascontiguousarray(c[:, 2:]).reshape(-1, 1, 2), method=cv2.RANSAC, ransacReprojThreshold=4.0 / s)
        if M is None:
            continue
        c_in = c[inl.ravel().astype(bool)]
        n_in = len(c_in)
        if n_in < CM_MIN_MATCHES:
            continue

        def box(pts):
            x0, y0 = np.maximum(pts.min(0) - CM_PAD, 0)
            x1, y1 = np.minimum(pts.max(0) + CM_PAD, [W, H])
            return int(x0), int(y0), int(x1 - x0), int(y1 - y0)
        src, dst = box(c_in[:, :2]), box(c_in[:, 2:])
        if min(src[2], src[3], dst[2], dst[3]) < min_side:
            continue
        if min(src[2] * src[3], dst[2] * dst[3]) < CM_MIN_AREA_FRAC * H * W:
            continue
        if _iou(src, dst) > 0:                                     # self-similar pattern (e.g. a symmetric emblem)
            continue
        dy = float(np.median(c_in[:, 3] - c_in[:, 1]))
        if abs(dy) <= 2 and max(src[3], dst[3]) < CM_TEXT_H:     # glyph repeats along a text line
            continue
        if max(dst[2], dst[3]) / max(min(dst[2], dst[3]), 1) > CM_MAX_ASPECT:
            continue
        same = _sameness(gray, M, s, dst)
        line = max(dst[3], src[3]) * 1600 / max(H, W) <= CM_LINE_H
        if same < (CM_MIN_SAME_TEXT if line else CM_MIN_SAME):    # similar shapes, not the same pixels
            continue
        score = (1.0 - math.exp(-(n_in - CM_MIN_MATCHES + 4) / 20.0)) * (n_in / len(c)) ** 0.5
        regions.append(Region(dst, float(score), float(n_in), pair=src))
        for x0, y0, x1, y1 in c_in:
            cv2.line(heat, (int(x0), int(y0)), (int(x1), int(y1)), 255, 1)
        for bx, by, bw, bh in (src, dst):
            cv2.rectangle(heat, (bx, by), (bx + bw, by + bh), 160, 2)
    regions.sort(key=lambda r: -r.score)
    return MapResult("copy_move", heat, float(regions[0].score if regions else 0.0), regions, incomplete=incomplete)


def _iou(a, b) -> float:
    iw = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    ih = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter)


FINDING_TYPE = {"ela": "ela_region", "noise": "noise_inconsistency", "grid": "jpeg_grid", "copy_move": "copy_move"}


# ---- file-level analysis ---------------------------------------------------------
def _fmt(b) -> str:
    return "x={}, y={}, w={}, h={}".format(*b) if b else "?"


def _reason(method: str, r: Region, note: str) -> str:
    if method == "ela":
        base = (f"Error-level analysis: this region recompresses differently from comparable text/edges on the page "
                f"(robust z={r.z:.1f}), which can indicate pasted or re-edited content.")
    elif method == "copy_move":
        base = (f"Copy-move: this region ({_fmt(r.bbox)}) duplicates another part of the same page ({_fmt(r.pair)}); "
                f"{int(r.z)} matching keypoints agree on one shift/scale, which can indicate a cloned stamp or signature.")
    elif method == "grid":
        base = (f"JPEG grid/quantisation: this region carries an earlier JPEG compression lattice (different 8x8 grid "
                f"offset and/or quality) than the rest of the file (cluster z={r.z:.1f}), which can indicate content pasted "
                f"from another JPEG.")
    else:
        base = (f"Noise residual: local noise texture here is inconsistent with the rest of the page "
                f"(robust z={r.z:.1f}), which can indicate content from a different source.")
    return base + (" " + note if note else "")


def analyse(file_id: int, conn=None, actor: str = "system", save_heatmaps: bool = True) -> ModuleResult:
    """Run Module B on every page of a file's working copy; store findings; return the ModuleResult."""
    from core.config import load_config
    own = conn is None
    if own:
        conn = store.connect(resolve(load_config()["paths"]["db"]))
    try:
        f = intake.get_file_row(conn, file_id)
        out_dir = intake.file_path(f).with_name(intake.file_path(f).name + ".heatmaps")
        source_png = f.mime != "image/jpeg"   # PNGs and rendered PDF pages have no JPEG history
        findings: list[Finding] = []
        method_scores: list[float] = []
        store.clear_findings(conn, file_id, "B")
        for page_no, page_path in enumerate(intake.page_images(f), start=1):
            img = load_bgr(page_path)
            for res in (ela(img, source_png=source_png), noise_residual(img), jpeg_grid(img, source_jpeg=not source_png),
                        copy_move(img, rendered_pdf=f.mime == "application/pdf")):
                ref = ""
                if res.incomplete:   # never a silent clean result: say the check did not finish
                    label = {"copy_move": "Copy-move", "grid": "JPEG grid"}.get(res.name, res.name)
                    inc = Finding(file_id, "B", "check_incomplete", 0.0,
                                  f"[INFO] {label} check incomplete: it stopped at its time budget, so this page was not fully checked. "
                                  "A missing finding from it means nothing.", page_no, None, "")
                    inc.finding_id = store.add_finding(conn, inc)
                    findings.append(inc)
                if save_heatmaps:
                    out_dir.mkdir(exist_ok=True)
                    hp = out_dir / f"{res.name}_p{page_no:03d}.png"
                    cv2.imwrite(str(hp), res.heatmap)
                    ref = intake._store_path(hp)
                sig = [res.name in ("ela", "noise") and signature_like(img, r.bbox) for r in res.regions]
                method_scores.append(res.score if not any(sig) else max((r.score for r, sg in zip(res.regions, sig) if not sg), default=0.0))
                for r, sg in zip(res.regions, sig):
                    reason = _reason(res.name, r, res.note)
                    if sg:   # handwriting is not a pasted patch: keep the note, score 0
                        reason = ("[INFO] Looks like a handwritten signature (sparse thin dark strokes at the foot of the page), "
                                  "so this noise/ELA anomaly is not treated as evidence. Original note: " + reason)
                    fnd = Finding(file_id, "B", FINDING_TYPE[res.name], 0.0 if sg else round(r.score, 4), reason, page_no, r.bbox, ref)
                    fnd.finding_id = store.add_finding(conn, fnd)
                    findings.append(fnd)
                    if r.pair:  # copy-move: the source box is its own (linked) finding
                        src = Finding(file_id, "B", "copy_move_source", round(r.score, 4),
                                      f"Copy-move source of the region at {_fmt(r.bbox)} (finding {fnd.finding_id}). "
                                      + _reason(res.name, r, res.note), page_no, r.pair, ref)
                        src.finding_id = store.add_finding(conn, src)
                        findings.append(src)
        score = max(method_scores, default=0.0)
        store.log_custody(conn, file_id, "analyse", actor,
                          json.dumps({"module": "B", "score": round(score, 4), "findings": len(findings)}))
        return ModuleResult("B", float(score), findings)
    finally:
        if own:
            conn.close()
