import pytest
from codeforge.traceability import case_outcomes, trace_report

BASE = {"case-1": "fail", "case-2": "pass"}
REF = {"case-1": "pass", "case-2": "pass"}
MAP = [{"requirement": 1, "tests": ["case-1"]}, {"requirement": 2, "tests": ["case-2"]}]
REQ = ["Change specified behavior", "Preserve original behavior"]


def counts(cases):
    return {"tests": 2, "failures": 1, "errors": 0, "cases": cases}


def test_case_counts_consistent():
    assert case_outcomes(counts(BASE)) == BASE


@pytest.mark.parametrize("cases", [None, {}, {"a": "fail"}, {"a": "fail", "b": "fail"},
    {"a": "error", "b": "pass"}, {"a": "unknown", "b": "pass"}, {"a": 1, "b": "pass"},
    {"": "fail", "b": "pass"}, {"a b": "fail", "b": "pass"}, {"é": "fail", "b": "pass"},
    {"a"*201: "fail", "b": "pass"}, {1: "fail", "b": "pass"}])
def test_invalid_case_inventory_is_unavailable(cases):
    assert case_outcomes(counts(cases)) == {}


def report(mapping=MAP, baseline=BASE, repeats=None, mutations=None):
    return trace_report(REQ, mapping, baseline,
                        [{"cases": REF}]*3 if repeats is None else repeats,
                        [{"sha256": "a"*64, "cases": BASE}] if mutations is None else mutations)


def test_mapping_preserves_observations():
    r = report()
    assert r["status"] == "mapped"
    assert r["requirements"] == [
        {"requirement": 1, "tests": ["case-1"], "baselineFailures": 1, "referencePassed": True, "mutationsDetected": 1},
        {"requirement": 2, "tests": ["case-2"], "baselineFailures": 0, "referencePassed": True, "mutationsDetected": 0}]
    assert r["baseline"] == BASE and len(r["reference"]) == 3
    failed = report(repeats=[{"cases": BASE}]*3)
    assert not failed["requirements"][0]["referencePassed"]


@pytest.mark.parametrize("mapping,baseline", [(MAP, {}), ([], BASE)])
def test_unavailable_mapping(mapping, baseline):
    assert report(mapping, baseline)["status"] == "unavailable"


@pytest.mark.parametrize("mapping", [
    [{"requirement": True, "tests": ["case-1"]}], [{"requirement": 0, "tests": ["case-1"]}],
    [{"requirement": 3, "tests": ["case-1"]}], MAP + [MAP[0]],
    [{"requirement": 1, "tests": "case-1"}], [{"requirement": 1, "tests": []}],
    [{"requirement": 1, "tests": [1]}], [{"requirement": 1, "tests": ["case-1", "case-1"]}],
    [{"requirement": 1, "tests": ["missing"]}], MAP[:1],
    [MAP[0], {"requirement": 2, "tests": ["case-1"]}]
])
def test_mapping_must_cover_actual_unique_cases(mapping):
    assert report(mapping)["status"] == "incomplete"


@pytest.mark.parametrize("repeats,mutations", [([], None), ([{"cases": {}}]*3, None),
                                             (None, [{"sha256": "a", "cases": {}}])])
def test_incomplete_runner_observations(repeats, mutations):
    assert report(repeats=repeats, mutations=mutations)["status"] == "incomplete"
