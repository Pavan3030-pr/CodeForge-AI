"""Orchestration contract tests. External provider/Harbor boundaries are mocked;
real container behavior is tested separately in harbor_smoke.py."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
import subprocess
import pytest
from codeforge.competition import factory as f, evaluation as e, service as s
from codeforge.competition import __main__ as cli
from codeforge.competition.baseline import COMMIT, REPOSITORY
from codeforge.budget import Budget, BudgetExceeded, RunCancelled
from codeforge.provider import ProviderFailure, ChatProvider
from codeforge.contracts import Spec
from test_contracts import config

WORDS=["alpha","bravo","charlie","delta","echo"]
def spec_for(family):
    w=WORDS[list(f.FAMILIES).index(family)]
    return Spec(title=f"Add {w} conversion",family=family,difficulty="easy",
        requirements=[f"Support {w} input conversion",f"Preserve {w} output behavior"])

class Generator:
    model="test-provider"
    usage=[]
    def generate(self,role,prompt,budget):
        assert role=="task requirements"
        family=next(k for k in f.FAMILIES if "Family: "+k in prompt)
        return spec_for(family).model_dump()

@pytest.fixture
def orchestration(monkeypatch):
    monkeypatch.setattr(f,"prepare_clone",lambda root,budget:root)
    monkeypatch.setattr(f,"run_baseline",lambda *args:{"passed":["old"],"skipped":[]})
    monkeypatch.setattr(f,"upstream_snapshot",lambda *args:"a"*40)
    monkeypatch.setattr(f,"index",lambda *args:[])
    monkeypatch.setattr(f,"symbols",lambda *args:["symbol:1-2"])
    monkeypatch.setattr(f,"review_candidate",lambda *args:{"verdict":"novel","rationale":"fixture"})
    def build(root,candidate,provider,budget,spec,context,baseline,**kwargs):
        task=candidate/"task"
        task.mkdir()
        (task/"instruction.md").write_text(spec.title)
        return task,{"sha256":{}}
    monkeypatch.setattr(f,"build_candidate",build)
    return build

def read_manifest(out):
    return json.loads((out/"manifest.json").read_text())

def test_five_family_orchestration(tmp_path,orchestration):
    out=tmp_path/"out"
    events=[]
    assert f.generate(tmp_path,out,Generator(),progress=lambda *x:events.append(x))
    m=read_manifest(out)
    assert m["matrix_and_mutation_ready"] and not m["submission_ready"]
    assert len(m["accepted"])==5 and len(m["attempts"])==5
    assert all(a["category"]=="accepted" and a["duration_ms"]>=0 and a["tokens_reported"]==0 for a in m["attempts"])
    assert len(m["attempts"][-1]["similarity"])==4
    assert {r["family"] for r in m["accepted"]}==set(f.FAMILIES)
    assert events[-1][0]=="export"
    assert len(list((out/"tasks").iterdir()))==5
    with pytest.raises(FileExistsError):
        f.generate(tmp_path,out,Generator())

def test_rejected_family_does_not_block_others(tmp_path,monkeypatch,orchestration):
    first=next(iter(f.FAMILIES))
    def build(root,candidate,provider,budget,spec,context,baseline,**kwargs):
        if spec.family==first:
            raise ValueError("fixture rejection")
        return orchestration(root,candidate,provider,budget,spec,context,baseline,**kwargs)
    monkeypatch.setattr(f,"build_candidate",build)
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,Generator())
    m=read_manifest(out)
    assert len(m["accepted"])==4 and len(m["attempts"])==7
    assert all(x["status"]=="rejected" for x in m["attempts"][:3])

@pytest.mark.parametrize("exc,reason",[(ProviderFailure("provider_auth"),"provider_auth"),(ProviderFailure("provider_quota"),"provider_quota"),(ProviderFailure("provider_cost_unverified"),"provider_cost_unverified"),
    (BudgetExceeded("limit"),"Budget exhausted"),(RunCancelled("stop"),"Cancellation requested")])
def test_generation_stop_persists_reason(tmp_path,orchestration,exc,reason):
    class Broken(Generator):
        def generate(self,*args):
            raise exc
    out=tmp_path/"out"
    if isinstance(exc,RunCancelled):
        with pytest.raises(RunCancelled):
            f.generate(tmp_path,out,Broken())
    else:
        assert not f.generate(tmp_path,out,Broken())
    assert read_manifest(out)["attempts"][0]["reason"]==reason

def test_generation_rejects_review_and_wrong_family(tmp_path,monkeypatch,orchestration):
    class Wrong(Generator):
        def generate(self,*args):
            return spec_for(next(iter(f.FAMILIES))).model_dump()
    monkeypatch.setattr(f,"review_candidate",lambda *args:{"verdict":"existing","rationale":"already exists"})
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,Wrong())
    reasons=[x["reason"] for x in read_manifest(out)["attempts"]]
    assert any("existing" in x for x in reasons)
    assert any("Wrong task family" in x for x in reasons)

def test_generation_resume_skips_recovered_family(tmp_path,monkeypatch,orchestration):
    from codeforge.competition import recovery
    prior=spec_for(next(iter(f.FAMILIES))).model_dump()
    prior.update(task="click-task-003")
    def restore(previous,out,*args):
        (out/"tasks"/prior["task"]).mkdir()
        return [prior],{"reusedTasks":[prior["task"]]}
    monkeypatch.setattr(recovery,"restore_verified",restore)
    out=tmp_path/"out"
    assert f.generate(tmp_path,out,Generator(),resume_from=tmp_path/"previous")
    m=read_manifest(out)
    assert len(m["attempts"])==4 and len(m["accepted"])==5
    assert m["recovery"]["reusedTasks"]==["click-task-003"]
    assert len({r["task"] for r in m["accepted"]})==5

def trial(reward,passed,failed,regression=None):
    return {"reward":reward,"feature":{"ids":["test_feature.py::test_a","test_feature.py::test_b"],
        "passed":passed,"failed":failed},"regression":{"failed":regression or []}}

@pytest.fixture
def candidate_setup(tmp_path,monkeypatch):
    spec=spec_for(next(iter(f.FAMILIES)))
    ids=["test_feature.py::test_a","test_feature.py::test_b"]
    code="def test_a():\n    assert True\ndef test_b():\n    assert True\n"
    mapping=[{"requirement":1,"tests":["test_a"]},{"requirement":2,"tests":["test_b"]}]
    class Provider:
        def __init__(self):
            self.calls=[]
        def generate(self,role,prompt,budget):
            self.calls.append((role,prompt))
            if role=="reference developer":
                return {"patch":"fixture patch"}
            if role=="independent test writer":
                return {"code":code,"trace":mapping}
            return {"patches":["a","b","c"]}
    provider=Provider()
    monkeypatch.setattr(f,"validate_patch",lambda *args:None)
    monkeypatch.setattr(f,"write_task",lambda root,task,*args:(task.mkdir() or {}))
    monkeypatch.setattr(f,"validate_strength",lambda *args:([],[]))
    return spec,ids,provider

@pytest.mark.parametrize("mode",["success","repair_tests","reject","single_attempt","repair_exhausted"])
def test_candidate_matrix_paths(tmp_path,monkeypatch,candidate_setup,mode):
    spec,ids,provider=candidate_setup
    nop=trial(0,[],ids)
    oracle=trial(1,ids,[])
    bad=trial(.5,ids[:1],ids[1:])
    if mode=="success":
        matrices=[(nop,oracle)]
    elif mode=="repair_tests":
        matrices=[(bad,oracle),(nop,oracle)]
    elif mode=="reject":
        matrices=[(trial(0,[],ids,["old"]),oracle)]
    else:
        matrices=[(nop,bad),(nop,bad)]
    monkeypatch.setattr(f,"validate_matrix",lambda *args:matrices.pop(0))
    args=(tmp_path,tmp_path,provider,Budget(10000,60),spec,"context",{})
    if mode in {"success","repair_tests"}:
        _,result=f.build_candidate(*args)
        assert result["first_matrix_passed"]==(mode=="success")
        assert all(row["oracle_passed"] for row in result["traceability"])
        if mode=="repair_tests":
            assert result["repairs"][0]["target"]=="tests"
    else:
        with pytest.raises(ValueError,match="matrix failed"):
            f.build_candidate(*args,allow_repair=mode!="single_attempt")

@pytest.mark.parametrize("complete,gate",[(True,True),(True,False),(False,False)])
def test_service_terminal_result(tmp_path,monkeypatch,complete,gate):
    def generate(root,out,*args,**kwargs):
        out.mkdir()
        (out/"manifest.json").write_text("{}")
        return complete
    monkeypatch.setattr(s,"generate",generate)
    monkeypatch.setattr(s,"evidence",lambda *args:{"view":True})
    monkeypatch.setattr(s,"report",lambda *args:{"fivePackageGate":gate,"verified":5 if gate else 0})
    svc=s.CompetitionService(Generator())
    conf=config(repository=REPOSITORY,ref=COMMIT,count=5,families=list(f.FAMILIES))
    stages=[]
    result,view=svc.execute(conf,"id",lambda *x:stages.append(x),lambda:None,tmp_path/"run")
    assert result==(complete and gate) and view=={"view":True}
    assert stages[-1][1]==("passed" if gate else "failed")

def test_service_missing_evidence(tmp_path,monkeypatch):
    monkeypatch.setattr(s,"generate",lambda *args,**kwargs:False)
    conf=config(repository=REPOSITORY,ref=COMMIT,count=5,families=list(f.FAMILIES))
    with pytest.raises(RuntimeError,match="No competition evidence"):
        s.CompetitionService(Generator()).execute(conf,"id",lambda *x:None,lambda:None,tmp_path/"run")

@pytest.mark.parametrize("action",["compare","baseline","generate","benchmark","experiment"])
@pytest.mark.parametrize("successful",[True,False])
def test_cli_commands(tmp_path,monkeypatch,action,successful):
    out=tmp_path/"out"
    monkeypatch.setattr(sys,"argv",["codeforge",action,"--source",str(tmp_path),"--run",str(tmp_path),"--out",str(out)])
    monkeypatch.setattr(cli,"prepare_clone",lambda p:p)
    monkeypatch.setattr(cli,"run_baseline",lambda *args:{"passed":["old"],"skipped":[]})
    monkeypatch.setattr(cli,"run_live",lambda *args:successful)
    monkeypatch.setattr(cli,"compare_generation",lambda *args:{"observed":True})
    monkeypatch.setattr(cli,"models_from_env",lambda:{"a":Generator()})
    rows=[{"outcome":"pass" if successful else "error"}]
    monkeypatch.setattr(cli,"benchmark",lambda *args:rows)
    monkeypatch.setattr(cli,"compare_policies",lambda *args:rows)
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    assert cli.main()==(0 if successful or action in {"baseline","compare"} else 2)
    if action=="compare":
        assert json.loads((out/"comparison.json").read_text())=={"observed":True}

@pytest.mark.parametrize("action",["compare","generate","benchmark","experiment"])
def test_cli_missing_arguments(tmp_path,monkeypatch,action):
    args=["codeforge",action,"--out",str(tmp_path/"out")]
    if action in {"benchmark","experiment"}:
        args+=["--source",str(tmp_path)]
    monkeypatch.setattr(sys,"argv",args)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2

@pytest.mark.parametrize("error,category,outcome",[
    (BudgetExceeded("limit"),"budget_exhausted","error"),
    (ProviderFailure("provider_auth"),"provider_auth","error"),
    (ValueError("bad"),"invalid_patch_or_evidence","error"),
    (subprocess.TimeoutExpired("test",1),"execution_timeout","error"),
    (RuntimeError("infra"),"infrastructure_error","error")])
def test_solver_failure_classification(tmp_path,error,category,outcome):
    task=tmp_path/"task"
    task.mkdir()
    (task/"instruction.md").write_text("Implement feature")
    class Broken:
        model="fixture"
        usage=[]
        def generate(self,*args):
            raise error
    rec=e.evaluate_one(tmp_path,task,Broken(),"a",tmp_path/"out",[],10000,60,1,True)
    assert rec["outcome"]==outcome and rec["category"]==category
    assert rec["reward"] is None
    assert json.loads((tmp_path/"out/result.json").read_text())==rec

def test_solver_invalid_patch_is_failure(tmp_path):
    task=tmp_path/"task"
    task.mkdir()
    (task/"instruction.md").write_text("Implement feature")
    class Invalid:
        model="fixture"
        usage=[{"cost_usd":.01}]
        def generate(self,role,prompt,budget):
            budget.charge(20)
            self.usage.append({"cost_usd":.02})
            return {"patch":None}
    rec=e.evaluate_one(tmp_path,task,Invalid(),"a",tmp_path/"out",[],10000,60,1)
    assert rec["category"]=="invalid_solution" and rec["outcome"]=="fail"
    assert rec["reward"] is None and rec["tokens"]==20 and rec["costUsd"]==.02

def test_policy_experiment_pairing_and_errors(tmp_path,monkeypatch):
    from codeforge.competition import baseline
    run=tmp_path/"run"
    run.mkdir()
    specs=[dict(spec_for(k).model_dump(),task=f"click-task-{i:03d}") for i,k in enumerate(list(f.FAMILIES)[:3],1)]
    (run/"manifest.json").write_text(json.dumps({"repository":REPOSITORY,"base_commit":COMMIT,"accepted":specs}))
    monkeypatch.setattr(e,"verify_clone",lambda x:x)
    monkeypatch.setattr(e,"index",lambda *args:[])
    monkeypatch.setattr(baseline,"run_baseline",lambda *args:{})
    calls=[]
    failures=[ValueError("bad"),None,BudgetExceeded("limit"),ProviderFailure("provider_auth"),RuntimeError("infra"),None]
    def build(*args,allow_repair):
        calls.append(allow_repair)
        exc=failures.pop(0)
        if exc: raise exc
        return None,{"fixture":True}
    monkeypatch.setattr(f,"build_candidate",build)
    out=tmp_path/"out"
    rows=e.compare_policies(tmp_path,run,out,Generator())
    assert calls==[False,True,True,False,False,True]
    assert [r["category"] for r in rows]==["candidate_rejected","all_gates_passed","budget_exhausted","provider_auth","infrastructure_error","all_gates_passed"]
    report=json.loads((out/"policy-comparison.json").read_text())
    assert report["expected_attempts"]==6
    assert report["summary"]["bounded_repair"]["accepted"]==2
    import hashlib
    assert report["source_manifest_sha256"]==hashlib.sha256((run/"manifest.json").read_bytes()).hexdigest()
    assert report["tasks"]==[r["task"] for r in specs] and report["fixture_source"] is False

def test_cli_module_entry(tmp_path,monkeypatch):
    import runpy
    monkeypatch.setattr(sys,"argv",["codeforge","--help"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("codeforge.competition.__main__",run_name="__main__")
    assert exc.value.code==0

def test_run_live_uses_authorized_provider(tmp_path,monkeypatch):
    provider=Generator()
    monkeypatch.setattr(ChatProvider,"from_env",lambda:provider)
    calls=[]
    from codeforge.competition import artifacts
    def generate(*args,**kwargs):
        calls.append(args)
        kwargs["progress"]("requirements","running","Fixture")
        assert kwargs["resume_from"] is None and kwargs["inherited_usage"]==[]
        return True
    monkeypatch.setattr(f,"generate",generate)
    monkeypatch.setattr(artifacts,"report",lambda *args:{"verified":5,"fivePackageGate":True})
    assert f.run_live(tmp_path,tmp_path/"out",10000,60)
    assert calls[0]==(tmp_path,tmp_path/"out",provider,10000,60)

def test_generation_rejects_duplicate_requirements(tmp_path,orchestration):
    first=next(iter(f.FAMILIES))
    class Duplicate(Generator):
        def generate(self,role,prompt,budget):
            data=super().generate(role,prompt,budget)
            data["requirements"]=spec_for(first).requirements
            return data
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,Duplicate())
    m=read_manifest(out)
    assert len(m["accepted"])==1
    assert any("Duplicate" in r.get("reason","") for r in m["attempts"])
    assert any(a["category"]=="candidate_rejected" and any(p["duplicate"] for p in a["similarity"]) for a in m["attempts"])

@pytest.mark.parametrize("allow_repair",[True,False])
def test_candidate_repairs_invalid_tests(tmp_path,monkeypatch,candidate_setup,allow_repair):
    spec,ids,provider=candidate_setup
    original=f.independent_tests
    calls=[]
    def tests(*args,**kwargs):
        calls.append(1)
        if len(calls)==1:
            raise ValueError("invalid mapping")
        return original(*args,**kwargs)
    monkeypatch.setattr(f,"independent_tests",tests)
    monkeypatch.setattr(f,"validate_matrix",lambda *args:(trial(0,[],ids),trial(1,ids,[])))
    args=(tmp_path,tmp_path,provider,Budget(10000,60),spec,"context",{})
    if allow_repair:
        assert f.build_candidate(*args)[1]["first_matrix_passed"]
        assert len(calls)==2
    else:
        with pytest.raises(ValueError,match="invalid mapping"):
            f.build_candidate(*args,allow_repair=False)
        assert len(calls)==1

def test_provider_failure_not_retried_as_patch_error(tmp_path,monkeypatch,candidate_setup):
    spec,ids,provider=candidate_setup
    def broken(*args):
        raise ProviderFailure("provider_auth")
    monkeypatch.setattr(f,"reference",broken)
    with pytest.raises(ProviderFailure):
        f.build_candidate(tmp_path,tmp_path,provider,Budget(10000,60),spec,"context",{})

def test_matrix_regression_repair_target():
    assert f.repair_target(trial(0,[],["a"]),trial(0,[],["a"],["old"]))=="reference"
    assert f.repair_target(trial(0,[],["a"]),trial(0,[],[]))=="reject"

def benchmark_input(tmp_path):
    run=tmp_path/"run"
    task=run/"tasks/click-task-001"
    task.mkdir(parents=True)
    (task/"instruction.md").write_text("New behavior")
    data={"repository":REPOSITORY,"base_commit":COMMIT,"accepted":[
        {"task":task.name,"sha256":e.package_hashes(task)}],"matrix_and_mutation_ready":False}
    (run/"manifest.json").write_text(json.dumps(data))
    return run,task,data

@pytest.mark.parametrize("mode",["budget","source","not_ready","empty","name","hash","duplicate","model"])
def test_benchmark_preconditions(tmp_path,monkeypatch,mode):
    run,task,data=benchmark_input(tmp_path)
    monkeypatch.setattr(e,"verify_clone",lambda p:p)
    models={"a":Generator()}
    kwargs={"fixture":True}
    if mode=="budget": kwargs["tokens"]=1
    if mode=="source": data["repository"]="bad"
    if mode=="not_ready": kwargs["fixture"]=False
    if mode=="empty": data["accepted"]=[]
    if mode=="name": data["accepted"][0]["task"]="../bad"
    if mode=="hash": data["accepted"][0]["sha256"]={}
    if mode=="duplicate": data["accepted"]*=2
    if mode=="model": models={"../bad":Generator()}
    (run/"manifest.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        e.benchmark(tmp_path,run,tmp_path/"out",models,**kwargs)

def test_benchmark_scheduler_records_all_attempts(tmp_path,monkeypatch):
    run,task,data=benchmark_input(tmp_path)
    monkeypatch.setattr(e,"verify_clone",lambda p:p)
    monkeypatch.setattr(e,"index",lambda p:[])
    def evaluate(root,task,provider,ident,out,segments,tokens,seconds,repetition,fixture):
        return {"taskId":task.name,"model":ident,"providerModel":ident,"outcome":"pass","reward":1,
                "costUsd":None,"tokens":5,"durationMs":10,"fixture":fixture,"repetition":repetition}
    monkeypatch.setattr(e,"evaluate_one",evaluate)
    models={"a":Generator(),"b":Generator()}
    rows=e.benchmark(tmp_path,run,tmp_path/"out",models,repetitions=3,fixture=True)
    assert len(rows)==6
    record=json.loads((tmp_path/"out/benchmark.json").read_text())
    assert record["expected_attempts"]==6 and len(record["records"])==6
    assert record["difficulty"][0]["observedDifficulty"]=="unrated"

@pytest.mark.parametrize("mode",["source","empty","budget"])
def test_policy_experiment_preconditions(tmp_path,monkeypatch,mode):
    run,task,data=benchmark_input(tmp_path)
    data["accepted"]=[dict(spec_for(next(iter(f.FAMILIES))).model_dump(),task=task.name)]
    if mode=="source": data["repository"]="bad"
    if mode=="empty": data["accepted"]=[]
    (run/"manifest.json").write_text(json.dumps(data))
    monkeypatch.setattr(e,"verify_clone",lambda p:p)
    with pytest.raises(ValueError):
        e.compare_policies(tmp_path,run,tmp_path/"out",Generator(),tokens=1 if mode=="budget" else 100000)

@pytest.mark.parametrize("value",[
    {},[{}],[{"id":"bad/path","endpoint":"https://example.com","model":"m","key_env":"TEST_KEY"}],
    [{"id":"a","endpoint":"https://example.com","model":"m","key_env":"bad"}],
    [{"id":"a","endpoint":"https://example.com","model":"","key_env":"TEST_KEY"}]])
def test_invalid_solver_configs(monkeypatch,value):
    monkeypatch.setenv("TEST_KEY","test")
    monkeypatch.setenv("CODEFORGE_SOLVER_MODELS",json.dumps(value))
    with pytest.raises(ValueError):
        e.models_from_env()

@pytest.mark.parametrize("reward",[0.5,1.0])
def test_solver_patch_is_applied_only_to_copy(tmp_path,monkeypatch,reward):
    task=tmp_path/"task"
    (task/"solution").mkdir(parents=True)
    (task/"instruction.md").write_text("Public requirement")
    (task/"solution/reference.patch").write_text("PRIVATE_REFERENCE")
    class Solver:
        model="fixture"
        usage=[]
        def generate(self,role,prompt,budget):
            assert "PRIVATE_REFERENCE" not in prompt
            return {"patch":"SOLVER_PATCH"}
    monkeypatch.setattr(e,"validate_patch",lambda root,patch:None)
    def run(variant,agent,out,timeout):
        assert agent=="oracle"
        assert (variant/"solution/reference.patch").read_text()=="SOLVER_PATCH"
        return {"reward":reward,"regression":{"failed":[]},"feature":{"failed":[] if reward==1 else ["a"]}}
    monkeypatch.setattr(e,"run_trial",run)
    rec=e.evaluate_one(tmp_path,task,Solver(),"solver",tmp_path/"result",[],10000,60,1)
    assert rec["reward"]==reward and rec["outcome"]==("pass" if reward==1 else "fail")
    assert (task/"solution/reference.patch").read_text()=="PRIVATE_REFERENCE"

def test_live_benchmark_revalidates_artifacts(tmp_path,monkeypatch):
    from codeforge.competition import artifacts
    run,task,data=benchmark_input(tmp_path)
    records=[]
    for n in range(1,6):
        directory=run/"tasks"/f"click-task-{n:03d}"
        directory.mkdir(exist_ok=True)
        (directory/"instruction.md").write_text(f"task {n}")
        records.append({"task":directory.name,"sha256":e.package_hashes(directory)})
    data.update(accepted=records,matrix_and_mutation_ready=True)
    (run/"manifest.json").write_text(json.dumps(data))
    monkeypatch.setattr(e,"verify_clone",lambda p:p)
    calls=[]
    def verify(run,record):
        calls.append(record["task"])
        raise ValueError("Unverified task")
    monkeypatch.setattr(artifacts,"verify_task",verify)
    with pytest.raises(ValueError,match="Unverified task"):
        e.benchmark(tmp_path,run,tmp_path/"out",{"a":Generator()})
    assert calls==["click-task-001"]

def test_comparison_reads_matrix_and_rejects_escape(tmp_path):
    candidate=tmp_path/"candidates/1-1/validation-0"
    candidate.mkdir(parents=True)
    ids=["a","b"]
    (candidate/"matrix.json").write_text(json.dumps({"nop":trial(0,[],ids),"oracle":trial(1,ids,[])}))
    path=tmp_path/"manifest.json"
    path.write_text(json.dumps({"attempts":[{"candidate":"candidates/1-1","status":"accepted"}]}))
    assert e.compare_generation(tmp_path)["first_matrix_passed"]==1
    path.write_text(json.dumps({"attempts":[{"candidate":"../outside","status":"accepted"}]}))
    with pytest.raises(ValueError,match="Invalid candidate"):
        e.compare_generation(tmp_path)

@pytest.mark.parametrize("same_model,gate,invalid_budget,verdict",[
    (True,True,False,"novel"),(False,False,False,"novel"),
    (False,True,True,"novel"),(False,True,False,"novel"),
    (False,True,False,"existing")])
def test_independent_release_audit(tmp_path,monkeypatch,same_model,gate,invalid_budget,verdict):
    from codeforge.competition import release_review as review
    run=tmp_path/"run"
    run.mkdir()
    records=[dict(spec_for(k).model_dump(),task=f"click-task-{i:03d}",sha256={"instruction.md":str(i)})
        for i,k in enumerate(f.FAMILIES,1)]
    manifest={"model":"generator","accepted":records}
    (run/"manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(review,"verify_clone",lambda p:p)
    monkeypatch.setattr(review,"load_manifest",lambda p:manifest)
    monkeypatch.setattr(review,"report",lambda p:{"fivePackageGate":gate})
    monkeypatch.setattr(review,"upstream_snapshot",lambda *a:"b"*40)
    monkeypatch.setattr(review,"index",lambda *a:[])
    seen=[]
    monkeypatch.setattr(review,"verify_task",lambda p,r:seen.append(r["task"]))
    def check(provider,budget,spec,segments,sha,others):
        assert provider.model=="reviewer" and sha=="b"*40
        assert len(others)==4 and all("sha256" not in o for o in others)
        assert spec.title not in {o["title"] for o in others}
        budget.charge(20)
        return {"verdict":verdict,"citations":[]}
    monkeypatch.setattr(review,"review_candidate",check)
    model=SimpleNamespace(model="Generator" if same_model else "reviewer")
    out=tmp_path/"audit"
    if same_model or not gate or invalid_budget:
        with pytest.raises(ValueError):
            review.audit_release(tmp_path,run,out,model,tokens=1 if invalid_budget else 10000)
        assert not out.exists()
    else:
        result=review.audit_release(tmp_path,run,out,model,tokens=10000)
        assert len(seen)==5 and result["tokens_reported"]==100
        assert result["independent_screen_passed"]==(verdict=="novel")
        assert not result["submission_ready"]
        assert json.loads((out/"independent-review.json").read_text())==result

@pytest.mark.parametrize("passed",[True,False])
def test_cli_independent_review(tmp_path,monkeypatch,passed):
    from codeforge.competition import release_review
    monkeypatch.setattr(sys,"argv",["codeforge","audit","--source",str(tmp_path),"--run",str(tmp_path),"--out",str(tmp_path/"out")])
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    monkeypatch.setattr(release_review,"audit_release",lambda *a:{"independent_screen_passed":passed})
    assert cli.main()==(0 if passed else 2)

def test_cli_audit_requires_run(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,"argv",["codeforge","audit","--source",str(tmp_path),"--out",str(tmp_path/"out")])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2

@pytest.mark.parametrize("exc",[BudgetExceeded("expired"),RunCancelled("stop")])
def test_solver_patch_validation_preserves_control_flow(tmp_path,monkeypatch,exc):
    task=tmp_path/"task"
    task.mkdir()
    (task/"instruction.md").write_text("New feature")
    class Solver:
        model="fixture"
        usage=[]
        def generate(self,*a):return {"patch":"patch"}
    def validate(*args):raise exc
    monkeypatch.setattr(e,"validate_patch",validate)
    if isinstance(exc,RunCancelled):
        with pytest.raises(RunCancelled):
            e.evaluate_one(tmp_path,task,Solver(),"a",tmp_path/"out",[],10000,60,1)
    else:
        row=e.evaluate_one(tmp_path,task,Solver(),"a",tmp_path/"out",[],10000,60,1)
        assert row["outcome"]=="error" and row["category"]=="budget_exhausted"

def test_wilson_intervals_disclose_small_samples():
    assert e.wilson_interval(0,0) is None
    low,high=e.wilson_interval(6,6)
    assert 0<low<.8 and high==pytest.approx(1)
    low,high=e.wilson_interval(3,6)
    assert low<.5<high

@pytest.fixture
def live_release_contract(tmp_path,monkeypatch):
    """Synthetic serialized evidence for gate contracts, never live AI results."""
    import hashlib
    from codeforge.competition import live_release as release
    run=tmp_path/"generation"
    run.mkdir()
    review_dir=tmp_path/"review"
    review_dir.mkdir()
    benchmark_dir=tmp_path/"benchmark"
    benchmark_dir.mkdir()
    patch=b"generated patch"
    hashes={"instruction.md":hashlib.sha256(b"public instruction").hexdigest(),
            "solution/reference.patch":hashlib.sha256(b"reference patch").hexdigest()}
    packages={f"click-task-{n:03d}":hashes for n in range(1,6)}
    manifest={"model":"generator","accepted":[{"task":task,"sha256":value} for task,value in packages.items()]}
    path=run/"manifest.json"
    path.write_text(json.dumps(manifest))
    binding=hashlib.sha256(path.read_bytes()).hexdigest()
    models={"a":"model-a","b":"model-b"}
    budget={"tokens":10000,"seconds":300}
    review={"base_commit":COMMIT,"source_manifest_sha256":binding,"generator":"generator",
            "reviewer":"reviewer","expected_tasks":5,"independent_screen_passed":True,"upstream_commit":"b"*40,
            "reviews":[{"task":task,"package_sha256":value,"review":{"verdict":"novel",
                "citations":[{"path":"src/click/core.py","start":1,"end":45}],"upstream_commit":"b"*40}}
                for task,value in packages.items()]}
    rows=[]
    for task in packages:
        for model,identity in models.items():
            for n in range(1,4):
                folder=benchmark_dir/task/model/str(n)
                folder.mkdir(parents=True)
                row={"taskId":task,"model":model,"providerModel":identity,"repetition":n,"fixture":False,
                     "budget":budget,"outcome":"fail","category":"invalid_solution","reward":None,
                     "costUsd":None,"tokens":100,"durationMs":100}
                if n==1:
                    variant=folder/"evaluation-task"
                    (variant/"solution").mkdir(parents=True)
                    (variant/"instruction.md").write_bytes(b"public instruction")
                    (variant/"solution/reference.patch").write_bytes(patch)
                    (folder/"solver.patch").write_bytes(patch)
                    (folder/"harbor").mkdir()
                    row.update(outcome="pass",category="all_requirements_passed",reward=1,
                               trial={"trial_id":f"{task}-{model}-{n}","reward":1,
                                      "feature":{"failed":[]},"regression":{"failed":[]}})
                (folder/"result.json").write_text(json.dumps(row))
                rows.append(row)
    benchmark={"base_commit":COMMIT,"source_manifest_sha256":binding,"package_hashes":packages,
        "fixture":False,"models":list(models),"model_identities":models,"repetitions":3,
        "budget_per_attempt":budget,"expected_attempts":30,"records":rows,
        "summary":e.summarize(rows),"difficulty":e.calibrate(rows,6)}
    def save():
        (review_dir/"independent-review.json").write_text(json.dumps(review))
        (benchmark_dir/"benchmark.json").write_text(json.dumps(benchmark))
    save()
    monkeypatch.setattr(release,"load_manifest",lambda p:manifest)
    monkeypatch.setattr(release,"report",lambda p:{"fivePackageGate":True})
    monkeypatch.setattr(release,"check_trial",lambda folder,trial,agent,task:trial)
    monkeypatch.setattr(release,"archive",lambda p:b"serialized archive fixture")
    return release,run,review_dir,benchmark_dir,review,benchmark,save

def test_live_release_export_requires_linked_complete_evidence(tmp_path,live_release_contract):
    release,run,review_dir,benchmark_dir,review,benchmark,save=live_release_contract
    path=tmp_path/"verified.zip"
    result=release.export_live_evidence(run,review_dir,benchmark_dir,path)
    assert result["liveEvidenceGate"] and not result["submissionReady"]
    assert result["benchmarkAttempts"]==30 and result["observedSolverTrials"]==10
    assert result["independentReviews"]==5 and path.read_bytes()==b"serialized archive fixture"
    import hashlib
    assert result["archiveSha256"]==hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["archiveBytes"]==path.stat().st_size
    with pytest.raises(FileExistsError):
        release.export_live_evidence(run,review_dir,benchmark_dir,path)
    assert path.read_bytes()==b"serialized archive fixture"

@pytest.mark.parametrize("mode,reason",[
    ("gate","Five verified"),("binding","different generation"),("reviewer","reviewer identity"),
    ("review_count","Incomplete independent"),("verdict","verdict mismatch"),
    ("fixture","Fixture or mismatched"),("models","model or repetition"),
    ("missing","Missing or duplicate"),("row","provenance or outcome"),
    ("record","attempt record mismatch"),("invalid_reward","cannot claim Harbor reward"),
    ("variant","modified the original"),("patch","Solver patch mismatch"),
    ("trial","trial identity or reward"),("summary","summary inconsistent")])
def test_live_release_rejects_inconsistent_evidence(tmp_path,monkeypatch,live_release_contract,mode,reason):
    from codeforge.competition.artifacts import ArtifactError
    release,run,review_dir,benchmark_dir,review,benchmark,save=live_release_contract
    row=benchmark["records"][0]
    folder=benchmark_dir/row["taskId"]/row["model"]/str(row["repetition"])
    if mode=="gate":
        monkeypatch.setattr(release,"report",lambda p:{"fivePackageGate":False})
    elif mode=="binding": benchmark["source_manifest_sha256"]="bad"
    elif mode=="reviewer": review["reviewer"]="GENERATOR"
    elif mode=="review_count": review["reviews"].pop()
    elif mode=="verdict": review["reviews"][0]["review"]["verdict"]="existing"
    elif mode=="fixture": benchmark["fixture"]=True
    elif mode=="models": benchmark["model_identities"]["b"]="model-a"
    elif mode=="missing": benchmark["records"].pop()
    elif mode=="row": row["outcome"]="error"
    elif mode=="record": (folder/"result.json").write_text("{}")
    elif mode=="invalid_reward":
        invalid=benchmark["records"][1]
        invalid["reward"]=0
        (benchmark_dir/invalid["taskId"]/invalid["model"]/str(invalid["repetition"])/"result.json").write_text(json.dumps(invalid))
    elif mode=="variant": (folder/"evaluation-task/instruction.md").write_text("tampered")
    elif mode=="patch": (folder/"solver.patch").write_text("tampered")
    elif mode=="trial":
        monkeypatch.setattr(release,"check_trial",lambda *args:{"trial_id":"x","reward":0,
            "feature":{"failed":["x"]},"regression":{"failed":[]}})
    elif mode=="summary": benchmark["summary"]=[]
    save()
    destination=tmp_path/"rejected.zip"
    with pytest.raises(ArtifactError,match=reason):
        release.export_live_evidence(run,review_dir,benchmark_dir,destination)
    assert not destination.exists()

def test_recoverable_provider_failure_retries_same_family(tmp_path,orchestration):
    class Transient(Generator):
        def __init__(self):
            self.calls=0
        def generate(self,*args):
            self.calls+=1
            if self.calls==1:
                raise ProviderFailure("provider_invalid_response")
            return super().generate(*args)
    out=tmp_path/"out"
    assert f.generate(tmp_path,out,Transient())
    manifest=read_manifest(out)
    assert len(manifest["accepted"])==5
    assert manifest["attempts"][0]["reason"]=="provider_invalid_response"
    assert manifest["attempts"][1]["family"]==manifest["attempts"][0]["family"]


@pytest.fixture
def resumable_benchmark(tmp_path,monkeypatch):
    run,task,data=benchmark_input(tmp_path)
    monkeypatch.setattr(e,"verify_clone",lambda p:p)
    monkeypatch.setattr(e,"index",lambda p:[])
    calls=[]
    providers={"a":SimpleNamespace(model="model-a"),"b":SimpleNamespace(model="model-b")}
    out=tmp_path/"resume"
    def evaluate(root,task,provider,ident,folder,segments,tokens,seconds,repetition,fixture):
        calls.append((ident,repetition))
        if len(calls)==2:
            raise RunCancelled("stop at clean attempt boundary")
        folder.mkdir(parents=True)
        row={"taskId":task.name,"model":ident,"providerModel":provider.model,
             "outcome":"pass","reward":1,"costUsd":None,"tokens":5,"durationMs":10,
             "fixture":fixture,"repetition":repetition,"budget":{"tokens":tokens,"seconds":seconds}}
        e.write_json(folder/"result.json",row)
        return row
    monkeypatch.setattr(e,"evaluate_one",evaluate)
    def invoke(resume=False):
        return e.benchmark(tmp_path,run,out,providers,repetitions=2,fixture=True,resume=resume)
    with pytest.raises(RunCancelled):
        invoke()
    return out,calls,invoke

def test_benchmark_resume_committed_attempts_only(resumable_benchmark):
    out,calls,invoke=resumable_benchmark
    first=json.loads((out/"benchmark.json").read_text())["records"][0]
    rows=invoke(True)
    assert len(rows)==4 and rows[0]==first
    assert calls.count(("a",1))==1
    before=list(calls)
    assert invoke(True)==rows and calls==before

@pytest.mark.parametrize("mode,reason",[
    ("config","configuration or source mismatch"),("inventory","checkpoint inventory"),
    ("too_many","checkpoint inventory"),("summary","summary mismatch"),
    ("difficulty","summary mismatch"),("identity","attempt mismatch"),
    ("record","attempt mismatch"),("uncommitted","Uncommitted benchmark attempt")])
def test_resume_rejects_inconsistent_checkpoint(resumable_benchmark,mode,reason):
    out,calls,invoke=resumable_benchmark
    path=out/"benchmark.json"
    prior=json.loads(path.read_text())
    if mode=="config": prior["source_manifest_sha256"]="bad"
    elif mode=="inventory": prior["records"]={}
    elif mode=="too_many": prior["records"]*=5
    elif mode=="summary": prior["summary"]=[]
    elif mode=="difficulty": prior["difficulty"]=[]
    elif mode=="identity":
        prior["records"][0]["providerModel"]="changed"
        prior["summary"]=e.summarize(prior["records"])
        prior["difficulty"]=e.calibrate(prior["records"],4)
    elif mode=="record":
        e.write_json(out/"click-task-001/a/1/result.json",{})
    elif mode=="uncommitted":
        (out/"click-task-001/b/1").mkdir(parents=True)
    e.write_json(path,prior)
    before=list(calls)
    with pytest.raises(ValueError,match=reason):
        invoke(True)
    assert calls==before

def test_resume_rejects_concurrent_execution(resumable_benchmark):
    import fcntl, os
    out,calls,invoke=resumable_benchmark
    fd=os.open(out,os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            invoke(True)
    finally:
        os.close(fd)
    assert len(calls)==2

def test_cli_resume_only_for_benchmark(tmp_path,monkeypatch):
    args=["codeforge","generate","--source",str(tmp_path),"--out",str(tmp_path/"out"),"--resume"]
    monkeypatch.setattr(sys,"argv",args)
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2

def test_cli_passes_resume_flag(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,"argv",["codeforge","benchmark","--source",str(tmp_path),"--run",str(tmp_path),"--out",str(tmp_path/"out"),"--resume"])
    monkeypatch.setattr(cli,"models_from_env",lambda:{"a":Generator()})
    def invoke(*args):
        assert args[-2:]==(False,True)
        return [{"outcome":"pass"}]
    monkeypatch.setattr(cli,"benchmark",invoke)
    assert cli.main()==0


@pytest.mark.parametrize("flag",["fixture_only","draft_only"])
def test_live_release_rejects_fixture_generation_even_with_complete_reports(tmp_path,monkeypatch,live_release_contract,flag):
    from codeforge.competition.artifacts import ArtifactError
    release,run,review_dir,benchmark_dir,review,benchmark,save=live_release_contract
    manifest=release.load_manifest(run)
    monkeypatch.setattr(release,"load_manifest",lambda p:{**manifest,flag:True})
    destination=tmp_path/"blocked.zip"
    with pytest.raises(ArtifactError,match="Fixture or draft"):
        release.export_live_evidence(run,review_dir,benchmark_dir,destination)
    assert not destination.exists()


def test_candidate_attempt_tracks_specific_failure_stage_and_consumption(tmp_path,monkeypatch,orchestration):
    def build(root,candidate,provider,budget,spec,context,baseline,progress):
        progress("tests","running","Preparing tests")
        budget.charge(12)
        raise ValueError("Test contract rejected")
    monkeypatch.setattr(f,"build_candidate",build)
    assert not f.generate(tmp_path,tmp_path/"out",Generator())
    attempts=read_manifest(tmp_path/"out")["attempts"]
    assert len(attempts)==15
    assert all(a["phase"]=="tests" and a["category"]=="candidate_rejected" and a["tokens_reported"]==12 for a in attempts)

@pytest.fixture
def live_parent(tmp_path):
    previous=tmp_path/"previous"
    previous.mkdir()
    manifest={"repository":REPOSITORY,"base_commit":COMMIT,"model":Generator.model,
              "accepted":[{"task":"click-task-001"}],"provider_usage":[
                  {"model":Generator.model,"cost_usd":0,"total_tokens":10}]}
    def save():
        (previous/"manifest.json").write_text(json.dumps(manifest))
    save()
    return previous,manifest,save

@pytest.mark.parametrize("mode,reason",[
    ("same","separate directories"),("nested","separate directories"),("ancestor","separate directories"),
    ("fixture","Fixture or draft"),("draft","Fixture or draft"),("model","original explicit free"),
    ("ledger","valid provider usage"),("empty","recorded model usage"),("row","unverified or nonzero"),
    ("row_model","unverified or nonzero"),("unknown","unverified or nonzero"),("nonzero","unverified or nonzero"),
])
def test_live_parent_rejects_unsafe_recovery(tmp_path,live_parent,mode,reason):
    previous,manifest,save=live_parent
    out=tmp_path/"out"
    if mode=="same": out=previous
    elif mode=="nested": out=previous/"child"
    elif mode=="ancestor": out=tmp_path
    elif mode=="fixture": manifest["fixture_only"]=True
    elif mode=="draft": manifest["draft_only"]=True
    elif mode=="model": manifest["model"]="other"
    elif mode=="ledger": manifest["provider_usage"]=None
    elif mode=="empty": manifest["provider_usage"]=[]
    elif mode=="row": manifest["provider_usage"]=[False]
    elif mode=="row_model": manifest["provider_usage"][0]["model"]="other"
    elif mode=="unknown": manifest["provider_usage"][0]["cost_usd"]=None
    elif mode=="nonzero": manifest["provider_usage"][0]["cost_usd"]=.01
    save()
    with pytest.raises(ValueError,match=reason):
        f.validate_live_parent(previous,out,Generator.model)

@pytest.mark.parametrize("accepted",[[],[{"task":"click-task-001"}]])
def test_live_parent_valid_checkpoint(tmp_path,live_parent,accepted):
    previous,manifest,save=live_parent
    manifest["accepted"]=accepted
    if not accepted:
        manifest["provider_usage"]=[]
    save()
    assert f.validate_live_parent(previous,tmp_path/"out",Generator.model)==manifest

@pytest.mark.parametrize("complete,gate",[(True,False),(False,True),(True,True)])
def test_live_resume_requires_independent_package_gate(tmp_path,monkeypatch,live_parent,complete,gate):
    from codeforge.competition import artifacts
    previous,manifest,_=live_parent
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    def generate(*args,**kwargs):
        assert kwargs["resume_from"]==previous
        assert kwargs["inherited_usage"]==manifest["provider_usage"]
        return complete
    monkeypatch.setattr(f,"generate",generate)
    monkeypatch.setattr(artifacts,"report",lambda p:{"verified":5 if gate else 4,"fivePackageGate":gate})
    assert f.run_live(tmp_path,tmp_path/"out",10000,60,previous)==(complete and gate)

@pytest.mark.parametrize("tokens,seconds",[(999,60),(500001,60),(1000,59),(1000,7201)])
def test_live_rejects_invalid_budget(tmp_path,monkeypatch,tokens,seconds):
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    with pytest.raises(ValueError,match="Invalid generation budget"):
        f.run_live(tmp_path,tmp_path/"out",tokens,seconds)

def test_live_never_overwrites_output(tmp_path,monkeypatch):
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    with pytest.raises(FileExistsError):
        f.run_live(tmp_path,tmp_path,10000,60)

def test_generation_preserves_inherited_usage_on_provider_stop(tmp_path,orchestration):
    inherited=[{"model":Generator.model,"cost_usd":0,"total_tokens":10}]
    class Broken(Generator):
        usage=[]
        def generate(self,*args):
            self.usage.append({"model":self.model,"cost_usd":0,"total_tokens":2})
            raise ProviderFailure("provider_rate_limit")
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,Broken(),inherited_usage=inherited)
    assert read_manifest(out)["provider_usage"]==inherited+[{"model":Generator.model,"cost_usd":0,"total_tokens":2}]

def test_cli_generation_resume(tmp_path,monkeypatch):
    previous=tmp_path/"previous"
    out=tmp_path/"new"
    monkeypatch.setattr(sys,"argv",["codeforge","generate","--source",str(tmp_path),
        "--out",str(out),"--resume-from",str(previous)])
    def run(*args):
        assert args[-1]==previous
        return True
    monkeypatch.setattr(cli,"run_live",run)
    assert cli.main()==0

def test_cli_generation_resume_rejects_other_action(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,"argv",["codeforge","baseline","--source",str(tmp_path),
        "--out",str(tmp_path/"out"),"--resume-from",str(tmp_path/"previous")])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2

@pytest.mark.parametrize("mode",["success","rate","auth","quota","transport","invalid_with_usage","budget_with_usage","cancel","no_usage","crash"])
def test_durable_provider_request_boundary(tmp_path,mode):
    from codeforge.competition.usage_journal import JournaledProvider, JOURNAL
    row={"model":"model","cost_usd":0,"total_tokens":3}
    class Provider:
        model="model"
        usage=[]
        def generate(self,role,prompt,budget):
            state=json.loads((tmp_path/JOURNAL).read_text())
            assert state["pending"] is True and state["usage"]==[row]
            if mode in {"rate","auth","quota","transport"}:
                raise ProviderFailure({"rate":"provider_rate_limit","auth":"provider_auth","quota":"provider_quota","transport":"provider_transport"}[mode])
            if mode=="cancel": raise RunCancelled("cancel")
            if mode=="crash": raise KeyboardInterrupt()
            if mode=="no_usage": return {}
            self.usage.append(dict(row))
            if mode=="invalid_with_usage": raise ProviderFailure("provider_invalid_response")
            if mode=="budget_with_usage": raise BudgetExceeded("budget")
            return {"ok":True}
    wrapper=JournaledProvider(Provider(),tmp_path,[row])
    assert json.loads((tmp_path/JOURNAL).read_text())["pending"] is False
    if mode=="success":
        assert wrapper.generate("role","prompt",Budget(100,60))=={"ok":True}
    else:
        kind={"budget_with_usage":BudgetExceeded,"cancel":RunCancelled,"crash":KeyboardInterrupt}.get(mode,ProviderFailure)
        with pytest.raises(kind):
            wrapper.generate("role","prompt",Budget(100,60))
    unresolved=mode in {"transport","cancel","no_usage","crash"}
    state=json.loads((tmp_path/JOURNAL).read_text())
    assert state["pending"] is unresolved
    assert state["usage"]==([row,row] if mode in {"success","invalid_with_usage","budget_with_usage"} else [row])
    if unresolved:
        with pytest.raises(ProviderFailure,match="provider_usage_unresolved"):
            wrapper.generate("role","prompt",Budget(100,60))

@pytest.mark.parametrize("error",[OSError("disk"),ValueError("serialize")])
def test_durable_provider_fails_closed_before_request(tmp_path,monkeypatch,error):
    from codeforge.competition import usage_journal as j
    provider=SimpleNamespace(model="model",usage=[],generate=lambda *a:pytest.fail("inference must not start"))
    wrapper=j.JournaledProvider(provider,tmp_path,[])
    def fail(*args): raise error
    monkeypatch.setattr(j,"durable_write",fail)
    with pytest.raises(ProviderFailure,match="provider_usage_unresolved"):
        wrapper.generate("role","prompt",Budget(100,60))
    assert wrapper.pending

@pytest.mark.parametrize("mode",["valid","stale","legacy","missing","bad_version","identity","non_object","pending","prefix","bad_saved","bad_actual","unmarked","symlink"])
def test_recover_durable_usage(tmp_path,mode):
    from codeforge.competition import usage_journal as j
    from codeforge.competition.artifacts import ArtifactError
    row={"model":"model","cost_usd":0,"total_tokens":3}
    manifest={"model":"model","usage_journal_version":1,"provider_usage":[row]}
    state={"version":1,"model":"model","pending":False,"usage":[row]}
    path=tmp_path/j.JOURNAL
    if mode=="stale": state["usage"].append(dict(row))
    elif mode=="legacy": manifest.pop("usage_journal_version")
    elif mode=="bad_version": manifest["usage_journal_version"]=True
    elif mode=="identity": state["model"]="other"
    elif mode=="non_object": state=[]
    elif mode=="pending": state["pending"]=True
    elif mode=="prefix": state["usage"]=[]
    elif mode=="bad_saved": manifest["provider_usage"]=None
    elif mode=="bad_actual": state["usage"]=None
    elif mode=="unmarked": manifest.pop("usage_journal_version")
    if mode not in {"legacy","missing","symlink"}:
        j.durable_write(path,state)
    elif mode=="symlink":
        path.symlink_to(tmp_path/"absent")
    if mode in {"valid","stale","legacy"}:
        assert j.recover_usage(tmp_path,manifest)==([row,row] if mode=="stale" else [row])
    else:
        with pytest.raises(ArtifactError):
            j.recover_usage(tmp_path,manifest)

@pytest.mark.parametrize("value",[None,-1,True])
def test_live_parent_rejects_invalid_token_usage(tmp_path,live_parent,value):
    previous,manifest,save=live_parent
    manifest["provider_usage"][0]["total_tokens"]=value
    save()
    with pytest.raises(ValueError,match="unverified or nonzero"):
        f.validate_live_parent(previous,tmp_path/"out",Generator.model)

def test_generation_journal_recovers_usage_after_abrupt_interrupt(tmp_path,orchestration):
    from codeforge.competition.usage_journal import JOURNAL
    out=tmp_path/"out"
    class Recorded(Generator):
        def __init__(self): self.usage=[]
        def generate(self,*args):
            self.usage.append({"model":self.model,"cost_usd":0,"total_tokens":3})
            return super().generate(*args)
    def stop(*args,**kwargs): raise KeyboardInterrupt()
    # The provider result is already durably saved when the next stage is interrupted.
    from unittest.mock import patch
    with patch.object(f,"build_candidate",stop):
        with pytest.raises(KeyboardInterrupt):
            f.generate(tmp_path,out,Recorded(),durable_usage=True)
    manifest=read_manifest(out)
    assert manifest["usage_journal_version"]==1 and manifest["provider_usage"]==[]
    assert json.loads((out/JOURNAL).read_text())["pending"] is False
    recovered=f.validate_live_parent(out,tmp_path/"new",Generator.model)
    assert recovered["provider_usage"]==[{"model":Generator.model,"cost_usd":0,"total_tokens":3}]

def test_generation_stops_after_unresolved_usage(tmp_path,orchestration):
    class MissingUsage(Generator):
        usage=[]
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,MissingUsage(),durable_usage=True)
    assert len(read_manifest(out)["attempts"])==1
    assert read_manifest(out)["attempts"][0]["category"]=="provider_usage_unresolved"

@pytest.mark.parametrize("stale",[False,True])
def test_live_release_requires_committed_usage_journal(tmp_path,monkeypatch,live_release_contract,stale):
    from codeforge.competition.usage_journal import durable_write, JOURNAL
    from codeforge.competition.artifacts import ArtifactError
    release,run,review_dir,benchmark_dir,review,benchmark,save=live_release_contract
    manifest=release.load_manifest(run)
    manifest.update(usage_journal_version=1,provider_usage=[])
    monkeypatch.setattr(release,"load_manifest",lambda p:manifest)
    durable_write(run/JOURNAL,{"version":1,"model":manifest["model"],"pending":False,
        "usage":[{"model":manifest["model"],"cost_usd":0,"total_tokens":1}] if stale else []})
    if stale:
        with pytest.raises(ArtifactError,match="not fully committed"):
            release.verify_live_evidence(run,review_dir,benchmark_dir)
    else:
        assert release.verify_live_evidence(run,review_dir,benchmark_dir)["liveEvidenceGate"]

def real_test_provider(model="test/model:free"):
    return ChatProvider("https://openrouter.ai/api/v1/chat/completions","fixture-key",model)

@pytest.mark.parametrize("resume",[False,True])
def test_api_live_service_passes_durable_usage(tmp_path,monkeypatch,resume):
    provider=real_test_provider()
    svc=s.CompetitionService(provider)
    inherited=[{"model":provider.model,"cost_usd":0,"total_tokens":4}]
    if resume:
        svc.resume_from=tmp_path/"previous"
        monkeypatch.setattr(s,"validate_live_parent",lambda *a:{"provider_usage":inherited})
    def generate(root,out,p,*args,**kwargs):
        assert p is provider and kwargs["durable_usage"] is True
        assert kwargs["inherited_usage"]==(inherited if resume else [])
        out.mkdir()
        (out/"manifest.json").write_text("{}")
        return True
    monkeypatch.setattr(s,"generate",generate)
    monkeypatch.setattr(s,"evidence",lambda *a:{})
    monkeypatch.setattr(s,"report",lambda *a:{"fivePackageGate":True,"verified":5})
    conf=config(repository=REPOSITORY,ref=COMMIT,count=5,families=list(f.FAMILIES))
    assert svc.execute(conf,"id",lambda *a:None,lambda:None,tmp_path/"run")[0]

@pytest.mark.parametrize("pending",[False,True])
def test_solver_live_usage_isolated_and_durable(tmp_path,monkeypatch,pending):
    from codeforge.competition.usage_journal import JOURNAL
    provider=real_test_provider()
    row={"model":provider.model,"cost_usd":0,"total_tokens":4}
    provider.usage.append(dict(row))
    task=tmp_path/"task"
    task.mkdir()
    (task/"instruction.md").write_text("New feature")
    out=tmp_path/"out"
    def generate(role,prompt,budget):
        assert json.loads((out/JOURNAL).read_text())["pending"] is True
        if pending: raise ProviderFailure("provider_transport")
        provider.usage.append(dict(row))
        budget.charge(4)
        return {"patch":None}
    monkeypatch.setattr(provider,"generate",generate)
    result=e.evaluate_one(tmp_path,task,provider,"a",out,[],10000,60,1)
    state=json.loads((out/JOURNAL).read_text())
    assert state["pending"] is pending and state["usage"]==([] if pending else [row])
    assert result["usage"]==state["usage"] and result["usage_journal_version"]==1
    assert result["category"]==("provider_usage_unresolved" if pending else "invalid_solution")

def test_live_reviewer_journals_usage(tmp_path,monkeypatch):
    from codeforge.competition import release_review as review
    from codeforge.competition.usage_journal import JOURNAL
    provider=real_test_provider()
    run=tmp_path/"run"
    run.mkdir()
    records=[dict(spec_for(k).model_dump(),task=f"click-task-{i:03d}",sha256={})
        for i,k in enumerate(f.FAMILIES,1)]
    manifest={"model":"generator","accepted":records}
    (run/"manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(review,"verify_clone",lambda p:p)
    monkeypatch.setattr(review,"load_manifest",lambda p:manifest)
    monkeypatch.setattr(review,"report",lambda p:{"fivePackageGate":True})
    monkeypatch.setattr(review,"upstream_snapshot",lambda *a:"b"*40)
    monkeypatch.setattr(review,"index",lambda *a:[])
    monkeypatch.setattr(review,"verify_task",lambda *a:None)
    def generate(role,prompt,budget):
        provider.usage.append({"model":provider.model,"cost_usd":0,"total_tokens":4})
        budget.charge(4)
        return {"verdict":"novel"}
    monkeypatch.setattr(provider,"generate",generate)
    monkeypatch.setattr(review,"review_candidate",lambda p,b,*a:p.generate("review","prompt",b))
    out=tmp_path/"audit"
    result=review.audit_release(tmp_path,run,out,provider,tokens=10000)
    assert result["independent_screen_passed"] and result["usage_journal_version"]==1
    assert len(result["provider_usage"])==5
    state=json.loads((out/JOURNAL).read_text())
    assert state["usage"]==result["provider_usage"] and state["pending"] is False

def test_committed_usage_rejects_stale_journal(tmp_path):
    from codeforge.competition.usage_journal import durable_write, JOURNAL, verify_committed_usage
    from codeforge.competition.artifacts import ArtifactError
    row={"model":"model","cost_usd":0,"total_tokens":4}
    durable_write(tmp_path/JOURNAL,{"version":1,"model":"model","pending":False,"usage":[row]})
    verify_committed_usage(tmp_path,"model",[row],1)
    with pytest.raises(ArtifactError,match="not fully committed"):
        verify_committed_usage(tmp_path,"model",[],1)

@pytest.mark.parametrize("category",["provider_usage_unresolved","provider_rate_limit"])
def test_benchmark_stops_at_live_provider_failure(tmp_path,monkeypatch,category):
    task=tmp_path/"click-task-001"
    task.mkdir()
    run=tmp_path/"run"
    run.mkdir()
    (run/"manifest.json").write_text("{}")
    out=tmp_path/"out"
    out.mkdir()
    monkeypatch.setattr(e,"index",lambda *a:[])
    calls=[]
    def evaluate(root,task,provider,ident,folder,segments,tokens,seconds,repetition,fixture):
        calls.append(ident)
        return {"taskId":task.name,"model":ident,"providerModel":provider.model,"repetition":repetition,
                "fixture":False,"outcome":"error","category":category,"usage_journal_version":1,
                "reward":None,"tokens":0,"durationMs":1,"costUsd":None}
    monkeypatch.setattr(e,"evaluate_one",evaluate)
    rows=e._benchmark_schedule(tmp_path,run,out,{"a":Generator()},[task],
        [{"task":task.name,"sha256":{}}],10000,60,3,False,False)
    assert len(rows)==len(calls)==1

@pytest.mark.parametrize("label,canonical",[
    ("high","hard"),("low","easy"),(" HARD ","hard"),("Medium","medium"),("easy","easy")
])
def test_generation_normalizes_unambiguous_difficulty(tmp_path,orchestration,label,canonical):
    class Difficulty(Generator):
        def generate(self,role,prompt,budget):
            assert "exactly easy, medium, or hard" in prompt
            assert "2-8 strings" in prompt
            return {**super().generate(role,prompt,budget),"difficulty":label}
    out=tmp_path/"out"
    assert f.generate(tmp_path,out,Difficulty())
    manifest=read_manifest(out)
    assert all(r["difficulty"]==canonical for r in manifest["accepted"])
    for a in manifest["attempts"]:
        if label!=canonical:
            assert a["difficulty_normalization"]=={"reported":label,"canonical":canonical}
        else:
            assert "difficulty_normalization" not in a

@pytest.mark.parametrize("label",["expert",None,7])
def test_unknown_difficulty_stays_strict(label):
    raw={**spec_for(next(iter(f.FAMILIES))).model_dump(),"difficulty":label}
    entry={}
    with pytest.raises(ValueError):
        Spec.model_validate(f.normalize_difficulty(raw,entry))
    assert entry=={}

def test_rejected_candidate_feedback_and_progress(tmp_path,monkeypatch,orchestration):
    prompts=[]
    events=[]
    class Feedback(Generator):
        def generate(self,role,prompt,budget):
            prompts.append(prompt)
            return super().generate(role,prompt,budget)
    reviews=[]
    def review(*args):
        reviews.append(1)
        return {"verdict":"existing" if len(reviews)==1 else "novel","rationale":"already exists"}
    monkeypatch.setattr(f,"review_candidate",review)
    out=tmp_path/"out"
    assert f.generate(tmp_path,out,Feedback(),progress=lambda *a:events.append(a))
    assert "Add alpha conversion" in prompts[1] and "already exists" in prompts[1]
    assert read_manifest(out)["attempts"][0]["novelty_verdict"]=="existing"
    assert ("requirements","running","Candidate 1/3 rejected at novelty: candidate_rejected") in events

@pytest.mark.parametrize("mode",["tokens","time","cancel"])
def test_local_preflight_does_not_leave_pending_request(tmp_path,monkeypatch,mode):
    from codeforge.competition.usage_journal import JournaledProvider,JOURNAL
    from codeforge import provider as module
    p=real_test_provider()
    def no_network(*args,**kwargs): pytest.fail("network must not start")
    monkeypatch.setattr(module,"build_opener",no_network)
    def cancel(): raise RunCancelled("cancel")
    budget=Budget(1 if mode=="tokens" else 10000,-1 if mode=="time" else 60,
                  checkpoint=cancel if mode=="cancel" else None)
    wrapper=JournaledProvider(p,tmp_path,[])
    with pytest.raises(RunCancelled if mode=="cancel" else BudgetExceeded):
        wrapper.generate("role","prompt",budget)
    assert not wrapper.pending
    assert json.loads((tmp_path/JOURNAL).read_text())["pending"] is False

def test_status_reports_pending_without_releasing_it(tmp_path,live_parent,monkeypatch,capsys):
    from codeforge.competition.usage_journal import JOURNAL,durable_write
    previous,manifest,save=live_parent
    manifest["usage_journal_version"]=1
    save()
    state={"version":1,"model":manifest["model"],"pending":True,"usage":manifest["provider_usage"],
           "request":{"role":"review","failure":"provider_transport"}}
    durable_write(previous/JOURNAL,state)
    monkeypatch.setattr(sys,"argv",["codeforge","status","--run",str(previous)])
    assert cli.main()==0
    status=json.loads(capsys.readouterr().out)
    assert status["pending"] and not status["usage_checkpoint_resolved"]
    assert status["request"]["failure"]=="provider_transport"
    assert json.loads((previous/JOURNAL).read_text())==state

def test_cli_checkpoint_failure_is_controlled(monkeypatch,tmp_path,capsys):
    from codeforge.competition.artifacts import ArtifactError
    def blocked(*args): raise ArtifactError("Unresolved provider request")
    monkeypatch.setattr(cli,"run_live",blocked)
    monkeypatch.setattr(sys,"argv",["codeforge","generate","--source",str(tmp_path),"--out",str(tmp_path/"out")])
    assert cli.main()==2
    assert "CHECKPOINT_BLOCKED" in capsys.readouterr().err

@pytest.mark.parametrize("args,expected",[
    (["status"],"--run required"),(["generate"],"--out required")
])
def test_cli_new_required_arguments(monkeypatch,capsys,args,expected):
    monkeypatch.setattr(sys,"argv",["codeforge",*args])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2
    assert expected in capsys.readouterr().err

@pytest.mark.parametrize("error,code,message",[
    (BudgetExceeded("secret"),2,"EXECUTION_STOPPED"),
    (RunCancelled("secret"),2,"EXECUTION_STOPPED"),
    (ProviderFailure("provider_transport"),2,"EXECUTION_STOPPED"),
    (KeyboardInterrupt(),130,"EXECUTION_INTERRUPTED"),
    (ValueError("secret"),2,"EXECUTION_FAILED"),
    (RuntimeError("secret"),2,"EXECUTION_FAILED"),
    (OSError("secret"),2,"EXECUTION_FAILED"),
])
def test_cli_controlled_execution_errors(monkeypatch,capsys,error,code,message):
    def fail(): raise error
    monkeypatch.setattr(cli,"execute",fail)
    assert cli.main()==code
    err=capsys.readouterr().err
    assert message in err and "secret" not in err and "Traceback" not in err

@pytest.mark.parametrize("mode",[
    "non_object","version_type","version","model","pending_type","saved","usage","prefix",
    "closed","empty","active_without_request","nonzero","invalid_row","wrong_model","missing_cost","invalid_tokens","negative_tokens"
])
def test_status_validates_identity_usage_and_resolution(tmp_path,live_parent,mode):
    from codeforge.competition.usage_journal import JOURNAL,durable_write,generation_status
    from codeforge.competition.artifacts import ArtifactError
    previous,manifest,save=live_parent
    manifest["usage_journal_version"]=1
    state={"version":1,"model":manifest["model"],"pending":False,
           "usage":list(manifest["provider_usage"])}
    if mode=="non_object": state=[]
    elif mode=="version_type": state["version"]=True
    elif mode=="version": state["version"]=2
    elif mode=="model": state["model"]="other"
    elif mode=="pending_type": state["pending"]=1
    elif mode=="saved": manifest["provider_usage"]=None
    elif mode=="usage": state["usage"]=None
    elif mode=="prefix": state["usage"]=[]
    elif mode=="empty":
        manifest["provider_usage"]=[]
        state["usage"]=[]
    elif mode=="active_without_request": state["pending"]=True
    elif mode in {"nonzero","invalid_row","wrong_model","missing_cost","invalid_tokens","negative_tokens"}:
        row={"model":manifest["model"],"cost_usd":0,"total_tokens":3}
        if mode=="nonzero": row["cost_usd"]=1
        elif mode=="invalid_row": row=None
        elif mode=="wrong_model": row["model"]="other"
        elif mode=="missing_cost": row.pop("cost_usd")
        elif mode=="invalid_tokens": row["total_tokens"]=True
        elif mode=="negative_tokens": row["total_tokens"]=-1
        state["usage"].append(row)
    manifest["attempts"]=[{"family":"Business rules","attempt":1,"phase":"requirements","category":"rejected","reason":"private"}]
    save()
    durable_write(previous/JOURNAL,state)
    if mode in {"non_object","version_type","version","model","pending_type","saved","usage","prefix"}:
        with pytest.raises(ArtifactError):
            generation_status(previous)
    else:
        result=generation_status(previous)
        assert result["usage_checkpoint_resolved"]==(mode in {"closed","empty"})
        assert result["recorded_zero_cost"]==(mode in {"closed","empty","active_without_request"})
        assert result["request"] is None
        assert "reason" not in result["last_attempt"]
        assert json.loads((previous/JOURNAL).read_text())==state

@pytest.mark.parametrize("key",["bad key","key\n","key\x01","keyé"])
def test_provider_env_rejects_invalid_key(monkeypatch,key):
    monkeypatch.setenv("CODEFORGE_AI_ENDPOINT","https://openrouter.ai/api/v1/chat/completions")
    monkeypatch.setenv("CODEFORGE_AI_MODEL","test/model:free")
    monkeypatch.setenv("CODEFORGE_AI_KEY",key)
    with pytest.raises(ValueError,match="contains invalid characters"):
        ChatProvider.from_env()


def test_live_quota_blocks_before_clone(tmp_path,monkeypatch):
    provider=real_test_provider()
    def blocked(budget):
        raise ProviderFailure("provider_quota")
    monkeypatch.setattr(provider,"check_free_quota",blocked)
    def unexpected(*args):
        pytest.fail("Repository work must not start with exhausted quota")
    monkeypatch.setattr(f,"prepare_clone",unexpected)
    events=[]
    with pytest.raises(ProviderFailure,match="provider_quota"):
        f.generate(tmp_path/"source",tmp_path/"out",provider,progress=lambda *x:events.append(x))
    assert events[-1][0:2]==("repository","failed")
    assert not (tmp_path/"out").exists()

@pytest.mark.parametrize("failures",[0,1,2])
def test_live_provider_stops_repeated_malformed_responses(tmp_path,monkeypatch,orchestration,failures):
    provider=real_test_provider()
    monkeypatch.setattr(provider,"check_free_quota",lambda budget:50)
    def generate(role,prompt,budget):
        family=next(k for k in f.FAMILIES if "Family: "+k in prompt)
        return spec_for(family).model_dump()
    monkeypatch.setattr(provider,"generate",generate)
    calls=[]
    def build(root,candidate,p,budget,spec,context,baseline,**kwargs):
        calls.append(spec.family)
        if len(calls)<=failures:
            raise ProviderFailure("provider_invalid_response")
        return orchestration(root,candidate,p,budget,spec,context,baseline,**kwargs)
    monkeypatch.setattr(f,"build_candidate",build)
    out=tmp_path/"out"
    events=[]
    assert f.generate(tmp_path,out,provider,progress=lambda *x:events.append(x))==(failures<2)
    manifest=read_manifest(out)
    if failures==2:
        assert len(calls)==2 and manifest["accepted"]==[]
        assert events[-1][0:2]==("validation","failed")
    else:
        assert len(manifest["accepted"])==5
    assert any("Free-model quota available: 50" in event[2] for event in events)


def test_live_rate_limit_stops_without_more_candidates(tmp_path,monkeypatch,orchestration):
    provider=real_test_provider()
    monkeypatch.setattr(provider,"check_free_quota",lambda budget:50)
    def rejected(*args):
        raise ProviderFailure("provider_rate_limit")
    monkeypatch.setattr(provider,"generate",rejected)
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,provider)
    assert len(read_manifest(out)["attempts"])==1

@pytest.mark.parametrize("accepted",[True,False])
def test_one_task_diagnostic_never_claims_five_package_gate(tmp_path,monkeypatch,orchestration,accepted):
    if not accepted:
        def rejected(*args,**kwargs):
            raise ValueError("Rejected diagnostic")
        monkeypatch.setattr(f,"build_candidate",rejected)
    out=tmp_path/"out"
    assert not f.generate(tmp_path,out,Generator(),one_task=True)
    manifest=read_manifest(out)
    assert len(manifest["accepted"])==int(accepted)
    assert len(manifest["attempts"])==(1 if accepted else 3)
    assert not manifest["matrix_and_mutation_ready"] and not manifest["submission_ready"]
    assert {row["family"] for row in manifest["attempts"]}=={next(iter(f.FAMILIES))}

@pytest.mark.parametrize("verified,fixture,expected",[(1,False,True),(0,False,False),(1,True,False)])
def test_one_task_cli_result(tmp_path,monkeypatch,verified,fixture,expected):
    from codeforge.competition import artifacts
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    def generate(*args,**kwargs):
        assert kwargs["one_task"] is True
        return False
    monkeypatch.setattr(f,"generate",generate)
    monkeypatch.setattr(artifacts,"report",lambda out:{"verified":verified,"fixtureOnly":fixture})
    assert f.run_live(tmp_path,tmp_path/"out",10000,60,one_task=True)==expected

def test_one_task_rejects_resume(tmp_path,monkeypatch):
    monkeypatch.setattr(ChatProvider,"from_env",lambda:Generator())
    with pytest.raises(ValueError,match="fresh output"):
        f.run_live(tmp_path,tmp_path/"out",10000,60,tmp_path/"previous",one_task=True)

def test_cli_one_task_option(tmp_path,monkeypatch):
    monkeypatch.setattr(sys,"argv",["codeforge","generate","--source",str(tmp_path),"--out",str(tmp_path/"out"),"--one-task"])
    def run(*args,**kwargs):
        assert kwargs=={"one_task":True}
        return True
    monkeypatch.setattr(cli,"run_live",run)
    assert cli.main()==0

@pytest.mark.parametrize("action,extra",[("baseline",[]),("generate",["--resume-from","previous"])])
def test_cli_one_task_rejects_invalid_combinations(monkeypatch,action,extra):
    monkeypatch.setattr(sys,"argv",["codeforge",action,"--one-task",*extra])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code==2
