"""Authenticated encrypted SQLite backup/restore using the established age CLI."""
import argparse
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import tempfile

from codeforge.operations import backup_database

def private_directory(path):
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid!=os.getuid() or stat.S_IMODE(path.stat().st_mode)!=0o700:
        raise ValueError("A service-owned mode 0700 directory is required")

def private_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_uid!=os.getuid() or path.stat().st_nlink!=1 or stat.S_IMODE(path.stat().st_mode)&0o077:
        raise ValueError("A private regular file is required")

def age(args):
    env={k:v for k,v in os.environ.items() if k in {"PATH","HOME","LANG","LC_ALL"}}
    subprocess.run(["age",*args],env=env,check=True,timeout=300,
                   stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def encrypt(source,destination,recipient):
    if not re.fullmatch(r"age1[0-9a-z]{58}",recipient):
        raise ValueError("Native age X25519 recipient required")
    private_directory(source.parent)
    private_directory(destination.parent)
    private_file(source)
    for suffix in ("-wal","-shm","-journal"):
        sidecar=source.with_name(source.name+suffix)
        if sidecar.exists() or sidecar.is_symlink():
            private_file(sidecar)
    with tempfile.TemporaryDirectory(dir=source.parent) as plain, tempfile.TemporaryDirectory(dir=destination.parent) as encrypted:
        snapshot=backup_database(source,Path(plain)/"snapshot.sqlite3")
        staged=Path(encrypted)/"backup.age"
        staged.touch(mode=0o600)
        age(["-r",recipient,"-o",str(staged),str(snapshot)])
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staged,destination)
    return destination

def restore(source,destination,identity):
    private_directory(source.parent)
    private_directory(destination.parent)
    private_directory(identity.parent)
    private_file(source)
    private_file(identity)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        staged=Path(scratch)/"snapshot.sqlite3"
        staged.touch(mode=0o600)
        age(["-d","-i",str(identity),"-o",str(staged),str(source)])
        # Verify SQLite integrity and schema before publishing a fresh private DB.
        backup_database(staged,destination)
    return destination

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["backup","restore"])
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    parser.add_argument("--recipient")
    parser.add_argument("--identity",type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    try:
        if args.action=="backup" and args.recipient and not args.identity:
            encrypt(args.source.absolute(),args.destination.absolute(),args.recipient)
        elif args.action=="restore" and args.identity and not args.recipient:
            restore(args.source.absolute(),args.destination.absolute(),args.identity.absolute())
        else:
            parser.error("Supply only --recipient for backup or --identity for restore")
    except (OSError,ValueError,sqlite3.Error,subprocess.SubprocessError):
        parser.exit(2,"Encrypted backup operation failed; no existing destination overwritten.\n")
    print("ENCRYPTED_DATABASE_OPERATION_COMPLETE")

if __name__=="__main__":
    main()
