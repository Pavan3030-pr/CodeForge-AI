"""Infrastructure fixture only: never a competition output."""
import difflib
import json
from pathlib import Path
from codeforge.competition.baseline import prepare_clone, run_baseline
from codeforge.competition.packaging import write_task
from codeforge.competition.harbor import run_trial, accepted

out=Path("competition-smoke")
out.mkdir()
source=prepare_clone(out/"click")
baseline=run_baseline(source,out/"baseline")
name="src/click/utils.py"
original=(source/name).read_text()
changed=original+"\n\ndef _codeforge_smoke(value):\n    return value * 2\n"
patch="diff --git a/"+name+" b/"+name+"\n"+"".join(difflib.unified_diff(original.splitlines(keepends=True),changed.splitlines(keepends=True),fromfile="a/"+name,tofile="b/"+name))
tests="""import click.utils

def test_positive():
    assert hasattr(click.utils, "_codeforge_smoke") and click.utils._codeforge_smoke(2)==4

def test_zero():
    assert hasattr(click.utils, "_codeforge_smoke") and click.utils._codeforge_smoke(0)==0
"""
task=out/"fixture-task"
write_task(source,task,{"title":"Infrastructure smoke fixture only","family":"Business rules","difficulty":"easy","requirements":["Add the internal smoke-test function.","Return twice the input value."]},patch,tests,baseline)
nop=run_trial(task,"nop",out/"nop")
oracle=run_trial(task,"oracle",out/"oracle")
assert accepted(nop,oracle), (nop,oracle)
(out/"smoke-result.json").write_text(json.dumps({"fixture_only":True,"nop":nop,"oracle":oracle},indent=2))
print("HARBOR_SMOKE_VALIDATED",nop["reward"],oracle["reward"])
