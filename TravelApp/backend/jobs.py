import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4


class Cancelled(Exception):
    pass


class Jobs:
    def __init__(self, store, handler):
        self.store, self.handler = store, handler
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="travel")
        self.lock = threading.RLock()
        self.jobs = {}
        with store.db() as db:
            for row in db.execute("SELECT payload FROM jobs"):
                job = json.loads(row[0])
                if job["status"] in ("queued", "running", "cancelling"):
                    job.update(status="interrupted", message="TravelApp closed while this job was active.")
                self.jobs[job["id"]] = job
        for job in self.jobs.values():
            if job["status"] == "interrupted":
                self.save(job)

    def save(self, job):
        with self.store.db() as db:
            db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?)", (job["id"], json.dumps(job)))

    def get(self, job_id):
        with self.lock:
            if job_id not in self.jobs:
                raise ValueError("Job not found.")
            return json.loads(json.dumps(self.jobs[job_id]))

    def start(self, project, action, options):
        with self.lock:
            if sum(job["status"] in ("queued", "running", "cancelling") for job in self.jobs.values()) >= 5:
                raise ValueError("The work queue is full. Wait for a job to finish.")
            job = {"id": uuid4().hex, "project": project, "action": action, "options": options,
                   "status": "queued", "message": "Queued", "progress": 0, "logs": [],
                   "created": datetime.now(timezone.utc).isoformat()}
            self.jobs[job["id"]] = job
            self.save(job)
            self.executor.submit(self.run, job)
            return self.get(job["id"])

    def run(self, job):
        def report(current, total, message=None):
            with self.lock:
                if job["status"] == "cancelling":
                    raise Cancelled()
                if message:
                    job.update(message=message, progress=round(100 * current / max(total, 1)))
                    job["logs"] = (job["logs"] + [message])[-100:]
                    self.save(job)
        try:
            with self.lock:
                report(0, 1)
                job.update(status="running", message="Starting")
                self.save(job)
            result = self.handler(job["project"], job["action"], job["options"], report)
            with self.lock:
                job.update(status="done", result=result, message="Finished", progress=100)
        except Cancelled:
            with self.lock:
                job.update(status="cancelled", message="Cancelled")
        except Exception as error:
            with self.lock:
                job.update(status="failed", message=str(error) or type(error).__name__)
        finally:
            with self.lock:
                self.save(job)

    def cancel(self, job_id):
        with self.lock:
            job = self.get(job_id)
            if job["status"] in ("queued", "running"):
                self.jobs[job_id].update(status="cancelling", message="Cancelling")
                self.save(self.jobs[job_id])
            return self.get(job_id)
