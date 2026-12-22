"""First check for AI-made voices, with a ready-made detector (Khon198/indictts-deepfake-detector). Runs on the CPU.

  python check_voice.py clip.ogg          one recording: a score for every 2 seconds
  python check_voice.py FOLDER            test: FOLDER/real/... and FOLDER/fake/... ; prints how many it gets right

Reads WhatsApp voice notes, mp3, m4a, wav and the sound of videos. The first run downloads the model; later runs work offline.
A high score means "sounds like the AI voices it was trained on". It is not proof, and a low score does not mean genuine.
"""
import argparse
from pathlib import Path
import av, numpy as np, torch
from transformers import AutoFeatureExtractor, AutoModelForAudioClassification

MODEL, RATE, WIN, HOP = "Khon198/indictts-deepfake-detector", 16000, 32000, 16000   # the model hears 2 s at a time
AUDIO = {".ogg", ".opus", ".mp3", ".m4a", ".wav", ".flac", ".aac", ".mp4", ".amr", ".webm", ".3gp"}

def load(path):
    rs, out = av.AudioResampler(format="flt", layout="mono", rate=RATE), []
    with av.open(str(path)) as c:
        if not c.streams.audio: raise ValueError("no sound in this file")
        for f in c.decode(audio=0): out += [r.to_ndarray().ravel() for r in rs.resample(f)]
        out += [r.to_ndarray().ravel() for r in rs.resample(None)]
    return np.concatenate(out) if out else np.zeros(0, np.float32)

def windows(x):
    """2 s pieces, one starting every second; near-silent pieces are left out."""
    if len(x) < WIN: x = np.pad(x, (0, WIN - len(x)))
    p = [(s / RATE, x[s:s + WIN]) for s in range(0, len(x) - WIN + 1, HOP)]; loud = max(float(np.sqrt((w ** 2).mean())) for _, w in p)
    return [(t, w) for t, w in p if loud > 1e-4 and float(np.sqrt((w ** 2).mean())) > .1 * loud]

class Detector:
    def __init__(s, name=MODEL): s.fe, s.net = AutoFeatureExtractor.from_pretrained(name), AutoModelForAudioClassification.from_pretrained(name).eval()
    @torch.no_grad()
    def __call__(s, path):
        """[(start second, probability of an AI voice)], and the clip's score = the average."""
        w = windows(load(path)); r = []
        for i in range(0, len(w), 8):
            x = s.fe([v for _, v in w[i:i + 8]], sampling_rate=RATE, return_tensors="pt"); r += s.net(**x).logits.softmax(-1)[:, 1].tolist()
        return [(t, p) for (t, _), p in zip(w, r)], float(np.mean(r)) if r else None

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("path"); ap.add_argument("--model", default=MODEL); a = ap.parse_args(); p, D = Path(a.path), Detector(a.model)
    print("model labels:", D.net.config.id2label, "(1 is read as AI, as in the training data)")
    if p.is_file():
        seg, sc = D(p); print("\n".join(f"  {t:4.0f}-{t + 2:.0f} s  {q:.2f} {'#' * round(q * 30)}" for t, q in seg)); print("no speech-like sound found" if sc is None else f"clip score {sc:.2f} (0 = like real speech, 1 = like AI speech)"); return
    rec = []
    for kind in ("real", "fake"):
        for f in sorted(f for f in (p / kind).glob("*") if f.suffix.lower() in AUDIO):
            try: sc = D(f)[1]
            except Exception as e: print(f"  {kind}/{f.name}: cannot read ({e})"); continue
            if sc is None: print(f"  {kind}/{f.name}: no sound"); continue
            rec.append((kind, sc)); print(f"  {kind}/{f.name}: {sc:.2f}")
    R, K = [s for k, s in rec if k == "real"], [s for k, s in rec if k == "fake"]
    if not R or not K: raise SystemExit("Need clips in both 'real' and 'fake' folders.")
    order = np.mean([(f > r) + .5 * (f == r) for f in K for r in R])
    print(f"\nAI clips caught: {sum(s >= .5 for s in K)}/{len(K)}\nreal clips wrongly flagged: {sum(s >= .5 for s in R)}/{len(R)}\nranking score: {order:.2f} (0.50 = guessing, 1.00 = perfect)")

if __name__ == "__main__": main()
