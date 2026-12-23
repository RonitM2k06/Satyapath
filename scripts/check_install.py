"""Does every part of this copy work? Used by the setup program after copying, and by packaging/build_setup.py before packing."""
import importlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "app")]
bad = []


def step(name, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        bad.append(f"{name}: {type(e).__name__}: {str(e)[:160]}")


for m in ["streamlit", "streamlit.web.cli", "cv2", "numpy", "pandas", "pyarrow", "scipy.signal", "sklearn.cluster", "sklearn.linear_model", "PIL.Image", "pymupdf", "pypdf", "reportlab.pdfgen.canvas", "onnxruntime", "av", "yaml", "exiftool",
          "pytesseract", "openpyxl", "db.store", *sorted(f"core.{p.stem}" for p in (ROOT / "core").glob("*.py") if p.stem != "__init__")]:
    step(m, lambda m=m: importlib.import_module(m))


def tesseract():
    from core import text
    out = subprocess.run([text.find_tesseract(), "--list-langs"], capture_output=True, text=True, timeout=60)
    have = out.stdout.split() + out.stderr.split()
    assert "eng" in have and "hin" in have, "English or Hindi text recognition is missing"


def exif():
    from core import meta
    exe = meta.find_exiftool()
    assert exe, "ExifTool is missing"
    assert subprocess.run([exe, "-ver"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL).stdout.strip(), "ExifTool does not answer"


def models():
    import onnxruntime as ort
    files = sorted((ROOT / "models").rglob("*.onnx"))
    small = [f for f in files if f.stat().st_size < 60e6 and f.name != "face_finder.onnx"]
    assert len(files) >= 8 and small, f"only {len(files)} AI model files found"
    ort.InferenceSession(str(small[0]), providers=["CPUExecutionProvider"])


for n, f in (("Text recognition", tesseract), ("File details", exif), ("AI models", models)):
    step(n, f)
if bad:
    print("\n".join(bad))
    sys.exit(1)
print("OK")
