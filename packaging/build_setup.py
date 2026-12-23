"""Packs Satyapath with its own Python, Tesseract, ExifTool and the AI models into one file, Satyapath-Setup.exe, that installs on another Windows laptop.
Run from the project folder:  .venv\\Scripts\\python packaging\\build_setup.py
Only the files listed here are packed. Cases, evidence, the database, test data and keys are never included."""
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
OUT = ROOT.parent / "Satyapath_Setup"
sys.path.insert(0, str(ROOT))
BASE, SITE = Path(sys.base_prefix), ROOT / ".venv" / "Lib" / "site-packages"
# Installed here for training and tests, not used by the running program.
SKIP = {"torch", "torchgen", "torchvision", "functorch", "timm", "ultralytics", "ultralytics_platform", "open_clip", "open_clip_train", "thop", "tiktoken", "tiktoken_ext", "sympy", "mpmath", "onnx", "onnx.libs", "ml_dtypes", "ml_dtypes.libs",
        "hf_xet", "huggingface_hub", "safetensors", "pip", "pytest", "_pytest", "py.py", "isympy.py", "example.py", "pynvml.py"}
BLOCK = sorted(n.removesuffix(".py") for n in SKIP if not n.endswith(".libs"))
TESTS = {"numpy", "scipy", "pandas", "sklearn", "pyarrow"}


def tree(src: Path, to: str, skip=lambda rel: False):
    for d, dirs, files in os.walk(src):
        rel = Path(d).relative_to(src)
        dirs[:] = sorted(x for x in dirs if x not in ("__pycache__", ".cache", ".git") and not skip(rel / x))
        for f in sorted(files):
            if not f.endswith((".pyc", ".pyo")) and not skip(rel / f):
                yield Path(d) / f, f"{to}/{(rel / f).as_posix()}"


def site_skip(rel: Path) -> bool:
    top = rel.parts[0]
    dist = re.split(r"-\d", top)[0].replace("-", "_") if top.endswith((".dist-info", ".whl")) else top
    return dist in SKIP or top.endswith(".whl") or top == "distutils-precedence.pth" or (top in TESTS and "tests" in rel.parts[1:])


def base_skip(rel: Path) -> bool:
    p = rel.as_posix().lower()
    return p.startswith(("lib/site-packages", "lib/test", "lib/idlelib", "lib/tkinter", "lib/turtledemo", "lib/ensurepip", "tcl", "doc", "include", "libs", "scripts", "tools")) or p in ("dlls/_tkinter.pyd",) or p.startswith(("dlls/tcl", "dlls/tk"))


