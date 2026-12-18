# Satyapath: Claude Code Prompts (run in order)

Run Claude Code from inside the `Satyapath` folder, so it can read `ROADMAP.md` and `FEATURES.md`.
**Model:** Sonnet (medium) for everything. Switch to Opus or high effort only for prompts marked ⚡.
After each prompt: run the test it asks for, commit, then move on. One prompt per session is cleanest; use `/clear` between prompts.

---

## P0. Project setup
```
Read ROADMAP.md and FEATURES.md fully. This is our hackathon project "Satyapath".
Create the repo skeleton exactly as in ROADMAP.md section 0 (folders, empty modules with docstrings).
Create requirements.txt (Python 3.11): opencv-python, numpy, pillow, pymupdf, pypdf, pyexiftool,
pytesseract, streamlit, reportlab, pyyaml, scikit-learn, torch, open_clip_torch, ultralytics, pandas, pytest.
Create config.yaml with paths, fusion weights (equal for now), verdict thresholds (40/70).
Create core/models.py with dataclasses: Case, EvidenceFile, Finding (file_id, page, module, type, score 0-1,
bbox x,y,w,h, reason), ModuleResult, FileResult, Review.
Create db/schema.sql and db/store.py for the tables in ROADMAP.md section 1 (SQLite, simple functions, no ORM).
Write a README.md with Windows setup steps, including installing the Tesseract (with Hindi) and ExifTool binaries.
Add pytest tests for store.py. Run them.
```

## P1. Synthetic dataset generator
```
Implement scripts/make_synthetic.py per ROADMAP.md Phase 1.
Generate ~60 files into data/synthetic/ using only PIL/OpenCV-drawn content (no real documents, no real logos):
- fake UPI payment screenshots (render a phone-style receipt: amount, payee, UPI ID, UTR, date) — genuine and edited
  versions (amount/name/UTR changed by pasting a new text patch with slightly different font/JPEG level)
- chat screenshots with one altered message
- notice/letterhead images with a placeholder emblem (draw a simple invented seal) — genuine and swapped/recoloured emblem
- copy-move forgeries (clone a stamp region within the same image)
- PDFs created with reportlab, some then edited with pypdf incremental update
- genuine images re-saved at low JPEG quality (for false-alarm testing)
- 2 deliberately subtle forgeries (expected misses)
Write data/labels.csv: file, is_tampered (0/1), tamper_type, bbox, split (tune/test, 50/50 stratified).
Make it deterministic with a seed. Run it and show counts per type.
```

## P2. Intake + custody
```
Implement core/intake.py per ROADMAP.md Phase 2 and FEATURES.md section 1.
- ingest(case_id, paths, actor): accept jpg/png/pdf/zip; extract zips; copy each original to
  workspace/<case_id>/working/; compute SHA-256 of the ORIGINAL bytes; split PDFs into page PNGs (PyMuPDF, 200 dpi);
  insert into files table; write custody_log rows.
- verify_hash(file_id): recompute and compare.
Never modify the original file. Add pytest tests (same file twice = same hash; zip extraction; pdf page count). Run them.
```

## P3. Module B: tamper (ELA first)
```
Implement core/tamper.py per FEATURES.md section 3.
- ela(img, quality=90) -> heatmap (uint8) + score 0-1 + list of bbox regions (threshold + contours, merge small boxes)
- noise_residual(img) -> heatmap + score + regions (median filter residual, block variance)
- analyse(file) -> ModuleResult with Findings (module="B")
Save heatmaps as PNG next to the working copy. Keep everything uint8/OpenCV for speed.
Test on data/synthetic: print score for tampered vs genuine; show mean of each group.
```

## P4. ⚡ Copy-move detection
```
Add copy_move(img) to core/tamper.py: SIFT keypoints, match descriptors within the same image (k=3, skip self-match,
min spatial distance 20px), filter with ratio test, cluster matched pairs (DBSCAN on offset vectors), output source and
target bboxes when a cluster has >= 8 matches. Return score 0-1 + regions. Include it in analyse().
Validate on the copy-move files in data/synthetic and on 5 genuine files (should give no regions). Report results.
```

