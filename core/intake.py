"""Intake: ingest, unzip, PDF->pages, working copy, SHA-256, custody log.

Rules (FEATURES.md section 1):
  * Originals are only ever opened read-only. Each one is streamed once: the same bytes are hashed
    (SHA-256, recorded in the DB) and written to the working copy, so the hash always describes the
    working copy as it was at ingest.
  * Analysis modules must read the working copy only and never write to it.
  * Every ingest writes a custody_log row (action "ingest") with actor, time and structured details.

Layout:  workspace/<case_id>/working/<sha16>_<name>.<ext>        working copy (image or PDF)
         workspace/<case_id>/working/<sha16>_<name>.<ext>.pages/page_001.png ...   PDF pages at 200 dpi

Page numbers are 1-based. An image is a single page (page 1) whose image is the working copy itself.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import BinaryIO, Optional, Sequence

import pymupdf

from core.config import ROOT, load_config, resolve
from core.models import EvidenceFile
from db import store

log = logging.getLogger(__name__)

PDF_DPI = 200
SUPPORTED_EXT = {".jpg", ".jpeg", ".png", ".pdf"}
MAX_ZIP_MEMBERS = 2000
MAX_MEMBER_BYTES = 200 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 1024 * 1024 * 1024
_CHUNK = 1024 * 1024


class IngestError(ValueError):
    """The input cannot be ingested (unsupported type, unreadable file, ...)."""


# ---- helpers ----------------------------------------------------------------
def sniff_mime(head: bytes) -> Optional[str]:
    """Identify the real type from magic bytes (the extension is not trusted)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.lstrip(b"\x00\t\r\n ").startswith(b"%PDF-") or b"%PDF-" in head[:1024]:
        return "application/pdf"
    return None


def safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._") or "file"
    stem, ext = os.path.splitext(base)
    return stem[:60] + ext.lower()


def _store_path(p: Path) -> str:
    """Path as stored in the DB: repo-relative (posix) when inside the repo, else absolute."""
    try:
        return p.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p.resolve())


def file_path(f: EvidenceFile) -> Path:
    """Absolute path of a file's working copy."""
    return resolve(f.working_path)


def remove(file_id: int, actor: str, reason: str, conn) -> None:
    """Remove a file from its case and delete the app's working copy of it. The person's own original, wherever it is, is not touched."""
    f = store.get_file(conn, file_id)
    shared = store.remove_file(conn, file_id, actor, reason)
    p = file_path(f)
    if shared or p.parent.name != "working" or p.parent.parent.name != str(f.case_id):      # only ever delete inside this case's own working folder
        return
    for d in (p.with_name(p.name + ".pages"), p.with_name(p.name + ".heatmaps")):
        shutil.rmtree(d, ignore_errors=True)
    try:
        p.unlink(missing_ok=True)
    except OSError:                      # open in another program: the entry is gone, the copy stays until the folder is cleaned
        log.warning("working copy of file %s could not be deleted", file_id)


def pages_dir(f: EvidenceFile) -> Path:
    return file_path(f).with_name(file_path(f).name + ".pages")


def page_images(f: EvidenceFile) -> list[Path]:
    """One image path per page, in page order (page 1 first). Analyse these, never the originals."""
    if f.mime == "application/pdf":
        return sorted(pages_dir(f).glob("page_*.png"))
    return [file_path(f)]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_and_hash(src: BinaryIO, working: Path, limit: Optional[int] = None) -> tuple[str, int, bytes, Path]:
    """Stream src into a temp file in `working`, hashing the same bytes. Returns (sha, size, head, tmp_path)."""
    h, size, head = hashlib.sha256(), 0, b""
    fd, tmp = tempfile.mkstemp(dir=working, prefix=".ingest-")
    try:
        with os.fdopen(fd, "wb") as out:
            for chunk in iter(lambda: src.read(_CHUNK), b""):
                size += len(chunk)
                if limit is not None and size > limit:
                    raise IngestError(f"exceeds the {limit} byte limit")
                if len(head) < 1024:
                    head += chunk[: 1024 - len(head)]
                h.update(chunk)
                out.write(chunk)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return h.hexdigest(), size, head, Path(tmp)


