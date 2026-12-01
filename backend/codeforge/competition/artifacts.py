"""Read persistent competition evidence and gate archives on observed Harbor trials."""
import difflib
import io
import json
import re
import zipfile
import tomllib
import hashlib
from pathlib import Path
from .baseline import COMMIT, REPOSITORY, HARBOR_VERSION, LICENSE, DOCKERFILE, read_marker
from .integrity import check_raw_trial, inventory
from .packaging import RUNNER, VERIFIER
from .traceability import validate_trace, attach_observations
from .evaluation import package_hashes
from .harbor import accepted
from .quality import mutation_gate, mutation_killed, patch_fingerprint, requirement_overlap

class ArtifactError(ValueError):
    pass

def read_json(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32*1024*1024:
        raise ArtifactError("Missing or oversized evidence")
    return json.loads(path.read_text())

def safe_child(root, relative):
    if root.is_symlink() or not isinstance(relative,str) or not relative or "\\" in relative:
        raise ArtifactError("Invalid artifact path")
    p=Path(relative)
    if p.is_absolute() or ".." in p.parts:
        raise ArtifactError("Invalid artifact path")
    child=root/p
    parent=root
    for part in p.parts:
        parent=parent/part
        if parent.is_symlink():
            raise ArtifactError("Artifact symlink forbidden")
    if not child.resolve().is_relative_to(root.resolve()):
        raise ArtifactError("Artifact path escaped run")
    return child

def load_manifest(run):
    m=read_json(run/"manifest.json")
    if m.get("base_commit")!=COMMIT or m.get("repository")!=REPOSITORY:
        raise ArtifactError("Wrong competition baseline")
    if not isinstance(m.get("accepted"),list) or len(m["accepted"])>5:
        raise ArtifactError("Invalid task inventory")
    names=[r["task"] for r in m["accepted"]]
    if len(set(names))!=len(names) or any(not re.fullmatch(r"click-task-\d{3}",n) for n in names):
        raise ArtifactError("Invalid task identifiers")
    return m

def check_trial(folder, record, expected_agent, task):
    if record.get("agent")!=expected_agent:
        raise ArtifactError("Unexpected trial agent")
    path=safe_child(folder,record["trial"])
    if path.name!="result.json":
        raise ArtifactError("Invalid trial record")
    # Verify every evidence path before reading; forbid links and oversized logs.
    for name in ("result.json","verifier/test-stdout.txt","verifier/codeforge-evidence.json","verifier/reward.txt"):
        item=safe_child(path.parent,name)
        if not item.is_file() or item.stat().st_size>16*1024*1024:
            raise ArtifactError("Missing or oversized trial evidence")
    observed,digests=check_raw_trial(path,expected_agent,task)
    if digests!=record["evidence_sha256"] or read_json(path)["id"]!=record["trial_id"]:
        raise ArtifactError("Recorded trial digest or identity mismatch")
    if any(observed[k]!=record[k] for k in ("reward","feature","regression")):
        raise ArtifactError("Trial evidence mismatch")
    return record

PACKAGE_FILES={"instruction.md","task.toml","environment/Dockerfile","solution/reference.patch",
    "solution/solve.sh","tests/test.sh","tests/test_feature.py","tests/run_pytest.py",
    "tests/verify.py","tests/fail_to_pass.json","tests/pass_to_pass.json","tests/baseline_skipped.json"}

def verify_baseline(run):
    """Recheck the stored native pytest baseline, independently of candidate manifests."""
    baseline=read_json(safe_child(run,"baseline.json"))
    if baseline.get("commit")!=COMMIT or baseline.get("repository")!=REPOSITORY:
        raise ArtifactError("Baseline provenance mismatch")
    log=safe_child(run,"baseline-tests.log")
    if not log.is_file() or log.stat().st_size>16*1024*1024:
        raise ArtifactError("Missing native baseline log")
    observed=read_marker(log.read_text())
    if any(baseline.get(k)!=v for k,v in observed.items()):
        raise ArtifactError("Baseline log differs from stored inventory")
    passed,skipped,ids=(set(observed[k]) for k in ("passed","skipped","ids"))
    if (observed["exit"]!=0 or observed["failed"] or observed["invalid"] or observed["nonassertion"]
        or not passed or passed & skipped or passed|skipped!=ids
        or any(len(observed[k])!=len(set(observed[k])) for k in ("ids","passed","skipped"))):
        raise ArtifactError("Native baseline did not pass")
    return passed,skipped

def verify_package_contract(task,record,baseline):
    if set(record["sha256"])!=PACKAGE_FILES:
        raise ArtifactError("Unexpected Harbor package files")
    metadata=tomllib.loads((task/"task.toml").read_text())
    expected={"repository":REPOSITORY,"base_commit":COMMIT,"license":LICENSE,
              "difficulty":record["difficulty"],"family":record["family"]}
    if metadata.get("schema_version")!="1.4" or any(metadata.get("metadata",{}).get(k)!=v for k,v in expected.items()):
        raise ArtifactError("Task metadata differs from accepted specification")
    if metadata.get("environment",{}).get("network_mode")!="no-network":
        raise ArtifactError("Task network isolation policy changed")
    # Exact metadata allowlist: no host environment interpolation, external images,
    # MCP tools, extra resources, or unreviewed network/storage settings.
    trusted={"schema_version":"1.4","metadata":{**expected,"category":"software-engineering"},
        "agent":{"timeout_sec":300.0},"verifier":{"timeout_sec":420.0},
        "environment":{"build_timeout_sec":600.0,"cpus":2,"memory_mb":2048,
                       "storage_mb":10240,"network_mode":"no-network"}}
    if metadata!=trusted:
        raise ArtifactError("Unexpected task configuration or execution resources")
    instruction="# "+record["title"]+"\n\nImplement the following new Click behavior in /app. Preserve the existing test suite.\n\n"+"\n".join("- "+x for x in record["requirements"])+"\n"
    if (task/"instruction.md").read_text()!=instruction:
        raise ArtifactError("Task instructions differ from accepted requirements")
    fixed={"environment/Dockerfile":DOCKERFILE,"tests/run_pytest.py":RUNNER,"tests/verify.py":VERIFIER,
           "solution/solve.sh":"#!/bin/bash\nset -eu\ncd /app\ngit apply --check /solution/reference.patch\ngit apply /solution/reference.patch\n",
           "tests/test.sh":"#!/bin/bash\nset -eu\ncd /app\npython /tests/verify.py\n"}
    if any((task/k).read_text()!=v for k,v in fixed.items()):
        raise ArtifactError("Trusted environment or verifier script changed")
    inv=inventory(task)
    if (inv["regression"],inv["skipped"])!=baseline:
        raise ArtifactError("Task regression inventory differs from native baseline")

def verify_task(run, record):
    task=safe_child(run,"tasks/"+record["task"])
    if package_hashes(task)!=record["sha256"]:
        raise ArtifactError("Task package hash mismatch")
    verify_package_contract(task,record,verify_baseline(run))
    candidate=record["candidate"]
    if not re.fullmatch(r"candidates/\d+-\d+",candidate):
        raise ArtifactError("Invalid candidate provenance")
    validation=record["validation_dir"]
    if validation not in {"validation-0","validation-1"}:
        raise ArtifactError("Invalid validation provenance")
    folder=safe_child(run,candidate+"/"+validation)
    # Bind the final package to the exact candidate package used during validation.
    if package_hashes(safe_child(folder,"task"))!=record["sha256"]:
        raise ArtifactError("Validated candidate differs from exported package")
    validated=safe_child(folder,"task")
    nop=check_trial(folder/"nop",record["nop"],"nop",validated)
    oracle=check_trial(folder/"oracle",record["oracle"],"oracle",validated)
    repeats=record["oracle_repeats"]
    if len(repeats)!=2 or not accepted(nop,oracle):
        raise ArtifactError("NOP/Oracle or repeatability gate failed")
    for i,repeat in enumerate(repeats,2):
        if not accepted(nop,check_trial(folder/f"oracle-repeat-{i}",repeat,"oracle",validated)):
            raise ArtifactError("Repeatability gate failed")
    mutations=record["mutations"]
    if len(mutations)!=3 or not mutation_gate(mutations):
        raise ArtifactError("Mutation gate failed")
    reference_patch=(task/"solution/reference.patch").read_text()
    seen={patch_fingerprint(reference_patch)}
    original_hashes=record["sha256"]
    for i,m in enumerate(mutations,1):
        mutant=safe_child(folder,f"mutant-{i}")
        variant_hashes=package_hashes(mutant)
        expected={k:v for k,v in original_hashes.items() if k!="solution/reference.patch"}
        if {k:v for k,v in variant_hashes.items() if k!="solution/reference.patch"}!=expected:
            raise ArtifactError("Mutant modified tests or environment")
        if (mutant/"solution/reference.patch").read_text()!=m["patch"]:
            raise ArtifactError("Mutation patch mismatch")
        fp=patch_fingerprint(m["patch"])
        if fp!=m["fingerprint"] or fp in seen:
            raise ArtifactError("Duplicate or invalid mutant")
        seen.add(fp)
        if not mutation_killed(check_trial(folder/f"mutation-trial-{i}",m["trial"],"oracle",mutant),oracle):
            raise ArtifactError("Mutation did not preserve regression and fail feature tests")
    all_trials=[nop,oracle,*repeats,*[m["trial"] for m in mutations]]
    if len({t["trial_id"] for t in all_trials})!=7:
        raise ArtifactError("Duplicate trial identity")
    trace=record["traceability"]
    mapping=[{"requirement":row["requirement"],"tests":[t.removeprefix("test_feature.py::") for t in row["tests"]]} for row in trace]
    reconstructed=validate_trace((task/"tests/test_feature.py").read_text(),record["requirements"],mapping)
    if attach_observations(reconstructed,nop,oracle)!=trace or not all(r["nop_failed"] and r["oracle_passed"] for r in trace):
        raise ArtifactError("Traceability gate failed")
    return task

def trial_ids(record):
    return {t["trial_id"] for t in [record["nop"],record["oracle"],*record["oracle_repeats"],*[m["trial"] for m in record["mutations"]]]}

def report(run):
    m=load_manifest(run)
    results=[]
    used_trials=set()
    for record in m["accepted"]:
        try:
            verify_task(run,record)
            ids=trial_ids(record)
            if ids & used_trials:
                raise ArtifactError("Trial identity reused across packages")
            used_trials.update(ids)
            results.append({"taskId":record["task"],"family":record["family"],"verified":True,"issues":[]})
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            results.append({"taskId":record["task"],"family":record.get("family"),"verified":False,
                            "issues":[str(exc)[:200]]})
    families={r["family"] for r in results if r["verified"]}
    verified=sum(r["verified"] for r in results)
    from .factory import FAMILIES
    distinct=all(requirement_overlap(x["requirements"],y["requirements"])<.8
                 for i,x in enumerate(m["accepted"]) for y in m["accepted"][i+1:])
    ready=verified==5 and families==set(FAMILIES) and distinct and m.get("matrix_and_mutation_ready") is True
    return {"repository":REPOSITORY,"commit":COMMIT,"harborVersion":HARBOR_VERSION,
            "accepted":len(results),"verified":verified,"required":5,"tasks":results,
            "fivePackageGate":ready,"distinctRequirementScreen":distinct,"fixtureOnly":m.get("fixture_only",False),"submissionReady":False,
            "remainingReview":m.get("remaining_release_checks",["Independent final submission audit"]),
            "attempts":m.get("attempts",[]),"providerUsage":m.get("provider_usage",[])}

def passport(run,task_id):
    m=load_manifest(run)
    rec=next((r for r in m["accepted"] if r["task"]==task_id),None)
    if rec is None:
        raise KeyError("Task not found")
    verify_task(run,rec)
    return {"repository":REPOSITORY,"commit":COMMIT,"harborVersion":HARBOR_VERSION,"model":m.get("model"),
            "upstreamCommit":m.get("upstream_commit"),"packageVerified":True,"fixtureOnly":m.get("fixture_only",False),**rec}

def evidence(run,run_id):
    m=load_manifest(run)
    manifest_hash=hashlib.sha256(safe_child(run,"manifest.json").read_bytes()).hexdigest()
    verified_hashes={}
    tasks=[]
    for rec in m["accepted"]:
        task_id=rec["task"]
        task=safe_child(run,"tasks/"+task_id)
        try:
            verify_task(run,rec)
            verified_hashes[task_id]=rec["sha256"]
            verified=True
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            verified=False
        patch=(task/"solution/reference.patch").read_text() if verified else ""
        tests=(task/"tests/test_feature.py").read_text() if verified else ""
        test_patch="".join(difflib.unified_diff([],tests.splitlines(keepends=True),fromfile="/dev/null",tofile="b/tests/test_feature.py"))
        checks=[{"name":name,"outcome":"pass" if verified else "error","detail":detail if verified else "Stored evidence failed integrity verification"}
                for name,detail in (("baseline_feature","Harbor NOP 0.0; feature tests fail"),
                ("reference_feature","Harbor Oracle 1.0"),("regression","Existing test inventory preserved"),
                ("repeatability","Three Oracle executions"),("mutation_detection","Three distinct variants detected"))]
        tasks.append({"id":task_id,"title":rec["title"],"family":rec["family"],"difficulty":rec["difficulty"],
                      "requirements":rec["requirements"],"referencePatch":patch,"testPatch":test_patch,
                      "checks":checks,"mutantsKilled":sum(x["killed"] is True for x in rec["mutations"]) if verified else 0,
                      "mutantsTotal":len(rec["mutations"]),"repeatsPassed":3 if verified else 0,"repeatsTotal":3,
                      "status":"accepted" if verified else "rejected"})
    return {"schemaVersion":1,"runId":run_id,"repository":REPOSITORY,"commit":COMMIT,"tasks":tasks,
            "benchmarks":[],"provenance":{"adapter":"click-harbor-0.25.0","model":m.get("model"),
            "accepted":len(tasks),"attempts":len(m.get("attempts",[])),"tokensReported":m.get("tokens_reported",0),
            "fixtureOnly":m.get("fixture_only",False),"submissionReady":False,
            "manifestSha256":manifest_hash,"packageHashes":verified_hashes}}

def archive(run,task_id=None):
    m=load_manifest(run)
    records=m["accepted"]
    if task_id is not None:
        records=[r for r in records if r["task"]==task_id]
        if not records:
            raise KeyError("Task not found")
    elif not report(run)["fivePackageGate"]:
        raise ArtifactError("Five verified and distinct packages required")
    buffer=io.BytesIO()
    total=0
    with zipfile.ZipFile(buffer,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for record in records:
            task=verify_task(run,record)
            for name in sorted(record["sha256"]):
                path=safe_child(task,name)
                total+=path.stat().st_size
                if total>32*1024*1024:
                    raise ArtifactError("Package archive exceeds 32 MiB")
                data=path.read_bytes()
                if hashlib.sha256(data).hexdigest()!=record["sha256"][name]:
                    raise ArtifactError("Package changed during archive creation")
                entry=zipfile.ZipInfo(record["task"]+"/"+name,date_time=(1980,1,1,0,0,0))
                entry.compress_type=zipfile.ZIP_DEFLATED
                entry.create_system=3
                entry.external_attr=(0o100755 if name.endswith(".sh") else 0o100644)<<16
                z.writestr(entry,data)
        # Package contents only plus evidence manifest; no upstream clones or secrets.
        if task_id is None:
            entry=zipfile.ZipInfo("verification-report.json",date_time=(1980,1,1,0,0,0))
            entry.compress_type=zipfile.ZIP_DEFLATED
            entry.create_system=3
            entry.external_attr=0o100644<<16
            z.writestr(entry,json.dumps(report(run),indent=2,sort_keys=True))
    return buffer.getvalue()
