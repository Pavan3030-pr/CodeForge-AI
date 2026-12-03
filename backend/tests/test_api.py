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
        for invalid in ({"adapter":"cpp-ctest-v1"},{"difficulty":"unknown"},{"authorized":False}):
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
