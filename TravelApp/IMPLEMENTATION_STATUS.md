# TravelApp implementation status

The upgrade uses the existing media index, project JSON, film editor, and FFmpeg renderer.

## V12.9 — Ultra-Compact Overlay Editor UI

The selected text overlay opens with a compact toolbar for text, font size, text color, background, bold, duplication, and deletion. Expand Text opens multiline editing. The split **BG** control toggles the background and opens its color, opacity, padding, and radius popover. **More** opens precise timing and positioning, typography, visibility, layer order, canvas editing, and copying. The toolbar wraps in narrow windows. Image overlays keep their existing editing layout.

The toolbar groups the existing editor commands and preserves the film undo stack and saved overlay format. The Chromium workflow covers wide and narrow layouts, popovers, selection, Undo/Redo, canvas editing, timeline movement, and saving.

## V12.1–V12.7 Multi-layer timeline overlays

| Phase | Integration |
| --- | --- |
| V12.1 | `frontend/src/film.tsx`, `frontend/src/model.ts`, `frontend/src/overlays.tsx` and `frontend/src/style.css` extend the current timeline, common time scale, preview pane, and film undo stack. |
| V12.2–V12.4 | `backend/overlays.py` shares Pillow rasterization across preview and export. `backend/api.py` exposes project-scoped image import and PNG rasterization. The editor supports both direct canvas gestures and numeric controls. `config.example.json` documents the optional Traditional Chinese font. |
| V12.5 | Overlay edits remain attached to the global timeline. `backend/film.py` and `backend/studio.py` proportionally retime the collection when a soundtrack or regenerated film changes total length. The overlay track order and clip lock states persist. |
| V12.6–V12.7 | `backend/film.py` composes RGBA overlays after the existing shot cache, then muxes the original audio path. `backend/studio.py` copies assets beside portable JSON on Save As and export. `schemas/travel-v1.schema.json` adds the optional top-level collection with no migration. |
| Tests and docs | `tests/test_overlays.py` checks rasterization, decoded frames, cache reuse, retiming, and portability. `tests/v12-ui.cjs` exercises the browser controls with mocked HTTP. `README.md`, `VALIDATION.md` and `version history.txt` document the workflow. |

Intervals use global integer milliseconds and the renderer's rounded frame numbers. The end is exclusive. The overlay cache identity tracks layer order, properties, fonts, assets, and render dimensions. Visual-shot and ambience keys stay independent. Overlay changes re-encode the composed preview stream from cached shots. Legacy projects have an empty overlay collection by default.

## V9.1–V9.5 Sampling Focus

| Version | Files and functions | Result |
| --- | --- | --- |
| V9.1 | `frontend/src/film.tsx`, `model.ts`, `style.css`, `backend/core.py` (`sampling_focus`) | Added six keyboard-accessible subject toggles and one strength slider. Auto clears the selected subjects. The controls write project settings without submitting a processing job. |
| V9.2 | `backend/smart.py` (`FocusModel`, `focus_scores`, `classify_focus`), `config.example.json` | Added the optional CPU CLIP ViT-B/32 quantized ONNX model and tokenizer. Stores one independent score per canonical label and timestamp in the existing SQLite analysis cache. Model, tokenizer, prompts, source fingerprint, preprocessing version and sample schedule are part of cache identity. Warm classification can reuse results before loading an inference session. |
| V9.3 | `backend/sampling.py` (`select`, `focus_candidates`, `focus_boost`), `backend/film.py` (`generate_film`, `sample_film`, `make_clip`) | Adds a quality-gated boost of up to 0.30 to the existing quality, video and seeded scoring. Takes the strongest selected-label score with a small coverage adjustment. Keeps chronological output, event rounds, duplicate handling, pins, hard exclusions, and existing beat cuts. Anchors selected video matches to the sampled frame inside the rendered interval. |
| V9.4 | `backend/studio.py` (`Studio.task`), `frontend/src/film.tsx`, `main.tsx` | Fast and Smart Auto keep their existing analysis. Custom Focus requires an explicit Smart Mode choice. A zero strength bypasses CLIP. Jobs report classified and reused sources, and model failures preserve the saved film. |
| V9.5 | `backend/film.py` (`resample_focused_film`), `backend/studio.py` (`copy_sampling_settings`, `import_edit`), `schemas/travel-v1.schema.json`, `tests/test_v9.py`, `tests/v9-ui.cjs` | Custom resampling uses eligible project sources and preserves locked clips and all existing slot times. Selected replacements are assigned in capture order. Preferences travel with saved version-1 film JSON. No schema migration or rendering cache version change was required. |

