import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import wave
from importlib import metadata as packages
from pathlib import Path
from uuid import uuid4

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .colors import COLOR_VERSION, FRAME_TAGS, OUTPUT_TAGS, display_photo, photo_normalization, video_color, video_normalization, video_track
from .core import canon, command, executable, sampling_focus
from .media import chronology, duration_of, probe
from .overlays import ordered_overlays, overlay_font, overlay_frames, raster_overlay, read_asset, retimed_overlays, validate_overlays
from .sampling import FOCUS_STRONG_MATCH, focus_boost, select, usable_focus
from .preview_cache import PreviewCache, preview_lock

STYLES = {
    "Cinematic": {"shot": 4400, "transition": "soft", "sync": 850},
    "Dynamic": {"shot": 2200, "transition": "cut", "sync": 650},
    "Diary": {"shot": 5700, "transition": "cut", "sync": 500},
}


def audio_info(path):
    path = Path(path).expanduser().resolve(strict=True)
    metadata = probe(path)
    stream = next((s for s in metadata["streams"] if s["codec_type"] == "audio"), None)
    if not stream or not (duration := duration_of(metadata, stream)):
        raise ValueError("Choose a readable music file that contains audio.")
    return {"path": str(path), "length_ms": round(duration * 1000)}


def decode_audio(path, start=0, length=None, sample_rate=8000):
    args = [executable("ffmpeg"), "-v", "error", "-ss", f"{start / 1000:.3f}", "-i", str(path)]
    if length is not None:
        args += ["-t", f"{length / 1000:.3f}"]
    raw = command([*args, "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "pipe:1"], 180)
    return np.frombuffer(raw, dtype="<f4")


def music_features(path, start, end, *, waveform=False):
    rate, hop, window = 8000, 200, 400
    signal = decode_audio(path, start, end - start, rate)
    if not len(signal):
        raise ValueError("The selected audio range is empty.")
    if waveform:
        return [round(float(np.max(np.abs(chunk), initial=0)), 4)
                for chunk in np.array_split(signal, min(500, max(1, len(signal) // hop)))]
    signal = np.pad(signal, (window // 2, window // 2))
    frames = np.lib.stride_tricks.sliding_window_view(signal, window)[::hop]
    energy, onset = np.empty(len(frames)), np.empty(len(frames))
    preceding, taper = None, np.hanning(window)
    for offset in range(0, len(frames), 2000):
        chunk = frames[offset:offset + 2000]
        energy[offset:offset + len(chunk)] = np.sqrt(np.mean(chunk * chunk, axis=1))
        spectrum = np.log1p(np.abs(np.fft.rfft(chunk * taper, axis=1)))
        onset[offset:offset + len(chunk)] = np.maximum(
            0, np.diff(spectrum, axis=0, prepend=spectrum[:1] if preceding is None else preceding)).mean(axis=1)
        preceding = spectrum[-1:]
    features = {"beats": [], "onset": [], "energy": [], "tempo": None}
    if len(onset) >= 3 and onset.max() > .0001:
        threshold = max(float(onset.max()) * .12, float(np.percentile(onset, 78)))
        candidates = np.flatnonzero((onset[1:-1] >= onset[:-2]) & (onset[1:-1] > onset[2:])
                                    & (onset[1:-1] > threshold)) + 1
        last = -100
        for index in candidates:
            if index - last >= 10:
                features["beats"].append(int(index * hop * 1000 // rate))
                last = index
        intervals = np.diff(features["beats"])
        plausible = intervals[(intervals >= 275) & (intervals <= 1050)]
        if len(plausible):
            features["tempo"] = round(60_000 / float(np.median(plausible)), 1)
    slices = min(max(1, (end - start) // 250), 1200)
    features["onset"] = [round(float(chunk.max(initial=0)), 4) for chunk in np.array_split(onset, slices)]
    features["energy"] = [round(float(chunk.mean()) if len(chunk) else 0, 4) for chunk in np.array_split(energy, slices)]
    return features


def trim_range(music):
    start, end, length = (music.get(key) for key in ("start_ms", "end_ms", "length_ms"))
    if any(type(value) is not int for value in (start, end, length)) or not 0 <= start < end <= length or end - start < 100:
        raise ValueError("Pick a music range of at least 0.100 seconds within the audio bounds.")
    return start, end


def reference(item):
    return {"media_id": item["id"], "path": item["path"], "kind": item["kind"]}


def make_clip(item, duration, transition="cut", title="", focus=None):
    clip = {"id": uuid4().hex, **reference(item), "duration_ms": duration,
            "source_in_ms": 0, "source_out_ms": 0, "fit": "blur" if item["kind"] == "video" else "fit",
            "transition": transition, "title": title, "motion": False}
    if item["kind"] == "video":
        highlights = item.get("analysis", {}).get("highlights", [])
        start = highlights[0]["start_ms"] if highlights else 0
        if highlights and focus_boost(highlights[0].get("focus_scores"), focus):
            # Anchor the actual rendered window to the classified frame, even for a short slot.
            time = highlights[0]["frame_ms"]
            start = max(time if duration < 80 else time - duration // 2, min(time, start))
        start = min(start, max(0, item["duration_ms"] - min(duration, item["duration_ms"])))
        clip.update(source_in_ms=start, source_out_ms=min(item["duration_ms"], start + duration))
    return clip


def positions(clips):
    cursor = 0
    for clip in clips:
        clip["timeline_ms"] = cursor
        cursor += clip["duration_ms"]
    return cursor


def change_audio(film, music, report=lambda *_: None):
    """Fit the existing sequence to a new soundtrack without resampling media."""
    start, end = trim_range(music)
    duration = end - start
    clips = film["clips"]
    minimum = math.ceil(1000 / film["render"]["fps"])
    if duration < len(clips) * minimum:
        raise ValueError("Choose a longer music trim so every existing clip can keep at least one frame.")
    report(0, 2, "Analyzing the replacement soundtrack")
    track = audio_info(music["path"])
    if end > track["length_ms"]:
        raise ValueError("The replacement soundtrack is shorter than the selected trim.")
    music = {**music, **track}
    features = music_features(music["path"], start, end)
    report(1, 2, "Aligning existing cuts")
    # Start with proportional cuts when the requested runtime changes, reserving
    # at least one frame for each remaining shot.
    targets = [0]
    for index, clip in enumerate(clips[1:], 1):
        target = round(clip["timeline_ms"] * duration / film["duration_ms"])
        targets.append(min(duration - (len(clips) - index) * minimum, max(targets[-1] + minimum, target)))
    targets.append(duration)

    cuts = [0]
    beats = features["beats"] if film.get("snap", True) else []
    for index, target in enumerate(targets[1:-1], 1):
        low, high = cuts[-1] + minimum, targets[index + 1] - minimum
        nearby = [beat for beat in beats if max(low, target - 175) <= beat <= min(high, target + 175)]
        cuts.append(min(nearby, key=lambda beat: (abs(beat - target), beat)) if nearby else target)
    cuts.append(duration)
    retimed = [{**clip, "duration_ms": cuts[index + 1] - cuts[index]} for index, clip in enumerate(clips)]
    positions(retimed)
    result = {**film, "clips": retimed, "music": music, "duration_ms": duration, "audio_analysis": features}
    if "overlays" in film:
        result["overlays"] = retimed_overlays(film, duration)
    return result


SHOT_TARGETS = (20, 50, 100, 150, 200)


def shot_plan(value=None):
    if value is None:
        return {"mode": "auto"}
    if not isinstance(value, dict) or value.get("mode") not in ("auto", "exact", "approximate"):
        raise ValueError("Choose Auto, Exact, or Approximate shot count.")
    mode = value["mode"]
    if mode == "auto":
        return {"mode": mode}
    count = value.get("target")
    if type(count) is not int or count < 1 or (mode == "approximate" and count not in SHOT_TARGETS):
        raise ValueError("Enter a positive whole shot count or choose an approximate preset.")
    return {"mode": mode, "target": count}


def approximate_count(target, minimum, maximum, duration, style, beats, locked, free_duration):
    from bisect import bisect_left

    practical = {"Cinematic": 850, "Dynamic": 430, "Diary": 950}[style]
    ceiling = max(minimum, min(maximum, locked + free_duration // practical))
    low = max(minimum, min(ceiling, math.ceil(target * .88)))
    high = max(low, min(ceiling, math.floor(target * 1.12)))
    def score(count):
        spacing = duration / count
        if not beats or count == 1:
            return abs(count - target) / target
        distance = 0
        for index in range(1, count):
            cut = spacing * index
            at = bisect_left(beats, cut)
            distance += min(abs(cut - beat) for beat in beats[max(0, at - 1):at + 1])
        return abs(count - target) / target + .35 * distance / ((count - 1) * spacing)
    return min(range(low, high + 1), key=score)


def film_preferences(project, previous):
    preferences = project["settings"].get("preferences", {})
    manual = [clip for clip in (previous or {}).get("clips", []) if clip.get("locked")]
    omitted = (previous or {}).get("omitted_media_ids", [])
    excluded = set(preferences.get("excluded", [])) | set(omitted) | {clip["media_id"] for clip in manual}
    return {**preferences, "excluded": list(excluded)}, manual, omitted


def sample_film(items, count, preferences, seed, focus=None):
    sampled = select(items, count, "film", preferences, seed, focus)
    target = count - len(sampled)
    if target <= 0:
        return sampled
    extras = []
    for item in sampled:
        for highlight in item["analysis"].get("highlights", [])[1:]:
            extras.append({**item, "analysis": {**item["analysis"], "highlights": [highlight]}})
    def priority(item):
        highlight = item["analysis"]["highlights"][0]
        return highlight["quality"] + focus_boost(highlight.get("focus_scores"), focus)
    extras.sort(key=priority, reverse=True)
    return sampled + extras[:target]


def resample_focused_film(project, items, previous, music, style, ambient, seed, focus, plan):
    if music["path"] != previous["music"]["path"] or trim_range(music) != trim_range(previous["music"]):
        raise ValueError("Use Auto generate to change the soundtrack or trim. Resampling keeps the existing slots.")
    slots = sum(not clip.get("locked") for clip in previous["clips"])
    if plan["mode"] == "exact" and plan["target"] != len(previous["clips"]):
        raise ValueError("Use Auto generate to change the exact shot count. Resampling keeps the existing slots.")
    if not slots:
        return previous
    preferences, _, _ = film_preferences(project, previous)
    selected = sample_film(items, slots, preferences, seed, focus)
    if len(selected) > slots:
        raise ValueError(f"{len(selected)} pinned sources exceed the {slots} unlocked slots. Unpin a source or use Auto generate.")
    if len(selected) < slots:
        raise ValueError(f"The current scope and preferences provide {len(selected)} eligible shots for {slots} unlocked slots. "
                         "Adjust the scope or use Auto generate.")
    def source_order(item):
        highlights = item["analysis"].get("highlights", [])
        return (*chronology(item), highlights[0]["frame_ms"] if highlights else 0)

    ordered = sorted(selected, key=source_order)
    candidates = iter(ordered)
    clips = []
    for clip in previous["clips"]:
        if clip.get("locked"):
            clips.append(clip)
            continue
        item = next(candidates)
        replacement = make_clip(item, clip["duration_ms"], clip["transition"], clip["title"], focus)
        replacement.update(timeline_ms=clip["timeline_ms"],
                           motion=style == "Cinematic" and item["kind"] == "image")
        clips.append(replacement)
    return {**previous, "clips": clips, "seed": seed, "shot_plan": plan, "style": style,
            "render": {**previous["render"], "ambient": ambient}}


def focus_warnings(items, clips, focus):
    evidence = {item["id"]: item.get("focus_samples", []) for item in items}
    strong = {label: 0 for label in focus["labels"]}
    unmatched = 0
    for clip in clips:
        if clip.get("locked"):
            continue
        frames = [entry for entry in evidence.get(clip["media_id"], []) if usable_focus(entry["metrics"]) and
                  (clip["kind"] == "image" or clip["source_in_ms"] <= entry["frame_ms"] < clip["source_out_ms"])]
        matches = [label for label in strong if any(entry["scores"][label] >= FOCUS_STRONG_MATCH for entry in frames)]
        for label in matches:
            strong[label] += 1
        unmatched += not matches
    if not any(not clip.get("locked") for clip in clips):
        return []
    absent = [label.capitalize() for label, count in strong.items() if not count]
    if not absent and not unmatched:
        return []
    message = f"{unmatched} sampled shot(s) had no strong match to the selected subjects." if unmatched else ""
    if absent:
        message += (" " if message else "") + f"No strong sampled match for {', '.join(absent)}."
    return [message]


def generate_film(project, items, music, style, seed=0, previous=None, ambient=False, plan=None, chronological_ids=None,
                  focus=None):
    start, end = trim_range(music)
    duration = end - start
    strategy = STYLES[style]
    features = music_features(music["path"], start, end)
    preferences, manual, omitted = film_preferences(project, previous)
    if not items and not manual:
        raise ValueError("There is no usable media in the selected folders.")
    excluded = set(preferences["excluded"])
    plan = shot_plan(plan)
    count = max(1, round(duration / strategy["shot"]))
    fixed_duration = sum(clip["duration_ms"] for clip in manual)
    minimum_frame = math.ceil(1000 / (previous or {}).get("render", {}).get("fps", 30))
    if plan["mode"] != "auto":
        eligible = [item for item in items if item["id"] not in excluded]
        available = sum(max(1, len(item["analysis"].get("highlights", []))) for item in eligible)
        minimum = len(manual) + max(int(duration > fixed_duration),
                                    sum(item["id"] in preferences.get("pinned", []) for item in eligible))
        maximum = len(manual) + min(available, max(0, duration - fixed_duration) // minimum_frame)
        requested = plan["target"]
        if minimum > maximum or not maximum:
            raise ValueError("The current trim and eligible media cannot fit the locked or pinned shots. Adjust the trim or unlock shots.")
        if plan["mode"] == "exact":
            if not minimum <= requested <= maximum:
                alternative = min(maximum, max(minimum, requested))
                raise ValueError(f"Exact {requested} shots cannot fit the trim, eligible sources, and locked shots. Try {alternative} shots.")
            count = requested
        else:
            count = approximate_count(requested, minimum, maximum, duration, style, features["beats"],
                                      len(manual), duration - fixed_duration)
    sampled = sample_film(items, max(1, count - len(manual)), preferences, seed, focus) if (
        fixed_duration < duration and (plan["mode"] == "auto" or count > len(manual))) else []
    chronological_ids = chronological_ids if chronological_ids is not None else [item["id"] for item in items]
    order = {media_id: position for position, media_id in enumerate(chronological_ids)}
    if manual and sum(clip["duration_ms"] for clip in manual) > duration:
        raise ValueError("The manually edited clips exceed the music length.")
    entries = [(None, row) for row in sampled] + [(dict(clip), None) for clip in manual]
    def source_order(pair):
        clip, item = pair
        if clip:
            return order.get(clip["media_id"], len(order)), clip["source_in_ms"]
        highlights = item["analysis"].get("highlights", [])
        anchor = "frame_ms" if focus else "start_ms"
        return order[item["id"]], highlights[0][anchor] if highlights else 0
    entries.sort(key=source_order)
    locked = iter(manual)
    entries = [(dict(next(locked)), None) if existing else (None, item) for existing, item in entries]
    fixed = sum(clip["duration_ms"] for clip in manual)
    minimum = (min(400, max(100, duration // max(1, len(entries))))
               if plan["mode"] == "auto" else minimum_frame)
    if plan["mode"] != "auto" and len(entries) != count:
        raise ValueError(f"Only {len(entries)} distinct shots are available. Try that count or add media.")
    while len(entries) > 1 and (len(entries) - len(manual)) * minimum + fixed > duration:
        index = next((index for index in reversed(range(len(entries))) if entries[index][1] is not None
                      and entries[index][1]["id"] not in preferences.get("pinned", [])), None)
        if index is None:
            raise ValueError("The music range is too short for all pinned and manually edited clips.")
        entries.pop(index)
    if not entries:
        raise ValueError("All available media is excluded.")
    remaining, cursor, group = sum(item is not None for _, item in entries), 0, None
    clips = []
    for index, (existing, item) in enumerate(entries):
        if existing:
            clip = existing
            fixed -= clip["duration_ms"]
        else:
            planned = (duration - cursor - fixed) / remaining
            energy = features["energy"]
            if remaining > 1 and energy:
                slot = min(len(energy) - 1, int(cursor / duration * len(energy)))
                mean = max(float(np.mean(energy)), .001)
                planned *= max(.72, min(1.23, 1.17 - .19 * energy[slot] / mean))
            target = cursor + round(planned)
            maximum = duration - fixed - (remaining - 1) * minimum
            nearby = [beat for beat in features["beats"] if cursor + minimum <= beat <= maximum
                      and abs(beat - target) <= strategy["sync"]]
            cut = min(nearby, key=lambda beat: abs(beat - target)) if nearby and remaining > 1 else target
            cut = min(maximum, max(cursor + minimum, cut))
            if remaining == 1:
                cut = maximum
            event = (item["day"], item["event"])
            title = "  /  ".join(value for value in event if value) if event != group else ""
            group = event
            clip = make_clip(item, cut - cursor, strategy["transition"] if index else "cut", title, focus)
            clip["motion"] = style == "Cinematic" and item["kind"] == "image"
            remaining -= 1
        clips.append(clip)
        cursor += clip["duration_ms"]
    if cursor < duration:
        if project["settings"].get("sampling_date_range", {}).get("enabled"):
            raise ValueError("No eligible media can fill the remaining film time in the capture-date range. Widen or clear the range.")
        clips[-1]["duration_ms"] += duration - cursor
    positions(clips)
    return {"schema_version": 1, "kind": "travel", "project_id": project["id"],
            "folders": project["folders"], "music": music, "duration_ms": duration,
            "style": style, "shot_plan": plan, "audio_analysis": features, "clips": clips, "snap": True, "omitted_media_ids": omitted,
            "render": {"width": 1920, "height": 1080, "fps": 30, "ambient": ambient}, "seed": seed}


def validate_film(film):
    if "sampling_focus" in film:
        sampling_focus(film["sampling_focus"])
    if not isinstance(film.get("music"), dict) or not isinstance(film.get("render"), dict):
        raise ValueError("The film requires valid music and render settings.")
    start, end = trim_range(film["music"])
    if not isinstance(film["music"].get("path"), str) or not film["music"]["path"]:
        raise ValueError("The film requires a music file path.")
    if "shot_plan" in film:
        shot_plan(film["shot_plan"])
    if film.get("style") not in STYLES:
        raise ValueError("Choose a valid editing style.")
    if not isinstance(film.get("clips"), list) or not film["clips"]:
        raise ValueError("A film needs one or more visual clips.")
    analysis = film.get("audio_analysis")
    if not isinstance(analysis, dict) or not isinstance(analysis.get("beats"), list) or not isinstance(analysis.get("energy"), list):
        raise ValueError("The timeline requires analyzed beat markers and energy values.")
    if any(type(beat) is not int or not 0 <= beat <= end - start for beat in analysis["beats"]):
        raise ValueError("Beat markers must be in the selected music range.")
    if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in analysis["energy"]):
        raise ValueError("Audio energy values must be finite and nonnegative.")
    waveform = film["music"].get("waveform", [])
    if not isinstance(waveform, list) or any(type(value) not in (int, float) or not math.isfinite(value) for value in waveform):
        raise ValueError("The music waveform must be a list of finite values.")
    if any(type(film["render"].get(key)) is not int for key in ("width", "height", "fps")):
        raise ValueError("Render dimensions and frame rate must be integers.")
    width, height, fps = (film["render"][key] for key in ("width", "height", "fps"))
    if not 64 <= width <= 3840 or not 64 <= height <= 2160 or width % 2 or height % 2 or not 12 <= fps <= 60:
        raise ValueError("Use even render dimensions up to 3840×2160 and a frame rate from 12 to 60.")
    ids = set()
    for clip in film["clips"]:
        if not isinstance(clip, dict) or not all(isinstance(clip.get(key), str) and clip[key] for key in
                                               ("id", "media_id", "path")) or clip["id"] in ids:
            raise ValueError("Each clip needs a unique ID and a source reference.")
        ids.add(clip["id"])
        rotation = clip.get("rotation_degrees", 0)
        if type(rotation) is not int or rotation not in (0, 90, 180, 270):
            raise ValueError("Clip rotation must be 0, 90, 180, or 270 degrees.")
        if clip.get("kind") not in ("image", "video") or clip.get("fit") not in ("fit", "crop", "blur"):
            raise ValueError("Invalid clip media type or framing.")
        if clip.get("transition") not in ("cut", "soft") or not isinstance(clip.get("title", ""), str) or len(clip.get("title", "")) > 512:
            raise ValueError("Invalid title or transition.")
        if type(clip.get("title_full_clip", False)) is not bool:
            raise ValueError("Full clip caption must be a boolean.")
        if type(clip.get("duration_ms")) is not int or clip["duration_ms"] < math.ceil(1000 / fps):
            raise ValueError("A clip must last at least one output frame.")
        if "playback_rate" in clip:
            rate = clip["playback_rate"]
            if (clip["kind"] != "video" or type(rate) not in (int, float) or
                    not (0.5 <= rate <= 4 and rate * 4 % 1 == 0 or 5 <= rate <= 10 and rate % 1 == 0)):
                raise ValueError("Video playback speed must be 0.5×–4× (including saved 0.25× steps) or 5×–10× in whole steps.")
        if clip["kind"] == "video":
            if any(type(clip.get(key)) is not int for key in ("source_in_ms", "source_out_ms")) or not (
                    0 <= clip["source_in_ms"] < clip["source_out_ms"]):
                raise ValueError("Video source ranges must have positive duration.")
    if positions(film["clips"]) != end - start:
        raise ValueError("The visual timeline must exactly fill the trimmed music range.")
    film["duration_ms"] = end - start
    if "overlays" in film:
        validate_overlays(film["overlays"], film["duration_ms"])
    return film


def ffmpeg(args, checkpoint):
    binary = executable("ffmpeg")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with subprocess.Popen([binary, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                           "-filter_threads", "2", "-filter_complex_threads", "2", *args],
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags) as process:
        try:
            while True:
                checkpoint()
                try:
                    _, stderr = process.communicate(timeout=.35)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if process.returncode:
        raise ValueError(stderr.decode("utf-8", "replace").strip()[-1800:] or "FFmpeg render failed.")


ROTATION_FILTERS = {0: "", 90: "transpose=clock,", 180: "hflip,vflip,", 270: "transpose=cclock,"}


def framing(width, height, fit):
    scale = f"scale={width}:{height}:force_original_aspect_ratio="
    if fit == "crop":
        return f"{scale}increase,crop={width}:{height},setsar=1"
    if fit == "fit":
        return f"{scale}decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x162336,setsar=1"
    radius = max(0, min(24, min(width, height) // 4 - 1))
    return (f"split[bg0][fg0];[bg0]{scale}increase,crop={width}:{height},boxblur={radius}:2,setsar=1[bg];"
            f"[fg0]{scale}decrease,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")


def photo_zoom(width, height, frames, fps):
    # FFmpeg quantizes the crop to whole working pixels. Doubling the
    # working resolution and using 4:4:4 reduces stepping on the output grid.
    work_width, work_height = 2 * width, 2 * height
    progress = f"on/{max(1, frames - 1)}"
    zoom = f"1+0.04*({progress})*({progress})*(3-2*({progress}))"
    return (f"scale={work_width}:{work_height}:flags=bicubic,format=yuv444p,"
            f"zoompan=z='{zoom}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':"
            f"d={frames}:s={work_width}x{work_height}:fps={fps},"
            f"scale={width}:{height}:flags=lanczos,setsar=1")


def font(size):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        for file in (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
                     Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")):
            if file.is_file():
                return ImageFont.truetype(str(file), size)
        return ImageFont.load_default(size=size)


def caption_image(target, text, width, height):
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    face = font(max(11, round(height / 25)))
    pad, left, bottom = (max(5, width // 100), width // 20, height // 12)
    text = " ".join(text.split())
    while text and draw.textlength(text, font=face) > width - 2 * (pad + left):
        text = text[:-2].rstrip() + "…" if text.endswith("…") else text[:-1] + "…"
    if text:
        _, top, right, depth = draw.textbbox((0, 0), text, font=face)
        y = height - bottom - depth
        draw.rounded_rectangle((left - pad, y + top - pad, left + right + pad, y + depth + pad),
                               radius=pad // 2, fill=(10, 23, 38, 195))
        draw.text((left, y), text, font=face, fill="white")
    image.save(target)


# Bump when the preview graph, encoder, caption styling, or cache schema changes.
PREVIEW_RENDER_VERSION = 1


def render_dimensions(settings, preview, low=False):
    width, height = settings["width"], settings["height"]
    if preview:
        if low:
            scale = min(160 / max(width, height), 1)
            return max(2, round(width * scale / 2) * 2), max(2, round(height * scale / 2) * 2)
        return 640, max(64, round(640 * height / width / 2) * 2)
    return width, height


def frame_bounds(clip, fps):
    start = clip["timeline_ms"]
    return round(start * fps / 1000), round((start + clip["duration_ms"]) * fps / 1000)


def fingerprint(path):
    path = Path(path)
    try:
        stat = path.stat()
    except FileNotFoundError as error:
        raise ValueError(f"Relink the missing source {path.name} before rendering.") from error
    return canon(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


def cache_key(values):
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def preview_plan(film, low=False, asset_root=None):
    validate_film(film)
    settings = film["render"]
    width, height = render_dimensions(settings, True, low)
    fps = settings["fps"]
    clips = film["clips"]
    assets = dict.fromkeys([film["music"]["path"], *(clip["path"] for clip in clips)])
    stamps = {path: fingerprint(path) for path in assets}
    binary = executable("ffmpeg")
    ffprobe = executable("ffprobe", required=False)
    tools = (fingerprint(shutil.which(binary) or binary),
             fingerprint(shutil.which(ffprobe) or ffprobe) if ffprobe else packages.version("av"))
    pipeline = (PREVIEW_RENDER_VERSION, COLOR_VERSION, width, height, fps, tools)
    if low:
        pipeline += ("low-crf32-v2",)
    font_path = getattr(font(max(11, round(height / 25))), "path", None) if any(clip.get("title") for clip in clips) else None
    font_version = (Image.__version__, fingerprint(font_path) if font_path and Path(font_path).is_file() else None)
    shots = []
    for clip in clips:
        start, end = frame_bounds(clip, fps)
        frames = max(1, end - start)
        image = clip["kind"] == "image"
        source_window = None if image else (clip["source_in_ms"], clip["source_out_ms"])
        title = clip.get("title", "")
        source = stamps[clip["path"]]
        animated_photo = image and bool(clip.get("motion"))
        video_inputs = (pipeline, source, clip["kind"], source_window, frames, clip["duration_ms"],
                        clip["fit"], clip.get("rotation_degrees", 0), animated_photo,
                        clip["transition"] == "soft" and frames >= 7, bool(title), " ".join(title.split()),
                        font_version if title else None, Image.__version__ if image else None)
        if title and clip.get("title_full_clip"):
            video_inputs += ("full-clip-caption",)
        if animated_photo:
            video_inputs += ("zoompan-supersampled-v3",)
        rate = 1 if image else clip.get("playback_rate", 1)
        timing = ("playback-rate-v1", rate) if rate != 1 else ()
        video_key = cache_key(video_inputs + timing)
        audio_clock = ("webm-audio-clock-v1",) if not image and Path(clip["path"]).suffix.lower() == ".webm" else ()
        ambient_key = cache_key((PREVIEW_RENDER_VERSION, tools, source, source_window, frames, fps) + timing + audio_clock)
        shots.append((video_key, ambient_key if settings.get("ambient") else None))
    music = film["music"]
    plan = (pipeline, shots, stamps[music["path"]], trim_range(music))
    visible = [item for item in ordered_overlays(film) if item["visible"]]
    if visible:
        overlay_dependencies = []
        for item in visible:
            path = read_asset(asset_root, item["asset"]) if item["type"] == "image" else overlay_font(item)[0]
            stamp = fingerprint(path)
            stamps[str(path)] = stamp
            overlay_dependencies.append((sorted(item.items()), stamp))
        plan += ("overlay-raster-v1", Image.__version__, settings["width"], settings["height"], overlay_dependencies)
    key = cache_key(plan)[:24]
    return key, shots, stamps


def build_playback_preview(film, root, report, low=False, asset_root=None):
    checkpoint = lambda: report(0, 1, None)
    cache = PreviewCache(root)
    with preview_lock(root, checkpoint):
        key, shots, stamps = preview_plan(film, low, asset_root)
        target = cache.previews / f"{key}.mp4"
        try:
            if cache.valid(target, checkpoint):
                cache.stats["full_cache_hit"] = True
                report(1, 1, "Reused the complete playback preview")
            else:
                with tempfile.TemporaryDirectory(dir=root) as temporary:
                    scratch = Path(temporary) / "preview.mp4"
                    render_film(film, scratch, root, report, preview=True, cache=cache, shot_keys=shots,
                                source_stamps=stamps, low=low, asset_root=asset_root)
                    if any(fingerprint(path) != stamp for path, stamp in stamps.items()):
                        raise ValueError("A source changed during rendering. Build the preview again.")
                    fps = film["render"]["fps"]
                    start, end = trim_range(film["music"])
                    duration = (end - start) / 1000
                    validate_preview_video(scratch, *render_dimensions(film["render"], True, low),
                                           round((end - start) * fps / 1000), duration=duration, fps=fps)
                    cache.publish(scratch, target, checkpoint)
        finally:
            cache.prune(keep=target)
    return {"preview": f"/api/preview/{key}", "preview_cache": cache.stats}


def validate_preview_video(path, width, height, frames, *, duration=None, fps=None, context="preview video"):
    metadata = probe(path)
    track = video_track(metadata)
    if (track["codec_name"], track["width"], track["height"], track["pix_fmt"]) != ("h264", width, height, "yuv420p"):
        raise ValueError("FFmpeg produced an incompatible preview video.")
    if video_color(track) != ("sdr", 1, 1, 1, "limited"):
        raise ValueError("FFmpeg produced a preview with unexpected color metadata.")
    actual = int(track.get("nb_frames") or 0)
    if actual != frames:
        raise ValueError(f"FFmpeg produced an incomplete {context}: expected {frames} frames, got {actual}.")
    if duration is not None:
        audio = next((stream for stream in metadata["streams"] if stream["codec_name"] == "aac"), None)
        tolerance = max(1 / fps, .03)
        if not audio or abs(duration_of(metadata, audio) - duration) > tolerance:
            raise ValueError("FFmpeg produced an incomplete preview soundtrack.")


def link_cached_file(source, destination):
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)


def write_concat(path, names, durations=None):
    if durations is None:
        body = "".join(f"file '{name}'\n" for name in names)
    else:
        body = "".join(f"file '{name}'\nduration {duration / 1_000_000:.6f}\n"
                       for name, duration in zip(names, durations, strict=True))
    path.write_text(body, encoding="ascii")


def overlay_composition(items, folder, settings, dimensions, first_input, asset_root, checkpoint):
    width, height = dimensions
    fps = settings["fps"]
    graph = [f"[0:v]settb=1/{fps},setpts=N,format=yuv444p[base]"]
    last = "base"
    inputs = []
    for index, item in enumerate(items):
        checkpoint()
        start, end = overlay_frames(item, fps)
        if end <= start:
            continue
        raster_width = max(1, round(item["width"] * width))
        raster_height = max(1, round(item["height"] * height))
        size = (raster_width, raster_height)
        canvas = raster_overlay(item, settings["width"] / settings["height"], asset_root)
        path = folder / f"overlay-{index}.png"
        (canvas if canvas.size == size else canvas.resize(size, Image.Resampling.LANCZOS)).save(path)
        input_index = first_input + len(inputs) // 2
        inputs += ["-i", str(path)]
        x, y = min(width - raster_width, round(item["x"] * width)), min(height - raster_height, round(item["y"] * height))
        # Evaluate half a frame either side of the cut to avoid time base rounding.
        enable = f"gte(t,{(start - .5) / fps:.9f})*lt(t,{(end - .5) / fps:.9f})"
        graph.append(f"[{input_index}:v]scale=in_range=full:out_range=limited:out_color_matrix=bt709,"
                     f"format=yuva444p[layer{index}]")
        graph.append(f"[{last}][layer{index}]overlay=x={x}:y={y}:format=yuv444:enable='{enable}'[composite{index}]")
        last = f"composite{index}"
    graph.append(f"[{last}]format=yuv420p,{FRAME_TAGS}[composited]")
    return ";".join(graph), inputs


def render_film(film, target, work_root, report=lambda *args: None, preview=False, *, cache=None, shot_keys=None, source_stamps=None, low=False, asset_root=None):
    if cache is not None and not preview:
        raise ValueError("The shot cache is for playback previews only.")
    validate_film(film)
    settings = film["render"]
    width, height = render_dimensions(settings, preview, low)
    fps = settings["fps"]
    start, end = trim_range(film["music"])
    if end > audio_info(film["music"]["path"])["length_ms"] + 10:
        raise ValueError("The selected music file is shorter than the saved trim range.")
    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_root) as temp:
        folder = Path(temp)
        chunks, ambient_chunks, frame_durations = [], [], []
        prefix = ["-c:v", "libx264", "-pix_fmt", "yuv420p", *OUTPUT_TAGS, "-threads", "2",
                  "-preset", "ultrafast" if preview else "veryfast", "-crf", ("32" if low else "24") if preview else "19"]
        clips = film["clips"]
        source_metadata = {}
        photo_filter = None

        def source_info(source):
            if source not in source_metadata:
                source_metadata[source] = probe(source)
            return source_metadata[source]

        def render_shot(clip, source, image, frames, seconds, available, chunk, check, index):
            nonlocal photo_filter
            if image:
                oriented = folder / "oriented.png"
                display_photo(source).save(oriented)
                if photo_filter is None:
                    photo_filter = photo_normalization()
                normalization = photo_filter
                args = (["-i", str(oriented)] if clip.get("motion") else
                        ["-loop", "1", "-framerate", str(fps), "-i", str(oriented)])
            else:
                track = video_track(source_info(source))
                normalization, note = video_normalization(track)
                if note:
                    report(index, len(clips) + 1, f"{source.name} · {note}")
                args = ["-ss", f"{clip['source_in_ms'] / 1000:.3f}", "-i", str(source)]
            effect = framing(width, height, clip["fit"])
            animated_photo = image and clip.get("motion")
            if animated_photo:
                effect += "," + photo_zoom(width, height, frames, fps)
            # zoompan already emits the target FPS with exactly d frames. Another fps
            # filter can round its end timestamp down and discard the last frame.
            temporal = "setpts=PTS-STARTPTS" if animated_photo else f"fps={fps},setpts=PTS-STARTPTS"
            if not image:
                rate = clip.get("playback_rate", 1)
                if rate == 1:
                    temporal += f",trim=duration={max(1 / fps, available):.6f},tpad=stop_mode=clone:stop_duration={seconds:.6f}"
                else:
                    # Trim in source time, then use a fine time base before retiming.
                    # Pad before FPS conversion so a very short sped-up shot still emits a frame.
                    temporal = (f"settb=AVTB,setpts=PTS-STARTPTS,trim=duration={available * rate:.6f},"
                                f"setpts=PTS/{rate},tpad=stop_mode=clone:stop_duration={seconds + 1:.6f},fps={fps}")
            rotation = ROTATION_FILTERS[clip.get("rotation_degrees", 0)]
            filters = f"[0:v]{normalization},{rotation}{effect},{temporal},format=yuv420p"
            if clip["transition"] == "soft" and frames >= 7:
                filters += f",fade=t=in:d={min(.36, seconds / 4):.4f}:color=0x162336"
            if clip.get("title"):
                caption = folder / "title.png"
                caption_image(caption, clip["title"], width, height)
                args += ["-i", str(caption)]
                filters += "[shot];[shot][1:v]overlay=0:0"
                if not clip.get("title_full_clip"):
                    filters += ":enable='lt(t,3.5)'"
            ffmpeg([*args, "-filter_complex", filters + "," + FRAME_TAGS + "[v]", "-map", "[v]", "-an", "-frames:v", str(frames),
                    *prefix, str(chunk)], check)

        def render_ambient(clip, source, image, seconds, available, ambient, check):
            has_audio = not image and any(stream["codec_type"] == "audio" for stream in source_info(source)["streams"])
            sound_input = (["-ss", f"{clip['source_in_ms'] / 1000:.3f}", "-i", str(source)] if has_audio
                           else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
            sound_filter = "anull"
            if has_audio:
                rate = clip.get("playback_rate", 1)
                sound_filter = f"atrim=duration={available * rate:.6f}"
                if rate != 1:
                    # Chaining atempo factors at or below 2 keeps pitch without skipping samples.
                    tempo = []
                    while rate > 2:
                        tempo.append("atempo=2")
                        rate /= 2
                    tempo.append(f"atempo={rate}")
                    sound_filter += f",asetpts=N/SR/TB,{','.join(tempo)},atrim=duration={available:.6f}"
                if rate != 1 or source.suffix.lower() == ".webm":
                    # Opus can begin with a nonzero timestamp after its encoder delay.
                    sound_filter += ",asetpts=N/SR/TB"
                sound_filter += ",apad"
            ffmpeg([*sound_input, "-vn", "-af", sound_filter, "-t", f"{seconds:.6f}", "-ar", "48000", "-ac", "2",
                    "-c:a", "pcm_s16le", str(ambient)], check)

        for index, clip in enumerate(clips):
            check = lambda: report(index, len(clips) + 1, None)
            check()
            start_frame, end_frame = frame_bounds(clip, fps)
            frames = max(1, end_frame - start_frame)
            seconds = frames / fps
            frame_durations.append(round(end_frame * 1_000_000 / fps) - round(start_frame * 1_000_000 / fps))
            source = Path(clip["path"])
            if not source.is_file():
                raise ValueError(f"Relink the missing source {source.name} before rendering.")
            source_stamp = source_stamps[clip["path"]] if cache is not None else None
            if source_stamp is not None and fingerprint(source) != source_stamp:
                raise ValueError("A source changed during rendering. Build the preview again.")
            image = clip["kind"] == "image"
            rate = clip.get("playback_rate", 1)
            available = 0 if image else min(seconds, (clip["source_out_ms"] - clip["source_in_ms"]) / (1000 * rate))
            chunk = folder / f"shot-{index:06d}.mp4"
            cached_video = cache.shots / (shot_keys[index][0] + ".mp4") if cache is not None else None
            if cached_video is not None and cache.valid(cached_video, check):
                report(index, len(clips) + 1, f"Reusing shot {index + 1} of {len(clips)}")
                link_cached_file(cached_video, chunk)
                cache.stats["reused_shots"] += 1
            else:
                report(index, len(clips) + 1, f"Rendering shot {index + 1} of {len(clips)}")
                render_shot(clip, source, image, frames, seconds, available, chunk, check, index)
                if cached_video is not None:
                    validate_preview_video(chunk, width, height, frames, context=f"preview shot {index + 1} ({source.name})")
                    if fingerprint(source) != source_stamp:
                        raise ValueError("A source changed during rendering. Build the preview again.")
                    cache.publish(chunk, cached_video, check)
                    link_cached_file(cached_video, chunk)
                    cache.stats["rendered_shots"] += 1
            chunks.append(chunk.name)
            if settings.get("ambient"):
                ambient = folder / f"sound-{index:06d}.wav"
                cached_audio = cache.shots / (shot_keys[index][1] + ".wav") if cache is not None else None
                if cached_audio is not None and cache.valid(cached_audio, check):
                    link_cached_file(cached_audio, ambient)
                    cache.stats["reused_ambient"] += 1
                else:
                    render_ambient(clip, source, image, seconds, available, ambient, check)
                    if cached_audio is not None:
                        with wave.open(str(ambient)) as wav:
                            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (48000, 2, 2) or abs(
                                    wav.getnframes() - round(seconds * 48000)) > 1:
                                raise ValueError("FFmpeg produced an incomplete preview audio shot.")
                        if fingerprint(source) != source_stamp:
                            raise ValueError("A source changed during rendering. Build the preview again.")
                        cache.publish(ambient, cached_audio, check)
                        link_cached_file(cached_audio, ambient)
                        cache.stats["rendered_ambient"] += 1
                ambient_chunks.append(ambient.name)
        report(len(clips), len(clips) + 1, "Muxing the selected music")
        manifest = folder / "video.txt"
        visible = [item for item in ordered_overlays(film) if item["visible"]]
        write_concat(manifest, chunks, frame_durations if preview or visible else None)
        duration = (end - start) / 1000
        fade = min(.45, duration / 4)
        music_filter = f"afade=t=in:d={fade:.4f},afade=t=out:st={duration - fade:.4f}:d={fade:.4f}"
        args = ["-f", "concat", "-safe", "1", "-i", str(manifest), "-ss", f"{start / 1000:.3f}",
                "-i", film["music"]["path"]]
        graphs = []
        video_map, audio_map = "0:v:0", "1:a:0"
        video_encoder = ["-c:v", "copy"]
        first_overlay_input = 2
        if ambient_chunks:
            sounds = folder / "ambient.txt"
            write_concat(sounds, ambient_chunks, frame_durations if preview or visible else None)
            args += ["-f", "concat", "-safe", "1", "-i", str(sounds)]
            first_overlay_input += 1
            audio_map = "[mix]"
            graphs.append(f"[1:a:0]{music_filter}[music];[2:a:0]volume=0.20[ambient];"
                          "[music][ambient]amix=inputs=2:duration=first:normalize=0[mix]")
        if visible:
            report(len(clips), len(clips) + 1, "Compositing timeline overlays")
            video_graph, overlay_args = overlay_composition(visible, folder, settings, (width, height), first_overlay_input, asset_root,
                                                           lambda: report(len(clips), len(clips) + 1, None))
            graphs.append(video_graph)
            args += overlay_args
            video_map, video_encoder = "[composited]", prefix
        maps = ["-map", video_map, "-map", audio_map]
        if graphs:
            maps += ["-filter_complex", ";".join(graphs)]
        if not ambient_chunks:
            maps += ["-af", music_filter]
        result = folder / "complete.mp4"
        ffmpeg([*args, *maps, "-t", f"{duration:.3f}", *video_encoder, "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(result)], lambda: report(len(clips), len(clips) + 1, None))
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        try:
            shutil.copyfile(result, staged)
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)
    return target