def _render_pdf_pages(pdf: Path, pages_out: Path) -> int:
    try:
        # open from memory so no file handle is left on the working copy (matters on Windows when cleaning up)
        doc = pymupdf.open(stream=pdf.read_bytes(), filetype="pdf")
    except Exception as e:  # noqa: BLE001  (pymupdf raises several types)
        raise IngestError(f"cannot open PDF: {e}") from e
    with doc:
        if doc.needs_pass:
            raise IngestError("PDF is password protected")
        if doc.page_count < 1:
            raise IngestError("PDF has no pages")
        pages_out.mkdir(parents=True, exist_ok=True)
        try:
            for i, page in enumerate(doc, start=1):
                page.get_pixmap(dpi=PDF_DPI, alpha=False).save(str(pages_out / f"page_{i:03d}.png"))
        except Exception as e:  # noqa: BLE001
            raise IngestError(f"cannot render PDF page: {e}") from e
        return doc.page_count


def _ingest_stream(conn, case_id: int, actor: str, src: BinaryIO, display_name: str, working: Path,
                   source: dict, limit: Optional[int] = None) -> EvidenceFile:
    """Copy+hash one stream into the working dir, render PDF pages, then insert DB rows."""
    sha, size, head, tmp = _copy_and_hash(src, working, limit)
    created: list[Path] = []
    try:
        mime = sniff_mime(head)
        if mime is None:
            raise IngestError("not a JPEG, PNG or PDF (content check failed)")
        dest = working / f"{sha[:16]}_{safe_name(display_name)}"
        os.replace(tmp, dest)
        created.append(dest)
        pages = 1
        if mime == "application/pdf":
            pdir = dest.with_name(dest.name + ".pages")
            created.append(pdir)
            pages = _render_pdf_pages(dest, pdir)
    except BaseException:
        tmp.unlink(missing_ok=True)
        for p in created:  # leave nothing behind for a rejected file
            if p.is_dir():
                for q in p.glob("*"):
                    q.unlink(missing_ok=True)
                p.rmdir()
            else:
                p.unlink(missing_ok=True)
        raise

    prior = [f for f in store.list_files(conn, case_id) if f.sha256 == sha]
    ef = EvidenceFile(case_id=case_id, original_name=display_name, sha256=sha,
                      working_path=_store_path(dest), mime=mime, pages=pages)
    ef.file_id = store.add_file(conn, ef)
    details = {"sha256": sha, "size": size, "mime": mime, "pages": pages, "working_path": ef.working_path, **source}
    if mime == "application/pdf":
        details["dpi"] = PDF_DPI
    if prior:
        details["duplicate_of_file_id"] = prior[0].file_id
    store.log_custody(conn, ef.file_id, "ingest", actor, json.dumps(details, sort_keys=True))
    return get_file_row(conn, ef.file_id)


def get_file_row(conn, file_id: int) -> EvidenceFile:
    f = store.get_file(conn, file_id)
    if f is None:
        raise KeyError(f"no such file_id {file_id}")
    return f


