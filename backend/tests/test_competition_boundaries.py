"""Focused failure-path contracts for competition infrastructure."""
import json
import os
import signal
import subprocess
import sys
import pytest
from codeforge.budget import Budget
from codeforge.competition import validation as v, intelligence as i, recovery as r, packaging as p, process as proc
from codeforge.competition.factory import FAMILIES
from codeforge.competition.artifacts import ArtifactError
from codeforge.competition.baseline import COMMIT, REPOSITORY
from codeforge.contracts import Spec

def trial(reward):
    ids=["a","b"]
    passed=ids if reward==1 else ["a"] if reward==.5 else []
    return {"reward":reward,"feature":{"ids":ids,"passed":passed,
        "failed":[x for x in ids if x not in passed],"invalid":[],"skipped":[]},
        "regression":{"ids":["old"],"passed":["old"],"failed":[]}}

@pytest.mark.parametrize("mode,reason",[
    ("matrix","validity"),("repeat","repeatability"),("variants","Exactly three"),
    ("duplicate","Duplicate"),("survivor","mutation gate")])
def test_strength_fails_closed(tmp_path,monkeypatch,mode,reason):
    monkeypatch.setattr(v,"run_trial",lambda *a,**k:trial(0 if mode=="repeat" else 1))
    monkeypatch.setattr(v,"write_task",lambda *args:None)
    variants=["+a","+b","+c"]
    if mode=="variants": variants=["+a"]
    if mode=="duplicate": variants=["+ref","+b","+c"]
    with pytest.raises(ValueError,match=reason):
        v.validate_strength(tmp_path,tmp_path,{},"+ref","tests",{},trial(.5 if mode=="matrix" else 0),
            trial(1),variants,tmp_path,Budget(10000,60))

def test_retrieval_bounds_and_nonmatching(tmp_path):
    root=tmp_path/"src/click"
    root.mkdir(parents=True)
    (root/"link.py").symlink_to(tmp_path/"missing")
    large=root/"large.py"
    with large.open("wb") as stream:
        stream.truncate(500001)
    assert i.index(tmp_path)==[]
    segs=[i.Segment("file.py",n,n,"keyword") for n in range(1,31)]
    assert i.retrieve(segs,"unrelated","")==[]
    assert i.retrieve(segs,"keyword","",limit=1)==[]
    assert len(i.retrieve(segs,"keyword","",limit=10000))==24

def test_upstream_invalid_sha(tmp_path,monkeypatch):
    monkeypatch.setattr(i,"checked",lambda *a,**k:"invalid")
    with pytest.raises(RuntimeError,match="Invalid upstream commit"):
        i.upstream_snapshot(tmp_path/"upstream")

@pytest.mark.parametrize("empty",[True,False])
def test_invalid_novelty_response(empty):
    spec=Spec(title="New keyword behavior",family="Business rules",difficulty="easy",
              requirements=["Support keyword options","Preserve keyword output"])
    class Provider:
        def generate(self,*args):
            return {"verdict":"maybe","rationale":"","citations":[]}
    segments=[] if empty else [i.Segment("file.py",1,1,"keyword")]
    with pytest.raises(ValueError,match="No upstream evidence" if empty else "Invalid novelty review"):
        i.review_candidate(Provider(),Budget(10000,60),spec,segments,"a"*40,[])

@pytest.mark.parametrize("mode",["upstream","baseline","family"])
def test_recovery_rejects_stale_or_wrong_evidence(tmp_path,monkeypatch,mode):
    m={"upstream_commit":"b"*40 if mode=="upstream" else "a"*40,
       "accepted":[{"family":"wrong" if mode=="family" else next(iter(FAMILIES))}]}
    monkeypatch.setattr(r,"load_manifest",lambda p:m)
    monkeypatch.setattr(r,"verify_baseline",lambda p:({"other"} if mode=="baseline" else {"old"},set()))
    with pytest.raises(ArtifactError):
        r.restore_verified(tmp_path,tmp_path/"out",{"passed":["old"],"skipped":[]},"a"*40,lambda:None)

def test_recovery_size_limit(tmp_path):
    src=tmp_path/"src"
    src.mkdir()
    with (src/"large").open("wb") as stream:
        stream.truncate(129*1024*1024)
    with pytest.raises(ArtifactError,match="exceeds limit"):
        r.copy_evidence(src,tmp_path/"dest",lambda:None)

@pytest.mark.parametrize("patch,reason",[
    ("","size"),("diff --git a/tests/a.py b/tests/a.py\n","existing Click"),
    ("diff --git a/src/click/a.py b/src/click/a.py\nnew file mode 100644\n","Unsupported patch")])
def test_patch_scope_rejections(tmp_path,monkeypatch,patch,reason):
    src=tmp_path/"src/click"
    src.mkdir(parents=True)
    (src/"a.py").write_text("x=1\n")
    monkeypatch.setattr(p,"verify_clone",lambda root:root)
    with pytest.raises(ValueError,match=reason):
        p.validate_patch(tmp_path,patch)

def test_patch_numstat_mismatch(tmp_path,monkeypatch):
    src=tmp_path/"src/click"
    src.mkdir(parents=True)
    (src/"a.py").write_text("x=1\n")
    monkeypatch.setattr(p,"verify_clone",lambda root:root)
    monkeypatch.setattr(p,"checked",lambda *a,**k:"1\t1\twrong.py")
    with pytest.raises(ValueError,match="paths differ"):
        p.validate_patch(tmp_path,"diff --git a/src/click/a.py b/src/click/a.py\n")

def test_package_rejects_empty_inventory_and_existing_directory(tmp_path,monkeypatch):
    monkeypatch.setattr(p,"validate_patch",lambda *a:None)
    code="def test_a():\n    assert True\ndef test_b():\n    assert True\n"
    with pytest.raises(ValueError,match="baseline"):
        p.write_task(tmp_path,tmp_path/"task",{},"patch",code,{"passed":[],"skipped":[]})
    with pytest.raises(FileExistsError):
        p.write_task(tmp_path,tmp_path,{},"patch",code,{"passed":["old"],"skipped":[]})

def test_feature_tests_cannot_have_arguments():
    with pytest.raises(ValueError,match="no-argument"):
        p.feature_ids("def test_a(x):\n    assert x\ndef test_b():\n    assert True\n")

def test_cancelled_process_writes_log(tmp_path):
    log=tmp_path/"process.log"
    with pytest.raises(subprocess.TimeoutExpired):
        proc.execute([sys.executable,"-c","import time; time.sleep(30)"],cwd=tmp_path,env=os.environ,timeout=.2,log=log)
    assert "stopped before completion" in log.read_text()


def test_retrieval_term_cache_preserves_rank_and_reuses_terms(monkeypatch):
    from codeforge.competition import intelligence as intel
    segments=[intel.Segment("src/click/a.py",1,2,"alpha beta"),
              intel.Segment("src/click/b.py",1,2,"beta gamma"),
              intel.Segment("tests/test_alpha.py",1,2,"alpha gamma")]
    original=intel.terms
    calls=[]
    def counted(text):
        calls.append(text)
        return original(text)
    monkeypatch.setattr(intel,"terms",counted)
    first=intel.retrieve(segments,"alpha beta","src/click/a.py")
    assert first[0] is segments[0]
    assert len(calls)==1+2*len(segments)
    assert intel.retrieve(segments,"alpha beta","src/click/a.py")==first
    assert len(calls)==2+2*len(segments)
    assert intel.retrieve(segments,"gamma","src/click/b.py")[0] is segments[1]
    assert len(calls)==3+2*len(segments)
