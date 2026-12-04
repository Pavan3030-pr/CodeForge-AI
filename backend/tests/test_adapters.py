"""Real container smoke contracts for each new language profile."""
import os
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fastapi.testclient import TestClient
from codeforge.adapters import adapter_catalog, runner_for
from codeforge.api import create_app
from codeforge.budget import Budget

def test_catalog_and_fixed_runner_selection(tmp_path):
    catalog = adapter_catalog()
    assert [p["language"] for p in catalog] == ["Python", "TypeScript", "C++", "Java"]
    assert all(p["universalExecution"] and p["availability"] == "requires_local_image" for p in catalog)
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


FEATURE_FIXTURES = {
 "typescript-node-v1": ("src/total.ts",
    "export function total(a:number,b:number):number { return a+b; }\n",
    "export function total(a:number,b:number):number { return a+b+(b===0?0:b); }\n",
    """const assert=require('node:assert/strict');const {total}=require('../src/total.js');
module.exports=[()=>assert.equal(total(2,3),8),()=>assert.equal(total(4,2),8),()=>assert.equal(total(5,0),5)];"""),
 "cpp-ctest-v1": ("src/total.cpp","int total(int a,int b){return a+b;}\n",
    "int total(int a,int b){return a+b+(b==0?0:b);}\n",
    "int total(int,int); bool codeforge_case(int i){return i==0?total(2,3)==8:i==1?total(4,2)==8:total(5,0)==5;}"),
 "java-junit-v1": ("src/main/java/Total.java",
    "public class Total { static int add(int a,int b){return a+b;} }\n",
    "public class Total { static int add(int a,int b){return a+b+(b==0?0:b);} }\n",
    """import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;
public class CodeForgeFeatureTest {
@Test void first(){assertEquals(8,Total.add(2,3));}
@Test void second(){assertEquals(8,Total.add(4,2));}
@Test void third(){assertEquals(5,Total.add(5,0));}
}""")
}