The V8 workspace had MobileNetV2 and the 1,000-class ImageNet list configured. Fast Mode measured quality, hashes and sparse video motion. It tried up to eight timestamps and retained up to four distinct highlights. Smart Mode used one orientation-corrected photo or the highest-ranked representative video timestamp per source. It stored a normalized embedding and the top three scores from a single softmax in SQLite. Both generation buttons reused valid caches and computed missing Fast or Smart analysis as needed. The ImageNet list includes animal and food classes, some scenery and buildings, and a few specific people classes. It lacks a general Human or City class. V9 retains these legacy outputs and uses independent CLIP prompts for Landscape, Human, Animal, City, Architecture and Food under Custom Focus.

V9 classifies Fast highlights plus up to three targeted timestamps in video gaps, with no proxy transcode. A source that matches multiple subjects gets at most the boost of its strongest label. A subject with a cosine margin below 0.02 gets zero relevance. The next 0.055 of margin maps linearly to the full score. These scores are heuristic relevance estimates. Brief subjects between samples, difficult framing, and visually ambiguous categories can reduce accuracy. Fixed locked slots can constrain chronology relative to newly selected shots. Use Auto Generate to change trim or exact shot count. Photobook sampling remains on the existing path.

V9 verification passed 36 Python tests, the TypeScript build, the Node deletion checks, and the V9, V8, and V7.9 Chromium workflows. The V9 workflow classified five disposable sources on the first generation and reused all four eligible classifications on resampling. It also verified saved controls, Auto reset, and the unchanged locked clip and slot boundaries. The V8 workflow exercised both preview qualities and MP4, PPTX and PDF export. Comparing the V9 Auto path directly with the V8 source produced identical timeline content across 27 editing-style, shot-plan and seed combinations.

With the installed 153.7 MB quantized model, a local CPU check classified six public photos and three targeted frames from one six-second video. The classification pass after Fast analysis took 5.481 seconds cold and 0.875 seconds warm. The warm pass reused all seven source records without inference. The strongest relevance corresponded to the intended category on all six reference photos. City was weaker on the street photo featuring a bus, and one cat photo received spurious secondary Food relevance. The Animal-focused test chose 5.000–5.900 seconds from the cat half of a mountain-to-cat video. These are small fixture results and inference time varies with hardware and source media.

## V8.1–V8.5

