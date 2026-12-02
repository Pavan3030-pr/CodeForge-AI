"""Real Harbor integration fixture, deliberately NOT a competition task."""
import difflib
import json
import os
from pathlib import Path
from codeforge.budget import Budget
from codeforge.contracts import Spec
from codeforge.competition.baseline import prepare_clone, run_baseline
from codeforge.competition.factory import build_candidate
from codeforge.competition.intelligence import index, symbols, retrieve, upstream_snapshot, review_candidate

out=Path(os.environ.get("CODEFORGE_SMOKE_OUT","competition-smoke"))
out.mkdir(parents=True,exist_ok=False)
source=prepare_clone(out/"click")
baseline=run_baseline(source,out/"baseline")
name="src/click/utils.py"
original=(source/name).read_text()
def patch_for(expression):
    changed=original+"\n\ndef _codeforge_smoke(value):\n    return "+expression+"\n"
    return "diff --git a/"+name+" b/"+name+"\n"+"".join(difflib.unified_diff(original.splitlines(keepends=True),changed.splitlines(keepends=True),fromfile="a/"+name,tofile="b/"+name))

tests="""import click.utils

def test_positive():
    assert hasattr(click.utils, "_codeforge_smoke") and click.utils._codeforge_smoke(2)==4

def test_zero():
    assert hasattr(click.utils, "_codeforge_smoke") and click.utils._codeforge_smoke(0)==0

def test_negative():
    assert hasattr(click.utils, "_codeforge_smoke") and click.utils._codeforge_smoke(-2)==-4
"""
spec=Spec(title="Infrastructure smoke fixture only",family="Business rules",difficulty="easy",
          requirements=["Return twice the positive input value.","Return zero for zero and preserve negative sign."])
class FixtureProvider:
    model="deterministic-ci-fixture"
    calls=0
    def generate(self,role,prompt,budget):
        budget.charge(100)
        if role=="reference developer":
            assert tests not in prompt and "test_positive" not in prompt
            self.calls+=1
            return {"patch":patch_for("value * 3" if self.calls==1 else "value * 2")}
        if role=="independent test writer":
            assert patch_for("value * 3") not in prompt
            return {"code":tests,"trace":[{"requirement":1,"tests":["test_positive"]},{"requirement":2,"tests":["test_zero","test_negative"]}]}
        if role=="adversarial mutation":
            assert tests not in prompt
            return {"patches":[patch_for(x) for x in ("value * 3","value * 2 if value else 1","abs(value) * 2")]}
        if role=="independent novelty and diversity reviewer":
            # Synthetic reviewer response tests citation validation, not actual novelty.
            import re
            p,start,end=re.search(r"\[([^\n:]+):(\d+)-(\d+)\]",prompt).groups()
            return {"verdict":"novel","rationale":"Infrastructure fixture only","citations":[{"path":p,"start":int(start),"end":int(end)}]}
        raise AssertionError(role)

provider=FixtureProvider()
budget=Budget(100000,1800)
candidate=out/"candidate"
candidate.mkdir()
assert symbols(source,name)
assert retrieve(index(source),"echo file stream",name)
upstream_sha=upstream_snapshot(out/"upstream")
review=review_candidate(provider,budget,spec,index(out/"upstream"),upstream_sha,[])
assert review["upstream_commit"]==upstream_sha
task,evidence=build_candidate(source,candidate,provider,budget,spec,"Pinned fixture context",baseline)
assert evidence["nop"]["reward"]==0
assert evidence["oracle"]["reward"]==1
assert len(evidence["oracle_repeats"])==2 and all(x["reward"]==1 for x in evidence["oracle_repeats"])
assert len(evidence["mutations"])==3 and all(x["killed"] for x in evidence["mutations"])
assert evidence["repairs"][0]["target"]=="reference"
assert all(x["nop_failed"] and x["oracle_passed"] for x in evidence["traceability"])
(out/"smoke-result.json").write_text(json.dumps({"fixture_only":True,"upstream_review_fixture":review,**evidence},indent=2))
print("HARBOR_SMOKE_VALIDATED",evidence["nop"]["reward"],evidence["oracle"]["reward"])
print("HARBOR_STRENGTH_VALIDATED oracle=3/3 mutants=3/3 repair=1/1 trace=2/2")

