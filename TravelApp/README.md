# TravelApp

TravelApp is a local desktop studio for organizing travel media, editing a music-driven film, and making an editable, printable photobook. It runs on CPU and stores your files and edits on your computer.

## Install and launch

Install Python 3.11 or newer and Node.js 22 or newer. On Windows, pywebview uses the Microsoft Edge WebView2 Runtime. Run these commands from the TravelApp directory in PowerShell.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

Launch with `.\.venv\Scripts\python.exe run.py` after setup. On other platforms, use the virtual environment’s Python. Add `--browser` to run in a standard browser on loopback, without the native file picker.

The dependencies provide PyAV and an FFmpeg binary on common platforms. An installed `ffprobe` takes precedence for metadata. Set `ffmpeg`, `ffprobe`, or `exiftool` in a local `config.json` to use specific binaries. Copy [config.example.json](config.example.json) to get started. ExifTool adds metadata when available. PDF export uses ReportLab directly and does not require an office suite. Dependency installation may require internet access. Media processing runs offline.

To customize the sidebar logo, place a PNG, JPG, or WebP in `data/MyIcons/` and set `"LogoIcon": "data/MyIcons/travel-logo.png"` in the root `config.json`. Restart TravelApp to load the change. An empty or unusable setting displays the compass.

## Projects and media

1. In **Projects**, enter a trip name and create the project. Use **Open saved JSON** to import a portable film or book. Use **Duplicate** for an independent copy or **Save project as** to name the copy.
2. In **Media library**, select one or more folders. A selected parent includes its descendants. **Add local folder** extends the list beyond `TravelMedia`. **Selected scope** shows exactly which source folders will be scanned.
3. Choose **Scan folders**. Browse by date, hour, source folder, or GPS area. A media card opens its capture timestamp, available metadata timestamps, and sampling preferences. **Pin**, **Exclude**, and **Restore to sampling** apply to the current project.
4. For a capture correction, enter an ISO date and time such as `2026-01-03T14:25:00+01:00` or a local value such as `2026-01-03T14:25:00`. A manual correction persists in the shared media index. Instagram sidecar publication times and filesystem dates are listed separately from capture times. A file with no reliable capture date stays in **Unknown capture time**.

5. Check **Use Date Range for Sampling**, enter **From** and **To**, then choose **Apply**. Film generation, resampling, and ordinary photobook sampling use these inclusive capture dates, including timestamp corrections. Unknown dates are skipped while the range is active. The gallery and existing edits stay visible. Mandatory stills from **Lock Video Media** remain included, with a warning when they are outside the range. Use **Clear Date Range** to restore unrestricted date sampling.

Photos and videos can share folders. Video inputs include MP4, MOV, and WebM. Choose **Scan folders** to discover WebM videos already in your selected folders. Extensions match case-insensitively, and media decoding verifies the file type. For known offset times, sort order uses UTC while the display preserves the original timestamp. Offset-free values keep their recorded local clock. Source folders are read-only. The app rejects a source scope that overlaps its generated storage, and the export destination must be outside all registered source folders.

## Music and film

To swap the soundtrack after editing, load a song and click **Change Audio**. A new song initially uses the film's current length, or as much music as is available. Choose a different trim to adjust clip durations proportionally. With beat snapping on, existing cuts move to a nearby beat within 175 ms when there is room. Source windows, clip order, speed, and locks are preserved. Use **Undo** to restore the previous soundtrack and cuts.

**Photo Zoom** uses a centered, eased 4% zoom at the selected frame rate. Normal preview, Low Quality preview, and final MP4 use the same motion.

**Playback speed** is available for each selected video clip from 0.5× through 4× in 0.5× steps and from 5× through 10× in 1× steps. Previously saved 0.25× steps still play at their saved speed. Changing speed keeps the timeline slot and adjusts Source Out within the available footage. Source-window playback, timeline previews, and final MP4 use the saved speed. The soundtrack timing stays fixed. Diary ambience follows the clip speed and retains its pitch. If footage runs short, the rendered clip holds its final frame.

