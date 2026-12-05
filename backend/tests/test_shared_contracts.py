"""Exercise shared API and provider contracts without using live credentials."""
import json
import threading
import time
from urllib.error import HTTPError, URLError
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from codeforge import api, provider
from codeforge.budget import Budget, BudgetExceeded
from codeforge.contracts import Spec
from codeforge.store import Store
from test_competition_api import competition_config, poll
from test_competition_artifacts import verified_package

@pytest.mark.parametrize("endpoint",["http://example.com","https://user:pw@example.com","https://example.com/#fragment","https://"])
def test_provider_rejects_invalid_endpoint(endpoint):
    with pytest.raises(ValueError,match="HTTPS"):
        provider.ChatProvider(endpoint,"test","qwen/qwen3-coder:free")

def test_provider_environment_and_redirect(monkeypatch):
    monkeypatch.setenv("CODEFORGE_AI_ENDPOINT","https://openrouter.ai/api/v1/chat/completions")
    monkeypatch.setenv("CODEFORGE_AI_KEY","test")
    monkeypatch.setenv("CODEFORGE_AI_MODEL","qwen/qwen3-coder:free")
    assert provider.ChatProvider.from_env().model=="qwen/qwen3-coder:free"
    assert provider.NoRedirect().redirect_request(None,None,302,"",{},"https://elsewhere.com") is None

@pytest.fixture
def client_provider():
    return provider.ChatProvider("https://openrouter.ai/api/v1/chat/completions","test","qwen/qwen3-coder:free")

@pytest.mark.parametrize("exc,category",[
    (HTTPError("https://example.com",401,"",{},None),"provider_auth"),
    (HTTPError("https://example.com",429,"",{},None),"provider_rate_limit"),
    (HTTPError("https://example.com",402,"",{},None),"provider_quota"),
    (HTTPError("https://example.com",500,"",{},None),"provider_http"),
    (URLError("offline"),"provider_transport"),
    (RuntimeError("invalid"),"provider_invalid_response")])
def test_provider_error_categories(monkeypatch,client_provider,exc,category):
    opener=Mock()
    opener.open.side_effect=exc
    monkeypatch.setattr(provider,"build_opener",lambda *a:opener)
    with pytest.raises(provider.ProviderFailure) as err:
        client_provider.generate("test","prompt",Budget(10000,60))
    assert err.value.category==category and not client_provider.usage

def install_response(monkeypatch,payload):
    response=Mock()
    response.read.return_value=json.dumps(payload).encode()
    context=Mock()
    context.__enter__=Mock(return_value=response)
    context.__exit__=Mock(return_value=False)
    opener=Mock()
    opener.open.return_value=context
    monkeypatch.setattr(provider,"build_opener",lambda *a:opener)
    return opener

def test_provider_usage_and_non_object_response(monkeypatch,client_provider):
    install_response(monkeypatch,{"usage":{"total_tokens":10,"prompt_tokens":-1,"cost":0},
        "choices":[{"message":{"content":"[]"}}]})
    budget=Budget(10000,60)
    with pytest.raises(provider.ProviderFailure,match="invalid_response"):
        client_provider.generate("test","prompt",budget)
    assert budget.used_tokens==10
    assert client_provider.usage[0]["input_tokens"] is None
    assert client_provider.usage[0]["output_tokens"] is None
    assert client_provider.usage[0]["cost_usd"]==0

def test_provider_invalid_usage_and_budget(monkeypatch,client_provider):
    install_response(monkeypatch,{"usage":{"total_tokens":True},"choices":[]})
    with pytest.raises(provider.ProviderFailure,match="invalid_usage"):
        client_provider.generate("test","prompt",Budget(10000,60))
    with pytest.raises(BudgetExceeded,match="Insufficient"):
        client_provider.generate("test","prompt",Budget(100,60))

def test_budget_time_and_invalid_usage():
    with pytest.raises(BudgetExceeded,match="time budget"):
        Budget(1000,0).seconds()
    with pytest.raises(BudgetExceeded,match="usage invalid"):
        Budget(1000,60).charge(-1)

def test_contract_rejects_short_requirement():
    with pytest.raises(ValueError,match="explicit"):
        Spec(title="Test requirement",family="Business rules",difficulty="easy",requirements=["short","another requirement"])

def test_store_cancel_unknown_and_terminal(tmp_path):
    store=Store(tmp_path/"db")
    assert store.cancel("unknown") is None
    store.create("run")
    store.update("run",status="completed")
    assert store.cancel("run")["status"]=="completed"

