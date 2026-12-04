"""Replay validates exact saved patches with no model calls."""
import os
import sys
from pathlib import Path
import pytest
from codeforge.adapters import runner_for
from codeforge.budget import Budget
from codeforge.contracts import UniversalRunConfig
from codeforge.pipeline import patch_for, fingerprint
from codeforge.sandbox import Result
from test_pipeline import load_source, REFERENCE, TESTS, FixtureProvider
from test_contracts import config

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from replay_universal import replay, apply_record, sha


def evidence_fixture(tmp_path):
    source = load_source(None, tmp_path / "fixture", None)
    cfg = UniversalRunConfig.model_validate({**config().model_dump(), "adapter": source.adapter,
                                            "difficulty": "easy", "authorized": True})
    reference = patch_for(source.root, {"shop.py": REFERENCE})
    test = patch_for(source.root, {"codeforge_checks/test_feature.py": TESTS})
    variants = FixtureProvider().generate("adversarial mutation", "", Budget(1000, 60))["variants"]
    return {"schemaVersion": 1, "runId": "fixture", "repository": cfg.repository,
            "commit": source.commit, "provenance": {"configuration": cfg.model_dump(),
            "adapter": source.adapter, "originalRegressionTests": 1}, "tasks": [{
                "id": "task-001", "status": "accepted", "referencePatch": reference, "testPatch": test,
                "checks": [{"name": n, "outcome": "pass"} for n in
                           ("baseline_feature", "reference_feature", "regression", "repeatability", "mutation_detection")],
                "repeatsPassed": 3, "repeatsTotal": 3, "mutantsKilled": 3, "mutantsTotal": 3,
                "repeatEvidence": [{"attempt": n, "passed": True} for n in range(1, 4)],
                "passport": {"commit": source.commit, "featureTests": 3,
                             "referenceSha256": sha(reference), "testSha256": sha(test)},
                "mutationEvidence": [{"sha256": fingerprint(v["files"]), "killed": True, "regressionPassed": True,
                    "patch": patch_for(source.root, v["files"])} for v in variants]}]}


class Sandbox:
    def __init__(self, fail=False):
        self.fail = fail

    def run(self, root, directory, budget):
        if directory == "tests":
            return Result(tests=1, exit_code=0)
        if root.name.startswith("reference"):
            return Result(tests=3, exit_code=0 if not self.fail else 1)
        return Result(tests=3, failures=1, exit_code=1)


@pytest.mark.parametrize("fail", [False, True])
def test_replay_is_pinned_and_reports_actual_results(tmp_path, fail):
    evidence = evidence_fixture(tmp_path)
    def loader(cfg, root, budget):
        assert cfg.ref == evidence["commit"]
        return load_source(cfg, root, budget)
    report = replay(evidence, "task-001", source_loader=loader, sandbox=Sandbox(fail))
    assert report["passed"] is not fail
    assert report["modelCalls"] == 0 and len(report["checks"]) == 7
    assert report["commit"] == evidence["commit"]
    assert len(report["sourceTaskSha256"]) == 64


@pytest.mark.parametrize("kind", ["hash", "duplicate", "scope", "commit", "rejected"])
def test_replay_rejects_bad_evidence(tmp_path, kind):
    e = evidence_fixture(tmp_path)
    t = e["tasks"][0]
    if kind == "hash":
        t["testPatch"] += "\n"
    elif kind == "duplicate":
        t["mutationEvidence"][1] = t["mutationEvidence"][0]
    elif kind == "scope":
        t["referencePatch"] = t["referencePatch"].replace("shop.py", "tests/test_shop.py")
        t["passport"]["referenceSha256"] = sha(t["referencePatch"])
    elif kind == "commit":
        e["commit"] = "b" * 40
    else:
        t["status"] = "rejected"
    with pytest.raises(ValueError):
        replay(e, "task-001", source_loader=load_source, sandbox=Sandbox())


def test_noncanonical_patch_rejected(tmp_path):
    source = load_source(None, tmp_path / "source", None)
    p = patch_for(source.root, {"shop.py": REFERENCE})
    with pytest.raises(ValueError):
        apply_record(source, p + "\n", source.editable, Budget(1000, 60), tmp_path)


@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST") != "1", reason="Requires real sandbox")
def test_real_replay(tmp_path):
    e = evidence_fixture(tmp_path)
    report = replay(e, "task-001", source_loader=load_source, sandbox=runner_for("python-unittest-v1"))
    assert report["passed"], report

@pytest.mark.parametrize("change", [
    {"checks": []}, {"mutantsKilled": 2}, {"mutantsTotal": 4}, {"repeatsPassed": True},
    {"repeatEvidence": [{"attempt": 1, "passed": True}]*3},
])
def test_replay_rejects_inconsistent_acceptance_claims_before_loading(tmp_path, change):
    e = evidence_fixture(tmp_path)
    e["tasks"][0].update(change)
    def forbidden(*args):
        pytest.fail("Malformed evidence reached source loading")
    with pytest.raises(ValueError):
        replay(e, "task-001", source_loader=forbidden, sandbox=Sandbox())


def test_replay_rejects_mutant_without_regression_claim(tmp_path):
    e = evidence_fixture(tmp_path)
    e["tasks"][0]["mutationEvidence"][0]["regressionPassed"] = False
    with pytest.raises(ValueError):
        replay(e, "task-001", source_loader=load_source, sandbox=Sandbox())

def test_trace_passport_rejects_tampering(tmp_path):
    e = evidence_fixture(tmp_path)
    t = e["tasks"][0]
    t["traceability"] = {"schemaVersion": 1, "status": "unavailable"}
    t["passport"]["traceabilitySha256"] = "0" * 64
    def forbidden(*args):
        pytest.fail("Tampered trace reached execution")
    with pytest.raises(ValueError, match="Traceability passport"):
        replay(e, "task-001", source_loader=forbidden, sandbox=Sandbox())


@pytest.mark.parametrize("match", [True, False])
def test_mapped_trace_compares_actual_case_outcomes(tmp_path, match):
    from codeforge.traceability import trace_report
    e = evidence_fixture(tmp_path)
    t = e["tasks"][0]
    t["requirements"] = ["Apply discount", "Reject invalid discounts"]
    baseline = {"case-1": "fail", "case-2": "pass", "case-3": "pass"}
    reference = {k: "pass" for k in baseline}
    for r in t["repeatEvidence"]:
        r["cases"] = reference
    for m in t["mutationEvidence"]:
        m["cases"] = baseline
    t["traceability"] = trace_report(t["requirements"], [
        {"requirement": 1, "tests": ["case-1"]},
        {"requirement": 2, "tests": ["case-2", "case-3"]}],
        baseline, t["repeatEvidence"], t["mutationEvidence"])
    t["passport"]["traceabilitySha256"] = fingerprint(t["traceability"])
    class CaseSandbox(Sandbox):
        def run(self, root, directory, budget):
            if directory == "tests":
                return Result(tests=1, exit_code=0)
            if root.name.startswith("reference"):
                return Result(tests=3, exit_code=0, cases=reference)
            observed = baseline if match else {"case-1": "pass", "case-2": "fail", "case-3": "pass"}
            return Result(tests=3, failures=1, exit_code=1, cases=observed)
    report = replay(e, "task-001", source_loader=load_source, sandbox=CaseSandbox())
    assert report["passed"] is match
    assert report["traceCasesMatched"] is match
