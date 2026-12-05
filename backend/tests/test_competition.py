import pytest
from codeforge.competition.packaging import feature_ids
from codeforge.competition.harbor import accepted

def test_feature_ids():
    assert feature_ids("def test_a():\n    assert True\ndef test_b():\n    assert True\n")==["test_feature.py::test_a","test_feature.py::test_b"]

@pytest.mark.parametrize("source",["def test_a():\n    pass", "@pytest.mark.parametrize('x',[1])\ndef test_a(x):\n    pass\ndef test_b():\n    pass"])
def test_invalid_feature_collection(source):
    with pytest.raises(ValueError):
        feature_ids(source)

def record(reward,passed,failed,regression_failed=False):
    return {"reward":reward,"regression":{"failed":["existing"] if regression_failed else []},
            "feature":{"ids":["a","b"],"passed":passed,"failed":failed}}

def test_matrix():
    nop=record(0,[],["a","b"])
    oracle=record(1,["a","b"],[])
    assert accepted(nop,oracle)
    assert not accepted(record(0,[],["a","b"],True),oracle)
    assert not accepted(record(.5,["a"],["b"]),oracle)
    assert not accepted(nop,record(0,[],["a","b"]))

from codeforge.competition.quality import mutation_gate, mutation_killed, patch_fingerprint, requirement_overlap

def test_mutation_gate_requires_three_distinct_kills():
    records=[{"fingerprint":str(i),"killed":True} for i in range(3)]
    assert mutation_gate(records)
    assert not mutation_gate(records[:2])
    assert not mutation_gate([records[0]]*3)
    assert not mutation_gate([*records[:2],{"fingerprint":"2","killed":False}])

def test_mutation_behavior_not_regression_failure():
    reference={"feature":{"ids":["a","b"]},"regression":{"ids":["old"],"passed":["old"]}}
    trial={"reward":.5,"feature":{"ids":["a","b"],"passed":["a"],"failed":["b"],"invalid":[],"skipped":[]},"regression":{"ids":["old"],"passed":["old"],"failed":[]}}
    assert mutation_killed(trial,reference)
    assert not mutation_killed({**trial,"regression":{"ids":["old"],"passed":[],"failed":["old"]}},reference)
    assert not mutation_killed({**trial,"reward":1},reference)

def test_variation_fingerprints():
    assert patch_fingerprint("+foo = 1\n") == patch_fingerprint("+foo=1\n")
    assert patch_fingerprint("+foo=1") != patch_fingerprint("+foo=2")
    assert requirement_overlap(["Add a new flag"],["Add a new flag"]) == 1

from codeforge.competition.intelligence import index, retrieve, symbols, review_candidate
from codeforge.competition.traceability import validate_trace, failed_requirements, attach_observations
from codeforge.competition.factory import repair_target
from codeforge.contracts import Spec
from codeforge.budget import Budget

CODE="def test_a():\n    assert True\ndef test_b():\n    assert True\n"
REQ=["A new feature requirement","Another feature requirement"]
MAP=[{"requirement":1,"tests":["test_a"]},{"requirement":2,"tests":["test_b"]}]

def test_traceability():
    trace=validate_trace(CODE,REQ,MAP)
    nop={"feature":{"failed":["test_feature.py::test_a","test_feature.py::test_b"]}}
    oracle={"feature":{"passed":["test_feature.py::test_a","test_feature.py::test_b"],"failed":[]}}
    assert failed_requirements(trace,nop)==[1,2]
    assert all(x["oracle_passed"] and x["nop_failed"] for x in attach_observations(trace,nop,oracle))

@pytest.mark.parametrize("mapping",[[],[MAP[0],MAP[0]],[MAP[0],{"requirement":2,"tests":["test_missing"]}],[MAP[0],{"requirement":2,"tests":["test_a"]}]])
def test_trace_rejects_invalid_coverage(mapping):
    with pytest.raises(ValueError):
        validate_trace(CODE,REQ,mapping)

def test_repair_target():
    nop=record(0,[],["a","b"])
    oracle=record(.5,["a"],["b"])
    assert repair_target(nop,oracle)=="reference"
    assert repair_target(record(.5,["a"],["b"]),oracle)=="tests"
    assert repair_target(record(0,[],["a","b"],True),oracle)=="reject"

