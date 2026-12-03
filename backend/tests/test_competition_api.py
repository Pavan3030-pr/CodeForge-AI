import threading
import time
from fastapi.testclient import TestClient
from codeforge.api import create_app
from codeforge.competition.baseline import COMMIT,REPOSITORY
from codeforge.competition.factory import FAMILIES
from codeforge.store import Store
from test_contracts import config

def competition_config():
    return config(repository=REPOSITORY,ref=COMMIT,count=5,families=list(FAMILIES)).model_dump()

def poll(client,ident,target):
    for _ in range(300):
        result=client.get("/api/v1/runs/"+ident).json()
        if result["status"] in target:
            return result
        time.sleep(.01)
    raise AssertionError("Run did not reach expected state")

class FakeService:
    def execute(self,conf,ident,stage,checkpoint,root):
        stage("repository","passed","Fixture source")
        stage("validation","running","Fixture validation")
        checkpoint()
        return False,{"schemaVersion":1,"runId":ident,"repository":REPOSITORY,"commit":COMMIT,"tasks":[],"benchmarks":[]}

def test_competition_rejects_other_repos_and_counts(tmp_path):
    with TestClient(create_app(tmp_path/"db",competition_factory=FakeService),base_url="http://localhost:8000") as client:
        assert client.get("/api/v1/health").json()["mode"]=="competition"
        assert client.get("/api/v1/competition/config").json()["ref"]==COMMIT
        assert client.post("/api/v1/runs",json=config().model_dump()).status_code==422
        assert client.post("/api/v1/runs",json={**competition_config(),"count":4}).status_code==422
        assert client.post("/api/v1/runs",json={**competition_config(),"ref":"main"}).status_code==422

def test_failed_run_retry_preserves_history(tmp_path):
    with TestClient(create_app(tmp_path/"db",competition_factory=FakeService),base_url="http://localhost:8000") as client:
        ident=client.post("/api/v1/runs",json=competition_config()).json()["runId"]
        original=poll(client,ident,{"failed"})
        assert original["events"][0]["stage"]=="repository"
        assert client.get(f"/api/v1/runs/{ident}/report").status_code==409
        retry=client.post(f"/api/v1/runs/{ident}/retry",json={})
        assert retry.status_code==202
        child=retry.json()["runId"]
        assert child!=ident
        assert poll(client,child,{"failed"})["retryOf"]==ident
        assert len(client.get("/api/v1/runs").json()["runs"])==2

def test_running_and_queued_cancel(tmp_path):
    entered=threading.Event()
    release=threading.Event()
    class Slow:
        def execute(self,conf,ident,stage,checkpoint,root):
            entered.set()
            assert release.wait(5)
            checkpoint()
            raise AssertionError("Cancelled run must not continue")
    with TestClient(create_app(tmp_path/"db",competition_factory=Slow),base_url="http://localhost:8000") as client:
        try:
            a=client.post("/api/v1/runs",json=competition_config()).json()["runId"]
            assert entered.wait(3)
            b=client.post("/api/v1/runs",json=competition_config()).json()["runId"]
            assert client.post("/api/v1/runs",json=competition_config()).status_code==429
            assert client.post(f"/api/v1/runs/{b}/cancel",json={}).json()["status"]=="cancelled"
            requested=client.post(f"/api/v1/runs/{a}/cancel",json={}).json()
            assert requested["cancelRequested"] and requested["status"]=="running"
        finally:
            release.set()
        assert poll(client,a,{"cancelled"})["status"]=="cancelled"
        assert client.get(f"/api/v1/runs/{b}").json()["status"]=="cancelled"

def test_cancel_recovery_and_terminal_immutability(tmp_path):
    s=Store(tmp_path/"db")
    s.create("a",competition_config(),"competition")
    s.update("a",status="running")
    s.cancel("a")
    reopened=Store(tmp_path/"db")
    assert reopened.read("a")[0]["status"]=="cancelled"
    reopened.update("a",status="completed")
    assert reopened.read("a")[0]["status"]=="cancelled"

def test_five_package_gate_exact_families(monkeypatch,tmp_path):
    from codeforge.competition import artifacts
    records=[{"task":f"click-task-{i:03d}","family":family,
              "requirements":[f"Distinct {word} feature"],"nop":{"trial_id":f"{i}-nop"},
              "oracle":{"trial_id":f"{i}-oracle"},"oracle_repeats":[{"trial_id":f"{i}-repeat-{j}"} for j in (2,3)],
              "mutations":[{"trial":{"trial_id":f"{i}-mutant-{j}"}} for j in (1,2,3)]} for i,(family,word) in enumerate(zip(FAMILIES,["alpha","beta","gamma","delta","epsilon"]),1)]
    manifest={"accepted":records,"matrix_and_mutation_ready":True}
    monkeypatch.setattr(artifacts,"load_manifest",lambda run:manifest)
    monkeypatch.setattr(artifacts,"verify_task",lambda run,record:tmp_path)
    assert artifacts.report(tmp_path)["fivePackageGate"]
    records[-1]["family"]="Authorization"
    assert not artifacts.report(tmp_path)["fivePackageGate"]
    records[-1]["family"]=list(FAMILIES)[-1]
    records[-1]["requirements"]=records[0]["requirements"]
    assert not artifacts.report(tmp_path)["fivePackageGate"]

def test_budget_cancellation_checkpoint():
    from codeforge.budget import Budget,RunCancelled
    import pytest
    def stop():
        raise RunCancelled("test")
    budget=Budget(1000,60,checkpoint=stop)
    with pytest.raises(RunCancelled):
        budget.seconds()

def test_native_baseline_integrity(tmp_path):
    import json
    import pytest
    from codeforge.competition.artifacts import verify_baseline,ArtifactError
    record={"ids":["old","skip"],"passed":["old"],"failed":[],"skipped":["skip"],"invalid":[],"nonassertion":[],"exit":0}
    (tmp_path/"baseline.json").write_text(json.dumps({"repository":REPOSITORY,"commit":COMMIT,**record}))
    (tmp_path/"baseline-tests.log").write_text("CODEFORGE_PYTEST "+json.dumps(record)+"\n")
    assert verify_baseline(tmp_path)==({"old"},{"skip"})
    record["passed"]=[]
    (tmp_path/"baseline-tests.log").write_text("CODEFORGE_PYTEST "+json.dumps(record)+"\n")
    with pytest.raises(ArtifactError):
        verify_baseline(tmp_path)

def test_universal_plan_cannot_enter_competition_execution(tmp_path):
    with TestClient(create_app(tmp_path/"db",competition_factory=FakeService),base_url="http://localhost:8000") as client:
        plan={"schemaVersion":1,"mode":"universal","execution":"planning-only","config":competition_config(),"difficulty":"mixed"}
        assert client.post("/api/v1/runs",json=plan).status_code==422
        assert client.post("/api/v1/runs",json={**competition_config(),"mode":"universal"}).status_code==422
        assert client.get("/api/v1/runs").json()["runs"]==[]
