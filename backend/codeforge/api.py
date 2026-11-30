from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import os
from pathlib import Path
import threading
import uuid
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .contracts import RunConfig
from .pipeline import Pipeline
from .provider import ChatProvider
from .sandbox import DockerSandbox
from .store import Store

def create_app(store_path=None, pipeline_factory=None):
    store = Store(Path(store_path or os.getenv("CODEFORGE_DB", "data/runs.sqlite3")))
    capacity = threading.BoundedSemaphore(2)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="codeforge")

    @asynccontextmanager
    async def lifespan(_app):
        yield
        pool.shutdown(wait=True, cancel_futures=False)

    app = FastAPI(title="CodeForge API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        # Single-user local developer service; no public multi-tenant deployment.
        origin = request.headers.get("origin")
        if origin and origin not in {"http://localhost:5173", "http://127.0.0.1:5173",
                                    "http://localhost:8000", "http://127.0.0.1:8000"}:
            return JSONResponse({"detail": "Origin not permitted"}, status_code=403)
        if request.method == "POST":
            try:
                size = int(request.headers.get("content-length", "-1"))
            except ValueError:
                size = -1
            if size < 0 or size > 16384:
                return JSONResponse({"detail": "Request length required; maximum 16 KiB"}, status_code=413)
        return await call_next(request)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "providerConfigured": bool(pipeline_factory or (
            os.getenv("CODEFORGE_AI_KEY") and os.getenv("CODEFORGE_AI_MODEL") and os.getenv("CODEFORGE_AI_ENDPOINT"))),
                "adapter": "python-unittest-v1"}

    def worker(run_id, config, pipeline):
        try:
            store.update(run_id, status="running")
            result = pipeline.execute(config, run_id,
                lambda name, outcome, detail: store.update(run_id, stage=(name, outcome, detail)))
            store.update(run_id, status="completed", evidence=result)
        except Exception:
            store.update(run_id, status="failed")
        finally:
            capacity.release()

    @app.post("/api/v1/runs", status_code=202)
    def create(config: RunConfig):
        try:
            pipeline = pipeline_factory() if pipeline_factory else Pipeline(ChatProvider.from_env(), DockerSandbox())
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(503, str(exc)) from None
        if not capacity.acquire(blocking=False):
            raise HTTPException(429, "Run queue is full")
        run_id = uuid.uuid4().hex
        try:
            store.create(run_id)
            pool.submit(worker, run_id, config, pipeline)
        except Exception:
            capacity.release()
            raise HTTPException(500, "Unable to schedule run") from None
        return {"runId": run_id}

    @app.get("/api/v1/runs/{run_id}")
    def status(run_id: str):
        record = store.read(run_id)
        if record is None:
            raise HTTPException(404, "Run not found")
        return record[0]

    @app.get("/api/v1/runs/{run_id}/evidence")
    def evidence(run_id: str):
        record = store.read(run_id)
        if record is None:
            raise HTTPException(404, "Run not found")
        if record[1] is None:
            raise HTTPException(409, "Evidence unavailable; inspect run status")
        return record[1]

    return app

app = create_app()
