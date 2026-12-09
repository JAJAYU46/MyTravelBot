import json
import math
import re
from pathlib import Path
from threading import RLock
from uuid import NAMESPACE_URL, uuid4, uuid5

from .book import export_book, generate_book, select_locked_still, validate_book
from .core import atomic_json, canon, inside, sampling_date_range, sampling_focus
from .film import (build_playback_preview, change_audio, film_preferences, focus_warnings, generate_film,
                   render_film, resample_focused_film, shot_plan, trim_range, validate_film)
from .media import inspect, media_rows, scan, timestamp
from .overlays import ASSET_FOLDER, retimed_overlays, transfer_assets
from .sampling import analyze_library, focus_candidates
from .previews import indexed_source, source_preview
from .smart import classify_focus, enhance


def validate_edit(body):
    if not isinstance(body, dict) or type(body.get("schema_version")) is not int or body["schema_version"] != 1:
        raise ValueError("Unsupported edit schema version.")
    if not isinstance(body.get("folders"), list) or any(not isinstance(path, str) for path in body["folders"]):
        raise ValueError("An editable project requires a list of source folders.")
    if "sampling_date_range" in body:
        sampling_date_range(body["sampling_date_range"])
    if body.get("kind") == "travel":
        return validate_film(body)
    if body.get("kind") == "book":
        return validate_book(body)
    raise ValueError("Open a TravelApp .travel.json or .book.json file.")


def references(edit):
    return edit["clips"] if edit["kind"] == "travel" else [photo for page in edit["pages"] for photo in page["photos"]]


