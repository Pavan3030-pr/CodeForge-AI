import time
from fastapi.testclient import TestClient
from codeforge.api import create_app
from codeforge.store import Store
from test_contracts import config

class Stub:
    def execute(self, conf, run_id, stage):
        stage("repository", "passed", "Fixture")
        return {"schemaVersion":1,"runId":run_id,"repository":conf.repository,
                "commit":"a"*40,"tasks":[],"benchmarks":[]}

def test_api_contract(tmp_path):
    with TestClient(create_app(tmp_path / "db.sqlite", lambda: Stub()), base_url="http://localhost:8000") as client:
        assert client.get("/api/v1/health").json()["status"] == "ok"
        assert client.get("/api/v1/health", headers={"Host":"evil.example"}).status_code == 400
        assert client.get("/api/v1/runs/unknown").status_code == 404
        response = client.post("/api/v1/runs", json=config().model_dump())
        assert response.status_code == 202
        run_id = response.json()["runId"]
        for _ in range(100):
            if client.get("/api/v1/runs/"+run_id).json()["status"] == "completed":
                break
            time.sleep(.02)
        assert client.get("/api/v1/runs/"+run_id+"/evidence").json()["runId"] == run_id
        assert client.post("/api/v1/runs", json=config().model_dump(),
                           headers={"Origin":"https://evil.example"}).status_code == 403

def test_missing_provider(tmp_path, monkeypatch):
    monkeypatch.delenv("CODEFORGE_AI_KEY", raising=False)
    with TestClient(create_app(tmp_path / "db.sqlite", mode="development"), base_url="http://localhost:8000") as client:
        assert client.post("/api/v1/runs", json=config().model_dump()).status_code == 503

def test_restart_marks_incomplete_failed(tmp_path):
    path = tmp_path / "db.sqlite"
    s = Store(path)
    s.create("run")
    s.update("run", status="running", stage=("repository","running","Working"))
    restarted = Store(path)
    assert restarted.read("run")[0]["status"] == "failed"


def universal_config(**overrides):
    return {**config().model_dump(), "adapter":"python-unittest-v1",
            "difficulty":"hard", "authorized":True, **overrides}

def test_universal_api_contract_and_retry(tmp_path):
    class Failing:
        def execute(self, conf, run_id, stage):
            assert conf.adapter=="python-unittest-v1"
            assert conf.difficulty=="hard"
            assert conf.authorized is True
            raise RuntimeError("Fixture failure")
    with TestClient(create_app(tmp_path/"db", lambda:Failing()),base_url="http://localhost:8000") as c:
        payload=universal_config()
        assert c.post("/api/v1/runs",json=payload).status_code==422
        for invalid in ({"adapter":"unknown"},{"difficulty":"unknown"},{"authorized":False},{"model":"vendor/paid"},{"model":""}):
            assert c.post("/api/v1/universal/runs",json=universal_config(**invalid)).status_code==422
        result=c.post("/api/v1/universal/runs",json=payload)
        assert result.status_code==202
        run_id=result.json()["runId"]
        from test_competition_api import poll
        state=poll(c,run_id,{"failed"})
        assert state["config"]==payload and state["mode"]=="development"
        assert c.post("/api/v1/runs/"+run_id+"/resume",json={}).status_code==409
        child=c.post("/api/v1/runs/"+run_id+"/retry",json={})
        assert child.status_code==202
        retried=poll(c,child.json()["runId"],{"failed"})
        assert retried["retryOf"]==run_id and retried["config"]==payload
        assert c.get("/api/v1/runs/"+run_id+"/packages").status_code==409

def test_universal_endpoint_cannot_enter_competition(tmp_path):
    from test_competition_api import FakeService, competition_config
    with TestClient(create_app(tmp_path/"db",competition_factory=FakeService),base_url="http://localhost:8000") as c:
        payload=universal_config(**competition_config())
        assert c.post("/api/v1/universal/runs",json=payload).status_code==409
        assert c.get("/api/v1/runs").json()["runs"]==[]

