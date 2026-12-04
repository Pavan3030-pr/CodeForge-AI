import json
import os
import shutil
import subprocess
import pytest
from codeforge.pipeline import Pipeline, checked_changes
from codeforge.contracts import Changes
from codeforge.repository import analyze
from codeforge.sandbox import DockerSandbox
from test_contracts import config

ORIGINAL = """def total(price, discount=0):
    return price
"""
REFERENCE = """def total(price, discount=0):
    if discount < 0 or discount > price:
        raise ValueError("invalid discount")
    return price - discount
"""
TESTS = """import unittest
from shop import total

class CouponTests(unittest.TestCase):
    def test_discount(self):
        self.assertEqual(total(100, 20), 80)
    def test_negative(self):
        with self.assertRaises(ValueError):
            total(100, -1)
    def test_excess(self):
        with self.assertRaises(ValueError):
            total(100, 101)
"""
REGRESSION = """import unittest
from shop import total

class OriginalTests(unittest.TestCase):
    def test_price(self):
        self.assertEqual(total(100), 100)
"""

def load_source(_config, root, _budget):
    root.mkdir()
    (root / "shop.py").write_text(ORIGINAL)
    (root / "tests").mkdir()
    (root / "tests" / "test_shop.py").write_text(REGRESSION)
    return analyze(root, "a" * 40)

class FixtureProvider:
    model = "deterministic-ci-fixture"
    """Deterministic CI fixture, not live AI output."""
    def generate(self, role, prompt, budget):
        budget.charge(100)
        if role == "requirements":
            return {"title":"Apply bounded discount", "family":"Business rules", "difficulty":"easy",
                "requirements":["Subtract valid discount from price.", "Reject negative or excessive discount."]}
        if role == "reference implementation":
            return {"files":{"shop.py":REFERENCE}}
        if role == "independent test":
            assert "REFERENCE CHANGES" not in prompt
            assert REFERENCE not in prompt
            return {"code":TESTS, "trace":[
                {"requirement":1, "tests":["test_feature.CouponTests.test_discount"]},
                {"requirement":2, "tests":["test_feature.CouponTests.test_negative","test_feature.CouponTests.test_excess"]}]}
        if role == "independent solver":
            assert REFERENCE not in prompt
            assert TESTS not in prompt
            return {"files":{"shop.py":REFERENCE}}
        if role == "adversarial mutation":
            assert TESTS not in prompt
            return {"variants":[{"files":{"shop.py":code}} for code in [
                REFERENCE.replace("price - discount","price"),
                REFERENCE.replace("discount < 0 or discount > price","discount > price"),
                REFERENCE.replace("discount < 0 or discount > price","discount < 0")]]}
        raise AssertionError(role)

def test_scope_rejects_test_changes(tmp_path):
    source = load_source(None, tmp_path / "source", None)
    with pytest.raises(ValueError):
        checked_changes(source, Changes(files={"tests/test_shop.py":"pass"}))

@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST") != "1", reason="Requires built Docker sandbox image")
def test_real_container_validation():
    assert shutil.which("docker")
    subprocess.run(["docker","image","inspect","codeforge-sandbox:local"], check=True, capture_output=True)
    stages = []
    result = Pipeline(FixtureProvider(), DockerSandbox()).execute(
        config(), "fixture-run", lambda *s: stages.append(s), source_loader=load_source)
    assert result["provenance"]["accepted"] == 1, json.dumps(result, indent=2)
    task = result["tasks"][0]
    assert task["status"] == "accepted"
    assert task["repeatsPassed"] == 3
    assert task["mutantsKilled"] == task["mutantsTotal"] == 3
    assert all(c["outcome"] == "pass" for c in task["checks"])
    assert result["benchmarks"][0]["outcome"] == "pass"
    assert result["benchmarks"][0]["model"] == "deterministic-ci-fixture"
    assert task["passport"]["commit"] == result["commit"]
    assert len(task["repeatEvidence"]) == 3
    assert task["traceability"]["status"] == "mapped"
    assert len(task["traceability"]["requirements"]) == 2
    assert all(r["referencePassed"] for r in task["traceability"]["requirements"])
    assert len(task["passport"]["traceabilitySha256"]) == 64
    assert all(m["patch"] for m in task["mutationEvidence"])
    assert "_test_source" not in task
    assert stages[-1][:2] == ("export","passed")

@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST") != "1", reason="Requires built Docker sandbox image")
def test_sandbox_restrictions(tmp_path):
    from codeforge.budget import Budget
    root = tmp_path / "source"
    root.mkdir(mode=0o755)
    (root / "tests").mkdir()
    (root / "tests" / "test_boundary.py").write_text("""import unittest, os, socket
class Boundary(unittest.TestCase):
    def test_user(self):
        self.assertNotEqual(os.getuid(), 0)
    def test_readonly(self):
        with self.assertRaises(OSError):
            open('/workspace/should-not-exist','w')
    def test_network(self):
        with self.assertRaises(OSError):
            socket.create_connection(('1.1.1.1', 443), timeout=1)
""")
    result = DockerSandbox().run(root, "tests", Budget(1000, 60))
    assert result.passed, result
