"""Evaluate Module C (metadata) on the TUNE split only: score per kind, and per-check hits on genuine vs tampered."""
from __future__ import annotations

import csv
import statistics as st
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import intake, meta  # noqa: E402
from db import store  # noqa: E402


def main(split="tune"):
    rows = [r for r in csv.DictReader(open(ROOT / "data" / "labels.csv", encoding="utf-8")) if r["split"] == split]
    conn = store.connect(":memory:")
    cid = store.create_case(conn, "eval-meta", "eval")
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_meta_"))
    exe = meta.find_exiftool()
    print("ExifTool:", exe or "NOT FOUND (EXIF checks skipped)")
    res = []
    for r in rows:
        f = intake.ingest(cid, [ROOT / "data" / "synthetic" / r["file"]], "eval", conn=conn, workspace=tmp)[0]
        mr = meta.analyse(f.file_id, conn=conn, actor="eval", exiftool_exe=exe)
        res.append((r, mr.score, [x.type for x in mr.findings if x.score > 0], [x.type for x in mr.findings]))
    def ms(v):
        return f"{st.mean(v):.2f}/{st.median(v):.2f}" if v else "  -  "
    print(f"\n=== Module C on the {split.upper()} split: score mean/median ===")
    print(f"{'kind':<8}{'gen':>4}{'tam':>4}{'genuine':>12}{'tampered':>12}")
    for kind in ["upi", "chat", "notice", "cert", "pdf", "ALL"]:
        g = [s for r, s, _, _ in res if (kind == "ALL" or r["kind"] == kind) and r["is_tampered"] == "0"]
        t = [s for r, s, _, _ in res if (kind == "ALL" or r["kind"] == kind) and r["is_tampered"] == "1"]
        print(f"{kind:<8}{len(g):>4}{len(t):>4}{ms(g):>12}{ms(t):>12}")
    g_n = sum(r["is_tampered"] == "0" for r, *_ in res)
    t_n = len(res) - g_n
    cg = Counter(x for r, _, _, al in res if r["is_tampered"] == "0" for x in set(al))
    ct = Counter(x for r, _, _, al in res if r["is_tampered"] == "1" for x in set(al))
    print(f"\nPer-check hits (files): genuine = false alarms (of {g_n}) vs tampered (of {t_n})")
    for k in sorted(set(cg) | set(ct)):
        sev = {"editing_software": "high", "date_mismatch": "medium", "camera_fields_missing": "low", "no_metadata": "info",
               "pdf_editor": "low", "pdf_moddate_later": "low", "pdf_incremental": "medium",
               "pdf_edited_after_creation": "high", "exiftool_missing": "info"}.get(k, "?")
        print(f"  {k:<28}{sev:<8} genuine {cg[k]:>2}   tampered {ct[k]:>2}")
    for thr in (0.2, 0.5):
        print(f"score >= {thr}: genuine {sum(s >= thr for r, s, *_ in res if r['is_tampered'] == '0')}/{g_n}  "
              f"tampered {sum(s >= thr for r, s, *_ in res if r['is_tampered'] == '1')}/{t_n}")


if __name__ == "__main__":
    main()
