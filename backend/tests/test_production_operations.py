import os
from pathlib import Path
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from codeforge import operations as o
from codeforge.api import create_app
from codeforge.store import Store

def test_database_and_storage_preflight(tmp_path,monkeypatch):
    path=tmp_path/"db"
    assert not o.database_ready(path) and not path.exists()
    Store(path)
    assert o.database_ready(path)
    monkeypatch.setattr(o.shutil,"disk_usage",lambda _:SimpleNamespace(free=o.MIN_FREE_BYTES))
    assert o.storage_ready(tmp_path)
    assert not o.storage_ready(tmp_path/"absent")
    monkeypatch.setattr(o.shutil,"disk_usage",lambda _:SimpleNamespace(free=0))
    assert not o.storage_ready(tmp_path)

def test_runtime_checks(monkeypatch):
    def docker(args,**kwargs):
        assert args[0]=="docker" and kwargs["timeout"]==3
        assert "CODEFORGE_AI_KEY" not in kwargs["env"]
        return SimpleNamespace(returncode=0)
    monkeypatch.setenv("CODEFORGE_AI_KEY","do-not-forward")
    monkeypatch.setattr(o.subprocess,"run",docker)
    assert o.docker_ready()
    monkeypatch.setattr(o.subprocess,"run",lambda *a,**k:SimpleNamespace(returncode=1))
    assert not o.docker_ready()
    def fail(*a,**k):
        raise subprocess.TimeoutExpired("docker",3)
    monkeypatch.setattr(o.subprocess,"run",fail)
    assert not o.docker_ready()
    monkeypatch.setattr(o,"version",lambda _:o.HARBOR_VERSION)
    monkeypatch.setattr(o.shutil,"which",lambda _: "/bin/harbor")
    assert o.harbor_ready()
    monkeypatch.setattr(o.shutil,"which",lambda _:None)
    assert not o.harbor_ready()
    monkeypatch.setattr(o,"version",lambda _:"0.0")
    assert not o.harbor_ready()
    def missing(_):
        raise o.PackageNotFoundError("harbor")
    monkeypatch.setattr(o,"version",missing)
    assert not o.harbor_ready()

def test_provider_configuration_only(monkeypatch):
    monkeypatch.delenv("CODEFORGE_AI_KEY",raising=False)
    assert not o.provider_ready()
    monkeypatch.setenv("CODEFORGE_AI_KEY","test")
    monkeypatch.setenv("CODEFORGE_AI_MODEL","qwen/qwen3-coder:free")
    monkeypatch.setenv("CODEFORGE_AI_ENDPOINT","http://example.com")
    assert not o.provider_ready()
    monkeypatch.setenv("CODEFORGE_AI_ENDPOINT","https://openrouter.ai/api/v1/chat/completions")
    assert o.provider_ready()

def test_readiness_api_and_development_scope(tmp_path,monkeypatch):
    for name in ("database_ready","storage_ready","docker_ready","harbor_ready","provider_ready"):
        monkeypatch.setattr(o,name,lambda *a:True)
    monkeypatch.setattr(o.shutil,"which",lambda _:"/bin/git")
    assert "harbor" not in o.readiness(tmp_path,tmp_path,"development",True)["checks"]
    with TestClient(create_app(tmp_path/"db"),base_url="http://localhost:8000") as c:
        result=c.get("/api/v1/readiness")
        assert result.status_code==200 and result.json()["status"]=="ready"
        assert result.json()["providerConnectivity"]=="not_checked"
        monkeypatch.setattr(o,"docker_ready",lambda:False)
        result=c.get("/api/v1/readiness")
        assert result.status_code==503 and not result.json()["checks"]["docker"]
        assert c.get("/api/v1/health").status_code==200

def test_consistent_snapshot_and_fresh_restore(tmp_path):
    source=tmp_path/"live.db"
    store=Store(source)
    store.create("one")
    store.update("one",status="completed",evidence={"task":"verified"})
    snap=tmp_path/"backup.db"
    assert o.backup_database(source,snap)==snap
    assert snap.stat().st_mode & 0o777==0o600
    assert not Path(str(snap)+"-wal").exists()
    store.create("later")
    restore=tmp_path/"restored.db"
    o.backup_database(snap,restore)
    copy=Store(restore)
    assert copy.read("one")[1]=={"task":"verified"}
    assert copy.read("later") is None
    original=snap.read_bytes()
    with pytest.raises(FileExistsError):
        o.backup_database(source,snap)
    assert snap.read_bytes()==original
    with pytest.raises(FileExistsError):
        o.backup_database(source,source)

def test_invalid_and_interrupted_snapshot(tmp_path,monkeypatch):
    source=tmp_path/"db"
    dest=tmp_path/"backup"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE unrelated (x TEXT)")
    with pytest.raises(sqlite3.Error):
        o.backup_database(source,dest)
    assert not dest.exists()
    Store(source)
    with pytest.raises(TimeoutError):
        o.backup_database(source,dest,timeout=-1)
    assert not dest.exists()
    assert set(p.name for p in tmp_path.iterdir())<={"db","db-wal","db-shm"}

def test_integrity_failure_does_not_publish(tmp_path,monkeypatch):
    source=tmp_path/"db"
    Store(source)
    real=o.sqlite3.connect
    class BrokenDestination:
        def __init__(self,db): self.db=db
        def execute(self,query):
            if query=="PRAGMA integrity_check":
                return SimpleNamespace(fetchall=lambda:[("corrupt",)])
            return self.db.execute(query)
        def close(self): self.db.close()
    class Source:
        def __init__(self,db): self.db=db
        def backup(self,dst,**kwargs): self.db.backup(dst.db,**kwargs)
        def close(self): self.db.close()
    monkeypatch.setattr(o,"read_only",lambda p:Source(real(p)))
    monkeypatch.setattr(o.sqlite3,"connect",lambda *a,**k:BrokenDestination(real(*a,**k)))
    with pytest.raises(ValueError,match="integrity"):
        o.backup_database(source,tmp_path/"backup")
    assert not (tmp_path/"backup").exists()

def test_run_storage_admission(tmp_path,monkeypatch):
    monkeypatch.setattr(o.shutil,"disk_usage",lambda _:SimpleNamespace(free=o.RUN_MIN_FREE_BYTES))
    assert o.run_storage_ready(tmp_path)
    monkeypatch.setattr(o.shutil,"disk_usage",lambda _:SimpleNamespace(free=o.RUN_MIN_FREE_BYTES-1))
    assert not o.run_storage_ready(tmp_path)
    def missing(_): raise OSError("missing")
    monkeypatch.setattr(o.shutil,"disk_usage",missing)
    assert not o.run_storage_ready(tmp_path)
