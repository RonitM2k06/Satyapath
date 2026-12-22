"""Reusable UI components. Every page builds from these so the look stays consistent (styles live in theme.py)."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Iterable, Optional

import cv2
import streamlit as st

import icons
import theme

DISCLAIMER = "AI-assisted — officer decides"
MODULES = {"A": ("Template", "Reference emblem and seal match"), "B": ("Tamper", "Pixel forensics: noise, compression, copy-move"),
           "C": ("Metadata", "EXIF and PDF metadata checks"), "D": ("Text", "OCR, entities and consistency rules")}
FLAG = 0.3   # module score at or above which a module "flags" a file (same as core.fusion.FLAG)

FINDING_TITLES = {
    "noise_inconsistency": "Noise pattern differs from the page", "ela_region": "Compresses differently from its surroundings",
    "jpeg_grid": "Earlier JPEG compression trace", "copy_move": "Region duplicated elsewhere on the page",
    "copy_move_source": "Source of a duplicated region", "module_error": "A check could not run",
    "emblem_verified": "Emblem matches the reference", "seal_verified": "Seal matches the reference",
    "emblem_colour_mismatch": "Emblem colours differ from the reference", "seal_colour_mismatch": "Seal colours differ from the reference",
    "emblem_structure_mismatch": "Emblem shape differs from the reference", "seal_structure_mismatch": "Seal shape differs from the reference",
    "emblem_issuer_mismatch": "Emblem belongs to a different issuer", "emblem_layout_shift": "Emblem is not where the template puts it",
    "seal_layout_shift": "Seal is not where the template puts it", "editing_software": "Saved by image-editing software",
    "date_mismatch": "Modified after it was captured", "camera_fields_missing": "Camera details missing",
    "no_metadata": "No metadata present", "exiftool_missing": "Metadata tool not installed", "pdf_editor": "PDF produced by an editor",
    "pdf_moddate_later": "PDF modified after creation", "pdf_incremental": "PDF edited by incremental update",
    "pdf_edited_after_creation": "PDF edited after creation",
    "ai_made_label": "File says it was made by AI", "ai_edited_label": "File says part of it was made by AI", "content_credentials": "Has Content Credentials", "uncertain_ocr": "Text hard to read here", "ocr_unavailable": "OCR not available",
}
DECISION_STYLE = {"accept": ("Accepted", "var(--ok)", "var(--ok-bg)"), "reject": ("Rejected", "var(--ink-600)", "var(--ink-100)"),
                  "correct": ("Corrected", "var(--accent-600)", "var(--accent-50)")}


# ---- formatting -------------------------------------------------------------------------------------------------------------
def fmt_dt(ts: Optional[str]) -> str:
    """'2026-12-21T14:35:07.123Z' (UTC) -> '21 Dec 2026, 20:05' in local time."""
    if not ts:
        return "—"
    try:
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError:
        return ts


def fmt_int(n) -> str:
    return f"{int(n):,}"


def finding_title(typ: str) -> str:
    return FINDING_TITLES.get(typ, typ.replace("_", " ").capitalize())


def severity(score: float, typ: str = "") -> tuple[str, str, str]:
    """(label, solid colour, tint) of a finding from its score; score 0 is an info note."""
    key = "info" if score <= 0 else "high" if score >= 0.7 else "medium" if score >= 0.4 else "low"
    return theme.SEVERITY[key]


def _tone(verdict: str) -> str:
    return {"Consistent": "ok", "Needs review": "warn", "Strong signs of tampering": "bad", "Contradicted": "bad"}.get(verdict, "none")


def ms(name: str) -> str:
    """Inline icon (for HTML): the two-tone set in icons.py, or a Material symbol for a name it does not have."""
    if name in icons.PATHS:
        return icons.svg(name)
    return f'<span class="ms">{name}</span>'


# ---- HTML fragments ---------------------------------------------------------------------------------------------------------
LOGO_SVG = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none"><path d="M12 2.5 4.5 5.6v5.6c0 4.5 3.1 8.2 7.5 10.3 '
            ' 4.4-2.1 7.5-5.8 7.5-10.3V5.6L12 2.5Z" fill="{fill}"/><path d="m8.6 12.2 2.4 2.4 4.5-4.9" stroke="{stroke}" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')


SHIELD_SVG = ('<svg width="58" height="64" viewBox="0 0 64 72" fill="none" stroke="#fff"><path d="M32 3 6 13v22c0 17 11 29 26 34 15-5 26-17 26-34V13z" stroke-width="3"/>'
              '<path d="M32 18v30M20 26h24M20 26l-6 12h12zM44 26l-6 12h12z" stroke-width="2.5"/></svg>')      # the team's shield with the scales of justice


def status_bar(verdict: str, score: float, name: str) -> str:
    """The strip at the top of Review: the conclusion, the score of the image checks, the file."""
    tone = _tone(verdict)
    icon = {"ok": "check_circle", "warn": "warning", "bad": "warning"}.get(tone, "help")
    return (f'<div class="sp-status-bar"><div class="big {tone}">{ms(icon)}{escape(verdict)}</div><div><small>Image score</small><div class="n">{score:.0f} / 100</div></div>'
            f'<div style="color:var(--ok);font-weight:600">{ms("check")} Analysis completed</div><div class="sp-caption">A risk indicator, not proof.</div><div class="file">{escape(name)}</div></div>')


def info_table(rows: Iterable[tuple[str, str]]) -> str:
    """Two-column facts; a row called 'SHA-256' is set in monospace."""
    return '<table class="sp-info">' + "".join(f'<tr><td>{escape(k)}</td><td{" class=hash" if k == "SHA-256" else ""}>{escape(v)}</td></tr>' for k, v in rows) + "</table>"


def risk_bars(items: Iterable[tuple[str, float, str]]) -> str:
    """Column chart of (file name, score, verdict)."""
    return '<div class="sp-bars">' + "".join(f'<div title="{escape(n)}: {s:.0f}, {escape(v)}">{s:.0f}<i style="height:{max(3, s * .75):.0f}%;color:var(--{_tone(v)})"></i><span>{escape(n)}</span></div>' for n, s, v in items) + "</div>"


def logo(fill="#0B1F3A", stroke="#fff") -> str:
    return LOGO_SVG.format(fill=fill, stroke=stroke)


def verdict_badge(verdict: str, confidence: str = "") -> str:
    conf = f'<span class="sp-conf" style="white-space:nowrap">{escape(confidence)} confidence</span>' if confidence else ""
    return f'<span class="sp-badge {_tone(verdict)}"><i></i>{escape(verdict)}</span>{conf}'


def module_chip(letter: str, score: Optional[float] = None, state: str = "") -> str:
    """A/B/C/D chip: coloured by score (flagged >= 0.3), or by upload state ('run' | 'done' | 'pend')."""
    name, desc = MODULES[letter]
    if state:
        cls = {"run": "run", "done": "ok", "pend": "pend"}[state]
        glyph = "✓" if state == "done" else letter
        tip = f"{name}: {desc}"
    else:
        cls = "pend" if score is None else "bad" if score >= 0.7 else "warn" if score >= FLAG else "ok"
        glyph = letter
        tip = f"{name}: {'not run' if score is None else f'score {score:.2f}'} — {desc}"
    return f'<span class="sp-chip {cls}" title="{escape(tip)}">{glyph}</span>'


def module_chips(scores: dict) -> str:
    return "".join(module_chip(m, scores.get(m)) for m in "ABCD")


def score_bar(score: float, verdict: str = "") -> str:
    colour = f"var(--{_tone(verdict)})" if verdict else "var(--accent)"
    return (f'<div class="sp-bar"><div class="track"><div class="fill" style="width:{max(2, min(100, score)):.0f}%;background:{colour}"></div></div>'
            f'<span class="num">{score:.0f}</span></div>')


def hash_pill(sha: str, short: bool = True) -> str:
    shown = f"{sha[:10]}…{sha[-8:]}" if short and len(sha) > 20 else sha
    return f'<span class="sp-pillhash" title="{escape(sha)}"><b>SHA-256</b>{escape(shown)}</span>'


def status_dot(label: str, colour: str) -> str:
    return f'<span class="sp-status"><i style="background:{colour}"></i>{escape(label)}</span>'


def gauge(score: float, verdict: str, size: int = 112) -> str:
    """Semicircle-free ring gauge with the 0-100 score in the middle."""
    r, c = 44, 56
    circ = 2 * 3.14159265 * r
    colour = f"var(--{_tone(verdict)})"
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 112 112"><circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="var(--ink-100)" stroke-width="10"/>'
            f'<circle cx="{c}" cy="{c}" r="{r}" fill="none" stroke="{colour}" stroke-width="10" stroke-linecap="round" '
            f'stroke-dasharray="{circ * score / 100:.1f} {circ:.1f}" transform="rotate(-90 {c} {c})"/>'
            f'<text x="{c}" y="{c + 3}" text-anchor="middle" font-size="28" font-weight="700" fill="var(--ink-900)">{score:.0f}</text>'
            f'<text x="{c}" y="{c + 22}" text-anchor="middle" font-size="11" fill="var(--ink-500)">of 100</text></svg>')


# ---- Streamlit-rendering components -----------------------------------------------------------------------------------------
def page_header(title: str, subtitle: str = "", case: str = "", icon: str = "") -> None:
    """Same header on every page: wordmark, case / page breadcrumb, the AI-assisted pill, then title and subtitle."""
    case_html = f'<span class="sep">/</span><span>{escape(case)}</span>' if case else ""
    st.markdown(
        f'<div class="sp-topbar"><div class="sp-crumb"><span class="logo">{logo("#3D8BFF", "#fff")}</span>'
        f'<b>Satyapath</b>{case_html}<span class="sep">/</span><b>{escape(title)}</b></div>'
        f'<span class="sp-event">Surakshit Bharat Innovation Challenge 2026 · Quoders · {ms("lock")} Offline</span></div>'
        f'<h1 class="sp-title">{escape(title)}</h1><div class="sp-subrow"><div class="sp-sub">{escape(subtitle)}</div><span class="sp-pill">{ms("verified_user")} {DISCLAIMER}</span></div>',
        unsafe_allow_html=True)


def section(title: str, hint: str = "") -> None:
    st.markdown(f'<div class="sp-section">{escape(title)}' + (f"<small>{escape(hint)}</small>" if hint else "") + "</div>", unsafe_allow_html=True)


def card(**kw):
    """A bordered, glowing card: `with components.card(): ...`"""
    if "key" not in kw:                                    # the key gives the card a CSS class; the count starts again on every run (theme.inject)
        n = st.session_state["_cards"] = st.session_state.get("_cards", 0) + 1
        kw["key"] = f"spcard{n}"
    return st.container(border=True, **kw)


def stat_tile(label: str, value, icon: str = "", tone: str = "navy", sub: str = "") -> str:
    return (f'<div class="sp-stat {tone}"><div class="top"><span>{escape(label)}</span>{ms(icon) if icon else ""}</div>'
            f'<div class="val">{value if isinstance(value, str) else fmt_int(value)}</div>' + (f'<div class="sub">{escape(sub)}</div>' if sub else "") + "</div>")


def stat_strip(tiles: Iterable[str]) -> None:
    st.markdown('<div class="sp-stats">' + "".join(tiles) + "</div>", unsafe_allow_html=True)


def empty_state(icon: str, title: str, body: str = "") -> None:
    st.markdown(f'<div class="sp-empty"><div class="ic">{ms(icon)}</div><h4>{escape(title)}</h4><p>{escape(body)}</p></div>', unsafe_allow_html=True)


def finding_row(f, decision=None) -> str:
    """Header of a finding card: severity edge, module chip, plain-language title, one-line reason, decision tag."""
    label, solid, tint = severity(f.score, f.type)
    why = f.reason.replace("[INFO] ", "")
    short = why if len(why) <= 150 else why[:147].rsplit(" ", 1)[0] + "…"
    tag = ""
    if decision:
        txt, col, bg = DECISION_STYLE[decision.decision]
        tag = f'<span class="sp-decided" style="color:{col};background:{bg}">{txt} · {escape(decision.officer)}</span>'
    return (f'<div class="sp-find" style="border-left-color:{solid}"><div class="head">'
            f'<span class="sp-sev" style="color:{solid};background:{tint}">{label}</span>{module_chip(f.module, f.score)}'
            f'<span class="ttl">{escape(finding_title(f.type))}</span><span class="sp-caption">#{f.finding_id} · score {f.score:.2f}</span>{tag}</div>'
            f'<div class="why">{escape(short)}</div></div>')


def custody_timeline(events: list[dict]) -> str:
    out = ['<div class="sp-tl">']
    labels = {"ingest": "Ingested", "analyse": "Analysed", "review": "Reviewed", "export": "Exported"}
    for e in events:
        out.append(f'<div class="ev {escape(e["action"])}"><div class="when">{fmt_dt(e["timestamp"])} · {escape(e["actor"])}</div>'
                   f'<div class="what">{labels.get(e["action"], e["action"].capitalize())}</div><div class="det">{escape(_summarise(e))}</div></div>')
    return "".join(out) + "</div>"


def _summarise(e: dict) -> str:
    try:
        d = json.loads(e.get("details") or "{}")
    except ValueError:
        return e.get("details") or ""
    a = e["action"]
    if a == "ingest":
        return f"SHA-256 {str(d.get('sha256', ''))[:12]}…, source {d.get('source', 'file')}" if d else "File received"
    if a == "analyse":
        if d.get("stage") == "pipeline":
            return f"All modules finished: score {d.get('score', 0):.0f}, {d.get('verdict', '')}"
        return f"Module {d.get('module', '?')} score {d.get('score', 0):.2f}"
    if a == "review":
        return f"Finding #{d.get('finding_id')} {d.get('decision')}" + (f": {d['note']}" if d.get("note") else "")
    if a == "export":
        return f"{d.get('report', 'report').capitalize()} report generated"
    return ", ".join(f"{k}={v}" for k, v in d.items())[:140]


@st.cache_data(show_spinner=False, max_entries=512)
def _thumb(path: str, mtime: float, side: int = 104) -> str:
    img = cv2.imdecode(__import__("numpy").fromfile(path, __import__("numpy").uint8), cv2.IMREAD_COLOR)
    if img is None:
        return ""
    h, w = img.shape[:2]
    s = side / max(w, 1)
    img = cv2.resize(img, (side, max(1, int(h * s))), interpolation=cv2.INTER_AREA)[: side * 2]
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 78])
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode() if ok else ""


def thumbnail(path: Path) -> str:
    """<img> HTML of a small cached thumbnail (first page of the file)."""
    try:
        uri = _thumb(str(path), path.stat().st_mtime)
    except OSError:
        uri = ""
    return f'<img class="sp-thumb" src="{uri}">' if uri else '<div class="sp-thumb"></div>'
