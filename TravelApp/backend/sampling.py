import io
import json
import math
from collections import defaultdict
from itertools import zip_longest
from pathlib import Path
from subprocess import SubprocessError
from uuid import uuid4
from threading import BoundedSemaphore

import numpy as np
from PIL import Image, ImageOps

from .colors import display_photo, video_normalization, video_track
from .core import command, executable
from .media import chronology, probe, signature

ANALYSIS_VERSION = 2
THUMBNAIL_SLOTS = BoundedSemaphore(3)


def cached(store, item, module, version, compute, force=False):
    key = signature(item, version)
    if not force:
        with store.db() as db:
            row = db.execute("SELECT result FROM analysis WHERE media=? AND module=? AND signature=?",
                             (item["id"], module, key)).fetchone()
        if row:
            return json.loads(row["result"])
    result = compute()
    with store.db() as db:
        db.execute("INSERT OR REPLACE INTO analysis VALUES (?,?,?,?)",
                   (item["id"], module, key, json.dumps(result, allow_nan=False)))
    return result


def open_frame(path, kind, time_ms=0, resolution=360, display_color=False, end_ms=None):
    if kind == "image":
        if display_color:
            return display_photo(Path(path))
        with Image.open(path) as image:
            return ImageOps.exif_transpose(image).convert("RGB")
    scale = f"scale={resolution}:{resolution}:force_original_aspect_ratio=decrease:force_divisible_by=2"
    if display_color:
        try:
            normalize, _ = video_normalization(video_track(probe(path)))
        except ValueError:
            # Leave a representative thumbnail for sources that need an unsupported conversion.
            pass
        else:
            scale = normalize + "," + scale + ":in_color_matrix=bt709:out_color_matrix=bt601:in_range=limited:out_range=full,format=yuvj420p"
    data = command([executable("ffmpeg"), "-v", "error", "-ss", f"{time_ms / 1000:.3f}", "-i", str(path),
                    *(["-t", f"{(end_ms - time_ms) / 1000:.3f}"] if end_ms is not None else []),
                    "-frames:v", "1", "-vf", scale,
                    "-an", "-threads", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"], 30)
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB")


PICTURE_ROTATIONS = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def rotate_picture(image, degrees):
    return image.transpose(PICTURE_ROTATIONS[degrees]) if degrees else image


def thumbnail(store, item, time_ms=0, *, rotation=0, large=False):
    variant = ("thumbnail-v3-color", time_ms) if not rotation and not large else (
        "thumbnail-v4-book", time_ms, rotation, large)
    key = signature(item, variant)
    target = store.cache / "thumbnails" / f"{key}.jpg"
    if not target.is_file():
        if rotation:
            # The unrotated thumbnail already represents this exact frame.
            with Image.open(thumbnail(store, item, time_ms, large=large)) as original:
                image = rotate_picture(original, rotation)
        else:
            with THUMBNAIL_SLOTS:
                if target.is_file():
                    return target
                image = open_frame(item["path"], item["kind"], time_ms,
                                   resolution=1000 if large else 360, display_color=True)
        image.thumbnail((1000, 760) if large else (420, 300))
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{key}-{uuid4().hex}.tmp")
        try:
            image.save(temporary, "JPEG", quality=82)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


def metrics(image):
    small = ImageOps.grayscale(image).resize((160, 160))
    grey = np.asarray(small, dtype=np.float32)
    laplace = 4 * grey[1:-1, 1:-1] - grey[1:-1, 2:] - grey[1:-1, :-2] - grey[2:, 1:-1] - grey[:-2, 1:-1]
    sharpness = min(1.0, math.log1p(float(laplace.var())) / 8)
    clipped = float(np.mean((grey < 12) | (grey > 245)))
    exposure = max(0.0, 1 - abs(float(grey.mean()) - 128) / 160 - clipped * .45)
    hash_array = np.asarray(small.resize((9, 8)))
    bits = (hash_array[:, 1:] > hash_array[:, :-1]).ravel()
    hash_value = int.from_bytes(np.packbits(bits).tobytes(), "big")
    thirds = grey[38:122, 38:122]
    composition = min(1.0, float(thirds.std()) / 65)
    return {"sharpness": sharpness, "exposure": exposure, "composition": composition,
            "quality": .6 * sharpness + .3 * exposure + .1 * composition, "hash": f"{hash_value:016x}"}


def distance(a, b):
    return (int(a, 16) ^ int(b, 16)).bit_count()


def analyze(store, item, force=False, checkpoint=lambda: None):
    def measure():
        if item["kind"] == "image":
            image = open_frame(item["path"], "image")
            return {**metrics(image), "highlights": []}
        duration = item["duration_ms"]
        sample_times = np.unique(np.linspace(0, max(0, duration - min(550, duration // 3)),
                                             min(8, max(2, math.ceil(duration / 2500))), dtype=int))
        highlights, previous = [], None
        for time in sample_times:
            checkpoint()
            image = open_frame(item["path"], "video", int(time))
            score = metrics(image)
            surface = np.asarray(image.resize((48, 48)), dtype=np.float32)
            motion = float(np.abs(surface - previous).mean()) / 255 if previous is not None else 0
            start = max(0, int(time) - 650)
            end = min(duration, start + 4500)
            highlights.append({**score, "source_id": item["id"], "path": item["path"],
                               "start_ms": start, "end_ms": end, "frame_ms": int(time),
                               "duration_ms": end - start, "motion": motion, "scene_change": motion > .23,
                               "quality": .88 * score["quality"] + .12 * min(1, motion * 3),
                               "analysis_version": ANALYSIS_VERSION})
            previous = surface
        distinct = []
        for candidate in sorted(highlights, key=lambda x: x["quality"], reverse=True):
            if all(distance(candidate["hash"], seen["hash"]) > 5 and
                   abs(candidate["start_ms"] - seen["start_ms"]) > 700 for seen in distinct):
                distinct.append(candidate)
        return {**distinct[0], "highlights": distinct[:4]}
    return cached(store, item, "fast", ANALYSIS_VERSION, measure, force)


def analyze_library(store, items, force=False, report=lambda *args: None, *, start=0, total=None):
    result, errors = [], []
    total = total if total is not None else len(items)
    for index, item in enumerate(items, start):
        report(index, total, f"Analyzing {Path(item['path']).name}")
        try:
            analysis = analyze(store, item, force, lambda: report(index, total, None))
            result.append({**item, "analysis": analysis})
        except (ValueError, OSError, RuntimeError, SubprocessError, Image.DecompressionBombError) as error:
            errors.append({"path": item["path"], "error": str(error)})
    return result, errors


FOCUS_MIN_QUALITY = .25
FOCUS_MIN_EXPOSURE = .25
FOCUS_STRONG_MATCH = .50


def usable_focus(analysis):
    return analysis["quality"] >= FOCUS_MIN_QUALITY and analysis.get("exposure", 1) >= FOCUS_MIN_EXPOSURE


def focus_boost(scores, focus, covered=None):
    if not focus or not scores:
        return 0.
    covered = covered or {}
    relevance = max(scores.get(label, 0.) * (.82 + .18 / (1 + covered.get(label, 0)))
                    for label in focus["labels"])
    return .30 * focus["strength"] / 100 * relevance


def focus_candidates(items, focus):
    results = []
    for item in items:
        analysis = item["analysis"]
        evidence = {entry["frame_ms"]: entry for entry in item.get("focus_samples", [])}
        if not evidence:
            results.append(item)
            continue
        if item["kind"] == "image":
            results.append({**item, "focus_scores": evidence[0]["scores"] if usable_focus(analysis) else {}})
            continue
        highlights = [{**entry} for entry in analysis["highlights"]]
        for time, sample in evidence.items():
            if (not usable_focus(sample["metrics"]) or not focus_boost(sample["scores"], focus) or
                    any(abs(time - entry["frame_ms"]) <= 700 for entry in highlights)):
                continue
            start = max(0, time - 650)
            end = min(item["duration_ms"], start + 4500)
            highlights.append({**sample["metrics"], "start_ms": start, "end_ms": end, "frame_ms": time})

        for highlight in highlights:
            sample = evidence.get(highlight["frame_ms"])
            highlight["focus_scores"] = sample["scores"] if sample and usable_focus(highlight) else {}
        highlights.sort(key=lambda entry: entry["quality"] + focus_boost(entry["focus_scores"], focus), reverse=True)
        best = highlights[0]
        results.append({**item, "focus_scores": best["focus_scores"],
                        "analysis": {**analysis, **best, "highlights": highlights}})
    return results


def select(items, count, policy="film", preferences=None, seed=0, focus=None):
    if not items:
        return []
    from .smart import semantic_duplicate

    preferences = preferences or {}
    pinned = set(preferences.get("pinned", []))
    excluded = set(preferences.get("excluded", []))
    if focus and not any(focus_boost(item.get("focus_scores"), focus) for item in items if item["id"] not in excluded):
        focus = None
    count = max(1, count)
    selected = [item for item in items if item["id"] in pinned - excluded]
    groups = defaultdict(list)
    for item in items:
        if item["id"] not in excluded | pinned:
            groups[item["day"], item["event"]].append(item)
    def priority(item):
        analysis = item["analysis"]
        value = analysis["quality"]
        if policy == "book":
            value += .17 * analysis["composition"] + .12 * min(1, item["width"] * item["height"] / 8_000_000)
            value += .25 if item["kind"] == "image" else -.25
        elif item["kind"] == "video":
            value += .13
        if seed:
            value += np.random.default_rng((int(item["id"][:12], 16) + seed) % (2**63)).uniform(0, .19)
        return value

    for group in groups.values():
        group.sort(key=priority, reverse=True)
    ordered_groups = list(groups.values())
    slots = count - len(selected)
    if not focus and 0 < slots < len(ordered_groups):
        if slots == 1:
            sampled = [len(ordered_groups) // 2]
        else:
            sampled = [round(index * (len(ordered_groups) - 1) / (slots - 1)) for index in range(slots)]
        selected_groups = set(sampled)
        ordered_groups = [ordered_groups[index] for index in sampled] + [
            group for index, group in enumerate(ordered_groups) if index not in selected_groups]
    covered = defaultdict(int)
    def note_subjects(item):
        for label, score in item.get("focus_scores", {}).items():
            if score >= FOCUS_STRONG_MATCH:
                covered[label] += 1

    def focused_rounds():
        base = {item["id"]: priority(item) for group in ordered_groups for item in group}

        def ranked(item):
            return base[item["id"]] + focus_boost(item.get("focus_scores"), focus, covered)

        for item in selected:
            note_subjects(item)
        active = ordered_groups
        while active and len(selected) < count:
            contenders = list(active)
            active = []
            while contenders and len(selected) < count:
                leaders = [max(group, key=ranked) for group in contenders]
                winner = max(range(len(contenders)), key=lambda index: ranked(leaders[index]))
                group = contenders.pop(winner)
                item = leaders[winner]
                group.remove(item)
                if group:
                    active.append(group)
                yield (item,)

    deferred = []
    rounds = focused_rounds() if focus else zip_longest(*ordered_groups)
    for round_items in rounds:
        for item in round_items:
            if item is None or len(selected) >= count:
                continue
            duplicate = any((distance(item["analysis"]["hash"], other["analysis"]["hash"]) <= 5 or
                             semantic_duplicate(item, other)) for other in selected
                            if item["day"] == other["day"] and item["event"] == other["event"])
            if duplicate:
                deferred.append(item)
            else:
                selected.append(item)
                if focus:
                    note_subjects(item)
    if policy == "film" and len(selected) < count:
        selected.extend(deferred[:count - len(selected)])
    return sorted(selected, key=chronology)
