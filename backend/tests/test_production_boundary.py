import asyncio
import pytest
from fastapi.testclient import TestClient
from codeforge.api import create_app
from codeforge.boundary import BodyLimit, allowed_origins, LOCAL_ORIGINS

@pytest.mark.parametrize("origin",["http://example.com","https://","https://user@example.com","https://user:pass@example.com",
 "https://example.com/path","https://example.com?q=x","https://example.com#x","https://example.com/","https://example.com:99999",
 "https://example.com:0","https://[::1]","https://*.example.com","https://example.com?"])
def test_invalid_public_origin(origin):
    with pytest.raises(ValueError,match="CODEFORGE_PUBLIC_ORIGIN"):
        allowed_origins(origin,"a"*32)

def test_production_origin_requires_token_and_keeps_api_private(tmp_path,monkeypatch):
    assert allowed_origins("","")==LOCAL_ORIGINS
    assert allowed_origins("https://example.com:8443","a"*32)=={"https://example.com:8443"}
    monkeypatch.setenv("CODEFORGE_PUBLIC_ORIGIN","https://example.com")
    monkeypatch.delenv("CODEFORGE_OPERATOR_TOKEN",raising=False)
    with pytest.raises(ValueError,match="CODEFORGE_PUBLIC_ORIGIN"):
        create_app(tmp_path/"bad")
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN","a"*32)
    with TestClient(create_app(tmp_path/"db"),base_url="http://localhost:8000") as c:
        assert c.get("/api/v1/health").status_code==401
        h={"Authorization":"Bearer "+"a"*32,"Origin":"https://example.com"}
        assert c.post("/api/v1/runs",json={},headers=h).status_code==422
        assert c.post("/api/v1/runs",json={},headers={**h,"Origin":"http://localhost:5173"}).status_code==403
        assert c.get("/api/v1/health",headers={**h,"Host":"example.com"}).status_code==400

def invoke(headers,messages,*,method="POST",kind="http",timeout=10):
    async def run():
        called=[]
        sent=[]
        queue=iter(messages)
        async def receive():
            return next(queue)
        async def send(message):
            sent.append(message)
        async def app(scope,receive,send):
            called.append(True)
            if scope["type"]=="http" and scope["method"]=="POST":
                called.append(await receive())
                called.append(await receive())
        await BodyLimit(app,timeout=timeout)({"type":kind,"method":method,"headers":headers},receive,send)
        return called,sent
    return asyncio.run(run())

@pytest.mark.parametrize("headers",[
 [],[(b"content-length",b"1"),(b"content-length",b"1")],
 [(b"content-length",b"x")],[(b"content-length",b"16385")],
 [(b"content-length",b"1"),(b"transfer-encoding",b"chunked")]])
def test_bad_request_headers(headers):
    called,sent=invoke(headers,[])
    assert not called and sent[0]["status"]==413

@pytest.mark.parametrize("messages,status",[
 ([{"type":"http.request","body":b"x"*16385}],413),
 ([{"type":"http.request","body":b"12","more_body":True},{"type":"http.request","body":b"3"}],400),
 ([{"type":"http.disconnect"}],400),
 ([{"type":"http.request"}],400)])
def test_actual_body_framing(messages,status):
    called,sent=invoke([(b"content-length",b"2")],messages)
    assert not called and sent[0]["status"]==status

def test_body_replayed_once_and_nonpost_passthrough():
    called,sent=invoke([(b"content-length",b"2")],[{"type":"http.request","body":b"a","more_body":True},
       {"type":"http.request","body":b"b"},{"type":"http.disconnect"}])
    assert called==[True,{"type":"http.request","body":b"ab","more_body":False},{"type":"http.disconnect"}]
    assert not sent
    assert invoke([],[],method="GET")[0]==[True]
    assert invoke([],[],kind="lifespan")[0]==[True]

def test_stalled_body_times_out():
    called,sent=invoke([(b"content-length",b"2")],[],timeout=0)
    assert not called and sent[0]["status"]==408

def test_production_api_origin_auth_and_privacy(tmp_path,monkeypatch):
    token="a"*32
    origin="https://example.com"
    monkeypatch.setenv("CODEFORGE_PUBLIC_ORIGIN",origin)
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    auth=[("Authorization","Bearer "+token)]
    with TestClient(create_app(tmp_path/"db"),base_url="http://localhost:8000") as c:
        assert c.get("/api/v1/health",headers=auth).status_code==200
        assert c.post("/api/v1/runs",json={},headers=auth).status_code==403
        for value in ("null","",origin+"/","https://evil.example"):
            assert c.get("/api/v1/health",headers=auth+[("Origin",value)]).status_code==403
        assert c.get("/api/v1/health",headers=auth+[("Origin",origin),("Origin",origin)]).status_code==403
        assert c.get("/api/v1/health",headers=auth+auth).status_code==401
        assert c.get("/api/v1/health",headers={"Authorization":"Bearer "+"b"*32}).status_code==401
        for path in ("/docs","/redoc","/openapi.json"):
            assert c.get(path,headers=auth).status_code==404
        r=c.post("/api/v1/runs",json={"private_field":"private_secret"},headers=auth+[("Origin",origin)])
        assert r.status_code==422
        assert "private_field" not in r.text and "private_secret" not in r.text
        assert r.headers["cache-control"]=="no-store"
        assert r.headers["x-frame-options"]=="DENY"
        assert r.headers["referrer-policy"]=="no-referrer"
        assert r.headers["permissions-policy"]=="camera=(), microphone=(), geolocation=()"
        assert r.headers["cross-origin-resource-policy"]=="same-origin"
        assert "access-control-allow-origin" not in r.headers
        preflight=c.options("/api/v1/runs",headers={"Origin":"https://evil.example","Access-Control-Request-Method":"POST"})
        assert preflight.status_code==403 and "access-control-allow-origin" not in preflight.headers
        denied=c.get("/api/v1/runs")
        assert denied.status_code==401 and denied.headers["cache-control"]=="no-store"

