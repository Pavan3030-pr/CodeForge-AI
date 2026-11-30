"""Invoke the actual Harbor CLI and fail closed on absent or ambiguous evidence."""
from importlib.metadata import version
import json
from pathlib import Path
from .baseline import HARBOR_VERSION, command, read_marker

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
    if data.get("exception_info") or not isinstance(data.get("verifier_result"),dict):
        raise RuntimeError("Harbor trial failed or returned null reward")
    rewards=data["verifier_result"].get("rewards")
    reward=rewards.get("reward") if isinstance(rewards,dict) else None
    if type(reward) not in (int,float) or not 0<=reward<=1:
        raise RuntimeError("Invalid reward")
    verifier=path.parent/"verifier"
    evidence=read_marker((verifier/"test-stdout.txt").read_text(), "CODEFORGE_HARBOR ")
    if evidence["reward"] != reward:
        raise RuntimeError("Harbor reward disagrees with verifier evidence")
    return {"agent":agent,"reward":reward,"regression":evidence["regression"],"feature":evidence["feature"],
            "trial":str(path.relative_to(out))}

def accepted(nop,oracle):
    return (nop["reward"]==0 and oracle["reward"]==1
            and not nop["regression"]["failed"] and not oracle["regression"]["failed"]
            and bool(nop["feature"]["failed"]) and not nop["feature"]["passed"]
            and not oracle["feature"]["failed"]
            and set(nop["feature"]["ids"])==set(oracle["feature"]["ids"]))
