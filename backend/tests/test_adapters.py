"""Real container smoke contracts for each new language profile."""
import os
import pytest
from fastapi.testclient import TestClient
from codeforge.adapters import adapter_catalog, runner_for
from codeforge.api import create_app
from codeforge.budget import Budget

def test_catalog_and_fixed_runner_selection(tmp_path):
    catalog = adapter_catalog()
    assert [p["language"] for p in catalog] == ["Python", "TypeScript", "C++", "Java"]
    assert all(not p["universalExecution"] and p["availability"] == "requires_local_image" for p in catalog)
    assert runner_for("python-unittest-v1").image == "codeforge-sandbox:local"
    assert not runner_for("python-unittest-v1").compiled
    assert runner_for("typescript-node-v1").compiled
    with pytest.raises(KeyError):
        runner_for("untrusted-image")
    with TestClient(create_app(tmp_path/"db"), base_url="http://localhost:8000") as client:
        assert client.get("/api/v1/adapters").json()["profiles"] == catalog

FIXTURES = {
 "typescript-node-v1": {
    "src/total.ts": "export function total(a:number,b:number):number { return a+b; }\n",
    "tests/total.test.cjs": """const test=require('node:test');const assert=require('node:assert/strict');
const fs=require('node:fs');const {total}=require('../src/total.js');
test('addition',()=>assert.equal(total(2,3),5));
test('isolation',()=>{assert.notEqual(process.getuid(),0);assert.throws(()=>fs.writeFileSync('/workspace/forbidden','x'));});
"""},
 "cpp-ctest-v1": {
    "CMakeLists.txt": """cmake_minimum_required(VERSION 3.21)
project(fixture LANGUAGES CXX)
enable_testing()
add_executable(total tests/total.cpp src/total.cpp)
add_test(NAME addition COMMAND total)
""",
    "src/total.cpp": "int total(int a,int b){return a+b;}\n",
    "tests/total.cpp": "#include <unistd.h>\nint total(int,int);\nint main(){return getuid()!=0 && total(2,3)==5 ? 0 : 1;}\n"},
 "java-junit-v1": {
    "src/main/java/Total.java": "public class Total { static int add(int a,int b){return a+b;} }\n",
    "src/test/java/TotalTest.java": """import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
class TotalTest { @Test void addition(){assertEquals(5,Total.add(2,3));} }
"""}
}
@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST") != "1", reason="Requires built adapter images")
@pytest.mark.parametrize("ident", list(FIXTURES))
def test_real_compiled_adapter_baseline_and_failure(tmp_path, ident):
    root = tmp_path/"source"
    root.mkdir(mode=0o755)
    for name, body in FIXTURES[ident].items():
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    runner = runner_for(ident)
    passed = runner.run(root, "tests", Budget(1000,60))
    assert passed.passed, passed
    if ident == "typescript-node-v1":
        path = root/"src/total.ts"
        path.write_text(path.read_text().replace("a+b","a-b"))
    elif ident == "cpp-ctest-v1":
        path = root/"src/total.cpp"
        path.write_text(path.read_text().replace("a+b","a-b"))
    else:
        path = root/"src/main/java/Total.java"
        path.write_text(path.read_text().replace("a+b","a-b"))
    failed = runner.run(root, "tests", Budget(1000,60))
    assert not failed.passed and not failed.behavioral_failure and failed.errors > 0, failed
