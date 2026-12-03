"""Infrastructure contracts using local files and explicitly simulated external calls."""
import ast
import json
import os
import signal
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from codeforge.competition import baseline as b, harbor as h, integrity as k
from codeforge.competition import policy as p, process as proc, packaging as pack
from codeforge.competition import intelligence as i, traceability as tr, validation as v
from codeforge.budget import Budget
from test_competition import observation, CODE, REQ, MAP
from test_competition_boundaries import trial

@pytest.fixture
def raw_trial(tmp_path):
    task=tmp_path/"task"
    tests=task/"tests"
    tests.mkdir(parents=True)
    observed,expected=observation()
    for name,key in (("fail_to_pass","feature"),("pass_to_pass","regression"),("baseline_skipped","skipped")):
        (tests/(name+".json")).write_text(json.dumps(sorted(expected[key])))
    trial=tmp_path/"trial/result.json"
    log=trial.parent/"verifier"
    log.mkdir(parents=True)
    raw={"id":"trial-test","trial_name":"task__abcdefg","task_name":"task","finished_at":"2026-01-01",
        "agent_info":{"name":"oracle"},"config":{"agent":{"name":"oracle"}},"verifier_result":{"rewards":{"reward":.5}}}
    trial.write_text(json.dumps(raw))
    (log/"test-stdout.txt").write_text("CODEFORGE_HARBOR "+json.dumps(observed)+"\n")
    (log/"codeforge-evidence.json").write_text(json.dumps(observed))
    (log/"reward.txt").write_text(".5")
    return task,trial,log,raw,observed

def test_trial_records_and_digests(raw_trial):
    task,trial,log,raw,observed=raw_trial
    actual,digests=k.check_raw_trial(trial,"oracle",task)
    assert actual==observed and len(digests)==4
    assert digests["result"]==k.file_digest(trial)

@pytest.mark.parametrize("field,value,reason",[
    ("finished_at",None,"did not finish"),("task_name","other","task identity"),
    ("exception_info",{"type":"RuntimeError"},"did not finish"),
    ("agent_info",{"name":"nop"},"did not finish")])
def test_trial_rejects_invalid_metadata(raw_trial,field,value,reason):
    task,trial,log,raw,observed=raw_trial
    raw[field]=value
    trial.write_text(json.dumps(raw))
    with pytest.raises(ValueError,match=reason):
        k.check_raw_trial(trial,"oracle",task)

def test_trial_rejects_inconsistent_records(raw_trial):
    task,trial,log,raw,observed=raw_trial
    evidence=log/"codeforge-evidence.json"
    evidence.write_text("{}")
    with pytest.raises(ValueError,match="disagrees with stdout"):
        k.check_raw_trial(trial,"oracle",task)
    evidence.write_text(json.dumps(observed))
    (log/"reward.txt").write_text("1")
    with pytest.raises(ValueError,match="reward disagrees"):
        k.check_raw_trial(trial,"oracle",task)

def test_inventory_rejects_invalid_and_missing_observation(raw_trial):
    task,*_=raw_trial
    (task/"tests/pass_to_pass.json").write_text("[]")
    with pytest.raises(ValueError,match="Invalid package"):
        k.inventory(task)
    with pytest.raises(ValueError,match="Missing verifier"):
        k.validate_observation(None,{})

@pytest.mark.parametrize("mode",["version","agent","command","missing","ambiguous"])
def test_harbor_invocation_failure(tmp_path,monkeypatch,mode):
    task=tmp_path/"task"
    task.mkdir()
    out=tmp_path/"out"
    monkeypatch.setattr(h,"version",lambda n:"0.0" if mode=="version" else b.HARBOR_VERSION)
    monkeypatch.setattr(h,"cleanup_trial",lambda *args:None)
    def command(*args,**kwargs):
        if mode=="ambiguous":
            for name in ("a","b"):
                folder=out/name
                folder.mkdir()
                (folder/"result.json").write_text(json.dumps({"verifier_result":{},"trial_name":name}))
        return subprocess.CompletedProcess([],1 if mode=="command" else 0,"","")
    monkeypatch.setattr(h,"command",command)
    reason={"version":"Install harbor","agent":"Unsupported","command":"invocation failed",
            "missing":"exactly one","ambiguous":"exactly one"}[mode]
    with pytest.raises((RuntimeError,ValueError),match=reason):
        h.run_trial(task,"bad" if mode=="agent" else "nop",out)

