"""Private operator replay of accepted Universal evidence; no inference or API writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from codeforge.adapters import runner_for
from codeforge.budget import Budget
from codeforge.contracts import Changes, UniversalRunConfig
from codeforge.pipeline import FEATURES, checked_changes, fingerprint, patch_for, workspace
from codeforge.repository import ingest
from codeforge.traceability import trace_report


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def apply_record(source, patch, allowed, budget, scratch):
    """Only canonical text diffs, confined to a disposable copy of pinned source."""
    if not isinstance(patch, str) or not 0 < len(patch.encode()) <= 256 * 1024:
        raise ValueError("Missing or oversized replay patch")
    if not patch.startswith("--- "):
        raise ValueError("Expected generated unified text diff")
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        root = Path(tmp) / "source"
        shutil.copytree(source.root, root)
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": tmp,
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_CEILING_DIRECTORIES": tmp, "GIT_TERMINAL_PROMPT": "0"}
        def git(*args):
            return subprocess.run(["git", "apply", *args, "-"], cwd=root, env=env,
                                  input=patch.encode(), capture_output=True,
                                  timeout=budget.seconds(10), check=True).stdout
        try:
            rows = git("--numstat", "-z").decode("utf-8").split("\0")
            names = []
            for row in rows[:-1]:
                added, deleted, name = row.split("\t", 2)
                if not added.isdecimal() or not deleted.isdecimal() or name not in allowed:
                    raise ValueError("Replay patch outside allowed text scope")
                names.append(name)
            if rows[-1] or not names or len(names) != len(set(names)):
                raise ValueError("Invalid replay patch inventory")
            git("--check")
            git()
            files = {name: (root / name).read_text(encoding="utf-8") for name in names}
        except (subprocess.SubprocessError, OSError, UnicodeError) as exc:
            raise ValueError("Replay patch could not be applied") from exc
        # Reject noncanonical diffs (including mode changes, deletion, renames,
        # duplicate hunks or unexpected metadata). Only text is used afterwards.
        if patch_for(source.root, files) != patch:
            raise ValueError("Replay patch does not round-trip to canonical text")
        return files


def replay(evidence, task_id, *, seconds=600, source_loader=ingest, sandbox=None):
    if not isinstance(evidence, dict) or evidence.get("schemaVersion") != 1:
        raise ValueError("Expected version 1 Universal evidence")
    provenance = evidence["provenance"]
    config = UniversalRunConfig.model_validate(provenance["configuration"])
    commit = evidence["commit"]
    if (not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit)
            or config.repository != evidence["repository"] or config.adapter != provenance["adapter"]):
        raise ValueError("Replay source identity mismatch")
    tasks = evidence["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 30:
        raise ValueError("Invalid task inventory")
    selected = [t for t in tasks if t["id"] == task_id]
    if len(selected) != 1 or selected[0]["status"] != "accepted":
        raise ValueError("Select exactly one accepted task")
    task = selected[0]
    passport = task["passport"]
    original_count = provenance["originalRegressionTests"]
    expected = passport["featureTests"]
    if (passport["commit"] != commit or type(expected) is not int or expected < 2
            or type(original_count) is not int or original_count < 1
            or sha(task["referencePatch"]) != passport["referenceSha256"]
            or sha(task["testPatch"]) != passport["testSha256"]):
        raise ValueError("Replay passport mismatch")
    mutants = task["mutationEvidence"]
    if not isinstance(mutants, list) or not 3 <= len(mutants) <= 5:
        raise ValueError("Replay requires three to five distinct variants")
    # Accepted Universal evidence must contain the complete quality inventory.
    # Reject inconsistent or truncated historical records before running code.
    checks = task["checks"]
    required = {"baseline_feature", "reference_feature", "regression", "repeatability", "mutation_detection"}
    if (not isinstance(checks, list) or not 5 <= len(checks) <= 32
            or any(not isinstance(c, dict) or not isinstance(c.get("name"), str)
                   or c.get("outcome") != "pass" for c in checks)
            or len({c["name"] for c in checks}) != len(checks)
            or not required <= {c["name"] for c in checks}):
        raise ValueError("Replay requires all original quality gates")
    if (any(type(task.get(k)) is not int for k in
            ("repeatsPassed", "repeatsTotal", "mutantsKilled", "mutantsTotal"))
            or task["repeatsPassed"] != 3 or task["repeatsTotal"] != 3
            or task["mutantsKilled"] != len(mutants) or task["mutantsTotal"] != len(mutants)
            or any(not isinstance(m, dict) or m.get("killed") is not True
                   or m.get("regressionPassed") is not True for m in mutants)):
        raise ValueError("Replay quality counts do not match saved variants")
    repeats = task["repeatEvidence"]
    if (not isinstance(repeats, list) or len(repeats) != 3
            or any(not isinstance(r, dict) or type(r.get("attempt")) is not int
                   or r.get("passed") is not True for r in repeats)
            or [r["attempt"] for r in repeats] != [1, 2, 3]):
        raise ValueError("Replay repeat inventory mismatch")
    trace = task.get("traceability")
    claimed_cases = None
    if "traceability" in task or "traceabilitySha256" in passport:
        if (not isinstance(trace, dict) or trace.get("schemaVersion") != 1
                or trace.get("status") not in ("mapped", "incomplete", "unavailable")
                or fingerprint(trace) != passport.get("traceabilitySha256")):
            raise ValueError("Traceability passport mismatch")
        if trace["status"] == "mapped":
            try:
                reconstructed = trace_report(task["requirements"], trace["requirements"],
                                             trace["baseline"], repeats, mutants)
                if reconstructed != trace:
                    raise ValueError("Inconsistent requirement trace")
                claimed_cases = [trace["baseline"], *trace["reference"],
                                 *(m["cases"] for m in trace["mutations"])]
            except (KeyError, TypeError, AttributeError) as exc:
                raise ValueError("Invalid requirement trace") from exc
    task_digest = hashlib.sha256(json.dumps(task, sort_keys=True, ensure_ascii=False,
                                           allow_nan=False, separators=(",", ":")).encode()).hexdigest()
    budget = Budget(1000, seconds)
    runner = sandbox if sandbox is not None else runner_for(config.adapter)
    with tempfile.TemporaryDirectory(prefix="codeforge-replay-") as tmp:
        base = Path(tmp)
        source = source_loader(config.model_copy(update={"ref": commit}), base / "source", budget)
        if source.commit != commit or source.adapter != config.adapter:
            raise ValueError("Pinned replay source changed")
        reference = checked_changes(source, Changes(files=apply_record(
            source, task["referencePatch"], source.editable, budget, base)))
        test_path = "codeforge_checks/" + FEATURES[config.adapter][0]
        test = apply_record(source, task["testPatch"], {test_path}, budget, base)[test_path]
        if not 20 <= len(test) <= 25000:
            raise ValueError("Invalid replay test length")
        seen = {fingerprint(reference)}
        variants = []
        for mutant in mutants:
            changes = checked_changes(source, Changes(files=apply_record(
                source, mutant["patch"], reference.keys(), budget, base)))
            key = fingerprint(changes)
            if key in seen or key != mutant["sha256"]:
                raise ValueError("Duplicate or mismatched mutation")
            seen.add(key)
            variants.append(changes)
        original = runner.run(source.root, source.test_dir, budget)
        records = []
        def execute(label, changes, should_pass):
            root = base / label
            workspace(source, root, changes, test)
            try:
                feature = runner.run(root, "codeforge_checks", budget)
                regression = runner.run(root, source.test_dir, budget)
                passed = (feature.tests == expected and
                          (feature.passed if should_pass else feature.behavioral_failure)
                          and regression.passed and regression.tests == original_count)
                cases_match = None if claimed_cases is None else feature.cases == claimed_cases[len(records)]
                records.append({"stage": label, "passed": passed and cases_match is not False,
                                "feature": feature.detail, "regression": regression.detail,
                                "cases": feature.cases, "traceCasesMatched": cases_match})
            finally:
                shutil.rmtree(root)
        execute("baseline", {}, False)
        for i in range(3):
            execute(f"reference-{i+1}", reference, True)
        for i, changes in enumerate(variants, 1):
            execute(f"mutation-{i}", changes, False)
        passed = original.passed and original.tests == original_count and all(r["passed"] for r in records)
        return {"schemaVersion": 1, "kind": "universal-runtime-replay", "runId": evidence["runId"],
                "taskId": task_id, "commit": commit, "adapter": config.adapter,
                "referenceSha256": passport["referenceSha256"], "testSha256": passport["testSha256"],
                "sourceTaskSha256": task_digest,
                "originalRegression": original.detail, "checks": records,
                "traceCasesMatched": None if claimed_cases is None else all(r["traceCasesMatched"] for r in records),
                "passed": passed, "modelCalls": 0, "scope": "Fresh isolated replay of supplied patches; not authenticity, novelty, live model or competition approval."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("task_id")
    parser.add_argument("--seconds", type=int, default=600, choices=range(60, 1801))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o022)
    try:
        with args.evidence.open("rb") as stream:
            raw = stream.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise ValueError("Evidence exceeds 5 MiB")
        report = replay(json.loads(raw), args.task_id, seconds=args.seconds)
        # Publish only a completely serialized, flushed private report.
        report["sourceEvidenceSha256"] = hashlib.sha256(raw).hexdigest()
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            staged = Path(tmp) / "report.json"
            with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(staged, args.out)
        print("UNIVERSAL_REPLAY_VERIFIED" if report["passed"] else "UNIVERSAL_REPLAY_FAILED")
        return 0 if report["passed"] else 2
    except Exception as exc:
        print("Replay stopped:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
