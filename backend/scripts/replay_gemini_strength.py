"""Replay interrupted Harbor strength checks without any inference.

Keep the source run immutable. Reuse completed trials only after raw evidence
verification. Run each missing/invalid trial at most once in a new evidence
directory. Never change the specification, reference, tests or mutant patches.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from codeforge.budget import Budget
from codeforge.competition.artifacts import (
    check_trial, load_manifest, read_json, report, safe_child,
    verify_baseline, verify_package_contract, verify_task,
)
from codeforge.competition.baseline import verify_clone
from codeforge.competition.evaluation import package_hashes
from codeforge.competition.factory import write_json
from codeforge.competition.generation_protocol import recount_patch
from codeforge.competition.harbor import accepted, run_trial
from codeforge.competition.integrity import check_raw_trial
from codeforge.competition.packaging import write_task
from codeforge.competition.quality import mutation_gate, mutation_killed, patch_fingerprint
from codeforge.competition.recovery import copy_evidence
from codeforge.competition.traceability import attach_observations, validate_trace
from codeforge.competition.indexed_edits import named_trace
from codeforge.competition.validation import validate_matrix
from normalize_conversion_tests import normalize_success_conversions
from codeforge.competition.usage_journal import recover_usage


def observed_trial(folder, task, agent):
    results = []
    for p in folder.rglob("result.json"):
        d = read_json(p)
        if "trial_name" in d and "verifier_result" in d:
            results.append((p, d))
    if len(results) != 1:
        raise ValueError("Expected exactly one raw Harbor trial")
    p, d = results[0]
    if d.get("exception_info"):
        info = d["exception_info"]
        kind = info.get("exception_type", "unknown") if isinstance(info, dict) else "unknown"
        print("HARBOR_EXCEPTION_TYPE:", str(kind)[:120], flush=True)
    evidence, digests = check_raw_trial(p, agent, task)
    return {"agent": agent, "reward": evidence["reward"],
            "feature": evidence["feature"], "regression": evidence["regression"],
            "trial": str(p.relative_to(folder)), "trial_id": d["id"],
            "evidence_sha256": digests}


def replay_trial(folder, task, agent, budget):
    if folder.exists():
        try:
            record = observed_trial(folder, task, agent)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            print("INVALID_PRIOR_TRIAL:", folder.name, str(exc)[:160], flush=True)
            archive = folder.parent/"interrupted-trials"
            archive.mkdir(exist_ok=True)
            folder.rename(archive/folder.name)
        else:
            print("REUSED_VERIFIED_TRIAL:", folder.name, record["reward"], flush=True)
            return record
    print("RUNNING_MISSING_TRIAL:", folder.name, flush=True)
    try:
        record = run_trial(task, agent, folder, timeout=budget.seconds(1000))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        # Print the actual raw exception category, if present; never reinterpret
        # an unfinished trial as a valid feature failure.
        if folder.exists():
            try:
                observed_trial(folder, task, agent)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        raise
    print("COMPLETED_TRIAL:", folder.name, record["reward"], flush=True)
    return record


def replay(source, root, out, budget, normalize=False):
    m = load_manifest(source)
    if m.get("fixture_only") or m.get("draft_only") or m["accepted"]:
        raise ValueError("Expected an unaccepted live strength checkpoint")
    usage = recover_usage(source, m)
    if not isinstance(usage, list) or not usage:
        raise ValueError("Resolved live model usage required")
    baseline = read_json(safe_child(source, "baseline.json"))
    inv = verify_baseline(source)
    root = verify_clone(root)
    eligible = [a for a in m["attempts"] if a.get("status") == "rejected" and
                a.get("reason") == "ValueError: Harbor trial did not finish with expected agent"]
    if len(eligible) != 1:
        raise ValueError("Expected exactly one interrupted strength candidate")
    attempt = eligible[0]
    relative = attempt["candidate"]
    if not re.fullmatch(r"candidates/\d+-\d+", relative):
        raise ValueError("Invalid candidate path")
    old = safe_child(source, relative)
    out.mkdir(exist_ok=False)
    for name in ("baseline.json", "baseline-tests.log", "provider-usage.json"):
        shutil.copy2(safe_child(source, name), out/name)
    shutil.copy2(safe_child(source, "manifest.json"), out/"parent-manifest.json")
    candidate = out/relative
    candidate.parent.mkdir()
    copy_evidence(old, candidate, budget.seconds)
    (out/"tasks").mkdir()
    manifest = {**m, "provider_usage": usage, "accepted": [],
                "matrix_and_mutation_ready": False, "submission_ready": False,
                "replay": {"parent_manifest_sha256": hashlib.sha256(
                    (out/"parent-manifest.json").read_bytes()).hexdigest(),
                    "new_model_requests": 0, "unchanged_candidate": relative}}
    write_json(out/"manifest.json", manifest)
    folder = safe_child(candidate, "validation-1")
    task = safe_child(folder, "task")
    spec = read_json(safe_child(candidate, "spec.json"))
    novelty = read_json(safe_child(candidate, "novelty-review.json"))
    if novelty.get("verdict") != "novel" or novelty.get("upstream_commit") != m["upstream_commit"]:
        raise ValueError("Original novelty review not valid")
    archived = list((candidate/"strength-before").glob("validation-*/mutation-evidence.json"))
    if len(archived) != 1:
        raise ValueError("Original mutation proposal evidence missing")
    original = read_json(archived[0])
    variants = [recount_patch(r["patch"]) for r in original]
    patch = (task/"solution/reference.patch").read_text()
    tests = (task/"tests/test_feature.py").read_text()
    if len(variants) != 3 or len({patch_fingerprint(v) for v in [patch,*variants]}) != 4:
        raise ValueError("Original mutation set invalid")
    if patch != (archived[0].parent/"task/solution/reference.patch").read_text():
        raise ValueError("Strength repair changed reference")
    prior_tests = (archived[0].parent/"task/tests/test_feature.py").read_text().rstrip()
    if not tests.startswith(prior_tests + "\n\n"):
        raise ValueError("Original tests were not retained")
    hashes = package_hashes(task)
    record = {"task": "click-task-001", "family": spec["family"], "title": spec["title"],
              "difficulty": spec["difficulty"], "requirements": spec["requirements"],
              "novelty_review": novelty, "candidate": relative, "validation_dir": folder.name,
              "sha256": hashes, "first_matrix_passed": False,
              "repairs": read_json(safe_child(candidate, "repairs.json"))}
    verify_package_contract(task, record, inv)
    # Copied transfer directories must keep the explicit Harbor permissions.
    def transfer_modes(package):
        for name in ("solution", "tests"):
            (package/name).chmod(0o755)
    transfer_modes(task)
    try:
        if normalize:
            tests, changes = normalize_success_conversions(tests)
            if not changes:
                raise ValueError("No eligible expected-success conversion normalization")
            trace = validate_trace(tests, spec["requirements"], named_trace(tests, spec["requirements"]))
            archived_strength = candidate/"before-conversion-normalization"
            archived_strength.mkdir(exist_ok=False)
            folder.rename(archived_strength/folder.name)
            folder.mkdir()
            hashes = write_task(root, task, spec, patch, tests, baseline)
            record["sha256"] = hashes
            record["repairs"].append({"target": "test-assertion-normalization", "changes": changes,
                                      "new_model_requests": 0, "reference_and_mutants_unchanged": True})
            write_json(candidate/"repairs.json", record["repairs"])
            write_json(folder/"trace.json", trace)
            verify_package_contract(task, record, inv)
            print("NORMALIZED_TESTS:", json.dumps(changes), flush=True)
            print("REVALIDATING_ALL_SEVEN_TRIALS", flush=True)
            nop, oracle = validate_matrix(task, folder, budget,
                lambda stage, status, detail: print(detail, flush=True))
            write_json(folder/"matrix.json", {"nop": nop, "oracle": oracle})
            manifest["replay"]["unchanged_candidate"] = False
            manifest["replay"]["deterministic_test_normalization"] = changes
            write_json(out/"manifest.json", manifest)
        matrix = read_json(safe_child(folder, "matrix.json"))
        nop = check_trial(folder/"nop", matrix["nop"], "nop", task)
        oracle = check_trial(folder/"oracle", matrix["oracle"], "oracle", task)
        if not accepted(nop, oracle):
            raise ValueError("Saved matrix did not pass")
        print("REUSED_VERIFIED_MATRIX: NOP 0.0 Oracle 1.0", flush=True)
        repeats = [replay_trial(folder/f"oracle-repeat-{i}", task, "oracle", budget)
                   for i in (2,3)]
        if not all(accepted(nop, r) for r in repeats):
            raise ValueError("Repeatability gate failed")
        mutations = []
        for i, variant in enumerate(variants, 1):
            mutant = folder/f"mutant-{i}"
            if not mutant.exists():
                write_task(root, mutant, spec, variant, tests, baseline)
            if (mutant/"solution/reference.patch").read_text() != variant:
                raise ValueError("Mutant patch changed")
            mh = package_hashes(mutant)
            if {k:v for k,v in mh.items() if k != "solution/reference.patch"} != {
                    k:v for k,v in hashes.items() if k != "solution/reference.patch"}:
                raise ValueError("Mutant package differs beyond patch")
            transfer_modes(mutant)
            trial = replay_trial(folder/f"mutation-trial-{i}", mutant, "oracle", budget)
            killed = mutation_killed(trial, oracle)
            mutations.append({"fingerprint": patch_fingerprint(variant), "patch": variant,
                              "trial": trial, "killed": killed})
            write_json(folder/"mutation-evidence.json", mutations)
            print("MUTATION_RESULT:", i, "killed" if killed else "not killed", flush=True)
        if not mutation_gate(mutations):
            raise ValueError("Original mutation gate failed; no acceptance")
        record.update(nop=nop, oracle=oracle, oracle_repeats=repeats, mutations=mutations,
                      traceability=attach_observations(read_json(folder/"trace.json"), nop, oracle))
        target = out/"tasks"/record["task"]
        shutil.copytree(task, target)
        verify_task(out, record)
        manifest["accepted"] = [record]
        manifest["attempts"] = [*m["attempts"], {**attempt, "status":"accepted",
                                 "phase":"accepted", "category":"accepted",
                                 "reason":("Verified after deterministic test normalization and full Harbor revalidation" if normalize else "Verified unchanged candidate after Harbor replay")}]
        write_json(out/"manifest.json", manifest)
        result = report(out)
        if result["verified"] != 1 or result["fixtureOnly"]:
            raise ValueError("Independent artifact verification failed")
        print("ONE_AUTONOMOUS_TASK_VERIFIED", flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
        manifest["accepted"] = []
        manifest["attempts"] = [*m["attempts"], {**attempt, "status":"rejected",
                                 "category":"replay_failed", "reason":type(exc).__name__+": "+str(exc)[:300]}]
        write_json(out/"manifest.json", manifest)
        print("REPLAY_FAILED:", type(exc).__name__, str(exc)[:300], flush=True)
        return 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--normalize-valid-conversions", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    source = args.source.resolve()
    work = Path(tempfile.mkdtemp(prefix="phase2-harbor-replay-", dir="/var/lib/codeforge"))
    print("EVIDENCE:", work/"output", flush=True)
    result = replay(source, source.parent/"click", work/"output", Budget(1000,1200), normalize=args.normalize_valid_conversions)
    print("NEW_MODEL_REQUESTS: 0", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
