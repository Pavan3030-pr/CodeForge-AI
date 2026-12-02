"""Fail-closed single-worker launcher for the trusted Linux execution host."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import sys
import stat

from codeforge.boundary import allowed_origins


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8000)
    args=parser.parse_args()
    token=os.environ.get("CODEFORGE_OPERATOR_TOKEN","")
    origin=os.environ.get("CODEFORGE_PUBLIC_ORIGIN","")
    database=Path(os.environ.get("CODEFORGE_DB",""))
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",token) or not origin:
        parser.error("Production operator token and HTTPS origin are required")
    try:
        allowed_origins(origin,token)
    except ValueError:
        parser.error("Invalid production HTTPS origin")
    if not database.is_absolute() or not database.parent.is_dir() or database.is_symlink():
        parser.error("CODEFORGE_DB must identify a file in an existing absolute state directory")
    if database.parent.is_symlink() or database.parent.stat().st_uid!=os.getuid() or stat.S_IMODE(database.parent.stat().st_mode)!=0o700:
        parser.error("Production state directory must be owned by the service account with mode 0700")
    for private_file in (database,database.with_name(database.name+"-wal"),database.with_name(database.name+"-shm"),database.with_name(database.name+"-journal")):
        if private_file.is_symlink() or (private_file.exists() and (not private_file.is_file() or private_file.stat().st_uid!=os.getuid() or private_file.stat().st_nlink!=1 or stat.S_IMODE(private_file.stat().st_mode)&0o077)):
            parser.error("Database files must be private regular files owned by the service account")
    artifact_root=database.parent/"competition-runs"
    if artifact_root.is_symlink() or (artifact_root.exists() and (not artifact_root.is_dir() or artifact_root.stat().st_uid!=os.getuid() or stat.S_IMODE(artifact_root.stat().st_mode)!=0o700)):
        parser.error("Competition artifact root must be private and owned by the service account")
    if os.environ.get("CODEFORGE_MODE","competition")!="competition":
        parser.error("Production deployment requires the competition adapter")
    if not 1<=args.port<=65535:
        parser.error("Invalid private API port")
    os.umask(0o077)
    # A lock per persistent state directory prevents parallel launchers from
    # marking one another's active jobs as interrupted. Retain across exec.
    fd=os.open(database.parent/".codeforge-worker.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        parser.error("Another production worker owns this state directory")
    os.set_inheritable(fd,True)
    # Do not let ambient Uvicorn settings expose the private API or spawn workers.
    for name in tuple(os.environ):
        if name.startswith("UVICORN_") or name=="WEB_CONCURRENCY":
            del os.environ[name]
    os.environ["CODEFORGE_MODE"]="competition"
    os.execv(sys.executable,[sys.executable,"-m","uvicorn","codeforge.api:app",
        "--host","127.0.0.1","--port",str(args.port),"--workers","1",
        "--no-proxy-headers","--no-access-log","--limit-concurrency","32",
        "--timeout-keep-alive","5","--timeout-graceful-shutdown","30"])


if __name__=="__main__":
    main()
