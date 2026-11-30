"""Real Harbor integration fixture, deliberately NOT a competition task."""
import difflib
import json
from pathlib import Path
from codeforge.budget import Budget
from codeforge.contracts import Spec
from codeforge.competition.baseline import prepare_clone, run_baseline
from codeforge.competition.factory import build_candidate
from codeforge.competition.intelligence import index, symbols, retrieve, upstream_snapshot, review_candidate

out=Path("competition-smoke")
out.mkdir()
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
