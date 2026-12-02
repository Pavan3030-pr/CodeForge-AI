"""Pure validation of observed pytest/Harbor records against package inventories."""
import json
import math
import hashlib
import os
import stat
from pathlib import Path

MAX_EVIDENCE_BYTES=16*1024*1024

def evidence_bytes(path):
    """Read bounded regular files only; reject links, devices and blocking pipes."""
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Linked evidence path")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
            raise ValueError("Evidence must be a private regular file")
        if info.st_size>MAX_EVIDENCE_BYTES:
            raise ValueError("Evidence exceeds size limit")
        data=stream.read(MAX_EVIDENCE_BYTES+1)
        if len(data)>MAX_EVIDENCE_BYTES:
            raise ValueError("Evidence exceeds size limit")
        return data

def strings(values):
    if not isinstance(values,list) or not all(isinstance(x,str) and x for x in values) or len(set(values))!=len(values):
        raise ValueError("Invalid or duplicate test identifiers")
    return set(values)

def inventory(task):
    def read(name):
        return strings(json.loads(evidence_bytes(task/"tests"/name)))
    expected={"feature":read("fail_to_pass.json"),"regression":read("pass_to_pass.json"),
              "skipped":read("baseline_skipped.json")}
    if not expected["regression"] or len(expected["feature"])<2 or expected["regression"] & expected["skipped"]:
        raise ValueError("Invalid package test inventory")
    return expected

def validate_observation(observed, expected):
    if not isinstance(observed,dict):
        raise ValueError("Missing verifier evidence")
    for key in ("feature","regression"):
        rec=observed[key]
        ids,passed,failed,skipped,invalid,nonassertion=(strings(rec[n]) for n in
            ("ids","passed","failed","skipped","invalid","nonassertion"))
        expected_skipped=expected["skipped"] if key=="regression" else set()
        if (ids!=expected[key]|expected_skipped or skipped!=expected_skipped
            or passed & failed or (passed|failed)!=expected[key] or invalid
            or not nonassertion<=failed or (key=="feature" and nonassertion)
            or type(rec["exit"]) is not int or rec["exit"]!=int(bool(failed))):
            raise ValueError("Inconsistent or incomplete test outcome inventory")
    reward=observed["reward"]
    computed=0.0 if observed["regression"]["failed"] else len(observed["feature"]["passed"])/len(expected["feature"])
    if type(reward) not in (int,float) or not math.isfinite(reward) or not math.isclose(reward,computed,rel_tol=0,abs_tol=1e-12):
        raise ValueError("Reward differs from independently recomputed test outcome")
    return computed

def file_digest(path):
    return hashlib.sha256(evidence_bytes(path)).hexdigest()

def trial_digest(path):
    """Bind host-side evidence files; not a cryptographic attestation of hostile code."""
    paths={"result":path,"stdout":path.parent/"verifier/test-stdout.txt",
           "reward":path.parent/"verifier/reward.txt","verifier":path.parent/"verifier/codeforge-evidence.json"}
    return {key:file_digest(p) for key,p in paths.items()}

def check_raw_trial(path,agent,task):
    raw=json.loads(evidence_bytes(path))
    if (raw.get("exception_info") or not raw.get("finished_at") or
        raw.get("agent_info",{}).get("name")!=agent or raw.get("config",{}).get("agent",{}).get("name")!=agent):
        raise ValueError("Harbor trial did not finish with expected agent")
    if raw.get("task_name")!=task.name:
        raise ValueError("Unexpected Harbor task identity")
    from .baseline import read_marker
    verifier=path.parent/"verifier"
    observed=read_marker(evidence_bytes(verifier/"test-stdout.txt").decode("utf-8"),"CODEFORGE_HARBOR ")
    if observed!=json.loads(evidence_bytes(verifier/"codeforge-evidence.json")):
        raise ValueError("Verifier JSON disagrees with stdout")
    reward=validate_observation(observed,inventory(task))
    if raw["verifier_result"]["rewards"]["reward"]!=reward or float(evidence_bytes(verifier/"reward.txt"))!=reward:
        raise ValueError("Harbor reward disagrees with verifier")
    return observed,trial_digest(path)
