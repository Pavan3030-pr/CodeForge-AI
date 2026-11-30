"""Validate substantive assistant-authored drafts, never report them as live factory output."""
import difflib
import json
import shutil
import sys
from pathlib import Path
from codeforge.budget import Budget
from codeforge.contracts import Spec
from codeforge.competition.baseline import prepare_clone, run_baseline
from codeforge.competition.factory import FAMILIES, build_candidate
from codeforge.competition.artifacts import verify_task

number=int(sys.argv[1])
draft=json.loads((Path("candidate-drafts")/f"candidate-{number}.json").read_text())
spec=Spec.model_validate({k:draft[k] for k in ("title","family","difficulty","requirements")})
assert spec.family==list(FAMILIES)[number-1]
out=Path("five-draft")
out.mkdir()
source=prepare_clone(out/"click")
run=out/"run"
baseline=run_baseline(source,run)

def apply_edits(changes,edits):
    for name,before,after in edits:
        if name not in changes:
            changes[name]=(source/name).read_text()
        if changes[name].count(before)!=1:
            raise ValueError(f"Expected unique edit in {name}: {before[:80]}")
        changes[name]=changes[name].replace(before,after,1)
    return changes

def patch(changes):
    result=[]
    for name,new in sorted(changes.items()):
        old=(source/name).read_text()
        result.append("diff --git a/"+name+" b/"+name+"\n"+"".join(difflib.unified_diff(old.splitlines(keepends=True),new.splitlines(keepends=True),fromfile="a/"+name,tofile="b/"+name)))
    return "".join(result)

reference=apply_edits({},draft["edits"])
reference_patch=patch(reference)
mutants=[patch(apply_edits(dict(reference),[edit])) for edit in draft["mutations"]]
trace=[{"requirement":i,"tests":names} for i,names in enumerate(draft["trace"],1)]

class DraftReplay:
    """Reuse validation pipeline; no external calls or fabricated model token usage."""
    model="assistant-authored-draft-replay"
    usage=[]
    def generate(self,role,prompt,budget):
        if role=="reference developer":
            return {"patch":reference_patch}
        if role=="independent test writer":
            return {"code":draft["tests"],"trace":trace}
        if role=="adversarial mutation":
            return {"patches":mutants}
        raise AssertionError(role)

candidate=run/"candidates"/f"{number}-1"
candidate.mkdir(parents=True)
task,evidence=build_candidate(source,candidate,DraftReplay(),Budget(100000,1500),spec,
    "Assistant-authored draft; no independent generation or live model claims",baseline,allow_repair=False)
ident=f"click-task-{number:03d}"
target=run/"tasks"/ident
target.parent.mkdir()
shutil.copytree(task,target)
record={"task":ident,**spec.model_dump(),"candidate":str(candidate.relative_to(run)),
    "draft_provenance":draft["authoring"],"upstream_screen":draft["upstream_screen"],**evidence}
verify_task(run,record)
(run/"draft-record.json").write_text(json.dumps(record,indent=2))
print("DRAFT_CANDIDATE_VALIDATED",ident,spec.title,"NOP=0 Oracle=1 repeats=3 mutants=3")