| Version | Implementation | Verification |
| --- | --- | --- |
| V8.1 | `backend/film.py` uses a centered, eased 1.00×–1.04× zoom. FFmpeg rounded the old output-resolution crop to integer positions and aligned them to the subsampled chroma grid. The animation now crops on a 2× 4:4:4 working surface and scales back before overlays and encoding. The zoom filter keeps its own exact frame clock. Only animated-photo shot keys were bumped. | Synthetic line tracking measured lower frame-to-frame acceleration spikes and less total motion. The 156-frame regression covers normal and low-quality playback. A mixed portrait/landscape MP4 verified durations, exact frame count and BT.709 output. |
| V8.2 | `backend/core.py` validates project settings. `backend/studio.py` filters indexed capture dates before film or book analysis. `backend/film.py` uses full index chronology for surviving locked shots. `frontend/src/library.tsx`, `model.ts` and `style.css` provide the date fields and gallery status. | Tests checked inclusive endpoints, a corrected timestamp crossing a UTC date boundary, unknown dates, disabled behavior, protected footage, Auto/Exact/Approximate counts, Fast/Smart analysis, portable import, and mandatory stills outside the range. |
| V8.3 | `frontend/src/source-preferences.tsx` shares the existing project-level Pin/Exclude controls between `film.tsx` and `library.tsx`. `main.tsx` supplies the project patch operation and updates the active project on success. | Source preferences retain the existing mutual exclusion and apply to all uses of the source in the project. The clip’s Keep this shot setting is independent. |
| V8.4 | `backend/api.py` validates and serves the configured image, `main.tsx` and `style.css` render it in the sidebar, and `config.example.json` documents `LogoIcon`. | Format, transparency, path traversal, disguised file content, and missing-image fallback tests cover PNG, JPEG, and WebP. The asset response bypasses browser caching. |
| V8.5 | `frontend/src/model.ts` extends source ranges within verified bounds. `film.tsx` applies deletion in one edit. `backend/api.py` supplies project-scoped video duration from the current index or a read-only probe. | Boundary and fallback tests covered both extension directions, short and unknown footage, photos, and gap-free timing. Decoded previews and MP4 confirmed the newly added source frames played and the unaffected shot cache was reused. |

The old delete handler added the full slot to the next clip for a first or middle deletion, or to the previous clip for a last deletion. With two clips, the sole remaining clip absorbed the slot. It locked the recipient and left Source In and Source Out unchanged, so the renderer cloned the final frame when the trimmed footage ran out. V8.5 keeps that recipient as the first choice. It extends Source In backward for the next clip and Source Out forward for the previous clip, using the other end of the same source if needed. If that source runs short, the other adjacent clip can take the remainder. A photo can absorb time naturally. If available footage is exhausted, the editor reports the resulting hold. Deletion can extend a locked neighbor and reports when it does so. Resampling still protects that clip.

There is no schema migration. Both version-1 portable edit formats can include optional `sampling_date_range` metadata. Older documents without it retain the project's current setting when imported into that project, and start unrestricted in a new project. Date changes leave the gallery and saved timeline or layout in place. Unknown capture dates require correction for ordinary date-limited sampling. SVG is unsupported. The working resolution makes a cold animated shot more expensive to render, and tiny movement can still step at Low Quality resolution.

V8 regression coverage lives in `tests/test_v8.py`, `tests/v8-timeline.cjs`, and `tests/v8-ui.cjs`. The browser fixture reuses `tests/v6_ui_server.py --v8` and writes to disposable local storage.

Verification passed the TypeScript build, all 32 Python tests, the Node deletion tests, the V7.9 Chromium regression and the V8 Chromium workflow. The V8 browser run loaded a V7.9-shaped project, exercised both editors, checked preferences and undo/redo, built both preview profiles, and exported MP4, PPTX and PDF. The integration MP4 contained 144 BT.709 frames over six seconds with audio. The PDF and editable PPTX each contained four A5 landscape pages. Three separate local server starts served PNG, then JPEG, then the missing-logo fallback using the same frontend build.

## V7.9 Media Library preview default

The **Low Quality** checkbox beside the Media Library filters sets the default for video previews. It starts off in a fresh workspace. A player-level override applies to the selected video. Switching items returns to the library default. Changing the library checkbox clears the override and uses the current playback timestamp when the replacement video is ready.

TravelApp stores the setting in `data/library-preview-quality.json`, so it survives changes to the local server port between launches. The checkbox uses the existing V7.2 proxies and their cache. The preference is app-level and separate from project files and Film Editor controls.

Verification passed the frontend build, all three source-preview unit tests, and the Chromium scenario with `TRAVELAPP_VERIFY_V79=1`. The browser test checked playback position, per-item overrides, filter and sort preservation, cache reuse, navigation, reload, and the absence of scan or analysis requests. A separate TravelApp process read the saved setting from disk.

## V7 implementation