def test_local_api_still_allows_local_origin_and_no_origin(tmp_path,monkeypatch):
    monkeypatch.delenv("CODEFORGE_PUBLIC_ORIGIN",raising=False)
    monkeypatch.delenv("CODEFORGE_OPERATOR_TOKEN",raising=False)
    with TestClient(create_app(tmp_path/"db"),base_url="http://localhost:8000") as c:
        assert c.get("/api/v1/health").status_code==200
        assert c.get("/api/v1/health",headers={"Origin":"http://localhost:5173"}).status_code==200
        assert c.post("/api/v1/runs",json={}).status_code==422
        assert c.get("/docs").status_code==200

def test_failed_authentication_budget_does_not_lock_valid_operator(tmp_path,monkeypatch):
    token="a"*32
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    with TestClient(create_app(tmp_path/"db"),base_url="http://localhost:8000") as c:
        for _ in range(12):
            assert c.get("/api/v1/health").status_code==401
        r=c.get("/api/v1/runs",headers={"Authorization":"Bearer wrong"})
        assert r.status_code==429 and r.headers["retry-after"]=="60"
        assert c.get("/api/v1/health",headers={"Authorization":"Bearer "+token}).status_code==200

def test_authentication_failure_window_expires():
    from codeforge.boundary import AuthenticationFailures
    clock=[0]
    limiter=AuthenticationFailures(limit=2,window=60,clock=lambda:clock[0])
    assert limiter.allow_failure() and limiter.allow_failure()
    assert not limiter.allow_failure()
    clock[0]=59
    assert not limiter.allow_failure()
    clock[0]=60
    assert limiter.allow_failure()

@pytest.mark.parametrize("target",["run","output","manifest"])
def test_api_refuses_symlinked_artifact_ancestors(tmp_path,target):
    from codeforge.store import Store
    db=tmp_path/"db"
    ident="a"*32
    store=Store(db)
    store.create(ident,mode="competition")
    store.update(ident,status="failed")
    root=tmp_path/"competition-runs"
    root.mkdir()
    outside=tmp_path/"outside"
    outside.mkdir()
    (outside/"manifest.json").write_text("private")
    if target=="run":
        (outside/"output").mkdir()
        (outside/"output/manifest.json").write_text("private")
        (root/ident).symlink_to(outside,target_is_directory=True)
    else:
        (root/ident).mkdir()
        if target=="output":
            (root/ident/"output").symlink_to(outside,target_is_directory=True)
        else:
            (root/ident/"output").mkdir()
            (root/ident/"output/manifest.json").symlink_to(outside/"manifest.json")
    with TestClient(create_app(db),base_url="http://localhost:8000") as c:
        r=c.get(f"/api/v1/runs/{ident}/report")
        assert r.status_code==409 and r.json()["detail"]=="Unsafe competition evidence path"
        assert "private" not in r.text

def test_production_run_refuses_low_disk_before_engine(tmp_path,monkeypatch):
    from codeforge import api
    from test_competition_api import competition_config
    token="a"*32
    origin="https://example.com"
    monkeypatch.setenv("CODEFORGE_PUBLIC_ORIGIN",origin)
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    monkeypatch.setattr(api,"run_storage_ready",lambda _:False)
    def forbidden(): pytest.fail("engine created with insufficient storage")
    with TestClient(create_app(tmp_path/"db",competition_factory=forbidden),base_url="http://localhost:8000") as c:
        headers={"Authorization":"Bearer "+token,"Origin":origin}
        r=c.post("/api/v1/runs",json=competition_config(),headers=headers)
        assert r.status_code==503 and "storage" in r.json()["detail"]
        assert c.get("/api/v1/runs",headers=headers).json()["runs"]==[]
    monkeypatch.setattr(api,"run_storage_ready",lambda _:True)
    def unavailable(): raise RuntimeError("fixture")
    with TestClient(create_app(tmp_path/"db2",competition_factory=unavailable),base_url="http://localhost:8000") as c:
        assert c.post("/api/v1/runs",json=competition_config(),headers=headers).json()["detail"]=="Backend provider configuration unavailable"

def test_evidence_verification_concurrency_and_release(tmp_path,monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from codeforge import api
    from codeforge.store import Store
    ident="b"*32
    db=tmp_path/"db"
    store=Store(db)
    store.create(ident,mode="competition")
    store.update(ident,status="failed")
    out=tmp_path/"competition-runs"/ident/"output"
    out.mkdir(parents=True)
    (out/"manifest.json").write_text("{}")
    entered=threading.Event()
    release=threading.Event()
    def report(_):
        entered.set()
        assert release.wait(5)
        return {"verified":0}
    monkeypatch.setattr(api.artifacts,"report",report)
    with TestClient(create_app(db),base_url="http://localhost:8000") as c:
        path=f"/api/v1/runs/{ident}/report"
        with ThreadPoolExecutor(max_workers=1) as pool:
            first=pool.submit(c.get,path)
            try:
                assert entered.wait(3)
                denied=c.get(path)
                assert denied.status_code==429 and denied.headers["retry-after"]=="2"
            finally:
                release.set()
            assert first.result(timeout=5).status_code==200
        assert c.get(path).status_code==200