def test_universal_success_returns_only_development_evidence(tmp_path):
    from test_competition_api import poll
    with TestClient(create_app(tmp_path/"db", lambda:Stub()),base_url="http://localhost:8000") as c:
        payload=universal_config()
        r=c.post("/api/v1/universal/runs",json=payload)
        assert r.status_code==202
        ident=r.json()["runId"]
        assert poll(c,ident,{"completed"})["config"]==payload
        assert c.get("/api/v1/runs/"+ident+"/evidence").json()["runId"]==ident
        assert c.get("/api/v1/runs/"+ident+"/report").status_code==409


def test_named_free_model_selection_and_profile(monkeypatch):
    from codeforge.api import development_engine
    from codeforge.contracts import UniversalRunConfig
    monkeypatch.setenv("CODEFORGE_AI_KEY","test-key")
    monkeypatch.setenv("CODEFORGE_AI_MODEL","vendor/default:free")
    monkeypatch.setenv("CODEFORGE_AI_ENDPOINT","https://openrouter.ai/api/v1/chat/completions")
    for adapter in ("python-unittest-v1","typescript-node-v1","cpp-ctest-v1","java-junit-v1"):
        engine=development_engine(UniversalRunConfig.model_validate(universal_config(adapter=adapter,model="vendor/selected:free")))
        assert engine.provider.model=="vendor/selected:free"
        assert engine.sandbox.compiled==(adapter!="python-unittest-v1")
    assert development_engine(config()).provider.model=="vendor/default:free"
    assert UniversalRunConfig.model_validate(universal_config(model=None)).model is None

def test_real_pipeline_receives_cooperative_checkpoint(tmp_path, monkeypatch):
    from codeforge.pipeline import Pipeline
    from test_pipeline import FixtureProvider
    from codeforge.sandbox import DockerSandbox
    from test_competition_api import poll
    def execute(engine, conf, ident, stage):
        assert callable(engine.checkpoint)
        engine.checkpoint()
        return {"runId":ident}
    monkeypatch.setattr(Pipeline,"execute",execute)
    with TestClient(create_app(tmp_path/"db",lambda:Pipeline(FixtureProvider(),DockerSandbox())),base_url="http://localhost:8000") as c:
        r=c.post("/api/v1/universal/runs",json=universal_config())
        assert r.status_code==202
        assert poll(c,r.json()["runId"],{"completed"})["status"]=="completed"

def test_public_development_disallows_universal_execution(tmp_path,monkeypatch):
    monkeypatch.setenv("CODEFORGE_PUBLIC_ORIGIN","https://example.com")
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN","a"*32)
    with TestClient(create_app(tmp_path/"db",lambda:Stub()),base_url="http://localhost:8000") as c:
        assert c.post("/api/v1/universal/runs",json=universal_config(),headers={"Origin":"https://example.com","Authorization":"Bearer "+"a"*32}).status_code==409


def test_private_universal_resume_and_final_evidence(tmp_path,monkeypatch):
    from codeforge.pipeline import Pipeline
    from codeforge.recovery import encode_checkpoint
    from test_universal_recovery import checkpoint, conf
    from test_pipeline import FixtureProvider
    from codeforge.sandbox import DockerSandbox
    from test_competition_api import poll
    path=tmp_path/"db"
    cfg=conf()
    original="a"*32
    store=Store(path)
    store.create(original,cfg.model_dump(exclude_none=True))
    store.update(original,status="running",evidence=encode_checkpoint(checkpoint(cfg)))
    def execute(engine,configuration,ident,stage):
        assert engine.resume_state.tasks==checkpoint(cfg).tasks
        assert callable(engine.save_progress)
        engine.save_progress(encode_checkpoint(checkpoint(cfg)))
        return {"runId":ident,"tasks":engine.resume_state.tasks}
    monkeypatch.setattr(Pipeline,"execute",execute)
    with TestClient(create_app(path,lambda:Pipeline(FixtureProvider(),DockerSandbox())),base_url="http://localhost:8000") as c:
        status=c.get("/api/v1/runs/"+original).json()
        assert status["status"]=="failed" and status["recoverableCandidates"]==1
        assert c.get("/api/v1/runs/"+original+"/evidence").status_code==409
        r=c.post("/api/v1/runs/"+original+"/resume",json={})
        assert r.status_code==202
        child=r.json()["runId"]
        state=poll(c,child,{"completed"})
        assert state["retryOf"]==original and "recoverableCandidates" not in state
        assert c.get("/api/v1/runs/"+child+"/evidence").json()["runId"]==child
        assert c.post("/api/v1/runs/"+child+"/resume",json={}).status_code==409

