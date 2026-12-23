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
# A practised human mimic of an actor reached 0.52 against the actor (one try, 23 Dec), so 0.50-0.60 is no longer called the same person, only a partial match.
# VoxCeleb1 test part (15 people, 207 interviews, up to 20 s each, English): 92% of 1,635 same-person pairs from different interviews reached 0.60 (83% at 0.65, 98% at 0.50);
# the closest of 19,686 different-person pairs scored 0.53. The limit was chosen on these pairs, so expect somewhat worse in Hindi and on phone calls.
CLOSE = 0.60
# With 2 or 3 genuine recordings averaged, real people score higher (same test: 93% and 96% reach 0.65, 80% with one), so the limit can be stricter against mimics.
CLOSE_MORE = 0.65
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


def compare(a: bytes, *genuine: bytes) -> dict:
    """The questioned recording against one or more recordings of one person.
    {'similarity' (-1 to 1), 'level': 'same' | 'unclear' | 'different', 'close', 'used'}; raises VoiceError when a recording has too little speech."""
    x = [speech_only(voice.load(d)) for d in (a, *genuine)]
    for k, v in enumerate(x):
        if len(v) < MIN_S * voice.RATE:
            name = "suspicious" if k == 0 else "genuine" if len(genuine) == 1 else f"genuine (number {k})"
            raise voice.VoiceError(f"The {name} recording has less than {MIN_S:.0f} seconds of speech. Use a longer one.")
    e = [embed(v) for v in x]
    m = np.mean(e[1:], axis=0)
    s, close = float(e[0] @ m / np.linalg.norm(m)), CLOSE if len(genuine) == 1 else CLOSE_MORE
    return dict(similarity=s, level="same" if s >= close else "different" if s < DIFFERENT else "unclear", close=close, used=len(genuine))


DROP, NEAR_DB = 3.0, 4.0      # measured with background chatter: no real voice was 3 below another real voice recorded in similar noise; 43% of the hidden AI voices were


def with_reference(sus: dict, ref: dict) -> tuple[dict, str | None]:
    """The AI check of the suspicious recording, read against the same check of the genuine one. (result, reason for a change or None)
    A genuine recording from the same place shows how this voice and this noise score when no AI is involved."""
    if sus["level"] == "ai" and ref["level"] == "ai":
        return dict(sus, level="unclear"), "The genuine recording triggers the AI check too, so the signs may come from the phone or the file, not from AI. Use another genuine recording."
    a, b = sus.get("genuine"), ref.get("genuine")
    if sus["level"] in ("noisy", "unclear") and None not in (a, b) and ref["level"] in ("none", "noisy") and abs(sus["clarity"] - ref["clarity"]) <= NEAR_DB and b - a >= DROP:
        return dict(sus, level="ai"), "It sounds far less natural than the genuine recording made with similar background noise."
    return sus, None


CONCLUSIONS = {      # (AI check, same person?) -> (tone, label, explanation)
    ("ai", "same"): ("bad", "Possible voice clone", "The voice sounds AI-made and also sounds like this person."),
    ("ai", "unclear"): ("bad", "Possible voice clone", "The voice sounds AI-made and is somewhat like this person. Compare the two by ear."),
    ("ai", "different"): ("warn", "Possible AI voice, not a close copy", "The voice sounds AI-made, but does not sound like this person."),
    ("none", "same"): ("none", "No sign of a clone", "It sounds like this person and no sign of AI was found. This does not prove that it is genuine: a skilled mimic can also come close."),
    ("none", "unclear"): ("warn", "Not a close match, mimicry possible", "A human voice that is partly like this person. It may be someone imitating them, or the same person on another day or phone. Add the suspected caller's own voice, or another genuine recording."),
    ("none", "different"): ("warn", "Possible mimicry", "A human voice with no sign of AI, but it does not match this person. Someone else is speaking, perhaps imitating them."),
}


def conclude(ai_level: str, same_level: str) -> tuple[str, str, str]:
    r = CONCLUSIONS.get((ai_level, same_level))
    if r:
        return r
    who = {"same": "It sounds like this person", "unclear": "It is not clear whether this is the same person", "different": "It does not sound like this person"}[same_level]
    return "warn", "Undecided", f"{who}, but the AI check could not decide. Ask for a clearer recording."


CLOSER = 0.15       # how much nearer one of the two voices must be before we name it