@pytest.mark.skipif(os.getenv("CODEFORGE_DOCKER_TEST")!="1",reason="Requires real adapter containers")
@pytest.mark.parametrize("ident",list(FEATURE_FIXTURES))
def test_compiled_generation_full_independent_validation(tmp_path,ident):
    from codeforge.pipeline import Pipeline, FEATURES
    from codeforge.repository import analyze_compiled
    from codeforge.contracts import UniversalRunConfig
    from test_contracts import config
    source_path, original, reference, tests=FEATURE_FIXTURES[ident]
    files=dict(FIXTURES[ident])
    if ident=="typescript-node-v1":
        files["tests/total.test.cjs"]=files["tests/total.test.cjs"].replace("total(2,3),5","total(5,0),5")
    elif ident=="cpp-ctest-v1":
        files["tests/total.cpp"]=files["tests/total.cpp"].replace("total(2,3)==5","total(5,0)==5")
    else:
        files["src/test/java/TotalTest.java"]=files["src/test/java/TotalTest.java"].replace("Total.add(2,3)","Total.add(5,0)")
    files[source_path]=original
    def loader(conf,root,budget):
        root.mkdir()
        for name,body in files.items():
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(body)
        return analyze_compiled(root,"a"*40,ident)
    ids = ["first", "second", "third"] if ident == "java-junit-v1" else ["case-1", "case-2", "case-3"]
    trace = [{"requirement":1,"tests":ids[:2]}, {"requirement":2,"tests":ids[2:]}]
    test_prompts=[]
    reviews=[]
    class Provider:
        model="deterministic-adapter-fixture"
        def generate(self,role,prompt,budget):
            budget.charge(10)
            if role=="requirements":
                return {"title":"Double the second operand","family":"Business rules","difficulty":"easy",
                        "requirements":["Add the second operand twice.","Preserve result when second operand is zero."]}
            if role=="independent test":
                assert reference not in prompt
                test_prompts.append(prompt)
                if ident=="typescript-node-v1":
                    assert '"../src/total.js"' in prompt
                    if len(test_prompts)==1:
                        return {"code":tests.replace("../src/total.js","../src")}
                    assert "first test module did not execute any cases" in prompt
                elif ident=="cpp-ctest-v1":
                    assert "never use assert(), abort(), exit()" in prompt
                    if len(test_prompts)==1:
                        return {"code":"#include <cstdlib>\nbool codeforge_case(int){std::abort();}"}
                    assert "first test module did not execute any cases" in prompt
                return {"code":tests,"trace":trace}
            if role=="independent test review":
                assert ident=="cpp-ctest-v1" and reference not in prompt
                reviews.append(prompt)
                if len(reviews)==1:
                    assert "std::abort()" in prompt
                    return {"code":"#include <cstdlib>\nbool codeforge_case(int){std::abort();}"}
                assert tests in prompt
                return {"code":tests,"trace":trace}
            if role=="adversarial mutation":
                assert tests not in prompt
                assert "WITHIN the specified domain" in prompt and "semantically equivalent" in prompt
                variants=[reference.replace("a+b+","a+b-"),reference.replace("?0:b","?0:0"),reference.replace("?0:b","?0:1")]
                return {"variants":[{"files":{source_path:v}} for v in variants]}
            assert role in {"reference implementation","independent solver"}
            assert tests not in prompt
            return {"files":{source_path:reference}}
    conf=UniversalRunConfig.model_validate({**config(maxSeconds=720).model_dump(),"adapter":ident,"difficulty":"easy","authorized":True})
    result=Pipeline(Provider(),runner_for(ident)).execute(conf,"fixture",lambda *a:None,source_loader=loader)
    task=result["tasks"][0]
    assert result["provenance"]["adapter"]==ident
    assert task["status"]=="accepted", task
    assert task["repeatsPassed"]==3 and task["mutantsKilled"]==3
    assert task["traceability"]["status"] == "mapped", task["traceability"]
    assert task["traceability"]["requirements"][0]["baselineFailures"] == 2
    assert task["traceability"]["requirements"][1]["baselineFailures"] == 0
    if ident=="typescript-node-v1":
        assert len(test_prompts)==2
        assert "require('../src')" in task["testRepair"]["originalTestPatch"]
        assert "0 tests" in task["testRepair"]["originalBaseline"]
        assert "require('../src/total.js')" in task["testPatch"]
    elif ident=="cpp-ctest-v1":
        assert len(test_prompts)==2
        assert "std::abort()" in task["testRepair"]["originalTestPatch"]
        assert "3 errors" in task["testRepair"]["originalBaseline"]
        assert "2 assertion failures" in task["testRepair"]["repairedBaseline"]
        assert len(reviews)==len(task["testReviews"])==2
        assert all(not item["changed"] for item in task["testReviews"])
    else:
        assert len(test_prompts)==1 and "testRepair" not in task
    assert result["benchmarks"][0]["outcome"]=="pass"
    # Replay actual generated evidence against a newly materialized source.
    from replay_universal import replay
    def pinned_loader(cfg, root, budget):
        assert cfg.ref == result["commit"]
        return loader(cfg, root, budget)
    observed = replay(result, task["id"], source_loader=pinned_loader,
                      sandbox=runner_for(ident))
    assert observed["passed"], observed
    assert observed["modelCalls"] == 0 and len(observed["checks"]) == 7
    assert observed["adapter"] == ident
    assert observed["traceCasesMatched"] is True
    broken=tmp_path/"broken"
    loader(conf,broken,None)
    feature=broken/"codeforge_checks"
    feature.mkdir()
    (feature/FEATURES[ident][0]).write_text("! invalid feature source !")
    error=runner_for(ident).run(broken,"codeforge_checks",Budget(1000,60))
    assert not error.passed and not error.behavioral_failure and error.errors>0
