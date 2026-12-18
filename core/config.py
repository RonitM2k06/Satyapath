"""Load config.yaml and resolve repo-relative paths."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Optional

import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_config(path: str | Path | None = None) -> dict:
    with open(path or ROOT / "config.yaml", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def resolve(p: str | Path) -> Path:
    """Absolute path; relative ones are taken from the repo root."""
    p = Path(p)
    return p if p.is_absolute() else ROOT / p


def find_binary(config_key: str, names: tuple[str, ...]) -> Optional[str]:
    """Locate an external tool: config paths.<config_key>, then PATH, then (Windows) the persistent user/machine
    PATH from the registry - a shell started before the tool was installed has a stale PATH."""
    cmd = load_config()["paths"].get(config_key) or names[0]
    if Path(cmd).is_file():
        return str(Path(cmd))
    for n in (cmd, *names):
        found = shutil.which(n)
        if found:
            return found
    if sys.platform == "win32":
        try:
            import winreg
            dirs = []
            for root, sub in ((winreg.HKEY_CURRENT_USER, "Environment"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
                try:
                    with winreg.OpenKey(root, sub) as k:
                        dirs += os.path.expandvars(winreg.QueryValueEx(k, "Path")[0]).split(";")
                except OSError:
                    continue
            for d in filter(None, dirs):
                for n in names:
                    for cand in (n, n + ".exe"):
                        if (Path(d) / cand).is_file():
                            return str(Path(d) / cand)
        except ImportError:
            pass
    return None