@pytest.mark.parametrize("remove",[False,True])
def test_cleanup_errors_are_visible(tmp_path,monkeypatch,remove):
    (tmp_path/"task__Abc1234").mkdir()
    def command(args,**kwargs):
        rc=int(not remove or "rm" in args)
        return subprocess.CompletedProcess(args,rc,"abc123\n","")
    monkeypatch.setattr(h,"command",command)
    with pytest.raises(RuntimeError,match="Unable to "+("remove" if remove else "inspect")):
        h.cleanup_trial(tmp_path,"task")

@pytest.mark.parametrize("mode",["origin","sha","dirty"])
def test_baseline_clone_checks(tmp_path,monkeypatch,mode):
    responses=["bad" if mode=="origin" else b.REPOSITORY,"bad" if mode=="sha" else b.COMMIT,"changed" if mode=="dirty" else ""]
    monkeypatch.setattr(b,"checked",lambda *a,**kw:responses.pop(0))
    with pytest.raises(ValueError):
        b.verify_clone(tmp_path)

def test_prepare_clone_existing_checkout(tmp_path,monkeypatch):
    calls=[]
    monkeypatch.setattr(b,"verify_clone",lambda path:(calls.append(path) or path))
    assert b.prepare_clone(tmp_path,Budget(10000,60))==tmp_path
    assert calls==[tmp_path]

def test_baseline_command_failure_and_marker():
    with pytest.raises(RuntimeError,match="failed"):
        b.checked([sys.executable,"-c","raise SystemExit(3)"])
    for text in ("", "CODEFORGE_PYTEST {}\nCODEFORGE_PYTEST {}"):
        with pytest.raises(ValueError,match="ambiguous"):
            b.read_marker(text)

def test_baseline_rejects_failed_pytest(tmp_path,monkeypatch):
    observed,_=observation()
    rec=observed["regression"]
    rec.update(exit=1,passed=[],failed=["old"])
    monkeypatch.setattr(b,"verify_clone",lambda p:p)
    monkeypatch.setattr(b,"checked",lambda *a,**k:"")
    monkeypatch.setattr(b,"command",lambda *a,**k:subprocess.CompletedProcess([],1,"CODEFORGE_PYTEST "+json.dumps(rec),""))
    with pytest.raises(RuntimeError,match="did not pass"):
        b.run_baseline(tmp_path,tmp_path/"out")
    assert (tmp_path/"out/baseline-observed.json").is_file()
    assert not (tmp_path/"out/baseline.json").exists()

def test_policy_accepts_literal_helpers_and_import_from():
    code='"""Behavior tests."""\nfrom click import echo\nVALUE=3\ndef test_a():\n    assert VALUE == 3\ndef test_b():\n    assert echo is not None\n'
    assert isinstance(p.check_feature_source(code),ast.Module)
    assert p.dotted(ast.Constant(1))==""

@pytest.mark.parametrize("code",["import click\nVALUE=click.echo('bad')\ndef test_a():\n    assert True",
    "x"*25001])
def test_policy_rejects_nonliteral_or_large_source(code):
    with pytest.raises(ValueError):
        p.check_feature_source(code)

def test_symbol_inventory_includes_methods(tmp_path):
    file=tmp_path/"api.py"
    file.write_text("class A:\n    def b(self):\n        return 1\n")
    assert i.symbols(tmp_path,"api.py")==["A:1-3","A.b:2-3"]

def test_invalid_trace_index():
    with pytest.raises(ValueError,match="Invalid requirement index"):
        tr.validate_trace(CODE,REQ,[{"requirement":True,"tests":["test_a"]},MAP[1]])

