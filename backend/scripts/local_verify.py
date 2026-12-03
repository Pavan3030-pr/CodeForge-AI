"""One-command, credential-free Harbor host verification.

Never changes the global Docker context, stops other containers, deletes
existing output, modifies Harbor's policy, or executes live inference.
"""
import argparse
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

BACKEND = Path(__file__).resolve().parents[1]
# A nominal 4 GiB VM can reserve memory for the kernel and firmware.
# Admission floor for dedicated serial execution, not a performance guarantee.
MIN_USABLE_MEMORY = 3584 * 1024**2
IMAGE = "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
HARBOR_PROBE = (
    "from harbor.environments.docker.docker import DockerEnvironment; "
    "raise SystemExit(0 if DockerEnvironment._egress_control_kernel_support() else 1)"
)
NAMESPACE_PROBE = (
    "import socket, os; "
    "assert {name for _,name in socket.if_nameindex()} == {'lo'}, 'unexpected network interface'; "
    "assert not os.path.exists('/var/run/docker.sock'), 'unexpected Docker socket'; "
    "print('DOCKER_OFFLINE_NAMESPACE_VERIFIED')"
)


class VerificationError(RuntimeError):
    pass


def isolated_env(context):
    # Do not pass any API keys or ambient Docker endpoint overrides. The
    # explicit context is inherited by every Docker/Harbor subprocess.
    names = {"PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM", "TMPDIR",
             "TMP", "TEMP", "XDG_CONFIG_HOME", "VIRTUAL_ENV"}
    env = {k: v for k, v in os.environ.items() if k in names}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", os.defpath)
    if context:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", context):
            raise VerificationError("Invalid Docker context name.")
        env["DOCKER_CONTEXT"] = context
    return env


def checked(args, env, timeout, label):
    try:
        result = subprocess.run(args, cwd=BACKEND, env=env, capture_output=True,
                                text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise VerificationError(label + " could not complete. Check the selected Docker runtime.") from None
    if result.returncode:
        raise VerificationError(label + " failed. " + result.stderr.strip()[-1600:])
    return result.stdout.strip()


def preflight(context, env, *, require_empty):
    try:
        installed = version("harbor")
    except PackageNotFoundError:
        raise VerificationError("Install the repository's locked Harbor dependencies in .venv.") from None
    if installed != "0.25.0":
        raise VerificationError("Harbor 0.25.0 is required; do not downgrade or edit the installed package.")
    actual = checked(["docker", "context", "show"], env, 15, "Docker context lookup")
    if context and actual != context:
        raise VerificationError("Docker did not select the explicitly requested context.")
    info = json.loads(checked(["docker", "info", "--format", "{{json .}}"],
                              env, 30, "Docker daemon readiness"))
    if info.get("OSType") != "linux":
        raise VerificationError("The selected Docker engine must run Linux containers.")
    if info.get("NCPU", 0) < 2 or info.get("MemTotal", 0) < MIN_USABLE_MEMORY:
        raise VerificationError("Allocate at least 2 CPUs and 3584 MiB of usable memory (nominal 4 GiB or larger) to this Docker runtime.")
    checked(["docker", "compose", "version"], env, 15, "Docker Compose")
    if require_empty and checked(["docker", "ps", "-q"], env, 15, "Active-container inventory"):
        raise VerificationError("The selected context has running containers. Use a dedicated runtime; "
                                "CodeForge will not stop or remove unrelated projects.")
    print("DOCKER_CONTEXT_VERIFIED", actual, info.get("Architecture", "unknown"), flush=True)

    # Ask the exact pinned Harbor implementation whether the engine kernel
    # supports its required network policy. No monkeypatches or policy override.
    try:
        checked([sys.executable, "-c", HARBOR_PROBE], env, 90, "Harbor network capability probe")
    except VerificationError:
        raise VerificationError(
            "Harbor 0.25.0 cannot establish its required no-network capability on this engine. "
            "On macOS, use a dedicated compatible runtime such as OrbStack, or a Linux Docker host. "
            "No baseline tests were started and no isolation setting was weakened."
        ) from None
    print("HARBOR_NETWORK_CAPABILITY_VERIFIED", flush=True)

    # Separately exercise actual native no-network isolation with the exact
    # competition base image. This is not a substitute for full Harbor trials.
    output = checked(["docker", "run", "--rm", "--network", "none",
                      "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                      "--memory", "256m", "--pids-limit", "64", IMAGE,
                      "python", "-c", NAMESPACE_PROBE], env, 240, "Pinned offline container probe")
    if output != "DOCKER_OFFLINE_NAMESPACE_VERIFIED":
        raise VerificationError("Offline container did not return its expected verification marker.")
    print(output, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", help="Use this Docker context for this invocation only.")
    parser.add_argument("--probe-only", action="store_true", help="Stop after Docker and Harbor capability checks.")
    args = parser.parse_args()
    if platform.system() == "Darwin" and not args.context:
        parser.error("macOS requires an explicit dedicated Docker context, e.g. --context orbstack")
    if sys.version_info[:2] != (3, 12):
        parser.error("Run using the project's Python 3.12 virtual environment.")
    try:
        env = isolated_env(args.context)
        preflight(args.context, env, require_empty=bool(args.context))
        if args.probe_only:
            print("HOST_PROBE_PASSED; full Harbor trials not executed", flush=True)
            return 0
        parent = BACKEND / "work" / "local-verification"
        parent.mkdir(parents=True, exist_ok=True)
        run = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
        env["CODEFORGE_SMOKE_OUT"] = str(run / "competition-smoke")
        print("EVIDENCE_DIRECTORY", run, flush=True)
        with (run / "smoke.log").open("w") as log:
            proc = subprocess.Popen([sys.executable, "-u", "scripts/harbor_smoke.py"],
                                    cwd=BACKEND, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            try:
                for line in proc.stdout:
                    print(line, end="", flush=True)
                    log.write(line)
                    log.flush()
                status = proc.wait()
            except KeyboardInterrupt:
                proc.terminate()
                proc.wait()
                raise
            finally:
                proc.stdout.close()
        if status:
            print("LOCAL_HARBOR_FAILED; retained log:", run / "smoke.log", flush=True)
            return status
        print("LOCAL_HARBOR_VERIFIED; deterministic fixture only; no model calls", flush=True)
        return 0
    except (VerificationError, ValueError, OSError) as exc:
        print("LOCAL_HOST_BLOCKED:", str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