1. In **Film editor**, enter a music path and choose **Load music**, or use **Browse…**. Use the player or click and drag on the waveform to seek. Drag the trim handles or enter start and end seconds with millisecond precision. The resulting film duration is the difference between those two values.
2. Choose **Cinematic**, **Dynamic**, or **Diary**, then **Auto generate**. Diary can mix source ambience under the music. The film preserves capture order and distributes shots across events. Cuts are adjusted toward useful onsets within each style’s pacing range.
3. Select or drag timeline shots. Use **Replace**, **Insert after**, or **Delete clip** to change sources. Edit the source range, clip duration, title, framing, or transition. The **Music**, **Visual**, and **Titles** tracks share one time scale and playhead. Drag a divider between two clips in the **Visual** track or use **Clip duration (s)** to share time between adjacent shots. With **Snap boundaries to nearby beats** checked, a cut within 175 ms of a beat snaps to it. Deleting a shot extends the next shot, or the previous shot when deleting the last. TravelApp extends a neighboring video’s source window first, uses the other adjacent shot if needed, and reports any remaining final-frame hold. **Undo** and **Redo** apply to the current editor session.
4. Use **Pin** or **Exclude** near the selected clip’s filename to update the media source’s sampling preference across the project. **Keep this shot when resampling** protects that timeline clip independently. **Resample unlocked clips** reuses analysis and keeps the locked shots and removed-source choices. Neighboring shots affected by manual timing and reordered shots are locked automatically. Use the checkbox to unlock a shot.
5. Use **Build playback preview** for a cached 640-pixel preview. The timeline displays source thumbnails while editing. Use **Save JSON** to save immediately or **Save as** to write a portable `.travel.json` file. Edits autosave in the workspace. If media has moved, open the project and use **Relink sources** to map a previous folder to a new folder with the same relative paths.

## Film overlays

Choose **Add Text Overlay** or **Add Image Overlay** below the timeline. Each overlay starts at the playhead and has an independent interval on the same time scale as Music, Visual, and Titles. Choose **Add to track** to put text and images in free periods on the same track, or use **Add Overlay Track** to create another track. Drag a colored segment left or right or drop it onto another overlay track. Each move preserves the segment length. Segments on the same track cannot overlap, and overlapping segments on different tracks render together, with higher tracks in front. Drag either edge or edit Start, End, and Duration to trim a segment. Beat snapping uses the existing checkbox.

Use **Full clip caption** beside **Title or caption** to display a clip’s caption until the clip ends in previews and exports. The default caption appears for up to 3.5 seconds.

Select a text overlay to edit its text, font size, color, background, and bold in one toolbar. Use **Expand text** (↵) for multiple lines, the colored **A** for text color and opacity, and the arrow beside **BG** for background color, opacity, padding, and corner radius. **BG** toggles the box and keeps its style. Open **More** for precise timing, position, typography, layer order, visibility, and **Copy**.

Choose **More → Edit on canvas** for text, or **Edit on canvas** for an image, to drag its position or resize its bounds. Coordinates are percentages of the complete frame, measured from the upper-left corner. Choose **Show playback** to return to the last encoded preview. Edits mark that preview **前一版**, and **Build playback preview** includes the new overlays. The overlay editor shows a source still at the playhead. Transitions and video motion are visible in the built playback.

Text supports multiple lines, alignment, font style, arbitrary HEX colors, and an optional padded rounded background with independent opacity. Font size, padding, and radius use a 1080-pixel reference height. Windows uses Arial or Times New Roman for Latin text and Microsoft JhengHei for Traditional Chinese. Noto Sans CJK and PingFang are discovered where available. Set `overlay_cjk_font` in `config.json` to a local Traditional Chinese font if needed. The app uses one font per text overlay, so a mixed Chinese/English block uses the Chinese-capable font for both scripts.

PNG, JPEG, and WebP images are copied to `data/travel-overlay-assets/` under their content hashes. The image fits inside its bounds without stretching and supports opacity and quarter-turn rotation. **Save as** and final export place an asset folder named `travel-overlay-assets` next to the travel JSON. Keep that folder with the JSON when transferring it. The existing relink workflow still handles the underlying film sources. If an overlay image is missing, select it and choose **Replace image**. Export reports unavailable assets.

Use **Undo/Redo** for overlay edits, including one undo entry per drag. Clip replacements, source slip, reordering, and speed changes leave overlay timing in place. If **Change Audio** changes the total length, overlay times scale proportionally with the film. An overlay can span any number of cuts.

## V6 editing and color

