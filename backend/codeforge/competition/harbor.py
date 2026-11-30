"""Invoke the actual Harbor CLI and fail closed on absent or ambiguous evidence."""
from importlib.metadata import version
import json
from pathlib import Path
from .baseline import HARBOR_VERSION, command
from .integrity import check_raw_trial

def run_trial(task:Path, agent:str, out:Path, timeout=1000):
    if version("harbor") != HARBOR_VERSION:
        raise RuntimeError("Install harbor==" + HARBOR_VERSION)
    if agent not in {"nop","oracle"}:
        raise ValueError("Unsupported validation agent")
    out.mkdir(parents=True,exist_ok=False)
    result = command(["harbor","run","-p",str(task.resolve()),"-a",agent,"-k","1",
                      "-o",str(out.resolve()),"--no-delete","-y"],timeout=timeout,log=out/"cli.log")
    if result.returncode:
        raise RuntimeError("Harbor invocation failed; inspect cli.log")
    candidates=[]
    for path in out.rglob("result.json"):
        data=json.loads(path.read_text())
        if "verifier_result" in data and "trial_name" in data:
            candidates.append((path,data))
    if len(candidates)!=1:
        raise RuntimeError("Expected exactly one Harbor trial result")
    path,data=candidates[0]
    evidence,digests=check_raw_trial(path,agent,task)
    return {"agent":agent,"reward":evidence["reward"],"regression":evidence["regression"],
            "feature":evidence["feature"],"trial":str(path.relative_to(out)),"evidence_sha256":digests,
            "trial_id":data["id"]}

def accepted(nop,oracle):
    return (nop["reward"]==0 and oracle["reward"]==1
            and not nop["regression"]["failed"] and not oracle["regression"]["failed"]
            and bool(nop["feature"]["failed"]) and not nop["feature"]["passed"]
            and not oracle["feature"]["failed"]
            and set(nop["feature"]["ids"])==set(oracle["feature"]["ids"]))
