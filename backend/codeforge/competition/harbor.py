"""Invoke the actual Harbor CLI and fail closed on absent or ambiguous evidence."""
from importlib.metadata import version
import json
import re
from .process import cancellation_scope
from pathlib import Path
from .baseline import HARBOR_VERSION, command
from .integrity import check_raw_trial, evidence_bytes

# Host-owned overlay, not derived from generated code or task metadata.
# Harbor 0.25 supports --extra-docker-compose; main uses a separate no-network
# namespace even when Harbor starts its own network-policy sidecar.
ISOLATION_OVERLAY = """services:
  main:
    network_mode: none
    privileged: false
    cap_drop:
      - ALL
    security_opt:
      - no-new-privileges:true
    pids_limit: 256
    logging:
      driver: local
      options:
        max-size: "4m"
        max-file: "2"
"""

def cleanup_trial(out, task_name):
    """Harbor 0.25.0 uses <trial_name>__env as its Compose project.
    Only exact trial directories created inside this invocation are eligible.
    """
    pattern=re.compile(re.escape(task_name[:32].rstrip("_-"))+r"__[A-Za-z0-9]{7}")
    projects=set()
    for path in out.rglob("*"):
        if path.is_dir() and not path.is_symlink() and pattern.fullmatch(path.name):
            projects.add(path.name.lower()+"__env")
    with cancellation_scope(None):
        for project in sorted(projects):
            label="label=com.docker.compose.project="+project
            for kind,listing,remove in (
                ("containers",["docker","ps","-aq","--filter",label],["docker","rm","-f"]),
                ("networks",["docker","network","ls","-q","--filter",label],["docker","network","rm"]),
                ("volumes",["docker","volume","ls","-q","--filter",label],["docker","volume","rm","-f"])):
                result=command(listing,timeout=15)
                if result.returncode:
                    raise RuntimeError("Unable to inspect scoped Harbor "+kind)
                ids=result.stdout.splitlines()
                if ids:
                    removed=command(remove+ids,timeout=30)
                    if removed.returncode:
                        raise RuntimeError("Unable to remove scoped Harbor "+kind)

def run_trial(task:Path, agent:str, out:Path, timeout=1000):
    if version("harbor") != HARBOR_VERSION:
        raise RuntimeError("Install harbor==" + HARBOR_VERSION)
    if agent not in {"nop","oracle"}:
        raise ValueError("Unsupported validation agent")
    out.mkdir(parents=True,exist_ok=False)
    isolation=out/"codeforge-isolation.yaml"
    isolation.write_text(ISOLATION_OVERLAY)
    try:
        result = command(["harbor","run","-p",str(task.resolve()),"-a",agent,"-k","1",
                          "-o",str(out.resolve()),"--extra-docker-compose",str(isolation.resolve()),"--no-delete","-y"],timeout=timeout,log=out/"cli.log")
    finally:
        cleanup_trial(out,task.name)
    if result.returncode:
        raise RuntimeError("Harbor invocation failed; inspect cli.log")
    candidates=[]
    for path in out.rglob("result.json"):
        data=json.loads(evidence_bytes(path))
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
