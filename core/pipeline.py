"""Case pipeline: run the analysis modules on every file of a case, one file at a time.

    analyse_case(case_id, progress=cb)   ->  list[FileResult]
    python -m core.pipeline --case 1 --input folder_or_file [--limit N]

Per file: modules B (tamper), C (metadata), D (text) always; A (template) only when it exists and is enabled in
config.yaml (modules.A.enabled). A module that crashes is logged, recorded as an info Finding (score 0, type
"module_error") and its score counts as 0; the other modules still run. Findings are written by the modules themselves,
the fused result by core.fusion. A custody_log row (action "analyse") is written per module by the module and one
summary row per file here. Resource rules: sequential, OpenCV limited to 2 threads, no multiprocessing.
"""
from __future__ import annotations

import argparse
import gc
import importlib
import json
import logging
import sys
import time
import traceback
from pathlib import Path
from typing import Callable, Optional

import cv2

from core import fusion, intake
from core.config import load_config, resolve
from core.models import FileResult, Finding
from db import store

cv2.setNumThreads(2)
log = logging.getLogger(__name__)

# (module letter, python module, label). Resolved lazily so that tests can monkeypatch `analyse`.
MODULES = [("A", "core.template", "template"), ("B", "core.tamper", "tamper"),
           ("C", "core.meta", "metadata"), ("D", "core.text", "text")]

Progress = Callable[[int, int, str], None]   # (files_done, files_total, message)


def free_ram_mb() -> Optional[int]:
    try:
        import psutil
        return int(psutil.virtual_memory().available / 1048576)
    except Exception:  # noqa: BLE001
        return None


def enabled_modules(cfg: Optional[dict] = None) -> list[str]:
    cfg = cfg or load_config()
    mods = cfg.get("modules", {})
    return [m for m, _, _ in MODULES if mods.get(m, {}).get("enabled", m != "A")]


def _run_module(letter: str, pymod: str, file_id: int, conn, actor: str):
    """Run one module; returns (ModuleResult | None, error string | None)."""
    try:
        mod = importlib.import_module(pymod)
        fn = getattr(mod, "analyse", None)
        if fn is None:
            return None, "module not available"
        return fn(file_id, conn=conn, actor=actor), None
    except Exception as e:  # noqa: BLE001 - a crashing module must never stop the case
        log.error("module %s crashed on file %s: %s", letter, file_id, e)
        log.debug("%s", traceback.format_exc())
        msg = f"{type(e).__name__}: {e}"[:300]
        try:
            conn.rollback()
            fd = Finding(file_id, letter, "module_error", 0.0,
                         f"[INFO] Module {letter} could not analyse this file ({msg}); its checks were skipped.", 1, None, "pipeline")
            fd.finding_id = store.add_finding(conn, fd)
        except Exception:  # noqa: BLE001
            log.exception("could not record the module_error finding")
        return None, msg


def analyse_file(file_id: int, conn, actor: str = "system", modules: Optional[list[str]] = None,
                 progress: Optional[Callable[[str], None]] = None) -> FileResult:
    """Run all enabled modules on one file and store the fused result."""
    cfg = load_config()
    modules = modules or enabled_modules(cfg)
    t0 = time.perf_counter()
    scores: dict[str, float] = {}
    errors: dict[str, str] = {}
    timings: dict[str, float] = {}
    for letter, pymod, label in MODULES:
        if letter not in modules:
            continue
        if progress:
            progress(f"module {letter} ({label})")
        t = time.perf_counter()
        res, err = _run_module(letter, pymod, file_id, conn, actor)
        timings[letter] = round(time.perf_counter() - t, 2)
        if err == "module not available":
            log.warning("module %s is enabled but not available; skipped", letter)
            continue
        if err:
            errors[letter] = err
            scores[letter] = 0.0
        else:
            scores[letter] = float(res.score)
    suppressed = 0
    if "A" in scores and "B" in scores and "A" not in errors and "B" not in errors:
        from core import template
        suppressed = template.explain_away_noise(conn, file_id)
        if suppressed:   # Module B's score is its strongest remaining finding
            scores["B"] = max((x.score for x in store.list_findings(conn, file_id, "B")), default=0.0)
    findings = store.list_findings(conn, file_id)
    result = fusion.fuse(file_id, scores, findings)
    store.save_result(conn, result)
    store.log_custody(conn, file_id, "analyse", actor, json.dumps(
        {"stage": "pipeline", "modules": scores, "errors": errors, "noise_findings_explained_by_emblem": suppressed, "seconds": timings,
         "total_seconds": round(time.perf_counter() - t0, 2), "score": result.score, "verdict": result.verdict}))
    return result


