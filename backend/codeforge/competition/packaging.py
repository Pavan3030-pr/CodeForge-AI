"""Generate Harbor 0.25 task packages without exposing tests or solutions in build context."""
import ast
import hashlib
import json
import re
from pathlib import Path
from .baseline import COMMIT, REPOSITORY, LICENSE, DOCKERFILE, checked, verify_clone
from .policy import check_feature_source, check_source_change

RUNNER = r'''import json
import sys
import pytest

class Capture:
    def __init__(self):
        self.ids = []
        self.passed = set()
        self.failed = set()
        self.invalid = set()
        self.skipped = set()
        self.nonassertion = set()

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if report.when == "call" and report.failed and call.excinfo is not None:
            exc = call.excinfo.value
            expected = isinstance(exc, AssertionError) or (isinstance(exc, pytest.fail.Exception) and str(exc).startswith(("DID NOT RAISE", "DID NOT WARN")))
            if not expected:
                self.nonassertion.add(item.nodeid)

    def pytest_collection_finish(self, session):
        self.ids = [x.nodeid for x in session.items]

    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
            self.passed.add(report.nodeid)
        elif report.when == "call" and report.failed and not hasattr(report, "wasxfail"):
            self.failed.add(report.nodeid)
        elif report.skipped:
            self.skipped.add(report.nodeid)
        elif report.failed or hasattr(report, "wasxfail"):
            self.invalid.add(report.nodeid)

capture = Capture()
code = pytest.main(["-q", "--tb=short", *sys.argv[1:]], plugins=[capture])
print("CODEFORGE_PYTEST " + json.dumps({
    "exit": int(code), "ids": capture.ids, "passed": sorted(capture.passed),
    "failed": sorted(capture.failed), "skipped": sorted(capture.skipped), "invalid": sorted(capture.invalid), "nonassertion": sorted(capture.nonassertion)}), flush=True)
sys.exit(int(code))
'''

VERIFIER = r'''import json
import subprocess
from pathlib import Path

logs = Path("/logs/verifier")
logs.mkdir(parents=True, exist_ok=True)
def execute(name, target):
    p = subprocess.run(["python", "/tests/run_pytest.py", target], cwd="/app",
                       capture_output=True, text=True, timeout=180)
    (logs / (name + ".log")).write_text(p.stdout + "\n" + p.stderr)
    records = [json.loads(x.split(" ",1)[1]) for x in p.stdout.splitlines() if x.startswith("CODEFORGE_PYTEST ")]
    if len(records) != 1:
        raise RuntimeError("Missing pytest execution record")
    rec = records[0]
    expected = json.loads(Path("/tests/" + name + ".json").read_text())
    skipped = json.loads(Path("/tests/baseline_skipped.json").read_text()) if name == "pass_to_pass" else []
    if name == "fail_to_pass":
        for key in ("ids","passed","failed","skipped","invalid","nonassertion"):
            rec[key] = ["test_feature.py::" + x.split("::",1)[-1] for x in rec[key]]
    if (p.returncode != rec["exit"] or rec["exit"] not in (0,1) or
        set(rec["ids"]) != set(expected) | set(skipped) or rec["invalid"] or set(rec["skipped"]) != set(skipped) or
        set(rec["passed"]) & set(rec["failed"]) or
        set(rec["passed"]) | set(rec["failed"]) != set(expected)):
        raise RuntimeError("Collection, execution or infrastructure failure")
    if name == "fail_to_pass" and rec["nonassertion"]:
        raise RuntimeError("Feature tests failed for non-assertion reasons")
    return rec

regression = execute("pass_to_pass", "tests")
feature = execute("fail_to_pass", "/tests/test_feature.py")
reward = 0.0 if regression["failed"] else len(feature["passed"]) / len(feature["ids"])
evidence = {"regression": regression, "feature": feature, "reward": reward}
(logs/"codeforge-evidence.json").write_text(json.dumps(evidence))
print("CODEFORGE_HARBOR " + json.dumps(evidence), flush=True)
(logs/"reward.txt").write_text(str(reward))
'''

