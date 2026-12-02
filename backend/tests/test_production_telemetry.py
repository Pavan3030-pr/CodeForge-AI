import asyncio
import json
import logging

import pytest
from fastapi.testclient import TestClient
from codeforge import telemetry as t
from codeforge.api import create_app
from test_api import Stub
from test_contracts import config

def test_protected_metrics_and_request_correlation(tmp_path,monkeypatch,caplog):
    token="x"*32
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    with caplog.at_level(logging.INFO,logger="uvicorn.error"):
        with TestClient(create_app(tmp_path/"db",pipeline_factory=Stub),base_url="http://localhost:8000") as c:
            denied=c.get("/api/v1/metrics")
            assert denied.status_code==401
            headers={"Authorization":"Bearer "+token,"X-Request-ID":"untrusted-id"}
            missing=c.get("/api/v1/runs/secret-path?secret=private-query",headers=headers)
            assert missing.status_code==404
            assert len(missing.headers["x-request-id"])==32
            assert missing.headers["x-request-id"]!="untrusted-id"
            assert missing.headers["cache-control"]=="no-store"
            assert c.post("/api/v1/runs",content=b"x"*16385,headers=headers).status_code==413
            started=c.post("/api/v1/runs",json=config().model_dump(),headers=headers)
            assert started.status_code==202
            run_id=started.json()["runId"]
            # Poll with the same authenticated client.
            import time
            for _ in range(100):
                if c.get("/api/v1/runs/"+run_id,headers=headers).json()["status"]=="completed":
                    break
                time.sleep(.01)
            info=c.get("/api/v1/metrics",headers=headers).json()
            assert info["runEvents"]["queued"]==1 and info["runEvents"]["started"]==1
            assert info["runEvents"]["completed"]==1
            assert info["httpStatusClasses"]["4xx"]==3
            assert sum(info["durationBucketsMs"].values())==info["requests"]
            assert info["activeRequests"]>=1
    assert token not in caplog.text and "private-query" not in caplog.text
    assert "secret-path" not in caplog.text and "untrusted-id" not in caplog.text
    assert run_id in caplog.text
    entries=[json.loads(r.message) for r in caplog.records if r.message.startswith("{")]
    assert any(e.get("route")=="/api/v1/runs/{run_id}" for e in entries)

def test_unexpected_error_is_redacted(tmp_path,caplog):
    app=create_app(tmp_path/"db")
    @app.get("/test-failure")
    def fail():
        raise ValueError("private secret")
    with caplog.at_level(logging.INFO,logger="uvicorn.error"):
        with TestClient(app,base_url="http://localhost:8000") as c:
            r=c.get("/test-failure")
            assert r.status_code==500
            assert r.json()=={"detail":"Internal server error","requestId":r.headers["x-request-id"]}
            assert c.get("/api/v1/metrics").json()["unhandledRequestErrors"]==1
    assert "private secret" not in caplog.text

def test_latency_buckets_and_fixed_cardinality():
    m=t.Metrics()
    for duration,status in [(0,100),(12,200),(60,302),(200,403),(900,500),(2000,200),(6000,999)]:
        m.begin()
        m.finish(status,duration,status==500)
    info=m.snapshot()
    assert info["requests"]==7 and info["activeRequests"]==0
    assert set(info["durationBucketsMs"].values())=={1}
    assert info["httpStatusClasses"]["other"]==1 and info["unhandledRequestErrors"]==1
    for event in t.RUN_EVENTS:
        m.run(event,"a"*32)
    assert set(m.snapshot()["runEvents"].values())=={1}

def test_stream_failure_and_non_http_passthrough():
    async def run():
        metrics=t.Metrics()
        sent=[]
        async def receive():
            return {"type":"http.disconnect"}
        async def send(message):
            sent.append(message)
        async def app(scope,receive,send):
            if scope["type"]!="http":
                return
            await send({"type":"http.response.start","status":200,"headers":[]})
            raise RuntimeError("stream interrupted")
        middleware=t.RequestTelemetry(app,metrics)
        await middleware({"type":"lifespan"},receive,send)
        with pytest.raises(RuntimeError):
            await middleware({"type":"http","method":"CUSTOM"},receive,send)
        assert metrics.snapshot()["unhandledRequestErrors"]==1
        assert metrics.snapshot()["activeRequests"]==0
        assert sent[0]["status"]==200
    asyncio.run(run())
