"""Write the demo accounts (salted PBKDF2 hashes) into config.yaml under `auth:`. Re-run to rotate the demo password.
Usage: python scripts/make_demo_accounts.py [--password TEXT]   (default: a fixed demo password)"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]

import auth  # noqa: E402

ACCOUNTS = [("officer", "SI Rajesh Sharma", "Investigating Officer", "officer"),
            ("supervisor", "Insp. Meera Nair", "Cyber Cell Supervisor", "supervisor"),
            ("auditor", "Adv. Kabir Rao", "Read-only auditor", "viewer")]

ap = argparse.ArgumentParser()
ap.add_argument("--password", default="satyapath-demo")
pw = ap.parse_args().password
lines = ["# Sign-in (demo accounts). Hashes are salted PBKDF2-SHA256; regenerate with scripts/make_demo_accounts.py.",
         "# demo_password is shown on the login page on purpose: these are demo accounts, not real credentials.",
         "auth:", f'  demo_password: "{pw}"', "  accounts:"]
for user, name, title, role in ACCOUNTS:
    salt = os.urandom(16).hex()
    lines += [f"    - username: {user}", f'      name: "{name}"', f'      title: "{title}"', f"      role: {role}",
              f"      salt: {salt}", f"      hash: {auth.hash_password(pw, salt)}"]
cfg = (ROOT / "config.yaml").read_text(encoding="utf-8")
cfg = re.sub(r"\n# Sign-in \(demo accounts\).*?(?=\n# [A-Z]|\Z)", "", cfg, flags=re.S).rstrip("\n")
(ROOT / "config.yaml").write_text(cfg + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {len(ACCOUNTS)} demo accounts to config.yaml")