def test_upstream_checkout_with_budget(tmp_path,monkeypatch):
    calls=[]
    def checked(args,**kwargs):
        calls.append(args)
        return "a"*40 if "rev-parse" in args else ""
    monkeypatch.setattr(i,"checked",checked)
    assert i.upstream_snapshot(tmp_path/"upstream",Budget(10000,60))=="a"*40
    assert calls[-1][-1]=="a"*40

def test_terminate_already_exited():
    child=Mock()
    child.poll.return_value=0
    proc.terminate(child)
    child.wait.assert_not_called()

@pytest.mark.parametrize("race",["term","kill",None])
def test_terminate_handles_signals_and_races(monkeypatch,race):
    child=Mock(pid=12345)
    child.poll.return_value=None
    child.wait.side_effect=[subprocess.TimeoutExpired("test",2),0]
    signals=[]
    def killpg(pid,sig):
        assert pid==12345
        signals.append(sig)
        if (race=="term" and sig==signal.SIGTERM) or (race=="kill" and sig==signal.SIGKILL):
            raise ProcessLookupError
    monkeypatch.setattr(proc.os,"killpg",killpg)
    proc.terminate(child)
    assert signals==([signal.SIGTERM] if race=="term" else [signal.SIGTERM,signal.SIGKILL])

def test_process_success_retains_output(tmp_path):
    log=tmp_path/"logs/out"
    result=proc.execute([sys.executable,"-c","print('hello')"],cwd=tmp_path,env=os.environ,timeout=10,log=log)
    assert result.returncode==0 and "hello" in log.read_text()

