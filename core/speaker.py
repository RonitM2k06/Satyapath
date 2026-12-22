"""Do two recordings sound like the same person? WeSpeaker ResNet34-LM (CC BY 4.0) in ONNX form, offline on the CPU.
Experimental. A good clone is made to sound like the person, so "same voice" never means "genuine": read it together with the AI voice check."""
from __future__ import annotations

from functools import lru_cache

import numpy as np

from core import voice

FILE = "speaker.onnx"
# Hindi, 61 people on their own phones, one side at WhatsApp quality: 0.2% of different people reached 0.50; 97% of same-person pairs did.
# Those pairs came from one recording each, so recordings made on different days will score lower. Between the two values we stay undecided.
SAME, DIFFERENT = 0.50, 0.30
MIN_S = 2.0


def available() -> bool:
    return (voice.DIR / FILE).exists()


@lru_cache(maxsize=1)
def _mel() -> np.ndarray:
    """80 triangular mel filters, 20-8000 Hz, as in Kaldi."""
    mel = lambda f: 1127.0 * np.log(1 + np.asarray(f) / 700.0)  # noqa: E731
    pts = np.linspace(mel(20.0), mel(8000.0), 82)
    m = mel(np.arange(257) * 16000 / 512)[None]
    up, down = (m - pts[:-2, None]) / (pts[1:-1] - pts[:-2])[:, None], (pts[2:, None] - m) / (pts[2:] - pts[1:-1])[:, None]
    w = np.maximum(0, np.minimum(up, down))
    w[:, 256] = 0
    return w


def fbank(x: np.ndarray) -> np.ndarray:
    """Log mel energies (25 ms windows every 10 ms), the same as Kaldi's, mean removed."""
    x = x.astype(np.float64) * 32768
    n = 1 + (len(x) - 400) // 160
    f = x[np.arange(400)[None] + 160 * np.arange(n)[:, None]]
    f = f - f.mean(axis=1, keepdims=True)
    f = np.concatenate([f[:, :1] * (1 - .97), f[:, 1:] - .97 * f[:, :-1]], axis=1) * np.hamming(400)
    e = np.log(np.maximum((np.abs(np.fft.rfft(f, 512)) ** 2) @ _mel().T, np.finfo(np.float32).eps))
    return (e - e.mean(axis=0)).astype(np.float32)


def speech_only(x: np.ndarray) -> np.ndarray:
    """Without the long pauses, which carry no voice."""
    n = 480
    m = len(x) // n
    f = x[:m * n].reshape(m, n)
    p = 10 * np.log10((f ** 2).mean(axis=1) + 1e-10)
    keep = p > np.percentile(p, 95) - 35
    return f[np.convolve(keep, np.ones(7), "same") > 0].ravel()


@lru_cache(maxsize=1)
def _net(path: str, mtime: float):
    import onnxruntime as ort
    return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


def embed(x: np.ndarray) -> np.ndarray:
    p = voice.DIR / FILE
    v = _net(str(p), p.stat().st_mtime).run(None, {"feats": fbank(x)[None]})[0][0]
    return v / np.linalg.norm(v)


def compare(a: bytes, b: bytes) -> dict:
    """{'similarity' (-1 to 1), 'level': 'same' | 'unclear' | 'different'}; raises VoiceError when a recording has too little speech."""
    x = [speech_only(voice.load(d)) for d in (a, b)]
    for v, name in zip(x, ("suspicious", "genuine")):
        if len(v) < MIN_S * voice.RATE:
            raise voice.VoiceError(f"The {name} recording has less than {MIN_S:.0f} seconds of speech. Use a longer one.")
    s = float(embed(x[0]) @ embed(x[1]))
    return dict(similarity=s, level="same" if s >= SAME else "different" if s < DIFFERENT else "unclear")


CONCLUSIONS = {      # (AI check, same person?) -> (tone, label, explanation)
    ("ai", "same"): ("bad", "Possible voice clone", "The voice sounds AI-made and also sounds like this person."),
    ("ai", "unclear"): ("bad", "Possible voice clone", "The voice sounds AI-made and is somewhat like this person. Compare the two by ear."),
    ("ai", "different"): ("warn", "Possible AI voice, not a close copy", "The voice sounds AI-made, but does not sound like this person."),
    ("none", "same"): ("none", "No sign of a clone", "It sounds like this person and no sign of AI was found. This does not prove that it is genuine."),
    ("none", "unclear"): ("warn", "Speaker unclear", "No sign of AI was found, but it is not clear whether this is the same person."),
    ("none", "different"): ("warn", "Probably a different person", "No sign of AI was found, but it does not sound like this person."),
}


def conclude(ai_level: str, same_level: str) -> tuple[str, str, str]:
    r = CONCLUSIONS.get((ai_level, same_level))
    if r:
        return r
    who = {"same": "It sounds like this person", "unclear": "It is not clear whether this is the same person", "different": "It does not sound like this person"}[same_level]
    return "warn", "Undecided", f"{who}, but the AI check could not decide. Ask for a clearer recording."
