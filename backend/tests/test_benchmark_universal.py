"""Controlled matrix invariants, without external inference."""
import json
import os
from pathlib import Path
import sys

import pytest
from codeforge.adapters import runner_for
from codeforge.provider import ProviderFailure
from codeforge.sandbox import Result
from test_pipeline import load_source, REFERENCE, TESTS
from test_replay_universal import evidence_fixture, Sandbox

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from benchmark_universal import benchmark, validate_plan


class Solver:
    def __init__(self, model, mode="pass"):
        self.model = model
        self.mode = mode
        self.usage = []
        self.prompts = []

    def generate(self, role, prompt, budget):
        assert role == "independent benchmark solver"
        assert REFERENCE not in prompt and TESTS not in prompt
        self.prompts.append(prompt)
        if self.mode == "rate":
            raise ProviderFailure("provider_rate_limit")
        budget.charge(42)
        self.usage.append({"model": self.model, "total_tokens": 42,
                           "cost_usd": None if self.mode == "unknown" else 0})
        return {"files": {"shop.py": REFERENCE}} if self.mode != "invalid" else {"files": {}}


class MatrixSandbox(Sandbox):
    def run(self, root, directory, budget):
        if root.name == "solver":
            return Result(tests=1 if directory == "tests" else 3, exit_code=0)
        return super().run(root, directory, budget)


def evidence(tmp_path):
    e = evidence_fixture(tmp_path)
    e["tasks"][0].update(title="Implement coupon discount", family="Business rules",
                          difficulty="easy", requirements=["Apply the requested discount.",
                                                          "Reject invalid discounts."])
    return e


def run(tmp_path, providers, **kwargs):
    e = evidence(tmp_path)
    return benchmark(e, ["task-001"], providers, tmp_path / "report", fixture=True,
                     source_loader=load_source, sandbox=MatrixSandbox(), **kwargs)


def test_balanced_matrix_persists_equal_budgets_and_prompts(tmp_path):
    providers = {"a": Solver("fixture-a"), "b": Solver("fixture-b")}
    report = run(tmp_path, providers, repetitions=2)
    assert report["complete"] and not report["comparable"] and report["fixture"]
    assert report["expected_attempts"] == 4 and len(report["records"]) == 4
    assert [r["model"] for r in report["records"]] == ["a", "b", "b", "a"]
    assert {r["promptSha256"] for r in report["records"]} == {report["records"][0]["promptSha256"]}
    assert all(r["budget"] == {"tokens": 30000, "seconds": 180} for r in report["records"])
    assert all(r["outcome"] == "pass" and r["tokens"] == 42 and r["costUsd"] == 0 for r in report["records"])
    assert providers["a"].prompts == providers["b"].prompts
    assert json.loads((tmp_path / "report/benchmark.json").read_text()) == report
    assert (tmp_path / "report").stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize("mode,reason", [("rate", "provider_rate_limit"), ("unknown", "provider_usage_unresolved")])
def test_stops_on_provider_block_or_unverified_cost(tmp_path, mode, reason):
    other = Solver("fixture-b")
    report = run(tmp_path, {"a": Solver("fixture-a", mode), "b": other})
    assert report["stop_reason"] == reason
    assert not report["complete"] and not other.prompts
    assert report["records"][0]["outcome"] == "error"


def test_invalid_patch_is_failed_attempt_not_infrastructure(tmp_path):
    report = run(tmp_path, {"a": Solver("fixture-a", "invalid"), "b": Solver("fixture-b")}, repetitions=1)
    assert report["complete"] and report["records"][0]["category"] == "invalid_solution"
    assert report["records"][0]["outcome"] == "fail"


def test_failed_replay_blocks_all_provider_requests(tmp_path):
    e = evidence(tmp_path)
    e["tasks"][0]["testPatch"] += "tampered"
    providers = {"a": Solver("fixture-a"), "b": Solver("fixture-b")}
    report = benchmark(e, ["task-001"], providers, tmp_path / "report", fixture=True,
                       source_loader=load_source, sandbox=MatrixSandbox())
    assert report["stop_reason"] == "replay_failed"
    assert not report["records"] and not any(p.prompts for p in providers.values())


@pytest.mark.parametrize("kind", ["duplicate_model", "duplicate_task", "one_model", "budget", "live_fixture"])
def test_invalid_plan(tmp_path, kind):
    e = evidence(tmp_path)
    providers = {"a": Solver("fixture-a"), "b": Solver("fixture-b")}
    ids = ["task-001"]
    reps, tokens, fixture = 3, 30000, True
    if kind == "duplicate_model":
        providers["b"].model = providers["a"].model
    elif kind == "duplicate_task":
        ids *= 2
    elif kind == "one_model":
        del providers["b"]
    elif kind == "budget":
        tokens = 500000
    else:
        fixture = False
    with pytest.raises(ValueError):
        validate_plan(e, ids, providers, reps, tokens, 180, fixture)


@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST") != "1", reason="Requires real sandbox")
def test_two_solver_matrix_with_real_containers(tmp_path):
    report = benchmark(evidence(tmp_path), ["task-001"],
                       {"a": Solver("fixture-a"), "b": Solver("fixture-b", "invalid")},
                       tmp_path / "report", repetitions=1, fixture=True,
                       source_loader=load_source, sandbox=runner_for("python-unittest-v1"))
    assert report["complete"] and [r["outcome"] for r in report["records"]] == ["pass", "fail"], report