## P5. Module C: metadata
```
Implement core/meta.py per FEATURES.md section 4 using pyexiftool and pypdf.
Checks: editing-software tags (Photoshop, GIMP, Canva, PicsArt, Snapseed, Lightroom), created vs modified mismatch,
missing camera data on a JPEG claiming to be a photo, PDF producer/creator, ModDate > CreationDate, PDF incremental
updates (count %%EOF markers / xref sections). Each check -> Finding(module="C", reason human-readable,
bbox=None, evidence_ref=field name). Module score = max severity.
Handle missing ExifTool gracefully (warn, skip). Test on synthetic PDFs (edited vs clean).
```

## P6. Module D: OCR + entities + rules
```
Implement core/text.py per FEATURES.md section 5.
- ocr(img, langs="eng+hin") with pytesseract image_to_data -> words with bbox + confidence
- extract_entities(words): regex for INR amounts, dates, UPI IDs (x@bank), IFSC (^[A-Z]{4}0[A-Z0-9]{6}$),
  Indian phone numbers, 12-digit UTR, account numbers; keep bbox of each entity; store in entities table
- rules: invalid IFSC, impossible/future dates, amount-in-words vs digits mismatch, malformed UTR, scam phrases list
- words with confidence < 50 -> "uncertain" finding (low severity), never a fraud flag
- link_entities(case_id): same value across files -> link table
Module score from rule severities. Tests with synthetic UPI screenshots.
```

## P7. Module A: template matching
```
Implement scripts/build_ref_index.py and core/template.py per FEATURES.md section 2.
refs/ holds reference emblem images + refs.json (name, issuer, path, expected position as fraction of page).
For the demo use the invented emblems from the synthetic generator as the "verified" references.
- locate emblems: multi-scale OpenCV matchTemplate against each reference (scales 0.3-1.5), NMS
- embed each found crop with open_clip ViT-B-32 (cached, GPU if available, CPU fallback), cosine sim to nearest ref
- low similarity (<0.85, configurable) or colour/shape deviation -> Finding(module="A") with bbox
- layout check: position deviation vs expected -> low-severity finding
Test: genuine vs swapped/recoloured emblem files; print similarity distributions.
```

## P8. ⚡ Fusion + evaluation
```
Implement core/fusion.py and eval/evaluate.py.
fusion: features = module scores A,B,C,D (+ max finding severity). Fit logistic regression on the TUNE split only
(data/labels.csv), save weights to config.yaml. score = prob*100. Verdict: <40 Consistent, 40-70 Needs review,
>70 Strong signs of tampering. Confidence: high if >=3 modules agree on direction, medium if 2, else low.
evaluate.py: run the full pipeline on the TEST split only; output precision, recall, F1, false-alarm rate,
mean seconds per file, confusion matrix, per-tamper-type recall, and list 1 true positive, 1 false alarm, 1 miss
with file names. Save to eval/results.md. Make sure tune and test never mix.
```

## P9. Pipeline runner
```
Create core/pipeline.py: analyse_case(case_id) runs modules A-D on every file/page, stores findings and results,
writes custody_log "analyse" rows, and handles any module crashing (log error, continue with others).
Add a CLI: python -m core.pipeline --case <id> --input <folder>. Run it on data/synthetic test split.
```

## P10. Streamlit UI
```
Build the Streamlit app per FEATURES.md section 7 (pages in app/ as in ROADMAP.md).
- Home: list/create cases
- Upload: drag-drop files/zip -> intake -> run pipeline with a progress bar
- Triage: table sorted by score, verdict badges (green/amber/red), filters by verdict and module
- Review: original vs heatmap overlay side by side; findings list; clicking a finding draws its bbox;
  per finding Accept / Reject / Correct + note -> reviews table + custody_log; show AI verdict and officer decision
- Entities: table of linked entities across files
Clear, police-friendly design, navy/orange. Label every verdict "AI-assisted — officer decides".
```

## P11. Report export
```
Implement core/report.py with ReportLab per FEATURES.md section 8.
Per-file PDF: case info, file name, SHA-256 (re-verified at export), verdict + confidence, original and overlay images,
findings table (module, page, bbox, reason, officer decision), custody log, limitations note.
Case summary PDF: all files with verdicts and officer decisions. Add download buttons on the Review page.
```

## P12. Hardening + demo
```
1. scripts/demo_reset.sh (and .bat for Windows): wipe DB/workspace, load a 10-file demo case from data/synthetic.
2. CPU-only mode flag in config; verify the full pipeline runs with CUDA disabled.
3. Verify zero network calls during analysis.
4. Run pytest, the eval script, and the full demo flow; fix anything broken.
5. Update README with exact run commands and the demo script steps.
```
