"""Module B: tamper detection (ELA, noise residual; copy-move comes later).

Both detectors work on uint8 BGR images (OpenCV) and return a MapResult: a uint8 heatmap, a 0-1 score and
bounding-box regions. Raw ELA / noise energy is dominated by text and edges, so each block's signal is
normalised by its own edge energy and compared only with other *textured* blocks of the same image
(robust z-score). Flat background blocks never vote. A region is a cluster of blocks whose normalised
signal differs from the rest of the page, i.e. content with a different processing history.
"""
from __future__ import annotations

import json
import math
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
Z_THRESH = {"ela": 6.0, "noise": 8.0}
Z_SCALE = {"ela": 6.0, "noise": 6.0}   # z above threshold at which a region's score reaches ~0.63
PNG_PRESAVE_QUALITY = 95


@dataclass
class Region:
    bbox: tuple[int, int, int, int]   # x, y, w, h in page-image pixels
    score: float                      # 0-1
    z: float                          # mean robust z of its blocks


@dataclass
class MapResult:
    name: str
    heatmap: np.ndarray               # uint8, same size as the input; brighter = more anomalous
    score: float                      # 0-1
    regions: list[Region] = field(default_factory=list)
    note: str = ""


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
    h, w = a.shape
    return cv2.resize(a, (max(w // B, 1), max(h // B, 1)), interpolation=cv2.INTER_AREA)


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


def _regions(z: np.ndarray, mask: np.ndarray, kind: str, shape: tuple[int, int], side: int = 0) -> list[Region]:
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
        out.append(Region((int(x0), int(y0), int(x1 - x0), int(y1 - y0)), float(score), float(zmean)))
    out.sort(key=lambda r: -r.score)
    return out


def _heatmap(z: np.ndarray, mask: np.ndarray, shape: tuple[int, int], kind: str) -> np.ndarray:
    cap = 2.5 * Z_THRESH[kind]
    small = np.clip(np.abs(z) * mask / cap, 0, 1) * 255
    return cv2.resize(small.astype(np.uint8), (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)


def _finish(name: str, kind: str, signal: np.ndarray, gray: np.ndarray, note: str = "") -> MapResult:
    z, mask = _norm_z(signal, gray)
    regions = _regions(z, mask, kind, gray.shape)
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
    regions = _regions(z, mask, "noise", gray.shape, NOISE_SIDE)
    return MapResult("noise", _heatmap(z, mask, gray.shape, "noise"), float(regions[0].score if regions else 0.0), regions)


# ---- file-level analysis ---------------------------------------------------------
def _reason(method: str, r: Region, note: str) -> str:
    if method == "ela":
        base = (f"Error-level analysis: this region recompresses differently from comparable text/edges on the page "
                f"(robust z={r.z:.1f}), which can indicate pasted or re-edited content.")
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
            for res in (ela(img, source_png=source_png), noise_residual(img)):
                ref = ""
                if save_heatmaps:
                    out_dir.mkdir(exist_ok=True)
                    hp = out_dir / f"{res.name}_p{page_no:03d}.png"
                    cv2.imwrite(str(hp), res.heatmap)
                    ref = intake._store_path(hp)
                method_scores.append(res.score)
                for r in res.regions:
                    fnd = Finding(file_id, "B", "ela_region" if res.name == "ela" else "noise_inconsistency",
                                  round(r.score, 4), _reason(res.name, r, res.note), page_no, r.bbox, ref)
                    fnd.finding_id = store.add_finding(conn, fnd)
                    findings.append(fnd)
        score = max(method_scores, default=0.0)
        store.log_custody(conn, file_id, "analyse", actor,
                          json.dumps({"module": "B", "score": round(score, 4), "findings": len(findings)}))
        return ModuleResult("B", float(score), findings)
    finally:
        if own:
            conn.close()
