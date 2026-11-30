import os
import sys
import time
import subprocess
import pytest
from codeforge.budget import RunCancelled
from codeforge.competition.process import cancellation_scope,execute
from codeforge.competition import harbor

def test_cancel_interrupts_running_subprocess(tmp_path):
    start=time.monotonic()
    def checkpoint():
        if time.monotonic()-start>.4:
            raise RunCancelled("test")
    with cancellation_scope(checkpoint),pytest.raises(RunCancelled):
        execute([sys.executable,"-c","import time; time.sleep(30)"],cwd=tmp_path,env=os.environ,timeout=40)
    assert time.monotonic()-start<4

def test_timeout_interrupts_running_subprocess(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        execute([sys.executable,"-c","import time; time.sleep(30)"],cwd=tmp_path,env=os.environ,timeout=.3)

def test_scope_cleanup_targets_only_exact_trial_project(tmp_path,monkeypatch):
    (tmp_path/"job"/"task__Abc1234").mkdir(parents=True)
    (tmp_path/"job"/"unrelated__Abc1234").mkdir()
    calls=[]
    def command(args,**kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args,0,"abc123\n" if "ps" in args else "","")
    monkeypatch.setattr(harbor,"command",command)
    harbor.cleanup_trial(tmp_path,"task")
    filters=[a[-1] for a in calls if "--filter" in a]
    assert len(filters)==3
    assert set(filters)=={"label=com.docker.compose.project=task__abc1234__env"}
    assert ["docker","rm","-f","abc123"] in calls
    assert all("unrelated" not in " ".join(a) for a in calls)

def test_checkpoint_copy_does_not_follow_symlinks(tmp_path):
    from codeforge.competition.recovery import copy_evidence
    source=tmp_path/"source"
    source.mkdir()
    (source/"good.txt").write_text("verified")
    secret=tmp_path/"secret"
    secret.write_text("not evidence")
    (source/"link").symlink_to(secret)
    dest=tmp_path/"dest"
    copy_evidence(source,dest,lambda:None)
    assert (dest/"good.txt").read_text()=="verified"
    assert not (dest/"link").exists()

def test_output_limit_bounds_combined_streams(tmp_path,monkeypatch):
    from codeforge.competition import process
    monkeypatch.setattr(process,"MAX_OUTPUT_BYTES",4096)
    log=tmp_path/"limit.log"
    with pytest.raises(process.OutputLimitExceeded):
        process.execute([sys.executable,"-c","import os; os.write(1,b'a'*3000); os.write(2,b'b'*3000)"],
            cwd=tmp_path,env=os.environ,timeout=10,log=log)
    assert log.stat().st_size<4300 and "stopped before completion" in log.read_text()

def test_closed_pipes_do_not_disable_timeout(tmp_path):
    from codeforge.competition import process
    with pytest.raises(subprocess.TimeoutExpired):
        process.execute([sys.executable,"-c","import os,time; os.close(1); os.close(2); time.sleep(20)"],
            cwd=tmp_path,env=os.environ,timeout=.65)
    
def test_closed_pipes_then_exit(tmp_path):
    from codeforge.competition import process
    result=process.execute([sys.executable,"-c","import os,time; os.close(1); os.close(2); time.sleep(.4)"],
        cwd=tmp_path,env=os.environ,timeout=5)
    assert result.returncode==0 and result.stdout==result.stderr==""

def test_stderr_and_invalid_utf8_are_retained(tmp_path):
    from codeforge.competition import process
    result=process.execute([sys.executable,"-c","import os; os.write(1,bytes([255])); os.write(2,b'warning')"],
        cwd=tmp_path,env=os.environ,timeout=5)
    assert result.stdout=="\ufffd" and result.stderr=="warning"