def feature_ids(code: str):
    tree = check_feature_source(code)
    names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
    if not 2 <= len(names) <= 20 or len(set(names)) != len(names):
        raise ValueError("Provide 2–20 distinct top-level pytest test functions")
    # Deliberately restrict collection shape; no parametrize or custom hooks.
    if any(n.decorator_list or n.args.args or n.args.kwonlyargs or n.args.vararg or n.args.kwarg
           for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")):
        raise ValueError("Feature tests must be plain no-argument functions")
    return ["test_feature.py::" + name for name in names]

def validate_patch(root: Path, patch: str):
    verify_clone(root)
    if not isinstance(patch,str) or not patch or len(patch.encode()) > 60000:
        raise ValueError("Patch size out of range")
    # Require ordinary modifications of existing source files; reject binary, rename, mode or test changes.
    headers = re.findall(r"^diff --git a/(\S+) b/(\S+)$", patch, re.M)
    if not headers or len(headers)>4 or any(a != b or not re.fullmatch(r"src/click/[A-Za-z0-9_./-]+\.py",a)
        or ".." in Path(a).parts or not (root/a).is_file() for a,b in headers):
        raise ValueError("Patch must modify existing Click Python source only")
    if re.search(r"^(?:new file mode|deleted file mode|old mode|new mode|rename |copy |GIT binary patch|Binary files)", patch,re.M):
        raise ValueError("Unsupported patch operation")
    # Cross-check actual patch paths, not just diff headers.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)/"change.patch"
        p.write_text(patch)
        stat = checked(["git","apply","--numstat",str(p)],cwd=root)
        paths = [line.split("\t")[-1] for line in stat.splitlines()]
        if set(paths) != {a for a,b in headers}:
            raise ValueError("Patch headers and applied paths differ")
        checked(["git","apply","--check",str(p)],cwd=root)
        # Apply to an isolated copy of only approved files; parse changes without executing them.
        import shutil
        scratch=Path(tmp)/"source"
        scratch.mkdir()
        for name in paths:
            dest=scratch/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(root/name,dest)
        checked(["git","apply",str(p)],cwd=scratch)
        for name in paths:
            check_source_change((root/name).read_text(),(scratch/name).read_text())

def write_task(root:Path, target:Path, spec:dict, patch:str, tests:str, baseline:dict):
    regression_ids=baseline["passed"]
    skipped=baseline["skipped"]
    validate_patch(root,patch)
    ids=feature_ids(tests)
    if not regression_ids or len(set(regression_ids)) != len(regression_ids):
        raise ValueError("Verified baseline test inventory required")
    if target.exists():
        raise FileExistsError(target)
    for directory in ("environment","solution","tests"):
        (target/directory).mkdir(parents=True)
    title=spec["title"]
    instruction="# "+title+"\n\nImplement the following new Click behavior in /app. Preserve the existing test suite.\n\n"+"\n".join("- "+x for x in spec["requirements"])+"\n"
    (target/"instruction.md").write_text(instruction)
    metadata = f'''schema_version = "1.4"

[metadata]
repository = "{REPOSITORY}"
base_commit = "{COMMIT}"
license = "{LICENSE}"
difficulty = {json.dumps(spec["difficulty"])}
category = "software-engineering"
family = {json.dumps(spec["family"])}

[agent]
timeout_sec = 300.0

[verifier]
timeout_sec = 420.0

[environment]
build_timeout_sec = 600.0
cpus = 2
memory_mb = 2048
storage_mb = 10240
network_mode = "no-network"
'''
    (target/"task.toml").write_text(metadata)
    (target/"environment/Dockerfile").write_text(DOCKERFILE)
    (target/"solution/reference.patch").write_text(patch)
    (target/"solution/solve.sh").write_text("#!/bin/bash\nset -eu\ncd /app\ngit apply --check /solution/reference.patch\ngit apply /solution/reference.patch\n")
    (target/"tests/test.sh").write_text("#!/bin/bash\nset -eu\ncd /app\npython /tests/verify.py\n")
    (target/"tests/test_feature.py").write_text(tests)
    (target/"tests/run_pytest.py").write_text(RUNNER)
    (target/"tests/verify.py").write_text(VERIFIER)
    (target/"tests/fail_to_pass.json").write_text(json.dumps(ids,indent=2))
    (target/"tests/pass_to_pass.json").write_text(json.dumps(regression_ids,indent=2))
    (target/"tests/baseline_skipped.json").write_text(json.dumps(skipped,indent=2))
    # Harbor uploads these two directories into its restricted container,
    # preserving file and directory modes. Set transfer permissions explicitly
    # without relaxing the enclosing private task/state directory.
    for directory in (target/"solution",target/"tests"):
        directory.chmod(0o755)
        for p in directory.iterdir():
            p.chmod(0o755 if p.name in {"solve.sh","test.sh"} else 0o644)
    return {p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(target.rglob("*")) if p.is_file()}
