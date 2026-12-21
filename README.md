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
python eval/evaluate.py                  # held-out metrics -> eval/results.md (evaluate once; use --split dev --limit 5 for a dry run)
```
`demo_reset.bat` deletes `data/satyapath.db` and `workspace/` - do not run it on real cases.

## Sign-in and demo accounts
The UI starts at a login page. Three demo accounts (officer, supervisor, read-only auditor) are listed on that page with their username and demo
password; click **Use this account**, then **Sign in**. Officer and supervisor can upload, decide and export; the auditor can only look. The signed-in
user's name is the actor written to the chain of custody. Accounts live in `config.yaml` under `auth:` as salted PBKDF2 hashes; regenerate or change
the demo password with `python scripts/make_demo_accounts.py [--password TEXT]`. This is demo-grade access control for a single machine, not a
security boundary. Sessions last until the tab is closed.

## Design system
`app/theme.py` (tokens + global CSS), `app/components.py` (page header, cards, stat tiles, verdict badges, module chips, finding rows, custody timeline),
`app/ui.py` (sidebar, page scaffold). Navy and saffron palette, Inter if installed (else Segoe UI / system-ui; drop `Inter.woff2` into `app/static/fonts/`
for an offline copy). Screenshots of every page are in `design/screens/`.

## Demo script (about 5 minutes)
1. **Sign in** as the officer demo account, then **Home**: open *Demo Case 01*.
2. **Triage**: 10 files sorted by score, verdict badges (red / amber / green). Say: "AI-assisted, the officer decides". Filter to *Strong signs*.
3. **Review** `cert_copymove_03.jpg`: the cloned stamp is boxed; switch **View** to *Heatmap* and pick *Copy-move*. Read the finding's plain-language reason, open *Details and decision*, **Accept** with a note.
4. **Review** `pdf_incremental_02.pdf`: no pixel trace, but metadata (Module C) and text (Module D) flag a PDF edited after creation. Accept.
5. **Review** `notice_genuine_05.jpg` (amber): the genuine emblem confuses the noise detector. **Reject** it as a false alarm with a note: this is the human-in-the-loop moment.
6. Click **Verify hash now**: SHA-256 still matches the value recorded at ingest. Scroll to *Chain of custody* at the foot of the page: ingest, analyse, review rows.
7. **Entities**: extracted UPI IDs / amounts / dates and identifiers repeated across files.
8. **Report**: build the case PDF and download it (hash, verdict, images, findings, officer decisions, custody log, limitations).

## Metrics
Three splits, all synthetic: **tune** (30) and **dev** (30, the former test split: inspected during development, no longer held out) were used to build rules and
fit the fusion model; **heldout** (40, `data/heldout/`, generated afterwards with a new seed, same kinds and forgery mix, `refs/` unchanged) was evaluated once
after everything was frozen. From `eval/results.md` (flagged = fused score >= 40; modules A, B, C, D; CPU):

| split | precision | recall | F1 | false-alarm rate |
|---|---|---|---|---|
| **heldout (40)** | **0.82** | **0.70** | **0.76** | **0.15 (3/20)** |
| dev (30, fitted on) | 0.91 | 0.67 | 0.77 | 0.07 |
| tune (30, fitted on) | 0.75 | 0.80 | 0.77 | 0.27 |

About 1.9 s per file. All 12 "Strong signs" verdicts on the held-out set were truly tampered; copy-move, emblem swap/recolour and PDF incremental edits were all flagged.
Misses: the two deliberately undetectable `subtle` files, most UPI text edits and a chat edit that leave no pixel or metadata trace.
Forty files is a smoke test, not a benchmark, and the held-out set comes from the same generator as tune/dev: it shows generalisation to new samples, not to real documents.

## Module A (reference emblems and seals) - what it does and cannot do
Finds known emblems and seals from `refs/refs.json` on each page (`cv2.matchTemplate`, multi-scale, seals also over +-14 degree rotations), then checks
colour (recoloured), structure (SSIM), the issuer named in the header text vs. the emblem (swapped logo) and layout. A verified emblem or seal lets the
pipeline explain away Module B noise/ELA findings that lie on it (kept in the case as info notes, never deleted). Limits: only the synthetic references
(8 emblems, 7 seals; seal variants of equal shape are told apart by colour); the issuer check needs readable header text (Hindi is borderline).
Matching uses a light blur and a coarse-to-fine search around the best coarse hit, so fine-detail emblems and thin seal rings are found reliably.
Optional CLIP embedding check: set `modules.A.use_clip: true` in `config.yaml` after `python scripts/download_models.py`. It is off by default and was **not**
run or measured in development (torch/CLIP loading was avoided after a machine crash); the code path is unit-tested with a stub embedder only.

## Module B line filter
ELA and noise regions are dropped when they are thin or elongated (shorter side < 12 px or aspect > 8), or when >= 70% of their ink pixels lie on long straight
horizontal/vertical strokes (header rules, table lines, Devanagari headline bars). 
Signature-like regions (sparse thin dark ink forming one or a few connected strokes in the bottom 35% of a page; typed text breaks into many parts) are kept as info notes with score 0.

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
