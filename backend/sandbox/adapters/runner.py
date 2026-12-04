"""Offline regression and feature runners. Regression failures remain errors."""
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

def feature_typescript(work):
    out = work / "src"
    checked(["tsc", "--strict", "--skipLibCheck", "--target", "ES2020", "--module", "commonjs",
             "--rootDir", str(ROOT / "src"), "--outDir", str(out),
             *source_files(ROOT / "src", ".ts")])
    tests = work / "tests"
    tests.mkdir()
    shutil.copyfile(ROOT / "codeforge_checks/feature.cjs", tests / "feature.cjs")
    script = """const assert=require('node:assert/strict');
const tests=require('./tests/feature.cjs');
if(!Array.isArray(tests)||tests.length!==3||tests.some(t=>typeof t!=='function'))process.exit(2);
let failures=0,errors=0;const cases={};
for(const [i,test] of tests.entries()){let outcome='pass';try{const value=test();if(value!==undefined){errors++;outcome='error';}}
catch(e){if(e instanceof assert.AssertionError){failures++;outcome='fail';}else{errors++;outcome='error';}}cases['case-'+(i+1)]=outcome;}
process.stdout.write('\\nCF_FEATURE '+JSON.stringify([3,failures,errors,0,cases])+'\\n');"""
    result = run(["node", "-e", script], work, capture=True)
    lines = [line[11:] for line in result.stdout.decode("utf-8").splitlines()
             if line.startswith("CF_FEATURE ")]
    if result.returncode or len(lines) != 1:
        raise RuntimeError("Invalid feature execution")
    counts = json.loads(lines[0])
    if (not isinstance(counts, list) or len(counts) != 5 or counts[0] != 3
            or any(type(n) is not int or n < 0 for n in counts[:4]) or sum(counts[1:4]) > 3
            or not isinstance(counts[4], dict)):
        raise RuntimeError("Invalid feature counts")
    return tuple(counts)

def feature_cpp(work):
    driver = work / "driver.cpp"
    driver.write_text("""#include <cstdlib>
bool codeforge_case(int);
int main(int argc,char** argv){
 if(argc!=2)return 2;
 try{return codeforge_case(std::atoi(argv[1]))?0:1;}catch(...){return 2;}
}""")
    binary = work / "feature"
    sources = sorted(str(p) for p in (ROOT / "src").rglob("*")
                     if p.is_file() and p.suffix in {".cpp", ".cc", ".cxx"})
    if not sources or len(sources) > 500:
        raise RuntimeError("Unsupported C++ source inventory")
    checked(["g++", "-std=c++17", "-I" + str(ROOT / "src"), *sources,
             str(ROOT / "codeforge_checks/feature.cpp"), str(driver), "-o", str(binary)])
    codes = [run([str(binary), str(i)], work).returncode for i in range(3)]
    return 3, codes.count(1), sum(code not in (0, 1) for code in codes), 0, {
        "case-" + str(i+1): {0: "pass", 1: "fail"}.get(code, "error")
        for i, code in enumerate(codes)}

def feature_java(work):
    classes = work / "classes"
    classes.mkdir()
    checked(["javac", "-J-Xmx192m", "-cp", JUNIT, "-d", str(classes),
             *source_files(ROOT / "src/main/java", ".java"),
             str(ROOT / "codeforge_checks/CodeForgeFeatureTest.java")])
    reports = work / "reports"
    result = run(["java", "-Xmx192m", "-XX:ActiveProcessorCount=1", "-jar", JUNIT,
                  "--class-path", str(classes), "--select-class", "CodeForgeFeatureTest",
                  "--reports-dir", str(reports), "--disable-banner", "--fail-if-no-tests"])
    cases = [case for path in sorted(reports.glob("TEST-*.xml"))
             for case in ET.parse(path).iter("testcase")]
    if len(cases) != 3:
        raise RuntimeError("Exactly three feature cases required")
    failures = errors = skipped = 0
    outcomes = {}
    for case in cases:
        failure = case.find("failure")
        outcome = "pass"
        if case.find("skipped") is not None:
            skipped += 1
            outcome = "skip"
        elif case.find("error") is not None:
            errors += 1
            outcome = "error"
        elif failure is not None:
            if failure.get("type") in {"org.opentest4j.AssertionFailedError", "java.lang.AssertionError",
                                       "org.opentest4j.MultipleFailuresError"}:
                failures += 1
                outcome = "fail"
            else:
                errors += 1
                outcome = "error"
        outcomes[case.get("name", "").split("(")[0]] = outcome
    if result.returncode and not failures and not errors:
        errors = 1
    return len(cases), failures, errors, skipped, outcomes

def main():
    total = failures = errors = skipped = 0
    cases = {}
    try:
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            adapter = os.environ["CODEFORGE_ADAPTER"]
            if sys.argv[1:] == ["tests"]:
                total, errors, skipped = {"typescript": typescript, "cpp": cpp, "java": java}[adapter](Path(tmp))
            elif sys.argv[1:] == ["codeforge_checks"]:
                total, failures, errors, skipped, cases = {"typescript": feature_typescript,
                    "cpp": feature_cpp, "java": feature_java}[adapter](Path(tmp))
            else:
                raise RuntimeError("Invalid execution directory")
    except (OSError, ValueError, KeyError, RuntimeError, ET.ParseError, subprocess.SubprocessError):
        errors = 1
    print("CODEFORGE_RESULT " + json.dumps({"tests": total, "failures": failures, "errors": errors,
          "skipped": skipped, "expectedFailures": 0, "unexpectedSuccesses": 0, "cases": cases}), flush=True)
    return (1 if failures else 0) if total > 0 and errors == 0 and skipped == 0 else 2

if __name__ == "__main__":
    sys.exit(main())