def test_repository_retrieval_and_review(tmp_path):
    p=tmp_path/"src/click/utils.py"
    p.parent.mkdir(parents=True)
    p.write_text("def echo_message(value):\n    return value\n")
    segments=index(tmp_path)
    assert symbols(tmp_path,"src/click/utils.py")==["echo_message:1-2"]
    assert retrieve(segments,"echo_message","")[0].path=="src/click/utils.py"
    spec=Spec(title="Add echo_message conversion",family="Business rules",difficulty="easy",requirements=REQ)
    class Reviewer:
        def generate(self,role,prompt,budget):
            return {"verdict":"existing","rationale":"Matching symbol","citations":[{"path":"src/click/utils.py","start":1,"end":2}]}
    assert review_candidate(Reviewer(),Budget(10000,60),spec,segments,"a"*40,[])["verdict"]=="existing"
    class IdReviewer:
        def generate(self,role,prompt,budget):
            assert '"E1": {"path": "src/click/utils.py", "start": 1, "end": 2}' in prompt
            return {"verdict":"existing","rationale":"Matching symbol","citation_ids":["E1"]}
    assert review_candidate(IdReviewer(),Budget(10000,60),spec,segments,"a"*40,[])["citations"]==[{"path":"src/click/utils.py","start":1,"end":2}]
    class BadReviewer:
        def generate(self,*args):
            return {"verdict":"novel","rationale":"Unknown","citations":[{"path":"fake","start":1,"end":2}]}
    with pytest.raises(ValueError,match="Unverifiable"):
        review_candidate(BadReviewer(),Budget(10000,60),spec,segments,"a"*40,[])

from codeforge.competition.evaluation import summarize, calibrate, classify_trial, package_hashes, models_from_env, compare_generation
import json

def solver_row(model, outcome, reward, cost=None):
    return {"taskId":"click-task-001","model":model,"outcome":outcome,"reward":reward,
            "costUsd":cost,"tokens":100,"durationMs":200,"fixture":False}

def test_summary_distinguishes_errors_and_incomplete_cost():
    rows=[solver_row("a","pass",1,.1),solver_row("a","fail",.5,.2),solver_row("a","error",None)]
    result=summarize(rows)[0]
    assert result["pass_rate_all_attempts"]==pytest.approx(1/3)
    assert result["pass_rate_valid"]==.5
    assert result["mean_reward_valid"]==.75
    assert result["errors"]==1 and result["cost_usd"] is None

def test_calibration_requires_complete_sample():
    rows=[{**solver_row(m,"pass",1),"repetition":i} for m in ("a","b") for i in range(1,4)]
    assert calibrate(rows)[0]["observedDifficulty"]=="easy"
    assert calibrate(rows[:3])[0]["observedDifficulty"]=="unrated"
    assert calibrate(rows+[solver_row("b","error",None)])[0]["observedDifficulty"]=="unrated"

def test_regression_failure_overrides_reward():
    assert classify_trial({"reward":1,"regression":{"failed":["old"]},"feature":{"failed":[]}})==("fail","regression_failure")

def test_package_integrity(tmp_path):
    (tmp_path/"instruction.md").write_text("original")
    old=package_hashes(tmp_path)
    (tmp_path/"instruction.md").write_text("modified")
    assert package_hashes(tmp_path)!=old
    (tmp_path/"linked").symlink_to(tmp_path/"instruction.md")
    with pytest.raises(ValueError):
        package_hashes(tmp_path)

def test_solver_configuration_rejects_missing_secret(monkeypatch):
    monkeypatch.setenv("CODEFORGE_SOLVER_MODELS",json.dumps([{"id":"a","endpoint":"https://openrouter.ai/api/v1/chat/completions","model":"qwen/qwen3-coder:free","key_env":"MISSING_KEY"}]))
    monkeypatch.delenv("MISSING_KEY",raising=False)
    with pytest.raises(ValueError,match="missing"):
        models_from_env()
    monkeypatch.setenv("MISSING_KEY","test-secret")
    assert models_from_env()["a"].model=="qwen/qwen3-coder:free"

def test_comparison_preserves_unknown(tmp_path):
    (tmp_path/"manifest.json").write_text(json.dumps({"attempts":[{"candidate":"candidates/1-1","status":"rejected"}]}))
    result=compare_generation(tmp_path)
    assert result["first_matrix_observed"]==0 and result["records"][0]["matrix_passed"] is None

def test_single_attempt_policy_does_not_retry_invalid_patch(tmp_path,monkeypatch):
    import codeforge.competition.factory as factory
    calls=[]
    def invalid(*args,**kwargs):
        calls.append(1)
        return "not a patch"
    def reject(*args):
        raise ValueError("out of scope")
    monkeypatch.setattr(factory,"reference",invalid)
    monkeypatch.setattr(factory,"validate_patch",reject)
    with pytest.raises(ValueError):
        factory.build_candidate(tmp_path,tmp_path,None,Budget(10000,60),None,"context",{},allow_repair=False)
    assert len(calls)==1
    with pytest.raises(ValueError):
        factory.build_candidate(tmp_path,tmp_path,None,Budget(10000,60),None,"context",{})
    assert len(calls)==3

