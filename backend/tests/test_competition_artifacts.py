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
            "sha256":package_hashes(task)})
    manifest(tmp_path,rows)
    monkeypatch.setattr(a,"verify_task",lambda root,record:root/"tasks"/record["task"])
    assert a.report(tmp_path)["fivePackageGate"]
    with zipfile.ZipFile(io.BytesIO(a.archive(tmp_path))) as z:
        assert len(z.namelist())==6
        assert json.loads(z.read("verification-report.json"))["verified"]==5
        for r in rows:
            assert z.read(r["task"]+"/instruction.md").decode()==r["task"]
    with pytest.raises(KeyError):
        a.archive(tmp_path,"click-task-999")
    with pytest.raises(KeyError):
        a.passport(tmp_path,"click-task-999")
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
