"""Exercise the optional development adapter's remaining failure paths.
Network and Docker fault injection are local, deterministic tests."""
import io
import tarfile
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
from codeforge import repository as repo, sandbox as sb, pipeline as p
from codeforge.budget import Budget, BudgetExceeded
from codeforge.contracts import Changes, Spec
from codeforge.sandbox import Result
from test_contracts import config
from test_pipeline import FixtureProvider, load_source, ORIGINAL, REFERENCE, TESTS, REGRESSION

def make_tar(path, entries):
    with tarfile.open(path,"w") as tar:
        for name,data in entries:
            info=tarfile.TarInfo(name)
            if data is None:
                info.type=tarfile.DIRTYPE
                tar.addfile(info)
            elif isinstance(data,bytes):
                info.size=len(data)
                tar.addfile(info,io.BytesIO(data))
            else:
                info.type=tarfile.SYMTYPE
                info.linkname=data
                tar.addfile(info)

def test_archive_extracts_ordinary_files(tmp_path):
    archive=tmp_path/"source.tar"
    make_tar(archive,[("tests",None),("tests/test_shop.py",REGRESSION.encode()),("shop.py",ORIGINAL.encode())])
    root=tmp_path/"out"
    repo.extract_archive(archive,root)
    assert (root/"shop.py").read_text()==ORIGINAL
    assert repo.safe_path("tests/test_shop.py").as_posix()=="tests/test_shop.py"

@pytest.mark.parametrize("mode,reason",[("link","special files"),("limit","adapter limits"),("unreadable","Unreadable")])
def test_archive_rejects_unsupported_members(tmp_path,monkeypatch,mode,reason):
    archive=tmp_path/"source.tar"
    make_tar(archive,[("shop.py","elsewhere" if mode=="link" else b"x=1")])
    if mode=="limit": monkeypatch.setattr(repo,"MAX_FILE",1)
    if mode=="unreadable": monkeypatch.setattr(tarfile.TarFile,"extractfile",lambda *a:None)
    with pytest.raises(ValueError,match=reason):
        repo.extract_archive(archive,tmp_path/"out")

def test_analyze_requires_tests_and_editable_source(tmp_path):
    with pytest.raises(ValueError,match="requires tests"):
        repo.analyze(tmp_path,"a"*40)
    (tmp_path/"tests").mkdir()
    (tmp_path/"tests/test_example.py").write_text("def test_example(): pass")
    (tmp_path/"bad.py").write_text("def :")
    (tmp_path/"large.py").write_text("x"*24001)
    (tmp_path/"link.py").symlink_to(tmp_path/"tests/test_example.py")
    with pytest.raises(ValueError,match="No supported"):
        repo.analyze(tmp_path,"a"*40)

@pytest.mark.parametrize("mode",["success","bad_commit","large"])
def test_ingest_pins_and_exports_committed_source(tmp_path,monkeypatch,mode):
    calls=[]
    def run(args,**kwargs):
        calls.append(args)
        assert kwargs["env"]["GIT_ALLOW_PROTOCOL"]=="https"
        if "rev-parse" in args:
            return SimpleNamespace(stdout=b"bad" if mode=="bad_commit" else b"a"*40)
        if "archive" in args:
            path=Path(next(a.split("=",1)[1] for a in args if a.startswith("--output=")))
            if mode=="large":
                with path.open("wb") as stream:
                    stream.truncate(repo.MAX_BYTES+1024*1024+1)
            else:
                make_tar(path,[("shop.py",ORIGINAL.encode()),("tests/test_shop.py",REGRESSION.encode())])
        return SimpleNamespace(stdout=b"")
    monkeypatch.setattr(repo.subprocess,"run",run)
    if mode=="success":
        result=repo.ingest(config(),tmp_path/"out",Budget(10000,60))
        assert result.commit=="a"*40 and result.editable==("shop.py",)
        assert any("fetch" in c and "main" in c for c in calls)
    else:
        with pytest.raises(ValueError,match="Invalid resolved commit" if mode=="bad_commit" else "archive too large"):
            repo.ingest(config(),tmp_path/"out",Budget(10000,60))

