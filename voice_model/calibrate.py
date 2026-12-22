"""Set the Spectra-0 cut-off for Indian voices. No training: the cut-off is chosen on half of the clips and checked on the other half.
Data: SherryT997/IndicTTS-Deepfake-Challenge-Data (CC BY 4.0) and the Hindi clips from fetch_hindi.py, each clip clean and at WhatsApp quality. Your own clips are not used.

  .venv\\Scripts\\python.exe voice_model\\calibrate.py          (40 real and 40 AI clips per language, up to 120 for Hindi)
Ctrl+C stops it; the same line continues. Delete models\\voice\\spectra.json to go back to the original cut-off.
"""
import json, random, sys, time
from collections import defaultdict
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT), str(ROOT / "voice_model")]
from core import voice

def rates(rows, thr):
    F, R = [r["z"] for r in rows if r["ai"]], [r["z"] for r in rows if not r["ai"]]
    return np.mean([z <= thr for z in F]), np.mean([z <= thr for z in R])      # AI caught, real wrongly flagged

def choose(rows):
    """Where missed AI voices and wrongly flagged real voices balance, in the middle of the best range."""
    z = np.unique([r["z"] for r in rows]); c = (z[1:] + z[:-1]) / 2; e = []
    for t in c: a, b = rates(rows, t); e.append((1 - a) + b)
    e = np.array(e); return float(np.median(c[e <= e.min() + 1e-9]))

def main(n):
    import pyarrow.parquet as pq
    from test_indic import whatsapp
    folder, cache = ROOT / "data" / "external" / "voice_indic" / "data", ROOT / "data" / "external" / "voice_indic" / "scores.jsonl"
    done = {tuple(d["id"]): d for d in map(json.loads, open(cache))} if cache.exists() else {}
    G, src, rng = defaultdict(list), {}, random.Random(1)
    for f in sorted(folder.glob("*.parquet")):
        cols = [c for c in ("language", "is_tts", "source") if c in pq.ParquetFile(f).schema_arrow.names]; t = pq.read_table(f, columns=cols).to_pydict()
        for i, k in enumerate(zip(t["language"], t["is_tts"])): G[k].append((f.name, i)); src[f.name, i] = t["source"][i] if "source" in t else ""
    todo = sorted((f, i, k, r) for k in sorted(G) for r, (f, i) in enumerate(rng.sample(G[k], min(n * 3 if k[0] == "Hindi" else n, len(G[k])))))
    net, t0, cur, new = voice._net(str(voice.DIR / voice.FILES["spectra"]), 0), time.time(), None, 0
    raw = lambda d: float(np.mean([-voice.margin("spectra", net, v, 0.0) for _, v in voice.windows(voice.load(d), "spectra")]))
    with open(cache, "a") as out:
        for m, (f, i, k, r) in enumerate(todo, 1):
            if (f, i) not in done:
                if cur != f: cur, p = f, pq.ParquetFile(folder / f); ends = np.cumsum([p.metadata.row_group(g).num_rows for g in range(p.num_row_groups)]); seen = None
                g = int(np.searchsorted(ends, i, side="right"))
                if seen != g: seen, col = g, p.read_row_group(g, columns=["audio"]).column("audio")
                clip = col[i - (int(ends[g - 1]) if g else 0)].as_py()["bytes"]
                c, w = raw(clip), raw(whatsapp(clip)); d = dict(id=[f, i], clean=c, WhatsApp=w); done[f, i] = d; out.write(json.dumps(d) + "\n"); out.flush(); new += 1
            if m % 20 == 0: print(f"  {m}/{len(todo)} clips ({time.time() - t0:.0f}s)", flush=True)
    rows = [dict(lang=k[0], ai=int(k[1]), rank=r, quality=q, src=src[f, i], z=done[f, i][q]) for f, i, k, r in todo for q in ("clean", "WhatsApp")]
    tune, held = [r for r in rows if r["rank"] % 2 == 0], [r for r in rows if r["rank"] % 2]; thr = choose(tune)
    print(f"\nChecked on the {len(held) // 2} clips that were NOT used to choose the cut-off:\n\n{'group':<22}{'old cut-off (' + format(voice.SPECTRA_THR, '.2f') + ')':>32}{'new cut-off (' + format(thr, '.2f') + ')':>32}\n{'':<22}" + f"{'AI caught':>16}{'real flagged':>16}" * 2)
    for name, sel in [(q, lambda r, q=q: r["quality"] == q) for q in ("clean", "WhatsApp")] + [(l, lambda r, l=l: r["lang"] == l) for l in sorted({r["lang"] for r in rows})] + [("ALL", lambda r: True)]:
        h = [r for r in held if sel(r)]; print(f"{name:<22}" + "".join(f"{a:>16.0%}{b:>16.0%}" for a, b in (rates(h, voice.SPECTRA_THR), rates(h, thr))))
    if any(r["src"] for r in held):
        print("\nHindi, by source (new cut-off):")
        for s in sorted({r["src"] for r in held} - {""}):
            h = [r for r in held if r["src"] == s]; print(f"  {s:<24}{'caught as AI' if h[0]['ai'] else 'wrongly flagged':>16}: {sum(r['z'] <= thr for r in h)}/{len(h)}")
    a, b = rates(held, thr)
    (voice.DIR / "spectra.json").write_text(json.dumps(dict(threshold=thr, chosen_on=len(tune) // 2, checked_on=len(held) // 2, ai_caught=round(float(a), 3), real_flagged=round(float(b), 3), languages=sorted({r["lang"] for r in rows}))))
    print(f"\nsaved the new cut-off to {voice.DIR / 'spectra.json'}")

if __name__ == "__main__": main(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