| Version | Existing code extended | Verification |
| --- | --- | --- |
| V7.1 | Film settings, beat planner, Studio save, version 1 travel JSON | Exact 20, 65, and 200, approximate presets, legacy Auto, feasibility messages, locked clip preservation and chronology |
| V7.2 | Source playback component, scoped API and FFmpeg proxy jobs | Separate normal/low caches, 160×90 fixture, duration, and full-source seeking |
| V7.3 | Build Playback Preview controls and renderer | Actual 160×90 timeline output with source trims, rotation, framing, and audio |
| V7.4 | Existing V6.7 shot cache | Full-preview hits and single-shot invalidation in both profiles, shared compatible PCM ambience |
| V7.5 | Book settings, generation defaults and crop geometry | Legacy Fill, Fit on new placements, manual overrides |
| V7.6 | Placement data, thumbnails, PPTX and PDF image preparation | EXIF before manual rotation, repeated placements stay independent, original A4/A5 dimensions |
| V7.7 | Shared replacement dialog, cached frame thumbnails and book placement editing | Photo and video candidates, displayed timestamp, cancel, and saved replacements |
| V7.8 | Saved film references, targeted still selection, existing book layout and exports | Independent edited ranges from one video, extra pages, ordinary photo fill, persistence, and editable PPTX objects |

V7 touches `backend/film.py`, `backend/previews.py`, `backend/api.py`, `backend/studio.py`, `backend/book.py`, and `backend/sampling.py`. The corresponding controls extend `frontend/src/film.tsx`, `media-preview.tsx`, `source-window.tsx`, `replace-media.tsx`, `book.tsx`, `main.tsx`, and `model.ts`. The existing cache module and renderer remain in place. New verification modules are `tests/test_shot_targets.py`, `tests/test_v7_book.py`, and `tests/benchmark_source_proxy.py`. Existing browser and preview tests and the timeline benchmark were extended.

There is no database migration. Both portable formats retain schema version 1. Optional fields are `shot_plan` in travel JSON, book generation defaults under `settings`, and placement identity, rotation, and film clip provenance under `photos`. Legacy files default to Auto, Fill Frame, 0° additional rotation, and unlocked book generation. Loading a document does not regenerate it.

Locked still selection makes up to four bounded seeks within each current clip window. It prefers brighter, sharper frames and caches the selected timestamp and thumbnail. Formats or ranges that cannot produce a decodable still are reported. Valid saved film references are used even if their library folder is deselected. Unknown capture dates keep their existing unknown status. Timeline output and final MP4 share the existing V6.6 color conversion.

### V7 benchmark measurements

The source benchmark used the 85.395-second HLG/HEVC `IMG_9124.MOV`. Its display orientation is portrait. The generated MP4s both retained the full source duration, with container rounding.

| Source proxy | Resolution | Cold | Warm |
| --- | ---: | ---: | ---: |
| Normal | 406×720 | 164.873 s | 0.061 s |
| Low Resolution | 90×160 | 132.239 s | 0.039 s |

| 21-shot timeline preview | Cold | Warm | Rotate one shot |
| --- | ---: | ---: | ---: |
| Normal (640×360) | 56.445 s | 0.155 s | 2.794 s |
| Low Quality (160×90) | 51.840 s | 0.249 s | 4.456 s |

Each cold build rendered 21 shots, each warm build reused the finished preview, and each rotated edit reused 20 shots and rendered one. These are local wall-clock times from separate runs on a shared workstation. A smaller source proxy still decodes the whole source and performs HDR conversion, so cold builds can remain slow.

Run the source benchmark with `python -m tests.benchmark_source_proxy TravelMedia/Memory20251118/IMG_9124.MOV`. For the timeline benchmark below, add `--low-quality` to select the V7 profile.

### V7 verification and launch