def test_api_invalid_mode_and_size(tmp_path):
    with pytest.raises(ValueError,match="Invalid CODEFORGE_MODE"):
        api.create_app(tmp_path/"invalid",mode="bad")
    with TestClient(api.create_app(tmp_path/"db"),base_url="http://localhost:8000") as client:
        assert client.get("/api/v1/runs/"+"a"*32).status_code==404
        assert client.post("/api/v1/runs",content=b"x"*16385).status_code==413
        assert client.post("/api/v1/runs",content=b"{}",headers={"content-length":"oops"}).status_code==413

def test_competition_api_artifact_routes(tmp_path,verified_package,monkeypatch):
    import shutil
    root=tmp_path/"jobs"
    record,_,_=verified_package
    db=tmp_path/"api.db"
    ident="a"*32
    store=Store(db)
    store.create(ident,competition_config(),"competition")
    store.update(ident,status="failed")
    output=root/ident/"output"
    output.mkdir(parents=True)
    for name in ("baseline.json","baseline-tests.log","manifest.json"):
        shutil.copyfile(tmp_path/name,output/name)
    for name in ("tasks","candidates"):
        shutil.copytree(tmp_path/name,output/name)
    with TestClient(api.create_app(db,artifact_root=root),base_url="http://localhost:8000") as client:
        base="/api/v1/runs/"+ident
        assert client.get(base+"/report").json()["verified"]==1
        assert client.get(base+"/evidence").json()["tasks"][0]["status"]=="accepted"
        assert client.get(base+"/tasks/click-task-001/passport").json()["packageVerified"]
        assert client.get(base+"/tasks/click-task-999/passport").status_code==404
        assert client.get(base+"/packages/invalid").status_code==404
        assert client.get(base+"/packages/click-task-001").headers["content-type"]=="application/zip"
        assert client.get(base+"/packages").status_code==409
        assert client.post(base+"/cancel",json={}).status_code==409
        # Exercise successful API response contract separately from release gate.
        original=api.artifacts.archive
        monkeypatch.setattr(api.artifacts,"archive",lambda *args:b"fixture-archive")
        assert client.get(base+"/packages").content==b"fixture-archive"
        monkeypatch.setattr(api.artifacts,"archive",original)
        (output/"manifest.json").write_text("invalid json")
        assert client.get(base+"/evidence").status_code==409
        assert client.post(base+"/resume",json={}).status_code==409

def test_api_active_and_development_artifact_boundaries(tmp_path):
    from test_api import Stub
    db=tmp_path/"db"
    ident="b"*32
    store=Store(db)
    store.create(ident,None,"development")
    store.update(ident,status="failed")
    with TestClient(api.create_app(db,pipeline_factory=Stub),base_url="http://localhost:8000") as client:
        base="/api/v1/runs/"+ident
        assert client.get(base+"/report").status_code==409
        assert client.get(base+"/evidence").status_code==409
        assert client.post(base+"/resume",json={}).status_code==409
        assert client.post(base+"/retry",json={}).status_code==409

def test_resume_requires_verified_checkpoint(tmp_path,monkeypatch):
    root=tmp_path/"jobs"
    db=tmp_path/"db"
    parent="a"*32
    store=Store(db)
    store.create(parent,competition_config(),"competition")
    store.update(parent,status="failed")
    out=root/parent/"output"
    out.mkdir(parents=True)
    (out/"manifest.json").write_text("{}")
    monkeypatch.setattr(api.artifacts,"report",lambda p:{"verified":1,"accepted":1})
    class ResumeEngine(api.CompetitionService):
        def __init__(self): self.resume_from=None
        def execute(self,conf,ident,stage,checkpoint,root):
            assert self.resume_from==out
            return True,{"resumed":True}
    with TestClient(api.create_app(db,competition_factory=ResumeEngine,artifact_root=root),base_url="http://localhost:8000") as client:
        result=client.post("/api/v1/runs/"+parent+"/resume",json={})
        assert result.status_code==202
        child=result.json()["runId"]
        assert poll(client,child,{"completed"})["retryOf"]==parent
        assert client.post("/api/v1/runs/"+child+"/resume",json={}).status_code==409
    class Unsupported:
        pass
    with TestClient(api.create_app(db,competition_factory=Unsupported,artifact_root=root),base_url="http://localhost:8000") as client:
        assert client.post("/api/v1/runs/"+parent+"/resume",json={}).status_code==409

