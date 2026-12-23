"""Deepfake check for pictures, on the CPU: swapped or altered faces (GenD, WACV 2026) and pictures made or edited by AI
(Community Forensics, CVPR 2025, for older tools; Sieve v0.14, the same network trained further on Gemini, GPT Image and others, for newer ones). The team's own model (deepfake_model/train_faces.py, OpenForensics pictures) covers swapped faces in small, low-quality photos.
Experimental: a result is a reason to look closer. It never changes a file's score or verdict."""
from __future__ import annotations

import json
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from core.config import ROOT

DIR = ROOT / "models" / "deepfake"
FACE, PICTURE, NEWER, FINDER = "face_swap.onnx", "ai_picture.onnx", "ai_newer.onnx", "face_finder.onnx"
PHOTO = "face_small.onnx"
# (sure, unsure). Chosen on 64 ordinary photos of real people, on which the face model often gives 0.3-0.8. models/deepfake/calibrated.json can replace them.
LIMITS = {"face": (0.95, 0.90), "picture": (0.90, 0.50), "newer": (0.80, 0.65), "photo": (0.80, 0.26)}
MIN_FACE, MAX_FACES = 80, 10       # pixels, faces
CLIP = np.array([.48145466, .4578275, .40821073], np.float32), np.array([.26862954, .26130258, .27577711], np.float32)
INET = np.array([.485, .456, .406], np.float32), np.array([.229, .224, .225], np.float32)
POINTS = np.array([[.34, .46], [.66, .46], [.5, .64], [.37, .82], [.63, .82]], np.float32)      # eyes, nose, mouth corners in the aligned face


def available() -> dict:
    return dict(face=(DIR / FACE).exists() and (DIR / FINDER).exists(), picture=(DIR / PICTURE).exists(), newer=(DIR / NEWER).exists(),
                photo=(DIR / PHOTO).exists() and (DIR / FINDER).exists())


def limits(kind: str) -> tuple[float, float]:
    """(sure, unsure) cut-offs of 'face', 'picture', 'newer' or 'photo'."""
    p = DIR / "calibrated.json"
    d = json.loads(p.read_text()).get(kind) if p.exists() else None
    return (float(d["sure"]), float(d["unsure"])) if d else LIMITS[kind]


def level(kind: str, score: float) -> str:
    sure, unsure = limits(kind)
    return "bad" if score >= sure else "warn" if score >= unsure else "ok"


@lru_cache(maxsize=4)
def _net(path: str, mtime: float):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 4
    return ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])


def _infer(net, x: np.ndarray) -> np.ndarray:
    return net.run(None, {net.get_inputs()[0].name: x[None].astype(np.float32)})[0].reshape(-1)


def _run(name: str, x: np.ndarray) -> np.ndarray:
    p = DIR / name
    return _infer(_net(str(p), p.stat().st_mtime), x)


def _prepare(rgb: np.ndarray, resize: int, crop: int, norm, how) -> np.ndarray:
    """Shortest side to `resize`, middle `crop` x `crop`, normalised: the same steps as in the models' own code."""
    im = Image.fromarray(rgb)
    w, h = im.size
    im = im.resize((resize, int(resize * h / w)) if w <= h else (int(resize * w / h), resize), how)
    a, b = round((im.width - crop) / 2), round((im.height - crop) / 2)
    x = np.asarray(im.crop((a, b, a + crop, b + crop)), np.float32) / 255
    return ((x - norm[0]) / norm[1]).transpose(2, 0, 1)


def find_faces(bgr: np.ndarray) -> list[dict]:
    """[{box (x, y, w, h), points 5 x 2}], largest first."""
    k = min(1.0, 1280 / max(bgr.shape[:2]))
    im = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else bgr
    d = cv2.FaceDetectorYN.create(str(DIR / FINDER), "", im.shape[1::-1], .75)
    r = d.detect(im)[1]
    out = [dict(box=tuple(int(round(v / k)) for v in q[:4]), points=q[4:14].reshape(5, 2) / k) for q in (r if r is not None else [])]
    return sorted(out, key=lambda f: -f["box"][2] * f["box"][3])


