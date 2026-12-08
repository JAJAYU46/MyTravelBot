import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from subprocess import SubprocessError
from uuid import NAMESPACE_URL, uuid5

from PIL import ExifTags, Image

from .core import canon, command, executable, inside

EXTENSIONS = {".jpg", ".jpeg", ".png", ".mp4", ".mov", ".webm", ".webp", ".heic"}
METADATA_VERSION = 2
EXIF_DATE = re.compile(r"^(\d{4}):(\d\d):(\d\d)[ T]")


def timestamp(value, source, confidence, timezone_hint=None):
    if not isinstance(value, str) or not re.search(r"[T ]\d{2}:\d{2}", value.strip()):
        return None
    text = EXIF_DATE.sub(r"\1-\2-\3T", value.strip())
    text = re.sub(r" ?UTC$", "+00:00", text)
    try:
        date = datetime.fromisoformat(text)
        if date.tzinfo is None and timezone_hint:
            date = datetime.fromisoformat(text + timezone_hint)
    except ValueError:
        return None
    return {
        "value": date.isoformat(), "source": source, "confidence": confidence,
        "utc": date.astimezone(timezone.utc).isoformat() if date.tzinfo else None
    }


def is_instagram(path, tags):
    return bool(re.search(r"(^|[\W_])(ig|instagram|reels?)([\W_]|\d|$)", str(path), re.I)
                or any("instagram" in str(value).lower() for value in tags.values()))


def gps_coordinates(exif):
    try:
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
        coordinates = []
        for key, ref in ((2, 1), (4, 3)):
            degrees, minutes, seconds = gps[key]
            sign = -1 if gps[ref] in ("S", "W", b"S", b"W") else 1
            coordinates.append(sign * (float(degrees) + float(minutes) / 60 + float(seconds) / 3600))
        return coordinates
    except (ValueError, KeyError, TypeError, ZeroDivisionError):
        return None


def probe(path):
    binary = executable("ffprobe", required=False)
    if binary:
        return json.loads(command([binary, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], 30))
    try:
        import av
    except ImportError:
        executable("ffprobe")
    with av.open(str(path)) as container:
        streams = []
        for stream in container.streams:
            item = {"codec_type": stream.type, "codec_name": getattr(stream.codec_context, "name", None),
                    "tags": stream.metadata}
            if stream.duration is not None:
                item["duration"] = float(stream.duration * stream.time_base)
            if stream.type == "video":
                codec = stream.codec_context
                item.update(width=stream.width, height=stream.height,
                            pix_fmt=codec.format.name if codec.format else None,
                            color_primaries=codec.color_primaries, color_transfer=codec.color_trc,
                            color_space=codec.colorspace, color_range=codec.color_range,
                            codec_tag_string=codec.codec_tag,
                            avg_frame_rate=str(stream.average_rate or 0), nb_frames=stream.frames,
                            disposition={"attached_pic": int(bool(stream.disposition & stream.disposition.attached_pic))})
                if hasattr(stream, "get_display_rotation"):
                    rotation = stream.get_display_rotation()
                    if rotation:
                        item["side_data_list"] = [{"rotation": rotation}]
            streams.append(item)
        return {"streams": streams, "format": {"tags": container.metadata,
                   "duration": container.duration / av.time_base if container.duration else 0}}


def duration_of(data, stream=None):
    for source in (stream or {}, data.get("format", {})):
        try:
            duration = float(source.get("duration"))
            if math.isfinite(duration) and duration > 0:
                return duration
        except (ValueError, TypeError):
            pass
    return 0


def publication_index(sidecar):
    try:
        with sidecar.open(encoding="utf-8-sig") as file:
            stack = [json.load(file)]
    except (OSError, ValueError):
        return {}
    result = {}
    while stack:
        entry = stack.pop()
        if isinstance(entry, list):
            stack.extend(entry)
        elif isinstance(entry, dict):
            uri = entry.get("uri") or entry.get("filename")
            epoch = entry.get("creation_timestamp") or entry.get("taken_at_timestamp")
            if isinstance(uri, str) and isinstance(epoch, (int, float)):
                try:
                    result[Path(uri).name.casefold()] = datetime.fromtimestamp(epoch, timezone.utc).isoformat()
                except (OverflowError, ValueError, OSError):
                    pass
            stack.extend(entry.values())
    return result


def instagram_publications(path, indexes):
    published = None
    for name in ("instagram.json", "instagram-export.json", "posts_1.json", "reels.json", path.name + ".json"):
        sidecar = path.parent / name
        if sidecar not in indexes:
            indexes[sidecar] = publication_index(sidecar)
        published = indexes[sidecar].get(path.name.casefold(), published)
    return published


