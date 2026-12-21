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

### 4. Model weights (optional, only for the CLIP step of Module A)
Not needed to run the pipeline or the demo. If you enable CLIP later (`modules.A.use_clip` in `config.yaml`), cache the weights once while online
with `python scripts/download_models.py` (download only, does not load the model).

### 5. Run
```powershell
pytest                                   # unit + UI smoke tests (~15 s)
scripts\demo_reset.bat                   # wipe DB/workspace, build "Demo Case 01" (10 synthetic files) and analyse it
streamlit run app/Home.py                # UI
python -m core.pipeline --case 1 --input C:\evidence\batch1     # headless: ingest a folder into case 1 and analyse
python eval/evaluate.py                  # TEST-split metrics -> eval/results.md  (add --limit 5 for a quick check)
```
`demo_reset.bat` deletes `data/satyapath.db` and `workspace/` - do not run it on real cases.

## Demo script (about 5 minutes)
1. **Home**: open *Demo Case 01*. Type an officer name in the sidebar (it is written to the custody log).
2. **Triage**: 10 files sorted by score, verdict badges (red / amber / green). Say: "AI-assisted, the officer decides". Filter to *Strong signs*.
3. **Review** `cert_copymove_03.jpg`: the cloned stamp is boxed; switch **View** to *Heatmap overlay* (Copy-move). Read the finding's plain-language reason. **Accept** with a note.
4. **Review** `pdf_incremental_02.pdf`: no pixel trace, but metadata (Module C) and text (Module D) flag a PDF edited after creation. Accept.
5. **Review** `notice_genuine_05.jpg` (amber): the genuine emblem confuses the noise detector. **Reject** it as a false alarm with a note: this is the human-in-the-loop moment.
6. Click **Verify hash now**: SHA-256 still matches the value recorded at ingest. Open *Chain of custody*: ingest, analyse, review rows.
7. **Entities**: extracted UPI IDs / amounts / dates and identifiers repeated across files.
8. **Report**: build the case PDF and download it (hash, verdict, images, findings, officer decisions, custody log, limitations).

## Metrics (synthetic TEST split, 30 files; fusion fitted on the separate TUNE split)
From `eval/results.md` (modules A, B, C, D; flagged = score >= 40): precision 0.71, recall 0.67, F1 0.69, false-alarm rate 0.27, 1.9 s per file on CPU.
All 9 "Strong signs" verdicts were truly tampered. The line-structure filter (Module B) and seal verification (Module A) lowered the scores of
the genuine notices but did not change the headline numbers: they still sit just above the flag line (signature strokes, some emblems not matched).
Weak spots: chat/UPI text edits that leave no pixel or metadata trace, the deliberately undetectable `subtle` file, a heavily recompressed genuine UPI file.
Thirty files is a smoke test, not a benchmark.

## Module A (reference emblems and seals) - what it does and cannot do
Finds known emblems and seals from `refs/refs.json` on each page (`cv2.matchTemplate`, multi-scale, seals also over +-14 degree rotations), then checks
colour (recoloured), structure (SSIM), the issuer named in the header text vs. the emblem (swapped logo) and layout. A verified emblem or seal lets the
pipeline explain away Module B noise/ELA findings that lie on it (kept in the case as info notes, never deleted). Limits: only the synthetic references
(8 emblems, 7 seals; seal variants of equal shape are told apart by colour); the issuer check needs readable header text (Hindi is borderline); the coarse
search misses some fine-detail emblems; signatures and rules are not examined.
Optional CLIP embedding check: set `modules.A.use_clip: true` in `config.yaml` after `python scripts/download_models.py`. It is off by default and was **not**
run or measured in development (torch/CLIP loading was avoided after a machine crash); the code path is unit-tested with a stub embedder only.

## Module B line filter
ELA and noise regions are dropped when they are thin or elongated (shorter side < 12 px or aspect > 8), or when >= 70% of their ink pixels lie on long straight
horizontal/vertical strokes (header rules, table lines, Devanagari headline bars). Curvy strokes such as signatures are not covered.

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
