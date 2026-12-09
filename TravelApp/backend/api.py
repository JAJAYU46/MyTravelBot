import io
import json
import os
import re
import subprocess
from pathlib import Path

from fastapi import FastAPI, Request
from PIL import Image
from starlette.concurrency import run_in_threadpool
from uuid import uuid4
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .colors import video_track
from .core import ROOT, Store, atomic_json, config, executable, inside
from .film import audio_info, music_features
from .jobs import Jobs
from .media import branches, correction, duration_of, media_rows, probe, signature
from .sampling import ANALYSIS_VERSION, thumbnail
from .previews import PreviewPending, indexed_source, source_preview
from .overlays import ASSET_FOLDER, MAX_IMAGE_BYTES, import_image, raster_overlay, validate_overlay
from .studio import Studio


LOGO_TYPES = {".png": ("PNG", "image/png"), ".jpg": ("JPEG", "image/jpeg"),
              ".jpeg": ("JPEG", "image/jpeg"), ".webp": ("WEBP", "image/webp")}


def configured_logo():
    try:
        value = config().get("LogoIcon")
        if not isinstance(value, str) or not value.strip() or ":" in value:
            return None
        relative = Path(value)
        if relative.anchor or ".." in relative.parts:
            return None
        icon_root = ROOT / "data" / "MyIcons"
        source = (ROOT / relative).resolve(strict=True)
        if not source.is_relative_to(icon_root) or not source.is_file():
            return None
        image_type = LOGO_TYPES.get(source.suffix.lower())
        if image_type is None:
            return None
        with Image.open(source, formats=[image_type[0]]) as image:
            image.verify()
        return source, image_type[1]
    except (OSError, ValueError, RuntimeError, SyntaxError, AttributeError, Image.DecompressionBombError):
        return None


