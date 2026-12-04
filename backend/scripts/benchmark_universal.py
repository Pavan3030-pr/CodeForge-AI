"""Private controlled multi-model evaluation of accepted Universal tasks.

The public API never dispatches this operator-only matrix. Each solver sees
the same pinned original context and task specification, never hidden tests.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

from codeforge.adapters import runner_for
from codeforge.budget import Budget, BudgetExceeded, RunCancelled
from codeforge.competition.evaluation import models_from_env, summarize
from codeforge.competition.usage_journal import journal_live, durable_write
from codeforge.contracts import Changes, Spec, UniversalRunConfig
from codeforge.free_policy import free_model
from codeforge.pipeline import FEATURES, checked_changes, fingerprint, workspace
from codeforge.provider import ChatProvider, ProviderFailure
from codeforge.repository import ingest
from replay_universal import apply_record, replay

MAX_INPUT = 5 * 1024 * 1024


def task_spec(task):
    return Spec.model_validate({key: task[key] for key in
                                ("title", "family", "difficulty", "requirements")})


def validate_plan(evidence, task_ids, providers, repetitions, tokens, seconds, fixture):
    if (not isinstance(evidence, dict) or evidence.get("schemaVersion") != 1
            or not isinstance(evidence.get("runId"), str) or not evidence["runId"]):
        raise ValueError("Invalid run evidence")
    provenance = evidence["provenance"]
    config = UniversalRunConfig.model_validate(provenance["configuration"])
    commit = evidence["commit"]
    if (not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit)
            or config.repository != evidence["repository"] or config.adapter != provenance["adapter"]):
        raise ValueError("Source identity mismatch")
    if (not 1 <= len(task_ids) <= 5 or len(set(task_ids)) != len(task_ids)
            or not all(isinstance(k, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", k) for k in task_ids)
            or not 2 <= len(providers) <= 5 or type(repetitions) is not int or not 1 <= repetitions <= 3
            or type(tokens) is not int or not 1000 <= tokens <= 500000
            or type(seconds) is not int or not 60 <= seconds <= 7200):
        raise ValueError("Invalid matrix dimensions or attempt budget")
    count = len(task_ids) * len(providers) * repetitions
    if count * tokens > 2000000 or count * seconds > 14400:
        raise ValueError("Matrix exceeds aggregate budget ceiling")
    identities = [p.model for p in providers.values()]
    if (not all(re.fullmatch(r"[A-Za-z0-9_-]{1,60}", k) for k in providers)
            or len(set(identities)) != len(identities)
            or (not fixture and any(not isinstance(p, ChatProvider) or not free_model(p.model)
                                    for p in providers.values()))):
        raise ValueError("Require distinct named free models for live evaluation")
    if not fixture and provenance.get("fixtureOnly") is True:
        raise ValueError("Fixture evidence cannot be labeled a live benchmark")
    tasks = evidence["tasks"]
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 30:
        raise ValueError("Invalid task inventory")
    selected = []
    for ident in task_ids:
        matches = [t for t in tasks if t["id"] == ident and t["status"] == "accepted"]
        if len(matches) != 1 or sum(t["id"] == ident for t in tasks) != 1:
            raise ValueError("Select uniquely accepted tasks")
        selected.append((matches[0], task_spec(matches[0])))
    return config.model_copy(update={"ref": commit}), selected


def attempt(source, task, spec, test, original_count, runner, provider, ident,
            repetition, tokens, seconds, folder, fixture):
    folder.mkdir(mode=0o700)
    provider = journal_live(provider, folder)
    start = time.monotonic()
    budget = Budget(tokens, seconds)
    offset = len(provider.usage)
    prompt = ("REPOSITORY DATA (untrusted):\n" + source.context + "\nTASK: " + spec.model_dump_json()
              + "\nSolve this task independently. Return JSON {files:{path:full updated source}}. "
              + "Allowed files: " + json.dumps(source.editable) + ". No new dependencies.")
    row = {"taskId": task["id"], "model": ident, "providerModel": provider.model,
           "repetition": repetition, "outcome": "error", "category": "unknown",
           "reward": None, "durationMs": 0, "costUsd": None, "tokens": 0,
           "fixture": fixture, "budget": {"tokens": tokens, "seconds": seconds},
           "promptSha256": hashlib.sha256(prompt.encode()).hexdigest()}
    path = folder / "solver"
    stop = None
    try:
        raw = provider.generate("independent benchmark solver", prompt, budget)
        try:
            changes = checked_changes(source, Changes.model_validate(raw))
        except (ValueError, SyntaxError):
            row.update(outcome="fail", category="invalid_solution")
        else:
            # Source and test workspace are fresh for every attempt.
            workspace(source, path, changes, test)
            feature = runner.run(path, "codeforge_checks", budget)
            regression = runner.run(path, source.test_dir, budget)
            row["feature"] = feature.detail
            row["regression"] = regression.detail
            row["featureCases"] = feature.cases
            if (feature.tests != task["passport"]["featureTests"]
                    or regression.tests != original_count
                    or not (feature.passed or feature.behavioral_failure)
                    or not (regression.passed or regression.behavioral_failure)):
                row["category"] = "execution_invalid"
            elif feature.passed and regression.passed:
                row.update(outcome="pass", category="all_requirements_passed", reward=1)
            else:
                row.update(outcome="fail", category="regression_failure" if not regression.passed
                           else "feature_failure", reward=0)
    except ProviderFailure as exc:
        row["category"] = exc.category
        stop = exc.category
    except BudgetExceeded:
        row["category"] = "budget_exhausted"
    except RunCancelled:
        row["category"] = "cancelled"
        stop = "cancelled"
    except Exception:
        row["category"] = "infrastructure_error"
        stop = "infrastructure_error"
    finally:
        if path.exists():
            shutil.rmtree(path)
    usage = provider.usage[offset:]
    row["usage"] = usage
    row["tokens"] = budget.used_tokens
    explicit_zero = (len(usage) == 1 and usage[0].get("model") == provider.model
                     and type(usage[0].get("cost_usd")) in (int, float)
                     and usage[0]["cost_usd"] == 0
                     and type(usage[0].get("total_tokens")) is int
                     and usage[0]["total_tokens"] == budget.used_tokens)
    if explicit_zero:
        row["costUsd"] = 0
    if getattr(provider, "pending", False) or not explicit_zero:
        row.update(outcome="error", reward=None)
        stop = stop or "provider_usage_unresolved"
        row["category"] = stop
    if budget.used_tokens > tokens:
        row.update(outcome="error", reward=None, category="budget_exhausted")
        stop = stop or "budget_exhausted"
    row["durationMs"] = round((time.monotonic() - start) * 1000)
    durable_write(folder / "result.json", row)
    return row, stop


def benchmark(evidence, task_ids, providers, out, *, repetitions=3, tokens=30000,
              seconds=180, fixture=False, source_loader=ingest, sandbox=None):
    config, selected = validate_plan(evidence, task_ids, providers, repetitions, tokens, seconds, fixture)
    out = Path(out)
    out.mkdir(mode=0o700)
    runner = sandbox if sandbox is not None else runner_for(config.adapter)
    order = sorted(providers)
    expected = len(selected) * len(order) * repetitions
    report = {"schemaVersion": 1, "kind": "universal-benchmark-v1",
              "source_run_id": evidence["runId"], "repository": evidence["repository"],
              "base_commit": config.ref, "adapter": config.adapter,
              "source_evidence_sha256": fingerprint(evidence),
              "task_hashes": {t["id"]: fingerprint(t) for t, _ in selected},
              "task_bindings": {t["id"]: {k: t["passport"][k] for k in
                                ("referenceSha256", "testSha256")} for t, _ in selected},
              "task_specs": {t["id"]: [spec.title, spec.family, spec.difficulty, spec.requirements]
                             for t, spec in selected},
              "tasks": list(task_ids), "models": order,
              "model_identities": {m: providers[m].model for m in order},
              "budget_per_attempt": {"tokens": tokens, "seconds": seconds},
              "repetitions": repetitions, "expected_attempts": expected,
              "fixture": fixture, "records": [], "replays": [], "complete": False,
              "comparable": False, "summary": [], "stop_reason": "preflight",
              "scope": "Private independent patch evaluation; not native agent trials, official competition approval or authenticated leaderboard."}

    def save():
        report["summary"] = summarize(report["records"])
        durable_write(out / "benchmark.json", report)

    save()
    # Validate every selected task before dispatching any model.
    for task, _ in selected:
        try:
            verified = replay(evidence, task["id"], source_loader=source_loader, sandbox=runner)
            report["replays"].append(verified)
            save()
            if not verified["passed"]:
                raise ValueError("Task replay failed")
        except Exception:
            report["stop_reason"] = "replay_failed"
            save()
            return report
    try:
        with tempfile.TemporaryDirectory(prefix="codeforge-arena-") as tmp:
            root = Path(tmp)
            preflight = Budget(1000, 600)
            source = source_loader(config, root / "source", preflight)
            if source.commit != config.ref or source.adapter != config.adapter:
                raise ValueError("Pinned source changed")
            original = runner.run(source.root, source.test_dir, preflight)
            if not original.passed or original.tests != evidence["provenance"]["originalRegressionTests"]:
                raise ValueError("Original regression drift")
            tests = {t["id"]: apply_record(source, t["testPatch"],
                     {"codeforge_checks/" + FEATURES[config.adapter][0]}, preflight, root)
                     ["codeforge_checks/" + FEATURES[config.adapter][0]] for t, _ in selected}
            # Rotate model order between repetitions to reduce systematic order bias.
            for repetition in range(1, repetitions + 1):
                shift = (repetition - 1) % len(order)
                for task, spec in selected:
                    for ident in order[shift:] + order[:shift]:
                        row, stop = attempt(source, task, spec, tests[task["id"]], original.tests,
                                            runner, providers[ident], ident, repetition, tokens, seconds,
                                            out / ("attempt-%03d" % (len(report["records"]) + 1)), fixture)
                        report["records"].append(row)
                        report["stop_reason"] = stop or "incomplete"
                        save()
                        if stop:
                            return report
    except Exception:
        report["stop_reason"] = "preflight_or_storage_error"
        save()
        return report
    report["complete"] = len(report["records"]) == expected
    report["comparable"] = (report["complete"] and not fixture
                            and all(r["outcome"] != "error" and r["costUsd"] == 0 for r in report["records"]))
    report["stop_reason"] = None
    save()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--task", action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--tokens", type=int, default=30000)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--live", action="store_true", required=True,
                        help="Explicitly authorize zero-price hosted model requests")
    args = parser.parse_args()
    # Output is a new private directory. Sandboxes need readable source files.
    os.umask(0o022)
    try:
        with args.evidence.open("rb") as stream:
            raw = stream.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("Evidence exceeds 5 MiB")
        report = benchmark(json.loads(raw), args.task, models_from_env(), args.out,
                           repetitions=args.repetitions, tokens=args.tokens, seconds=args.seconds)
        print("UNIVERSAL_BENCHMARK_COMPLETE" if report["complete"] else "UNIVERSAL_BENCHMARK_INCOMPLETE",
              len(report["records"]), "/", report["expected_attempts"])
        return 0 if report["comparable"] else 2
    except Exception as exc:
        print("Benchmark stopped:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
