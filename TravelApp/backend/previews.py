"""Lazy, project-scoped source previews."""

from pathlib import Path
from threading import BoundedSemaphore, Lock
from contextlib import nullcontext
from uuid import uuid4
import json

from .colors import COLOR_VERSION, FRAME_TAGS, OUTPUT_TAGS, display_photo, video_color, video_normalization, video_track
from .core import inside
from .film import ffmpeg
from .media import probe, signature

PREVIEW_LOCKS = tuple(Lock() for _ in range(16))
VIDEO_SLOTS = BoundedSemaphore(2)
PREVIEW_VERSION = 2


class PreviewPending(ValueError):
    pass


def indexed_source(store, project, media):
    scope = store.project(project)["folders"]
    with store.db() as db:
        row = db.execute("""SELECT media.* FROM media JOIN project_media ON media.id=project_media.media
                           WHERE project=? AND media.id=?""", (project, media)).fetchone()
    if row and any(inside(row["path"], root) for root in scope):
        item = {**dict(row), **json.loads(row["info"])}
        if item.get("kind") and Path(item["path"]).is_file():
            return item
    return None


def source_preview(store, item, proxy=False, prepare=True, checkpoint=lambda: None, low=False):
    source = Path(item["path"])
    stat = source.stat()
    revision = {**item, "size": stat.st_size, "mtime": stat.st_mtime_ns}
    kind = item["kind"]
    if kind == "video":
        metadata = probe(source)
        video = video_track(metadata)
        supported_audio = all(stream.get("codec_name") in ("aac", "mp3", "opus")
                              for stream in metadata["streams"] if stream["codec_type"] == "audio")
        if not low and not proxy and source.suffix.lower() == ".mp4" and supported_audio and video.get("codec_name") == "h264" and (
                video_color(video) == ("sdr", 1, 1, 1, "limited")):
            return source, "video/mp4"
    suffix = "jpg" if kind == "image" else "mp4"
    directory = store.cache / "source-previews"
    directory.mkdir(parents=True, exist_ok=True)
    version = (PREVIEW_VERSION, COLOR_VERSION, "low-160x90-v2") if low and kind == "video" else PREVIEW_VERSION
    target = directory / f"{signature(revision, version)}.{suffix}"
    if target.is_file():
        return target, "image/jpeg" if kind == "image" else "video/mp4"
    if not prepare:
        raise PreviewPending("This source preview is not ready. Open the media again.")
    lock = PREVIEW_LOCKS[int(target.stem[:2], 16) % len(PREVIEW_LOCKS)] if kind == "video" else nullcontext()
    with lock, VIDEO_SLOTS if kind == "video" else nullcontext():
        if not target.is_file():
            temporary = directory / f"{uuid4().hex}.{suffix}"
            try:
                if kind == "image":
                    image = display_photo(source)
                    image.thumbnail((1600, 1200))
                    image.save(temporary, "JPEG", quality=90)
                else:
                    color_filter, _ = video_normalization(video)
                    graph = ("scale=w='min(960,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:"
                             "force_divisible_by=2,setsar=1")
                    if low:
                        graph = ("scale=w='max(2,2*round(min(min(if(gte(dar,1),160,90),"
                                 "if(gte(dar,1),90,160)*dar),iw*sar)/2))':"
                                 "h='max(2,2*round(ow/dar/2))',setsar=1")
                    ffmpeg(["-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
                            "-vf", f"{color_filter},{graph},{FRAME_TAGS}",
                            "-c:v", "libx264", *OUTPUT_TAGS, "-threads", "2", "-preset", "ultrafast" if low else "veryfast", "-crf", "32" if low else "23",
                            "-c:a", "aac", "-movflags", "+faststart", str(temporary)], checkpoint)
                checkpoint()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
    return target, "image/jpeg" if kind == "image" else "video/mp4"