def align(bgr: np.ndarray, points: np.ndarray, size: int | None = None, scale: float = 1.3) -> np.ndarray:
    """The upright face crop that the face model was trained on (30% margin). Without a size it keeps the picture's own resolution."""
    if size is None:
        far = lambda p: np.linalg.norm(p[:, None] - p[None], axis=-1)[np.triu_indices(5, 1)]  # noqa: E731
        size = int(np.clip(round(float((far(points) / far(POINTS)).mean()) * scale), 64, 2048))
    dst = (POINTS + (scale - 1) / 2) / scale * size
    m = cv2.estimateAffinePartial2D(points.astype(np.float32), dst.astype(np.float32), method=cv2.LMEDS)[0]
    return cv2.warpAffine(bgr, m, (size, size), flags=cv2.INTER_LINEAR)


def wide_crop(bgr: np.ndarray, box) -> np.ndarray:
    """A square around the face with hair and shoulders, 1.9 times the face height where the picture is large enough, as in the OpenForensics face pictures."""
    x, y, w, h = box
    H, W = bgr.shape[:2]
    n = min(int(round(1.9 * h)), H, W)
    a = min(max(int(round(x + w / 2 - n / 2)), 0), W - n)
    b = min(max(int(round(y + h / 2 - n / 2)), 0), H - n)
    return bgr[b:b + n, a:a + n]


def face_score(crop_bgr: np.ndarray) -> float:
    y = _run(FACE, _prepare(crop_bgr[..., ::-1], 224, 224, CLIP, Image.BICUBIC))
    e = np.exp(y - y.max())
    return float(e[1] / e.sum())                                        # 0 = genuine, 1 = altered


def _photo_once(bgr: np.ndarray, box) -> float:
    """The team's own model: the face with its surroundings, prepared as in deepfake_model/train_faces.py."""
    im = wide_crop(bgr, box)
    im = cv2.resize(im, (224, 224), interpolation=cv2.INTER_AREA if im.shape[0] > 224 else cv2.INTER_LINEAR)[..., ::-1]
    y = float(_run(PHOTO, ((im.astype(np.float32) / 255 - INET[0]) / INET[1]).transpose(2, 0, 1))[0])
    return float(1 / (1 + np.exp(-np.clip(y, -30, 30))))


def picture_score(bgr: np.ndarray) -> float:
    y = float(_run(PICTURE, _prepare(bgr[..., ::-1], 440, 384, INET, Image.BILINEAR))[0])
    return float(1 / (1 + np.exp(-np.clip(y, -30, 30))))


def _newer_once(bgr: np.ndarray) -> float:
    """Sieve's own steps: a borderline picture gets a second look at its original resolution, and the two are averaged."""
    def look(resize):
        return float(_run(NEWER, _prepare(bgr[..., ::-1], resize, 384, INET, Image.BILINEAR))[0])

    def prob(z):
        return float(1 / (1 + np.exp(-np.clip(z + .2, -30, 30))))
    z = look(440)
    if .25 <= prob(z) <= .85:
        z = (z + look(max(min(bgr.shape[:2]), 384))) / 2
    return prob(z)


def _neutral(bgr: np.ndarray) -> np.ndarray:
    """The picture without its tint or fade: every colour channel stretched to the full range."""
    x = bgr.astype(np.float32)
    lo, hi = np.percentile(x, (1, 99), axis=(0, 1))
    return np.clip((x - lo) / np.maximum(hi - lo, 40) * 245 + 5, 0, 255).astype(np.uint8)


def _tint(bgr: np.ndarray, gains) -> np.ndarray:
    return np.clip(bgr.astype(np.float32) * np.array(gains, np.float32), 0, 255).astype(np.uint8)


def steady(kind: str, once, bgr: np.ndarray, *more) -> float:
    """A colour filter (Snapchat, Instagram) is not AI, but it moves the scores of these two models. A suspicious picture is therefore scored again without its tint,
    warmer, cooler and in black and white. It counts as a sure sign only when every version agrees; otherwise the middle score stays below 'sure'.
    Chosen on 23 Dec on 24 real photos, plain and with 6 home-made filters (168 pictures): wrongly called AI 21 -> 4 by the picture models; AI pictures called AI 31 -> 23 of 57, 6 more are undecided and 2 more missed."""
    sure, unsure = limits(kind)
    first = once(bgr, *more)
    if first < unsure:
        return first
    n = _neutral(bgr)
    versions = [n, _tint(n, (.8, .98, 1.12)), _tint(n, (1.12, .98, .8))]
    if kind == "photo":
        versions.append(cv2.cvtColor(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR))
    scores = [first] + [once(v, *more) for v in versions]
    if min(scores) >= sure or kind == "photo":
        return min(scores)
    return min(float(np.median(scores)), sure - .01)


