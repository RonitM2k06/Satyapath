"""Module C: EXIF / PDF metadata and edit-history forensics.

Every check produces a Finding(module="C", page=1, bbox=None, evidence_ref=<metadata field>) whose score is its
severity weight (high .8, medium .5, low .2, info 0) and whose reason starts with the severity in brackets.
Module score = noisy-OR of the finding scores: 1 - prod(1 - s).

Missing metadata is never treated as suspicious: re-uploads (WhatsApp, social media) strip EXIF.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from pypdf import PdfReader

from core import intake
from core.config import load_config, resolve
from core.models import Finding, ModuleResult
from db import store

log = logging.getLogger(__name__)

SEVERITY = {"high": 0.8, "medium": 0.5, "low": 0.2, "info": 0.0}
EDITORS = ["photoshop", "gimp", "canva", "picsart", "snapseed", "lightroom", "pixlr", "affinity photo", "paint.net",
           "photopea", "fotor", "remini", "facetune", "inshot", "lightx", "polarr"]
BENIGN = ["android", "miui", "snipping tool", "samsung", "screenshot", "oneui", "ios", "hdr+", "google", "camera"]
PDF_EDITORS = ["acrobat", "ilovepdf", "smallpdf", "sejda", "pdfescape", "foxit phantom", "foxit pdf editor", "nitro",
               "pdf-xchange", "pdfelement", "sodapdf", "pdf candy", "pdffiller", "canva", "photoshop"]
CAMERA_FIELDS = ["ExposureTime", "FNumber", "ISO", "FocalLength"]   # normally present when Make/Model come from a camera
DATE_GAP_S = 60


# ---- ExifTool ------------------------------------------------------------------------
def find_exiftool() -> Optional[str]:
    """config paths.exiftool_cmd, then PATH, then (Windows) the persistent user/machine PATH from the registry
    (a shell started before ExifTool was installed has a stale PATH)."""
    cmd = load_config()["paths"].get("exiftool_cmd") or "exiftool"
    if Path(cmd).is_file():
        return str(Path(cmd))
    found = shutil.which(cmd) or shutil.which("exiftool")
    if found:
        return found
    if sys.platform == "win32":
        try:
            import winreg
            dirs = []
            for root, sub in ((winreg.HKEY_CURRENT_USER, "Environment"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
                with winreg.OpenKey(root, sub) as k:
                    dirs += os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).split(";")
            for d in filter(None, dirs):
                for name in ("exiftool.exe", "ExifTool.exe"):
                    if (Path(d) / name).is_file():
                        return str(Path(d) / name)
        except OSError:
            pass
    return None


def read_exif(path: Path, exe: Optional[str] = None) -> Optional[dict]:
    """All metadata as {"Group:Tag": value}; None if ExifTool is unavailable."""
    exe = exe or find_exiftool()
    if not exe:
        return None
    import exiftool
    with exiftool.ExifToolHelper(executable=exe) as et:
        return et.get_metadata(str(path))[0]


# ---- helpers ---------------------------------------------------------------------------
def _sev(level: str, text: str) -> tuple[float, str]:
    return SEVERITY[level], f"[{level.upper()}] {text}"


def _parse_exif_date(v) -> Optional[datetime]:
    if not v:
        return None
    m = re.match(r"(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})", str(v))
    if not m or m.group(1) == "0000":
        return None
    try:
        return datetime(*map(int, m.groups()))
    except ValueError:
        return None


def _get(md: dict, tag: str):
    """First value for a tag in any group (EXIF preferred)."""
    if f"EXIF:{tag}" in md:
        return md[f"EXIF:{tag}"]
    for k, v in md.items():
        if k.split(":")[-1] == tag:
            return v
    return None


def _match(value: str, words: list[str]) -> Optional[str]:
    low = str(value).lower()
    return next((w for w in words if w in low), None)


# ---- checks ----------------------------------------------------------------------------
def image_checks(md: dict) -> list[tuple[float, str, str, str]]:
    """Return (score, reason, evidence_ref, type) tuples for an image's metadata dict."""
    out = []
    exif_keys = [k for k in md if k.split(":")[0] in ("EXIF", "XMP", "MakerNotes", "IPTC")]
    if not exif_keys:
        s, r = _sev("info", "No EXIF/XMP metadata. Not suspicious by itself: messaging apps and re-uploads strip metadata.")
        return [(s, r, "EXIF", "no_metadata")]
    for field in ("Software", "CreatorTool", "ProcessingSoftware", "HistorySoftwareAgent"):
        v = _get(md, field)
        if not v:
            continue
        editor = _match(v, EDITORS)
        if editor:
            s, r = _sev("high", f"{field} = '{v}': the file was last written by image-editing software ({editor}).")
            out.append((s, r, field, "editing_software"))
            break
    orig = _parse_exif_date(_get(md, "DateTimeOriginal")) or _parse_exif_date(_get(md, "CreateDate"))
    mod = _parse_exif_date(_get(md, "ModifyDate"))
    if orig and mod and (mod - orig).total_seconds() > DATE_GAP_S:
        s, r = _sev("medium", f"ModifyDate {mod:%Y-%m-%d %H:%M:%S} is {(mod - orig)} after the capture/create time "
                              f"{orig:%Y-%m-%d %H:%M:%S}: the image was saved again after it was taken.")
        out.append((s, r, "DateTimeOriginal/ModifyDate", "date_mismatch"))
    make, model = _get(md, "Make"), _get(md, "Model")
    if (make or model) and str(_get(md, "FileType") or "").upper() in ("JPEG", "JPG", ""):
        missing = [f for f in CAMERA_FIELDS if _get(md, f) is None]
        if len(missing) == len(CAMERA_FIELDS):
            s, r = _sev("low", f"Camera Make/Model ('{make} {model}') is present but the exposure fields that a camera "
                               f"writes with it ({', '.join(CAMERA_FIELDS)}) are missing: metadata may have been rewritten.")
            out.append((s, r, "Make/Model", "camera_fields_missing"))
    return out


