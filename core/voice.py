"""First check for AI-made and cloned voices, offline on the CPU, with a public detector in ONNX form:
  spectra   lab260/spectra_0 (XLS-R 300M + ECAPA-TDNN, CC BY-NC 4.0: non-commercial use), used when installed
  voiceguard  Hashim-Bhagad/voiceguard-xlsr-aasist-indic (CC BY-NC 4.0), only for comparison
  indictts  Khon198/indictts-deepfake-detector, the smaller fallback
Experimental: it is not part of the score, and a low result does not mean that a voice is genuine."""
from __future__ import annotations

import io
import json
from functools import lru_cache

import numpy as np

from core.config import ROOT

DIR = ROOT / "models" / "voice"
RATE, MAX_S = 16000, 300
FILES = {"spectra": "spectra-0.onnx", "voiceguard": "voiceguard/model.onnx", "indictts": "voice.onnx"}
NAMES = {"spectra": "Spectra-0", "voiceguard": "VoiceGuard Indic", "indictts": "IndicTTS detector"}
WINDOW = {"spectra": (64600, 32300), "voiceguard": (64600, 32300), "indictts": (32000, 16000)}      # samples heard at a time, step
LOUD_REAL = 4.3      # in background chatter, 19 of 32 real voices and 2 of 93 AI voices were above this
NOISY_DB, SURE_REAL = 19.0, 1.0      # measured on Hindi clips with added noise: missed clones fell below one of these, 95% of clean real voices were above both
SPECTRA_THR = -1.0625009      # the authors' cut-off on the "genuine" output; voice_model/calibrate.py can write a better one for Indian voices
TYPES = ["mpeg", "mpga", "ogg", "opus", "mp3", "m4a", "wav", "flac", "aac", "mp4", "amr", "webm", "3gp"]


class VoiceError(Exception):
    """A message that can be shown to the officer."""


def installed() -> list[str]:
    return [k for k, f in FILES.items() if (DIR / f).exists() and (k != "indictts" or (DIR / "voice.json").exists())]


def available() -> bool:
    return bool(installed())


def load(data: bytes) -> np.ndarray:
    try:
        import av
    except ImportError:
        raise VoiceError("Reading audio needs the 'av' package: pip install av") from None
    rs, out, n = av.AudioResampler(format="flt", layout="mono", rate=RATE), [], 0
    try:
        with av.open(io.BytesIO(data)) as c:
            if not c.streams.audio:
                raise VoiceError("There is no sound in this file.")
            for f in c.decode(audio=0):
                out += [r.to_ndarray().ravel() for r in rs.resample(f)]
                n = sum(map(len, out[-1:])) + n
                if n > RATE * MAX_S:
                    break
            else:
                out += [r.to_ndarray().ravel() for r in rs.resample(None)]
    except VoiceError:
        raise
    except Exception as e:  # noqa: BLE001
        raise VoiceError(f"This recording could not be read ({type(e).__name__}).") from e
    return np.concatenate(out)[:RATE * MAX_S] if out else np.zeros(0, np.float32)


def windows(x: np.ndarray, kind: str = "indictts") -> list[tuple[float, np.ndarray]]:
    """(start second, piece). Short clips are filled as the detector expects; the end of the clip is always covered; near-silent pieces are left out."""
    win, hop = WINDOW[kind]
    if not len(x):
        return []
    if len(x) < win:
        x = np.tile(x, win // len(x) + 1)[:win] if kind != "indictts" else np.pad(x, (0, win - len(x)))
    starts = list(range(0, len(x) - win + 1, hop))
    if len(x) - win - starts[-1] > hop // 4:
        starts.append(len(x) - win)
    p = [(s / RATE, x[s:s + win]) for s in starts]
    rms = [float(np.sqrt((w ** 2).mean())) for _, w in p]
    return [q for q, r in zip(p, rms) if r > 1e-4 and r > .1 * max(rms)]


@lru_cache(maxsize=2)
def _net(path: str, mtime: float):
    import onnxruntime as ort
    return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


SURE = float(1 / (1 + np.exp(SURE_REAL - SPECTRA_THR)))      # the same limit on the 0-1 scale (Hindi and English)


def threshold(hindi_english: bool = False) -> float:
    """Hindi and English use the authors' cut-off: it separated all our Hindi test clips (kept aside from tuning). Other languages need the stricter one."""
    if hindi_english:
        return SPECTRA_THR
    p = DIR / "spectra.json"
    return float(json.loads(p.read_text())["threshold"]) if p.exists() else SPECTRA_THR


def margin(kind: str, net, v: np.ndarray, thr: float = SPECTRA_THR) -> float:
    """How far one piece is on the AI side of the cut-off (negative = genuine side)."""
    v = v.astype(np.float32)
    if kind == "spectra":
        v = np.concatenate([v[:1], v[1:] - .97 * v[:-1]]).astype(np.float32)
    elif kind == "indictts" and json.loads((DIR / "voice.json").read_text())["normalize"]:
        v = (v - v.mean()) / np.sqrt(v.var() + 1e-7)
    i = net.get_inputs()[0]
    z = np.asarray(net.run(None, {i.name: v.reshape((1,) * (len(i.shape) - 1) + (-1,))})[0]).reshape(-1)
    return float(thr - z[1] if kind == "spectra" else z[0] if kind == "voiceguard" else z[1] - z[0])      # Spectra: output 1 = genuine. IndicTTS: output 1 = AI


def clarity(x: np.ndarray) -> float:
    """dB between the loud and the quiet moments of a recording. Background noise fills the quiet moments, so it lowers this."""
    n = RATE * 30 // 1000
    m = len(x) // n
    if m < 5:
        return 99.0
    p = 10 * np.log10((x[:m * n].reshape(m, n) ** 2).mean(axis=1) + 1e-10)
    return float(np.percentile(p, 90) - np.percentile(p, 10))


def _sig(d: float) -> float:
    return float(1 / (1 + np.exp(-np.clip(d, -50, 50))))


def check(data: bytes, kind: str | None = None, hindi_english: bool = False) -> dict:
    """{'level': 'ai' | 'unclear' | 'noisy' | 'none' | None (silent), 'parts': [(start second, 0-1)], 'score', 'peak', 'seconds', 'kind', 'window' (seconds)}. 0-1: higher = more like an AI voice, 0.5 = cut-off."""
    kind = kind or installed()[0]
    x = load(data)
    w = windows(x, kind)
    p, thr = DIR / FILES[kind], threshold(hindi_english)
    net = _net(str(p), p.stat().st_mtime) if w else None
    m = [margin(kind, net, v, thr) for _, v in w]
    r = [_sig(d) for d in m]
    avg = None
    score = None if not m else float(np.mean(r)) if kind == "indictts" else _sig(float(np.mean(m)))
    level = None
    if m and kind != "spectra":
        level = "ai" if score >= .5 else "unclear" if max(r) >= .5 else "none"
    elif m:                                   # avg = the detector's "genuine" output
        avg = thr - float(np.mean(m))
        level = "ai" if avg <= thr else "noisy" if clarity(x) < NOISY_DB and avg < LOUD_REAL else "unclear" if avg <= SURE_REAL else "none"
    return dict(level=level, genuine=avg, parts=[(t, q) for (t, _), q in zip(w, r)], score=score, peak=max(r, default=None), seconds=len(x) / RATE, clarity=clarity(x), kind=kind, window=WINDOW[kind][0] / RATE)