def newer_score(bgr: np.ndarray) -> float:
    return steady("newer", _newer_once, bgr)


def photo_score(bgr: np.ndarray, box) -> float:
    return steady("photo", _photo_once, bgr, box)


def check(bgr: np.ndarray) -> dict:
    """{faces: [{box, crop, score, photo, level}], small, picture, picture_level, newer, newer_level}; a part whose model is missing is None."""
    have = available()
    faces, small = None, 0
    if have["face"] or have["photo"]:
        found = find_faces(bgr)
        big = [f for f in found if min(f["box"][2:]) >= MIN_FACE]
        small, faces = len(found) - len(big), []
        for f in big[:MAX_FACES]:
            crop = align(bgr, f["points"])
            s = face_score(crop) if have["face"] else None
            q = photo_score(bgr, f["box"]) if have["photo"] else None
            levels = [level(k, v) for k, v in (("face", s), ("photo", q)) if v is not None]
            faces.append(dict(box=f["box"], crop=crop, score=s, photo=q, level=next(t for t in ("bad", "warn", "ok") if t in levels)))
    pic = picture_score(bgr) if have["picture"] else None
    new = newer_score(bgr) if have["newer"] else None
    return dict(faces=faces, small=small, picture=pic, picture_level=level("picture", pic) if pic is not None else None, newer=new, newer_level=level("newer", new) if new is not None else None)


def conclude(r: dict) -> tuple[str, str, str]:
    """(tone, title, explanation)"""
    faces = r["faces"] or []
    n = sum(f["level"] == "bad" for f in faces)
    whole = (r["picture_level"], r.get("newer_level"))
    if n and "bad" in whole:
        return "bad", "Possible AI-made picture", "Both the whole picture and the face show signs of AI."
    if n:
        return "bad", "Possible face swap", ("A face in this picture shows" if n == 1 else f"{n} faces in this picture show") + " signs of being swapped or altered."
    if "bad" in whole:
        return "bad", "Possible AI-made picture", "The picture as a whole shows signs of being made or edited by an AI tool."
    if "warn" in whole or any(f["level"] == "warn" for f in faces):
        return "warn", "Undecided", "There are some signs of AI, but not enough to say. A strong filter or beauty mode can also cause this. Ask for the photo without the filter."
    if r["small"] and not faces:
        return "warn", "Face too small to check", "Ask for the original, larger picture."
    return "ok", "No sign of a deepfake", "This does not prove that the picture is genuine. Some fakes are missed, and WhatsApp compression can hide the signs of AI."


def check_image(bgr: np.ndarray) -> dict:
    """Was the whole picture made by an AI tool? For any picture, with or without people: only the two whole-picture models run."""
    have = available()
    pic = picture_score(bgr) if have["picture"] else None
    new = newer_score(bgr) if have["newer"] else None
    return dict(faces=[], small=0, picture=pic, picture_level=level("picture", pic) if pic is not None else None, newer=new, newer_level=level("newer", new) if new is not None else None)


def conclude_image(r: dict, labels=()) -> tuple[str, str, str]:
    """(tone, title, explanation). labels: what ai_label.scan found in the file; an AI tool's own label outranks the models."""
    whole = (r["picture_level"], r["newer_level"])
    said = next((why for kind, why in labels if kind in ("made", "edited")), None)
    if said:
        return "bad", "Labelled as AI", f"The file itself carries a label from an AI tool: {said}"
    if "bad" in whole:
        return "bad", "Probably AI-made", "The picture has patterns that AI image tools leave behind."
    if "warn" in whole:
        return "warn", "Undecided", "There are some signs of AI, but not enough to say. A strong filter or beauty mode can also cause this. Ask for the photo without the filter."
    return "ok", "No sign of AI found", "This does not prove that it is a real photo. In our widest test 25 of 57 AI pictures were missed."
