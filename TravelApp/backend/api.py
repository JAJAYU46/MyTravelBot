import json
import os
import re
import subprocess
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .core import ROOT, Store, executable, inside
from .film import audio_info, music_features
from .jobs import Jobs
from .media import branches, correction, media_rows
from .sampling import thumbnail
from .studio import Studio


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

    @app.get("/api/status")
    def status():
        return {"source": str(store.source), "output": str(store.output),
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
        return media_rows(store, project)

    @app.get("/api/projects/{project}/missing")
    def missing(project: str):
        return studio.missing(project)

    @app.patch("/api/projects/{project}/media/{media}")
    def correct_time(project: str, media: str, body: dict):
        correction(store, project, media, body.get("value"))
        return {"updated": True}

    @app.get("/api/projects/{project}/thumbnail/{media}")
    def get_thumbnail(project: str, media: str, t: int = 0):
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
        if "duration_ms" in row:
            t = min(t, max(0, row["duration_ms"] - 100))
        return FileResponse(thumbnail(store, row, t), media_type="image/jpeg")

    @app.post("/api/projects/{project}/music")
    def music(project: str, body: dict):
        store.project(project)
        track = audio_info(body["path"])
        waveform = music_features(track["path"], 0, track["length_ms"], waveform=True)
        store.project(project, settings={"music_path": track["path"]})
        return {**track, "waveform": waveform, "start_ms": 0, "end_ms": track["length_ms"]}

    @app.get("/api/projects/{project}/audio")
    def audio(project: str):
        source = store.project(project)["settings"].get("music_path")
        if not source or not Path(source).is_file():
            return JSONResponse({"detail": "Choose an existing music file."}, status_code=404)
        return FileResponse(source)

    @app.get("/api/projects/{project}/edits/{kind}")
    def get_edit(project: str, kind: str):
        return studio.load(project, kind)

    @app.put("/api/projects/{project}/edits/{kind}")
    def save_edit(project: str, kind: str, body: dict):
        if kind != body["edit"].get("kind"):
            raise ValueError("The edit format does not match the requested project type.")
        return studio.save(project, body["edit"], body.get("destination"))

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
                    for job in jobs.jobs.values() if job["project"] == project]

    @app.post("/api/projects/{project}/jobs/{action}")
    def start_job(project: str, action: str, body: dict):
        store.project(project)
        if action not in {"scan", "analyze", "film", "book", "preview", "export"}:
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