- **Media library.** Select a thumbnail to open its metadata and expandable preview. Use Previous and Next or the arrow keys to navigate the visible gallery. Escape closes the selection. Standard SDR H.264 MP4 can play directly. Other videos get a color-normalized browser proxy on demand, stored in the app cache.
- **Soundtrack.** Desktop Browse opens the native picker at `TravelMedia/Music` when available. Browser Browse imports a copy into `data/music-assets`, and manual entry accepts absolute paths or paths relative to the app directory. Loaded soundtracks and generated film trims use the existing project save.
- **Replace.** Open Replace on a selected shot to browse its chronological neighborhood. Filter by filename, type, or same day when available. For a video, choose and play the source window before confirming. Replacement preserves the timeline slot.
- **Rotation and slip.** Rotate the selected clip in 90° steps. For videos, open **Slip edit source window** to drag the highlighted span or move it by 0.1s or 1s. The timeline slot and neighboring cuts stay fixed. Short sources hold their last frame. Save, undo, and redo use the current editor controls.
- **Color.** TravelApp prepares each source before composition. BT.709 SDR keeps its appearance with explicit range handling. Signaled HLG and PQ use CPU tone mapping to limited-range BT.709. Photos use embedded ICC profiles when available. Videos with unspecified transfer use an SDR interpretation. Dolby Vision dynamic metadata is unused, and identified unsupported Dolby Vision profiles fail with a message. HDR needs an FFmpeg build with `zscale` and `tonemap`.

See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for the baseline comparison, corrected results, and verification commands.

## Incremental playback previews

**Build playback preview** keeps completed 640px shot renders outside the source folders. A single-shot edit normally rerenders that shot and reuses the rest. Reordering reuses shots whose frame counts stay the same, and changing only the music trim remuxes the soundtrack. The existing soft transition is a fade within one shot. The preview status shows how many shots were reused or rendered. Preview artifacts are evicted by least recent use as the dedicated caches fill up.

You can keep watching a built film preview while editing. The **前一版** badge shows that the player is still showing the previous edit. **Build playback preview** replaces it when the new render finishes.

Final MP4 export still renders from the original sources at the project’s export settings. See [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) for the measured preview build times.

## V7 film and photobook controls

- **Shot count.** Auto uses the legacy planner. Exact uses your requested count when the trim, eligible sources, and locked shots permit it. Approximate considers nearby counts within 12% of the preset, with beat proximity and style-specific useful pacing. When the trim or source pool limits the choice, it uses the closest feasible part of that range or the feasible boundary. Both targeted modes keep chronology and report or constrain source scarcity.
- **Preview quality.** In Media Library, use **Low Quality** beside the gallery filters to set the default for new videos and switch the current video. TravelApp remembers this choice across launches. **Low Resolution Mode** on the player overrides the current video only. For an entire edit, **Low Quality** starts checked beside **Build playback preview**. Uncheck it to build a normal-quality preview. Both options target approximately 160×90 for 16:9, and the two timeline qualities have separate shot caches. Source proxies still prepare the full video on a cold cache so any position can be sought.
- **Book settings.** **Default Photo Fitting** applies when generating new placements. Individual placements can override it. **Lock Video Media** includes a still from each usable video clip in the current saved timeline, including separate ranges from the same file. Ordinary photos fill remaining space, and extra pages are added when needed. Changing either setting leaves existing placements as they are until you choose to regenerate.
- **Book editing.** Rotate an individual placement or open **Replace** to browse photo thumbnails and video stills. The video still timestamp is editable before confirmation. Replacement preserves placement fitting and rotation. PPTX and PDF use the chosen frame at the existing A4 or A5 page size.

## Photobook

Open **Photobook**, set the book title, approximate page count, density, chapter grouping, theme, and A4 or A5 page format, then choose **Generate photobook**. The book uses its own sampling policy and works without music. When photographs are scarce, it can use a frame from a travel video. It uses capture dates, source folder labels, and optional GPS where available.

Select a page to edit its title, caption, template, colors, or photo crop. Use the page strip to reorder pages, or use **Move up** and **Move down**. **Save JSON** saves immediately and **Save as** writes a portable `.book.json`. PPTX exports contain editable photo objects, captions, titles, and backgrounds. PDF uses the same physical page geometry and source images. External PowerPoint edits are independent of the TravelApp edit.

## Export

Choose **Video + Travel Book**, **Video only**, **Travel Book only**, **PDF only**, or **PowerPoint only**. Each export uses the saved edits and writes into a uniquely named subfolder of the chosen destination. The default is `output/`. A successful film export uses H.264 and AAC at 1920 × 1080 by default. Film duration is quantized to the configured output frame rate. Open the export folder from the history.

