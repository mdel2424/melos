"""One resumable local indexing worker, with persistent progress and cancellation."""

from pathlib import Path
import json
from threading import Event, Lock, Thread
import uuid
import sqlalchemy as sa

from .catalog import Catalog, jobs, now


class JobManager:
    def __init__(self, settings, catalog):
        self.settings, self.cat = settings, catalog
        self.lock, self.stop = Lock(), Event()
        self.thread = None
        # A process restart leaves a reviewable, resumable job rather than a
        # spinner that claims a dead worker is still running.
        for status in ("running", "pausing"):
            for row in catalog.rows(jobs, status=status):
                self.update(row["id"], status="interrupted")

    def update(self, job_id, **values):
        self.cat.execute(jobs.update().where(jobs.c.id == job_id).values(**values, updated_at=now()))

    def list(self):
        return self.cat.execute(sa.select(jobs).order_by(jobs.c.created_at.desc()).limit(30))

    def start(self, kind, config=None):
        config = config or {}
        if kind not in {"scan", "encode", "index", "enrich"}:
            raise ValueError("Unknown library task")
        if config.get("backend", "clap") not in {"clap", "muq-mulan"}:
            raise ValueError("Unknown audio encoder")
        if kind in {"scan", "index"} and (not config.get("root", "").strip() or not Path(config["root"]).expanduser().is_dir()):
            raise ValueError("Choose a readable music folder")
        if config.get("limit") is not None and not 1 <= config["limit"] <= 100000:
            raise ValueError("Indexing limit must be positive")
        with self.lock:
            if self.thread and self.thread.is_alive():
                active = next((r for r in self.list() if r["status"] == "running"),None)
                if kind == "encode" and config.get("priority_ids") and active and active["kind"] in {"index","encode"} and active["config"].get("backend","clap") == config.get("backend","clap"):
                    path = self.settings.artifacts / f"priority-{config.get('backend','clap')}.json"
                    previous = json.loads(path.read_text()) if path.exists() else []
                    pending = list(dict.fromkeys(config["priority_ids"]+previous))[:200]
                    temporary = path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(pending)); temporary.replace(path)
                    return {**active,"queued":True}
                raise ValueError("A library task is already running. Pause it before starting another.")
            job_id = uuid.uuid4().hex
            self.stop.clear()
            self.cat.add(jobs, {"id":job_id, "kind":kind, "status":"running", "config":config,
                               "progress":{"stage":"starting"}, "error":None, "created_at":now(), "updated_at":now()})
            self.thread = Thread(target=self.run, args=(job_id, kind, config), daemon=True, name="melos-library")
            self.thread.start()
        return self.cat.get(jobs, job_id)

    def cancel(self, job_id):
        row = self.cat.get(jobs, job_id)
        if not row:
            raise ValueError("Library task not found")
        if row["status"] == "running":
            self.stop.set()
            self.update(job_id, status="pausing")
        return self.cat.get(jobs, job_id)

    def resume(self, job_id):
        row = self.cat.get(jobs, job_id)
        if not row or row["status"] in {"running", "pausing"}:
            raise ValueError("Choose a paused, interrupted, or finished task to resume")
        return self.start(row["kind"], row["config"])

    def run(self, job_id, kind, config):
        def progress(value):
            if self.stop.is_set():
                value = {**value, "message":"Pausing after the current file"}
            self.update(job_id, progress=value)
        try:
            if kind in {"scan", "index"}:
                from .library import scan_library
                scan_library(self.cat, config["root"], progress=progress, cancelled=self.stop.is_set)
            if kind in {"encode", "index"} and not self.stop.is_set():
                from .audio import encode_library
                result = encode_library(self.cat, self.settings, config.get("backend", "clap"),
                                        limit=config.get("limit"), progress=progress, cancelled=self.stop.is_set,
                                        priority_ids=config.get("priority_ids"))
                if result["failures"]:
                    progress({"stage":"encode", "completed":len(result["encoded"])+len(result["cached"]),
                              "failed":len(result["failures"]), "failures":result["failures"][:20],
                              "message":"Some files could not be encoded. Completed files are available."})
            if kind == "enrich" and not self.stop.is_set():
                from .sources import enrich_library
                enrich_library(self.cat, self.settings, limit=config.get("limit") or 30,
                               progress=progress, cancelled=self.stop.is_set)
            self.update(job_id, status="paused" if self.stop.is_set() else "completed")
        except Exception as exc:
            # Never include credentials or HTTP request dumps in app errors.
            message = str(exc)[:400]
            from .config import environment
            for value in (self.settings.openrouter_key, environment().get("LASTFM_API_KEY", "")):
                if value:
                    message = message.replace(value, "[redacted]")
            self.update(job_id, status="failed", error=f"{type(exc).__name__}: {message}")
