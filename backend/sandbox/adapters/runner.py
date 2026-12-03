"""Container-only baseline test runners. No network or dependency installation at runtime.
Failures of compiled tests are conservatively treated as execution errors, not
assertion-only evidence. M5 must establish stronger independent validation.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path("/workspace")
JUNIT = "/usr/share/java/junit-platform-console-standalone.jar"

def run(args, cwd=None, capture=False):
    return subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False)

def checked(args, cwd=None):
    if run(args, cwd).returncode:
        raise RuntimeError("Build or configuration failed")

def source_files(directory, suffix):
    files = sorted(p for p in directory.rglob("*" + suffix) if p.is_file())
    if not files or len(files) > 500:
        raise RuntimeError("Missing or oversized source inventory")
    return [str(p) for p in files]

def junit_results(paths, exit_code):
    cases = [case for path in paths for case in ET.parse(path).iter("testcase")]
    if not cases:
        raise RuntimeError("No test records")
    skipped = sum(case.find("skipped") is not None for case in cases)
    errors = sum(case.find("failure") is not None or case.find("error") is not None for case in cases)
    if exit_code and not errors:
        errors = 1
    return len(cases), errors, skipped

def typescript(work):
    out = work / "src"
    checked(["tsc", "--strict", "--skipLibCheck", "--target", "ES2020", "--module", "commonjs",
             "--rootDir", str(ROOT / "src"), "--outDir", str(out),
             *source_files(ROOT / "src", ".ts")])
    tests = work / "tests"
    shutil.copytree(ROOT / "tests", tests)
    files = source_files(tests, ".test.cjs")
    result = run(["node", "--test", "--test-reporter=tap", *files], work, capture=True)
    output = result.stdout.decode("utf-8", errors="replace")
    def count(name):
        found = re.findall(r"^# " + name + r" (\d+)\s*$", output, re.M)
        if len(found) != 1:
            raise RuntimeError("Missing or ambiguous test summary")
        return int(found[0])
    total, passed, failed, skipped, todo, cancelled = (count(n) for n in
            ("tests", "pass", "fail", "skipped", "todo", "cancelled"))
    if not total or passed + failed + skipped + todo + cancelled != total:
        raise RuntimeError("Invalid test summary")
    return total, max(failed + cancelled, int(result.returncode != 0)), skipped + todo

def cpp(work):
    checked(["cmake", "-G", "Unix Makefiles", "-S", str(ROOT), "-B", str(work), "-DCMAKE_BUILD_TYPE=Release"])
    checked(["cmake", "--build", str(work), "--parallel", "1"])
    report = work / "ctest.xml"
    result = run(["ctest", "--test-dir", str(work), "--output-junit", str(report), "--no-tests=error"])
    return junit_results([report], result.returncode)

def java(work):
    classes = work / "classes"
    classes.mkdir()
    checked(["javac", "-J-Xmx192m", "-cp", JUNIT, "-d", str(classes),
             *source_files(ROOT / "src/main/java", ".java"),
             *source_files(ROOT / "src/test/java", ".java")])
    reports = work / "reports"
    result = run(["java", "-Xmx192m", "-XX:ActiveProcessorCount=1", "-jar", JUNIT,
                  "--class-path", str(classes), "--scan-class-path", "--reports-dir", str(reports),
                  "--disable-banner", "--fail-if-no-tests"])
    return junit_results(sorted(reports.glob("TEST-*.xml")), result.returncode)

def main():
    total = errors = skipped = 0
    try:
        if sys.argv[1:] != ["tests"]:
            raise RuntimeError("Only baseline profile supported")
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            total, errors, skipped = {"typescript": typescript, "cpp": cpp, "java": java}[
                os.environ["CODEFORGE_ADAPTER"]](Path(tmp))
    except (OSError, ValueError, KeyError, RuntimeError, ET.ParseError, subprocess.SubprocessError):
        errors = 1
    print("CODEFORGE_RESULT " + json.dumps({"tests": total, "failures": 0, "errors": errors,
          "skipped": skipped, "expectedFailures": 0, "unexpectedSuccesses": 0}), flush=True)
    return 0 if total > 0 and errors == 0 and skipped == 0 else 2

if __name__ == "__main__":
    sys.exit(main())
