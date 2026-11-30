"""Five distinct, deterministic integration fixtures; never competition submissions.

Each shard independently executes seven actual Harbor validation trials.
"""
import difflib
import json
import shutil
import sys
from pathlib import Path
from codeforge.budget import Budget
from codeforge.contracts import Spec
from codeforge.competition.baseline import prepare_clone, run_baseline, COMMIT, REPOSITORY
from codeforge.competition.factory import FAMILIES, build_candidate
from codeforge.competition.artifacts import verify_task

# Each variant must preserve original behavior and fail at least one fixture test.
CASES=[
    ("Double signed amounts",["Double positive integer amounts.","Preserve negative signs and zero."],
        "value * 2",["value * 3","value * 2 if value else 1","abs(value) * 2"],[(2,4),(0,0),(-2,-4)]),
    ("Clamp state transitions",["Cap values above ten.","Floor negative values at zero."],
        "min(10, max(0, value))",["min(9, max(0, value))","min(10, value)","max(0, value)"],[(20,10),(-2,0),(5,5)]),
    ("Detect integral parity",["Identify even integers.","Reject odd integers including negative odd values."],
        "value % 2 == 0",["value % 2 != 0","value >= 0","False"],[(2,True),(3,False),(-3,False)]),
    ("Normalize text separators",["Replace underscores with spaces.","Trim surrounding whitespace."],
        'value.replace("_", " ").strip()',['value.strip()','value.replace("_", " ")','value.replace("_", "-").strip()'],[("a_b","a b"),(" a ","a"),(" x_y ","x y")]),
    ("Format prompt labels",["Uppercase label characters.","Surround labels with square brackets."],
        '"[" + value.upper() + "]"',['"[" + value + "]"','value.upper()','"(" + value.upper() + ")"'],[("yes","[YES]"),("No","[NO]"),("","[]")]),
]

number=int(sys.argv[1])
title,requirements,expression,variants,examples=CASES[number-1]
family=list(FAMILIES)[number-1]
out=Path("five-fixture")
out.mkdir()
source=prepare_clone(out/"click")
run=out/"run"
baseline=run_baseline(source,run)
file=FAMILIES[family]
original=(source/file).read_text()
module=file.removeprefix("src/").removesuffix(".py").replace("/",".")
function="_codeforge_integration_"+str(number)
def patch_for(expr):
    changed=original+"\n\ndef "+function+"(value):\n    return "+expr+"\n"
    return "diff --git a/"+file+" b/"+file+"\n"+"".join(difflib.unified_diff(original.splitlines(keepends=True),changed.splitlines(keepends=True),fromfile="a/"+file,tofile="b/"+file))
code="import "+module+" as target\n\n"
for n,(value,expected) in enumerate(examples,1):
    code+=f"def test_case_{n}():\n    assert hasattr(target, {function!r}) and target.{function}({value!r}) == {expected!r}\n\n"
spec=Spec(title=title,family=family,difficulty="easy",requirements=requirements)
class Fixture:
    model="deterministic-fixture-only"
    def generate(self,role,prompt,budget):
        budget.charge(100)
        if role=="reference developer":
            return {"patch":patch_for(expression)}
        if role=="independent test writer":
            return {"code":code,"trace":[{"requirement":1,"tests":["test_case_1"]},{"requirement":2,"tests":["test_case_2","test_case_3"]}]}
        if role=="adversarial mutation":
            return {"patches":[patch_for(x) for x in variants]}
        raise AssertionError(role)
candidate=run/"candidates"/f"{number}-1"
candidate.mkdir(parents=True)
task,evidence=build_candidate(source,candidate,Fixture(),Budget(100000,1200),spec,"Deterministic CI fixture only",baseline)
ident=f"click-task-{number:03d}"
target=run/"tasks"/ident
target.parent.mkdir()
shutil.copytree(task,target)
record={"task":ident,**spec.model_dump(),"candidate":str(candidate.relative_to(run)),**evidence}
verify_task(run,record)
(run/"fixture-record.json").write_text(json.dumps(record,indent=2))
print(f"FIVE_FIXTURE_SHARD_VALIDATED {ident} NOP=0 Oracle=1 repeats=3 mutants=3")
