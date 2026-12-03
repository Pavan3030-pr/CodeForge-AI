"""Competition source lock and native Click test environment."""
import json
import os
import subprocess
import uuid
from .process import execute, cancellation_scope
from pathlib import Path

REPOSITORY = "https://github.com/pallets/click"
COMMIT = "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"
TAG = "8.5.1"
LICENSE = "BSD-3-Clause"
HARBOR_VERSION = "0.25.0"
IMAGE = "codeforge-click:8.5.1"

DOCKERFILE = f"""FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates less && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git init && git remote add origin {REPOSITORY} && git fetch --depth=1 origin {COMMIT} && git checkout --detach FETCH_HEAD && test "$(git rev-parse HEAD)" = "{COMMIT}"
RUN python -m pip install --no-cache-dir flit_core==3.12.0 pytest==9.0.2 pluggy==1.6.0 iniconfig==2.3.0 packaging==26.0 pygments==2.20.0 && python -m pip install --no-build-isolation --no-deps -e .
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
"""

def command(args, *, cwd=None, timeout=180, log=None):
    # Never use a shell or interpolate model-generated text into commands.
    env = {k:v for k,v in os.environ.items() if k in {
        "PATH","HOME","USER","TMPDIR","TEMP","TMP","DOCKER_HOST","DOCKER_CONTEXT",
        "XDG_CONFIG_HOME","SYSTEMROOT","LANG","LC_ALL","VIRTUAL_ENV","TERM"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    return execute(args,cwd=cwd,env=env,timeout=timeout,log=log)

def checked(args, **kwargs):
    result = command(args, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed (exit {result.returncode}); see execution log")
    return result.stdout.strip()

def verify_clone(path: Path):
    path = path.resolve()
    origin = checked(["git","remote","get-url","origin"], cwd=path)
    if origin.rstrip("/").removesuffix(".git") != REPOSITORY:
        raise ValueError("Only the official Click source is permitted")
    if checked(["git","rev-parse","HEAD"], cwd=path) != COMMIT:
        raise ValueError("Wrong baseline commit")
    if checked(["git","status","--porcelain","--untracked-files=all"], cwd=path):
        raise ValueError("Source worktree must be clean")
    return path

def prepare_clone(path: Path, budget=None):
    def clone_step(args):
        return checked(args,cwd=path,timeout=budget.seconds(180) if budget else 180)
    if not path.exists():
        path.mkdir(parents=True)
        clone_step(["git","init"])
        clone_step(["git","remote","add","origin",REPOSITORY])
        clone_step(["git","fetch","--depth=1","origin",COMMIT])
        clone_step(["git","checkout","--detach","FETCH_HEAD"])
    if budget:
        budget.seconds()
    return verify_clone(path)

def read_marker(text, marker="CODEFORGE_PYTEST "):
    records = [json.loads(line[len(marker):]) for line in text.splitlines() if line.startswith(marker)]
    if len(records) != 1:
        raise ValueError("Missing or ambiguous pytest evidence")
    return records[0]

def run_baseline(root: Path, out: Path, budget=None):
    from .packaging import RUNNER
    verify_clone(root)
    out.mkdir(parents=True, exist_ok=True)
    context = out / "baseline-environment"
    context.mkdir(exist_ok=True)
    (context/"Dockerfile").write_text(DOCKERFILE)
    checked(["docker","build","-t",IMAGE,str(context)], timeout=budget.seconds(600) if budget else 600, log=out/"baseline-build.log")
    script = out/"baseline-runner.py"
    script.write_text(RUNNER)
    # The root container drops DAC_OVERRIDE and DAC_READ_SEARCH. Under the
    # production service umask (0077), the service-owned bind mount would be
    # unreadable. Only this public, static runner needs container read access;
    # its parent state directories and all private evidence retain their modes.
    script.chmod(0o644)
    name="codeforge-baseline-"+uuid.uuid4().hex
    try:
        result = command(["docker","run","--name",name,"--rm","--network","none","--memory","2g","--cpus","2",
                      "--cap-drop","ALL","--security-opt","no-new-privileges","--pids-limit","256",
                      "--mount",f"type=bind,source={script.resolve()},target=/runner.py,readonly",
                      IMAGE,"python","/runner.py","tests"], timeout=budget.seconds(300) if budget else 300,log=out/"baseline-tests.log")
    finally:
        # Only the randomly named baseline container, never other workloads.
        with cancellation_scope(None):
            command(["docker","rm","-f",name],timeout=15)
    record = read_marker(result.stdout)
    (out/"baseline-observed.json").write_text(json.dumps({"commit":COMMIT,"repository":REPOSITORY,**record},indent=2))
    print(f"Click baseline: {len(record['passed'])} passed, {len(record['failed'])} failed, {len(record['skipped'])} skipped/expected failures",flush=True)
    if result.returncode or record["exit"] != 0 or not record["ids"] or record["failed"] or record["invalid"] or not record["passed"] or set(record["passed"]) | set(record["skipped"]) != set(record["ids"]):
        raise RuntimeError("Pinned baseline did not pass its native pytest suite")
    (out/"baseline.json").write_text(json.dumps({"commit":COMMIT,"repository":REPOSITORY,**record},indent=2))
    return record
