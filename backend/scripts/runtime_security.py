"""Observe real Harbor runtime configuration and cancellation, using a test-only fixture.

No model requests and no user credentials. This script must run on a disposable CI runner.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid
from codeforge.budget import RunCancelled
from codeforge.competition.harbor import run_trial
from codeforge.competition.process import cancellation_scope

def docker(*args):
    return subprocess.check_output(["docker",*args],text=True,timeout=25).strip()

root=Path("runtime-security")
root.mkdir()
task=root/("security-fixture-"+uuid.uuid4().hex[:8])
shutil.copytree(Path("five-fixture-verified/tasks/click-task-001"),task)
# Delay the trusted verifier in this disposable copy so the monitor has time to inspect.
test=task/"tests/test.sh"
test.write_text(test.read_text().replace("python /tests/verify.py","sleep 60\npython /tests/verify.py"))
cancel=threading.Event()
sentinel="codeforge-ci-sentinel-"+uuid.uuid4().hex
os.environ["CODEFORGE_AI_KEY"]=sentinel
def checkpoint():
    if cancel.is_set():
        raise RunCancelled("Runtime security fixture cancellation")
def trial():
    with cancellation_scope(checkpoint):
        return run_trial(task,"nop",root/"trial",timeout=240)

pattern=re.compile(re.escape(task.name[:32].rstrip("_-"))+r"__[a-z0-9]{7}__env")
project=None
observed={}
with ThreadPoolExecutor(max_workers=1) as executor:
    future=executor.submit(trial)
    try:
        deadline=time.monotonic()+200
        while time.monotonic()<deadline and not future.done():
            ids=docker("ps","-q","--filter","label=com.docker.compose.service=main").splitlines()
            for ident in ids:
                info=json.loads(docker("inspect",ident))[0]
                name=info["Config"]["Labels"].get("com.docker.compose.project","")
                if pattern.fullmatch(name):
                    project=name
                    break
            if project:
                break
            time.sleep(.25)
        assert project, "No running main container observed"
        host=info["HostConfig"]
        assert host["NetworkMode"]=="none" and not host["Privileged"]
        assert "ALL" in host["CapDrop"] and host["PidsLimit"]==256
        assert any(x.startswith("no-new-privileges") for x in host["SecurityOpt"])
        assert host["Memory"]>0 and (host["NanoCpus"]>0 or host["CpuQuota"]>0)
        assert host["LogConfig"]["Type"]=="local" and host["LogConfig"]["Config"]["max-size"]=="4m"
        assert not any("/var/run/docker.sock" in str(m) or "/run/docker.sock" in str(m) for m in info["Mounts"])
        assert not any(sentinel in item or item.startswith("CODEFORGE_AI_KEY=") for item in info["Config"]["Env"])
        status=docker("exec",ident,"cat","/proc/1/status")
        assert re.search(r"^CapEff:\s*0+$",status,re.M)
        assert re.search(r"^NoNewPrivs:\s*1$",status,re.M)
        # Inspect a fresh instance of the exact built image, not the verifier's shared FS.
        docker("run","--rm","--network","none","--cap-drop","ALL","--entrypoint","sh",info["Image"],
               "-c","test ! -e /tests && test ! -e /solution && test ! -e /var/run/docker.sock")
        observed={"network":host["NetworkMode"],"privileged":host["Privileged"],"capDrop":host["CapDrop"],
                  "pidsLimit":host["PidsLimit"],"memoryBytes":host["Memory"],"securityOpt":host["SecurityOpt"],
                  "effectiveCapabilitiesZero":True,"noNewPrivileges":True,"providerSecretAbsent":True,
                  "testsAndSolutionAbsentFromImage":True,"dockerSocketAbsent":True}
    finally:
        started=time.monotonic()
        cancel.set()
        try:
            future.result(timeout=100)
            raise AssertionError("Trial completed rather than cancelling")
        except RunCancelled:
            pass
        os.environ.pop("CODEFORGE_AI_KEY",None)
    assert project
    label="label=com.docker.compose.project="+project
    assert not docker("ps","-aq","--filter",label)
    assert not docker("network","ls","-q","--filter",label)
    assert not docker("volume","ls","-q","--filter",label)
    observed.update(cancelled=True,scopedResourcesRemoved=True,cancelCleanupSeconds=round(time.monotonic()-started,3))
(root/"runtime-report.json").write_text(json.dumps(observed,indent=2))
print("RUNTIME_SECURITY_VERIFIED",json.dumps(observed))
