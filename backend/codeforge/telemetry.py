"""Bounded process-local telemetry; no bodies, headers, raw URLs or exception messages."""
import json
import logging
import threading
import time
import uuid
from collections import Counter

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

logger=logging.getLogger("uvicorn.error")
METHODS={"GET","POST","HEAD","OPTIONS","PUT","PATCH","DELETE"}
BUCKETS=(10,50,100,250,1000,5000)
STATUS_CLASSES=("1xx","2xx","3xx","4xx","5xx","other")
RUN_EVENTS=("queued","started","completed","failed","cancelled","queue_full","schedule_failed")

def emit(event,**fields):
    logger.info(json.dumps({"event":event,**fields},separators=(",",":")))

class Metrics:
    def __init__(self):
        self.lock=threading.Lock()
        self.status=Counter({key:0 for key in STATUS_CLASSES})
        self.latency=Counter({str(n):0 for n in BUCKETS})
        self.latency["over5000"]=0
        self.runs=Counter({key:0 for key in RUN_EVENTS})
        self.request_errors=0
        self.active=0

    def begin(self):
        with self.lock:
            self.active+=1

    def finish(self,status,duration,failed):
        category=f"{status//100}xx"
        bucket=next((str(n) for n in BUCKETS if duration<=n),"over5000")
        with self.lock:
            self.active-=1
            self.status[category if category in STATUS_CLASSES else "other"]+=1
            self.latency[bucket]+=1
            self.request_errors+=int(failed)

    def run(self,event,run_id=None):
        with self.lock:
            self.runs[event]+=1
        emit("run_transition",transition=event,runId=run_id)

    def snapshot(self):
        with self.lock:
            return {"scope":"single process; resets on restart",
                    "requests":sum(self.status.values()),"activeRequests":self.active,
                    "httpStatusClasses":dict(self.status),"durationBucketsMs":dict(self.latency),
                    "unhandledRequestErrors":self.request_errors,"runEvents":dict(self.runs)}

class RequestTelemetry:
    def __init__(self,app,metrics):
        self.app=app
        self.metrics=metrics

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            await self.app(scope,receive,send)
            return
        ident=uuid.uuid4().hex
        start=time.monotonic()
        status=500
        started=False
        failed=False
        self.metrics.begin()
        async def observe(message):
            nonlocal status,started
            if message["type"]=="http.response.start":
                status=message["status"]
                started=True
                headers=MutableHeaders(scope=message)
                headers["X-Request-ID"]=ident
                headers["Cache-Control"]="no-store"
                headers["X-Content-Type-Options"]="nosniff"
                headers["X-Frame-Options"]="DENY"
                headers["Referrer-Policy"]="no-referrer"
                headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
                headers["Cross-Origin-Resource-Policy"]="same-origin"
            await send(message)
        try:
            await self.app(scope,receive,observe)
        except Exception:
            failed=True
            if started:
                raise
            await JSONResponse({"detail":"Internal server error","requestId":ident},status_code=500)(scope,receive,observe)
        finally:
            duration=round((time.monotonic()-start)*1000,2)
            self.metrics.finish(status,duration,failed)
            route=getattr(scope.get("route"),"path","unmatched")
            method=scope["method"]
            emit("http_request",requestId=ident,method=method if method in METHODS else "OTHER",
                 route=route,status=status,durationMs=duration,unhandledError=failed)