def with_caller(ai_level: str, genuine: float, caller: float) -> tuple[str, str, str]:
    """Whose voice is it: the person it claims to be, or the suspected caller speaking normally? (tone, title, explanation). Both numbers are similarities to the questioned recording."""
    gap = caller - genuine
    if ai_level == "ai":
        return "bad", "Possible AI voice", "The voice shows signs of AI, so it was probably made by software and not by a person imitating someone. Comparing speakers says little here."
    if caller >= SAME and gap >= CLOSER:
        return "bad", "Possible mimicry by the suspected caller", "It is much closer to the suspected caller's own voice than to the person it claims to be."
    if genuine >= SAME and -gap >= CLOSER:
        return "none", "Closer to the claimed person", "It matches the person it claims to be, and not the suspected caller. A skilled mimic can still come close, so this is not proof."
    if max(genuine, caller) < DIFFERENT:
        return "warn", "Matches neither person", "It does not sound like the claimed person or the suspected caller. A third person may have called."
    return "warn", "Cannot tell the two apart", "The recording is not clearly closer to either person. Use longer, clearer recordings with the same words, and send them to the forensic lab."


def explain(r: dict, title: str, genuine: float | None = None, caller: float | None = None, changed: str | None = None, close: float = CLOSE) -> tuple[list[dict], str]:
    """(every measurement behind the result with its limit and what it says, one sentence that joins them). Only what the decision really used."""
    n, k, score = len(r["parts"]), sum(q >= .5 for _, q in r["parts"]), r["score"] * 100
    low = voice.SURE * 100
    noisy = r["clarity"] < voice.NOISY_DB
    rows = [dict(Parameter="Signs of AI", Measured=f"{score:.0f} / 100", Limit=f"AI from 50, human below {low:.0f}", Says="AI-made" if score >= 50 else "Human" if score < low else "Undecided"),
            dict(Parameter="Parts that sound AI-made", Measured=f"{k} of {n}", Limit="For information: the average decides", Says="AI in most parts" if k > n / 2 else "AI in some parts" if k else "No AI in any part")]

    def person(v, same=close):
        return "Same person" if v >= same else "Different person" if v < DIFFERENT else "Partly similar"
    limit = f"Same from {close * 100:.0f}, different below {DIFFERENT * 100:.0f}"
    if genuine is not None:
        rows.append(dict(Parameter="Match with the real person", Measured=f"{max(genuine, 0) * 100:.0f} / 100", Limit=limit, Says=person(genuine)))
    if caller is not None:
        gap = (caller - genuine) * 100
        rows.append(dict(Parameter="Match with the suspected caller", Measured=f"{max(caller, 0) * 100:.0f} / 100", Limit=f"Same from {SAME * 100:.0f}, different below {DIFFERENT * 100:.0f}", Says=person(caller, SAME)))
        rows.append(dict(Parameter="Difference between the two matches", Measured=f"{abs(gap):.0f} points", Limit=f"At least {CLOSER * 100:.0f} to name one",
                         Says="Too close to tell" if abs(gap) < CLOSER * 100 else "Closer to the suspected caller" if gap > 0 else "Closer to the real person"))
    rows.append(dict(Parameter="Recording quality", Measured=f"{r['clarity']:.0f} dB", Limit=f"Noisy below {voice.NOISY_DB:.0f} dB", Says="Noisy: less reliable" if noisy else "Clear enough"))
    rows.append(dict(Parameter="Length", Measured=f"{r['seconds']:.0f} seconds", Limit="10 or more is better", Says="Short: less reliable" if r["seconds"] < 10 else "Good"))
    human = {"none": "no signs of AI, so a person is speaking", "noisy": "no clear signs of AI, but noise can hide them", "unclear": "the AI check could not decide", "ai": "signs of AI, so software probably made the voice"}[r["level"]]
    who = "" if genuine is None else {"Same person": "it matches the real person", "Different person": "it does not match the real person", "Partly similar": "it only partly matches the real person"}[person(genuine)]
    if caller is not None:
        who += {"Same person": " and matches the suspected caller", "Different person": " and does not match the suspected caller", "Partly similar": " and only partly matches the suspected caller"}[person(caller, SAME)]
    text = f"{title}: {human}" + (f"; {who}" if who else "") + "."
    return rows, text + (f" {changed}" if changed else "")
