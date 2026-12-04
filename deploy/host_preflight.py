"""Read-only local host preflight. Run as the CodeForge service account."""
import argparse
import importlib.metadata
import grp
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



# M12: an explicitly privileged, read-only deployed-host audit. Do not inspect
# Environment, command lines, nginx -T, or file contents (they may hold secrets).
RUNTIME_PROPERTIES = {
    "ActiveState": "active", "User": "codeforge", "Group": "codeforge",
    "NoNewPrivileges": "yes", "ProtectSystem": "strict", "ProtectHome": "yes",
    "UMask": "0077",
}


def root_file(path, modes, gid=None):
    try:
        info = path.lstat()
        return (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and
                info.st_nlink == 1 and stat.S_IMODE(info.st_mode) in modes and
                (gid is None or info.st_gid == gid))
    except OSError:
        return False


def root_directory(path):
    try:
        info = path.lstat()
        return (stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and
                not stat.S_IMODE(info.st_mode) & 0o022)
    except OSError:
        return False


def audit_output(args):
    try:
        result = subprocess.run(args, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                                          "LC_ALL": "C"},
                                capture_output=True, text=True, timeout=5)
        return result.stdout if result.returncode == 0 and len(result.stdout) <= 256 * 1024 else None
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None


def listener_checks(output):
    failed = {"loopbackApiOnly": False, "noDockerTcpListener": False}
    if output is None:
        return failed
    api = []
    docker = False
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] != "LISTEN":
            return failed
        host, sep, port = fields[3].rpartition(":")
        if not sep or not host or not port.isascii() or not port.isdigit():
            return failed
        number = int(port)
        if not 1 <= number <= 65535:
            return failed
        if number == 8000:
            api.append(host)
        if number in (2375, 2376):
            docker = True
    return {"loopbackApiOnly": bool(api) and all(addr == "127.0.0.1" for addr in api),
            "noDockerTcpListener": not docker}


def unit_checks(output):
    if output is None:
        return False
    values = {}
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key in values or key not in RUNTIME_PROPERTIES:
            return False
        values[key] = value
    return values == RUNTIME_PROPERTIES


def runtime_security(config=Path("/etc/codeforge"), nginx_group="www-data"):
    # Fail closed without root: an unprivileged process cannot attest these
    # root-owned files. Only fixed booleans are emitted, never command output.
    names = ("rootAudit", "privateConfigDirectory", "backendEnvironmentPrivate",
             "backendAuthorizationPrivate", "gatewayPasswordFilePrivate",
             "loopbackApiOnly", "noDockerTcpListener", "effectiveServiceHardening")
    checks = dict.fromkeys(names, False)
    if platform.system() == "Linux" and os.geteuid() == 0:
        checks["rootAudit"] = True
        checks["privateConfigDirectory"] = root_directory(config)
        if checks["privateConfigDirectory"]:
            checks["backendEnvironmentPrivate"] = root_file(config / "backend.env", {0o600})
            checks["backendAuthorizationPrivate"] = root_file(config / "backend-authorization.conf", {0o600})
            try:
                gid = grp.getgrnam(nginx_group).gr_gid
            except KeyError:
                gid = None
            checks["gatewayPasswordFilePrivate"] = gid is not None and root_file(
                config / "operators.htpasswd", {0o640}, gid)
        checks.update(listener_checks(audit_output(["ss", "-H", "-ltn"])))
        properties = ["--property=" + name for name in RUNTIME_PROPERTIES]
        checks["effectiveServiceHardening"] = unit_checks(audit_output(
            ["systemctl", "show", "codeforge.service", *properties]))
    return {"runtimeSecurityPassed": all(checks.values()), "checks": checks,
            "externalChecks": {name: "not_verified" for name in (
                "diskEncryption", "firewallIngress", "publicTls", "dockerHostIsolation",
                "offHostBackupRetention", "externalPenetrationTest")},
            "scope": "local deployed-host controls only; no credentials read or inference performed"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("/var/lib/codeforge"))
    parser.add_argument("--require-provider", action="store_true")
    parser.add_argument("--require-security", action="store_true",help="Require local private-state and backup-tool checks; external controls remain unverified")
    parser.add_argument("--runtime-security-only", action="store_true", help="Read-only root audit of the active service, listeners and credential file metadata")
    parser.add_argument("--nginx-group", default="www-data", help="Expected gateway password-file group for the runtime audit")
    args = parser.parse_args()
    if args.runtime_security_only:
        report = runtime_security(nginx_group=args.nginx_group)
        print(json.dumps(report, indent=2))
        raise SystemExit(0 if report["runtimeSecurityPassed"] else 1)
    report = inspect(args.state)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["hostReady"] and (report["providerConfigured"] or not args.require_provider) and (report["security"]["localChecksPassed"] or not args.require_security) else 1)