def inspect(path, stat):
    info = {"kind": None, "capture": None, "timestamps": {}, "gps": None}
    times = info["timestamps"]
    times["filesystem_modified"] = timestamp(datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                                            "filesystem_modified", "low")
    created = getattr(stat, "st_birthtime", stat.st_ctime if os.name == "nt" else None)
    if created is not None:
        times["filesystem_created"] = timestamp(datetime.fromtimestamp(created, timezone.utc).isoformat(),
                                               "filesystem_created", "low")
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            extra = exif.get_ifd(ExifTags.IFD.Exif)
            orientation = exif.get(274, 1)
            width, height = image.size if orientation < 5 else image.size[::-1]
            info.update(kind="image", width=width, height=height, orientation=orientation, codec=image.format,
                        camera={"make": exif.get(271), "model": exif.get(272)}, gps=gps_coordinates(exif))
            times["recorded"] = timestamp(extra.get(36867, exif.get(36867)), "exif_original", "high",
                                          extra.get(36881, exif.get(36881)))
            times["metadata_created"] = timestamp(extra.get(36868), "exif_digitized", "low", extra.get(36882))
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        info["kind"] = None
    if info["kind"] is None:
        data = probe(path)
        stream = next((s for s in data.get("streams", []) if s["codec_type"] == "video"
                       and not s.get("disposition", {}).get("attached_pic")), None)
        duration = duration_of(data, stream)
        if not stream or not duration:
            raise ValueError("No readable photo or timed video track.")
        tags = {**stream.get("tags", {}), **data.get("format", {}).get("tags", {})}
        rotation = next((item["rotation"] for item in stream.get("side_data_list", []) if "rotation" in item),
                        tags.get("rotate", 0))
        width, height = stream["width"], stream["height"]
        if round(float(rotation)) % 180 == 90:
            width, height = height, width
        gps = re.match(r"([+-]\d+\.\d+)([+-]\d+\.\d+)", tags.get("com.apple.quicktime.location.ISO6709", "")
                       or tags.get("location", ""))
        info.update(kind="video", width=width, height=height, duration_ms=round(duration * 1000),
                    fps=stream.get("avg_frame_rate"), orientation=rotation, codec=stream.get("codec_name"),
                    has_audio=any(s["codec_type"] == "audio" for s in data["streams"]),
                    camera={key: tags.get("com.apple.quicktime." + key) for key in ("make", "model")},
                    gps=list(map(float, gps.groups())) if gps else None)
        times["metadata_created"] = timestamp(tags.get("creation_time"), "container_created", "low")
        times["recorded"] = timestamp(tags.get("com.apple.quicktime.creationdate") or tags.get("date"),
                                      "quicktime_recorded", "high")
        if not is_instagram(path, tags) and not times["recorded"] and not tags.get("encoder"):
            times["recorded"] = timestamp(tags.get("creation_time"), "quicktime_creation", "medium")
        if tags.get("encoder") or is_instagram(path, tags):
            times["exported"] = timestamp(tags.get("encoded_date"), "encoded_date", "low")
    if executable("exiftool", required=False):
        try:
            extra = json.loads(command([executable("exiftool"), "-j", "-n", "-DateTimeOriginal", "-OffsetTimeOriginal",
                                        "-GPSLatitude", "-GPSLongitude", "-Make", "-Model", str(path)], 15))[0]
            if not times.get("recorded") and (info["kind"] == "image" or not is_instagram(path, tags)):
                times["recorded"] = timestamp(extra.get("DateTimeOriginal"), "exiftool_original", "high",
                                              extra.get("OffsetTimeOriginal"))
            if all(key in extra for key in ("GPSLatitude", "GPSLongitude")):
                info["gps"] = [extra["GPSLatitude"], extra["GPSLongitude"]]
            info["camera"].update({key.lower(): extra[key] for key in ("Make", "Model") if key in extra})
        except (OSError, ValueError, IndexError, SubprocessError):
            pass
    match = re.fullmatch(r"(?:IMG|VID|PXL)[_-](20\d{6})[_-](\d{6})(?:[_.-].*)?", path.stem, re.I)
    if match:
        date, clock = match.groups()
        times["filename"] = timestamp(f"{date[:4]}-{date[4:6]}-{date[6:]}T{clock[:2]}:{clock[2:4]}:{clock[4:]}",
                                      "camera_filename", "medium")
    info["capture"] = times.get("recorded") or times.get("filename")
    return info


def branches(store, root, visited=None):
    root = Path(root).expanduser()
    visited = set() if visited is None else visited
    real = canon(root)
    if not root.is_dir() or real in visited or any(inside(root, directory) for directory in store.generated):
        return None
    visited.add(real)
    try:
        children = sorted(root.iterdir(), key=lambda path: path.name.casefold())
    except OSError:
        children = []
    return {"path": str(root.resolve()), "name": root.name or str(root),
            "children": [branch for child in children
                         if child.is_dir() and not child.is_symlink() and inside(child, root)
                         and (branch := branches(store, child, visited)) is not None]}


