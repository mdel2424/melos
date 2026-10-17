"""Local, single-user listening and identity-review application."""

from pathlib import Path
import mimetypes
from urllib.parse import urlparse
import sqlalchemy as sa

from fastapi import FastAPI, HTTPException, Request as HTTPRequest
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .catalog import Catalog, assets, entities, evidence, features, feature_sets, feedback, links, runs, relations, library_files
from .config import Settings
from .language import OpenRouter
from .preferences import applicable, correct_feedback, memory, record_feedback, slate_item
from .retrieval import Request, Retriever
from .library import browse, library_summary
from .jobs import JobManager


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchInput(Input):
    request: Request
    text: str = Field(default="", max_length=8000)
    use_language: bool = True


class FeedbackInput(Input):
    kind: str
    payload: dict
    run_id: str | None = None
    scope: str = "session"
    interest: str = "all"
    session_id: str = "default"


class ReviewInput(Input):
    status: str
    reason: str = Field(min_length=1, max_length=4000)


class CorrectionInput(Input):
    active: bool


class LanguageFeedback(Input):
    text: str = Field(min_length=1, max_length=8000)
    run_id: str
    entity_id: str
    scope: str = "session"
    listened: bool = False


class JobInput(Input):
    kind: str = "encode"
    root: str = ""
    backend: str = "clap"
    limit: int | None = Field(default=None, ge=1, le=100000)
    priority_ids: list[str] = Field(default_factory=list, max_length=20)


class ArtistAssignment(Input):
    recording_ids: list[str] = Field(min_length=1, max_length=100)
    artist_name: str = Field(min_length=1, max_length=300)
    reason: str = Field(default="Performer confirmed by listener", min_length=1, max_length=2000)


