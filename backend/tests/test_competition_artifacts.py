"""Negative artifact contracts: malformed inputs must never qualify as evidence."""
import json
import zipfile
import io
import pytest
from codeforge.competition import artifacts as a
from codeforge.competition.baseline import COMMIT, REPOSITORY
from codeforge.competition.factory import FAMILIES
from codeforge.competition.evaluation import package_hashes

def manifest(root,accepted):
    (root/"manifest.json").write_text(json.dumps({"repository":REPOSITORY,"base_commit":COMMIT,
        "accepted":accepted,"matrix_and_mutation_ready":True}))

@pytest.mark.parametrize("path",["","../secret","/etc/passwd","a\\b",None])
def test_artifact_path_escape(tmp_path,path):
    with pytest.raises(a.ArtifactError):
        a.safe_child(tmp_path,path)

def test_artifact_symlink(tmp_path):
    outside=tmp_path/"outside"
    outside.mkdir()
    (tmp_path/"link").symlink_to(outside)
    with pytest.raises(a.ArtifactError):
        a.safe_child(tmp_path,"link/file")

def test_json_missing_or_large(tmp_path):
    with pytest.raises(a.ArtifactError):
        a.read_json(tmp_path/"missing")
    large=tmp_path/"large"
    with large.open("wb") as stream:
        stream.truncate(33*1024*1024)
    with pytest.raises(a.ArtifactError):
        a.read_json(large)

@pytest.mark.parametrize("accepted",["bad",[{"task":"../bad"}],[{"task":"click-task-001"}]*2,[{}]*6])
def test_manifest_rejects_inventory(tmp_path,accepted):
    manifest(tmp_path,accepted)
    with pytest.raises(a.ArtifactError):
        a.load_manifest(tmp_path)

def test_manifest_wrong_source(tmp_path):
    (tmp_path/"manifest.json").write_text(json.dumps({"repository":"wrong","base_commit":COMMIT,"accepted":[]}))
    with pytest.raises(a.ArtifactError):
        a.load_manifest(tmp_path)

def test_archive_complete_bundle_layout(tmp_path,monkeypatch):
    # Archive contract only; underlying task verification is covered by real Harbor CI.
    rows=[]
    behaviors=["Convert octal numbers","Track nested command state","Validate option conflicts","Normalize whitespace","Format terminal prompts"]
    for i,family in enumerate(FAMILIES,1):
        ident=f"click-task-{i:03d}"
        task=tmp_path/"tasks"/ident
        task.mkdir(parents=True)
        (task/"instruction.md").write_text(ident)
        rows.append({"task":ident,"family":family,"requirements":[behaviors[i-1]],
            "sha256":package_hashes(task),"nop":{"trial_id":f"{i}-nop"},
            "oracle":{"trial_id":f"{i}-oracle"},"oracle_repeats":[{"trial_id":f"{i}-r{j}"} for j in (2,3)],
            "mutations":[{"trial":{"trial_id":f"{i}-m{j}"}} for j in (1,2,3)]})
    manifest(tmp_path,rows)
    monkeypatch.setattr(a,"verify_task",lambda root,record:root/"tasks"/record["task"])
    assert a.report(tmp_path)["fivePackageGate"]
    assert a.archive(tmp_path)==a.archive(tmp_path)
    with zipfile.ZipFile(io.BytesIO(a.archive(tmp_path))) as z:
        assert len(z.namelist())==6
        assert json.loads(z.read("verification-report.json"))["verified"]==5
        for r in rows:
            assert z.read(r["task"]+"/instruction.md").decode()==r["task"]
    with pytest.raises(KeyError):
        a.archive(tmp_path,"click-task-999")
    with pytest.raises(KeyError):
        a.passport(tmp_path,"click-task-999")
    rows[1]["nop"]["trial_id"]=rows[0]["nop"]["trial_id"]
    manifest(tmp_path,rows)
    assert a.report(tmp_path)["verified"]==4
    assert not a.report(tmp_path)["fivePackageGate"]
    rows[1]["nop"]["trial_id"]="2-nop"
    manifest(tmp_path,rows)
    (tmp_path/"tasks/click-task-001/instruction.md").write_text("modified")
    with pytest.raises(a.ArtifactError,match="changed during archive"):
        a.archive(tmp_path)

def test_archive_size_limit(tmp_path,monkeypatch):
    task=tmp_path/"tasks/click-task-001"
    task.mkdir(parents=True)
    large=task/"large"
    with large.open("wb") as stream:
        stream.truncate(33*1024*1024)
    manifest(tmp_path,[{"task":"click-task-001","sha256":{"large":"unused"}}])
    monkeypatch.setattr(a,"verify_task",lambda *args:task)
    with pytest.raises(a.ArtifactError,match="32 MiB"):
        a.archive(tmp_path,"click-task-001")

