"""Offline encrypted artifact backup; restore only to a new private directory."""
import argparse
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from secure_backup import age, private_directory, private_file

MAX_BYTES=2*1024**3
MAX_ENTRIES=50000

@contextmanager
def worker_lock(state):
    fd=os.open(state/".codeforge-worker.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

def safe_name(name):
    p=PurePosixPath(name)
    if (not p.parts or p.is_absolute() or p.as_posix()!=name or "\\" in name
            or any(x in {".","..",""} or any(ord(c)<32 for c in x) for x in p.parts)):
        raise ValueError("Unsafe archive path")
    if not re.fullmatch(r"[a-f0-9]{32}",p.parts[0]):
        raise ValueError("Unexpected run directory")
    return p

def pack(root,archive):
    total=0
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
        for count,path in enumerate(root.rglob("*"),1):
            if count>MAX_ENTRIES:
                raise ValueError("Artifact entry limit exceeded")
            name=path.relative_to(root).as_posix()
            safe_name(name)
            info=path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
                raise ValueError("Linked or special artifact forbidden")
            with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as src:
                current=os.fstat(src.fileno())
                if not stat.S_ISREG(current.st_mode) or current.st_nlink!=1:
                    raise ValueError("Artifact changed type")
                entry=zipfile.ZipInfo(name)
                entry.create_system=3
                entry.external_attr=(stat.S_IFREG|0o600|(current.st_mode&0o100))<<16
                with z.open(entry,"w",force_zip64=True) as dst:
                    while chunk:=src.read(65536):
                        total+=len(chunk)
                        if total>MAX_BYTES:
                            raise ValueError("Artifact backup exceeds size limit")
                        dst.write(chunk)

def unpack(archive,root):
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist()
        names=[x.filename for x in entries]
        if len(entries)>MAX_ENTRIES or len(set(names))!=len(names) or sum(x.file_size for x in entries)>MAX_BYTES:
            raise ValueError("Invalid archive inventory or size")
        total=0
        for entry in entries:
            name=safe_name(entry.filename)
            mode=entry.external_attr>>16
            if entry.is_dir() or (stat.S_IFMT(mode) not in (0,stat.S_IFREG)) or entry.flag_bits&1:
                raise ValueError("Unsupported archive entry")
            target=root.joinpath(*name.parts)
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with z.open(entry) as src, os.fdopen(os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as dst:
                while chunk:=src.read(65536):
                    total+=len(chunk)
                    if total>MAX_BYTES:
                        raise ValueError("Restored data exceeds size limit")
                    dst.write(chunk)
                os.fchmod(dst.fileno(),0o600|(mode&0o100))

def encrypt(state,destination,recipient):
    if not re.fullmatch(r"age1[0-9a-z]{58}",recipient):
        raise ValueError("Native age X25519 recipient required")
    private_directory(state)
    private_directory(destination.parent)
    root=state/"competition-runs"
    private_directory(root)
    if destination.is_relative_to(root):
        raise ValueError("Backup destination must be outside artifact tree")
    with worker_lock(state), tempfile.TemporaryDirectory(dir=state) as plain, tempfile.TemporaryDirectory(dir=destination.parent) as encrypted:
        archive=Path(plain)/"artifacts.zip"
        pack(root,archive)
        staged=Path(encrypted)/"artifacts.age"
        staged.touch(mode=0o600)
        age(["-r",recipient,"-o",str(staged),str(archive)])
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staged,destination)
    return destination

def restore(source,destination,identity):
    for parent in (source.parent,destination.parent,identity.parent):
        private_directory(parent)
    private_file(source)
    private_file(identity)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Restore requires a new destination")
    if source.stat().st_size>MAX_BYTES+64*1024**2:
        raise ValueError("Encrypted archive exceeds size limit")
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        archive=Path(scratch)/"artifacts.zip"
        archive.touch(mode=0o600)
        age(["-d","-i",str(identity),"-o",str(archive),str(source)])
        if archive.stat().st_size>MAX_BYTES+64*1024**2:
            raise ValueError("Archive exceeds size limit")
        staged=Path(scratch)/"restored"
        staged.mkdir(mode=0o700)
        unpack(archive,staged)
        # Exclusive directory creation prevents replacing existing evidence.
        destination.mkdir(mode=0o700)
        try:
            for child in staged.iterdir():
                child.rename(destination/child.name)
        except BaseException:
            shutil.rmtree(destination)
            raise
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
    except (ValueError,OSError,zipfile.BadZipFile,subprocess.SubprocessError):
        parser.exit(2,"Artifact backup operation refused or failed.\n")
    print("ENCRYPTED_ARTIFACT_OPERATION_COMPLETE")

if __name__=="__main__":
    main()