def create_app(settings=None, catalog=None, provider=None):
    settings = settings or Settings.load()
    cat = catalog or Catalog(settings.database_url)
    retriever = Retriever(cat, settings)
    language = provider or OpenRouter(settings)
    job_manager = JobManager(settings, cat)
    app = FastAPI(title="Melos", version="0.1.0")
    app.state.catalog = cat
    app.state.jobs = job_manager
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    @app.middleware("http")
    async def local_writes(request: HTTPRequest, call_next):
        origin = request.headers.get("origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and origin:
            origin_url = urlparse(origin)
            if origin_url.netloc != request.headers.get("host") or origin_url.scheme not in {"http", "https"}:
                return JSONResponse({"detail": "Cross-origin writes are disabled"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    async def value_error(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/api/status")
    def status():
        rows = cat.rows(features)
        counts = {}
        for row in rows:
            counts[row["model"]] = counts.get(row["model"], 0) + 1
        active=cat.rows(feature_sets,active=True)
        unavailable = {r["recording_id"] for r in cat.execute(sa.select(assets.c.recording_id).where(
            assets.c.data["availability"].as_string()=="unavailable"))}
        audio_coverage={item["model"]:sum(row["branch"]=="audio" and row["model"]==item["model"] and
                       row["revision"]==item["revision"] and row["config_hash"]==item["config_hash"] and
                       row["entity_id"] not in unavailable for row in rows) for item in active}
        from .config import environment
        return {"catalog": cat.stats(), "feature_artifacts": counts, "active_audio_coverage":audio_coverage,
                "language": {"configured": language.configured,
                "provider": "openrouter", "model": settings.openrouter_model or None,
                "enabled":settings.language_enabled,
                "error":getattr(language,"last_error",None)}, "catalog_revision": cat.revision(),
                "library":library_summary(cat), "jobs":job_manager.list(),
                "context":{"relationships":len(cat.rows(relations, kind="lastfm_artist_similarity")),
                           "lastfm_configured":bool(environment().get("LASTFM_API_KEY")),
                           "verified_performers":len(cat.rows(links, role="performer", status="verified"))},
                "affect_labeled_recordings": len({row["payload"]["entity_id"] for row in cat.rows(feedback,kind="affect",active=True)})}

    @app.get("/api/library")
    def library(q: str = "", offset: int = 0, limit: int = 40, encoded: bool | None = None, backend: str = "clap"):
        return browse(cat, q, offset, limit, encoded, backend)

    @app.get("/api/library/recordings/{recording_id}")
    def library_recording(recording_id: str, backend: str = "clap"):
        page = browse(cat,limit=1,backend=backend,recording_id=recording_id)
        if not page["items"]:
            raise HTTPException(404,"Recording is no longer available. Scan the music folder again.")
        return page["items"][0]

    @app.get("/api/library/problems")
    def library_problems():
        return cat.execute(sa.select(library_files.c.relative_path,library_files.c.status,library_files.c.error)
            .where(library_files.c.status.in_(["failed","missing"])).order_by(library_files.c.relative_path).limit(100))

    @app.get("/api/jobs")
    def job_list():
        return job_manager.list()

    @app.post("/api/jobs")
    def job_start(body: JobInput):
        return job_manager.start(body.kind, body.model_dump(exclude={"kind"}))

    @app.post("/api/jobs/{job_id}/pause")
    def job_pause(job_id: str):
        return job_manager.cancel(job_id)

    @app.post("/api/jobs/{job_id}/resume")
    def job_resume(job_id: str):
        return job_manager.resume(job_id)

    @app.post("/api/connections/reload")
    def reload_connections():
        nonlocal settings, language
        loaded = Settings.load()
        # Reload credentials without moving an already-running app to a new DB.
        from dataclasses import replace
        settings = replace(settings, openrouter_key=loaded.openrouter_key, openrouter_model=loaded.openrouter_model,
                           openrouter_url=loaded.openrouter_url, openrouter_reasoning=loaded.openrouter_reasoning,
                           language_enabled=loaded.language_enabled)
        if provider is None:
            language = OpenRouter(settings)
        retriever.settings = settings
        job_manager.settings = settings
        return {"configured":language.configured, "model":settings.openrouter_model or None}

    @app.post("/api/library/performer")
    def assign_artist(body: ArtistAssignment):
        name = body.artist_name.strip()
        if not name:
            raise ValueError("Enter the performing artist's name")
        with cat.transaction():
            matches = [r for r in cat.rows(entities,kind="artist") if r["namespace"] == "lastfm" and r["name"].casefold() == name.casefold()]
            artist = matches[0]["id"] if len(matches) == 1 else cat.entity("artist", "lastfm", name, name)
            for recording in body.recording_ids:
                node = cat.get(entities,recording)
                if not node or node["kind"] != "recording":
                    raise ValueError("Recording not found")
                ev = cat.observe("listener_identity_review", recording, {"artist":name,"reason":body.reason})
                # A direct assignment replaces conflicting performer assertions;
                # every previous review stays reversible in the review queue.
                for old in cat.rows(links, source_id=recording, role="performer", status="verified"):
                    if old["target_id"] != artist:
                        cat.review(old["id"], "proposed", "Replaced by listener assignment", "listener")
                link_id = cat.propose(recording,artist,"performer",ev,body.reason)
                cat.review(link_id,"verified",body.reason)
        return {"artist_id":artist, "recordings":len(body.recording_ids)}

    @app.get("/api/seeds")
    def seeds():
        rows = cat.rows(entities, kind="artist")
        return {"recordings": browse(cat, limit=40)["items"],
                "artists": [{"id": row["id"], "name": row["name"], "interest": row["data"].get("interest", "all")}
                            for row in rows if row["kind"] == "artist" and row["data"].get("pilot_id")]}

    @app.get("/api/entities")
    def entity_search(q: str = "", kind: str = "artist", limit: int = 50):
        if not 1 <= limit <= 200:
            raise ValueError("Limit must be 1–200")
        pattern = "%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
        return cat.execute(sa.select(entities.c.id,entities.c.name,entities.c.namespace).where(
            entities.c.kind==kind,entities.c.name.ilike(pattern,escape="\\")).order_by(entities.c.name).limit(limit))

    @app.get("/api/reviews")
    def review_queue(status: str = "proposed", offset: int = 0, limit: int = 50):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid review page")
        return [{**row, "source": cat.get(entities, row["source_id"]), "target": cat.get(entities, row["target_id"])}
                for row in cat.execute(sa.select(links).where(links.c.status==status).order_by(links.c.role.desc(),links.c.id).offset(offset).limit(limit))]

    @app.post("/api/reviews/{link_id}")
    def review(link_id: str, body: ReviewInput):
        cat.review(link_id, body.status, body.reason)
        return {"id": link_id, "status": body.status, "catalog_revision": cat.revision()}

    @app.get("/api/evidence/{evidence_id}")
    def evidence_record(evidence_id: str):
        item = cat.get(evidence, evidence_id)
        if not item:
            raise HTTPException(404, "Evidence not found")
        return item

    @app.post("/api/search")
    def search(body: SearchInput):
        request, interpretation = body.request, None
        if body.use_language and (body.text.strip() or (language.configured and memory(applicable(cat, request.interest, request.session_id)))):
            request, interpretation = language.plan(cat, body.text.strip() or "Continue this structured request using relevant preference memory. Preserve explicit controls.", request)
        result = retriever.search(request)
        if interpretation:
            row = cat.get(runs, result["run_id"])
            versions = {**row["versions"], "language": interpretation}
            cat.execute(runs.update().where(runs.c.id == row["id"]).values(versions=versions))
            result["versions"] = versions
        return result

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        row = cat.get(runs, run_id)
        if not row:
            raise HTTPException(404, "Presentation not found")
        return row

    @app.get("/api/feedback")
    def feedback_history(offset: int = 0, limit: int = 50):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid history page")
        return cat.execute(sa.select(feedback).order_by(feedback.c.created_at.desc()).offset(offset).limit(limit))

    @app.post("/api/feedback")
    def feedback_event(body: FeedbackInput):
        return {"id": record_feedback(cat, **body.model_dump())}

    @app.post("/api/feedback/{event_id}")
    def correction(event_id: str, body: CorrectionInput):
        return {"id": correct_feedback(cat, event_id, body.active)}

    @app.post("/api/language-feedback")
    def language_feedback(body: LanguageFeedback):
        run = cat.get(runs, body.run_id)
        item = slate_item(cat, body.run_id, body.entity_id)
        return language.interpret(cat, body.text, item, run["request"], listened=body.listened,
                                  run_id=body.run_id, scope=body.scope, apply=True)

    @app.get("/api/audio/{asset_id}")
    def audio(asset_id: str):
        asset = cat.get(assets, asset_id)
        if not asset or not Path(asset["path"]).is_file():
            raise HTTPException(404, "Audio asset not found")
        if asset["data"].get("availability") == "unavailable":
            raise HTTPException(404,"This copy is no longer available. Scan the music folder again.")
        stat = Path(asset["path"]).stat()
        if (asset["data"].get("bytes") is not None and stat.st_size != asset["data"]["bytes"]) or (
            asset["data"].get("mtime_ns") is not None and str(stat.st_mtime_ns) != str(asset["data"]["mtime_ns"])):
            raise HTTPException(409,"The file changed since it was scanned. Scan the music folder before playing this recording.")
        suffix = Path(asset["path"]).suffix.lower()
        media = {".mp3":"audio/mpeg", ".m4a":"audio/mp4", ".wav":"audio/wav", ".flac":"audio/flac",
                 ".ogg":"audio/ogg", ".opus":"audio/ogg", ".aac":"audio/aac"}.get(suffix, mimetypes.guess_type(asset["path"])[0] or "application/octet-stream")
        return FileResponse(asset["path"], media_type=media)

    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    return app
