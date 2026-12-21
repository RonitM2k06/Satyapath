import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import auth  # noqa: E402


def test_demo_accounts_exist_with_roles_and_hashes():
    accs = {a["username"]: a for a in auth.accounts()}
    assert {"officer", "supervisor", "auditor"} <= set(accs)
    assert accs["auditor"]["role"] == "viewer"
    assert all(len(a["hash"]) == 64 and len(a["salt"]) == 32 for a in accs.values())
    assert auth.demo_password() not in " ".join(a["hash"] + a["salt"] for a in accs.values())   # stored hashed, not plain


def test_verify_accepts_only_the_right_password():
    pw = auth.demo_password()
    assert auth.verify("officer", pw)["name"]
    assert auth.verify("  OFFICER ", pw)            # username is trimmed and case-insensitive
    assert auth.verify("officer", pw + "x") is None
    assert auth.verify("nobody", pw) is None
    assert auth.verify("officer", "") is None


def test_salts_differ_so_equal_passwords_hash_differently():
    hs = [a["hash"] for a in auth.accounts()]
    assert len(set(hs)) == len(hs)


def test_permissions_by_role():
    assert auth.PERMISSIONS["officer"] == auth.PERMISSIONS["supervisor"] == {"upload", "decide", "export"}
    assert auth.PERMISSIONS["viewer"] == set()


def test_initials():
    assert auth.initials("SI Rajesh Sharma") == "RS" and auth.initials("Insp. Meera Nair") == "MN" and auth.initials("Adv. Kabir Rao") == "KR"
