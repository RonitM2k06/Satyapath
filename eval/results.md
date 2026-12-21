# Satyapath evaluation: HELD-OUT set (40 files)

Synthetic data only. The held-out set was generated afterwards with a new seed (`data/heldout/`, `data/heldout_labels.csv`) and was evaluated once, after every threshold, rule and the fusion model (fitted on tune + dev) were frozen. No individual held-out file was inspected while tuning.
A file counts as *flagged* when its fused score >= 40 (verdicts "Needs review" and "Strong signs of tampering"). AI-assisted: an officer decides on every file.

| metric | value |
|---|---|
| precision | 0.82 (14/17) |
| recall | 0.70 (14/20) |
| F1 | 0.76 |
| false-alarm rate | 0.15 (3/20 genuine files flagged) |
| seconds per file | 1.9 (mean, modules ['A', 'B', 'C', 'D'], CPU) |
| "Strong signs" verdicts | 12 files, of which 12 truly tampered |

## Tune and dev splits (for reference only)

The fusion model was fitted on these 60 files and Module A/B rules were tuned on them, so these numbers are optimistic. `dev` is the former test split: it was inspected during development and is no longer held out.

| split | files | precision | recall | F1 | false-alarm rate |
|---|---|---|---|---|---|
| tune | 30 | 0.75 | 0.80 | 0.77 | 0.27 (4/15) |
| dev | 30 | 0.91 | 0.67 | 0.77 | 0.07 (1/15) |

## Confusion matrix (held-out)

| | flagged | not flagged |
|---|---|---|
| tampered | 14 (TP) | 6 (FN) |
| genuine | 3 (FP) | 17 (TN) |

## Recall per tamper type (held-out)

| type | files | flagged | recall |
|---|---|---|---|
| chat_edit | 3 | 2 | 0.67 |
| copy_move | 3 | 3 | 1.00 |
| emblem_recolour | 2 | 2 | 1.00 |
| emblem_swap | 2 | 2 | 1.00 |
| pdf_incremental | 3 | 3 | 1.00 |
| subtle | 2 | 0 | 0.00 |
| upi_edit | 5 | 2 | 0.40 |

## False alarms per document kind (genuine files)

| kind | genuine | flagged |
|---|---|---|
| cert | 3 | 0 |
| chat | 3 | 1 |
| notice | 4 | 1 |
| pdf | 3 | 1 |
| upi | 7 | 0 |

## Examples

### True positive (highest score)

`notice_recolour_03.jpg` (emblem_recolour): score 92.7, Strong signs of tampering, confidence high, modules {'A': 0.7, 'B': 0.827, 'C': 0.9, 'D': 0.0}

Label notes: emblem recolour; lang=en; forge=resave (expected hard: one final re-save hides the history); exif=software=Adobe Photoshop 25.0 dates=MISMAT

