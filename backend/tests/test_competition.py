import pytest
from codeforge.competition.packaging import feature_ids
from codeforge.competition.harbor import accepted

def test_feature_ids():
    assert feature_ids("def test_a():\n    assert True\ndef test_b():\n    assert True\n")==["test_feature.py::test_a","test_feature.py::test_b"]

@pytest.mark.parametrize("source",["def test_a():\n    pass", "@pytest.mark.parametrize('x',[1])\ndef test_a(x):\n    pass\ndef test_b():\n    pass"])
def test_invalid_feature_collection(source):
    with pytest.raises(ValueError):
        feature_ids(source)

def record(reward,passed,failed,regression_failed=False):
    return {"reward":reward,"regression":{"failed":["existing"] if regression_failed else []},
            "feature":{"ids":["a","b"],"passed":passed,"failed":failed}}

def test_matrix():
    nop=record(0,[],["a","b"])
    oracle=record(1,["a","b"],[])
    assert accepted(nop,oracle)
    assert not accepted(record(0,[],["a","b"],True),oracle)
    assert not accepted(record(.5,["a"],["b"]),oracle)
    assert not accepted(nop,record(0,[],["a","b"]))

from codeforge.competition.quality import mutation_gate, mutation_killed, patch_fingerprint, requirement_overlap

def test_mutation_gate_requires_three_distinct_kills():
    records=[{"fingerprint":str(i),"killed":True} for i in range(3)]
    assert mutation_gate(records)
    assert not mutation_gate(records[:2])
    assert not mutation_gate([records[0]]*3)
    assert not mutation_gate([*records[:2],{"fingerprint":"2","killed":False}])

def test_mutation_behavior_not_regression_failure():
    reference={"feature":{"ids":["a","b"]},"regression":{"ids":["old"],"passed":["old"]}}
    trial={"reward":.5,"feature":{"ids":["a","b"],"passed":["a"],"failed":["b"],"invalid":[],"skipped":[]},"regression":{"ids":["old"],"passed":["old"],"failed":[]}}
    assert mutation_killed(trial,reference)
    assert not mutation_killed({**trial,"regression":{"ids":["old"],"passed":[],"failed":["old"]}},reference)
    assert not mutation_killed({**trial,"reward":1},reference)

def test_variation_fingerprints():
    assert patch_fingerprint("+foo = 1\n") == patch_fingerprint("+foo=1\n")
    assert patch_fingerprint("+foo=1") != patch_fingerprint("+foo=2")
    assert requirement_overlap(["Add a new flag"],["Add a new flag"]) == 1
