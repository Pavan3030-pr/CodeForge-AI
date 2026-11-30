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
