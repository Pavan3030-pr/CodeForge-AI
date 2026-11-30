"""Cancellable host subprocesses, scoped to one local worker and its children."""
from contextvars import ContextVar
from contextlib import contextmanager
import os
import signal
import subprocess
import time

_checkpoint=ContextVar("competition_checkpoint",default=None)

@contextmanager
def cancellation_scope(checkpoint):
    token=_checkpoint.set(checkpoint)
    try:
        yield
    finally:
        _checkpoint.reset(token)

def check():
    callback=_checkpoint.get()
    if callback:
        callback()

def terminate(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()

def execute(args,*,cwd,env,timeout,log=None):
    check()
    deadline=time.monotonic()+timeout
    process=subprocess.Popen(args,cwd=cwd,env=env,stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,text=True,errors="replace",start_new_session=True)
    try:
        while True:
            check()
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise subprocess.TimeoutExpired(args,timeout)
            try:
                stdout,stderr=process.communicate(timeout=min(.25,remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        result=subprocess.CompletedProcess(args,process.returncode,stdout,stderr)
        if log is not None:
            log.parent.mkdir(parents=True,exist_ok=True)
            log.write_text(stdout+"\n"+stderr,encoding="utf-8")
        check()
        return result
    except BaseException:
        terminate(process)
        if log is not None:
            log.parent.mkdir(parents=True,exist_ok=True)
            if not log.exists():
                log.write_text("Host subprocess stopped before completion. Inspect retained trial logs.\n")
        raise
