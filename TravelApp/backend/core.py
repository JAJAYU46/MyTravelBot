import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "TravelMedia"
DATA, CACHE, OUTPUT = (ROOT / name for name in ("data", "cache", "output"))


def config():
    path = ROOT / "config.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


FOCUS_LABELS = ("landscape", "human", "animal", "city", "architecture", "food")


def sampling_focus(value=None):
    if value is None:
        return {"mode": "auto", "labels": [], "strength": 70}
    if not isinstance(value, dict) or value.get("mode") not in ("auto", "custom"):
        raise ValueError("Choose Auto or Custom Sampling Focus.")
    labels, strength = value.get("labels", []), value.get("strength", 70)
    if not isinstance(labels, list) or any(label not in FOCUS_LABELS for label in labels):
        raise ValueError("Choose supported Sampling Focus labels.")
    if type(strength) is not int or not 0 <= strength <= 100:
        raise ValueError("Focus Strength must be a whole number from 0 to 100.")
    labels = [label for label in FOCUS_LABELS if label in labels] if value["mode"] == "custom" else []
    return {"mode": "custom" if labels else "auto", "labels": labels, "strength": strength}


def sampling_date_range(value):
    message = "Enter valid From and To dates in YYYY-MM-DD order to enable date-range sampling."
    if not isinstance(value, dict) or type(value.get("enabled")) is not bool:
        raise ValueError(message)
    start, end = value.get("start", ""), value.get("end", "")
    try:
        for bound in (start, end):
            if type(bound) is not str or (bound and date.fromisoformat(bound).isoformat() != bound):
                raise ValueError(message)
    except ValueError:
        raise ValueError(message) from None
    if (start and end and start > end) or (value["enabled"] and not (start and end)):
        raise ValueError(message)
    return {"enabled": value["enabled"], "start": start, "end": end}


def executable(name, required=True):
    command = config().get(name) or shutil.which(name)
    if command:
        return command
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    if required:
        raise ValueError(f"{name} is required. Install it on PATH or set its executable in config.json.")


def command(args, timeout=120):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip()[-1800:] or "Media command failed.")
    return result.stdout


def canon(path):
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def inside(path, root):
    return Path(canon(path)).is_relative_to(canon(root))


def atomic_json(path, body, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump(body, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if exclusive and os.name == "nt":
            temporary.rename(path)
        elif exclusive:
            os.link(temporary, path)
        else:
            temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class Store:
    def __init__(self, data=DATA, cache=CACHE, output=OUTPUT, source=SOURCE):
        self.data, self.cache, self.output, self.source = map(Path, (data, cache, output, source))
        for folder in (self.data, self.cache, self.output):
            if inside(folder, self.source):
                raise ValueError("Application storage must be outside the source media.")
            folder.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise ValueError("This database requires a newer TravelApp version.")
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS media (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, size INTEGER NOT NULL,
                    mtime INTEGER NOT NULL, version INTEGER NOT NULL, info TEXT NOT NULL,
                    manual TEXT, missing INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, folders TEXT NOT NULL DEFAULT '[]',
                    settings TEXT NOT NULL DEFAULT '{}', updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS project_media (
                    project TEXT REFERENCES projects(id) ON DELETE CASCADE,
                    media TEXT REFERENCES media(id), PRIMARY KEY (project, media)
                );
                CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS analysis (
                    media TEXT REFERENCES media(id), module TEXT, signature TEXT, result TEXT,
                    PRIMARY KEY (media, module)
                );
                CREATE TABLE IF NOT EXISTS exports (
                    id INTEGER PRIMARY KEY, project TEXT REFERENCES projects(id) ON DELETE CASCADE,
                    kind TEXT, path TEXT, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS project_recent ON projects(updated);
                PRAGMA user_version=1;
                COMMIT;
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.data / "travel.db", timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("PRAGMA foreign_keys=ON")
                yield db
        finally:
            db.close()

    @property
    def generated(self):
        return self.data, self.cache, self.output

    def source_folders(self, folders):
        roots = sorted(set(map(canon, folders)))
        for root in roots:
            if any(inside(root, folder) or inside(folder, root) for folder in self.generated):
                raise ValueError("Choose a source folder that does not contain or belong to the app’s data, cache, or output folders.")
        minimal = [root for root in roots if not any(root != other and inside(root, other) for other in roots)]
        return minimal

    def protect(self, target):
        with self.db() as db:
            roots = [row[0] for row in db.execute("SELECT path FROM roots")]
            music_files = [json.loads(row[0]).get("music_path") for row in db.execute("SELECT settings FROM projects")]
        if any(inside(target, root) for root in [self.source, *roots]):
            raise ValueError("Choose a destination outside the source folders.")
        if any(path and canon(path) == canon(target) for path in music_files):
            raise ValueError("The destination matches a project music source.")
        return Path(target).expanduser().resolve()

    def project(self, project_id=None, name=None, folders=None, settings=None):
        with self.db() as db:
            if project_id is not None and any(value is not None for value in (name, folders, settings)):
                db.execute("BEGIN IMMEDIATE")
            if project_id is None:
                project_id = uuid4().hex
                db.execute("INSERT INTO projects(id,name) VALUES (?,?)", (project_id, name or "Untitled trip"))
            row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            if row is None:
                raise ValueError("Project not found.")
            project = dict(row)
            project["folders"] = json.loads(row["folders"])
            project["settings"] = json.loads(row["settings"])
            if any(value is not None for value in (name, folders, settings)):
                project["name"] = (name.strip() or "Untitled trip") if name is not None else row["name"]
                if folders is not None:
                    project["folders"] = self.source_folders(folders)
                    db.executemany("INSERT OR IGNORE INTO roots VALUES (?)", [(path,) for path in project["folders"]])
                if settings is not None:
                    if "sampling_date_range" in settings:
                        settings = {**settings, "sampling_date_range": sampling_date_range(settings["sampling_date_range"])}
                    if "sampling_focus" in settings:
                        settings = {**settings, "sampling_focus": sampling_focus(settings["sampling_focus"])}
                    project["settings"].update(settings)
                db.execute("UPDATE projects SET name=?,folders=?,settings=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                           (project["name"], json.dumps(project["folders"]), json.dumps(project["settings"]), project_id))
            return project

    def edit_path(self, project, kind):
        if len(project) != 32 or any(c not in "0123456789abcdef" for c in project) or kind not in ("travel", "book"):
            raise ValueError("Invalid project reference.")
        return self.data / "projects" / project / f"edit.{kind}.json"

    def duplicate(self, project, name=None):
        original = self.project(project)
        new_id = uuid4().hex
        target_name = (name or "").strip() or original["name"] + " copy"
        written = []
        try:
            for kind in ("travel", "book"):
                old_path = self.edit_path(project, kind)
                if old_path.is_file():
                    edit = json.loads(old_path.read_text(encoding="utf-8"))
                    edit["project_id"] = new_id
                    if kind == "book":
                        edit["book_id"] = uuid4().hex
                    path = self.edit_path(new_id, kind)
                    atomic_json(path, edit)
                    written.append(path)
            with self.db() as db:
                db.execute("INSERT INTO projects(id,name,folders,settings) VALUES (?,?,?,?)",
                           (new_id, target_name, json.dumps(original["folders"]), json.dumps(original["settings"])))
                db.execute("INSERT INTO project_media SELECT ?,media FROM project_media WHERE project=?", (new_id, project))
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        return self.project(new_id)
