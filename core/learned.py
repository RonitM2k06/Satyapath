"""The trained edit detectors (ONNX, on the CPU). Experimental: their output is shown to the officer and never changes the score or verdict."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Optional

import cv2
import numpy as np

from core.config import ROOT

MODELS = {"upi": "Payment screenshots", "receipt": "Receipts and bills"}
MAX_PIXELS = 12_000_000


def folder(key: str):
    return ROOT / "models" / key


def available() -> list[str]:
    return [k for k in MODELS if (folder(k) / "upi_tamper.onnx").exists() and (folder(k) / "upi_tamper.json").exists()]


def measured(key: str) -> Optional[str]:
    """What the model did on its validation images, from the file that the training wrote."""
    p = folder(key) / "val_results.md"
    t = p.read_text(encoding="utf-8") if p.exists() else ""
    f, g = (re.search(rf"\| {name} \| [\d.]+ \((\d+)/(\d+)\)", t) for name in ("recall", "false-alarm rate"))
    return f"On validation images it found {f[1]} of {f[2]} edits and wrongly flagged {g[1]} of {g[2]} genuine images." if f and g else None


@lru_cache(maxsize=2)
def _session(path: str, mtime: float):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 4
    return ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])


def _to_input(bgr):
    """Must stay the same as to_input() in upi_model/predict_upi.py, which the training used."""
    f = bgr[..., ::-1].astype(np.float32) / 255.0
    g = f.mean(axis=2)
    d = np.clip((g - cv2.GaussianBlur(g, (0, 0), 1.5)) * 8.0, -3, 3)
    x = (f - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    return np.concatenate([x.transpose(2, 0, 1), d[None]]).astype(np.float32)


def probability(net, bgr) -> np.ndarray:
    """Edit probability of every pixel; the image is processed in overlapping bands to limit memory."""
    x = _to_input(bgr)
    H, W = x.shape[1:]
    pw, out, band, over, y = (32 - W % 32) % 32, np.zeros((H, W), np.float32), 1024, 128, 0
    while True:
        y1 = min(H, y + band)
        y0 = max(0, y1 - band)
        t = x[:, y0:y1]
        lo = net.run(None, {"x": np.pad(t, ((0, 0), (0, (32 - t.shape[1] % 32) % 32), (0, pw)), mode="edge")[None]})[0][0, 0]
        cut = 0 if y0 == 0 else over // 2
        out[y0 + cut:y1] = (1 / (1 + np.exp(-np.clip(lo, -30, 30))))[cut:y1 - y0, :W]
        if y1 == H:
            return out
        y = y1 - over


def check(key: str, bgr) -> dict:
    """{score 0-1, flagged, boxes [(x, y, w, h)], overlay (RGB), resized}"""
    p = folder(key) / "upi_tamper.onnx"
    thr = float(json.loads(p.with_suffix(".json").read_text())["threshold"])
    s = min(1.0, (MAX_PIXELS / (bgr.shape[0] * bgr.shape[1])) ** .5)
    img = cv2.resize(bgr, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else bgr
    prob = probability(_session(str(p), p.stat().st_mtime), img)
    score = float(cv2.blur(prob, (11, 11)).max())
    m = (prob > .5).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(m, np.ones((9, 9), np.uint8)))
    boxes = [tuple(int(v) for v in st[i][:4]) for i in range(1, n) if st[i][4] >= 150] if score >= thr else []
    over = img.copy()
    if boxes:
        over[m > 0] = (over[m > 0] * .55 + np.array([40, 40, 220]) * .45).astype(np.uint8)
    for x, y, w, h in boxes:
        cv2.rectangle(over, (x - 4, y - 4), (x + w + 4, y + h + 4), (40, 140, 242), max(2, img.shape[1] // 400))
    return dict(score=score, flagged=score >= thr, boxes=boxes, overlay=cv2.cvtColor(over, cv2.COLOR_BGR2RGB), resized=s < 1)