def _ingest_zip(conn, case_id, actor, zpath: Path, working: Path, skipped: list) -> list[EvidenceFile]:
    out: list[EvidenceFile] = []
    zip_sha = sha256_file(zpath)
    total = 0
    with zipfile.ZipFile(zpath) as zf:
        infos = sorted((i for i in zf.infolist() if not i.is_dir()), key=lambda i: i.filename)
        if len(infos) > MAX_ZIP_MEMBERS:
            raise IngestError(f"{zpath.name}: more than {MAX_ZIP_MEMBERS} members")
        for info in infos:
            label = f"{zpath.name}/{info.filename}"
            parts = Path(info.filename.replace("\\", "/")).parts
            if (info.filename.startswith(("/", "\\")) or ".." in parts or re.match(r"^[A-Za-z]:", info.filename)):
                skipped.append((label, "unsafe path in archive")); continue
            if parts and (parts[0] == "__MACOSX" or parts[-1].startswith("._")):
                continue
            if Path(info.filename).suffix.lower() not in SUPPORTED_EXT:
                skipped.append((label, "unsupported file type")); continue
            if info.flag_bits & 0x1:
                skipped.append((label, "encrypted member")); continue
            if info.file_size > MAX_MEMBER_BYTES or total + info.file_size > MAX_ZIP_TOTAL_BYTES:
                skipped.append((label, "too large")); continue
            try:
                with zf.open(info) as src:
                    ef = _ingest_stream(conn, case_id, actor, src, label, working,
                                        {"source": "zip", "archive": zpath.name, "archive_sha256": zip_sha,
                                         "member": info.filename}, limit=MAX_MEMBER_BYTES)
            except (IngestError, zipfile.BadZipFile, RuntimeError) as e:
                skipped.append((label, str(e))); continue
            total += info.file_size
            out.append(ef)
    return out


# ---- public API -------------------------------------------------------------
def ingest(case_id: int, paths: Sequence[str | Path], actor: str, *, conn=None, workspace: str | Path | None = None,
           skipped: Optional[list] = None) -> list[EvidenceFile]:
    """Ingest .jpg/.jpeg/.png/.pdf/.zip files into a case. Returns the new EvidenceFile rows.

    Unsupported or missing top-level paths raise IngestError before anything is written. Problems inside a
    batch (corrupt PDF, bad zip member) skip that item: they are logged and appended to `skipped` as
    (name, reason) when a list is passed. Originals are opened read-only and never modified.
    """
    cfg = load_config()
    own_conn = conn is None
    if own_conn:
        conn = store.connect(resolve(cfg["paths"]["db"]))
    skipped = skipped if skipped is not None else []
    try:
        if store.get_case(conn, case_id) is None:
            raise IngestError(f"no such case: {case_id}")
        srcs = [Path(p) for p in paths]
        for p in srcs:
            if not p.is_file():
                raise IngestError(f"not a file: {p}")
            if p.suffix.lower() not in SUPPORTED_EXT | {".zip"}:
                raise IngestError(f"unsupported file type: {p.name}")
        root = Path(workspace) if workspace else resolve(cfg["paths"].get("workspace", "workspace"))
        working = root / str(case_id) / "working"
        working.mkdir(parents=True, exist_ok=True)

        out: list[EvidenceFile] = []
        for p in srcs:
            if p.suffix.lower() == ".zip":
                if not zipfile.is_zipfile(p):
                    skipped.append((p.name, "not a valid zip")); continue
                out += _ingest_zip(conn, case_id, actor, p, working, skipped)
                continue
            try:
                with open(p, "rb") as src:  # read-only: the original is never opened for writing
                    out.append(_ingest_stream(conn, case_id, actor, src, p.name, working,
                                              {"source": "file", "source_path": str(p.resolve())}))
            except IngestError as e:
                skipped.append((p.name, str(e)))
        for name, why in skipped:
            log.warning("skipped %s: %s", name, why)
        return out
    finally:
        if own_conn:
            conn.close()


def verify_hash(file_id: int, *, conn=None, original_path: str | Path | None = None) -> bool:
    """Recompute SHA-256 of the working copy (and of `original_path`, if given) and compare to the value
    recorded at ingest. False if anything differs or the file is missing."""
    own_conn = conn is None
    if own_conn:
        conn = store.connect(resolve(load_config()["paths"]["db"]))
    try:
        f = get_file_row(conn, file_id)
        targets = [file_path(f)] + ([Path(original_path)] if original_path else [])
        for t in targets:
            if not t.is_file() or sha256_file(t) != f.sha256:
                return False
        return True
    finally:
        if own_conn:
            conn.close()