def test_resume_checkpoint_rejects_wrong_model_or_engine(tmp_path):
    from codeforge.pipeline import Pipeline
    from codeforge.recovery import encode_checkpoint
    from test_universal_recovery import checkpoint, conf
    from test_pipeline import FixtureProvider
    from codeforge.sandbox import DockerSandbox
    cfg=conf()
    path=tmp_path/"db"
    ident="a"*32
    store=Store(path)
    store.create(ident,cfg.model_dump(exclude_none=True))
    store.update(ident,status="failed",evidence=encode_checkpoint(checkpoint(cfg)))
    class Wrong(FixtureProvider): model="changed"
    for factory in (lambda:Stub(),lambda:Pipeline(Wrong(),DockerSandbox())):
        with TestClient(create_app(path,factory),base_url="http://localhost:8000") as c:
            assert c.post("/api/v1/runs/"+ident+"/resume",json={}).status_code==409

def test_public_or_legacy_checkpoint_resume_is_blocked(tmp_path,monkeypatch):
    from codeforge.recovery import encode_checkpoint
    from test_universal_recovery import checkpoint, conf
    path=tmp_path/"db"
    cfg=conf()
    store=Store(path)
    for ident,configuration,mode in (("a"*32,cfg.model_dump(exclude_none=True),"development"),
                                      ("b"*32,config().model_dump(),"development"),
                                      ("c"*32,cfg.model_dump(exclude_none=True),"competition")):
        store.create(ident,configuration,mode)
        store.update(ident,status="failed",evidence=encode_checkpoint(checkpoint(cfg)))
    with TestClient(create_app(path,lambda:Stub()),base_url="http://localhost:8000") as c:
        for ident in ("b"*32,"c"*32):
            assert c.post("/api/v1/runs/"+ident+"/resume",json={}).status_code==409
    monkeypatch.setenv("CODEFORGE_PUBLIC_ORIGIN","https://example.com")
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN","a"*32)
    with TestClient(create_app(path,lambda:Stub()),base_url="http://localhost:8000") as c:
        headers={"Origin":"https://example.com","Authorization":"Bearer "+"a"*32}
        for action in ("retry","resume"):
            assert c.post("/api/v1/runs/"+("a"*32)+"/"+action,json={},headers=headers).status_code==409

def test_legacy_pipeline_does_not_persist_universal_checkpoints(tmp_path,monkeypatch):
    from codeforge.pipeline import Pipeline
    from test_pipeline import FixtureProvider
    from codeforge.sandbox import DockerSandbox
    from test_competition_api import poll
    def execute(engine, conf, ident, stage):
        assert engine.save_progress is None and callable(engine.checkpoint)
        return {"runId":ident}
    monkeypatch.setattr(Pipeline,"execute",execute)
    with TestClient(create_app(tmp_path/"db",lambda:Pipeline(FixtureProvider(),DockerSandbox())),base_url="http://localhost:8000") as c:
        ident=c.post("/api/v1/runs",json=config().model_dump()).json()["runId"]
        assert poll(c,ident,{"completed"})["status"]=="completed"