def test_trial_rejects_bad_agent_and_missing_files(tmp_path):
    with pytest.raises(a.ArtifactError,match="Unexpected trial agent"):
        a.check_trial(tmp_path,{"agent":"nop"},"oracle",tmp_path)
    with pytest.raises(a.ArtifactError,match="Invalid trial record"):
        a.check_trial(tmp_path,{"agent":"nop","trial":"wrong.json"},"nop",tmp_path)
    with pytest.raises(a.ArtifactError,match="Missing or oversized"):
        a.check_trial(tmp_path,{"agent":"nop","trial":"result.json"},"nop",tmp_path)

@pytest.mark.parametrize("mutation",["source","log","failed","duplicate"])
def test_baseline_rejects_bad_inventory(tmp_path,mutation):
    rec={"ids":["old"],"passed":["old"],"failed":[],"skipped":[],"invalid":[],"nonassertion":[],"exit":0}
    if mutation=="failed":
        rec["failed"]=["old"]
    if mutation=="duplicate":
        rec["ids"]=["old","old"]
    (tmp_path/"baseline.json").write_text(json.dumps({"repository":"wrong" if mutation=="source" else REPOSITORY,"commit":COMMIT,**rec}))
    if mutation!="log":
        (tmp_path/"baseline-tests.log").write_text("CODEFORGE_PYTEST "+json.dumps(rec)+"\n")
    with pytest.raises(a.ArtifactError):
        a.verify_baseline(tmp_path)

@pytest.fixture
def verified_package(tmp_path,monkeypatch):
    """Serialized contract fixture, not an observed Harbor execution."""
    from codeforge.competition import packaging, integrity
    from codeforge.competition.quality import patch_fingerprint
    from codeforge.competition.traceability import validate_trace, attach_observations
    import shutil
    code="def test_a():\n    assert True\ndef test_b():\n    assert True\n"
    spec={"title":"Convert inputs","family":"Business rules","difficulty":"easy",
          "requirements":["Convert input","Preserve output"]}
    baseline={"ids":["old","skip"],"passed":["old"],"failed":[],"skipped":["skip"],
              "invalid":[],"nonassertion":[],"exit":0}
    (tmp_path/"baseline.json").write_text(json.dumps({"repository":REPOSITORY,"commit":COMMIT,**baseline}))
    (tmp_path/"baseline-tests.log").write_text("CODEFORGE_PYTEST "+json.dumps(baseline)+"\n")
    candidate=tmp_path/"candidates/1-1/validation-0"
    task=candidate/"task"
    monkeypatch.setattr(packaging,"validate_patch",lambda *args:None)
    patch="+reference"
    hashes=packaging.write_task(tmp_path,task,spec,patch,code,baseline)
    package=tmp_path/"tasks/click-task-001"
    shutil.copytree(task,package)
    ids=packaging.feature_ids(code)
    def trial(folder,agent,source,reward,ident):
        folder=folder/"job/trial"
        logs=folder/"verifier"
        logs.mkdir(parents=True)
        n=int(reward*len(ids))
        feature={"ids":ids,"passed":ids[:n],"failed":ids[n:],"skipped":[],"invalid":[],
                 "nonassertion":[],"exit":int(n!=len(ids))}
        observed={"reward":reward,"regression":baseline,"feature":feature}
        raw={"id":ident,"trial_name":ident,"task_name":source.name,"finished_at":"2026-01-01",
             "agent_info":{"name":agent},"config":{"agent":{"name":agent}},
             "verifier_result":{"rewards":{"reward":reward}}}
        path=folder/"result.json"
        path.write_text(json.dumps(raw))
        (logs/"test-stdout.txt").write_text("CODEFORGE_HARBOR "+json.dumps(observed)+"\n")
        (logs/"codeforge-evidence.json").write_text(json.dumps(observed))
        (logs/"reward.txt").write_text(str(reward))
        return {"agent":agent,**observed,"trial":"job/trial/result.json","trial_id":ident,
                "evidence_sha256":integrity.trial_digest(path)}
    nop=trial(candidate/"nop","nop",task,0,"nop-id")
    oracle=trial(candidate/"oracle","oracle",task,1,"oracle-id")
    repeats=[trial(candidate/f"oracle-repeat-{j}","oracle",task,1,f"repeat-{j}") for j in (2,3)]
    mutants=[]
    for j in range(1,4):
        variant=candidate/f"mutant-{j}"
        change=f"+mutant-{j}"
        packaging.write_task(tmp_path,variant,spec,change,code,baseline)
        mutants.append({"patch":change,"fingerprint":patch_fingerprint(change),"killed":True,
                        "trial":trial(candidate/f"mutation-trial-{j}","oracle",variant,.5,f"mutant-{j}")})
    trace=validate_trace(code,spec["requirements"],[{"requirement":1,"tests":["test_a"]},{"requirement":2,"tests":["test_b"]}])
    record={**spec,"task":package.name,"candidate":"candidates/1-1","validation_dir":"validation-0",
            "sha256":hashes,"nop":nop,"oracle":oracle,"oracle_repeats":repeats,"mutations":mutants,
            "traceability":attach_observations(trace,nop,oracle)}
    manifest(tmp_path,[record])
    return record,package,candidate

