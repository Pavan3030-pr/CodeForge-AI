"""Deterministic curation tests without network or production records."""
import copy
import json
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from curate_dataset import canonical, curate, digest, main, load_run


def evidence(run="a", **changes):
    task = {"id": "task-001", "title": "Bounded discount", "family": "Business rules",
            "difficulty": "easy", "requirements": ["Subtract a valid discount.", "Reject negative discount."],
            "referencePatch": "+reference", "testPatch": "+independent",
            "status": "accepted", "checks": [{"name": name, "outcome": "pass"} for name in
                    ["baseline_feature", "reference_feature", "regression", "repeatability", "mutation_detection"]],
            "repeatsPassed": 3, "repeatsTotal": 3, "mutantsKilled": 3, "mutantsTotal": 3}
    task.update(changes)
    return {"schemaVersion": 1, "runId": run, "repository": "https://github.com/acme/shop",
            "commit": "a" * 40, "provenance": {"adapter": "python-unittest-v1", "fixtureOnly": True},
            "tasks": [task]}


def test_dedup_version_and_stable_order():
    a = canonical(evidence())
    b = canonical(evidence("b", requirements=["Reject negative discount.", "Subtract a valid discount."]))
    r = curate([a, b, a])
    assert r == curate([b, a])
    assert len(r["sourceFiles"]) == 2 and len(r["tasks"]) == 1
    assert len(r["tasks"][0]["sourceRecords"]) == 2
    assert all(x["claim"] == "fixture" for x in r["sourceFiles"])
    assert not r["provenanceVerified"] and not r["submissionReady"] and r["modelCalls"] == 0
    assert r["datasetSha256"] == digest(canonical({k:v for k,v in r.items() if k != "datasetSha256"}))


@pytest.mark.parametrize("change", [{"referencePatch": "+different"}, {"testPatch": "+different"},
                                     {"difficulty": "hard"}])
def test_conflict_quarantines_every_version(change):
    r = curate([canonical(evidence()), canonical(evidence("b", **change))])
    assert not r["tasks"] and len(r["conflicts"]) == 1 and len(r["conflicts"][0]["versions"]) == 2


@pytest.mark.parametrize("change", [{"mutantsKilled": 2}, {"mutantsTotal": 2, "mutantsKilled": 2},
                                     {"repeatsPassed": 2}, {"checks": []}, {"status": "rejected"},
                                     {"mutantsKilled": True}, {"referencePatch": ""},
                                     {"requirements": ["Same words", " same   WORDS "]}])
def test_reject_weak_or_duplicate_evidence(change):
    r = curate([canonical(evidence(**change))])
    assert not r["tasks"] and len(r["excluded"]) == 1


def test_distinct_revision_and_filters():
    b = evidence("b")
    b["commit"] = "b"*40
    r = curate([canonical(evidence()), canonical(b)])
    assert len(r["tasks"]) == 2
    assert not curate([canonical(b)], difficulty="hard")["tasks"]
    assert not curate([canonical(b)], family="Authorization")["tasks"]


def test_invalid_identity_and_duplicate_task():
    e = evidence()
    e["tasks"].append(copy.deepcopy(e["tasks"][0]))
    with pytest.raises(ValueError):
        load_run(canonical(e))
    e = evidence()
    e["repository"] = "https://github.com.evil.example/acme/shop"
    with pytest.raises(ValueError):
        load_run(canonical(e))


def test_cli_exclusive_private_output(tmp_path, monkeypatch):
    src, out = tmp_path/"source.json", tmp_path/"dataset.json"
    src.write_bytes(canonical(evidence()))
    monkeypatch.setattr(sys, "argv", ["curate_dataset", str(src), "--out", str(out)])
    assert main() == 0
    initial = out.read_bytes()
    assert out.stat().st_mode & 0o777 == 0o600
    assert json.loads(initial)["kind"] == "private-curated-dataset"
    assert main() == 2 and out.read_bytes() == initial

def test_case_sensitive_requirements_are_not_rewritten():
    a = evidence(requirements=["Return the literal OK.", "Reject negative discount."])
    b = evidence("b", requirements=["Return the literal ok.", "Reject negative discount."])
    r = curate([canonical(a), canonical(b)])
    assert not r["tasks"] and len(r["conflicts"]) == 1
    single = curate([canonical(a)])
    assert single["tasks"][0]["requirements"] == sorted(a["tasks"][0]["requirements"])


def test_filter_cannot_hide_conflicting_versions():
    r = curate([canonical(evidence()), canonical(evidence("b", difficulty="hard"))], difficulty="easy")
    assert not r["tasks"] and len(r["conflicts"]) == 1
