"""Local, single-user listening and identity-review application."""

from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request as HTTPRequest
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .catalog import Catalog, assets, entities, evidence, features, feature_sets, feedback, links, runs
from .config import Settings
from .language import OpenRouter
from .preferences import applicable, correct_feedback, memory, record_feedback, slate_item
from .retrieval import Request, Retriever


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchInput(Input):
    request: Request
    text: str = Field(default="", max_length=8000)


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


def create_app(settings=None, catalog=None, provider=None):
    settings = settings or Settings.load()
    cat = catalog or Catalog(settings.database_url)
    retriever = Retriever(cat, settings)
    language = provider or OpenRouter(settings)
    app = FastAPI(title="Melos", version="0.1.0")
    app.state.catalog = cat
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
        audio_coverage={item["model"]:sum(row["branch"]=="audio" and row["model"]==item["model"] and
                       row["revision"]==item["revision"] and row["config_hash"]==item["config_hash"] for row in rows) for item in active}
        return {"catalog": cat.stats(), "feature_artifacts": counts, "active_audio_coverage":audio_coverage,
                "language": {"configured": language.configured,
                "provider": "openrouter", "model": settings.openrouter_model or None}, "catalog_revision": cat.revision(),
                "affect_labeled_recordings": len({row["payload"]["entity_id"] for row in cat.rows(feedback,kind="affect",active=True)})}

    @app.get("/api/seeds")
    def seeds():
        asset_rows = {row["recording_id"]: row for row in cat.rows(assets)}
        rows = cat.rows(entities)
        return {"recordings": [{"id": row["id"], "name": row["name"], "asset_id": asset_rows[row["id"]]["id"]}
                               for row in rows if row["id"] in asset_rows],
                "artists": [{"id": row["id"], "name": row["name"], "interest": row["data"].get("interest", "all")}
                            for row in rows if row["kind"] == "artist" and row["data"].get("pilot_id")]}

    @app.get("/api/entities")
    def entity_search(q: str = "", kind: str = "artist", limit: int = 50):
        if not 1 <= limit <= 200:
            raise ValueError("Limit must be 1–200")
        return [{"id": row["id"], "name": row["name"], "namespace": row["namespace"]}
                for row in cat.rows(entities, kind=kind) if q.casefold() in row["name"].casefold()][:limit]

    @app.get("/api/reviews")
    def review_queue(status: str = "proposed"):
        return [{**row, "source": cat.get(entities, row["source_id"]), "target": cat.get(entities, row["target_id"])}
                for row in cat.rows(links, status=status)]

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
        if body.text.strip() or (language.configured and memory(applicable(cat, request.interest, request.session_id))):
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
    def feedback_history():
        return sorted(cat.rows(feedback), key=lambda row: row["created_at"], reverse=True)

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
        return FileResponse(asset["path"], media_type="audio/mpeg" if Path(asset["path"]).suffix.lower() == ".mp3" else "application/octet-stream")

    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    return app
