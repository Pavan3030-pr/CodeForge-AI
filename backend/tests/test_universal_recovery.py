"""Private checkpoint integrity and deterministic interrupted-run recovery."""
import json
from dataclasses import replace
import pytest
from codeforge import pipeline as p
from codeforge.budget import RunCancelled
from codeforge.contracts import UniversalRunConfig
from codeforge.recovery import UniversalCheckpoint, decode_checkpoint, encode_checkpoint, digest
from codeforge.sandbox import Result
from codeforge.store import Store
from test_contracts import config
from test_pipeline import FixtureProvider, load_source

def conf(**kwargs):
    return UniversalRunConfig.model_validate({**config(count=2).model_dump(),
        "adapter":"python-unittest-v1","difficulty":"mixed","authorized":True,**kwargs})

def checkpoint(cfg=None):
    return UniversalCheckpoint(configuration=cfg or conf(), commit="a"*40,
        model=FixtureProvider.model, originalTests=1,
        tasks=[p.Pipeline.rejected(0,"Business rules","Fixture rejection")],
        benchmarks=[],fingerprints=[],titles=[],reportedTokens=100,sessions=1)

def test_checkpoint_corruption_and_configuration():
    cfg=conf()
    original=checkpoint(cfg)
    record=encode_checkpoint(original)
    assert decode_checkpoint(record,cfg)==original
    with pytest.raises(ValueError): decode_checkpoint(None,cfg)
    record["payload"]["reportedTokens"]=1
    with pytest.raises(ValueError): decode_checkpoint(record,cfg)
    record["sha256"]=digest(record["payload"])
    with pytest.raises(ValueError): decode_checkpoint(record,conf(count=3))
    record["payload"]["tasks"]*=3
    record["sha256"]=digest(record["payload"])
    with pytest.raises(ValueError): decode_checkpoint(record,cfg)
    record["payload"]["commit"]="invalid"
    record["sha256"]=digest(record["payload"])
    with pytest.raises(ValueError): decode_checkpoint(record,cfg)

class Sandbox:
    def run(self,*args): return Result(tests=1,exit_code=0)

def test_restart_resumes_at_completed_candidate_boundary(tmp_path,monkeypatch):
    cfg=conf()
    path=tmp_path/"db"
    store=Store(path)
    ident="a"*32
    store.create(ident,cfg.model_dump(exclude_none=True))
    store.update(ident,status="running")
    class Interrupt(FixtureProvider):
        def generate(self,role,prompt,budget):
            if role=="requirements" and "Apply bounded discount" in prompt:
                raise RunCancelled("interrupted second candidate")
            return super().generate(role,prompt,budget)
    engine=p.Pipeline(Interrupt(),Sandbox(),save_progress=lambda value:store.update(ident,evidence=value))
    monkeypatch.setattr(engine,"generate_and_validate",lambda *args:{"status":"rejected"})
    with pytest.raises(RunCancelled):
        engine.execute(cfg,ident,lambda *args:None,source_loader=load_source)
    restarted=Store(path)
    state,saved=restarted.read(ident)
    assert state["status"]=="failed" and state["recoverableCandidates"]==1
    recovered=decode_checkpoint(saved,cfg)
    calls=[]
    def source_loader(c,root,budget):
        assert c.ref=="a"*40
        return load_source(c,root,budget)
    class Next(FixtureProvider):
        def generate(self,role,prompt,budget):
            calls.append(role)
            data=super().generate(role,prompt,budget)
            if role=="requirements":
                assert "Apply bounded discount" in prompt
                data.update(title="Independent second task",requirements=["A different behavior rule.","A distinct edge case."])
            return data
    final=p.Pipeline(Next(),Sandbox(),resume_state=recovered,save_progress=lambda value:None)
    monkeypatch.setattr(final,"generate_and_validate",lambda *args:{"status":"rejected"})
    result=final.execute(cfg,"b"*32,lambda *args:None,source_loader=source_loader)
    assert calls==["requirements"]
    assert result["tasks"][0]==recovered.tasks[0]
    assert [task["id"] for task in result["tasks"]]==["task-001","task-002"]
    assert result["provenance"]["resumedCandidates"]==1
    assert result["provenance"]["executionSessions"]==2
    assert result["provenance"]["priorCheckpointModelTokensReported"]==100
    assert result["provenance"]["modelTokensReported"]==200

@pytest.mark.parametrize("mode",["commit","adapter","regression","model"])
def test_resume_rejects_runtime_drift(mode):
    cfg=conf()
    saved=checkpoint(cfg)
    class Provider(FixtureProvider):
        model="different-model" if mode=="model" else FixtureProvider.model
    class Runner(Sandbox):
        def run(self,*args):
            return Result(tests=2 if mode=="regression" else 1,exit_code=0)
    def loader(c,root,budget):
        source=load_source(c,root,budget)
        return replace(source,commit="b"*40 if mode=="commit" else source.commit,
                       adapter="java-junit-v1" if mode=="adapter" else source.adapter)
    with pytest.raises(RuntimeError,match="Checkpoint source"):
        p.Pipeline(Provider(),Runner(),resume_state=saved).execute(cfg,"resumed",lambda *a:None,source_loader=loader)

def test_invalid_spec_is_durably_recorded(monkeypatch):
    records=[]
    class Invalid(FixtureProvider):
        def generate(self,*args): return {}
    result=p.Pipeline(Invalid(),Sandbox(),save_progress=records.append).execute(
        conf(count=1),"run",lambda *a:None,source_loader=load_source)
    assert decode_checkpoint(records[0],conf(count=1)).tasks==result["tasks"]