# Exercise the same independent solver evaluator against the validated fixture.
# The two providers deliberately return different implementations, not live model outputs.
from codeforge.competition.evaluation import benchmark, compare_generation, package_hashes
import shutil

class SolverFixture:
    def __init__(self, expression, model):
        self.expression=expression
        self.model=model
        self.usage=[]
    def generate(self,role,prompt,budget):
        assert role=="independent benchmark solver"
        assert tests not in prompt and patch_for("value * 2") not in prompt
        assert "test_positive" not in prompt and "Reference patch:" not in prompt
        budget.charge(100)
        self.usage.append({"total_tokens":100,"cost_usd":None})
        return {"patch":patch_for(self.expression)}

run=out/"benchmark-input"
(run/"tasks").mkdir(parents=True)
target=run/"tasks/click-task-001"
shutil.copytree(task,target)
(run/"candidates/1-1").mkdir(parents=True)
shutil.copytree(candidate/"validation-0",run/"candidates/1-1/validation-0")
from codeforge.competition.baseline import COMMIT, REPOSITORY
(run/"manifest.json").write_text(json.dumps({"base_commit":COMMIT,"repository":REPOSITORY,
    "accepted":[{"task":target.name,"sha256":package_hashes(target)}],
    "attempts":[{"candidate":"candidates/1-1","status":"accepted"}]}))
rows=benchmark(source,run,out/"benchmark",{"fixture-correct":SolverFixture("value * 2","fixture-correct"),
    "fixture-incorrect":SolverFixture("value * 3","fixture-incorrect")},50000,600,1,fixture=True)
assert [r["outcome"] for r in rows]==["pass","fail"], rows
assert rows[0]["reward"]==1 and 0<=rows[1]["reward"]<1
assert all(r["fixture"] and r["tokens"]==100 and r["costUsd"] is None for r in rows)
comparison=compare_generation(run)
assert comparison["first_matrix_passed"]==0 and comparison["final_accepted"]==1
(out/"comparison.json").write_text(json.dumps(comparison,indent=2))
print("HARBOR_SOLVER_FIXTURE_VALIDATED correct=pass incorrect=fail comparison=0_to_1")

# Exercise API delivery against actual Harbor trial outputs, never fabricated rewards.
from fastapi.testclient import TestClient
from codeforge.api import create_app
from codeforge.competition import artifacts
from codeforge.competition.factory import FAMILIES
import io
import time
import zipfile

class EvidenceFixtureService:
    def execute(self,conf,ident,stage,checkpoint,root):
        root.mkdir(parents=True)
        output=root/"output"
        (output/"tasks").mkdir(parents=True)
        for name in ("baseline.json","baseline-tests.log"):
            shutil.copyfile(out/"baseline"/name,output/name)
        shutil.copytree(task,output/"tasks/click-task-001")
        (output/"candidates").mkdir()
        shutil.copytree(candidate,output/"candidates/1-1")
        rec={"task":"click-task-001","title":spec.title,"family":spec.family,
             "difficulty":spec.difficulty,"requirements":spec.requirements,
             "candidate":"candidates/1-1","novelty_review":review,**evidence}
        (output/"manifest.json").write_text(json.dumps({"base_commit":COMMIT,
            "repository":REPOSITORY,"model":"fixture-only","upstream_commit":review["upstream_commit"],"accepted":[rec],"attempts":[],
            "matrix_and_mutation_ready":False,"submission_ready":False}))
        stage("repository","passed","Fixture baseline")
        stage("validation","passed","Real Harbor fixture")
        stage("export","failed","One fixture only, not a submission")
        return False,artifacts.evidence(output,ident)

