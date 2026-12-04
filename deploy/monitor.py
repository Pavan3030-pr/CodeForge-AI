"""Credential-free bounded host monitoring. Never execute a task or send model requests."""
import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from secure_backup import private_directory, private_file
from host_preflight import private_state

HISTORY_LIMIT = 288
MAX_HISTORY_BYTES = 512 * 1024
MIN_DISK_BYTES = 10 * 1024**3
MIN_AVAILABLE_MEMORY = 256 * 1024**2
STATUSES = ("queued", "running", "completed", "failed", "cancelled")


def service_active(name):
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", name],
                              env={"PATH": os.defpath}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def available_memory():
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def recent_runs(state, now):
    path = state / "runs.sqlite3"
    private_file(path)
    counts = dict.fromkeys(STATUSES, 0)
    stale = 0
    # Read-only sample; no Store startup/recovery and no writes to run rows.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        for (raw,) in db.execute("SELECT state FROM runs ORDER BY rowid DESC LIMIT 200"):
            item = json.loads(raw)
            status = item["status"]
            if status not in counts:
                raise ValueError("Unknown run state")
            counts[status] += 1
            if status in ("queued", "running"):
                updated = datetime.fromisoformat(item["updatedAt"])
                if updated.tzinfo is None:
                    raise ValueError("Unqualified run time")
                stale += int(now - updated > timedelta(hours=3))
    return counts, stale


def sample(state, now=None, service=service_active, memory=available_memory, disk=shutil.disk_usage):
    now = now or datetime.now(timezone.utc)
    checks = {"privateState": private_state(state)}
    counts = None
    stale = None
    free = None
    available = memory()
    checks["memoryHeadroom"] = available is not None and available >= MIN_AVAILABLE_MEMORY
    try:
        free = disk(state).free
    except OSError:
        pass
    checks["diskHeadroom"] = free is not None and free >= MIN_DISK_BYTES
    for name in ("codeforge", "nginx", "docker"):
        checks[name + "Service"] = service(name + ".service")
    try:
        if not checks["privateState"]:
            raise ValueError("Unsafe state")
        counts, stale = recent_runs(state, now)
        checks["databaseReadable"] = True
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
        checks["databaseReadable"] = False
    checks["noStaleRecentRuns"] = stale == 0
    return {"schemaVersion": 1, "at": now.isoformat(), "healthy": all(checks.values()),
            "checks": checks, "freeDiskBytes": free, "availableMemoryBytes": available,
            "recentRunCounts": counts, "staleRecentRuns": stale,
            "scope": "Local service/resource and latest 200 run records only; no public HTTPS, provider connectivity or live execution verification."}


def record_sample(state, **kwargs):
    state = state.absolute()
    private_directory(state)
    folder = state / "monitor"
    folder.mkdir(mode=0o700, exist_ok=True)
    private_directory(folder)
    lock = folder / "monitor.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        private_file(lock)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = folder / "history.json"
        history = []
        if path.exists() or path.is_symlink():
            private_file(path)
            with path.open("rb") as stream:
                raw = stream.read(MAX_HISTORY_BYTES + 1)
            if len(raw) > MAX_HISTORY_BYTES:
                raise ValueError("Monitoring history exceeds limit")
            history = json.loads(raw)
            if (not isinstance(history, list) or len(history) > HISTORY_LIMIT
                    or any(not isinstance(row, dict) or type(row.get("healthy")) is not bool for row in history)):
                raise ValueError("Invalid monitoring history")
        result = sample(state, **kwargs)
        previous = history[-1]["healthy"] if history else None
        result["transition"] = ("recovered" if previous is False and result["healthy"]
                                else "degraded" if previous is not False and not result["healthy"]
                                else "unchanged")
        history = (history + [result])[-HISTORY_LIMIT:]
        encoded = json.dumps(history, separators=(",", ":"), allow_nan=False).encode()
        if len(encoded) > MAX_HISTORY_BYTES:
            raise ValueError("Monitoring history exceeds limit")
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / "history.json"
            with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            staged.replace(path)
            directory_fd = os.open(folder, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        return result
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path("/var/lib/codeforge"))
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = record_sample(args.state)
        print(json.dumps(result, separators=(",", ":")))
        return 0 if result["healthy"] else 2
    except (OSError, ValueError, TypeError):
        print("MONITOR_SAMPLE_FAILED")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