def create_app(store=None):
    store = store or Store()
    studio = Studio(store)
    jobs = Jobs(store, studio.task)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    dist = ROOT / "frontend" / "dist"

    @app.middleware("http")
    async def local_only(request, call_next):
        host = request.headers.get("host", "")
        if not re.fullmatch(r"(127\.0\.0\.1|localhost|testserver)(:\d{1,5})?", host):
            return JSONResponse({"detail": "TravelApp only accepts local requests."}, status_code=403)
        origin = request.headers.get("origin")
        if (origin and origin != f"http://{host}") or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "TravelApp only accepts same-origin requests."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    @app.exception_handler(OSError)
    @app.exception_handler(KeyError)
    @app.exception_handler(TypeError)
    async def friendly_error(request, error):
        return JSONResponse({"detail": str(error) or "Invalid request."}, status_code=400)

    @app.get("/")
    def index():
        return FileResponse(dist / "index.html") if (dist / "index.html").exists() else JSONResponse(
            {"detail": "Build the frontend with npm --prefix frontend run build."}, status_code=503)

    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist), name="assets")

    library_quality = store.data / "library-preview-quality.json"

    @app.put("/api/preferences/library-low-quality")
    def set_library_quality(body: dict):
        low = body.get("low")
        if type(low) is not bool:
            raise ValueError("Low Quality must be on or off.")
        atomic_json(library_quality, low)
        return {"low": low}

    @app.get("/api/sidebar-logo")
    def sidebar_logo():
        logo = configured_logo()
        if logo:
            path, mime = logo
            return FileResponse(path, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        return JSONResponse({"detail": "No sidebar logo is available."}, status_code=404)

    @app.get("/api/status")
    def status():
        try:
            low = json.loads(library_quality.read_text(encoding="utf-8")) is True
        except (OSError, ValueError):
            low = False
        return {"source": str(store.source), "output": str(store.output), "library_low_quality": low,
                "logo_url": "/api/sidebar-logo" if configured_logo() else None,
                "tools": {name: bool(executable(name, required=False)) for name in ("ffmpeg", "ffprobe", "exiftool")}}

    @app.get("/api/projects")
    def projects():
        with store.db() as db:
            return [dict(row) for row in db.execute("SELECT id,name,updated FROM projects ORDER BY updated DESC,rowid DESC")]

    @app.post("/api/projects")
    def new_project(body: dict):
        return store.project(name=body.get("name"), folders=body.get("folders"))

    @app.post("/api/import")
    def import_project(body: dict):
        project, edit = studio.import_edit(body["path"], body.get("project"))
        return {"project": project, "edit": edit}

    @app.get("/api/projects/{project}")
    def get_project(project: str):
        return store.project(project)

    @app.patch("/api/projects/{project}")
    def update_project(project: str, body: dict):
        return store.project(project, name=body.get("name"), folders=body.get("folders"), settings=body.get("settings"))

    @app.post("/api/projects/{project}/duplicate")
    def duplicate(project: str, body: dict):
        with studio.lock:
            return store.duplicate(project, body.get("name"))

    @app.delete("/api/projects/{project}")
    def delete_project(project: str):
        store.project(project)
        with jobs.lock:
            if any(job["project"] == project and job["status"] in ("running", "queued", "cancelling")
                   for job in jobs.jobs.values()):
                raise ValueError("Finish or cancel the active processing job before deleting this project.")
            with store.db() as db:
                db.execute("DELETE FROM projects WHERE id=?", (project,))
            for kind in ("travel", "book"):
                store.edit_path(project, kind).unlink(missing_ok=True)
        return {"deleted": True}

    @app.get("/api/tree")
    def tree(path: str | None = None):
        return branches(store, path or store.source)

    @app.get("/api/projects/{project}/media")
    def get_media(project: str):
        rows = media_rows(store, project)
        with store.db() as db:
            fast = {row["media"]: row for row in db.execute("""SELECT analysis.* FROM analysis JOIN project_media
                ON analysis.media=project_media.media WHERE project=? AND module='fast'""", (project,))}
        for item in rows:
            record = fast.get(item["id"])
            if item.get("kind") == "video" and record and record["signature"] == signature(item, ANALYSIS_VERSION):
                item["representative_ms"] = json.loads(record["result"]).get("frame_ms")
        return rows

    @app.get("/api/projects/{project}/missing")
    def missing(project: str):
        return studio.missing(project)

    @app.patch("/api/projects/{project}/media/{media}")
    def correct_time(project: str, media: str, body: dict):
        correction(store, project, media, body.get("value"))
        return {"updated": True}

    @app.get("/api/projects/{project}/thumbnail/{media}")
    def get_thumbnail(project: str, media: str, t: int = 0, rotation: int = 0, large: bool = False, exact: bool = False):
        if rotation not in (0, 90, 180, 270):
            raise ValueError("Choose a multiple of 90 degrees.")
        state = store.project(project)
        with store.db() as db:
            record = db.execute("""SELECT media.* FROM media JOIN project_media ON project_media.media=media.id
                                  WHERE project_media.project=? AND media.id=?""", (project, media)).fetchone()
        row = None
        if record and Path(record["path"]).is_file() and any(inside(record["path"], root) for root in state["folders"]):
            candidate = {**dict(record), **json.loads(record["info"])}
            row = candidate if candidate.get("kind") else None
        row = row or studio.media_reference(project, media)
        if not row:
            return JSONResponse({"detail": "Source media is missing. Scan or relink the folder."}, status_code=404)
        t = max(0, t)
        stat = Path(row["path"]).stat()
        row.update(size=stat.st_size, mtime=stat.st_mtime_ns)
        if exact and "duration_ms" in row and t >= row["duration_ms"]:
            raise ValueError("This frame is outside the current source video.")
        if not exact and "duration_ms" in row:
            t = min(t, max(0, row["duration_ms"] - 100))
        return FileResponse(thumbnail(store, row, t, rotation=rotation, large=large), media_type="image/jpeg")

    @app.get("/api/projects/{project}/source-duration/{media}")
    def source_duration(project: str, media: str):
        item = indexed_source(store, project, media) or studio.media_reference(project, media)
        if not item or item["kind"] != "video":
            return JSONResponse({"detail": "This video is unavailable."}, status_code=404)
        path = Path(item["path"])
        stat = path.stat()
        if item.get("duration_ms") and (item["size"], item["mtime"]) == (stat.st_size, stat.st_mtime_ns):
            length = item["duration_ms"]
        else:
            metadata = probe(path)
            length = int(1000 * duration_of(metadata, video_track(metadata)))
        return JSONResponse({"duration_ms": length}, headers={"Cache-Control": "no-store"})

    @app.post("/api/projects/{project}/source-preview/{media}")
    def prepare_source_preview(project: str, media: str, proxy: bool = False, low: bool = False):
        item = indexed_source(store, project, media)
        if item is None:
            return JSONResponse({"detail": "This source is outside the active project or unavailable."}, status_code=404)
        try:
            source_preview(store, item, proxy, prepare=item["kind"] == "image", low=low)
        except PreviewPending:
            return {"job": jobs.start(project, "source-preview", {"media": media, "proxy": proxy, "low": low})["id"]}
        return {"url": f"/api/projects/{project}/source-preview/{media}?proxy={str(proxy).lower()}&low={str(low).lower()}"}

    @app.get("/api/projects/{project}/source-preview/{media}")
    def serve_source_preview(project: str, media: str, proxy: bool = False, low: bool = False):
        item = indexed_source(store, project, media)
        if item is None:
            return JSONResponse({"detail": "This source is outside the active project or unavailable."}, status_code=404)
        path, mime = source_preview(store, item, proxy, prepare=False, low=low)
        return FileResponse(path, media_type=mime)

    def soundtrack(project, path, display_name=None):
        store.project(project)
        path = Path(path).expanduser()
        if not path.is_absolute():
            path = ROOT / path
        track = audio_info(path)
        waveform = music_features(track["path"], 0, track["length_ms"], waveform=True)
        result = {**track, "waveform": waveform, "start_ms": 0, "end_ms": track["length_ms"]}
        if display_name:
            result["display_name"] = display_name
        store.project(project, settings={"music_path": track["path"], "soundtrack_draft": result})
        return result

    @app.post("/api/projects/{project}/music")
    def music(project: str, body: dict):
        return soundtrack(project, body["path"])

    @app.post("/api/projects/{project}/music/import")
    async def import_music(project: str, name: str, request: Request):
        store.project(project)
        name = name.replace("\\", "/").rsplit("/", 1)[-1]
        extension = Path(name).suffix.lower()
        if extension not in {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".opus"}:
            raise ValueError("Choose an MP3, WAV, M4A, FLAC, AAC, Ogg, or Opus file.")
        folder = store.data / "music-assets"
        folder.mkdir(parents=True, exist_ok=True)
        destination = store.protect(folder / f"{uuid4().hex}{extension}")
        try:
            size = 0
            with destination.open("xb") as output:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > 512 * 1024 * 1024:
                        raise ValueError("Browser import supports soundtracks up to 512 MB. Enter a path for larger files.")
                    output.write(chunk)
            return await run_in_threadpool(soundtrack, project, destination, name)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise

    @app.get("/api/projects/{project}/audio")
    def audio(project: str):
        settings = store.project(project)["settings"]
        source = settings.get("soundtrack_draft", {}).get("path") or settings.get("music_path")
        if not source or not Path(source).is_file():
            return JSONResponse({"detail": "Choose an existing music file."}, status_code=404)
        return FileResponse(source)

    @app.post("/api/projects/{project}/overlay-assets")
    async def overlay_upload(project: str, request: Request):
        store.project(project)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_IMAGE_BYTES:
                raise ValueError("Overlay images can be at most 32 MB.")
            data.extend(chunk)
        asset = await run_in_threadpool(import_image, store.data / ASSET_FOLDER, data)
        return {"asset": asset}

    @app.post("/api/projects/{project}/overlay-raster")
    def overlay_raster(project: str, body: dict):
        store.project(project)
        width, height = body["width"], body["height"]
        if type(width) is not int or type(height) is not int or not (64 <= width <= 3840 and 64 <= height <= 2160):
            raise ValueError("Invalid overlay canvas dimensions.")
        item = body["overlay"]
        validate_overlay(item, 86_400_000)
        output = io.BytesIO()
        raster_overlay(item, width / height, store.data / ASSET_FOLDER).save(output, format="PNG")
        return Response(output.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.get("/api/projects/{project}/edits/{kind}")
    def get_edit(project: str, kind: str):
        return studio.load(project, kind)

    @app.put("/api/projects/{project}/edits/{kind}")
    def save_edit(project: str, kind: str, body: dict):
        if kind != body["edit"].get("kind"):
            raise ValueError("The edit format does not match the requested project type.")
        return studio.save(project, body["edit"], body.get("destination"),
                           sync_soundtrack=body.get("sync_soundtrack") is True)

    @app.post("/api/projects/{project}/relink")
    def relink(project: str, body: dict):
        with studio.lock:
            return studio.relink(project, body["old_root"], body["new_root"])

    @app.get("/api/projects/{project}/exports")
    def exports(project: str):
        with store.db() as db:
            return [dict(row) for row in db.execute("SELECT * FROM exports WHERE project=? ORDER BY id DESC", (project,))]

    @app.post("/api/projects/{project}/exports/open")
    def open_output(project: str, body: dict):
        with store.db() as db:
            row = db.execute("SELECT path FROM exports WHERE project=? AND id=?", (project, body.get("id"))).fetchone()
        folder = Path(row["path"]).parent if row else store.output
        if not folder.is_dir():
            raise ValueError("This export folder has moved or was removed.")
        if os.name == "nt":
            os.startfile(folder)
        else:
            subprocess.Popen(["open" if os.sys.platform == "darwin" else "xdg-open", str(folder)])
        return {"opened": True}

    @app.get("/api/projects/{project}/jobs")
    def recent_jobs(project: str):
        with jobs.lock:
            return [{key: value for key, value in job.items() if key != "result"}
                    for job in jobs.jobs.values() if job["project"] == project and job["action"] != "source-preview"]

    @app.post("/api/projects/{project}/jobs/{action}")
    def start_job(project: str, action: str, body: dict):
        store.project(project)
        if action not in {"scan", "analyze", "film", "book", "preview", "export", "change-audio"}:
            raise ValueError("Unsupported processing action.")
        return jobs.start(project, action, body)

    @app.get("/api/jobs/{job}")
    def get_job(job: str):
        return jobs.get(job)

    @app.post("/api/jobs/{job}/cancel")
    def cancel_job(job: str):
        return jobs.cancel(job)

    @app.get("/api/preview/{key}")
    def preview(key: str):
        if not re.fullmatch(r"[0-9a-f]{24}", key):
            raise ValueError("Invalid preview reference.")
        target = store.cache / "previews" / f"{key}.mp4"
        return FileResponse(target, media_type="video/mp4") if target.is_file() else JSONResponse(
            {"detail": "Render a preview first."}, status_code=404)

    return app
