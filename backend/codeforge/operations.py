"""Host-local readiness and consistent SQLite snapshots; never call an AI provider."""
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time

from .competition.baseline import HARBOR_VERSION
from .provider import ChatProvider

MIN_FREE_BYTES=1024**3
RUN_MIN_FREE_BYTES=10*1024**3

def run_storage_ready(root):
    # Reserve space before scheduling expensive Docker/Harbor work. Not a disk quota.
    try:
        return shutil.disk_usage(root).free>=RUN_MIN_FREE_BYTES
    except OSError:
        return False

def read_only(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=2)

def database_ready(path):
    try:
        with closing(read_only(path)) as db:
            db.execute("SELECT id,state,evidence FROM runs LIMIT 0")
        return True
    except (sqlite3.Error,OSError):
        return False

def storage_ready(root):
    try:
        if shutil.disk_usage(root).free<MIN_FREE_BYTES:
            return False
        with tempfile.TemporaryFile(dir=root) as probe:
            probe.write(b"ready")
            probe.flush()
        return True
    except OSError:
        return False

def docker_ready():
    try:
        result=subprocess.run(["docker","info","--format","{{.ServerVersion}}"],
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              timeout=3,check=False,
                              env={k:v for k,v in os.environ.items() if k in {
                                  "PATH","HOME","DOCKER_CONFIG","DOCKER_HOST","DOCKER_CONTEXT",
                                  "XDG_RUNTIME_DIR","DOCKER_TLS_VERIFY","DOCKER_CERT_PATH"}})
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False

def harbor_ready():
    try:
        return version("harbor")==HARBOR_VERSION and shutil.which("harbor") is not None
    except PackageNotFoundError:
        return False

def provider_ready():
    try:
        ChatProvider.from_env()
        return True
    except (RuntimeError,ValueError):
        return False

def readiness(path,root,mode,provider_override=False):
    checks={"database":database_ready(path),"artifactStorage":storage_ready(root),
            "git":shutil.which("git") is not None,"docker":docker_ready(),
            "providerConfiguration":bool(provider_override or provider_ready())}
    if mode=="competition":
        checks["harbor"]=harbor_ready()
    return {"status":"ready" if all(checks.values()) else "not_ready","checks":checks,
            "providerConnectivity":"not_checked","scope":"host preflight; not a live execution guarantee"}

def backup_database(source,destination,timeout=30):
    """Copy committed SQLite data (including WAL) to a new, private standalone file.

    Host-local operator only. Never overwrite a database or existing snapshot.
    The caller must separately snapshot competition artifacts with the worker stopped.
    """
    source,destination=Path(source),Path(destination)
    deadline=time.monotonic()+timeout
    def progress(_status,_remaining,_total):
        if time.monotonic()>deadline:
            raise TimeoutError("SQLite snapshot deadline exceeded")
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        staged=Path(scratch)/"snapshot.sqlite3"
        staged.touch(mode=0o600)
        with closing(read_only(source)) as src, closing(sqlite3.connect(staged,timeout=2)) as dst:
            src.backup(dst,pages=128,progress=progress,sleep=.05)
            dst.execute("PRAGMA journal_mode=DELETE")
            if dst.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                raise ValueError("SQLite snapshot integrity check failed")
            dst.execute("SELECT id,state,evidence FROM runs LIMIT 0")
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staged,destination)
    return destination
