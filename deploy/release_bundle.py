"""Build and verify a credential-free deployment archive for one Git revision."""
import argparse
import hashlib
import json
import os
import shutil
import stat
from pathlib import Path, PurePosixPath
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("README.md", "backend/codeforge", "backend/pyproject.toml",
           "backend/requirements-harbor.lock", "backend/scripts/backup_database.py",
           "backend/scripts/replay_universal.py", "backend/scripts/curate_dataset.py", "backend/scripts/benchmark_universal.py",
           "backend/sandbox/Dockerfile", "backend/sandbox/runner.py",
           "backend/sandbox/adapters/Dockerfile", "backend/sandbox/adapters/runner.py",
           "deploy/README.md", "deploy/backend.env.example", "deploy/start_backend.py",
           "deploy/systemd/codeforge.service", "deploy/monitor.py", "deploy/restore_drill.py", "deploy/systemd/codeforge-monitor.service", "deploy/systemd/codeforge-monitor.timer", "deploy/nginx/codeforge.conf.example",
           "deploy/host_preflight.py", "deploy/release_bundle.py", "deploy/purge_run.py", "deploy/secure_backup.py", "deploy/artifact_backup.py", "deploy/verify_deployment.py")
MANIFEST = "release-manifest.json"
MAX_BYTES = 100 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def allowed(name):
    if not isinstance(name, str):
        return False
    p = PurePosixPath(name)
    return (not p.is_absolute() and p.as_posix() == name and "\\" not in name
            and all(part not in {"", ".", ".."} and not part.startswith(".") for part in p.parts)
            and (name in SOURCES or name.startswith("backend/codeforge/") and name.endswith(".py")
                 or name.startswith("frontend/dist/")))


def verify(archive):
    with ZipFile(archive) as z:
        items = z.infolist()
        names = [i.filename for i in items]
        if (len(names) != len(set(names)) or MANIFEST not in names or len(items)>10000
                or sum(i.file_size for i in items) > MAX_BYTES
                or any(i.is_dir() or stat.S_IFMT(i.external_attr >> 16) not in (0,stat.S_IFREG) for i in items)):
            raise ValueError("Invalid archive inventory or size")
        manifest = json.loads(z.read(MANIFEST))
        if manifest.get("schema") != 1 or not re.fullmatch(r"[a-f0-9]{40}", manifest.get("commit", "")):
            raise ValueError("Invalid release identity")
        files = manifest["files"]
        if not isinstance(files, dict) or set(files) != set(names) - {MANIFEST}:
            raise ValueError("Archive manifest mismatch")
        required = {"backend/codeforge/api.py", "backend/requirements-harbor.lock",
                    "backend/scripts/replay_universal.py", "backend/scripts/curate_dataset.py", "backend/scripts/benchmark_universal.py",
                    "backend/sandbox/Dockerfile", "backend/sandbox/runner.py",
                    "backend/sandbox/adapters/Dockerfile", "backend/sandbox/adapters/runner.py",
                    "deploy/start_backend.py", "deploy/host_preflight.py", "deploy/purge_run.py", "deploy/secure_backup.py",
                    "deploy/artifact_backup.py", "deploy/verify_deployment.py",
                    "deploy/systemd/codeforge.service", "deploy/monitor.py", "deploy/restore_drill.py", "deploy/systemd/codeforge-monitor.service", "deploy/systemd/codeforge-monitor.timer", "deploy/nginx/codeforge.conf.example",
                    "frontend/dist/index.html"}
        if not required <= set(files):
            raise ValueError("Required deployment files missing")
        for name, expected in files.items():
            if not allowed(name) or digest(z.read(name)) != expected:
                raise ValueError("Invalid path or file checksum")
        if not b'data-prerendered="landing"' in z.read("frontend/dist/index.html"):
            raise ValueError("Production prerendered frontend missing")
        return manifest