def test_provider_usage_records_reported_zero(monkeypatch):
    from codeforge import provider as module
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self,*args):
            return json.dumps({"usage":{"total_tokens":12,"prompt_tokens":10,"completion_tokens":2,"cost":0},
                "choices":[{"message":{"content":"{}"}}]}).encode()
    class Opener:
        def open(self,*args,**kwargs): return Response()
    monkeypatch.setattr(module,"build_opener",lambda *args:Opener())
    client=module.ChatProvider("https://openrouter.ai/api/v1/chat/completions","test-key","qwen/qwen3-coder:free")
    budget=Budget(10000,60)
    assert client.generate("test","hello",budget)=={}
    assert budget.used_tokens==12 and client.usage[0]["cost_usd"]==0
    assert client.usage[0]["input_tokens"]==10

from codeforge.competition.integrity import validate_observation
from codeforge.competition.policy import check_feature_source, check_source_change
from copy import deepcopy

def observation():
    def rec(passed,failed,skipped):
        return {"ids":passed+failed+skipped,"passed":passed,"failed":failed,"skipped":skipped,
                "invalid":[],"nonassertion":[],"exit":int(bool(failed))}
    expected={"feature":{"a","b"},"regression":{"old"},"skipped":{"platform"}}
    observed={"feature":rec(["a"],["b"],[]),"regression":rec(["old"],[],["platform"]),"reward":.5}
    return observed,expected

def test_observation_recomputes_reward_and_exact_inventory():
    observed,expected=observation()
    assert validate_observation(observed,expected)==.5
    for key,value in [("reward",1),("reward",float("nan")),("reward",True)]:
        with pytest.raises(ValueError):
            validate_observation({**observed,key:value},expected)
    for field,value in [("ids",["a","a","b"]),("nonassertion",["b"]),("passed",["a","b"]),("skipped",["a"]),("exit",0)]:
        tampered=deepcopy(observed)
        tampered["feature"][field]=value
        with pytest.raises(ValueError):
            validate_observation(tampered,expected)

@pytest.mark.parametrize("source",[
    "import subprocess\ndef test_a():\n    assert True",
    "import click\nclick.echo('top level')\ndef test_a():\n    assert True",
    "import pytest\ndef test_a():\n    pytest.skip('bad')",
    "def pytest_collection_modifyitems(items):\n    items.clear()\ndef test_a():\n    assert True",
    "def test_a():\n    pass",
    "def test_a():\n    assert object.__class__",
])
def test_feature_guard_rejects_manipulation(source):
    with pytest.raises(ValueError):
        check_feature_source(source)

def test_source_guard_detects_added_sensitive_capabilities():
    check_source_change("import os\ndef f(): return 1","import os\ndef f(): return 2")
    with pytest.raises(ValueError):
        check_source_change("def f(): return 1","import subprocess\ndef f(): return 2")
    with pytest.raises(ValueError):
        check_source_change("import os\ndef f(): return 1","import os\ndef f(): return os.getenv('KEY')")

def test_calibration_requires_complete_distinct_live_trials():
    rows=[{**solver_row(m,"pass",1),"providerModel":m,"repetition":i} for m in ("a","b") for i in range(1,4)]
    assert calibrate(rows,6)[0]["observedDifficulty"]=="easy"
    assert calibrate(rows,8)[0]["observedDifficulty"]=="unrated"
    assert calibrate([dict(r,fixture=True) for r in rows],6)[0]["observedDifficulty"]=="unrated"
    assert calibrate([dict(r,providerModel="same") for r in rows],6)[0]["observedDifficulty"]=="unrated"
    assert calibrate([rows[0]]*6,6)[0]["observedDifficulty"]=="unrated"

def test_invalid_solution_has_no_fabricated_reward():
    rows=[solver_row("a","pass",1),solver_row("a","fail",None)]
    s=summarize(rows)[0]
    assert s["pass_rate_valid"]==.5 and s["mean_reward_valid"]==1
    assert s["observed_rewards"]==1

def test_duplicate_solver_aliases_rejected(monkeypatch):
    config=[{"id":ident,"endpoint":"https://openrouter.ai/api/v1/chat/completions","model":"qwen/qwen3-coder:free","key_env":"TEST_KEY"} for ident in ("one","two")]
    monkeypatch.setenv("CODEFORGE_SOLVER_MODELS",json.dumps(config))
    monkeypatch.setenv("TEST_KEY","test")
    with pytest.raises(ValueError,match="Duplicate solver model"):
        models_from_env()

