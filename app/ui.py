"""Shared UI helpers: theme, header banner, sidebar (officer + case), verdict badges, DB connection."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from core.config import load_config, resolve  # noqa: E402
from db import store  # noqa: E402

NAVY, ORANGE = "#0B1F3A", "#F28C28"
VERDICT_COLOUR = {"Consistent": "#2E7D32", "Needs review": "#B26A00", "Strong signs of tampering": "#C62828"}
VERDICT_EMOJI = {"Consistent": "🟢", "Needs review": "🟠", "Strong signs of tampering": "🔴"}
DISCLAIMER = "AI-assisted — officer decides"

CSS = f"""
<style>
.block-container {{ padding-top: 3.5rem; }}
.sp-banner {{ background:{NAVY}; color:#fff; padding:14px 20px; border-radius:8px; border-left:8px solid {ORANGE};
              display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; }}
.sp-banner h1 {{ color:#fff; font-size:1.5rem; margin:0; padding:0; }}
.sp-banner small {{ color:#cfd8e6; }}
.sp-pill {{ background:{ORANGE}; color:{NAVY}; font-weight:700; padding:4px 12px; border-radius:999px; font-size:.8rem; white-space:nowrap; }}
.sp-badge {{ color:#fff; font-weight:700; padding:3px 12px; border-radius:6px; display:inline-block; }}
.sp-card {{ background:#EEF2F8; border-left:6px solid {ORANGE}; padding:12px 16px; border-radius:6px; margin-bottom:10px; color:{NAVY}; }}
.sp-tile {{ background:#EEF2F8; border-radius:8px; padding:10px 14px; text-align:center; color:{NAVY}; }}
.sp-tile b {{ font-size:1.8rem; display:block; }}
</style>
"""


def header(title: str, subtitle: str = "") -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    sub = f"<small>{subtitle}</small>" if subtitle else ""
    st.markdown(f'<div class="sp-banner"><div><h1>Satyapath · {title}</h1>{sub}</div>'
                f'<span class="sp-pill">{DISCLAIMER}</span></div>', unsafe_allow_html=True)


def badge(verdict: str) -> str:
    return f'<span class="sp-badge" style="background:{VERDICT_COLOUR.get(verdict, NAVY)}">{verdict}</span>'


def tile(label: str, value) -> str:
    return f'<div class="sp-tile"><b>{value}</b>{label}</div>'


def conn():
    return store.connect(os.environ.get("SATYAPATH_DB") or resolve(load_config()["paths"]["db"]))


def sidebar():
    """Sidebar with officer name and case picker. Returns (conn, case or None, officer)."""
    c = conn()
    with st.sidebar:
        st.markdown(f"### Satyapath")
        st.caption(DISCLAIMER)
        officer = st.text_input("Officer name", key="officer", placeholder="e.g. SI R. Sharma").strip()
        cases = store.list_cases(c)
        case = None
        if cases:
            ids = [x.case_id for x in cases]
            cur = st.session_state.get("case_id")
            idx = ids.index(cur) if cur in ids else 0
            labels = {k.case_id: f"#{k.case_id} · {k.title}" for k in cases}
            pick = st.selectbox("Active case", ids, index=idx, format_func=labels.get)
            st.session_state["case_id"] = pick
            case = store.get_case(c, pick)
        else:
            st.info("No cases yet. Create one on the Home page.")
    return c, case, officer


def require_case(case) -> None:
    if case is None:
        st.warning("Create or select a case on the Home page first.")
        st.stop()


def verdict_label(v: str) -> str:
    return f"{VERDICT_EMOJI.get(v, '')} {v}"


def go(page: str) -> None:
    try:
        st.switch_page(page)
    except Exception:  # noqa: BLE001 - e.g. when a page is run on its own
        st.info(f"Open the “{page}” page from the sidebar.")