def verify_staged(target, manifest):
    """Verify a fresh, uninstalled staged release against the archive manifest."""
    target = Path(target)
    root_info = target.lstat()
    if not stat.S_ISDIR(root_info.st_mode) or root_info.st_mode & 0o022:
        raise ValueError("Unsafe staged release directory")
    expected = set(manifest["files"]) | {MANIFEST}
    observed = set()
    for path in target.rglob("*"):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            if info.st_mode & 0o022:
                raise ValueError("Writable staged directory")
            continue
        name = path.relative_to(target).as_posix()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_mode & 0o022 or name not in expected):
            raise ValueError("Unexpected staged release entry")
        observed.add(name)
        if name == MANIFEST:
            if json.loads(path.read_bytes()) != manifest:
                raise ValueError("Staged manifest mismatch")
        elif digest(path.read_bytes()) != manifest["files"][name]:
            raise ValueError("Staged file checksum mismatch")
    if observed != expected:
        raise ValueError("Missing staged release file")
    return manifest


def stage(archive, releases, expected_commit):
    """Extract only a verified revision into a new, operator-controlled directory.

    Never activate a release, change a service, or overwrite an existing path.
    The release parent must be trusted and owned by the invoking operator.
    """
    if not re.fullmatch(r"[a-f0-9]{40}",expected_commit):
        raise ValueError("Expected full release commit SHA")
    releases=Path(releases)
    info=releases.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
        raise ValueError("Release parent must be operator-owned and not group/world writable")
    target=releases/expected_commit
    # Verify from the same open file handle used for extraction. Recheck each
    # extracted entry against the verified manifest rather than using extractall.
    with open(archive,"rb") as source:
        manifest=verify(source)
        if manifest["commit"]!=expected_commit:
            raise ValueError("Unexpected release commit")
        target.mkdir(mode=0o755)
        try:
            with ZipFile(source) as z:
                if set(z.namelist())!=set(manifest["files"])|{MANIFEST} or len(z.namelist())!=len(manifest["files"])+1:
                    raise ValueError("Archive changed during staging")
                for name,expected in manifest["files"].items():
                    data=z.read(name)
                    if not allowed(name) or digest(data)!=expected:
                        raise ValueError("Archive changed during staging")
                    path=target/name
                    path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
                    with path.open("xb") as stream:
                        stream.write(data)
                    path.chmod(0o644)
                with (target/MANIFEST).open("x") as stream:
                    json.dump(manifest,stream,sort_keys=True,indent=2)
            for path in target.rglob("*"):
                if path.is_dir():
                    path.chmod(0o755)
            target.chmod(0o755)
            verify_staged(target, manifest)
        except BaseException:
            shutil.rmtree(target)
            raise
    return manifest

def build(archive):
    commit = git("rev-parse", "HEAD").decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Invalid checkout revision")
    if git("status", "--porcelain", "--untracked-files=no").strip():
        raise ValueError("Tracked checkout has modifications")
    files = {}
    for raw in git("ls-tree", "-r", "-z", "HEAD", "--", *SOURCES).split(b"\0"):
        if not raw:
            continue
        metadata, name = raw.decode().split("\t", 1)
        mode, kind, sha = metadata.split()
        if mode != "100644" and mode != "100755":
            raise ValueError("Unexpected source file mode")
        if kind != "blob" or not allowed(name):
            raise ValueError("Unexpected release source")
        files[name] = git("cat-file", "blob", sha)
    dist = ROOT / "frontend/dist"
    if not dist.is_dir() or dist.is_symlink():
        raise ValueError("Build production frontend first")
    for p in sorted(dist.rglob("*")):
        if p.is_symlink() or not (p.is_dir() or p.is_file()):
            raise ValueError("Invalid frontend build entry")
        if p.is_file():
            name = p.relative_to(ROOT).as_posix()
            if not allowed(name):
                raise ValueError("Invalid frontend asset path")
            files[name] = p.read_bytes()
    manifest = {"schema": 1, "commit": commit, "scope": "deployment files only; no live evidence",
                "files": {name: digest(data) for name, data in sorted(files.items())}}
    files[MANIFEST] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    archive = Path(archive)
    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "x", compression=ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    verify(archive)
    with archive.with_suffix(archive.suffix + ".sha256").open("x") as stream:
        stream.write(digest(archive.read_bytes()) + "  " + archive.name + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "verify", "stage"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--releases",type=Path)
    parser.add_argument("--commit")
    args = parser.parse_args()
    if args.action=="stage":
        if args.releases is None or args.commit is None:
            parser.error("stage requires --releases and --commit")
        result=stage(args.archive,args.releases,args.commit)
    else:
        result = (build if args.action == "build" else verify)(args.archive)
    print("RELEASE_BUNDLE_VERIFIED", result["commit"], len(result["files"]), "files")
