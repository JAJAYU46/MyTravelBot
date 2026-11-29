import hashlib
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .core import command, executable
from .media import duration_of, probe
from .sampling import select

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


def make_clip(item, duration, transition="cut", title=""):
    clip = {"id": uuid4().hex, **reference(item), "duration_ms": duration,
            "source_in_ms": 0, "source_out_ms": 0, "fit": "blur" if item["kind"] == "video" else "fit",
            "transition": transition, "title": title, "motion": False}
    if item["kind"] == "video":
        highlights = item.get("analysis", {}).get("highlights", [])
        start = highlights[0]["start_ms"] if highlights else 0
        start = min(start, max(0, item["duration_ms"] - min(duration, item["duration_ms"])))
        clip.update(source_in_ms=start, source_out_ms=min(item["duration_ms"], start + duration))
    return clip


def positions(clips):
    cursor = 0
    for clip in clips:
        clip["timeline_ms"] = cursor
        cursor += clip["duration_ms"]
    return cursor


def generate_film(project, items, music, style, seed=0, previous=None, ambient=False):
    start, end = trim_range(music)
    duration = end - start
    strategy = STYLES[style]
    features = music_features(music["path"], start, end)
    if not items:
        raise ValueError("There is no usable media in the selected folders.")
    preferences = project["settings"].get("preferences", {})
    manual = [clip for clip in (previous or {}).get("clips", []) if clip.get("locked")]
    omitted = (previous or {}).get("omitted_media_ids", [])
    excluded = set(preferences.get("excluded", [])) | set(omitted) | {clip["media_id"] for clip in manual}
    preferences = {**preferences, "excluded": list(excluded)}
    count = max(1, round(duration / strategy["shot"]))
    sampled = select(items, max(1, count - len(manual)), "film", preferences, seed)
    order = {item["id"]: position for position, item in enumerate(items)}
    extras = []
    target = max(0, count - len(manual) - len(sampled))
    for item in sampled:
        for highlight in item["analysis"].get("highlights", [])[1:]:
            extras.append({**item, "analysis": {**item["analysis"], "highlights": [highlight]}})
    extras.sort(key=lambda item: item["analysis"]["highlights"][0]["quality"], reverse=True)
    sampled.extend(extras[:target])
    if manual and sum(clip["duration_ms"] for clip in manual) > duration:
        raise ValueError("The manually edited clips exceed the music length.")
    entries = [(None, row) for row in sampled] + [(dict(clip), None) for clip in manual]
    def source_order(pair):
        clip, item = pair
        if clip:
            return order.get(clip["media_id"], len(items)), clip["source_in_ms"]
        highlights = item["analysis"].get("highlights", [])
        return order[item["id"]], highlights[0]["start_ms"] if highlights else 0
    entries.sort(key=source_order)
    locked = iter(manual)
    entries = [(dict(next(locked)), None) if existing else (None, item) for existing, item in entries]
    fixed = sum(clip["duration_ms"] for clip in manual)
    minimum = min(400, max(100, duration // max(1, len(entries))))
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
            clip = make_clip(item, cut - cursor, strategy["transition"] if index else "cut", title)
            clip["motion"] = style == "Cinematic" and item["kind"] == "image"
            remaining -= 1
        clips.append(clip)
        cursor += clip["duration_ms"]
    if cursor < duration:
        clips[-1]["duration_ms"] += duration - cursor
    positions(clips)
    return {"schema_version": 1, "kind": "travel", "project_id": project["id"],
            "folders": project["folders"], "music": music, "duration_ms": duration,
            "style": style, "audio_analysis": features, "clips": clips, "snap": True, "omitted_media_ids": omitted,
            "render": {"width": 1920, "height": 1080, "fps": 30, "ambient": ambient}, "seed": seed}


def validate_film(film):
    if not isinstance(film.get("music"), dict) or not isinstance(film.get("render"), dict):
        raise ValueError("The film requires valid music and render settings.")
    start, end = trim_range(film["music"])
    if not isinstance(film["music"].get("path"), str) or not film["music"]["path"]:
        raise ValueError("The film requires a music file path.")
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
        if clip.get("kind") not in ("image", "video") or clip.get("fit") not in ("fit", "crop", "blur"):
            raise ValueError("Invalid clip media type or framing.")
        if clip.get("transition") not in ("cut", "soft") or not isinstance(clip.get("title", ""), str) or len(clip.get("title", "")) > 512:
            raise ValueError("Invalid title or transition.")
        if type(clip.get("duration_ms")) is not int or clip["duration_ms"] < math.ceil(1000 / fps):
            raise ValueError("A clip must last at least one output frame.")
        if clip["kind"] == "video":
            if any(type(clip.get(key)) is not int for key in ("source_in_ms", "source_out_ms")) or not (
                    0 <= clip["source_in_ms"] < clip["source_out_ms"]):
                raise ValueError("Video source ranges must have positive duration.")
    if positions(film["clips"]) != end - start:
        raise ValueError("The visual timeline must exactly fill the trimmed music range.")
    film["duration_ms"] = end - start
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


def framing(width, height, fit):
    scale = f"scale={width}:{height}:force_original_aspect_ratio="
    if fit == "crop":
        return f"{scale}increase,crop={width}:{height},setsar=1"
    if fit == "fit":
        return f"{scale}decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x162336,setsar=1"
    return (f"split[bg0][fg0];[bg0]{scale}increase,crop={width}:{height},boxblur=24:2,setsar=1[bg];"
            f"[fg0]{scale}decrease,setsar=1[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")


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


def render_film(film, target, work_root, report=lambda *args: None, preview=False):
    validate_film(film)
    settings = film["render"]
    width, height, fps = (settings[key] for key in ("width", "height", "fps"))
    if preview:
        width, height = 640, max(64, round(640 * height / width / 2) * 2)
    start, end = trim_range(film["music"])
    if end > audio_info(film["music"]["path"])["length_ms"] + 10:
        raise ValueError("The selected music file is shorter than the saved trim range.")
    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_root) as temp:
        folder = Path(temp)
        chunks, ambient_chunks = [], []
        prefix = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-threads", "2",
                  "-preset", "ultrafast" if preview else "veryfast", "-crf", "24" if preview else "19"]
        clips = film["clips"]
        for index, clip in enumerate(clips):
            report(index, len(clips) + 1, f"Rendering shot {index + 1} of {len(clips)}")
            check = lambda: report(index, len(clips) + 1, None)
            start_frame = round(clip["timeline_ms"] * fps / 1000)
            end_frame = round((clip["timeline_ms"] + clip["duration_ms"]) * fps / 1000)
            frames = max(1, end_frame - start_frame)
            seconds = frames / fps
            source = Path(clip["path"])
            if not source.is_file():
                raise ValueError(f"Relink the missing source {source.name} before rendering.")
            image = clip["kind"] == "image"
            if image:
                from .sampling import open_frame
                oriented = folder / "oriented.png"
                open_frame(source, "image").save(oriented)
                args = (["-i", str(oriented)] if clip.get("motion") else
                        ["-loop", "1", "-framerate", str(fps), "-i", str(oriented)])
            else:
                args = ["-ss", f"{clip['source_in_ms'] / 1000:.3f}", "-i", str(source)]
            effect = framing(width, height, clip["fit"])
            if image and clip.get("motion"):
                base = framing(width, height, clip["fit"])
                effect = (f"{base},zoompan=z='min(1.07,1+0.07*on/{max(1, frames)})':"
                          f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s={width}x{height}:fps={fps}")
            temporal = f"fps={fps},setpts=PTS-STARTPTS"
            if not image:
                available = min(seconds, (clip["source_out_ms"] - clip["source_in_ms"]) / 1000)
                temporal += f",trim=duration={max(1 / fps, available):.6f},tpad=stop_mode=clone:stop_duration={seconds:.6f}"
            filters = f"[0:v]{effect},{temporal},format=yuv420p"
            if clip["transition"] == "soft" and frames >= 7:
                filters += f",fade=t=in:d={min(.36, seconds / 4):.4f}:color=0x162336"
            if clip.get("title"):
                caption = folder / "title.png"
                caption_image(caption, clip["title"], width, height)
                args += ["-i", str(caption)]
                filters += "[shot];[shot][1:v]overlay=0:0:enable='lt(t,3.5)'"
            chunk = folder / f"shot-{index:06d}.mp4"
            ffmpeg([*args, "-filter_complex", filters + "[v]", "-map", "[v]", "-an", "-frames:v", str(frames),
                    *prefix, str(chunk)], check)
            chunks.append(chunk.name)
            if settings.get("ambient"):
                ambient = folder / f"sound-{index:06d}.wav"
                has_audio = not image and any(stream["codec_type"] == "audio" for stream in probe(source)["streams"])
                sound_input = (["-ss", f"{clip['source_in_ms'] / 1000:.3f}", "-i", str(source)] if has_audio
                               else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
                sound_filter = f"atrim=duration={available:.6f},apad" if has_audio else "anull"
                ffmpeg([*sound_input, "-vn", "-af", sound_filter, "-t", f"{seconds:.6f}", "-ar", "48000", "-ac", "2",
                        "-c:a", "pcm_s16le", str(ambient)], check)
                ambient_chunks.append(ambient.name)
        report(len(clips), len(clips) + 1, "Muxing the selected music")
        manifest = folder / "video.txt"
        manifest.write_text("".join(f"file '{name}'\n" for name in chunks), encoding="ascii")
        duration = (end - start) / 1000
        fade = min(.45, duration / 4)
        music_filter = f"afade=t=in:d={fade:.4f},afade=t=out:st={duration - fade:.4f}:d={fade:.4f}"
        args = ["-f", "concat", "-safe", "1", "-i", str(manifest), "-ss", f"{start / 1000:.3f}",
                "-i", film["music"]["path"]]
        maps = ["-map", "0:v:0", "-map", "1:a:0", "-af", music_filter]
        if ambient_chunks:
            sounds = folder / "ambient.txt"
            sounds.write_text("".join(f"file '{name}'\n" for name in ambient_chunks), encoding="ascii")
            args += ["-f", "concat", "-safe", "1", "-i", str(sounds)]
            maps = ["-map", "0:v:0", "-map", "[mix]", "-filter_complex",
                    f"[1:a:0]{music_filter}[music];[2:a:0]volume=0.20[ambient];"
                    "[music][ambient]amix=inputs=2:duration=first:normalize=0[mix]"]
        result = folder / "complete.mp4"
        ffmpeg([*args, *maps, "-t", f"{duration:.3f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(result)], lambda: report(len(clips), len(clips) + 1, None))
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
        try:
            shutil.copyfile(result, staged)
            staged.replace(target)
        finally:
            staged.unlink(missing_ok=True)
    return target


def preview_key(film):
    import json
    sources = [film["music"]["path"], *(clip["path"] for clip in film["clips"])]
    stamps = []
    for source in sources:
        stat = Path(source).stat()
        stamps.append((source, stat.st_size, stat.st_mtime_ns))
    return hashlib.sha256(json.dumps([film, stamps], sort_keys=True).encode()).hexdigest()[:24]
