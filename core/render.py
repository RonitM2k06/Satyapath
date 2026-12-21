"""Rendering helpers shared by the UI and the PDF report: page image, heatmap overlay, finding boxes."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

import cv2
import numpy as np

from core import intake
from core.models import EvidenceFile, Finding
from core.tamper import load_bgr

HEATMAP_METHODS = {"ela": "Error level (ELA)", "noise": "Noise residual", "grid": "JPEG grid", "copy_move": "Copy-move"}
ORANGE = (40, 140, 242)    # BGR of #F28C28
NAVY = (58, 31, 11)        # BGR of #0B1F3A


def page_image(f: EvidenceFile, page: int = 1) -> np.ndarray:
    imgs = intake.page_images(f)
    return load_bgr(imgs[min(max(page, 1), len(imgs)) - 1])


def heatmaps_dir(f: EvidenceFile) -> Path:
    p = intake.file_path(f)
    return p.with_name(p.name + ".heatmaps")


def available_heatmaps(f: EvidenceFile, page: int = 1) -> list[str]:
    d = heatmaps_dir(f)
    return [m for m in HEATMAP_METHODS if (d / f"{m}_p{page:03d}.png").is_file()]


def overlay_heatmap(img: np.ndarray, heat: np.ndarray, alpha: float = 0.6) -> np.ndarray:
    """Blend a colourised heatmap over the page; pixels with no signal stay untouched."""
    if heat.shape[:2] != img.shape[:2]:
        heat = cv2.resize(heat, (img.shape[1], img.shape[0]))
    colour = cv2.applyColorMap(heat, cv2.COLORMAP_INFERNO)
    w = (np.clip(heat.astype(np.float32) / 255.0, 0, 1) * alpha)[..., None]
    w = np.where(heat[..., None] > 20, np.maximum(w, 0.15), 0.0)
    return (img * (1 - w) + colour * w).astype(np.uint8)


def draw_boxes(img: np.ndarray, findings: Iterable[Finding], selected_id: Optional[int] = None) -> np.ndarray:
    out = img.copy()
    t = max(2, round(max(img.shape[:2]) / 600))
    for fd in findings:
        if not fd.bbox:
            continue
        x, y, w, h = fd.bbox
        sel = fd.finding_id == selected_id
        cv2.rectangle(out, (x, y), (x + w, y + h), ORANGE if sel else NAVY, t * 2 if sel else t)
        if sel:
            label = f"#{fd.finding_id} {fd.type}"
            cv2.putText(out, label, (x, max(14, y - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5 * t, ORANGE, t)
    return out


def render(f: EvidenceFile, page: int = 1, heatmap: Optional[str] = None, findings: Iterable[Finding] = (),
           selected_id: Optional[int] = None, max_side: int = 1800) -> np.ndarray:
    """RGB image of a page: original or with a heatmap overlay, finding boxes drawn, downscaled to `max_side`."""
    img = page_image(f, page)
    if heatmap:
        hp = heatmaps_dir(f) / f"{heatmap}_p{page:03d}.png"
        if hp.is_file():
            img = overlay_heatmap(img, cv2.imdecode(np.fromfile(str(hp), np.uint8), cv2.IMREAD_GRAYSCALE))
    img = draw_boxes(img, [x for x in findings if x.page == page], selected_id)
    s = max_side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