def test_api_scheduling_error_retains_failed_job(tmp_path,monkeypatch):
    class Pool:
        def __init__(self,*args,**kwargs): pass
        def submit(self,*args): raise RuntimeError("schedule unavailable")
        def shutdown(self,**kwargs): pass
    monkeypatch.setattr(api,"ThreadPoolExecutor",Pool)
    with TestClient(api.create_app(tmp_path/"db",competition_factory=lambda:object()),base_url="http://localhost:8000") as client:
        assert client.post("/api/v1/runs",json=competition_config()).status_code==500
        assert client.get("/api/v1/runs").json()["runs"][0]["status"]=="failed"

def test_api_worker_error_and_shutdown(tmp_path):
    entered=threading.Event()
    class Failing:
        def execute(self,*args): raise RuntimeError("test failure")
    with TestClient(api.create_app(tmp_path/"failed",competition_factory=Failing),base_url="http://localhost:8000") as client:
        ident=client.post("/api/v1/runs",json=competition_config()).json()["runId"]
        assert "RuntimeError" in poll(client,ident,{"failed"})["reason"]
    class Slow:
        def execute(self,conf,ident,stage,checkpoint,root):
            entered.set()
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                checkpoint()
                time.sleep(.01)
            raise AssertionError("Shutdown did not request cancellation")
    db=tmp_path/"slow"
    with TestClient(api.create_app(db,competition_factory=Slow),base_url="http://localhost:8000") as client:
        ident=client.post("/api/v1/runs",json=competition_config()).json()["runId"]
        assert entered.wait(2)
        assert client.get("/api/v1/runs/"+ident+"/report").status_code==409
    assert Store(db).read(ident)[0]["status"]=="cancelled"

def test_resume_rejects_unverified_checkpoint(tmp_path,monkeypatch):
    root=tmp_path/"jobs"
    db=tmp_path/"db"
    ident="c"*32
    store=Store(db)
    store.create(ident,competition_config(),"competition")
    store.update(ident,status="failed")
    out=root/ident/"output"
    out.mkdir(parents=True)
    (out/"manifest.json").write_text("{}")
    monkeypatch.setattr(api.artifacts,"report",lambda p:{"verified":0,"accepted":1})
    with TestClient(api.create_app(db,artifact_root=root),base_url="http://localhost:8000") as client:
        assert client.post("/api/v1/runs/"+ident+"/resume",json={}).status_code==409

@pytest.mark.parametrize("cost",[None,True,-1,.001,"0",float("inf")])
def test_provider_blocks_unknown_or_nonzero_cost(monkeypatch,client_provider,cost):
    opener=install_response(monkeypatch,{"usage":{"total_tokens":10,"cost":cost},"choices":[{"message":{"content":"{}"}}]})
    budget=Budget(10000,60)
    with pytest.raises(provider.ProviderFailure,match="provider_cost_unverified"):
        client_provider.generate("test","prompt",budget)
    assert budget.used_tokens==10
    with pytest.raises(provider.ProviderFailure,match="provider_cost_unverified"):
        client_provider.generate("test","prompt",budget)
    assert opener.open.call_count==1

@pytest.mark.parametrize("model",[None,"model","openrouter/free","openrouter/auto","qwen/qwen3-coder","qwen/qwen3-coder:free:online","Qwen/qwen3-coder:free"])
def test_provider_rejects_nonfree_model(model):
    with pytest.raises(ValueError,match="explicit named :free"):
        provider.ChatProvider("https://openrouter.ai/api/v1/chat/completions","test",model)

@pytest.mark.parametrize("endpoint",["https://example.com/v1/chat/completions","https://openrouter.ai/api/v1/chat/completions?token=x","https://openrouter.ai/api/v1/chat/completions/","https://openrouter.ai.evil.test/api/v1/chat/completions"])
def test_provider_rejects_unapproved_https_route(endpoint):
    with pytest.raises(ValueError,match="approved HTTPS"):
        provider.ChatProvider(endpoint,"test","qwen/qwen3-coder:free")