def test_verified_package_contract_roundtrip(tmp_path,verified_package):
    record,package,candidate=verified_package
    assert a.verify_task(tmp_path,record)==package
    passport=a.passport(tmp_path,record["task"])
    assert passport["packageVerified"]
    assert passport["traceability"]==record["traceability"]
    assert passport["nop"]["feature"]["failed"]==passport["oracle"]["feature"]["passed"]
    assert all(m["trial"]["feature"]["failed"] and m["trial"]["feature"]["passed"] for m in passport["mutations"])
    view=a.evidence(tmp_path,"run")
    assert view["tasks"][0]["status"]=="accepted"
    import hashlib
    assert view["provenance"]["manifestSha256"]==hashlib.sha256((tmp_path/"manifest.json").read_bytes()).hexdigest()
    assert view["provenance"]["packageHashes"]=={record["task"]:record["sha256"]}
    assert a.report(tmp_path)["verified"]==1
    assert a.archive(tmp_path,record["task"])
    assert not a.report(tmp_path)["fivePackageGate"]

@pytest.mark.parametrize("mode,reason",[
    ("files","Unexpected Harbor package files"),("metadata","Task metadata"),("network","network isolation"),
    ("instruction","Task instructions"),("script","Trusted environment"),("inventory","regression inventory")])
def test_package_contract_rejects_tampering(verified_package,mode,reason):
    record,package,_=verified_package
    if mode=="files":
        record["sha256"].pop("instruction.md")
    elif mode=="metadata":
        path=package/"task.toml"
        path.write_text(path.read_text().replace('schema_version = "1.4"','schema_version = "1.0"'))
    elif mode=="network":
        path=package/"task.toml"
        path.write_text(path.read_text().replace('no-network','public'))
    elif mode=="instruction":
        (package/"instruction.md").write_text("Altered")
    elif mode=="script":
        (package/"tests/verify.py").write_text("print('invalid')")
    else:
        (package/"tests/pass_to_pass.json").write_text('["other"]')
    with pytest.raises(a.ArtifactError,match=reason):
        a.verify_package_contract(package,record,({"old"},{"skip"}))

@pytest.mark.parametrize("mode,reason",[
    ("candidate","Invalid candidate"),("validation","Invalid validation"),("copy","Validated candidate differs"),
    ("repeats","repeatability gate"),("mutants","Mutation gate"),("mutant_tests","Mutant modified"),
    ("mutant_patch","Mutation patch mismatch"),("fingerprint","Duplicate or invalid mutant"),
    ("trace","Traceability gate"),("trial_digest","digest or identity"),("trial_reward","Trial evidence mismatch")])
def test_task_verification_rejects_inconsistent_evidence(tmp_path,verified_package,mode,reason):
    record,package,candidate=verified_package
    if mode=="candidate": record["candidate"]="../bad"
    elif mode=="validation": record["validation_dir"]="bad"
    elif mode=="copy": (candidate/"task/instruction.md").write_text("bad")
    elif mode=="repeats": record["oracle_repeats"]=[]
    elif mode=="mutants": record["mutations"]=[]
    elif mode=="mutant_tests": (candidate/"mutant-1/tests/test_feature.py").write_text("bad")
    elif mode=="mutant_patch": record["mutations"][0]["patch"]="+other"
    elif mode=="fingerprint": record["mutations"][0]["fingerprint"]="bad"
    elif mode=="trace": record["traceability"][0]["nop_failed"]=False
    elif mode=="trial_digest": record["nop"]["evidence_sha256"]["result"]="bad"
    elif mode=="trial_reward": record["oracle"]["reward"]=0
    with pytest.raises(a.ArtifactError,match=reason):
        a.verify_task(tmp_path,record)

