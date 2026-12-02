"""Read-only local host preflight. Run as the CodeForge service account."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

GIB = 1024**3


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


def inspect(state):
    architecture = platform.machine()
    checks = {
        "linux": platform.system() == "Linux",
        "supportedArchitecture": architecture in {"x86_64", "aarch64"},
        "python312": sys.version_info[:2] == (3, 12),
        "cpuAtLeast2": (os.cpu_count() or 0) >= 2,
        "memoryAtLeast4GiB": memory_bytes() >= 4 * GIB,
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
            "providerConnectivity": "not_checked",
            "scope": "host prerequisites only; ARM image compatibility and actual Harbor trials not verified"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("/var/lib/codeforge"))
    parser.add_argument("--require-provider", action="store_true")
    args = parser.parse_args()
    report = inspect(args.state)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["hostReady"] and (report["providerConfigured"] or not args.require_provider) else 1)