@pytest.mark.parametrize("mode,reason",[
    ("timeout","timed out"),("stream_large","exceeded"),("logs_large","exceeded"),
    ("missing","ambiguous"),("counts","Invalid test counts"),("skips","Skipped"),
    ("unavailable","unavailable"),("cleanup","ambiguous")])
def test_sandbox_error_contract(tmp_path,monkeypatch,mode,reason):
    child=Mock()
    child.stdout.fileno.return_value=5
    child.returncode=0
    child.poll.return_value=None if mode=="timeout" else 0
    selector=Mock()
    selector.__enter__=Mock(return_value=selector)
    selector.__exit__=Mock(return_value=False)
    selector.select.return_value=[] if mode=="timeout" else [object()]
    monkeypatch.setattr(sb.selectors,"DefaultSelector",lambda:selector)
    monkeypatch.setenv("CODEFORGE_AI_KEY","private-key")
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN","private-token")
    monkeypatch.setenv("DOCKER_CONTEXT","fixture-context")
    def start(*args,**kwargs):
        assert "CODEFORGE_AI_KEY" not in kwargs["env"] and "CODEFORGE_OPERATOR_TOKEN" not in kwargs["env"]
        assert kwargs["env"]["DOCKER_CONTEXT"]=="fixture-context"
        return child
    monkeypatch.setattr(sb.subprocess,"Popen",start)
    if mode=="stream_large":
        chunks=iter([b"x"*(1024*1024+1)])
    else:
        chunks=iter([b""])
    monkeypatch.setattr(sb.os,"read",lambda *a:next(chunks))
    counts={"tests":1,"failures":0,"errors":0,"skipped":0,"expectedFailures":0,"unexpectedSuccesses":0}
    if mode=="counts": counts["tests"]=-1
    if mode=="skips": counts["skipped"]=1
    def run(args,**kwargs):
        assert "CODEFORGE_AI_KEY" not in kwargs["env"] and "CODEFORGE_OPERATOR_TOKEN" not in kwargs["env"]
        assert kwargs["env"]["DOCKER_CONTEXT"]=="fixture-context"
        if "rm" in args:
            if mode=="cleanup": raise OSError("cleanup error")
            return SimpleNamespace(stdout=b"",stderr=b"")
        if mode=="unavailable": raise OSError("no daemon")
        raw=b"x"*(1024*1024+1) if mode=="logs_large" else b"" if mode in {"missing","cleanup"} else ("CODEFORGE_RESULT "+json.dumps(counts)).encode()
        return SimpleNamespace(stdout=raw,stderr=b"")
    monkeypatch.setattr(sb.subprocess,"run",run)
    result=sb.DockerSandbox().run(tmp_path,"tests",Budget(10000,60))
    assert reason in result.detail and not result.passed
    if mode=="timeout": child.kill.assert_called_once()

def test_sandbox_rejects_invalid_directory(tmp_path):
    with pytest.raises(ValueError,match="Invalid test directory"):
        sb.DockerSandbox().run(tmp_path,"../secret",Budget(1000,60))

def test_changes_normalized_and_noop_rejected(tmp_path):
    source=load_source(None,tmp_path/"source",None)
    assert p.checked_changes(source,Changes(files={"shop.py":"x=1"}))["shop.py"]=="x=1\n"
    with pytest.raises(ValueError,match="No effective"):
        p.checked_changes(source,Changes(files={"shop.py":ORIGINAL}))

class PassingRegression:
    def run(self,*args): return Result(tests=1,exit_code=0,detail="fixture")

def test_pipeline_requires_baseline_regressions():
    class Failing:
        def run(self,*args): return Result(tests=1,failures=1,exit_code=1,detail="failed")
    events=[]
    with pytest.raises(RuntimeError,match="Original regression"):
        p.Pipeline(FixtureProvider(),Failing()).execute(config(),"run",lambda *s:events.append(s),source_loader=load_source)
    assert events[-1][1]=="failed"

