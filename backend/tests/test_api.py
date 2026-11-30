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
