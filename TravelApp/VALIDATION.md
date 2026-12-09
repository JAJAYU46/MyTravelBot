# TravelApp validation

Validated on Windows on 2026-11-29 using Python 3.12, Node.js 22, PyAV, and FFmpeg. The React and TypeScript production build succeeded. The optional stand-alone ffprobe, ExifTool, and LibreOffice commands were absent from PATH. The verified metadata path used PyAV, and the PDF was generated directly with ReportLab.

## V12 overlay verification

The Windows fixture contains three shots, including a video cut under overlapping Traditional Chinese and English text and a transparent PNG. Decoded checks verify overlay start and exclusive end frames, continuity across a cut, and equivalent placement in 160×90 preview, 640×360 preview, and 1920×1080 final output. The test also checks PNG/JPEG/WebP decoding, independent opacity, source file fingerprints, Save As with companion assets, duplication, reopening in another workspace, and soundtrack retiming.

| Preview operation | Fixture time | Visual shots rendered | Visual shots reused |
| --- | ---: | ---: | ---: |
| Normal, cold with overlaps | 2.624 s | 3 | 0 |
| Normal, complete cache hit | 0.410 s | 0 | 0 |
| Normal, text-only change | 2.742 s | 0 | 3 |
| Normal, image-position change | 1.698 s | 0 | 3 |
| Low Quality, cold with overlaps | 1.662 s | 3 | 0 |

This is one short CPU fixture run. Overlay changes still re-encode the composed video. Wall time depends on machine load and encoding, including when all base shots are already cached.

The full Python regression run passed 42 tests, including the V12 fixture. The V12 tests were rerun after the final raster changes. Chromium verified canvas dragging and resizing, beat snapping, layer order, undo/redo, continuous previous-version playback, and save/reopen using intercepted HTTP responses. The TypeScript build and timeline geometry regression also passed.

Run `python -m unittest tests.test_overlays -v` for the FFmpeg integration checks. Run `node tests/v12-ui.cjs` with Playwright and Chrome installed for the UI fixture. It runs against the built frontend with intercepted HTTP responses. Set `TRAVELAPP_PLAYWRIGHT`, `TRAVELAPP_CHROME`, or `TRAVELAPP_PYTHON` to override the local tools.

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