Long scans, analysis, preview renders, and exports use a bounded background queue. Progress, errors, cancellation, and interrupted-job retry information appear in the workspace. Completed outputs are recorded individually, including if a later stage fails. Cancelling analysis retains completed cache records.

## Fast Mode, Smart Mode, and caching

Fast Mode uses local image sharpness, exposure, contrast, perceptual hashes, temporal groups, and sparse video scene/motion measurements. Pillow and NumPy provide the image and music analysis so the base installation can stay small. FFmpeg supplies sparse video frames and encodes the final film. The initial scan reads container and camera metadata without decoding video footage. SQLite stores media records, project membership, manual corrections, analysis references, job state, and export history. The editable definitions live in separate JSON files. Draft 2020-12 reference schemas are under [schemas](schemas).

Rescans reuse metadata when the canonical path, file size, modification time, and metadata version match. Analysis also checks a module version. Different projects share valid analysis. **Reanalyze** rebuilds analysis for the current scope in the chosen mode. **Resample** changes the current selection with a new seed and reuses the measurements. **Export** renders the saved edit directly.

Smart Mode is optional. Install `onnxruntime` into the same Python environment and set `smart_model` in `config.json` to the path of a compatible local model. TravelApp does not fetch models. The model expects a single float32 NCHW RGB input normalized with ImageNet mean and standard deviation, a dynamic batch dimension or a fixed batch of one, and a per-image output of 2–8192 features. The first output is the default embedding and classification output. For multi-output models configure `smart_embedding_output` and `smart_classification_output`. Supply ordered `smart_labels` or point `smart_labels_file` to a UTF-8 text file with one label per line. Set `smart_batch_size` from 1–16 for a dynamic batch. The CPU runtime caches model output by model digest, output selection, labels, source signature, and algorithm version. Similarity can diversify sampling and suggest an existing event for unknown videos. Suggestions never change the verified capture timestamp. A missing or incompatible model falls back to Fast Mode.