Top findings:
- B:jpeg_grid (0.83) JPEG grid/quantisation: this region carries an earlier JPEG compression lattice (different 8x8 grid offset and
- C:editing_software (0.80) [HIGH] Software = 'Adobe Photoshop 25.0': the file was last written by image-editing software (photoshop).
- A:emblem_colour_mismatch (0.70) The emblem matches the shape of the reference "Vindhya Payments Ltd" but its colours differ from it (colour di

### False alarm (highest score)

`chat_lowq_01.jpg` (none): score 59.0, Needs review, confidence low, modules {'A': 0.0, 'B': 0.814, 'C': 0.0, 'D': 0.0}

Label notes: genuine re-saved at JPEG q=25; exif=none

Top findings:
- B:jpeg_grid (0.81) JPEG grid/quantisation: this region carries an earlier JPEG compression lattice (different 8x8 grid offset and
- B:jpeg_grid (0.32) JPEG grid/quantisation: this region carries an earlier JPEG compression lattice (different 8x8 grid offset and

### Miss (lowest score)

`chat_edit_01.jpg` (chat_edit): score 26.8, Consistent, confidence medium, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}

Label notes: altered message text lang=en; forge=resave (expected hard: one final re-save hides the history); exif=stripped

Top findings:
- (no findings with score > 0)

## All files

| file | label | type | score | verdict | confidence | B | C | D |
|---|---|---|---|---|---|---|---|---|
| notice_recolour_03.jpg | tampered | emblem_recolour | 92.7 | Strong signs of tampering | high | 0.83 | 0.90 | 0.00 |
| notice_swap_03.jpg | tampered | emblem_swap | 92.6 | Strong signs of tampering | high | 0.57 | 0.90 | 0.00 |
| notice_swap_02.jpg | tampered | emblem_swap | 92.3 | Strong signs of tampering | high | 0.35 | 0.90 | 0.00 |
| notice_recolour_02.jpg | tampered | emblem_recolour | 92.0 | Strong signs of tampering | high | 0.52 | 0.90 | 0.00 |
| upi_edit_02.jpg | tampered | upi_edit | 91.0 | Strong signs of tampering | high | 0.98 | 0.92 | 0.00 |
| cert_copymove_01.jpg | tampered | copy_move | 89.4 | Strong signs of tampering | high | 0.67 | 0.92 | 0.00 |
| cert_copymove_05.jpg | tampered | copy_move | 87.2 | Strong signs of tampering | high | 0.48 | 0.90 | 0.00 |
| pdf_incremental_02.pdf | tampered | pdf_incremental | 87.0 | Strong signs of tampering | high | 0.00 | 0.80 | 0.80 |
| pdf_incremental_03.pdf | tampered | pdf_incremental | 87.0 | Strong signs of tampering | high | 0.00 | 0.80 | 0.80 |
| upi_edit_06.jpg | tampered | upi_edit | 86.7 | Strong signs of tampering | medium | 0.00 | 0.92 | 0.00 |
| chat_edit_02.jpg | tampered | chat_edit | 86.3 | Strong signs of tampering | medium | 0.00 | 0.90 | 0.00 |
| pdf_incremental_04.pdf | tampered | pdf_incremental | 84.0 | Strong signs of tampering | medium | 0.00 | 0.80 | 0.00 |
| cert_copymove_02.jpg | tampered | copy_move | 67.7 | Needs review | low | 0.95 | 0.00 | 0.00 |
| chat_lowq_01.jpg | genuine | none | 59.0 | Needs review | low | 0.81 | 0.00 | 0.00 |
| chat_edit_03.jpg | tampered | chat_edit | 46.8 | Needs review | low | 0.52 | 0.00 | 0.00 |
| notice_genuine_05.jpg | genuine | none | 44.0 | Needs review | low | 0.45 | 0.00 | 0.00 |
| pdf_genuine_03.pdf | genuine | none | 41.6 | Needs review | low | 0.00 | 0.20 | 0.00 |
| cert_genuine_01.jpg | genuine | none | 34.7 | Consistent | medium | 0.22 | 0.00 | 0.00 |
| cert_genuine_02.jpg | genuine | none | 34.7 | Consistent | medium | 0.22 | 0.00 | 0.00 |
| cert_lowq_01.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_edit_01.jpg | tampered | chat_edit | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_genuine_02.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_genuine_03.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_subtle_01.jpg | tampered | subtle | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| notice_genuine_02.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| notice_genuine_04.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| notice_lowq_01.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_01.pdf | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_05.pdf | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_01.jpg | tampered | upi_edit | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_05.jpg | tampered | upi_edit | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_08.jpg | tampered | upi_edit | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_01.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_02.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_04.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_06.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_07.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_08.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_lowq_01.jpg | genuine | none | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_subtle_01.jpg | tampered | subtle | 26.8 | Consistent | medium | 0.00 | 0.00 | 0.00 |

## Limits

- 40 synthetic files: every percentage moves by 2.5-5 points per file. Treat these as a smoke test, not a benchmark.
- The held-out set comes from the same generator as tune and dev (same templates, fonts, emblems, forgery recipes), so it measures generalisation to new samples, not to real-world documents. Real accuracy is unknown.
- Forgeries re-saved once at a lower quality, resampled pastes and PDF text edits leave little pixel evidence; the `subtle` files are designed to be undetectable by forensics alone.
- Known gaps: chat/UPI text edits that leave no pixel or metadata trace; heavily recompressed genuine files can show a JPEG-grid anomaly.
