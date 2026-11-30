"""Cancellable host subprocesses, scoped to one local worker and its children."""
from contextvars import ContextVar
from contextlib import contextmanager
import os
import signal
import selectors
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

def group_has_live_members(pgid):
    """POSIX ps fallback for platforms reporting EPERM for zombie-only groups."""
    result=subprocess.run(["ps","-axo","pgid=,state="],capture_output=True,text=True,timeout=5,check=True)
    for line in result.stdout.splitlines():
        fields=line.split()
        if len(fields)==2 and fields[0]==str(pgid) and not fields[1].startswith("Z"):
            return True
    return False

def signal_group(pgid,sig):
    try:
        os.killpg(pgid,sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        # A successful prior TERM may leave a zombie-only group on Darwin.
        # Never suppress a permission failure while any group member is alive.
        if group_has_live_members(pgid):
            raise
        return False
    return True

def terminate(process,*,include_descendants=False):
    if process.poll() is not None and not include_descendants:
        return
    if not signal_group(process.pid,signal.SIGTERM):
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    else:
        if not include_descendants:
            return
    # A reaped leader does not imply that its original process group is empty.
    signal_group(process.pid,signal.SIGKILL)
    process.wait()

MAX_OUTPUT_BYTES=16*1024*1024

class OutputLimitExceeded(RuntimeError):
    pass

def execute(args,*,cwd,env,timeout,log=None):
    check()
    deadline=time.monotonic()+timeout
    process=subprocess.Popen(args,cwd=cwd,env=env,stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,start_new_session=True)
    buffers={process.stdout:bytearray(),process.stderr:bytearray()}
    total=0
    def remaining():
        check()
        left=deadline-time.monotonic()
        if left<=0:
            raise subprocess.TimeoutExpired(args,timeout)
        return min(.25,left)
    def decoded():
        return tuple(bytes(b).decode("utf-8",errors="replace") for b in buffers.values())
    def write_log(message):
        if log is not None:
            log.parent.mkdir(parents=True,exist_ok=True)
            stdout,stderr=decoded()
            log.write_text(stdout+"\n"+stderr+message,encoding="utf-8")
    try:
        with selectors.DefaultSelector() as selector:
            for stream in buffers:
                selector.register(stream,selectors.EVENT_READ)
            while selector.get_map():
                for key,_ in selector.select(remaining()):
                    data=os.read(key.fileobj.fileno(),65536)
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    if total+len(data)>MAX_OUTPUT_BYTES:
                        raise OutputLimitExceeded("Host subprocess exceeded combined output limit")
                    buffers[key.fileobj].extend(data)
                    total+=len(data)
        while True:
            try:
                process.wait(timeout=remaining())
                break
            except subprocess.TimeoutExpired:
                # A child may close its pipes before completing; keep polling cancellation.
                remaining()
        stdout,stderr=decoded()
        result=subprocess.CompletedProcess(args,process.returncode,stdout,stderr)
        write_log("")
        check()
        return result
    except BaseException:
        terminate(process,include_descendants=True)
        write_log("\nHost subprocess stopped before completion. Inspect retained trial logs.\n")
        raise
    finally:
        for stream in buffers:
            stream.close()
