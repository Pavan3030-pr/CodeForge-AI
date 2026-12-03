"""Read-only local host preflight. Run as the CodeForge service account."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import sys

GIB = 1024**3
# Match the local verification admission floor for a nominal 4 GiB VM.
MIN_USABLE_MEMORY = 3584 * 1024**2


def command(args):
    # No provider credentials inherited by Docker or other subprocesses.
    env = {k: v for k, v in os.environ.items()
           if k in {"PATH", "HOME", "USER", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
                    "DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT"}}
    try:
        return subprocess.run(args, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def memory_bytes():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def package_version(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return ""


def storage(path):
    try:
        return path.is_dir() and not path.is_symlink() and os.access(path, os.W_OK) and shutil.disk_usage(path).free >= 20 * GIB
    except OSError:
        return False


def private_state(state):
    try:
        info=state.stat()
        if state.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
            return False
        root=state/"competition-runs"
        if root.is_symlink():
            return False
        if root.exists():
            info=root.stat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
                return False
        for name in ("runs.sqlite3","runs.sqlite3-wal","runs.sqlite3-shm","runs.sqlite3-journal"):
            path=state/name
            if path.is_symlink():
                return False
            if path.exists():
                info=path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or stat.S_IMODE(info.st_mode)&0o077:
                    return False
        return True
    except OSError:
        return False

def security_preflight(state):
    checks={"privateState":private_state(state),
            "encryptedBackupTools":all(shutil.which(name) is not None for name in ("age","age-keygen"))}
    return {"localChecksPassed":all(checks.values()),"checks":checks,
            "externalChecks":{name:"not_verified" for name in (
                "diskEncryption","firewallIngress","publicTls","dockerHostIsolation",
                "offHostBackupRetention","externalPenetrationTest")},
            "scope":"local prerequisites only; no production security certification"}

def inspect(state):
    architecture = platform.machine()
    memory = memory_bytes()
    checks = {
        "linux": platform.system() == "Linux",
        "supportedArchitecture": architecture in {"x86_64", "aarch64"},
        "python312": sys.version_info[:2] == (3, 12),
        "cpuAtLeast2": (os.cpu_count() or 0) >= 2,
        "memoryAtLeast3584MiB": memory >= MIN_USABLE_MEMORY,
        "stateWritableAnd20GiBFree": storage(state),
        "git": shutil.which("git") is not None,
        "dockerDaemon": command(["docker", "info"]),
        "dockerCompose": command(["docker", "compose", "version"]),
        "harbor0250": package_version("harbor") == "0.25.0" and shutil.which("harbor") is not None,
    }
    # Configuration only; no provider request, key value, or endpoint printed.
    try:
        from codeforge.provider import ChatProvider
        ChatProvider.from_env()
        configured = True
    except (ImportError, RuntimeError, ValueError):
        configured = False
    return {"hostReady": all(checks.values()), "checks": checks,
            "architecture": architecture, "providerConfigured": configured,
            "usableMemoryBytes": memory, "minimumUsableMemoryBytes": MIN_USABLE_MEMORY,
            "security":security_preflight(state),
            "providerConnectivity": "not_checked",
            "scope": "host prerequisites only; ARM image compatibility and actual Harbor trials not verified"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("/var/lib/codeforge"))
    parser.add_argument("--require-provider", action="store_true")
    parser.add_argument("--require-security", action="store_true",help="Require local private-state and backup-tool checks; external controls remain unverified")
    args = parser.parse_args()
    report = inspect(args.state)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["hostReady"] and (report["providerConfigured"] or not args.require_provider) and (report["security"]["localChecksPassed"] or not args.require_security) else 1)
