"""Page scaffolding shared by every page: DB connection, sidebar (brand, case, navigation, footer), header, helpers."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if p not in sys.path:
        sys.path.insert(0, p)

import streamlit as st  # noqa: E402

import auth  # noqa: E402
import components as C  # noqa: E402
import theme  # noqa: E402
from core.config import load_config, resolve  # noqa: E402
from core import crosscheck  # noqa: E402
from db import store  # noqa: E402

DISCLAIMER = C.DISCLAIMER
VERDICT_EMOJI = {"Consistent": "🟢", "Needs review": "🟠", "Strong signs of tampering": "🔴"}

NAV = [("Workspace", [("home_page.py", "Home", "home"), ("1_Upload.py", "Upload", "upload_file"), ("2_Triage.py", "Triage", "view_list"), ("13_Assistant.py", "Case assistant", "forum")]),
       ("Investigate", [("3_Review.py", "Review", "search"), ("6_Timeline.py", "Timeline", "timeline"), ("7_Records.py", "Records", "table_view"), ("5_Entities.py", "Entities", "hub"), ("12_Scan_Document.py", "Scan document", "photo_camera"), ("10_Voice_Check.py", "Voice check", "graphic_eq"), ("11_Deepfake_Check.py", "Deepfake check", "face"), ("8_AI_Checks.py", "AI checks", "smart_toy"), ("9_Scammer_Leads.py", "Scammer leads", "person_search")]),
       ("Output", [("4_Report.py", "Report", "description")])]


def conn():
    return store.connect(os.environ.get("SATYAPATH_DB") or resolve(load_config()["paths"]["db"]))


def _nav(current: str = "") -> None:
    for group, items in NAV:
        st.markdown(f'<div class="sp-navgroup">{group}</div>', unsafe_allow_html=True)
        for path, label, icon in items:
            try:
                with st.container(key=f"{'navon' if label == current else 'nav'}-{icon}"):
                    st.page_link(path, label=label, icon=f":material/{icon}:")
            except Exception:  # noqa: BLE001 - page not registered (a page run on its own, e.g. in tests)
                st.markdown(f'<div style="padding:6px 24px;color:#D5DEEA">{label}</div>', unsafe_allow_html=True)


def choose_case(key: str) -> None:
    """Make the case picked in the widget `key` the active one. The open file belongs to the old case, so it is forgotten."""
    st.session_state["case_id"] = st.session_state[key]
    for k in ("file_id", "finding_id"):
        st.session_state.pop(k, None)


def sidebar(current: str = ""):
    """Brand, case picker, navigation, officer name, footer. Returns (conn, case or None, officer)."""
    c = conn()
    with st.sidebar:
        st.markdown(f'<div class="sp-brand big">{C.SHIELD_SVG}<div><div class="name">SATYAPATH</div>'
                    f'<div class="tag">Digital evidence triage</div></div></div>', unsafe_allow_html=True)
        cases = store.list_cases(c)
        case = None
        with st.container():
            if cases:
                ids = [x.case_id for x in cases]
                cur = st.session_state.get("case_id")
                labels = {k.case_id: f"#{k.case_id} · {k.title}" for k in cases}
                st.session_state["case_id"] = st.session_state["active_case"] = pick = cur if cur in ids else ids[0]
                st.selectbox("Active case", ids, format_func=labels.get, key="active_case", on_change=choose_case, args=("active_case",))
                case = store.get_case(c, pick)
            else:
                st.caption("No cases yet. Create one on Home.")
        _nav(current)
        u = auth.current_user()
        if u:
            st.markdown(f'<div class="sp-user"><div class="av">{auth.initials(u["name"])}</div><div class="who"><b>{u["name"]}</b><span>{u["title"]}</span></div></div>', unsafe_allow_html=True)
            if st.button("Sign out", key="signout", width="stretch"):
                auth.logout()
                st.rerun()
        st.markdown(f'<div class="sp-sidefoot"><span class="sp-dot"></span><b>Offline</b> · runs on this machine<br>'
                    f'Originals never modified · v{theme.VERSION}</div>', unsafe_allow_html=True)
    return c, case, (u["name"] if u else "")


def page(title: str, subtitle: str = "", icon: str = ""):
    """Start every page: CSS, sidebar, header. Returns (conn, case or None, officer)."""
    theme.inject()
    if auth.current_user() is None:   # a page opened without signing in (the entry point normally prevents this)
        C.empty_state("lock", "Sign in required", "Open Satyapath from its start page and sign in.")
        st.stop()
    c, case, officer = sidebar(title)
    C.page_header(title, subtitle, case=f"#{case.case_id} · {case.title}" if case else "")
    return c, case, officer


def add_file(c, case, officer: str, key: str, label: str, types: list[str]):
    """An uploader on a checking page: the file joins the active case (hash, custody log, the normal checks) and its id is returned once."""
    import hashlib
    import tempfile

    from core import intake, pipeline
    if not auth.can("upload"):
        return None
    up = st.file_uploader(label, type=types, key=f"{key}_{case.case_id}")
    if up is None:
        st.session_state.pop(f"{key}_seen", None)
        return None
    data = up.getvalue()
    sha = hashlib.sha256(data).hexdigest()
    if st.session_state.get(f"{key}_seen") == (case.case_id, sha):
        return None
    try:
        old = next((f for f in store.list_files(c, case.case_id) if f.sha256 == sha), None)
        if old is None:
            skipped: list = []
            path = Path(tempfile.mkdtemp(prefix="satyapath_upload_")) / Path(up.name).name
            path.write_bytes(data)
            with st.spinner("Adding the file to the case and running the normal checks…"):
                new = intake.ingest(case.case_id, [path], officer, conn=c, skipped=skipped)
                if not new:
                    raise intake.IngestError(skipped[0][1] if skipped else "the file could not be read")
                pipeline.analyse_case(case.case_id, conn=c, actor=officer, file_ids=[f.file_id for f in new])
            old = new[0]
    except intake.IngestError as e:
        st.error(f"{up.name} could not be added: {e}", icon=":material/error:")
        return None
    except Exception as e:  # noqa: BLE001 - never show a traceback to the officer
        st.error(f"{up.name} could not be added ({type(e).__name__}).", icon=":material/error:")
        return None
    st.session_state[f"{key}_seen"] = (case.case_id, sha)
    return old.file_id


def read_only_notice() -> None:
    st.info("You are signed in as a read-only auditor: you can look at everything but cannot upload, record decisions or export reports.", icon=":material/visibility:")


def require_case(case) -> None:
    if case is None:
        C.empty_state("folder_open", "No case selected", "Create or pick a case on the Home page first.")
        st.stop()


def verdict_label(v: str) -> str:
    return f"{VERDICT_EMOJI.get(v, '')} {v}"


def go(page_path: str) -> None:
    try:
        st.switch_page(page_path)
    except Exception:  # noqa: BLE001 - e.g. when a page is run on its own
        st.toast(f"Open “{page_path}” from the sidebar.")


def flagged_threshold() -> float:
    return float(load_config()["verdict_thresholds"]["needs_review"])


def case_overview(c, case_id: int) -> dict:
    """Counts for a case: files, analysed, flagged (score >= needs_review, or contradicted by other evidence) and flagged files with unreviewed findings."""
    thr = flagged_threshold()
    files = store.list_files(c, case_id)
    analysed = flagged = pending = 0
    clash = crosscheck.conflicts(c, case_id) if files else {}
    for f in files:
        r = store.get_result(c, f.file_id)
        if not r:
            continue
        analysed += 1
        against = crosscheck.standing(clash.get(f.file_id))
        if r.score >= thr or against:
            flagged += 1
            act = {x.finding_id for x in r.findings if x.score > 0} if r.score >= thr else set()
            if act - {rv.finding_id for rv in store.list_reviews_for_file(c, f.file_id)} or any(x["decision"] is None for x in against):
                pending += 1
    return {"files": len(files), "analysed": analysed, "flagged": flagged, "pending": pending}
