# Satyapath

AI-assisted authenticity and tampering analysis for digital evidence (documents, images, screenshots).
Built for the Surakshit Bharat Innovation Challenge. Runs fully offline. AI-assisted, not a ruling: an officer reviews every finding.

See `ROADMAP.md` (plan) and `FEATURES.md` (feature list). Use **synthetic data only**.

## Windows setup

### 1. Python 3.11
Install from <https://www.python.org/downloads/> (tick "Add python.exe to PATH"), then:

```powershell
git clone <repo-url> satyapath
cd satyapath
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

For GPU (RTX 4050), install the CUDA build of PyTorch first, per <https://pytorch.org/get-started/locally/>
(e.g. `pip install torch --index-url https://download.pytorch.org/whl/cu121`), then run the line above.
Everything except CLIP and TruFor also runs on CPU.

### 2. Tesseract OCR (with Hindi)
1. Download the Windows installer from <https://github.com/UB-Mannheim/tesseract/wiki>.
2. In the installer's **Additional language data** step, tick **Hindi** (and English). If you skipped it, download `hin.traineddata`
   from <https://github.com/tesseract-ocr/tessdata> into `C:\Program Files\Tesseract-OCR\tessdata\`.
3. Add `C:\Program Files\Tesseract-OCR` to `PATH`, or set `paths.tesseract_cmd` in `config.yaml`.
4. Verify: `tesseract --list-langs` shows `eng` and `hin`.

### 3. ExifTool
1. Download the Windows executable from <https://exiftool.org/> (`exiftool-XX.XX_64.zip`).
2. Unzip, rename `exiftool(-k).exe` to `exiftool.exe`, and put it (with its `exiftool_files` folder) in a folder on `PATH`,
   e.g. `C:\Tools\exiftool`.
3. Verify: `exiftool -ver`.

### 4. Model weights (do this while online)
Download CLIP ViT-B/32 and YOLOv8n once so the venue needs no internet. Weights go in the local cache; details will be added with Module A.

### 5. Run
```powershell
pytest                      # unit tests
streamlit run app/Home.py   # UI (pages are placeholders for now)
```

## Layout
`app/` Streamlit UI · `core/` analysis modules and models · `db/` SQLite schema and store · `refs/` verified reference emblems ·
`data/` synthetic dataset and labels · `scripts/` generators · `eval/` metrics · `tests/` · `config.yaml` settings.

## Module B (tamper) - what it can and cannot see
Measured on the synthetic **tune** split with `python eval/eval_tamper.py` (see the commit history for numbers).
- **JPEG grid/quantisation** finds pasted content that carries an earlier JPEG lattice (other quality and/or a shifted 8x8 grid),
  even when the whole file was saved again at the same quality. It needs a JPEG; PNGs and rendered PDF pages are skipped.
- **Noise residual** finds patches that are smoother than the page; **ELA** finds regions with a different recent save history.
- **Expected misses** (documented, not bugs): forgeries followed by a single final re-save at a lower quality hide their history from
  all three detectors; resampled pastes and small text patches are mostly missed; PDF text edits leave no pixel trace (Module C's
  incremental-update check covers them); the two `subtle` files are designed to be undetectable by forensics alone.
- Genuine emblems/seals on notices can still look "unusual" to the noise detector; Module A (reference match) is the right tool there.