class Studio:
    def __init__(self, store):
        self.store = store
        self.lock = RLock()

    def load(self, project, kind):
        self.store.project(project)
        path = self.store.edit_path(project, kind)
        if path.is_file():
            return validate_edit(json.loads(path.read_text(encoding="utf-8")))

    def save(self, project, edit, destination=None, *, sync_soundtrack=False):
        with self.lock:
            state = self.store.project(project)
            edit["project_id"], edit["folders"] = project, state["folders"]
            self.copy_sampling_settings(edit, state)
            validate_edit(edit)
            internal = self.store.edit_path(project, edit["kind"])
            external = self.store.protect(destination) if destination else None
            if external and not external.name.lower().endswith(f".{edit['kind']}.json"):
                raise ValueError(f"Use the .{edit['kind']}.json extension.")
            if external and external.exists():
                raise ValueError("A file already exists at this destination. Use a new name for Save As.")
            if edit["kind"] == "travel" and external:
                transfer_assets(edit, self.store.data / ASSET_FOLDER, external.parent / ASSET_FOLDER, protect=self.store.protect)
            if edit["kind"] == "travel":
                settings = {"music_path": edit["music"]["path"]}
                if "shot_plan" in edit:
                    settings["shot_plan"] = edit["shot_plan"]
                if sync_soundtrack:
                    settings["soundtrack_draft"] = edit["music"]
                self.store.project(project, settings=settings)
            atomic_json(internal, edit)
            if external:
                atomic_json(external, edit, exclusive=True)
            return edit

    @staticmethod
    def copy_sampling_settings(edit, state):
        keys = ("sampling_date_range", "sampling_focus") if edit["kind"] == "travel" else ("sampling_date_range",)
        for key in keys:
            if key in state["settings"]:
                edit[key] = state["settings"][key]
            else:
                edit.pop(key, None)
        return edit

    def import_edit(self, path, project=None):
        path = Path(path)
        with path.open(encoding="utf-8-sig") as file:
            edit = validate_edit(json.load(file))
        if edit["kind"] == "travel":
            transfer_assets(edit, path.parent / ASSET_FOLDER, self.store.data / ASSET_FOLDER, recovering=True)
        paths = [str(Path(ref["path"]).expanduser().resolve().parent) for ref in references(edit)]
        folders = self.store.source_folders([*edit["folders"], *paths])
        keys = ("sampling_date_range", "sampling_focus") if edit["kind"] == "travel" else ("sampling_date_range",)
        settings = {key: edit[key] for key in keys if key in edit} or None
        if project:
            state = self.store.project(project)
            folders = self.store.source_folders([*state["folders"], *folders])
            project = self.store.project(project, folders=folders, settings=settings)
        else:
            project = self.store.project(name=path.name.rsplit(".", 2)[0], folders=folders, settings=settings)
        return project, self.save(project["id"], edit)

    def relink(self, project, old_root, new_root):
        store = self.store
        new_root = Path(new_root).expanduser().resolve(strict=True)
        if not new_root.is_dir():
            raise ValueError("Pick a replacement folder.")
        old_root = Path(old_root).expanduser().resolve()
        state = store.project(project)
        edits = [edit for kind in ("travel", "book") if (edit := self.load(project, kind))]
        replacement = {str(old_root): str(new_root)}
        for edit in edits:
            for ref in references(edit) + ([edit["music"]] if edit["kind"] == "travel" else []):
                old = Path(ref["path"])
                if inside(old, old_root):
                    new = new_root / old.expanduser().resolve().relative_to(old_root)
                    if inside(new, new_root) and new.is_file():
                        replacement[ref["path"]] = str(new)
        if len(replacement) == 1:
            raise ValueError("No source paths matched. Keep the same relative file names in the replacement folder.")
        store.project(project, folders=[folder for folder in state["folders"] if not inside(folder, old_root)] + [str(new_root)])
        for edit in edits:
            for ref in references(edit) + ([edit["music"]] if edit["kind"] == "travel" else []):
                old = ref["path"]
                if old in replacement:
                    ref["path"] = replacement[old]
                    if "media_id" in ref:
                        ref["media_id"] = uuid5(NAMESPACE_URL, canon(ref["path"])).hex
            self.save(project, edit)
        return {"relinked": len(replacement) - 1}

    def media_reference(self, project, media_id):
        edits = [self.load(project, kind) for kind in ("travel", "book")]
        for edit in filter(None, edits):
            for ref in references(edit):
                if ref["media_id"] == media_id and Path(ref["path"]).is_file():
                    stat = Path(ref["path"]).stat()
                    return {**ref, "id": media_id, "size": stat.st_size, "mtime": stat.st_mtime_ns}
        return None

    def missing(self, project):
        paths = set()
        for kind in ("travel", "book"):
            edit = self.load(project, kind)
            if edit:
                refs = references(edit) + ([edit["music"]] if kind == "travel" else [])
                paths.update(ref["path"] for ref in refs if not Path(ref["path"]).is_file())
        return sorted(paths)

    def available(self, project):
        return [row for row in media_rows(self.store, project) if row["kind"] and not row["missing"]]

    def analyzed(self, project, options, report, available=None):
        if available is None:
            available = self.available(project)
        items, errors = analyze_library(self.store, available, options.get("force", False), report)
        warnings = [f"{Path(error['path']).name} · {error['error']}" for error in errors]
        if options.get("mode") == "smart":
            items, smart_warnings = enhance(self.store, items, options.get("force", False), report)
            warnings += smart_warnings
        return items, warnings

    def locked_video_frames(self, project, available, report):
        edit = self.load(project["id"], "travel")
        if edit is None:
            raise ValueError("No Film Timeline is available. Generate or load a film timeline first to lock video clips into the photobook.")
        indexed = {canon(item["path"]): item for item in available}
        clips = [clip for clip in edit["clips"] if clip["kind"] == "video"]
        required, warnings = [], []
        for index, clip in enumerate(clips):
            source = Path(clip["path"])
            report(index, len(clips), f"Choosing a still for film clip {index + 1} of {len(clips)}")
            try:
                # The saved timeline authorizes its own source references, including clips
                # retained after a folder was removed from the library selection.
                if not source.is_file():
                    raise ValueError("Relink this missing film source.")
                stat = source.stat()
                item = indexed.get(canon(source))
                if item is None or (item["size"], item["mtime"]) != (stat.st_size, stat.st_mtime_ns):
                    item = {**(item or {}), **inspect(source, stat), "id": clip["media_id"], "path": str(source),
                            "event": source.parent.name, "size": stat.st_size, "mtime": stat.st_mtime_ns}
                    if item.get("manual"):
                        item["capture"] = timestamp(item["manual"], "manual", "verified")
                    capture = item.get("capture")
                    item["day"] = capture["value"][:10] if capture else None
                    indexed[canon(source)] = item
                if item["kind"] != "video":
                    raise ValueError("This source no longer contains a video.")
                start, end = clip["source_in_ms"], min(clip["source_out_ms"], item["duration_ms"])
                rate = clip.get("playback_rate", 1)
                if rate != 1:
                    end = min(end, start + math.ceil(clip["duration_ms"] * rate))
                if start >= end:
                    raise ValueError("The selected source window is outside the video.")
                frame = select_locked_still(self.store, item, start, end, lambda: report(index, len(clips), None))
                required.append({**item, "id": clip["media_id"], "analysis": {"frame_ms": frame, "quality": 0},
                                 "film_clip_id": clip["id"], "source_in_ms": start, "source_out_ms": end})
            except (ValueError, OSError) as error:
                warnings.append(f"Film clip {index + 1} · {source.name} · {error}")
        if clips and not required:
            raise ValueError("No film video clips could supply stills. " + warnings[0])
        return required, warnings

    def necessary(self, project, kind):
        edit = self.load(project, kind)
        if edit is None:
            raise ValueError(f"Generate or open an editable {'film' if kind == 'travel' else 'photobook'} first.")
        return edit

    def task(self, project, action, options, report):
        store = self.store
        state = store.project(project)
        if action == "source-preview":
            media, proxy = options["media"], options.get("proxy", False)
            low = bool(options.get("low", False))
            item = indexed_source(store, project, media)
            if item is None:
                raise ValueError("The selected source is outside the project or unavailable.")
            report(0, 1, f"Preparing source preview for {Path(item['path']).name}")
            source_preview(store, item, proxy, checkpoint=lambda: report(0, 1, None), low=low)
            return {"preview": f"/api/projects/{project}/source-preview/{media}?proxy={str(proxy).lower()}&low={str(low).lower()}"}
        if action == "scan":
            return scan(store, project, report)
        if action in ("analyze", "film", "book"):
            required, still_warnings = [], []
            focus, previous, plan, preserve_slots = None, None, None, False
            if action == "film":
                preference = sampling_focus(state["settings"].get("sampling_focus"))
                custom = preference["mode"] == "custom"
                if custom and options.get("mode") != "smart":
                    raise ValueError("Custom Sampling Focus requires Smart Mode. Switch modes or choose Auto.")
                if custom and preference["strength"]:
                    focus = preference
                plan = shot_plan(options.get("shot_plan", state["settings"].get("shot_plan")))
                previous = self.load(project, "travel") if (
                    options.get("resample") or plan["mode"] != "auto" or focus or
                    state["settings"].get("sampling_date_range", {}).get("enabled")) else None
                if previous and not options.get("resample") and previous.get("omitted_media_ids"):
                    # A fresh generation honors current source pins. Resampling
                    # still remembers which sources the user removed from this edit.
                    pinned = set(state["settings"].get("preferences", {}).get("pinned", []))
                    previous = {**previous, "omitted_media_ids": [
                        source for source in previous["omitted_media_ids"] if source not in pinned]}
                preserve_slots = bool(custom and previous and options.get("resample"))

            available = self.available(project)
            if action == "book" and options["settings"].get("lock_video_media"):
                required, still_warnings = self.locked_video_frames(state, available, report)
                available = [item for item in available if item["kind"] == "image"]
            date_range = state["settings"].get("sampling_date_range", {}) if action != "analyze" else {}
            chronological_ids = None
            if date_range.get("enabled"):
                if action == "film":
                    chronological_ids = [item["id"] for item in available]
                def in_range(item):
                    day = item.get("day")
                    return day and date_range["start"] <= day <= date_range["end"]

                unknown = sum(not item.get("day") for item in available)
                available = [item for item in available if in_range(item)]
                outside = sum(not in_range(item) for item in required)
                if outside:
                    still_warnings.insert(0, f"Kept {outside} mandatory film still(s) outside the sampling range or without a capture date.")
                if unknown:
                    still_warnings.append(f"Skipped {unknown} media source(s) with unknown capture dates for date-range sampling.")
            if focus or preserve_slots:
                preferences, _, _ = film_preferences(state, previous)
                excluded = set(preferences["excluded"])
                available = [item for item in available if item["id"] not in excluded]
                if preserve_slots and all(clip.get("locked") for clip in previous["clips"]):
                    available = []
            items, warnings = self.analyzed(project, options, report, available) if (available or not (focus or preserve_slots)) else ([], [])
            warnings = still_warnings + warnings if date_range.get("enabled") else warnings + still_warnings
            if focus:
                items, focus_stats = classify_focus(store, items, options.get("force", False), report)
                items = focus_candidates(items, focus)
                warnings = [warning.replace("Smart Mode fell back to Fast Mode.",
                                            "Base Smart embeddings were unavailable. Custom Focus used CLIP.")
                            for warning in warnings]
            result = {"warnings": warnings, "analyzed": len(items),
                      "suggestions": {item["id"]: item["suggestion"] for item in items if "suggestion" in item}}
            if options.get("mode") == "smart" and not (focus or preserve_slots):
                result["scene_labels"] = {item["id"]: item["smart"]["labels"] for item in items
                                          if item.get("smart", {}).get("labels")}
                store.project(project, settings={"suggestions": result["suggestions"], "scene_labels": result["scene_labels"]})
            if action == "film":
                if date_range.get("enabled") and not items and not preserve_slots:
                    locked_ms = sum(clip["duration_ms"] for clip in (previous or {}).get("clips", []) if clip.get("locked"))
                    start, end = trim_range(options["music"])
                    if not previous or locked_ms != end - start:
                        raise ValueError("No usable media matches the capture-date range. Widen or clear the range.")
                seed = (previous.get("seed", 0) + 1) if previous and options.get("resample") else 0
                if focus:
                    report(0, 1, "Generating the timeline with Sampling Focus")
                if preserve_slots:
                    generated = resample_focused_film(state, items, previous, options["music"], options["style"],
                                                    options.get("ambient", False), seed, focus, plan)
                else:
                    generated = generate_film(state, items, options["music"], options["style"], seed, previous,
                                              options.get("ambient", False), plan, chronological_ids=chronological_ids,
                                              focus=focus)
                    if previous:
                        generated["render"] = {**previous["render"], "ambient": options.get("ambient", False)}
                        generated["snap"] = previous.get("snap", True)
                if focus:
                    result["focus_analysis"] = focus_stats
                    result["warnings"] = focus_warnings(items, generated["clips"], focus) + warnings
                old_edit = previous or self.load(project, "travel")
                if old_edit and "overlays" in old_edit:
                    generated["overlays"] = retimed_overlays(old_edit, generated["duration_ms"])
                result["edit"] = self.save(project, generated)
            if action == "book":
                settings = options["settings"]
                if date_range.get("enabled") and not items and not required:
                    raise ValueError("No usable media matches the capture-date range. Widen or clear the range.")
                edit = generate_book(state, items, settings, required)
                if len(required) > (settings["pages"] - 2) * settings["density"]:
                    result["warnings"].append(f"Expanded the layout to include all {len(required)} available film stills.")
                result["edit"] = self.save(project, edit)
            return result
        if action == "change-audio":
            film = self.necessary(project, "travel")
            edit = change_audio(film, options["music"], report)
            report(2, 2, None)
            return {"edit": self.save(project, edit, sync_soundtrack=True)}
        if action == "preview":
            return build_playback_preview(self.necessary(project, "travel"), store.cache, report,
                                          low=options.get("low_quality") is True, asset_root=store.data / ASSET_FOLDER)
        if action != "export":
            raise ValueError("Unknown processing action.")
        mode = options.get("mode", "combined")
        formats = {"combined": ["mp4", "pptx", "pdf"], "video": ["mp4"], "book": ["pptx", "pdf"],
                   "pptx": ["pptx"], "pdf": ["pdf"]}.get(mode)
        if not formats:
            raise ValueError("Choose a supported export mode.")
        film = self.necessary(project, "travel") if "mp4" in formats else None
        book = self.necessary(project, "book") if len(formats) > int(film is not None) else None
        name = re.sub(r"[^\w-]+", "_", state["name"]).strip("_")[:80] or "Trip"
        parent = store.protect(options.get("destination") or store.output)
        if mode in ("combined", "video", "book") or options.get("remember"):
            store.project(project, settings={"export_settings": {"mode": mode, "destination": str(parent)}})
        folder = store.protect(parent / f"{name}_{uuid4().hex[:8]}")
        folder.mkdir(parents=True, exist_ok=False)
        files = []
        def record(kind, path):
            with store.db() as db:
                db.execute("INSERT INTO exports(project,kind,path) VALUES (?,?,?)", (project, kind, str(path)))
            files.append(str(path))
        for kind, edit in (("travel", film), ("book", book)):
            if edit:
                path = folder / f"{name}.{kind}.json"
                if kind == "travel":
                    transfer_assets(edit, store.data / ASSET_FOLDER, folder / ASSET_FOLDER, protect=store.protect)
                atomic_json(path, self.copy_sampling_settings(dict(edit), state))
                record(f"{kind}.json", path)
        for index, kind in enumerate(formats):
            def stage(current, total, message):
                report(index * 100 + min(100, round(100 * current / max(1, total))), len(formats) * 100, message)
            if kind == "mp4":
                path = render_film(film, folder / f"{name}.mp4", store.cache, stage, asset_root=store.data / ASSET_FOLDER)
            else:
                path = export_book(book, kind, folder / f"{name}.book.{kind}", stage)
            record(kind, path)
        return {"files": files, "folder": str(folder)}