api_root=out/"api-runs"
with TestClient(create_app(out/"api.sqlite",competition_factory=EvidenceFixtureService,
                           artifact_root=api_root),base_url="http://localhost:8000") as client:
    conf={"repository":REPOSITORY,"ref":COMMIT,"count":5,"families":list(FAMILIES),
          "maxTokens":500000,"maxSeconds":7200}
    response=client.post("/api/v1/runs",json=conf)
    assert response.status_code==202,response.text
    rid=response.json()["runId"]
    base="/api/v1/runs/"+rid
    for _ in range(600):
        state=client.get(base).json()
        if state["status"] in {"failed","completed","cancelled"}:
            break
        time.sleep(.05)
    assert state["status"]=="failed",state
    response=client.get(base+"/report")
    assert response.status_code==200,response.text
    audit=response.json()
    assert audit["verified"]==1 and not audit["fivePackageGate"],audit
    response=client.get(base+"/evidence")
    assert response.status_code==200 and response.json()["tasks"][0]["status"]=="accepted",response.text[:1000]
    assert client.get(base+"/tasks/click-task-001/passport").json()["packageVerified"]
    response=client.get(base+"/packages/click-task-001")
    assert response.status_code==200,response.text[:500]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "click-task-001/task.toml" in archive.namelist()
        assert "click-task-001/solution/reference.patch" in archive.namelist()
    assert client.get(base+"/packages").status_code==409
    # Verify trial and trace tampering are independently rejected before package tampering.
    manifest_path=api_root/rid/"output/manifest.json"
    original_manifest=manifest_path.read_text()
    changed_manifest=json.loads(original_manifest)
    changed_manifest["accepted"][0]["traceability"][0]["tests"]=["test_feature.py::invented"]
    manifest_path.write_text(json.dumps(changed_manifest))
    assert client.get(base+"/packages/click-task-001").status_code==409
    manifest_path.write_text(original_manifest)
    baseline_path=api_root/rid/"output/baseline.json"
    saved_baseline=baseline_path.read_text()
    changed_baseline=json.loads(saved_baseline)
    changed_baseline["passed"].pop()
    baseline_path.write_text(json.dumps(changed_baseline))
    assert client.get(base+"/packages/click-task-001").status_code==409
    baseline_path.write_text(saved_baseline)
    from codeforge.competition.recovery import restore_verified
    recovered=out/"recovery-checkpoint"
    (recovered/"tasks").mkdir(parents=True)
    for name in ("baseline.json","baseline-tests.log"):
        shutil.copyfile(out/"baseline"/name,recovered/name)
    baseline_record=json.loads((recovered/"baseline.json").read_text())
    restored,provenance=restore_verified(api_root/rid/"output",recovered,baseline_record,
                                         review["upstream_commit"],lambda:None)
    assert len(restored)==1 and provenance["reusedTasks"]==["click-task-001"]
    assert artifacts.verify_task(recovered,restored[0]).is_dir()
    print("HARBOR_CHECKPOINT_FIXTURE_VALIDATED reused=1")
    # Independently tamper actual fixture metadata and trials, then restore originals.
    from copy import deepcopy
    original=json.loads(original_manifest)
    for field,value in (("candidate","../bad"),("validation_dir","bad"),("oracle_repeats",[]),("mutations",[])):
        changed=deepcopy(original)
        changed["accepted"][0][field]=value
        manifest_path.write_text(json.dumps(changed))
        assert client.get(base+"/report").json()["verified"]==0,field
    manifest_path.write_text(original_manifest)
    changed=deepcopy(original)
    changed["accepted"][0]["nop"]["evidence_sha256"]["result"]="0"*64
    manifest_path.write_text(json.dumps(changed))
    assert client.get(base+"/packages/click-task-001").status_code==409
    manifest_path.write_text(original_manifest)
    changed=deepcopy(original)
    changed["accepted"][0]["oracle"]["reward"]=0.5
    manifest_path.write_text(json.dumps(changed))
    assert client.get(base+"/report").json()["verified"]==0
    manifest_path.write_text(original_manifest)
    modified=api_root/rid/"output/tasks/click-task-001/instruction.md"
    modified.write_text("Tampered package")
    assert client.get(base+"/packages/click-task-001").status_code==409
    assert client.get(base+"/report").json()["verified"]==0
print("HARBOR_API_FIXTURE_VALIDATED report=pass passport=pass individual_zip=pass incomplete_bundle=blocked tampering=blocked trace_tampering=blocked baseline_tampering=blocked")
