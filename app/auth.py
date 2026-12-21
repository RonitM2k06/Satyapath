"""Sign-in for the Streamlit UI: demo accounts from config.yaml (salted PBKDF2-SHA256 hashes), roles and permissions.

Roles: officer (full access), supervisor (full access), viewer (read-only auditor: can look, cannot upload, decide or export).
The signed-in user's display name is the `actor` written to the chain of custody. This is demo-grade access control for a
single-machine tool, not a security boundary: anyone with the files and the database can read them.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Optional

import streamlit as st

from core.config import load_config

ITERATIONS = 200_000
PERMISSIONS = {"officer": {"upload", "decide", "export"}, "supervisor": {"upload", "decide", "export"}, "viewer": set()}
ROLE_LABEL = {"officer": "Officer", "supervisor": "Supervisor", "viewer": "Read-only auditor"}
MAX_FAILURES, LOCKOUT_SECONDS = 5, 30


def hash_password(password: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), ITERATIONS).hex()


def accounts() -> list[dict]:
    return load_config().get("auth", {}).get("accounts", [])


def demo_password() -> str:
    return load_config().get("auth", {}).get("demo_password", "")


def verify(username: str, password: str) -> Optional[dict]:
    """The account dict if the credentials are right, else None. Constant-time comparison; unknown users cost the same."""
    acc = next((a for a in accounts() if a["username"] == username.strip().lower()), None)
    salt = acc["salt"] if acc else "00" * 16
    ok = hmac.compare_digest(hash_password(password, salt), acc["hash"] if acc else "0" * 64)
    return acc if acc and ok else None


def initials(name: str) -> str:
    parts = [p for p in name.replace(".", " ").split() if p and p.lower() not in ("si", "insp", "adv", "dr", "mr", "ms")]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def current_user() -> Optional[dict]:
    return st.session_state.get("user")


def can(action: str) -> bool:
    u = current_user()
    return bool(u) and action in PERMISSIONS.get(u["role"], set())


def login(username: str, password: str) -> tuple[bool, str]:
    """Try to sign in; returns (ok, message). Five wrong attempts lock the form for 30 seconds."""
    now = time.time()
    if st.session_state.get("lock_until", 0) > now:
        return False, f"Too many attempts. Try again in {int(st.session_state['lock_until'] - now)} s."
    acc = verify(username, password)
    if not acc:
        n = st.session_state.get("failures", 0) + 1
        st.session_state["failures"] = n
        if n >= MAX_FAILURES:
            st.session_state.update(lock_until=now + LOCKOUT_SECONDS, failures=0)
        return False, "Wrong username or password."
    st.session_state.pop("failures", None)
    st.session_state["user"] = {k: acc[k] for k in ("username", "name", "title", "role")}
    st.session_state["officer"] = acc["name"]
    return True, ""


def logout() -> None:
    for k in ("user", "officer", "case_id", "file_id", "finding_id", "case_pdf", "file_pdf", "login_user", "login_pass"):
        st.session_state.pop(k, None)