@pytest.mark.parametrize("mode",["expired","requirements_budget","wrong_family","duplicate","candidate_budget","candidate_error","benchmark_budget"])
def test_pipeline_candidate_termination(mode,monkeypatch):
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if mode=="requirements_budget": raise BudgetExceeded("test")
            value=super().generate(role,prompt,budget)
            if mode=="wrong_family" and role=="requirements": value["family"]="State transitions"
            return value
    def source_loader(conf,root,budget):
        source=load_source(conf,root,budget)
        if mode=="expired": budget.deadline=0
        return source
    engine=p.Pipeline(Provider(),PassingRegression())
    def generate(*args):
        if mode=="candidate_budget": raise BudgetExceeded("test")
        if mode=="candidate_error": raise ValueError("test")
        return {"status":"accepted" if mode=="benchmark_budget" else "rejected","_test_source":TESTS}
    monkeypatch.setattr(engine,"generate_and_validate",generate)
    if mode=="benchmark_budget":
        def stop(*args): raise BudgetExceeded("test")
        monkeypatch.setattr(engine,"benchmark",stop)
    result=engine.execute(config(count=2 if mode=="duplicate" else 1),"run",lambda *a:None,source_loader=source_loader)
    if mode in {"expired","requirements_budget","candidate_budget","benchmark_budget"}:
        assert result["provenance"]["termination"]=="budget_exhausted"
    if mode=="duplicate":
        assert len(result["tasks"])==2 and "duplicated" in result["tasks"][1]["checks"][0]["detail"]
    if mode=="wrong_family":
        assert result["tasks"][0]["status"]=="rejected"
    if mode=="candidate_error":
        assert "ValueError" in result["tasks"][0]["checks"][0]["detail"]

def spec():
    return Spec.model_validate(FixtureProvider().generate("requirements","",Budget(10000,60)))