def test_provider_zero_price_request(monkeypatch,client_provider):
    opener=install_response(monkeypatch,{"usage":{"total_tokens":10,"cost":0},"choices":[{"message":{"content":"{}"}}]})
    assert client_provider.generate("test","prompt",Budget(10000,60))=={}
    req=opener.open.call_args.args[0]
    body=json.loads(req.data)
    assert req.full_url=="https://openrouter.ai/api/v1/chat/completions"
    assert body["model"]=="qwen/qwen3-coder:free"
    assert body["provider"]=={"allow_fallbacks":False,"max_price":{"prompt":0,"completion":0,"request":0}}
    assert body["usage"]=={"include":True}
    assert "models" not in body and "plugins" not in body
    assert client_provider.usage[0]["cost_usd"]==0

@pytest.mark.parametrize("status,category",[(401,"provider_auth"),(402,"provider_quota"),(429,"provider_rate_limit")])
def test_provider_stops_after_quota_or_auth_failure(monkeypatch,client_provider,status,category):
    opener=Mock()
    opener.open.side_effect=HTTPError("https://openrouter.ai/api/v1/chat/completions",status,"",{},None)
    monkeypatch.setattr(provider,"build_opener",lambda *args:opener)
    for _ in range(2):
        with pytest.raises(provider.ProviderFailure,match=category):
            client_provider.generate("test","prompt",Budget(10000,60))
    assert opener.open.call_count==1


def test_provider_rejects_overlong_response(monkeypatch,client_provider):
    install_response(monkeypatch,{"oversize":"x"*(1024*1024)})
    with pytest.raises(provider.ProviderFailure,match="provider_response_too_large"):
        client_provider.generate("test","prompt",Budget(10000,60))
    assert not client_provider.usage

def test_api_storage_failure_before_enqueue(tmp_path,monkeypatch):
    def fail(*args,**kwargs):
        raise OSError("Database unavailable")
    with TestClient(api.create_app(tmp_path/"db",competition_factory=lambda:object()),base_url="http://localhost:8000") as client:
        monkeypatch.setattr(Store,"create",fail)
        assert client.post("/api/v1/runs",json=competition_config()).status_code==500
        assert client.get("/api/v1/runs").json()["runs"]==[]

def test_api_preview_origin_and_untrusted_origin(tmp_path):
    with TestClient(api.create_app(tmp_path/"db"),base_url="http://localhost:8000") as client:
        for origin in ("http://localhost:4173","http://127.0.0.1:4173"):
            assert client.post("/api/v1/runs",json={},headers={"Origin":origin}).status_code==422
        assert client.post("/api/v1/runs",json={},headers={"Origin":"https://untrusted.example"}).status_code==403


@pytest.mark.parametrize("token",["short","a"*32+"!","a"*257])
def test_operator_token_configuration_rejects_weak_format(tmp_path,monkeypatch,token):
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    with pytest.raises(ValueError,match="CODEFORGE_OPERATOR_TOKEN"):
        api.create_app(tmp_path/"db")

def test_optional_operator_token_protects_all_routes(tmp_path,monkeypatch):
    token="A"*32
    monkeypatch.setenv("CODEFORGE_OPERATOR_TOKEN",token)
    with TestClient(api.create_app(tmp_path/"db"),base_url="http://localhost:8000") as client:
        for route in ("/api/v1/health","/api/v1/runs","/docs","/openapi.json"):
            response=client.get(route)
            assert response.status_code==401 and response.headers["www-authenticate"]=="Bearer"
            assert response.headers["cache-control"]=="no-store" and token not in response.text
        assert client.post("/api/v1/runs",json={},headers={"Authorization":"Bearer "+"B"*32}).status_code==401
        headers={"Authorization":"Bearer "+token}
        response=client.get("/api/v1/health",headers=headers)
        assert response.status_code==200 and response.headers["cache-control"]=="no-store"
        assert response.headers["x-content-type-options"]=="nosniff"
        assert client.post("/api/v1/runs",json={},headers=headers).status_code==422
        assert client.get("/api/v1/health",headers={**headers,"Origin":"https://untrusted.example"}).status_code==403
        assert client.get("http://untrusted.example/api/v1/health",headers=headers).status_code==400


