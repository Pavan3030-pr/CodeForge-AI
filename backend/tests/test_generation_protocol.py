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


from codeforge.competition.generation_protocol import patch_from_response, test_response as unpack_test_response


def test_exact_source_edits(tmp_path):
    p = tmp_path / "src/click/a.py"
    p.parent.mkdir(parents=True)
    p.write_text("a = 1\nb = 2\n")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    edit = {"path":"src/click/a.py","old":"a = 1","new":"a = 3"}
    diff = patch_from_response(tmp_path,{"edits":[edit,{"path":edit["path"],"old":"b = 2","new":"b = 4"}]})
    patch = tmp_path / "change.patch"
    patch.write_text(diff)
    subprocess.run(["git","apply","--check",str(patch)],cwd=tmp_path,check=True)
    subprocess.run(["git","apply",str(patch)],cwd=tmp_path,check=True)
    assert p.read_text() == "a = 3\nb = 4\n"
    assert patch_from_response(tmp_path,{"patch":"legacy"}) == "legacy"
    edit = {**edit,"old":"a = 3","new":"a = 1"}
    for response in (
        {"edits":[edit],"patch":"both"},
        {"edits":[]}, {"edits":"bad"}, {"edits":[None]}, {"edits":[{}]},
        {"edits":[{**edit,"new":1}]}, {"edits":[{**edit,"path":"../a.py"}]},
        {"edits":[{**edit,"path":"src/click/../a.py"}]},
        {"edits":[{**edit,"path":"src/click/missing.py"}]},
        {"edits":[{**edit,"old":""}]}, {"edits":[{**edit,"old":"absent"}]},
        {"edits":[{**edit,"new":edit["old"]}]},
        {"edits":[{**edit,"new":"x"*30001}]},
        {"edits":[edit,{**edit,"old":"a = 1","new":"a = 3"}]},
    ):
        with pytest.raises(ValueError):
            patch_from_response(tmp_path,response)
    p.write_text("a = 3\na = 3\n")
    with pytest.raises(ValueError):
        patch_from_response(tmp_path,{"edits":[edit]})
    p.write_text("x"*500001)
    with pytest.raises(ValueError):
        patch_from_response(tmp_path,{"edits":[edit]})
    p.unlink()
    outside=tmp_path.parent/"outside-protocol.py"
    outside.write_text("a = 3\n")
    p.symlink_to(outside)
    with pytest.raises(ValueError):
        patch_from_response(tmp_path,{"edits":[edit]})
    p.unlink()
    many=[]
    for i in range(5):
        f=p.with_name(f"file{i}.py")
        f.write_text("x = 1\n")
        many.append({"path":f"src/click/{f.name}","old":"x = 1","new":"x = 2"})
    with pytest.raises(ValueError):
        patch_from_response(tmp_path,{"edits":many})
    with pytest.raises(ValueError):
        patch_from_response(tmp_path,{"edits":many*3})


def test_embedded_trace_recovery():
    code="def test_a():\n    assert False\n"
    mapping=[{"requirement":1,"tests":["test_a"]}]
    assert unpack_test_response({"code":code,"trace":mapping})==(code,mapping)
    assert unpack_test_response({"code":code+"trace = "+repr(mapping)})==(code,mapping)
    for bad in (None,"x"*25001,"",code,code+"x = []",code+"a = trace = []",code+"obj.trace = []",code+"trace = build()"):
        with pytest.raises(ValueError):
            unpack_test_response({"code":bad})


from codeforge.competition.generation_protocol import mutation_patches


def test_mutation_edit_inventories(tmp_path):
    p = tmp_path / "src/click/a.py"
    p.parent.mkdir(parents=True)
    p.write_text("x = 1\n")
    variants = [{"edits":[{"path":"src/click/a.py","old":"x = 1","new":f"x = {i}"}]} for i in (2,3,4)]
    actual = mutation_patches(tmp_path,{"variants":variants})
    assert len(actual) == 3 and len(set(actual)) == 3
    assert p.read_text() == "x = 1\n"
    assert mutation_patches(tmp_path,{"patches":["a","b","c"]}) == ["a","b","c"]
    for response in ({"variants":variants,"patches":[]},{"variants":None},{"variants":variants[:2]}):
        with pytest.raises(ValueError):
            mutation_patches(tmp_path,response)