def test_package_hashing_limits_and_special_files(tmp_path,monkeypatch):
    import os
    from codeforge.competition import evaluation
    root=tmp_path/"package"
    with pytest.raises(ValueError,match="real directory"):
        evaluation.package_hashes(root)
    root.mkdir()
    (root/"nested").mkdir()
    (root/"nested"/"data").write_bytes(b"x"*66000)
    monkeypatch.setattr(evaluation,"MAX_PACKAGE_BYTES",66000)
    assert evaluation.package_hashes(root)["nested/data"]==__import__("hashlib").sha256(b"x"*66000).hexdigest()
    (root/"extra").write_bytes(b"x")
    with pytest.raises(ValueError,match="32 MiB"):
        evaluation.package_hashes(root)
    (root/"extra").unlink()
    monkeypatch.setattr(evaluation,"MAX_PACKAGE_ENTRIES",1)
    with pytest.raises(ValueError,match="Too many"):
        evaluation.package_hashes(root)
    monkeypatch.setattr(evaluation,"MAX_PACKAGE_ENTRIES",128)
    os.mkfifo(root/"fifo")
    with pytest.raises(ValueError,match="special files"):
        evaluation.package_hashes(root)

def test_package_file_type_changes_during_open(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import stat
    from codeforge.competition import evaluation
    (tmp_path/"normal").write_text("data")
    import os
    # Replace only the adapter module binding, not the global os module used by pytest.
    class OSProxy:
        def __getattr__(self,name):
            return getattr(os,name)
        def fstat(self,fd):
            return SimpleNamespace(st_mode=stat.S_IFIFO)
    monkeypatch.setattr(evaluation,"os",OSProxy())
    with pytest.raises(ValueError,match="changed type"):
        evaluation.package_hashes(tmp_path)


def test_review_retrieval_reserves_rare_requirement_context():
    from codeforge.competition.intelligence import Segment, review_excerpts, render
    spec=Spec(title="Add common conversion behavior",family="Business rules",difficulty="easy",
              requirements=["Support common conversion behavior","Preserve rare timezone offset"])
    common=[Segment("src/click/types.py",i,i,"common conversion behavior "*8) for i in range(1,31)]
    rare=Segment("tests/test_time.py",1,2,"rare timezone offset")
    excerpts=review_excerpts(common+[rare],spec,limit=1500)
    assert rare in excerpts and len(excerpts)==len(set(excerpts))
    assert len(render(excerpts))<=1500 and len(excerpts)<=24
    assert review_excerpts([],spec)==[]
    assert len(review_excerpts(common+[rare],spec,limit=10000))<=24


def test_normalized_paraphrase_screen_preserves_numbers_and_negation():
    from codeforge.competition.quality import normalized_requirements, near_duplicate
    left=["The parser must permit option 2","Retain output"]
    right=["Allow parser option 2","Preserve the output"]
    assert normalized_requirements(left)==normalized_requirements(right)
    assert near_duplicate(left,right)
    assert near_duplicate(["Same exact behavior"],["Same exact behavior"])
    assert not near_duplicate(["Allow port 2"],["Reject port 3"])
    assert not near_duplicate(["Allow port 2"],["Do not allow port 2"])


@pytest.mark.parametrize("left,right,kind,duplicate",[
    (["Permit option 2 and preserve output"],["Allow option 2 and preserve output"],"normalized_match",True),
    (["Support conversion and preserve original terminal output format exactly"],
     ["Support conversion and preserve original terminal output format"],"high_overlap",True),
    (["Preserve terminal output and allow a maximum of 20 characters"],
     ["Preserve terminal output and allow a maximum of 30 characters"],"constraint_difference",False),
    (["Allow the parser to process input and preserve the output exactly"],
     ["Do not allow the parser to process input and preserve the output exactly"],"constraint_difference",False),
    (["Preserve output","Convert alpha"],["Preserve output","Reject invalid date"],"shared_requirement",False),
    (["Convert alpha"],["Validate timezone"],"distinct",False)])
def test_similarity_profiles(left,right,kind,duplicate):
    from codeforge.competition.quality import similarity_profile, near_duplicate
    profile=similarity_profile(left,right)
    assert profile["kind"]==kind
    assert profile["duplicate"] is duplicate and near_duplicate(left,right) is duplicate

def test_calibration_requires_balanced_explicit_model_matrix():
    rows=[{**solver_row(m,"pass",1),"providerModel":m,"repetition":i} for m in ("a","b") for i in range(1,4)]
    assert calibrate(rows,6)[0]["observedDifficulty"]=="easy"
    uneven=[{**solver_row(m,"pass",1),"providerModel":m,"repetition":i} for m,n in (("a",4),("b",2)) for i in range(1,n+1)]
    missing=[{k:v for k,v in r.items() if k!="repetition"} for r in rows]
    gap=[dict(r,repetition=4) if j==0 else r for j,r in enumerate(rows)]
    alias=[dict(r,providerModel=" A ") if r["model"]=="b" else r for r in rows]
    drift=[dict(r,providerModel="b") if j==0 else r for j,r in enumerate(rows)]
    for bad in (uneven,missing,gap,alias,drift):
        assert calibrate(bad,6)[0]["observedDifficulty"]=="unrated"
