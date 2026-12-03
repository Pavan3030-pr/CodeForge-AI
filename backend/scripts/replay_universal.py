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
                records.append({"stage": label, "passed": passed,
                                "feature": feature.detail, "regression": regression.detail})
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
                "originalRegression": original.detail, "checks": records,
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
        with os.fdopen(os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as stream:
            json.dump(report, stream, indent=2)
        print("UNIVERSAL_REPLAY_VERIFIED" if report["passed"] else "UNIVERSAL_REPLAY_FAILED")
        return 0 if report["passed"] else 2
    except Exception as exc:
        print("Replay stopped:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
