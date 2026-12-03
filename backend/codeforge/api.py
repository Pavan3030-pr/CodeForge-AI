from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import os
import secrets
from pathlib import Path
import re
import threading
import uuid
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .contracts import RunConfig, UniversalRunConfig
from .boundary import BodyLimit, allowed_origins, AuthenticationFailures
from .operations import readiness, provider_ready, run_storage_ready
from .telemetry import Metrics, RequestTelemetry
from .pipeline import Pipeline
from .recovery import UniversalCheckpoint, decode_checkpoint, encode_checkpoint, is_checkpoint
from .provider import ChatProvider
from .adapters import adapter_catalog, runner_for
from .store import Store, TERMINAL
from .budget import RunCancelled
from .competition import artifacts
from .competition.service import CompetitionService, validate_config
from .competition.baseline import REPOSITORY, COMMIT, HARBOR_VERSION
from .competition.factory import FAMILIES

def development_engine(config):
    provider = ChatProvider.from_env()
    model = getattr(config, "model", None)
    if model is not None:
        provider = ChatProvider(provider.endpoint, provider.key, model)
    return Pipeline(provider, runner_for(getattr(config, "adapter", "python-unittest-v1")))

def create_app(store_path=None,pipeline_factory=None,competition_factory=None,mode=None,artifact_root=None):
    operator_token=os.getenv("CODEFORGE_OPERATOR_TOKEN","")
    if operator_token and not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",operator_token):
        raise ValueError("CODEFORGE_OPERATOR_TOKEN must be 32–256 URL-safe characters")
    public_origin=os.getenv("CODEFORGE_PUBLIC_ORIGIN","")
    origins=allowed_origins(public_origin,operator_token)
    path=Path(store_path or os.getenv("CODEFORGE_DB","data/runs.sqlite3"))
    store=Store(path)
    root=Path(artifact_root or path.parent/"competition-runs").resolve()
    root.mkdir(parents=True,exist_ok=True)
    selected=mode or ("development" if pipeline_factory else os.getenv("CODEFORGE_MODE","competition"))
    if selected not in {"competition","development"}:
        raise ValueError("Invalid CODEFORGE_MODE")
    metrics=Metrics()
    auth_failures=AuthenticationFailures()
    capacity=threading.BoundedSemaphore(2)
    evidence_capacity=threading.BoundedSemaphore(1)
    pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="codeforge")

    @asynccontextmanager
    async def lifespan(_app):
        yield
        for state in store.list(100):
            if state["status"] not in TERMINAL:
                store.cancel(state["runId"])
        pool.shutdown(wait=True,cancel_futures=False)

    app=FastAPI(title="CodeForge API",version="0.3.0",lifespan=lifespan,
                docs_url=None if public_origin else "/docs",
                redoc_url=None if public_origin else "/redoc",
                openapi_url=None if public_origin else "/openapi.json")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request,exc):
        # Pydantic errors include input values and user-controlled field names.
        # Do not echo request bodies, secrets or arbitrary field names.
        return JSONResponse({"detail":"Invalid request; check the documented request schema"},status_code=422)
    app.add_middleware(BodyLimit)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1"])

    @app.middleware("http")
    async def local_boundary(request:Request,call_next):
        origin_headers=request.headers.getlist("origin")
        if len(origin_headers)>1 or (origin_headers and origin_headers[0] not in origins):
            return JSONResponse({"detail":"Origin not permitted"},status_code=403)
        if public_origin and request.method=="POST" and not origin_headers:
            return JSONResponse({"detail":"Production writes require the configured origin"},status_code=403)
        auth_headers=request.headers.getlist("authorization")
        if operator_token and (len(auth_headers)!=1 or not secrets.compare_digest(
            auth_headers[0].encode("utf-8"),("Bearer "+operator_token).encode("utf-8")
        )):
            if not auth_failures.allow_failure():
                return JSONResponse({"detail":"Too many invalid credentials"},status_code=429,headers={"Retry-After":"60"})
            return JSONResponse({"detail":"Operator authorization required"},status_code=401,
                                headers={"WWW-Authenticate":"Bearer","Cache-Control":"no-store"})
        response=await call_next(request)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        return response

    app.add_middleware(RequestTelemetry,metrics=metrics)

    @app.get("/api/v1/metrics")
    def monitoring():
        return metrics.snapshot()

    @app.get("/api/v1/health")
    def health():
        return {"status":"ok","mode":selected,"providerConfigured":bool(pipeline_factory or competition_factory or provider_ready()),
            "adapter":"click-harbor-0.25.0" if selected=="competition" else "python-unittest-v1"}

    @app.get("/api/v1/adapters")
    def adapters():
        return {"schemaVersion":1,"profiles":adapter_catalog(),
                "scope":"registered local-image profiles; runtime readiness not checked"}

    @app.get("/api/v1/readiness")
    def ready():
        result=readiness(path,root,selected,provider_override=bool(pipeline_factory or competition_factory))
        return JSONResponse(result,status_code=200 if result["status"]=="ready" else 503)

    @app.get("/api/v1/competition/config")
    def competition_config():
        return {"repository":REPOSITORY,"ref":COMMIT,"count":5,"families":list(FAMILIES),
                "harborVersion":HARBOR_VERSION,"mode":selected}

    def lookup(run_id):
        if not re.fullmatch(r"[a-f0-9]{32}",run_id):
            raise HTTPException(404,"Run not found")
        record=store.read(run_id)
        if record is None:
            raise HTTPException(404,"Run not found")
        return record

    def run_output(run_id):
        state,_=lookup(run_id)
        if state.get("mode")!="competition":
            raise HTTPException(409,"Not a competition run")
        if state["status"] not in TERMINAL:
            raise HTTPException(409,"Run is still active")
        try:
            out=artifacts.safe_child(root,run_id+"/output")
            manifest=artifacts.safe_child(out,"manifest.json")
        except artifacts.ArtifactError:
            raise HTTPException(409,"Unsafe competition evidence path") from None
        if not manifest.is_file():
            raise HTTPException(409,"Competition evidence unavailable")
        return out

    def worker(run_id,config,engine):
        def checkpoint():
            state=store.read(run_id)[0]
            if state.get("cancelRequested") or state["status"]=="cancelled":
                raise RunCancelled("Cancellation requested")
        def stage(name,outcome,detail):
            checkpoint()
            store.update(run_id,stage=(name,outcome,detail))
        try:
            checkpoint()
            store.update(run_id,status="running")
            metrics.run("started",run_id)
            checkpoint()
            if selected=="competition":
                complete,result=engine.execute(config,run_id,stage,checkpoint,root/run_id)
                checkpoint()
                state=store.update(run_id,status="completed" if complete else "failed",evidence=result,
                    reason="Five packages verified; independent submission review remains" if complete else "Incomplete competition run; retained evidence")
                metrics.run(state["status"],run_id)
            else:
                if isinstance(engine, Pipeline):
                    engine.checkpoint=checkpoint
                    if isinstance(config, UniversalRunConfig):
                        engine.save_progress=lambda record: store.update(run_id,evidence=record)
                result=engine.execute(config,run_id,stage)
                checkpoint()
                state=store.update(run_id,status="completed",evidence=result)
                metrics.run(state["status"],run_id)
        except RunCancelled:
            state=store.update(run_id,status="cancelled",reason="Cancelled at safe boundary")
            metrics.run(state["status"],run_id)
        except Exception as exc:
            state=store.update(run_id,status="failed",reason="Execution stopped ("+type(exc).__name__+"); inspect retained logs")
            metrics.run(state["status"],run_id)
        finally:
            capacity.release()

    def enqueue(config,retry_of=None,resume_from=None):
        if isinstance(config,UniversalRunConfig) and (selected!="development" or public_origin):
            raise HTTPException(409,"Universal generation requires a private local development backend")
        if selected=="competition":
            try:
                validate_config(config)
            except ValueError as exc:
                raise HTTPException(422,str(exc)) from None
        if public_origin and not run_storage_ready(root):
            raise HTTPException(503,"Insufficient execution storage; operator intervention required")
        try:
            engine=(competition_factory() if competition_factory else CompetitionService()) if selected=="competition" else (
                pipeline_factory() if pipeline_factory else development_engine(config))
        except (RuntimeError,ValueError):
            raise HTTPException(503,"Backend provider configuration unavailable") from None
        if isinstance(resume_from,UniversalCheckpoint):
            if not isinstance(engine,Pipeline) or getattr(engine.provider,"model","unspecified")!=resume_from.model:
                raise HTTPException(409,"Checkpoint requires the original provider model and pipeline")
            engine.resume_state=resume_from
        elif resume_from is not None:
            if not isinstance(engine,CompetitionService):
                raise HTTPException(409,"Checkpoint recovery is unavailable for this adapter")
            engine.resume_from=resume_from
        if not capacity.acquire(blocking=False):
            metrics.run("queue_full")
            raise HTTPException(429,"Run queue is full")
        ident=uuid.uuid4().hex
        try:
            store.create(ident,config.model_dump(exclude_none=True),selected,retry_of)
            if isinstance(resume_from,UniversalCheckpoint):
                store.update(ident,evidence=encode_checkpoint(resume_from))
            metrics.run("queued",ident)
            pool.submit(worker,ident,config,engine)
        except Exception:
            capacity.release()
            if store.read(ident):
                store.update(ident,status="failed",reason="Unable to schedule run")
            metrics.run("schedule_failed",ident)
            raise HTTPException(500,"Unable to schedule run") from None
        return {"runId":ident}

    @app.post("/api/v1/runs",status_code=202)
    def create(config:RunConfig):
        return enqueue(config)

    @app.post("/api/v1/universal/runs",status_code=202)
    def create_universal(config:UniversalRunConfig):
        return enqueue(config)

    @app.get("/api/v1/runs")
    def history():
        return {"runs":store.list()}

    @app.get("/api/v1/runs/{run_id}")
    def status(run_id:str):
        return lookup(run_id)[0]

    @app.post("/api/v1/runs/{run_id}/cancel",status_code=202)
    def cancel(run_id:str):
        state,_=lookup(run_id)
        if state["status"] in TERMINAL:
            raise HTTPException(409,"Run already finished")
        return store.cancel(run_id)

    @app.post("/api/v1/runs/{run_id}/retry",status_code=202)
    def retry(run_id:str):
        state,_=lookup(run_id)
        if state["status"] not in {"failed","cancelled"} or not state.get("config") or state.get("mode")!=selected:
            raise HTTPException(409,"Run cannot be retried in this mode")
        contract=UniversalRunConfig if "adapter" in state["config"] else RunConfig
        return enqueue(contract.model_validate(state["config"]),retry_of=run_id)

    @app.post("/api/v1/runs/{run_id}/resume",status_code=202)
    def resume(run_id:str):
        state,saved=lookup(run_id)
        if state["status"] not in {"failed","cancelled"} or not state.get("config"):
            raise HTTPException(409,"Only interrupted runs can be resumed")
        if selected=="development":
            if public_origin or state.get("mode")!="development" or "adapter" not in state["config"]:
                raise HTTPException(409,"Checkpoint recovery requires a private universal run")
            try:
                config=UniversalRunConfig.model_validate(state["config"])
                recovered=decode_checkpoint(saved,config)
            except (ValueError,KeyError,TypeError):
                raise HTTPException(409,"No recoverable universal checkpoint") from None
            return enqueue(config,retry_of=run_id,resume_from=recovered)
        out=run_output(run_id)
        try:
            audit=bounded_evidence(artifacts.report,out)
            if audit["verified"]==0 or audit["verified"]!=audit["accepted"]:
                raise ValueError("No valid task checkpoints")
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            raise HTTPException(409,"No recoverable verified checkpoints") from None
        return enqueue(RunConfig.model_validate(state["config"]),retry_of=run_id,resume_from=out)

    @app.get("/api/v1/runs/{run_id}/evidence")
    def evidence(run_id:str):
        state,saved=lookup(run_id)
        if state.get("mode")=="competition":
            out=run_output(run_id)
            try:
                return bounded_evidence(artifacts.evidence,out,run_id)
            except (OSError,ValueError,KeyError,TypeError):
                raise HTTPException(409,"Stored evidence failed verification") from None
        if saved is None or is_checkpoint(saved):
            raise HTTPException(409,"Final evidence unavailable; inspect run status or resume saved candidates")
        return saved

    def bounded_evidence(fn,*args):
        if not evidence_capacity.acquire(blocking=False):
            raise HTTPException(429,"Evidence verification busy",headers={"Retry-After":"2"})
        try:
            return fn(*args)
        finally:
            evidence_capacity.release()

    def read_artifact(run_id,fn,*args):
        out=run_output(run_id)
        try:
            return bounded_evidence(fn,out,*args)
        except KeyError:
            raise HTTPException(404,"Requested task or artifact unavailable") from None
        except (OSError,ValueError,TypeError,AttributeError):
            raise HTTPException(409,"Artifact integrity or completeness check failed") from None

    @app.get("/api/v1/runs/{run_id}/report")
    def report(run_id:str):
        return read_artifact(run_id,artifacts.report)

    @app.get("/api/v1/runs/{run_id}/tasks/{task_id}/passport")
    def passport(run_id:str,task_id:str):
        return read_artifact(run_id,artifacts.passport,task_id)

    @app.get("/api/v1/runs/{run_id}/packages/{task_id}")
    def package(run_id:str,task_id:str):
        if not re.fullmatch(r"click-task-\d{3}",task_id):
            raise HTTPException(404,"Task not found")
        data=read_artifact(run_id,artifacts.archive,task_id)
        return Response(data,media_type="application/zip",headers={"Content-Disposition":f'attachment; filename="{task_id}.zip"'})

    @app.get("/api/v1/runs/{run_id}/packages")
    def packages(run_id:str):
        data=read_artifact(run_id,artifacts.archive)
        return Response(data,media_type="application/zip",headers={"Content-Disposition":'attachment; filename="codeforge-five-tasks.zip"'})

    return app

app=create_app()