def analyse_case(case_id: int, conn=None, actor: str = "system", progress: Optional[Progress] = None,
                 limit: Optional[int] = None, file_ids: Optional[list[int]] = None) -> list[FileResult]:
    """Analyse every file of a case (or only `file_ids`), sequentially. Returns the FileResults in file order."""
    cfg = load_config()
    own = conn is None
    if own:
        conn = store.connect(resolve(cfg["paths"]["db"]))
    try:
        if store.get_case(conn, case_id) is None:
            raise ValueError(f"no such case: {case_id}")
        files = store.list_files(conn, case_id)
        if file_ids is not None:
            files = [f for f in files if f.file_id in set(file_ids)]
        if limit:
            files = files[:limit]
        modules = enabled_modules(cfg)
        results: list[FileResult] = []
        for i, f in enumerate(files):
            def step(msg, i=i, f=f):
                if progress:
                    progress(i, len(files), f"{f.original_name}: {msg}")
            try:
                results.append(analyse_file(f.file_id, conn, actor, modules, step))
            except Exception as e:  # noqa: BLE001 - e.g. missing working copy; record and move on
                log.error("analysis of file %s failed: %s", f.file_id, e)
                try:
                    conn.rollback()
                    fd = Finding(f.file_id, "B", "module_error", 0.0,
                                 f"[INFO] The file could not be analysed ({type(e).__name__}: {e}).", 1, None, "pipeline")
                    store.add_finding(conn, fd)
                    r = fusion.fuse(f.file_id, {}, [fd])
                    store.save_result(conn, r)
                    results.append(r)
                except Exception:  # noqa: BLE001
                    log.exception("could not record failure for file %s", f.file_id)
            gc.collect()
            if progress:
                progress(i + 1, len(files), f"{f.original_name}: done")
        return results
    finally:
        if own:
            conn.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ingest (optional) and analyse the files of a case.")
    ap.add_argument("--case", type=int, required=True, help="case id (must exist)")
    ap.add_argument("--input", help="folder, file or zip to ingest into the case before analysing")
    ap.add_argument("--officer", default="cli", help="actor name for custody records")
    ap.add_argument("--limit", type=int, help="analyse at most N files")
    ap.add_argument("--db", help="override paths.db")
    ap.add_argument("--workspace", help="override paths.workspace")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    cfg = load_config()
    conn = store.connect(a.db or resolve(cfg["paths"]["db"]))
    try:
        if store.get_case(conn, a.case) is None:
            print(f"error: no such case {a.case}", file=sys.stderr)
            return 2
        print(f"free RAM: {free_ram_mb()} MB   modules: {enabled_modules(cfg)}")
        new = []
        if a.input:
            src = Path(a.input)
            paths = (sorted(p for p in src.iterdir() if p.suffix.lower() in intake.SUPPORTED_EXT | {".zip"})
                     if src.is_dir() else [src])
            if a.limit:
                paths = paths[:a.limit]
            skipped: list = []
            new = intake.ingest(a.case, paths, a.officer, conn=conn, workspace=a.workspace, skipped=skipped)
            print(f"ingested {len(new)} file(s); skipped {len(skipped)}")
            for name, why in skipped:
                print(f"  skipped {name}: {why}")
        ids = [f.file_id for f in new] if a.input else None
        t0 = time.perf_counter()

        def prog(done, total, msg):
            if msg.endswith(": done"):
                print(f"[{done}/{total}] {msg[:-6]}  ({time.perf_counter() - t0:.1f}s)", flush=True)
        results = analyse_case(a.case, conn=conn, actor=a.officer, progress=prog, limit=a.limit, file_ids=ids)
        print(f"\n{'file':<36}{'score':>7}  verdict")
        for r in sorted(results, key=lambda r: -r.score):
            f = store.get_file(conn, r.file_id)
            print(f"{f.original_name[:35]:<36}{r.score:>7.1f}  {r.verdict}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
