import pytest
from pydantic import ValidationError
from codeforge.contracts import RunConfig
from codeforge.repository import safe_path
from codeforge.budget import Budget, BudgetExceeded
from codeforge.pipeline import fingerprint

def config(**updates):
    return RunConfig.model_validate({"repository":"https://github.com/example/shop","ref":"main","count":1,
        "families":["Business rules"],"maxTokens":100000,"maxSeconds":180, **updates})

@pytest.mark.parametrize("url", ["http://github.com/a/b","https://github.com.evil/a/b",
    "https://a:b@github.com/a/b","https://github.com/a/b?token=x","file:///etc/passwd",
    "https://github.com/a/b/issues"])
def test_rejects_invalid_url(url):
    with pytest.raises(ValidationError):
        config(repository=url)

@pytest.mark.parametrize("ref", ["--upload-pack=bad","../main","main//other","main.lock","main/"])
def test_rejects_invalid_ref(ref):
    with pytest.raises(ValidationError):
        config(ref=ref)

@pytest.mark.parametrize("name", ["../../etc/passwd","/etc/passwd","a/../b","codeforge_checks/test.py",".git/config","a\\b"])
def test_unsafe_paths(name):
    with pytest.raises(ValueError):
        safe_path(name)

def test_budget_enforced():
    b = Budget(1000, 60)
    b.charge(600)
    assert b.remaining_tokens == 400
    with pytest.raises(BudgetExceeded):
        b.charge(401)
    assert b.used_tokens == 1001 and b.remaining_tokens == -1

def test_fingerprints_stable():
    assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})

def test_duplicate_families():
    with pytest.raises(ValidationError):
        config(families=["Business rules", "Business rules"])