def test_evidence_view_rejects_modified_package(tmp_path,verified_package):
    record,package,_=verified_package
    (package/"instruction.md").write_text("bad")
    evidence=a.evidence(tmp_path,"run")
    assert evidence["provenance"]["packageHashes"]=={}
    view=evidence["tasks"][0]
    assert view["status"]=="rejected" and view["referencePatch"]==""
    assert all(x["outcome"]=="error" for x in view["checks"])

def test_artifact_resolved_path_escape(tmp_path,monkeypatch):
    # Simulate a directory being replaced between the symlink and resolve checks.
    from pathlib import Path
    original=Path.resolve
    child=tmp_path/"child"
    def resolve(path,*args,**kwargs):
        return tmp_path.parent/"elsewhere" if path==child else original(path,*args,**kwargs)
    monkeypatch.setattr(Path,"resolve",resolve)
    with pytest.raises(a.ArtifactError,match="escaped run"):
        a.safe_child(tmp_path,"child")

def rewrite_trial(folder,rec,reward=None,ident=None):
    from codeforge.competition.integrity import trial_digest
    path=folder/rec["trial"]
    raw=json.loads(path.read_text())
    logs=path.parent/"verifier"
    observed=json.loads((logs/"codeforge-evidence.json").read_text())
    if reward is not None:
        ids=observed["feature"]["ids"]
        n=int(len(ids)*reward)
        observed["feature"].update(passed=ids[:n],failed=ids[n:],exit=int(n!=len(ids)))
        observed["reward"]=reward
        raw["verifier_result"]["rewards"]["reward"]=reward
        rec.update(observed)
    if ident is not None:
        raw["id"]=ident
        rec["trial_id"]=ident
    path.write_text(json.dumps(raw))
    (logs/"codeforge-evidence.json").write_text(json.dumps(observed))
    (logs/"test-stdout.txt").write_text("CODEFORGE_HARBOR "+json.dumps(observed)+"\n")
    (logs/"reward.txt").write_text(str(observed["reward"]))
    rec["evidence_sha256"]=trial_digest(path)

@pytest.mark.parametrize("mode,reason",[
    ("repeat","Repeatability gate"),("survivor","Mutation did not preserve"),("duplicate_id","Duplicate trial identity")])
def test_consistent_but_unacceptable_trial(tmp_path,verified_package,mode,reason):
    record,package,candidate=verified_package
    if mode=="repeat":
        rewrite_trial(candidate/"oracle-repeat-2",record["oracle_repeats"][0],reward=.5)
    elif mode=="survivor":
        rewrite_trial(candidate/"mutation-trial-1",record["mutations"][0]["trial"],reward=1)
    else:
        rewrite_trial(candidate/"oracle-repeat-2",record["oracle_repeats"][0],ident=record["oracle"]["trial_id"])
    manifest(tmp_path,[record])
    with pytest.raises(a.ArtifactError,match=reason):
        a.verify_task(tmp_path,record)
    assert a.report(tmp_path)["verified"]==0

def test_full_archive_rejects_partial_set(tmp_path,verified_package):
    with pytest.raises(a.ArtifactError,match="Five verified"):
        a.archive(tmp_path)

def test_recovery_reverifies_entire_checkpoint(tmp_path,verified_package):
    from codeforge.competition.recovery import restore_verified
    import shutil
    previous=tmp_path
    record,package,candidate=verified_package
    m=json.loads((previous/"manifest.json").read_text())
    m["upstream_commit"]="a"*40
    (previous/"manifest.json").write_text(json.dumps(m))
    out=tmp_path/"recovered"
    (out/"tasks").mkdir(parents=True)
    for name in ("baseline.json","baseline-tests.log"):
        shutil.copyfile(previous/name,out/name)
    baseline=json.loads((out/"baseline.json").read_text())
    restored,provenance=restore_verified(previous,out,baseline,"a"*40,lambda:None)
    assert restored==[record]
    assert provenance["reusedTasks"]==[record["task"]]
    assert a.verify_task(out,restored[0])==out/"tasks"/record["task"]

@pytest.mark.parametrize("extra",['\n[environment.env]\nTOKEN="${SECRET}"\n',
    '\n[[environment.mcp_servers]]\nname="untrusted"\n'])
def test_package_rejects_unapproved_runtime_configuration(verified_package,extra):
    record,package,_=verified_package
    path=package/"task.toml"
    path.write_text(path.read_text()+extra)
    with pytest.raises(a.ArtifactError,match="Unexpected task configuration"):
        a.verify_package_contract(package,record,({"old"},{"skip"}))