- `python -m unittest discover -s tests -v` passed 27 tests. Focused reruns exercised the final shot-count and book relink changes. The suite includes the existing mixed HDR/SDR renderer and independent 1080p export tests.
- `npm --prefix frontend run build` passed. The extended Chromium scenario passed with `TRAVELAPP_VERIFY_V7=1` using the existing Playwright test and a disposable V5-shaped project. It exercised exact shot count, source quality and seek restoration, film replacement and slip, both timeline qualities, book defaults, mandatory still inclusion, placement rotation, still-frame replacement, reopen, and MP4/PPTX/PDF export.
- The book tests inspected editable picture objects and selected still colors in PPTX and checked A5 dimensions and page counts in PDF. The PDF cover and a rotated video-still page were rendered with Poppler and visually checked. The relink test preserved both source identity and the selected frame time. Exact test fixtures may contain fewer distinct shots than a requested large number. The planner reports a feasible count instead of repeating them automatically.
- Launch with `python run.py`, or use `python run.py --browser`. The browser scenario runs with `python -m tests.v6_ui_server` in one terminal and `node tests/v6-ui.cjs` in another. Set `TRAVELAPP_VERIFY_V7=1` and use the README's Playwright and Chromium environment options.

## V6.7 incremental playback preview

Playback previews keep 640px H.264 shot files and optional Diary ambience WAV files in `cache/preview-shots/`. The existing complete preview remains in `cache/previews/`. Keys include source path and file identity, size and timestamps, source range, exact output frame allocation, title, framing, rotation, effective fade, preview dimensions and FPS, and rendering and color versions. The active project, clip ID, and UI-only edit state are independent of shot identity. A renderer change that affects preview output requires a preview or color version bump.

The V6 soft transition fades into one shot from a fixed color. It has no dependency on the neighboring shot. Reordering preserves cache entries when frame counts stay the same. Reordering at a fractional frame boundary can move one output frame between shots and invalidate those shots. Composition uses durations derived from rounded cumulative frame boundaries, and the existing soundtrack trim and optional ambience are muxed afterward. Visual edits can reuse cached ambience.

A cache-wide lock serializes preview builds and prevents duplicate rendering across app instances. Completed artifacts are published atomically and checked for integrity with SHA-256 before reuse. Video format, color tags, frame counts, and audio duration/format are checked at publication as applicable. Cancellation leaves previously completed shots reusable and removes temporary render files. Least-recently-used limits are 1 GiB for shots and ambience and 512 MiB for complete previews. The current preview and files held open by a player can temporarily put the cache above its limit.

### Measured build times

A 21-shot, 10.5-second timeline used the saved V5 validation project and its original travel clips. Timings are wall-clock measurements on this Windows workspace and include the existing preview job’s build work.

| Build | Time | Reused shots | Rendered shots |
| --- | ---: | ---: | ---: |
| Cold cache | 108.815 s | 0 | 21 |
| Same edit | 0.249 s | Complete preview cache hit | 0 |
| Rotate shot 8 | 8.083 s | 20 | 1 |

Reproduce the benchmark with `python -m tests.benchmark_preview output/validation/Scenario_A_Combined_517a6c8e/Scenario_A_Combined.travel.json --shots 21`. It uses an isolated cache and saves no edits to the original project.

The new regression tests cover cache reuse and selective invalidation, frame rounding, cancellation, overlapping builds, corrupt files, cache eviction, decoded video and audio equivalence with Diary ambience, and independent 1080p export. The existing V6.6 mixed HDR/SDR test exercises the same preview renderer. The Media Library source proxy path is unchanged.

Verification used `python -m unittest discover -s tests -v` (22 passed) and `npm --prefix frontend run build` (passed).

## File-level implementation plan

- Extend `frontend/src/library.tsx` and the existing project-scoped media API with a reusable preview and adjacent-media navigation.
- Extend the soundtrack input, the pywebview picker, and the existing music route. Store browser-selected audio in app-managed assets.
- Extend the same film editor with a replacement dialog, per-clip rotation, and a shared source-window editor.
- Capture baseline evidence through the existing preview and export renderer, then introduce shared source color normalization before framing and transitions.
- Extend Python and browser regression coverage. Keep V5 project formats and the photobook workflow intact.

## V6.5 baseline evidence

