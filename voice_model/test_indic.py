"""Test the installed voice detectors on Indian real and AI voices (SherryT997/IndicTTS-Deepfake-Challenge-Data, CC BY 4.0), clean and at WhatsApp quality.

  .venv\\Scripts\\python.exe voice_model\\test_indic.py          (30 clips of each kind per language; add a number to change it)
"""
import io, random, sys, time
from collections import defaultdict
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from core import voice

def whatsapp(data):
    """The same clip as a voice note would sound: 16 kHz mono Opus at 16 kbit/s."""
    import av
    x = np.clip(voice.load(data), -1, 1); b = io.BytesIO()
    with av.open(b, "w", format="ogg") as c:
        s = c.add_stream("libopus", rate=16000); s.bit_rate = 16000; s.layout = "mono"
        f = av.AudioFrame.from_ndarray((x[None] * 32767).astype(np.int16), format="s16", layout="mono"); f.sample_rate = 16000
        for p in s.encode(f): c.mux(p)
        for p in s.encode(None): c.mux(p)
    return b.getvalue()

def auc(R, F): return np.mean([(f > r) + .5 * (f == r) for f in F for r in R])

def main(n=30, folder=ROOT / "data" / "external" / "voice_indic" / "data", limit_s=1e9):
    import pyarrow.parquet as pq
    groups = defaultdict(list)
    for f in sorted(Path(folder).glob("*.parquet")):
        t = pq.read_table(f, columns=["language", "is_tts"]).to_pydict()
        for i, k in enumerate(zip(t["language"], t["is_tts"])): groups[k].append((f, i))
    rng, pick = random.Random(0), defaultdict(dict)
    for k in sorted(groups):
        for f, i in rng.sample(groups[k], min(n, len(groups[k]))): pick[f][i] = k
    res, t0, done = defaultdict(list), time.time(), 0; total = sum(map(len, pick.values()))
    for f in pick:
        base = 0; p = pq.ParquetFile(f)
        for g in range(p.num_row_groups):
            m = p.metadata.row_group(g).num_rows; want = [i for i in pick[f] if base <= i < base + m]
            if want:
                col = p.read_row_group(g, columns=["audio"]).column("audio")
                for i in want:
                    lang, ai = pick[f][i]; clip = col[i - base].as_py()["bytes"]
                    for q, d in (("clean", clip), ("WhatsApp", whatsapp(clip))):
                        for k in voice.installed():
                            s = voice.check(d, k)["score"]
                            if s is not None: res[k, q, lang, int(ai)].append(s)
                    done += 1
                    if done % 20 == 0: print(f"  {done}/{total} clips ({time.time() - t0:.0f}s)", flush=True)
            base += m
    print(f"\n{'detector':<18}{'quality':<10}{'language':<12}{'AI caught':>12}{'real flagged':>14}{'AUC':>7}")
    for k in voice.installed():
        for q in ("clean", "WhatsApp"):
            A = defaultdict(list)
            for lang in sorted({x[2] for x in res}) + ["ALL"]:
                R, F = (A["r"], A["f"]) if lang == "ALL" else (res[k, q, lang, 0], res[k, q, lang, 1])
                if lang != "ALL": A["r"] += R; A["f"] += F
                if R and F: print(f"{voice.NAMES[k]:<18}{q:<10}{lang:<12}{f'{sum(s >= .5 for s in F)}/{len(F)}':>12}{f'{sum(s >= .5 for s in R)}/{len(R)}':>14}{auc(R, F):>7.2f}")

if __name__ == "__main__": main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