def collect() -> list[tuple[Path, str]]:
    from core import meta, text
    out = [(HERE / "bin" / n, n) for n in ("Satyapath.exe", "WebView2Loader.dll")]
    for d in ("app", "core", "db", "refs", ".streamlit"):
        out += tree(ROOT / d, d, lambda r: r.name == "secrets.toml" or r.name == "_t.py" or r.suffix in (".db", ".sqlite"))
    out += [(ROOT / "scripts" / n, f"scripts/{n}") for n in ("make_synthetic.py", "make_story_case.py", "make_linked_cases.py", "check_install.py")]
    out += [x for x in tree(ROOT / "data" / "story", "data/story")]
    out += [x for x in tree(ROOT / "models", "models", lambda r: r.parts[0] == "trial" or (r.suffix and r.suffix not in (".onnx", ".json", ".md")))]
    out += tree(BASE, "python", base_skip)
    out += tree(SITE, "python/Lib/site-packages", site_skip)
    sys32 = Path(os.environ["SystemRoot"]) / "System32"      # Microsoft's C++ runtime, so that nothing has to be installed on the other laptop
    have = {t.lower() for _, t in out}
    out += [(sys32 / n, f"python/{n}") for n in ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll", "vcomp140.dll") if (sys32 / n).exists() and f"python/{n}" not in have]
    tess = Path(text.find_tesseract()).parent
    out += tree(tess, "tesseract", lambda r: r.suffix.lower() in (".exe", ".html", ".jar") and r.name.lower() != "tesseract.exe" or r.parts[0] == "doc" or (r.suffix == ".traineddata" and r.stem not in ("eng", "hin", "osd")))
    exe = Path(shutil.which("exiftool") or meta.find_exiftool()).resolve()
    side = exe.parent / "exiftool_files"
    out.append((exe, "exiftool/exiftool.exe"))
    if side.is_dir():
        out += tree(side, "exiftool/exiftool_files")
    elif exe.stat().st_size < 2_000_000:
        sys.exit(f"ExifTool at {exe} is only a small starter and its exiftool_files folder was not found next to it. Send me this line.")
    return out


def main():
    t0 = time.time()
    if sys.platform != "win32":
        sys.exit("Run this on Windows.")
    print("1/4 Checking that the program works without the training libraries...", flush=True)
    code = f"""import sys, runpy
class Hide:      # as on a computer where these were never installed
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in {set(BLOCK)!r}:
            raise ModuleNotFoundError('No module named ' + name, name=name)
sys.meta_path.insert(0, Hide())
runpy.run_path({str(ROOT / 'scripts' / 'check_install.py')!r}, run_name='__main__')"""
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        sys.exit("Stopped:\n" + r.stdout + r.stderr[-800:])
    print("2/4 Listing the files...", flush=True)
    files = collect()
    miss = [str(a) for a, _ in files if not a.is_file()]
    if miss:
        sys.exit("Missing: " + ", ".join(miss[:5]))
    leak = [t for _, t in files if t.lower().endswith((".db", ".sqlite", "secrets.toml", ".env")) or t.startswith(("workspace", "data/external", "data/satyapath"))]
    if [t for t in leak if not t.startswith("python/")]:
        sys.exit("Stopped, private files in the list: " + ", ".join(leak[:5]))
    total = sum(a.stat().st_size for a, _ in files)
    OUT.mkdir(exist_ok=True)
    free = shutil.disk_usage(OUT).free
    if free < total:
        sys.exit(f"Not enough free space: needs {total / 1e9:.1f} GB, {free / 1e9:.1f} GB is free.")
    print(f"3/4 Packing {len(files)} files, {total / 1e9:.1f} GB...", flush=True)
    for old in ("Satyapath.dat", "Satyapath Setup.exe", "READ ME FIRST.txt", "Satyapath.tmp"):      # made by an earlier version of this script
        (OUT / old).unlink(missing_ok=True)
    tmp, done, last = OUT / "Satyapath-Setup.tmp", 0, 0
    shutil.copyfile(HERE / "bin" / "Satyapath Setup.exe", tmp)      # the setup program first, then its contents as a zip behind it
    with zipfile.ZipFile(tmp, "a", allowZip64=True) as z:
        for a, t in files:
            i = zipfile.ZipInfo(t, (2026, 12, 23, 12, 0, 0))
            size = a.stat().st_size
            i.compress_type = zipfile.ZIP_STORED if a.suffix in (".onnx", ".jpg", ".png", ".traineddata") else zipfile.ZIP_DEFLATED
            i._compresslevel = 3
            i.file_size = size
            if t == "config.yaml":
                raise AssertionError
            with open(a, "rb") as f, z.open(i, "w", force_zip64=size > 2**31 - 1) as o:
                shutil.copyfileobj(f, o, 1 << 20)
            done += size
            if time.time() - last > .5:
                last = time.time()
                print(f"\r    {done / total:5.0%}  about {(time.time() - t0) / max(done, 1) * (total - done) / 60:.1f} min left   ", end="", flush=True)
        c = (ROOT / "config.yaml").read_text(encoding="utf-8")
        c = re.sub(r"(?m)^(\s*tesseract_cmd:).*$", r"\1 tesseract", c)
        c = re.sub(r"(?m)^(\s*exiftool_cmd:).*$", r"\1 exiftool", c)
        z.writestr(zipfile.ZipInfo("config.yaml", (2026, 12, 23, 12, 0, 0)), c)
        z.writestr(zipfile.ZipInfo("CREDITS.txt", (2026, 12, 23, 12, 0, 0)), (HERE / "CREDITS.txt").read_text(encoding="utf-8"))
        z.writestr(zipfile.ZipInfo("READ ME.txt", (2026, 12, 23, 12, 0, 0)), (HERE / "READ ME FIRST.txt").read_text(encoding="utf-8"))
    size = tmp.stat().st_size
    if size >= 4 * 2**30 - 2**20:
        sys.exit(f"The file would be {size / 1e9:.2f} GB, and Windows cannot start programs of 4 GB or more. Send me this line.")
    print("\n4/4 Checking the finished file...", flush=True)
    with zipfile.ZipFile(tmp) as z:
        n = len(z.infolist())
        bad = z.testzip()
    if bad:
        sys.exit(f"The finished file is damaged at {bad}. Run this again.")
    final = OUT / "Satyapath-Setup.exe"
    os.replace(tmp, final)
    print(f"Done in {(time.time() - t0) / 60:.1f} minutes: {n} files in one.\n{final}\n{size:,} bytes ({size / 1e9:.2f} GB)")


if __name__ == "__main__":
    main()
