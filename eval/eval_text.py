"""Evaluate Module D (text) on the TUNE split only: per-rule hits on genuine vs tampered, per-kind scores, and OCR
accuracy on known strings (amount, UTR) of the genuine UPI screenshots, re-derived from the generator's seeded RNG."""
from __future__ import annotations

import csv
import random
import statistics as st
import sys
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from core import intake, text  # noqa: E402
from db import store  # noqa: E402

SEED = 42


def truth_for(fname: str):
    """(amount, utr) a genuine UPI screenshot was drawn with, or None."""
    import make_synthetic as ms
    if fname.startswith("upi_genuine_"):
        i = int(fname[12:14]) - 1
        rng, lang = random.Random(f"{SEED}-upi_g-{i}"), ("hi" if i in (2, 6) else "en")
    elif fname.startswith("upi_lowq_"):
        rng, lang = random.Random(f"{SEED}-lowq-{int(fname[9:11]) - 1}"), "en"
    else:
        return None
    _, fields = ms.draw_upi(rng, lang)
    amt = float(fields["amount"]["text"].replace("\u20b9", "").replace(",", ""))
    return f"{amt:.2f}", fields["utr"]["text"]


def main(split="tune", today=date(2026, 12, 18)):
    rows = [r for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")) if r["split"] == split]
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "eval-text", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_text_"))
    print("Tesseract:", text.find_tesseract())
    res, acc = [], []
    for r in rows:
        f = intake.ingest(cid, [ROOT / "data" / "synthetic" / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        mr = text.analyse(f.file_id, conn=conn, actor="eval", today=today)
        res.append((r, mr.score, {x.type for x in mr.findings}))
        t = truth_for(r["file"])
        if t:
            ents = store.list_entities(conn, f.file_id)
            acc.append((r["file"], t, any(e["kind"] == "amount" and e["value"] == t[0] for e in ents),
                        any(e["kind"] == "txn" and e["value"] == t[1] for e in ents)))
    ms_ = lambda v: f"{st.mean(v):.2f}/{st.median(v):.2f}" if v else "  -  "
    print(f"\n=== Module D on the {split.upper()} split (today = {today}) : score mean/median ===")
    print(f"{'kind':<8}{'gen':>4}{'tam':>4}{'genuine':>12}{'tampered':>12}")
    for kind in ["upi", "chat", "notice", "cert", "pdf", "ALL"]:
        g = [s for r, s, _ in res if (kind == "ALL" or r["kind"] == kind) and r["is_tampered"] == "0"]
        tt = [s for r, s, _ in res if (kind == "ALL" or r["kind"] == kind) and r["is_tampered"] == "1"]
        print(f"{kind:<8}{len(g):>4}{len(tt):>4}{ms_(g):>12}{ms_(tt):>12}")
    gn = sum(r["is_tampered"] == "0" for r, *_ in res)
    cg = Counter(x for r, _, ts in res if r["is_tampered"] == "0" for x in ts)
    ct = Counter(x for r, _, ts in res if r["is_tampered"] == "1" for x in ts)
    print(f"\nPer-rule hits (files): genuine = false alarms (of {gn}) vs tampered (of {len(res) - gn})")
    for k in sorted(set(cg) | set(ct)):
        print(f"  {k:<24} genuine {cg[k]:>2}   tampered {ct[k]:>2}")
    for thr in (0.2, 0.5):
        print(f"score >= {thr}: genuine {sum(s >= thr for r, s, _ in res if r['is_tampered'] == '0')}/{gn}  "
              f"tampered {sum(s >= thr for r, s, _ in res if r['is_tampered'] == '1')}/{len(res) - gn}")
    print("\nOCR accuracy on known strings (genuine UPI screenshots in this split):")
    for fn, (amt, utr), a, u in acc:
        print(f"  {fn:<22} amount {amt:>10} {'OK ' if a else 'MISS'}   UTR {utr} {'OK' if u else 'MISS'}")
    if acc:
        print(f"  amount {sum(a for *_, a, _ in acc)}/{len(acc)}   UTR {sum(u for *_, u in acc)}/{len(acc)}")
    for r, s, ts in res:
        if r["kind"] == "pdf":
            print("  pdf", r["file"], "->", sorted(ts))


if __name__ == "__main__":
    main()
