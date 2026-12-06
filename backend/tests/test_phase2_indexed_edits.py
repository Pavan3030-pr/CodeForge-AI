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


def test_numbered_source_rejects_invalid_headers_and_targets(baseline, tmp_path):
    root, path, _, _, _ = baseline
    oversized = path.parent / 'large.py'
    oversized.write_text('#' * 500001)
    outside = tmp_path.parent / (tmp_path.name + '-outside.py')
    outside.write_text('pass\n')
    link = path.parent / 'outside.py'
    link.symlink_to(outside)
    long = path.parent / 'long.py'
    long.write_text('pass\n' * 50)
    try:
        context = '\n'.join([
            '[src/click/../click/types.py:1-1]',
            '[src/click/missing.py:1-1]',
            '[src/click/large.py:1-1]',
            '[src/click/outside.py:1-1]',
            '[src/click/types.py:0-1]',
            '[src/click/types.py:1-6]',
            '[src/click/long.py:1-46]',
        ])
        assert numbered_source(root, context) == ({}, '')
    finally:
        outside.unlink()


@pytest.mark.parametrize('response', [
    {'range_edits': [edit()], 'patch': 'ambiguous'},
    {'range_edits': []},
    {'range_edits': 'not an array'},
    {'range_edits': [edit()] * 13},
    {'range_edits': [None]},
    {'range_edits': [{'source': 'S1'}]},
    {'range_edits': [edit(new='x' * 12001)]},
    {'range_edits': [edit(new='\x00')]},
    {'range_edits': [edit(new='\r')]},
])
def test_rejects_malformed_coordinate_response(baseline, response):
    root, _, _, inventory, _ = baseline
    with pytest.raises(ValueError):
        coordinate_patch(root, response, inventory)


def test_too_many_coordinate_files(baseline):
    root, path, _, _, _ = baseline
    inventory = {}
    for i in range(5):
        name = f'file{i}.py'
        (path.parent / name).write_text('x = 0\n')
        inventory[f'S{i}'] = (f'src/click/{name}', 1, 1)
    with pytest.raises(ValueError, match='Too many'):
        coordinate_patch(root, {'range_edits': [edit(1, 1, 'x = 1', f'S{i}') for i in range(5)]}, inventory)


def test_removed_target_rejected(baseline):
    root, path, _, inventory, _ = baseline
    path.unlink()
    with pytest.raises(ValueError, match='Invalid indexed target'):
        coordinate_patch(root, {'range_edits': [edit()]}, inventory)


def test_canceling_edits_rejected(baseline):
    root, path, _, inventory, _ = baseline
    path.write_text('x = 0\ny = 1\n')
    with pytest.raises(ValueError, match='No net indexed source change'):
        coordinate_patch(root, {'range_edits': [edit(1, 1, ''), edit(2, 2, 'x = 0\ny = 1')]}, inventory)


@pytest.mark.parametrize('context', ['plain context', '\nSpecification: []', '\nSpecification: {}', '\nSpecification: invalid'])
def test_compact_context_fallback(context):
    assert compact_test_context(context, ['req']) == context


def test_compact_context_bounds_hints():
    context = 'def ' + 'x' * 300 + '():\n    pass\n' + '\nSpecification: ' + json.dumps({'requirements': ['req']})
    assert 'xxx' not in compact_test_context(context, ['req'])


@pytest.mark.parametrize('code', [None, 'x' * 25001])
def test_named_trace_rejects_invalid_code(code):
    with pytest.raises(ValueError):
        named_trace(code, ['req'])


def test_named_trace_ignores_imports_and_helpers():
    code = 'import click\ndef helper():\n    pass\ndef test_r1_check():\n    assert True\n'
    assert named_trace(code, ['req']) == [{'requirement': 1, 'tests': ['test_r1_check']}]


def test_reference_legacy_response_with_numbered_source(baseline):
    root, _, context, _, _ = baseline
    class Provider:
        def generate(self, role, prompt, budget):
            return {'edits': [{'path': 'src/click/types.py', 'old': 'def b():\n    return 0', 'new': 'def b():\n    return 1'}]}
    assert '+    return 1' in reference(Provider(), None, context, root=root)


def test_legacy_embedded_trace_with_numbered_source(baseline):
    _, _, context, _, _ = baseline
    code = 'def test_a():\n    assert True\n\ndef test_b():\n    assert True\n'
    trace = [{'requirement': 1, 'tests': ['test_a']}, {'requirement': 2, 'tests': ['test_b']}]
    class Provider:
        def generate(self, role, prompt, budget):
            return {'code': code + 'trace = ' + repr(trace) + '\n'}
    result, mapping = independent_tests(Provider(), None, context, ['b returns one', 'b accepts flag'])
    assert result == code and len(mapping) == 2


@pytest.mark.parametrize('legacy', [False, True])
def test_indexed_mutation_adapter(baseline, monkeypatch, legacy):
    from codeforge.competition import factory
    from codeforge.contracts import Spec

    root, _, context, _, _ = baseline
    spec = Spec(title='Opt-in b feature', family='Business rules', difficulty='easy', requirements=['b returns one', 'b accepts flag'])
    code = 'def test_r1_value():\n    assert True\n\ndef test_r2_flag():\n    assert True\n'
    ids = ['test_feature.py::test_r1_value', 'test_feature.py::test_r2_flag']
    nop = {'reward': 0, 'regression': {'failed': []}, 'feature': {'failed': ids, 'passed': [], 'ids': ids}}
    oracle = {'reward': 1, 'regression': {'failed': []}, 'feature': {'failed': [], 'passed': ids, 'ids': ids}}

    class Provider:
        def generate(self, role, prompt, budget):
            if role == 'reference developer':
                return {'range_edits': [edit()]}
            if role == 'independent test writer':
                return {'code': code}
            assert role == 'adversarial mutation'
            assert 'Numbered ORIGINAL baseline source' in prompt
            assert 'test_r1_value' not in prompt
            if legacy:
                return {'variants': [{'edits': [{'path': 'src/click/types.py', 'old': 'def b():\n    return 0', 'new': f'def b():\n    return {i}'}]} for i in (2, 3, 4)]}
            return {'variants': [{'range_edits': [edit(new=f'    return {i}')]} for i in (2, 3, 4)]}

    def validate_patch(root, patch):
        subprocess.run(['git', 'apply', '--check', '-'], cwd=root, input=patch, text=True, check=True)

    def write_task(root, task, *args):
        task.mkdir()
        return {'instruction.md': 'test-hash'}

    def validate_strength(root, task, spec, patch, tests, baseline, nop, oracle, proposed, folder, budget, progress):
        assert len(proposed) == 3 and len(set(proposed)) == 3
        for i, mutation in enumerate(proposed, 2):
            validate_patch(root, mutation)
            assert f'+    return {i}' in mutation
        return [], []

    monkeypatch.setattr(factory, 'validate_patch', validate_patch)
    monkeypatch.setattr(factory, 'write_task', write_task)
    monkeypatch.setattr(factory, 'validate_matrix', lambda *args: (nop, oracle))
    monkeypatch.setattr(factory, 'validate_strength', validate_strength)
    candidate = root / 'candidate'
    candidate.mkdir()
    task, result = factory.build_candidate(root, candidate, Provider(), None, spec, context, {})
    assert task.is_dir() and result['first_matrix_passed']
    assert all(row['nop_failed'] and row['oracle_passed'] for row in result['traceability'])