@pytest.mark.parametrize("content,finish,expected",[
    ('{"patch":"valid"}',"stop","object"),
    ('```json\n{"patch":"valid"}\n```',"stop","object"),
    ('```\n{"patch":"valid"}\n```',"stop","object"),
    ('{"patch":"valid"}',"length","truncated"),
    (None,"stop","empty_content"),
    ("  ","stop","empty_content"),
    ('{"patch":',"stop","invalid_json"),
    ('preface {"patch":"valid"}',"stop","invalid_json"),
    ("[]","stop","non_object"),
])
def test_reference_response_diagnostics(monkeypatch,client_provider,content,finish,expected):
    opener=install_response(monkeypatch,{"usage":{"total_tokens":100,"cost":0},"choices":[{"finish_reason":finish,"message":{"content":content}}]})
    budget=Budget(20000,60)
    if expected=="object":
        assert client_provider.generate("reference developer","prompt",budget)=={"patch":"valid"}
    else:
        with pytest.raises(provider.ProviderFailure,match="provider_invalid_response"):
            client_provider.generate("reference developer","prompt",budget)
    row=client_provider.usage[0]
    assert row["response_status"]==expected and row["output_limit"]==8192
    assert budget.used_tokens==100 and row["cost_usd"]==0
    assert json.loads(opener.open.call_args.args[0].data)["max_tokens"]==8192


def test_flint_11_requires_json_mode_without_paid_fallback(monkeypatch):
    model=provider.ChatProvider("https://openrouter.ai/api/v1/chat/completions","test","recursive/flint-v1.1:free")
    opener=install_response(monkeypatch,{"usage":{"total_tokens":10,"cost":0},"choices":[{"message":{"content":"{}"}}]})
    assert model.generate("reference developer","prompt",Budget(20000,60))=={}
    body=json.loads(opener.open.call_args.args[0].data)
    assert body["response_format"]=={"type":"json_object"}
    assert body["provider"]=={"allow_fallbacks":False,"require_parameters":True,"max_price":{"prompt":0,"completion":0,"request":0}}
    assert body["model"]=="recursive/flint-v1.1:free"
    assert "models" not in body and "plugins" not in body


@pytest.mark.parametrize("payload,expected",[
    ({"data":{"free_model_daily_requests":{"remaining":50}}},50),
    ({"data":{"free_model_daily_requests":{"remaining":0}}},"provider_quota"),
    ({"data":{"free_model_daily_requests":{"remaining":True}}},"provider_quota_unavailable"),
    ({"data":{"free_model_daily_requests":{"remaining":-1}}},"provider_quota_unavailable"),
    ({"data":{}},"provider_quota_unavailable"),
    ({"oversize":"x"*65537},"provider_quota_unavailable"),
])
def test_free_quota_metadata(monkeypatch,client_provider,payload,expected):
    opener=install_response(monkeypatch,payload)
    budget=Budget(10000,60)
    if type(expected) is int:
        assert client_provider.check_free_quota(budget)==expected
    else:
        with pytest.raises(provider.ProviderFailure,match=expected):
            client_provider.check_free_quota(budget)
    req=opener.open.call_args.args[0]
    assert req.full_url=="https://openrouter.ai/api/v1/key"
    assert req.get_method()=="GET"
    assert client_provider.usage==[] and budget.used_tokens==0

def test_free_quota_metadata_transport_error(monkeypatch,client_provider):
    opener=Mock()
    opener.open.side_effect=URLError("offline")
    monkeypatch.setattr(provider,"build_opener",lambda *a:opener)
    with pytest.raises(provider.ProviderFailure,match="provider_quota_unavailable"):
        client_provider.check_free_quota(Budget(10000,60))


@pytest.mark.parametrize("role,limit",[("independent test writer",8192),("adversarial mutation",8192),("task requirements",4096)])
def test_role_specific_code_output_limit(monkeypatch,client_provider,role,limit):
    opener=install_response(monkeypatch,{"usage":{"total_tokens":10,"cost":0},"choices":[{"message":{"content":"{}"}}]})
    assert client_provider.generate(role,"prompt",Budget(20000,60))=={}
    assert json.loads(opener.open.call_args.args[0].data)["max_tokens"]==limit


def test_nemotron_super_vl_reasoning_and_json_mode(monkeypatch):
    model=provider.ChatProvider("https://openrouter.ai/api/v1/chat/completions","test","nvidia/nemotron-3.5-super-vl:free")
    opener=install_response(monkeypatch,{"usage":{"total_tokens":10,"cost":0},"choices":[{"message":{"content":"{}"}}]})
    assert model.generate("reference developer","prompt",Budget(20000,60))=={}
    body=json.loads(opener.open.call_args.args[0].data)
    assert body["response_format"]=={"type":"json_object"}
    assert body["reasoning"]=={"effort":"none"}
    assert body["provider"]=={"allow_fallbacks":False,"require_parameters":True,"max_price":{"prompt":0,"completion":0,"request":0}}
