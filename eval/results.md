# Satyapath evaluation: TEST split (30 files)

Synthetic data only. The fusion model was fitted on the TUNE split; this split was not used for any tuning.
A file counts as *flagged* when its fused score >= 40 (verdicts "Needs review" and "Strong signs of tampering"). AI-assisted: an officer decides on every file.

| metric | value |
|---|---|
| precision | 0.71 (10/14) |
| recall | 0.67 (10/15) |
| F1 | 0.69 |
| false-alarm rate | 0.27 (4/15 genuine files flagged) |
| seconds per file | 1.4 (mean, modules ['A', 'B', 'C', 'D'], CPU) |
| "Strong signs" verdicts | 9 files, of which 9 truly tampered |

## Confusion matrix

| | flagged | not flagged |
|---|---|---|
| tampered | 10 (TP) | 5 (FN) |
| genuine | 4 (FP) | 11 (TN) |

## Recall per tamper type

| type | files | flagged | recall |
|---|---|---|---|
| chat_edit | 2 | 0 | 0.00 |
| copy_move | 2 | 2 | 1.00 |
| emblem_recolour | 2 | 2 | 1.00 |
| emblem_swap | 1 | 1 | 1.00 |
| pdf_incremental | 3 | 3 | 1.00 |
| subtle | 1 | 0 | 0.00 |
| upi_edit | 4 | 2 | 0.50 |

## False alarms per document kind (genuine files)

| kind | genuine | flagged |
|---|---|---|
| cert | 2 | 0 |
| chat | 2 | 0 |
| notice | 3 | 3 |
| pdf | 3 | 0 |
| upi | 5 | 1 |

## Examples

### True positive (highest score)

`notice_swap_01.jpg` (emblem_swap): score 87.8, Strong signs of tampering, confidence high, modules {'A': 0.8, 'B': 0.865, 'C': 0.9, 'D': 0.0}

Label notes: emblem swap; lang=en; forge=resample(x0.94)+final re-save; exif=software=PicsArt dates=MISMATCH(orig<modified)

Top findings:
- B:noise_inconsistency (0.86) Noise residual: local noise texture here is inconsistent with the rest of the page (robust z=19.0), which can 
- A:emblem_issuer_mismatch (0.80) The header text names Himgiri Revenue Department but the emblem is the reference emblem of Cyber Suraksha Cell
- C:editing_software (0.80) [HIGH] Software = 'PicsArt': the file was last written by image-editing software (picsart).

### False alarm (highest score)

`notice_genuine_03.jpg` (none): score 53.9, Needs review, confidence low, modules {'A': 0.0, 'B': 0.851, 'C': 0.0, 'D': 0.0}

Label notes: genuine notice issuer=2 lang=en; exif=camera=samsung SM-S911B +exposure dates=consistent

Top findings:
- B:noise_inconsistency (0.85) Noise residual: local noise texture here is inconsistent with the rest of the page (robust z=18.4), which can 
- B:noise_inconsistency (0.43) Noise residual: local noise texture here is inconsistent with the rest of the page (robust z=10.3), which can 

### Miss (lowest score)

`chat_edit_01.jpg` (chat_edit): score 27.0, Consistent, confidence medium, modules {'A': 0.0, 'B': 0.0, 'C': 0.0, 'D': 0.0}

Label notes: altered message text lang=en; forge=nosave-offset-grid (patch at other JPEG quality, saved at same q92); exif=stripped

Top findings:
- (no findings with score > 0)

## All files

| file | label | type | score | verdict | confidence | B | C | D |
|---|---|---|---|---|---|---|---|---|
| notice_swap_01.jpg | tampered | emblem_swap | 87.8 | Strong signs of tampering | high | 0.86 | 0.90 | 0.00 |
| notice_recolour_02.jpg | tampered | emblem_recolour | 87.2 | Strong signs of tampering | high | 0.86 | 0.90 | 0.00 |
| cert_copymove_03.jpg | tampered | copy_move | 84.7 | Strong signs of tampering | high | 0.97 | 0.90 | 0.00 |
| pdf_incremental_01.pdf | tampered | pdf_incremental | 79.3 | Strong signs of tampering | high | 0.00 | 0.84 | 0.80 |
| cert_copymove_01.jpg | tampered | copy_move | 79.1 | Strong signs of tampering | medium | 0.00 | 0.92 | 0.00 |
| upi_edit_03.jpg | tampered | upi_edit | 79.1 | Strong signs of tampering | medium | 0.00 | 0.92 | 0.00 |
| upi_edit_04.jpg | tampered | upi_edit | 78.5 | Strong signs of tampering | medium | 0.00 | 0.90 | 0.00 |
| pdf_incremental_03.pdf | tampered | pdf_incremental | 78.3 | Strong signs of tampering | high | 0.00 | 0.80 | 0.80 |
| pdf_incremental_05.pdf | tampered | pdf_incremental | 76.9 | Strong signs of tampering | medium | 0.00 | 0.84 | 0.00 |
| notice_recolour_03.jpg | tampered | emblem_recolour | 62.3 | Needs review | medium | 0.85 | 0.00 | 0.00 |
| notice_genuine_03.jpg | genuine | none | 53.9 | Needs review | low | 0.85 | 0.00 | 0.00 |
| notice_genuine_02.jpg | genuine | none | 53.3 | Needs review | low | 0.83 | 0.00 | 0.00 |
| notice_genuine_04.jpg | genuine | none | 51.8 | Needs review | low | 0.79 | 0.00 | 0.00 |
| upi_lowq_02.jpg | genuine | none | 49.3 | Needs review | low | 0.71 | 0.00 | 0.00 |
| cert_genuine_01.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| cert_genuine_02.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_edit_01.jpg | tampered | chat_edit | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_edit_03.jpg | tampered | chat_edit | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_genuine_04.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| chat_lowq_01.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_01.pdf | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_02.pdf | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| pdf_genuine_05.pdf | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_01.jpg | tampered | upi_edit | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_edit_07.jpg | tampered | upi_edit | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_01.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_05.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_06.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_genuine_07.jpg | genuine | none | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |
| upi_subtle_01.jpg | tampered | subtle | 27.0 | Consistent | medium | 0.00 | 0.00 | 0.00 |

## Limits

- 30 synthetic files: every percentage moves by ~3 points per file. Treat these as a smoke test, not a benchmark.
- Forgeries re-saved once at a lower quality, resampled pastes and PDF text edits leave little pixel evidence; the `subtle` file is designed to be undetectable by forensics alone.
- Genuine notices are still the main false-alarm source: Module A explains away noise findings that lie on a verified emblem, but the flagged regions on the test notices are the header rule and the seal, which A does not cover.