`backend/film.py::render_film` serves both `Studio.task("preview")` and `Studio.task("export")`. Preview used 640 px / ultrafast / CRF 24 and export used 1920 × 1080 / veryfast / CRF 19. Both applied source orientation, scale/framing, FPS and range trimming, `format=yuv420p`, and optional intentional soft fade. Both then stream-copied the concatenated H.264 video while muxing the trimmed soundtrack. The graph never linearized or tone-mapped HDR. V5's still editor preview used an independently decoded thumbnail. V6.1 source playback can also use the browser decoder.

The read-only source inventory contained 186 HEVC clips tagged BT.2020 HLG, 42 SDR HEVC clips, and two SDR H.264 clips. The baseline paired full-range BT.709 SDR `PPNH6607.MP4` with limited-range 10-bit BT.2020 HLG `IMG_0216.MOV`. The latter exposed Dolby Vision RPU and decoded Dolby Vision side data. A separate ffprobe run reported Dolby Vision profile 8 with HLG compatibility ID 4. Both rendered outputs inherited the first shot's full-range BT.709 tags while leaving the HLG shot unconverted. This is a pixel interpretation and stream metadata defect. The matched HLG frames from the two generated outputs differed by only 1.44 RGB code values on average, so this reproduction does not establish a separate preview-versus-export-only defect. Browser interpretation of an HDR original and the user's exact player/project were outside this comparison.

`output/v6-color-baseline/diagnostics.json` records actual commands, probed values, and matched measurements. Compare with the corrected export using `python -m tests.diagnose_v6 corrected`. Verify full-range SDR against its source, confirm HLG and PQ each receive the appropriate transform, and exercise mixed, photo, rotation, and slip rendering through the existing timeline engine.

## Implemented milestones

| Version | Work delivered | Verification |
| --- | --- | --- |
| V6.1 | Expandable source previews in the existing Media Library. Selection, metadata, highlighting, and keyboard navigation follow the visible filtered gallery. Large photos and browser-compatible videos are cached on demand. Proxy jobs use the existing queue and can be cancelled when the view closes or changes source. | Project scope, larger photo dimensions, cache reuse, native video playback, and MOV/HEVC proxy playback. Browser also tested timestamp correction, pinning, exclusion, and Escape. |
| V6.2 | Editable path and Browse controls. The native picker starts in the app-relative Music folder. Browser-selected files are copied into app-managed music assets. | Unicode soundtrack path, browser file selection, cancellation, invalid path handling, waveform loading, trim, and JSON persistence. The native picker directory and filter options were checked in Python. |
| V6.3 | Visual replacement dialog with chronological focus, search, type and same-day filters, thumbnails, and source playback. Confirmation updates only the selected timeline slot. | Browser tested chronological focus, image and video candidates, cancellation, replacement, and unchanged adjacent shots. |
| V6.3.2 | Optional per-clip orthogonal rotation relative to the source display orientation. The selected-frame view and film renderer use it. | Tested all four states, EXIF, QuickTime orientation, reset, and JSON reopen. |
| V6.4 | One source-window editor for existing clips and replacement candidates. Dragging and fine controls move the range at fixed musical timing. | Tested in/out selection, preview of a selected range, drag, fine adjustment, undo/redo, JSON reopen, and the actual slipped frames in exported MP4. |
| V6.5 | Baseline comparison of the existing render paths. | Captured commands, stream metadata, and matching source, preview, and export frames. |
| V6.6 | A shared per-source normalization pipeline in source proxies, editor thumbnails, playback preview, and final export. | Tested SDR H.264 full range, SDR HEVC, untagged video, HLG, PQ, JPEG, PNG, and mixed soft transitions. |

## V6.6 correction and results