@pytest.mark.parametrize("mode",["reference_failure","bad_mutants"])
def test_pipeline_rejects_bad_validation_paths(tmp_path,mode):
    source=load_source(None,tmp_path/"source",None)
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if role=="independent test": return {"code":TESTS.rstrip()}
            if role=="adversarial mutation":
                return {"variants":[{"files":{"other.py":"pass"}},{"files":{"shop.py":"def :"}},{"files":{"shop.py":REFERENCE}}]}
            return super().generate(role,prompt,budget)
    class Sandbox:
        def run(self,path,directory,budget):
            if directory=="tests": return Result(tests=1,exit_code=0)
            if "baseline" in path.name or mode=="reference_failure":
                return Result(tests=3,failures=1,exit_code=1)
            return Result(tests=3,exit_code=0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert result["status"]=="rejected"
    if mode=="bad_mutants":
        assert result["mutantsTotal"]==0 and result["checks"][-1]["outcome"]=="fail"
    else: assert result["repeatsPassed"]==0

@pytest.mark.parametrize("mode",["fail","error","budget"])
def test_pipeline_solver_failure_modes(tmp_path,mode):
    source=load_source(None,tmp_path/"source",None)
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if mode=="error": raise ValueError("bad")
            if mode=="budget": raise BudgetExceeded("test")
            return super().generate(role,prompt,budget)
    class Sandbox:
        def run(self,*args): return Result(tests=3,failures=1,exit_code=1)
    engine=p.Pipeline(Provider(),Sandbox())
    args=(source,spec(),{"id":"test","passport":{"featureTests":3}},TESTS,tmp_path,0,Budget(10000,60),Result(tests=1,exit_code=0))
    if mode=="budget":
        with pytest.raises(BudgetExceeded): engine.benchmark(*args)
    else:
        result=engine.benchmark(*args)
        assert result["outcome"]==("fail" if mode=="fail" else "error")

def test_workspace_without_feature_tests(tmp_path):
    source=load_source(None,tmp_path/"source",None)
    dest=tmp_path/"copy"
    p.workspace(source,dest,{"shop.py":"x=1\n"},None)
    assert (dest/"shop.py").read_text()=="x=1\n"
    assert not (dest/"codeforge_checks").exists()

def test_solver_infrastructure_result_is_not_behavioral_failure(tmp_path):
    source=load_source(None,tmp_path/"source",None)
    class Sandbox:
        def run(self,*args):
            return Result(detail="Infrastructure error")
    engine=p.Pipeline(FixtureProvider(),Sandbox())
    result=engine.benchmark(source,spec(),{"id":"test","passport":{"featureTests":3}},TESTS,tmp_path,0,Budget(10000,60),Result(tests=1,exit_code=0))
    assert result["outcome"]=="error" and "Infrastructure error" in result["detail"]

def test_repository_context_budget_skips_later_large_entry(tmp_path):
    (tmp_path/"tests").mkdir()
    (tmp_path/"tests/test_shop.py").write_text(REGRESSION)
    (tmp_path/"a.py").write_text("x = "+repr("a"*20000))
    (tmp_path/"b.py").write_text("y = "+repr("b"*20000))
    result=repo.analyze(tmp_path,"a"*40)
    assert "a.py" in result.editable and "b.py" not in result.editable

def test_sandbox_missing_pipe_fails_closed(tmp_path,monkeypatch):
    child=Mock(stdout=None)
    child.poll.return_value=0
    monkeypatch.setattr(sb.subprocess,"Popen",lambda *a,**kw:child)
    cleanup=[]
    monkeypatch.setattr(sb.subprocess,"run",lambda args,**kw:cleanup.append(args))
    result=sb.DockerSandbox().run(tmp_path,"tests",Budget(10000,60))
    assert not result.passed and "pipe unavailable" in result.detail
    assert cleanup[0][:3]==["docker","rm","-f"]


@pytest.mark.parametrize("difficulty,accepted",[("easy",True),("hard",False),("mixed",True)])
def test_universal_difficulty_is_enforced(difficulty,accepted,monkeypatch):
    from codeforge.contracts import UniversalRunConfig
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            assert "Requested difficulty: "+difficulty in prompt
            return super().generate(role,prompt,budget)
    engine=p.Pipeline(Provider(),PassingRegression())
    generated=[]
    def generate(*args):
        generated.append(True)
        return {"status":"rejected"}
    monkeypatch.setattr(engine,"generate_and_validate",generate)
    cfg=UniversalRunConfig.model_validate({**config().model_dump(),"difficulty":difficulty,
        "adapter":"python-unittest-v1","authorized":True})
    result=engine.execute(cfg,"universal",lambda *a:None,source_loader=load_source)
    assert bool(generated)==accepted
    assert result["provenance"]["configuration"]["difficulty"]==difficulty
    assert result["provenance"]["adapter"]=="python-unittest-v1"
    assert result["tasks"][0]["status"]=="rejected"


@pytest.mark.parametrize("role",["requirements","reference implementation","independent solver"])
def test_universal_cancellation_propagates(role,monkeypatch):
    from codeforge.budget import RunCancelled
    class Provider(FixtureProvider):
        def generate(self,current,prompt,budget):
            if current==role:
                raise RunCancelled("fixture cancellation")
            return super().generate(current,prompt,budget)
    engine=p.Pipeline(Provider(),PassingRegression())
    if role=="independent solver":
        monkeypatch.setattr(engine,"generate_and_validate",lambda *a:{"status":"accepted","_test_source":TESTS})
    with pytest.raises(RunCancelled):
        engine.execute(config(),"cancelled",lambda *a:None,source_loader=load_source)

@pytest.mark.parametrize("adapter",["typescript-node-v1","cpp-ctest-v1","java-junit-v1"])
def test_compiled_source_inventory_boundaries(tmp_path,adapter):
    from codeforge.repository import analyze_compiled, COMPILED_ROOTS
    directory,suffixes=COMPILED_ROOTS[adapter]
    root=tmp_path/directory
    root.mkdir(parents=True)
    with pytest.raises(ValueError,match="No supported"):
        analyze_compiled(tmp_path,"a"*40,adapter)
    (root/"a").mkdir()
    suffix=suffixes[0]
    (root/("a"+suffix)).write_text("x"*20000)
    (root/("b"+suffix)).write_text("y"*20000)
    (root/("c"+suffix)).write_text("z"*24001)
    (root/("d"+suffix)).write_bytes(b"\xff")
    (root/("e"+suffix)).symlink_to(root/("a"+suffix))
    (root/"x.txt").write_text("ignored")
    (root/"skip.test.ts").write_text("ignored")
    source=analyze_compiled(tmp_path,"a"*40,adapter)
    assert source.editable==(directory+"/a"+suffix,)
    assert source.adapter==adapter
    assert p.checked_changes(source,Changes(files={source.editable[0]:"updated"}))=={source.editable[0]:"updated\n"}

def test_ingest_dispatches_compiled_analysis(tmp_path,monkeypatch):
    from codeforge.contracts import UniversalRunConfig
    def run(args,**kwargs):
        if "rev-parse" in args:
            return SimpleNamespace(stdout=b"a"*40)
        if "archive" in args:
            archive=Path(next(a.split("=",1)[1] for a in args if a.startswith("--output=")))
            make_tar(archive,[("src/main.ts",b"export const value=1;")])
        return SimpleNamespace(stdout=b"")
    monkeypatch.setattr(repo.subprocess,"run",run)
    conf=UniversalRunConfig.model_validate({**config().model_dump(),"adapter":"typescript-node-v1","difficulty":"mixed","authorized":True})
    assert repo.ingest(conf,tmp_path/"out",Budget(10000,60)).adapter=="typescript-node-v1"


def test_original_regression_context_is_bounded_and_excludes_generated_tests(tmp_path):
    from dataclasses import replace
    source=load_source(None,tmp_path/"source",None)
    (source.root/"tests"/"nested").mkdir()
    (source.root/"tests"/"ignored.txt").write_text("ignore-this")
    (source.root/"tests"/"link.py").symlink_to(source.root/"shop.py")
    (source.root/"codeforge_checks").mkdir()
    (source.root/"codeforge_checks"/"test_feature.py").write_text("hidden-feature")
    (source.root/"tests"/"zz.py").write_bytes(b"x"*7000+b"\xff")
    context=p.regression_context(source)
    assert "OriginalTests" in context and len(context)==6000
    assert "hidden-feature" not in context and "ignore-this" not in context and "link.py" not in context
    java=source.root/"src/test/java"
    java.mkdir(parents=True)
    (java/"OriginalTest.java").write_text("original-java-test")
    assert "original-java-test" in p.regression_context(replace(source,adapter="java-junit-v1"))

@pytest.mark.parametrize("kind,expected_calls,category",[
    ("invalid_once",2,None),("schema_once",2,None),("invalid_twice",2,"mutation_invalid_response_after_retry"),
    ("schema_twice",2,"mutation_invalid_response_after_retry"),("rate",1,"provider_rate_limit"),
    ("cost",1,"provider_cost_unverified"),("unknown",1,"provider_failure")])
def test_mutation_response_retry_is_bounded_and_preserves_evidence(tmp_path,kind,expected_calls,category):
    from codeforge.provider import ProviderFailure
    source=load_source(None,tmp_path/"source",None)
    calls=[]
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if role!="adversarial mutation":
                return super().generate(role,prompt,budget)
            calls.append(prompt)
            assert "OriginalTests" in prompt and TESTS not in prompt
            if kind in {"rate","cost","unknown"}:
                raise ProviderFailure({"rate":"provider_rate_limit","cost":"provider_cost_unverified","unknown":"secret-untrusted-detail"}[kind])
            if kind.endswith("twice") or len(calls)==1:
                if kind.startswith("schema"):
                    return {}
                raise ProviderFailure("provider_invalid_response")
            return super().generate(role,prompt,budget)
    class Sandbox:
        def run(self,path,directory,budget):
            if directory=="tests":
                return Result(tests=1,exit_code=0)
            if "baseline" in path.name or "mutant-" in path.name:
                return Result(tests=3,failures=1,exit_code=1)
            return Result(tests=3,exit_code=0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert len(calls)==expected_calls
    assert result["repeatsPassed"]==3 and result["referencePatch"] and result["testPatch"]
    if category:
        assert result["status"]=="rejected" and result["checks"][-1]=={"name":"mutation_generation","outcome":"error","detail":category}
    else:
        assert result["status"]=="accepted" and result["mutantsKilled"]==3

@pytest.mark.parametrize("mode",["replace","still_invalid","survivor","replacement_provider_failure"])
def test_mutation_batch_replacement_is_regression_only(tmp_path,mode):
    from codeforge.provider import ProviderFailure
    source=load_source(None,tmp_path/"source",None)
    calls=[]
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if role=="adversarial mutation":
                calls.append(prompt)
                if len(calls)==2 and mode=="replacement_provider_failure":
                    raise ProviderFailure("provider_rate_limit")
            return super().generate(role,prompt,budget)
    class Sandbox:
        def run(self,path,directory,budget):
            is_mutant="mutant-" in path.name
            if directory=="tests":
                if is_mutant and ("mutant-0-0" in path.name and mode!="survivor" or
                                  "mutant-1-0" in path.name and mode=="still_invalid"):
                    return Result(tests=1,failures=1,exit_code=1)
                return Result(tests=1,exit_code=0)
            if "baseline" in path.name or is_mutant and not ("mutant-0-0" in path.name and mode=="survivor"):
                return Result(tests=3,failures=1,exit_code=1)
            return Result(tests=3,exit_code=0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert len(calls)==(1 if mode=="survivor" else 2)
    assert result["status"]==("accepted" if mode=="replace" else "rejected")
    assert result["mutantsTotal"]==3
    assert len(result["mutationBatches"])==(2 if mode in {"replace","still_invalid"} else 1)
    assert result["mutationBatches"][0]["regressionPreserved"]==(mode=="survivor")
    if mode!="survivor":
        assert "previous complete batch violated" in calls[1] and TESTS not in calls[1]
    if mode=="replacement_provider_failure":
        assert result["checks"][-1]["detail"]=="provider_rate_limit"
    else:
        assert result["mutantsKilled"]==(3 if mode=="replace" else 2)

def test_no_accepted_candidates_mark_validation_failed(monkeypatch):
    engine=p.Pipeline(FixtureProvider(),PassingRegression())
    monkeypatch.setattr(engine,"generate_and_validate",lambda *a:{"status":"rejected"})
    events=[]
    result=engine.execute(config(),"run",lambda *a:events.append(a),source_loader=load_source)
    assert result["provenance"]["accepted"]==0
    assert any(name=="validation" and status=="failed" for name,status,_ in events)
    assert events[-1][:2]==("export","passed")


@pytest.mark.parametrize("mode",["provider_error","schema_error","still_broken","baseline_passes","executed_error"])
def test_typescript_test_repair_is_bounded_and_independent(tmp_path,mode):
    from codeforge.provider import ProviderFailure
    root=tmp_path/"source"
    (root/"src").mkdir(parents=True)
    (root/"src/shop.ts").write_text("export function total(a:number){return a;}\n")
    source=repo.analyze_compiled(root,"a"*40,"typescript-node-v1")
    original="export function total(a:number){return a;}\n"
    reference="export function total(a:number){return a+1;}\n"
    calls=[]
    first="const m=require('../src'); module.exports=[()=>{},()=>{},()=>{}];"
    repaired="const m=require('../src/shop.js'); module.exports=[()=>{},()=>{},()=>{}];"
    class Provider:
        def generate(self,role,prompt,budget):
            if role=="reference implementation":
                return {"files":{"src/shop.ts":reference}}
            assert role=="independent test"
            assert reference not in prompt and original in prompt
            assert '"../src/shop.js"' in prompt
            calls.append(prompt)
            if len(calls)==1:
                return {"code":first}
            if mode=="provider_error":
                raise ProviderFailure("provider_rate_limit")
            if mode=="schema_error":
                return {}
            return {"code":repaired+"\n"}
    class Sandbox:
        def run(self,path,directory,budget):
            if directory=="tests":
                return Result(tests=1,exit_code=0)
            if mode=="baseline_passes":
                return Result(tests=3,exit_code=0)
            if mode=="executed_error":
                return Result(tests=3,errors=1,exit_code=2)
            return Result(errors=1,exit_code=2,detail="0 tests; 0 assertion failures; 1 errors")
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert result["status"]=="rejected"
    if mode in {"baseline_passes","executed_error"}:
        assert len(calls)==1 and "testRepair" not in result
    else:
        assert len(calls)==2 and "testRepair" in result
        assert "require('../src')" in result["testRepair"]["originalTestPatch"]
        if mode in {"provider_error","schema_error"}:
            assert result["checks"][-1]["name"]=="test_generation"
            assert result["checks"][-1]["outcome"]=="error"
        else:
            assert "require('../src/shop.js')" in result["testPatch"]
            assert "repairedBaseline" in result["testRepair"]


@pytest.mark.parametrize("mode",["repair","still_fails","provider_error","invalid_repair","baseline_passes"])
def test_reference_repair_preserves_independent_test_and_original_attempt(tmp_path,mode):
    from codeforge.provider import ProviderFailure
    source=load_source(None,tmp_path/"source",None)
    calls=[]
    bad=REFERENCE.replace("price - discount","price")
    class Provider(FixtureProvider):
        def generate(self,role,prompt,budget):
            if role=="reference implementation":
                calls.append(prompt)
                assert TESTS not in prompt
                if len(calls)==1: return {"files":{"shop.py":bad}}
                assert "Feature gate passed: False" in prompt
                if mode=="provider_error": raise ProviderFailure("provider_rate_limit")
                if mode=="invalid_repair": return {"files":{"unapproved.py":"pass"}}
                return {"files":{"shop.py":REFERENCE if mode=="repair" else bad}}
            return super().generate(role,prompt,budget)
    class Sandbox:
        def run(self,path,directory,budget):
            if directory=="tests": return Result(tests=1,exit_code=0)
            assert (path/"codeforge_checks/test_feature.py").read_text()==TESTS
            if "baseline" in path.name and mode=="baseline_passes":
                return Result(tests=3,exit_code=0)
            if "baseline" in path.name or "mutant-" in path.name or (path/"shop.py").read_text()==bad:
                return Result(tests=3,failures=1,exit_code=1)
            return Result(tests=3,exit_code=0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert len(calls)==(1 if mode=="baseline_passes" else 2)
    assert result["status"]==("accepted" if mode=="repair" else "rejected")
    if mode=="baseline_passes":
        assert "referenceRepair" not in result
    else:
        assert "referenceRepair" in result and result["referenceRepair"]["originalReferencePatch"]
        assert not any(r["passed"] for r in result["referenceRepair"]["originalRepeatEvidence"])
    if mode=="repair": assert result["repeatsPassed"]==3 and result["mutantsKilled"]==3
    elif mode in {"provider_error","invalid_repair"}:
        assert any(c["name"]=="reference_repair" and c["outcome"]=="error" for c in result["checks"])

@pytest.mark.parametrize("tests,errors,failures,repair_expected",[(0,1,0,True),(3,3,0,True),(3,1,0,False),(3,2,1,False),(3,0,0,False)])
def test_cpp_repair_only_unusable_feature_cases(tmp_path,tests,errors,failures,repair_expected):
    root=tmp_path/"source"
    (root/"src").mkdir(parents=True)
    (root/"src/shop.cpp").write_text("int total(int a){return a;}\n")
    source=repo.analyze_compiled(root,"a"*40,"cpp-ctest-v1")
    calls=[]
    class Provider:
        def generate(self,role,prompt,budget):
            if role=="reference implementation":
                return {"files":{"src/shop.cpp":"int total(int a){return a+1;}\n"}}
            if role=="independent test review":
                return {"code":"bool codeforge_case(int i){return i==0; }"}
            assert role=="independent test" and "never use assert(), abort(), exit()" in prompt
            calls.append(prompt)
            return {"code":"bool codeforge_case(int i){return i==0; }"}
    class Sandbox:
        def run(self,path,directory,budget):
            if directory=="tests": return Result(tests=1,exit_code=0)
            return Result(tests=tests,errors=errors,failures=failures,exit_code=2 if errors else 0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,spec(),tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert result["status"]=="rejected"
    assert len(calls)==(2 if repair_expected else 1)
    assert ("testRepair" in result)==repair_expected


@pytest.mark.parametrize("mode",["corrected","unchanged","provider_error","invalid_response","repair_review_error"])
def test_cpp_consistency_review_uses_spec_not_reference_or_runtime_feedback(tmp_path,mode):
    from codeforge.provider import ProviderFailure
    root=tmp_path/"source"
    (root/"src").mkdir(parents=True)
    original="int total(int price,int discount=0){return price;}\n"
    reference="int total(int price,int discount=0){return price-price*discount/100;}\n"
    (root/"src/shop.cpp").write_text(original)
    source=repo.analyze_compiled(root,"a"*40,"cpp-ctest-v1")
    task=Spec(title="Percentage discount",family="Business rules",difficulty="easy",
              requirements=["Compute price minus the integer percentage discount.",
                            "For total(99,10) truncate 990/100 toward zero, giving 90."])
    bad="int total(int,int); bool codeforge_case(int i){if(total(99,10)!=89)return false;if(total(99,10)!=90)return false;return i>=0; }"
    good=bad.replace("if(total(99,10)!=89)return false;","")
    proposal=good if mode=="unchanged" else bad
    calls=[]
    executions=[]
    class Provider:
        def generate(self,role,prompt,budget):
            calls.append(role)
            if role=="reference implementation": return {"files":{"src/shop.cpp":reference}}
            if role=="independent test": return {"code":proposal}
            assert role=="independent test review"
            assert reference not in prompt and proposal in prompt
            assert "PROPOSED TEST SOURCE" in prompt and "Independently recompute" in prompt
            assert not any("reference" in name for name in executions)
            if mode=="provider_error" or mode=="repair_review_error" and calls.count(role)==2:
                raise ProviderFailure("provider_rate_limit")
            if mode=="invalid_response": return {}
            return {"code":good}
    class Sandbox:
        def run(self,path,directory,budget):
            executions.append(path.name)
            if directory=="tests": return Result(tests=1,exit_code=0)
            if mode=="repair_review_error": return Result(tests=3,errors=3,exit_code=2)
            assert (path/"codeforge_checks/feature.cpp").read_text()==good+"\n"
            # A passing baseline is rejected, even when the review succeeds.
            return Result(tests=3,exit_code=0)
    result=p.Pipeline(Provider(),Sandbox()).generate_and_validate(source,task,tmp_path,0,
        Budget(100000,60),Result(tests=1,exit_code=0))
    assert result["status"]=="rejected"
    if mode in {"provider_error","invalid_response","repair_review_error"}:
        assert any(c["name"]=="test_consistency_review" and c["outcome"]=="error" for c in result["checks"])
        assert not any("reference" in name for name in executions)
    else:
        assert len(result["testReviews"])==1
        assert result["testReviews"][0]["changed"]==(mode=="corrected")
        assert "!=89" not in result["testPatch"]
        assert ("!=89" in result["testReviews"][0]["proposedTestPatch"])==(mode=="corrected")
        assert result["checks"][0]["name"]=="baseline_feature" and result["checks"][0]["outcome"]=="fail"
