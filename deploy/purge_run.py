"""Offline, explicit terminal-run retention. Never run alongside the API worker."""
import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat

def purge(state, run_id, apply=False):
    if not re.fullmatch(r"[a-f0-9]{32}",run_id):
        raise ValueError("Invalid run identifier")
    if state.is_symlink() or not state.is_dir() or state.stat().st_uid!=os.getuid() or stat.S_IMODE(state.stat().st_mode)!=0o700:
        raise ValueError("Private service-owned state directory required")
    db_path=state/"runs.sqlite3"
    root=state/"competition-runs"
    target=root/run_id
    if db_path.is_symlink() or not db_path.is_file() or root.is_symlink() or target.is_symlink():
        raise ValueError("Unsafe database or artifact path")
    for private_file in (db_path,db_path.with_name(db_path.name+"-wal"),db_path.with_name(db_path.name+"-shm"),db_path.with_name(db_path.name+"-journal")):
        if private_file.is_symlink() or (private_file.exists() and (not private_file.is_file() or private_file.stat().st_uid!=os.getuid() or private_file.stat().st_nlink!=1 or stat.S_IMODE(private_file.stat().st_mode)&0o077)):
            raise ValueError("Unsafe database file")
    if root.exists() and (not root.is_dir() or root.stat().st_uid!=os.getuid() or stat.S_IMODE(root.stat().st_mode)!=0o700):
        raise ValueError("Private artifact directory required")
    if target.exists() and (not target.is_dir() or target.stat().st_uid!=os.getuid()):
        raise ValueError("Unexpected artifact type")
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ValueError("Symlink-safe deletion is unavailable on this host")
    fd=os.open(state/".codeforge-worker.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with closing(sqlite3.connect(db_path,timeout=2)) as db:
            row=db.execute("SELECT state FROM runs WHERE id=?",(run_id,)).fetchone()
            if row is None:
                raise ValueError("Run not found")
            if json.loads(row[0]).get("status") not in {"completed","failed","cancelled"}:
                raise ValueError("Only terminal runs may be purged")
            if apply:
                # Files first: if interrupted, repeat while the database row still exists.
                if target.exists():
                    shutil.rmtree(target)
                with db:
                    db.execute("PRAGMA secure_delete=ON")
                    db.execute("DELETE FROM runs WHERE id=?",(run_id,))
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return {"runId":run_id,"applied":apply,"scope":"local database and run artifacts only; backups/provider records excluded"}
    finally:
        os.close(fd)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state",type=Path,default=Path("/var/lib/codeforge"))
    parser.add_argument("--run-id",required=True)
    parser.add_argument("--apply",action="store_true",help="Permanently remove selected local run")
    args=parser.parse_args()
    os.umask(0o077)
    try:
        print(json.dumps(purge(args.state,args.run_id,args.apply)))
    except (ValueError,OSError,sqlite3.Error):
        parser.exit(2,"Purge refused: check private state, terminal run and stopped worker.\n")

if __name__=="__main__":
    main()
