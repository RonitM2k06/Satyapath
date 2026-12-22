"""Read-only diagnosis: which findings fire on the GENUINE AIForge pages the pipeline flagged.

Re-runs only the genuine files whose score in data/external/aiforge/results_external.partial.json is >= 40,
using a temporary database and workspace (data/satyapath.db is never touched). Prints every finding with
score > 0 and a table of finding type -> number of flagged genuine files it fired on. Changes nothing.

Usage: .venv\\Scripts\\python.exe scripts\\diagnose_genuine_flags.py
"""
import json
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

cv2.setNumThreads(2)

from core import intake, pipeline  # noqa: E402
from core.config import load_config  # noqa: E402
from db import store  # noqa: E402

AIF = ROOT / "data" / "external" / "aiforge"
THR = load_config()["verdict_thresholds"]["needs_review"]


def main() -> None:
    recs = json.loads((AIF / "results_external.partial.json").read_text(encoding="utf-8"))
    genuine = [r for r in recs if r["kind"] == "genuine"]
    print(f"saved records: {len(recs)} ({len(genuine)} genuine); threshold {THR}")
    flagged = [r for r in genuine if r["score"] >= THR]
    print(f"genuine files scoring >= {THR}: {len(flagged)}")
    for r in flagged:
        print(f"  {r['name']}  score {r['score']}")

    mods = pipeline.enabled_modules()
    tmp = Path(tempfile.mkdtemp(prefix="satyapath_diag_"))
    conn = store.connect(str(tmp / "diag.db"))
    cid = store.create_case(conn, "diag-genuine-flags", "diag")
    workspace = tmp / "workspace"
    workspace.mkdir()
    fired = defaultdict(list)          # (module, type) -> file names
    try:
        for r in flagged:
            f = intake.ingest(cid, [AIF / "genuine" / r["name"]], "diag", conn=conn, workspace=workspace)[0]
            res = pipeline.analyse_file(f.file_id, conn, "diag", mods)
            print("\n" + "=" * 100)
            print(f"{r['name']}  fused score {res.score:.2f}  verdict {res.verdict}")
            print(f"  module scores: {({k: round(v, 3) for k, v in res.module_scores.items()})}")
            findings = [x for x in store.list_findings(conn, f.file_id) if x.score > 0]
            if not findings:
                print("  (no findings with score > 0)")
            for x in sorted(findings, key=lambda x: (x.module, -x.score)):
                print(f"  - {x.module}:{x.type}  score {x.score:.3f}  box {x.bbox}  page {x.page}")
                print(f"      reason: {x.reason}")
                fired[(x.module, x.type)].append(r["name"])
    finally:
        conn.close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 100)
    print(f"finding type -> flagged genuine files it fired on (of {len(flagged)} flagged)")
    print(f"{'module':<7}{'type':<40}{'files':>6}  names")
    for (mod, typ), names in sorted(fired.items(), key=lambda kv: -len(kv[1])):
        print(f"{mod:<7}{typ:<40}{len(set(names)):>6}  {', '.join(sorted(set(names)))}")


if __name__ == "__main__":
    main()