To opt in with a known model, download MobileNetV2 and the matching ImageNet class list to `data/models`. Set `smart_model` to `data/models/mobilenetv2-12.onnx` and `smart_labels_file` to `data/models/synset.txt`. These are separate setup downloads. The app reads both files locally. [ONNX Model Zoo MobileNetV2](https://huggingface.co/onnxmodelzoo/mobilenetv2-12) · [ImageNet class list](https://github.com/onnx/models/blob/main/validated/vision/classification/synset.txt)

## Film Sampling Focus

**Auto** retains the original sampler. In **Film editor → Sampling Focus**, select one or more of **Landscape**, **Human**, **Animal**, **City**, **Architecture**, and **Food**. If you are in Fast Mode, use **Switch to Smart Mode** before generating or resampling. Changing the controls saves preferences without starting a job. Portable travel JSON includes the settings when you save or export.

**Focus Strength** defaults to 70. A value of 0 bypasses subject scoring and classification. At 100, a quality-qualified match can add up to 0.30 to its existing candidate score. Matching several selected subjects uses the strongest eligible score, with a small coverage adjustment that favors still-underrepresented subjects. Other eligible shots can fill the timeline when matching footage is scarce. Date range, Pin/Exclude, music timing, and chronological ordering still apply. Custom resampling keeps the existing slot durations and locked clips. Use **Auto generate** to change the trim or request a different exact number of slots. Photobook continues to use its existing sampler.

Custom Focus uses the optional quantized CLIP ViT-B/32 model and its tokenizer. The existing MobileNetV2 configuration still supplies Smart Auto labels and embeddings. Install the optional runtime and save the two model files to the paths below. The app reads them from disk and runs on the CPU.

```powershell
.\.venv\Scripts\python.exe -m pip install "onnxruntime>=1.20,<2" "tokenizers>=0.20,<1"
New-Item -ItemType Directory -Force data/models
curl.exe --fail --location --output data/models/focus-clip.onnx https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/model_quantized.onnx
curl.exe --fail --location --output data/models/focus-tokenizer.json https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/tokenizer.json
```

Use `focus_model` and `focus_tokenizer` in `config.json` to override these paths. See the [quantized ONNX model files](https://huggingface.co/Xenova/clip-vit-base-patch32/tree/main) and [OpenAI CLIP](https://github.com/openai/CLIP).

Each category has two text prompts describing the subject and a contrasting scene prompt. The classifier measures each category independently with cosine-similarity margins. These are relevance scores, and several can be high for the same photo. Videos reuse existing highlight timestamps and add up to three targeted samples across the source. A selected video match anchors the actual clip window to the classified frame. Short subjects between samples can be missed. Results also depend on framing, image quality, and how the model interprets overlapping subjects.

SQLite caches the six scores per sampled timestamp using the source fingerprint, model and tokenizer digests, prompt definitions, analysis version, and sample schedule. Changing labels or strength can reuse those same scores. Classification stays independent of the per-shot render cache. If Custom Focus fails, the job reports the error and preserves the saved film. Select **Auto** to continue with the original sampler.

## Architecture and validation

- `backend/media.py` and `backend/core.py` manage source discovery, timestamps, project scope, storage, and migrations.
- `backend/sampling.py`, `backend/film.py`, `backend/smart.py`, and `backend/book.py` analyze media and create or render edits.
- `backend/studio.py` coordinates portable JSON, relinking, and exports. FastAPI and the background worker expose local operations to the React frontend. `run.py` starts the desktop host.
- Run `.\.venv\Scripts\python.exe -m pip install pypdf onnx` to install test-only readers and the optional Smart Mode test model builder. Install `onnxruntime` as above to enable the CPU test.
- Run the automated suite with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v` and the timeline allocation tests with `node tests/v8-timeline.cjs`.
- Run `.\.venv\Scripts\python.exe -m unittest tests.test_v9 -v` for the deterministic V9 tests. For the V9 Chromium workflow, start `.\.venv\Scripts\python.exe -m tests.v6_ui_server --port 8780 --v8`, then run `node tests/v9-ui.cjs` in another terminal. This browser test uses the local CLIP model.
- For the V8 Chromium workflow, start `.\.venv\Scripts\python.exe -m tests.v6_ui_server --port 8774 --v8`, then run `node tests/v8-ui.cjs` in another terminal.
- Run `.\.venv\Scripts\python.exe -m tests.e2e_actual` with the supplied travel collection. This writes validation exports and a generated test soundtrack under `output/validation/`. It uses a disposable index and checks that source file paths, sizes, and modification times remain unchanged.
- Run `node tests/ui-smoke.cjs` against a local server on port 8765 after installing Playwright and Chromium. Override `TRAVELAPP_URL`, `TRAVELAPP_PLAYWRIGHT`, or `TRAVELAPP_CHROME` for local runtime paths. The smoke test uses the supplied Norway subfolder. To check the native window against the same server, run `.\.venv\Scripts\python.exe -m tests.native_smoke`.

See [VALIDATION.md](VALIDATION.md) for recorded results and remaining verification.

## Known limitations

Sparse video analysis can miss a brief highlight between sampled frames. Scenes and motion are heuristics in Fast Mode. Smart Mode quality depends on the model and label set that you install. Cover or spread counts can differ from the requested estimate when protecting event groupings or working with a small selection. Preview uses reduced resolution and on-demand rendering. The desktop editor does not import edits made externally to PPTX. Default PDF fonts suit Latin-script text. For other scripts, configure suitable regular and bold TrueType font files for PDF export.

Future improvements include per-shot preview caching, adaptive scene sampling for long clips, and a travel-specific ONNX model comparison.

## Version History

- V1 — Media Scanning, Capture Timeline
- V2 — Quality Sampling, Duplicate Detection
- V3 — Music-First Films, Timeline Editing, MP4 Export
- V4 — Local AI, Semantic Matching
- V5 — Editable Photobooks, PowerPoint Export, PDF Export
- V6 — Source Previews, Soundtrack Picker, Visual Replacement, Clip Rotation, Source Slip, HDR Color, Incremental Previews
- V7 — Shot Counts, Low Quality, Photo Fitting, Book Rotation, Book Replacement, Video Stills
- V8 — Smooth Zoom, Date Sampling, Film Preferences, Sidebar Logo, Source Extension
- V9 — Sampling Focus, Temporal Classification, Locked Resampling
- V10 — WebM Support, Speed Adjustment, Version History
- V11 — Visual Trimming, Beat Snapping
- V11.1 — Continuous Preview, Previous Version
- V11.3 — Soundtrack Swap, Beat Realignment
- V12 — Overlay Tracks, Styled Text, Image Layers, Visual Placement
- V12.8 — Overlay Segment Dragging, Full Clip Captions
- V12.9 — Compact Overlay Toolbar, Style Popovers

[Detailed version history](version%20history.txt)
