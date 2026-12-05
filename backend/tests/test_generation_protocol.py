import subprocess
from types import SimpleNamespace
import pytest
from codeforge.competition.generation_protocol import recount_patch, citation_inventory, resolve_citations


def test_hunks(tmp_path):
    p = tmp_path / 'file.py'
    p.write_text('a = 1\nb = 2\n')
    subprocess.run(['git', 'init', '-q', str(tmp_path)], check=True)
    good = 'diff --git a/file.py b/file.py\n--- a/file.py\n+++ b/file.py\n@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 3\n'
    bad = good.replace('@@ -1,2 +1,2 @@', '@@ -1,9 +1,7 @@')
    assert recount_patch(bad) == good
    assert recount_patch(good) == good
    assert recount_patch(None) is None
    assert recount_patch('bad') == 'bad'
    single = '@@ -1 +1 @@\n-x\n+y\n'
    assert recount_patch(single) == single
    assert recount_patch('@@ -1,2 +1,9 @@\n-x\n+y\n') == '@@ -1,1 +1,1 @@\n-x\n+y\n'
    patch = tmp_path / 'change.patch'
    patch.write_text(recount_patch(bad))
    subprocess.run(['git', 'apply', '--check', str(patch)], cwd=tmp_path, check=True)
    subprocess.run(['git', 'apply', str(patch)], cwd=tmp_path, check=True)
    assert p.read_text() == 'a = 1\nb = 3\n'
    patch.write_text(recount_patch(bad.replace(' a = 1', ' missing')))
    assert subprocess.run(['git', 'apply', '--check', str(patch)], cwd=tmp_path, capture_output=True).returncode != 0


def test_citations():
    inv = citation_inventory([SimpleNamespace(path='src/click/a.py', start=1, end=45)])
    expected = [{'path': 'src/click/a.py', 'start': 1, 'end': 45}]
    assert resolve_citations({'citation_ids': ['E1']}, inv) == expected
    assert resolve_citations({'citations': expected}, inv) == expected
    assert resolve_citations({'citation_ids': ['E1'], 'citations': expected}, inv) == expected
    assert resolve_citations({}, inv) is None
    for bad in ([], 'E1', [1], ['E99']):
        with pytest.raises(ValueError):
            resolve_citations({'citation_ids': bad}, inv)
    with pytest.raises(ValueError, match='Conflicting'):
        resolve_citations({'citation_ids': ['E1'], 'citations': []}, inv)
