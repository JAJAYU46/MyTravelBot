# TravelApp validation

Validated on Windows on 2026-11-29 using Python 3.12, Node.js 22, PyAV, and FFmpeg. The React and TypeScript production build succeeded. The optional stand-alone ffprobe, ExifTool, and LibreOffice commands were absent from PATH. The verified metadata path used PyAV, and the PDF was generated directly with ReportLab.

## Milestones

| Milestone | Verified result |
| --- | --- |
| V1 · Media index | Indexed all 231 supplied files, including 227 MOV, 3 MP4, and 1 PNG. An unchanged scan reused all 231 metadata records. Four files without reliable capture times stayed Unknown. Regression tests covered mixed and case-insensitive extensions, overlapping and missing folders, malformed media, EXIF and QuickTime timestamps, Instagram publication time, timezone offsets, and persistent corrections. |
| V2 · Sampling | Verified preference handling, duplicate suppression, chronological event coverage, cached analysis reuse, and valid source ranges on real MOV highlights. |
| V3 · Film | Published two nine-second H.264/AAC films from the supplied travel clips. Verified that edited cuts and titles survive JSON reopen. Verified music trimming, undo and redo, and actual playback of the generated preview in Chromium. |
| V4 · Smart Mode | Verified local CPU inference, cached outputs, and fallback to Fast Mode with an automated ONNX fixture. Also verified 1,000-value embeddings, top-three labels, and cache reuse using the public MobileNetV2 model on the supplied PNG, a dated MOV, and an unknown-time video. Optional model configuration remains disabled by default. |
| V5 · Photobook | Exported A5 photobooks as PDF and PPTX without music. Verified page sizes, separate editable pictures and text runs, saved captions, and book JSON round-trips. Rendered and visually reviewed all eight pages of the combined validation book. |
| Desktop | Opened the TravelApp projects screen in a native Windows pywebview window. Ran the interactive editor smoke test in Chromium through media selection, scan, music trim, film generation, preview playback, undo and redo, book editing, PDF export, and reopening. The smoke test reported zero JavaScript errors. |

## End-to-end scenarios

| Scenario | Outcome | Latest validation output |
| --- | --- | --- |
| A · Video + Travel Book | Two source folders, edited timing and title, edited page caption, MP4/PPTX/PDF export, and both portable edits reopened | [Combined output](output/validation/Scenario_A_Combined_517a6c8e) |
| B · Video only | A different folder selection reused metadata and analysis, exported a nine-second film, and reopened its edited timeline | [Film output](output/validation/Scenario_B_Film_d6459fb8) |
| C · Book without music | Edited book reopened and exported independently to PPTX and PDF. The PDF-only export also succeeded. | [Book output](output/validation/Scenario_C_Book_45e484a2) · [PDF output](output/validation/Scenario_C_Book_b55fbeb3) |
| D · Incremental scan | Reused all 231 records, found one new synthetic JPEG outside the protected tree, and retained existing project edits | Source paths, sizes, and modification times matched before and after the run. |

The clips and photobook images in these examples came from the supplied travel media. The validation soundtrack is a locally generated WAV included in the validation directory. All temporary inputs, rendered files, database writes, and caches stayed outside `TravelMedia`.

## Automated checks

- `python -m unittest discover -s tests -v` passed all 11 tests, including relinking, job cancellation and retry, two-stage caching, and the three output file formats.
- `python -m tests.e2e_actual` passed scenarios A–D against the supplied media.
- `npm --prefix frontend run build` succeeded.
- `node tests/ui-smoke.cjs` passed with a local Chromium installation.
- `python -m tests.native_smoke` verified the Windows pywebview page load.

The Chromium smoke run uses full-path inputs in place of native file dialogs. The PowerPoint check opens the PPTX with python-pptx and inspects its editable objects. The Smart Mode checks establish local inference and cache behavior. Classification quality and event-association accuracy depend on the model and collection.