def scan(store, project_id, report=lambda *args: None):
    roots = store.project(project_id)["folders"]
    files = {}
    missing_roots = []
    for root in roots:
        report(0, 1, f"Discovering files in {Path(root).name}")
        visited = set()
        if not Path(root).is_dir():
            missing_roots.append(root)
            continue
        def inaccessible(error):
            missing_roots.append(str(error.filename or root))
        for folder, directories, entries in os.walk(root, onerror=inaccessible):
            real = canon(folder)
            if len(visited) % 100 == 0:
                report(0, 1, None)
            if real in visited:
                directories.clear()
                continue
            visited.add(real)
            directories[:] = [name for name in directories if not Path(folder, name).is_symlink()
                              and inside(Path(folder, name), root)
                              and not any(inside(Path(folder, name), directory) for directory in store.generated)]
            for entry in entries:
                path = Path(folder, entry)
                if path.suffix.lower() in EXTENSIONS and inside(path, root):
                    files[canon(path)] = path
    results = {"new": 0, "changed": 0, "reused": 0, "errors": [], "unavailable_folders": missing_roots}
    seen, sidecars = [], {}
    for index, (identity, path) in enumerate(sorted(files.items())):
        report(index, len(files), f"Scanning {path.name}")
        try:
            stat = path.stat()
            with store.db() as db:
                old = db.execute("SELECT * FROM media WHERE id=?", (uuid5(NAMESPACE_URL, identity).hex,)).fetchone()
            media_id = uuid5(NAMESPACE_URL, identity).hex
            if old and not json.loads(old["info"]).get("error") and (old["mtime"], old["size"], old["version"]) == (
                    stat.st_mtime_ns, stat.st_size, METADATA_VERSION):
                info = json.loads(old["info"])
                results["reused"] += 1
            else:
                try:
                    info = inspect(path, stat)
                except (ValueError, OSError, RuntimeError, TypeError, SubprocessError) as error:
                    results["errors"].append({"path": str(path), "error": str(error)})
                    info = {"kind": None, "capture": None, "error": str(error), "timestamps": {}}
                results["changed" if old else "new"] += 1
            publication = instagram_publications(path, sidecars)
            info["timestamps"]["published"] = timestamp(publication, "instagram_publication", "low")
            capture = info["timestamps"].get("recorded") or info["timestamps"].get("filename")
            info["capture"] = capture
            if publication and capture and capture["source"] in ("quicktime_creation", "camera_filename"):
                info["capture"] = None
            with store.db() as db:
                db.execute("""INSERT INTO media(id,path,size,mtime,version,info,missing) VALUES (?,?,?,?,?,?,0)
                    ON CONFLICT(id) DO UPDATE SET size=excluded.size,mtime=excluded.mtime,
                    path=excluded.path,version=excluded.version,info=excluded.info,missing=0""",
                    (media_id, str(path.resolve()), stat.st_size, stat.st_mtime_ns, METADATA_VERSION, json.dumps(info)))
            seen.append(media_id)
        except OSError as error:
            results["errors"].append({"path": str(path), "error": str(error)})
    report(len(files), len(files), "Updating the project timeline")
    with store.db() as db:
        previous = db.execute("""SELECT media.id,media.path FROM project_media
                                 JOIN media ON media.id=project_media.media WHERE project=?""", (project_id,)).fetchall()
        for row in previous:
            if canon(row["path"]) not in files and any(inside(row["path"], root) for root in roots):
                if not Path(row["path"]).is_file():
                    db.execute("UPDATE media SET missing=1 WHERE id=?", (row["id"],))
                seen.append(row["id"])
        if store.project(project_id)["folders"] != roots:
            raise ValueError("Source folders changed while scanning. Scan again.")
        db.execute("DELETE FROM project_media WHERE project=?", (project_id,))
        db.executemany("INSERT INTO project_media VALUES (?,?)", [(project_id, media_id) for media_id in seen])
    return results


def media_rows(store, project_id):
    project = store.project(project_id)
    with store.db() as db:
        records = db.execute("""SELECT media.* FROM media JOIN project_media ON media.id=project_media.media
                                WHERE project=?""", (project_id,)).fetchall()
    result = []
    for row in records:
        if not any(inside(row["path"], root) for root in project["folders"]):
            continue
        item = {**dict(row), **json.loads(row["info"])}
        item.pop("info")
        if item["manual"]:
            item["capture"] = timestamp(item["manual"], "manual", "verified")
        item["event"] = Path(item["path"]).parent.name
        capture = item["capture"]
        item["day"] = capture["value"][:10] if capture else None
        item["missing"] = bool(item["missing"] or not Path(item["path"]).is_file())
        result.append(item)
    return sorted(result, key=chronology)


def chronology(item):
    capture = item.get("capture")
    return (capture is None, (capture["utc"] or capture["value"]) if capture else "", item["path"])


def correction(store, project_id, media_id, value):
    if value and not timestamp(value, "manual", "verified"):
        raise ValueError("Enter a valid ISO date and time, optionally with a timezone offset.")
    if media_id not in {row["id"] for row in media_rows(store, project_id)}:
        raise ValueError("Media is outside the project scope.")
    with store.db() as db:
        db.execute("UPDATE media SET manual=? WHERE id=?", (value or None, media_id))


def signature(media, version):
    identity = (media["id"], media["size"], media["mtime"], media.get("version"), version)
    return hashlib.sha256(repr(identity).encode()).hexdigest()[:24]