- BT.709 SDR remains on the SDR branch. Full-range SDR is converted to limited range. Tagged non-709 sources are converted using their published color fields.
- Signaled HLG and PQ are linearized with CPU zscale and tone-mapped with FFmpeg's Mobius curve before framing, rotation, and fades. When mastering peak is absent, HLG uses its 1,000-nit reference and PQ has headroom for up to 10,000 nits. Unknown transfer uses the conservative SDR branch without tone mapping.
- Photos are EXIF-oriented and converted from an embedded ICC profile to sRGB when available before video color conversion. The completed video is H.264, yuv420p, limited-range BT.709 with AAC. The renderer keeps project resolution, frame rate, duration, source cut positions, and music timing.
- Stand-alone ffprobe confirmed both corrected MP4s were H.264 with limited-range BT.709 tags and a 2.400-second duration. It identified the SDR input as full range and the HLG input as limited range with BT.2020 primaries and matrix.
- The corrected actual SDR frame differed from its source by 1.26 RGB code values on average. Corrected HLG preview and export differed by 1.66 values. The corrected SDR and HLG sample frames were visually inspected. The HLG source-to-SDR difference is expected and was measured separately from preview-to-export agreement.
- A saved V5 film and photobook reopened in an isolated workspace, rendered a playback preview, and exported MP4, PPTX, PDF, and both JSON edits. File sizes and modification times matched before and after validation for the actual sources referenced in that project.

[Baseline evidence](output/v6-color-baseline/diagnostics.json) · [Corrected evidence](output/v6-color-corrected/diagnostics.json) · [ffprobe output](output/v6-color-corrected/ffprobe.json) · [V5 compatibility exports](output/v6-v5-compatibility/Scenario_A_Combined_3ed63ac1)

## Files and compatibility

Existing app sources changed in `backend/api.py`, `backend/film.py`, `backend/media.py`, `backend/sampling.py`, `backend/studio.py`, `frontend/src/film.tsx`, `frontend/src/library.tsx`, `frontend/src/main.tsx`, `frontend/src/model.ts`, `frontend/src/style.css`, and `run.py`. The existing browser smoke test, README, ignore rules, and travel JSON reference schema were updated.

New app sources are `backend/colors.py`, `backend/previews.py`, `frontend/src/media-preview.tsx`, `frontend/src/replace-media.tsx`, and `frontend/src/source-window.tsx`. New verification sources are `tests/diagnose_v6.py`, `tests/test_color_v6.py`, `tests/test_previews_v6.py`, `tests/v6-ui.cjs`, and `tests/v6_ui_server.py`.

There is no SQLite schema migration or new required package. The version 1 travel JSON schema adds optional `rotation_degrees` and a browser-imported soundtrack display name. A missing rotation means 0°. Slip editing uses the existing `source_in_ms` and `source_out_ms` fields. The book JSON format is unchanged.

## Build and test

| Command | Result |
| --- | --- |
| `npm --prefix frontend run build` | Production build passed. |
| `python -m unittest discover -s tests -v` | All 18 tests passed with the configured test runtime, including V5 film, photo, PDF, PPTX, and project regressions. |
| `python -m unittest tests.test_color_v6 -v` with stand-alone ffprobe on PATH | All four rendering tests passed again through the ffprobe metadata path. |
| `python -m tests.diagnose_v6 baseline` | Baseline run captured before color changes. To reproduce it, run the helper against the V5 renderer. |
| `python -m tests.diagnose_v6 corrected` | Corrected actual-media preview and export completed. |
| `python -m tests.v6_ui_server --port 8770` with `node tests/v6-ui.cjs` | The Chromium workflow passed against a disposable V5-shaped project. Use `TRAVELAPP_URL` if choosing a different port. |

Launch with `python run.py`, or add `--browser`. See the [README](README.md) for environment setup and Playwright options.

## Known limits

The tested iPhone Dolby Vision source has an HLG-compatible base layer. HDR conversion uses compatible base-layer metadata and omits dynamic Dolby Vision processing. Unsupported Dolby-only profiles can be rejected when their profile or codec tag is available. The exact previously reported project and player combination was unavailable. The measured defect is shared by the V5 generated preview and export when they mix unconverted HDR with SDR.

The native picker test checks its configuration. The stand-alone ffprobe binary used for this report lives under the verification cache and remains optional for normal app operation. Interactive file selection and cancellation were exercised in Chromium. The timeline's existing soft fade behavior is preserved.
