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
