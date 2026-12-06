import json
import subprocess

import pytest

from codeforge.competition.factory import independent_tests, reference
from codeforge.competition.indexed_edits import (
    compact_test_context, coordinate_patch, named_trace, numbered_source,
)
from codeforge.competition.policy import check_source_change
from codeforge.competition.traceability import validate_trace


@pytest.fixture
def baseline(tmp_path):
    path = tmp_path / "src/click/types.py"
    path.parent.mkdir(parents=True)
    path.write_text("def a():\n    return 0\n\ndef b():\n    return 0\n")
    context = "[src/click/types.py:1-5]\n" + path.read_text() + "\nSpecification: " + json.dumps({"title": "Opt-in b", "requirements": ["b returns one", "b accepts flag"]})
    inventory, numbered = numbered_source(tmp_path, context)
    return tmp_path, path, context, inventory, numbered


def edit(start=5, end=5, new="    return 1", source="S1"):
    return {"source": source, "start": start, "end": end, "new": new}


def test_repeated_anchor_resolves_exact_line_and_git_applies(baseline):
    root, path, _, inventory, numbered = baseline
    assert "5:     return 0" in numbered
    patch = coordinate_patch(root, {"range_edits": [edit()]}, inventory)
    subprocess.run(["git", "apply", "--check", "-"], input=patch, text=True, cwd=root, check=True)
    subprocess.run(["git", "apply", "-"], input=patch, text=True, cwd=root, check=True)
    assert path.read_text() == "def a():\n    return 0\n\ndef b():\n    return 1\n"


@pytest.mark.parametrize("edits", [[edit(source="S9")], [edit(0, 2)], [edit(5, 6)], [edit(True, 2)], [edit(5, 5, "    return 0")], [edit(), edit()], [edit(4, 5, "def b():\n    return 1"), edit()]])
def test_invalid_or_overlapping_ranges_rejected(baseline, edits):
    root, _, _, inventory, _ = baseline
    with pytest.raises(ValueError):
        coordinate_patch(root, {"range_edits": edits}, inventory)


def test_syntax_rejected(baseline):
    root, _, _, inventory, _ = baseline
    with pytest.raises(SyntaxError):
        coordinate_patch(root, {"range_edits": [edit(new="    return (")]}, inventory)


def test_source_policy_still_rejects_sensitive_capability(baseline):
    root, path, _, inventory, _ = baseline
    patch = coordinate_patch(root, {"range_edits": [edit(new="    return eval('1')")]}, inventory)
    before = path.read_text()
    subprocess.run(["git", "apply", "-"], input=patch, text=True, cwd=root, check=True)
    with pytest.raises(ValueError):
        check_source_change(before, path.read_text())


def test_reference_adapter_uses_coordinate_protocol(baseline):
    root, _, context, _, _ = baseline
    class Provider:
        def generate(self, role, prompt, budget):
            assert role == "reference developer"
            assert '"range_edits"' in prompt and "5:     return 0" in prompt
            return {"range_edits": [edit()]}
    assert "+    return 1" in reference(Provider(), None, context, root=root)


def test_test_context_omits_source_bodies(baseline):
    _, _, context, _, _ = baseline
    compact = compact_test_context(context, ["b returns one", "b accepts flag"])
    assert "return 0" not in compact and "def b()" in compact and "b accepts flag" in compact


def test_test_adapter_preserves_trace_gate(baseline):
    _, _, context, _, _ = baseline
    code = "def test_r1_value():\n    assert True\n\ndef test_r2_flag():\n    assert True\n"
    class Provider:
        def generate(self, role, prompt, budget):
            assert role == "independent test writer" and "return 0" not in prompt
            return {"code": code}
    result, trace = independent_tests(Provider(), None, context, ["b returns one", "b accepts flag"])
    assert result == code and len(trace) == 2


def test_missing_requirement_rejected():
    code = "def test_r1_a():\n    assert True\n\ndef test_r1_b():\n    assert True\n"
    with pytest.raises(ValueError):
        validate_trace(code, ["a", "b"], named_trace(code, ["a", "b"]))


def test_unknown_requirement_rejected():
    with pytest.raises(ValueError):
        named_trace("def test_r3_a():\n    assert True\n", ["a", "b"])


def test_legacy_trace_response_still_supported(baseline):
    _, _, context, _, _ = baseline
    code = "def test_a():\n    assert True\n\ndef test_b():\n    assert True\n"
    class Provider:
        def generate(self, role, prompt, budget):
            return {"code": code, "trace": [{"requirement": 1, "tests": ["test_a"]}, {"requirement": 2, "tests": ["test_b"]}]}
    assert len(independent_tests(Provider(), None, context, ["b returns one", "b accepts flag"])[1]) == 2