def test_process_timeout_before_first_poll(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        proc.execute([sys.executable,"-c","pass"],cwd=tmp_path,env=os.environ,timeout=0)

def test_baseline_successful_clone_and_native_inventory(tmp_path,monkeypatch):
    calls=[]
    def checked(args,**kwargs):
        calls.append(args)
        if "get-url" in args: return b.REPOSITORY
        if "rev-parse" in args: return b.COMMIT
        return ""
    monkeypatch.setattr(b,"checked",checked)
    root=b.prepare_clone(tmp_path/"click",Budget(10000,60))
    assert root==tmp_path/"click" and root.is_dir()
    assert any("fetch" in call and b.COMMIT in call for call in calls)
    observed,_=observation()
    rec=observed["regression"]
    monkeypatch.setattr(b,"command",lambda *a,**kw:subprocess.CompletedProcess([],0,
        "CODEFORGE_PYTEST "+json.dumps(rec),""))
    assert b.run_baseline(root,tmp_path/"out")==rec
    assert json.loads((tmp_path/"out/baseline.json").read_text())["commit"]==b.COMMIT

def test_checked_returns_trimmed_stdout():
    assert b.checked([sys.executable,"-c","print(' value ')"])=="value"

def test_harbor_reads_successful_serialized_trial(raw_trial,tmp_path,monkeypatch):
    import shutil
    task,trial,log,raw,observed=raw_trial
    out=tmp_path/"harbor"
    monkeypatch.setattr(h,"version",lambda n:b.HARBOR_VERSION)
    monkeypatch.setattr(h,"cleanup_trial",lambda *args:None)
    def command(*args,**kwargs):
        shutil.copytree(trial.parent,out/"job/trial")
        return subprocess.CompletedProcess([],0,"","")
    monkeypatch.setattr(h,"command",command)
    result=h.run_trial(task,"oracle",out)
    assert result["reward"]==.5 and result["trial_id"]==raw["id"]
    assert result["feature"]==observed["feature"]

def test_feature_count_bound():
    with pytest.raises(ValueError,match="2–20 distinct"):
        pack.feature_ids("def test_a():\n    assert True\n")

def test_actual_git_patch_keeps_original_worktree_clean(tmp_path,monkeypatch):
    root=tmp_path/"repo"
    src=root/"src/click/a.py"
    src.parent.mkdir(parents=True)
    src.write_text("x = 1\n")
    monkeypatch.setattr(pack,"verify_clone",lambda p:p)
    patch="diff --git a/src/click/a.py b/src/click/a.py\n--- a/src/click/a.py\n+++ b/src/click/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"
    pack.validate_patch(root,patch)
    assert src.read_text()=="x = 1\n"
    bad=patch.replace("+x = 2","+import subprocess")
    with pytest.raises(ValueError,match="sensitive"):
        pack.validate_patch(root,bad)

def test_successful_strength_and_matrix(tmp_path,monkeypatch):
    def run(task,agent,out,timeout):
        if "mutation-trial" in out.name: return trial(.5)
        return trial(0 if agent=="nop" else 1)
    monkeypatch.setattr(v,"run_trial",run)
    monkeypatch.setattr(v,"write_task",lambda *args:None)
    budget=Budget(10000,60)
    events=[]
    nop,oracle=v.validate_matrix(tmp_path,tmp_path,budget,lambda *args:events.append(args))
    repeats,mutants=v.validate_strength(tmp_path,tmp_path,{},"+ref","tests",{},nop,oracle,
        ["+a","+b","+c"],tmp_path,budget,lambda *args:events.append(args))
    assert len(repeats)==2 and all(x["reward"]==1 for x in repeats)
    assert len(mutants)==3 and all(x["killed"] for x in mutants)
    assert json.loads((tmp_path/"mutation-evidence.json").read_text())==mutants
    assert len(events)==8

def test_prepare_existing_clone_without_budget(tmp_path,monkeypatch):
    monkeypatch.setattr(b,"verify_clone",lambda path:path)
    assert b.prepare_clone(tmp_path)==tmp_path

def test_harbor_ignores_job_level_summary(tmp_path,monkeypatch):
    task=tmp_path/"task"
    task.mkdir()
    out=tmp_path/"out"
    monkeypatch.setattr(h,"version",lambda n:b.HARBOR_VERSION)
    monkeypatch.setattr(h,"cleanup_trial",lambda *args:None)
    def command(*args,**kwargs):
        (out/"result.json").write_text('{"stats":{}}')
        return subprocess.CompletedProcess([],0,"","")
    monkeypatch.setattr(h,"command",command)
    with pytest.raises(RuntimeError,match="exactly one"):
        h.run_trial(task,"nop",out)

def test_symbol_inventory_ignores_constants(tmp_path):
    (tmp_path/"api.py").write_text("CONSTANT = 1\ndef f():\n    return CONSTANT\n")
    assert i.symbols(tmp_path,"api.py")==["f:2-3"]

def test_recovery_rejects_special_file(tmp_path):
    from codeforge.competition import recovery
    source=tmp_path/"source"
    source.mkdir()
    os.mkfifo(source/"pipe")
    with pytest.raises(ValueError,match="special file"):
        recovery.copy_evidence(source,tmp_path/"target",lambda:None)

def test_harbor_uses_fixed_host_isolation_overlay(tmp_path,monkeypatch):
    task=tmp_path/"task"
    task.mkdir()
    out=tmp_path/"out"
    monkeypatch.setattr(h,"version",lambda n:b.HARBOR_VERSION)
    monkeypatch.setattr(h,"cleanup_trial",lambda *args:None)
    def command(args,**kwargs):
        path=Path(args[args.index("--extra-docker-compose")+1])
        assert path==out/"codeforge-isolation.yaml"
        content=path.read_text()
        assert content==h.ISOLATION_OVERLAY
        for setting in ("network_mode: none","privileged: false","- ALL","no-new-privileges:true","pids_limit: 256"):
            assert setting in content
        return subprocess.CompletedProcess([],1,"","")
    monkeypatch.setattr(h,"command",command)
    with pytest.raises(RuntimeError,match="invocation failed"):
        h.run_trial(task,"nop",out)

@pytest.mark.parametrize("kind",["symlink","parent_link","hardlink","pipe","oversized","growing"])
def test_trial_evidence_rejects_unsafe_file_reads(tmp_path,monkeypatch,kind):
    path=tmp_path/"result.json"
    outside=tmp_path/"outside"
    outside.write_text("private")
    if kind=="symlink":
        path.symlink_to(outside)
    elif kind=="parent_link":
        folder=tmp_path/"real"
        folder.mkdir()
        (folder/"result.json").write_text("private")
        (tmp_path/"alias").symlink_to(folder,target_is_directory=True)
        path=tmp_path/"alias/result.json"
    elif kind=="hardlink":
        os.link(outside,path)
    elif kind=="pipe":
        os.mkfifo(path)
    elif kind=="oversized":
        monkeypatch.setattr(k,"MAX_EVIDENCE_BYTES",3)
        path.write_text("1234")
    else:
        # A file can grow after fstat; bound the actual read as well.
        path.write_text("1234")
        monkeypatch.setattr(k,"MAX_EVIDENCE_BYTES",3)
        real=os.fstat
        def stale(fd):
            info=real(fd)
            return SimpleNamespace(st_mode=info.st_mode,st_nlink=info.st_nlink,st_size=0)
        monkeypatch.setattr(k.os,"fstat",stale)
    with pytest.raises(ValueError):
        k.evidence_bytes(path)

def test_harbor_rejects_linked_result_before_parse(tmp_path,monkeypatch):
    task=tmp_path/"task"
    task.mkdir()
    out=tmp_path/"out"
    private=tmp_path/"private"
    private.write_text("private")
    monkeypatch.setattr(h,"version",lambda n:b.HARBOR_VERSION)
    monkeypatch.setattr(h,"cleanup_trial",lambda *args:None)
    def command(*args,**kwargs):
        (out/"result.json").symlink_to(private)
        return subprocess.CompletedProcess([],0,"","")
    monkeypatch.setattr(h,"command",command)
    with pytest.raises(ValueError,match="Linked evidence"):
        h.run_trial(task,"nop",out)


def test_baseline_runner_readable_with_production_umask(tmp_path,monkeypatch):
    import stat
    observed,_=observation()
    rec=observed['regression']
    root=tmp_path/'private-state'
    root.mkdir(mode=0o700)
    out=root/'baseline'
    monkeypatch.setattr(b,'verify_clone',lambda p:p)
    monkeypatch.setattr(b,'checked',lambda *a,**kw:'')
    def command(args,**kwargs):
        if args[:2]==['docker','run']:
            runner=out/'baseline-runner.py'
            assert stat.S_IMODE(runner.stat().st_mode)==0o644
            assert stat.S_IMODE(out.stat().st_mode)==0o700
            assert stat.S_IMODE(root.stat().st_mode)==0o700
            assert args[args.index('--cap-drop')+1]=='ALL'
            assert args[args.index('--network')+1]=='none'
            assert args[args.index('--mount')+1]==f'type=bind,source={runner.resolve()},target=/runner.py,readonly'
        return subprocess.CompletedProcess(args,0,'CODEFORGE_PYTEST '+json.dumps(rec),'')
    old=os.umask(0o077)
    try:
        monkeypatch.setattr(b,'command',command)
        assert b.run_baseline(root,out)==rec
        assert stat.S_IMODE((out/'baseline.json').stat().st_mode)==0o600
    finally:
        os.umask(old)


def test_task_transfer_modes_under_production_umask(tmp_path,monkeypatch):
    import stat
    private=tmp_path/'private'
    private.mkdir(mode=0o700)
    task=private/'task'
    monkeypatch.setattr(pack,'validate_patch',lambda *args:None)
    spec={'title':'Permission fixture','requirements':['A','B'],'difficulty':'easy','family':'Business rules'}
    tests='def test_a():\n    assert True\n\ndef test_b():\n    assert True\n'
    old=os.umask(0o077)
    try:
        hashes=pack.write_task(private,task,spec,'fixture patch',tests,{'passed':['test_old.py::test_a'],'skipped':[]})
        assert len(hashes)==12
        for folder in ('tests','solution'):
            assert stat.S_IMODE((task/folder).stat().st_mode)==0o755
            for p in (task/folder).iterdir():
                assert stat.S_IMODE(p.stat().st_mode)==(0o755 if p.suffix=='.sh' else 0o644)
        assert stat.S_IMODE(task.stat().st_mode)==0o700
        assert stat.S_IMODE(private.stat().st_mode)==0o700
        assert stat.S_IMODE((task/'task.toml').stat().st_mode)==0o600
    finally:
        os.umask(old)
