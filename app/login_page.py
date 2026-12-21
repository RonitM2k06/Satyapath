"""Sign in: brand panel + form, with the demo accounts listed below (one click fills the form)."""
import sys
from html import escape
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import streamlit as st

import auth
import components as C
import theme

theme.inject()
st.markdown("<style>[data-testid='stSidebar'], [data-testid='stSidebarCollapsedControl'], [data-testid='stExpandSidebarButton'] { display: none !important; }"
            "[data-testid='stMainBlockContainer'], .block-container { max-width: 1120px !important; padding-top: 2.5rem !important; }</style>", unsafe_allow_html=True)

DEMO_NOTES = {"officer": "Upload, analyse, review and decide, export reports.", "supervisor": "Everything the officer can do, for oversight of a case.",
              "viewer": "Look only: triage, review and entities. Cannot upload, decide or export."}


def _fill(user: str) -> None:
    st.session_state["login_user"], st.session_state["login_pass"] = user, auth.demo_password()


left, right = st.columns([5, 4], gap="large")
with left:
    st.markdown(
        f'<div class="sp-hero" style="min-height:430px;display:flex;flex-direction:column;justify-content:space-between">'
        f'<div style="display:flex;align-items:center;gap:12px;position:relative;z-index:1"><div class="sp-brand" style="padding:0"><div class="mark">{C.logo("#0B1F3A", "#F28C28")}</div>'
        f'<div><div class="name">SATYAPATH</div><div class="tag" style="color:#B7C6DC">Digital evidence triage</div></div></div></div>'
        f'<div style="position:relative;z-index:1"><h2 style="font-size:32px;line-height:1.15">Find what was altered.<br>Decide with evidence.</h2>'
        f'<p>Satyapath checks photos, screenshots and PDFs for edited regions, swapped emblems, rewritten metadata and inconsistent text, and explains every finding in plain language.</p></div>'
        f'<div class="chips"><span>Runs offline</span><span>AI-assisted — officer decides</span><span>Chain of custody</span></div></div>', unsafe_allow_html=True)
with right:
    with C.card():
        st.markdown('<div style="font-size:22px;font-weight:700;letter-spacing:-.01em;margin:4px 0 2px 0">Sign in</div>'
                    '<div class="sp-caption" style="margin-bottom:6px">Use your officer account to open your cases.</div>', unsafe_allow_html=True)
        with st.form("login", border=False):
            user = st.text_input("Username", key="login_user", placeholder="e.g. officer", autocomplete="username")
            pw = st.text_input("Password", key="login_pass", type="password", autocomplete="current-password")
            go = st.form_submit_button("Sign in", type="primary", icon=":material/login:", width="stretch")
        if go:
            ok, msg = auth.login(user, pw)
            if ok:
                st.rerun()
            st.error(msg, icon=":material/lock:")
        st.markdown('<div class="sp-caption">Demo build: accounts below are for evaluation. Sessions end when you close the tab.</div>', unsafe_allow_html=True)

C.section("Demo accounts", "click to fill the form, then press Sign in")
cols = st.columns(3)
for col, a in zip(cols, auth.accounts()):
    with col:
        with C.card():
            st.markdown(f'<div style="display:flex;gap:12px;align-items:center"><div style="width:40px;height:40px;border-radius:50%;background:var(--navy-900);color:#fff;display:grid;place-items:center;font-weight:700">{escape(auth.initials(a["name"]))}</div>'
                        f'<div><div class="sp-fname" style="font-size:14.5px">{escape(a["name"])}</div><div class="sp-fsub">{escape(a["title"])}</div></div></div>'
                        f'<div style="margin:10px 0 8px 0;font-size:13px;color:var(--ink-600);min-height:58px">{escape(DEMO_NOTES.get(a["role"], ""))}</div>'
                        f'<div class="sp-caption">Username <span class="sp-mono" style="color:var(--ink-900)">{escape(a["username"])}</span> · Password <span class="sp-mono" style="color:var(--ink-900)">{escape(auth.demo_password())}</span></div>',
                        unsafe_allow_html=True)
            st.button("Use this account", key=f"fill_{a['username']}", on_click=_fill, args=(a["username"],), icon=":material/person:", width="stretch")
