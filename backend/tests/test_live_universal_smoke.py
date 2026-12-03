import importlib.util
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
import pytest
# The operator CLI is intentionally outside the installed codeforge package.
# Resolve its committed path without depending on pytest's working directory.
spec = importlib.util.spec_from_file_location(
    "live_universal_smoke", Path(__file__).resolve().parents[1] / "scripts" / "live_universal_smoke.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)

def test_active_runs_is_read_only(tmp_path):
    database = tmp_path / "runs.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE runs (state TEXT)")
        db.executemany("INSERT INTO runs VALUES (?)", [(json.dumps({"status": status}),)
                       for status in ("queued", "running", "failed", "completed")])
    before = database.read_bytes()
    assert smoke.active_runs(database) == 2
    assert database.read_bytes() == before

@pytest.mark.parametrize("adapter", list(smoke.FIXTURES))
def test_fixture_source_scope(tmp_path, adapter):
    source = smoke.loader_for(adapter, "a"*40)(None, tmp_path / "source", None)
    assert source.adapter == adapter and source.commit == "a"*40 and source.editable

def test_private_output_is_not_overwritten(tmp_path):
    path = tmp_path / "report.json"
    smoke.write_private(path, {"verified": False})
    assert os.stat(path).st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        smoke.write_private(path, {"verified": True})
    assert json.loads(path.read_text()) == {"verified": False}

@pytest.mark.parametrize("cost,accepted,expected", [(0,1,True),(None,1,False),(0,0,False)])
def test_live_acceptance_requires_actual_acceptance_and_zero_cost(tmp_path,monkeypatch,cost,accepted,expected):
    class Engine:
        def __init__(self,*args): pass
        def execute(self,*args,**kwargs):
            return {"provenance":{"accepted":accepted,"attempted":1}}
    monkeypatch.setattr(smoke,"Pipeline",Engine)
    provider=SimpleNamespace(model="vendor/model:free",usage=[{"cost_usd":cost,"total_tokens":100}],blocked=None)
    result=smoke.run_profile("python-unittest-v1","a"*40,1,60000,900,provider,tmp_path)
    assert result["passed"] is expected
    evidence=json.loads((tmp_path/"python-unittest-v1.json").read_text())["evidence"]
    assert evidence["provenance"]["fixtureOnly"] and evidence["provenance"]["notForSubmission"]


def test_summary_includes_only_failed_checks(tmp_path,monkeypatch):
    class Engine:
        def __init__(self,*args): pass
        def execute(self,*args,**kwargs):
            return {"provenance":{"accepted":0,"attempted":1},"tasks":[{"id":"task-001","status":"rejected",
                "referencePatch":"not in summary","checks":[{"name":"baseline","outcome":"pass","detail":"ok"},
                {"name":"mutation_generation","outcome":"error","detail":"provider_invalid_response"}]}]}
    monkeypatch.setattr(smoke,"Pipeline",Engine)
    provider=SimpleNamespace(model="vendor/model:free",usage=[{"cost_usd":0,"total_tokens":100}],blocked=None)
    result=smoke.run_profile("python-unittest-v1","a"*40,1,60000,900,provider,tmp_path)
    assert result["rejections"]==[{"taskId":"task-001","checks":[{"name":"mutation_generation","outcome":"error","detail":"provider_invalid_response"}]}]
    assert not result["passed"]