def pdf_checks(path: Path) -> list[tuple[float, str, str, str]]:
    out = []
    data = path.read_bytes()
    n_eof = data.count(b"%%EOF")
    n_xref = len(re.findall(rb"startxref", data))
    linearized = b"/Linearized" in data[:2048]
    incremental = max(n_eof, n_xref) - (1 if linearized else 0) > 1
    try:
        meta = PdfReader(str(path)).metadata or {}
        c, m = meta.creation_date, meta.modification_date
        producer, creator = meta.get("/Producer") or "", meta.get("/Creator") or ""
    except Exception as e:  # noqa: BLE001  (corrupt/odd metadata must not crash the module)
        log.warning("cannot read PDF metadata of %s: %s", path.name, e)
        c = m = None
        producer = creator = ""
    later = bool(c and m and (m - c).total_seconds() > DATE_GAP_S)
    for field, v in (("Producer", producer), ("Creator", creator)):
        ed = _match(v, PDF_EDITORS)
        if ed:
            s, r = _sev("low", f"{field} = '{v}': the PDF was processed by an editing tool ({ed}).")
            out.append((s, r, field, "pdf_editor"))
            break
    if incremental and later:
        s, r = _sev("high", f"The PDF has {max(n_eof, n_xref)} revisions (incremental updates) AND ModDate "
                            f"({m:%Y-%m-%d %H:%M}) is after CreationDate ({c:%Y-%m-%d %H:%M}): content was changed after creation.")
        out.append((s, r, "%%EOF/xref + ModDate", "pdf_edited_after_creation"))
    elif incremental:
        s, r = _sev("medium", f"The PDF has {max(n_eof, n_xref)} revisions (incremental updates appended after the "
                              f"original): earlier versions of the content may differ.")
        out.append((s, r, "%%EOF/xref", "pdf_incremental"))
    elif later:
        s, r = _sev("low", f"ModDate ({m:%Y-%m-%d %H:%M}) is after CreationDate ({c:%Y-%m-%d %H:%M}). "
                           f"Often a legitimate re-save; weak evidence on its own.")
        out.append((s, r, "ModDate", "pdf_moddate_later"))
    return out


def noisy_or(scores) -> float:
    p = 1.0
    for s in scores:
        p *= 1.0 - s
    return round(1.0 - p, 6)


# ---- file-level analysis ---------------------------------------------------------------
def analyse(file_id: int, conn=None, actor: str = "system", exiftool_exe: Optional[str] = "auto") -> ModuleResult:
    """Run Module C on a file's working copy, replace its Module C findings, log custody, return the result.
    exiftool_exe: "auto" (find it), a path, or None (treat as unavailable)."""
    own = conn is None
    if own:
        conn = store.connect(resolve(load_config()["paths"]["db"]))
    try:
        f = intake.get_file_row(conn, file_id)
        path = intake.file_path(f)
        checks: list[tuple[float, str, str, str]] = []
        if f.mime == "application/pdf":
            checks += pdf_checks(path)
        else:
            exe = find_exiftool() if exiftool_exe == "auto" else exiftool_exe
            md = read_exif(path, exe) if exe else None
            if md is None:
                log.warning("ExifTool not found: EXIF checks skipped for file %s", file_id)
                checks.append((0.0, "[INFO] ExifTool is not installed or not on PATH: EXIF checks were skipped.",
                               "ExifTool", "exiftool_missing"))
            else:
                checks += image_checks(md)
        store.clear_findings(conn, file_id, "C")
        findings = []
        for score, reason, ref, typ in checks:
            fd = Finding(file_id, "C", typ, score, reason, 1, None, ref)
            fd.finding_id = store.add_finding(conn, fd)
            findings.append(fd)
        score = noisy_or(fd.score for fd in findings)
        store.log_custody(conn, file_id, "analyse", actor,
                          json.dumps({"module": "C", "score": round(score, 4), "findings": [x.type for x in findings]}))
        return ModuleResult("C", float(score), findings)
    finally:
        if own:
            conn.close()
