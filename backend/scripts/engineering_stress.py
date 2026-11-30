"""Measured local API load and process output bounds; deterministic provider fixture only."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from fastapi.testclient import TestClient
from codeforge.api import create_app
from codeforge.competition.baseline import REPOSITORY,COMMIT
from codeforge.competition.factory import FAMILIES
from codeforge.competition.process import execute,OutputLimitExceeded
from codeforge.store import Store

out=Path("engineering-results")
out.mkdir(exist_ok=True)
config={"repository":REPOSITORY,"ref":COMMIT,"count":5,"families":list(FAMILIES),"maxTokens":10000,"maxSeconds":60}
entered=threading.Event()
release=threading.Event()
class Controlled:
    def execute(self,config,ident,stage,checkpoint,root):
        entered.set()
        assert release.wait(20)
        checkpoint()
        return False,{}
with tempfile.TemporaryDirectory() as tmp:
    db=Path(tmp)/"runs.sqlite3"
    app=create_app(db,competition_factory=Controlled)
    with TestClient(app,base_url="http://localhost:8000") as client:
        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                codes=list(pool.map(lambda _:client.post("/api/v1/runs",json=config),range(24)))
            accepted=[r.json()["runId"] for r in codes if r.status_code==202]
            assert len(accepted)==2 and sum(r.status_code==429 for r in codes)==22
            assert entered.wait(3)
            def read(n):
                start=time.perf_counter()
                r=client.get("/api/v1/runs/"+accepted[n%2])
                assert r.status_code==200 and r.json()["runId"]==accepted[n%2]
                return (time.perf_counter()-start)*1000
            with ThreadPoolExecutor(max_workers=12) as pool:
                times=list(pool.map(read,range(240)))
            for ident in accepted:
                assert client.post("/api/v1/runs/"+ident+"/cancel",json={}).status_code==202
        finally:
            release.set()
    saved=Store(db)
    assert len(saved.list())==2 and all(r["status"]=="cancelled" for r in saved.list())
    # A real separate process exits abruptly after persisting an in-flight run.
    child="from pathlib import Path; from codeforge.store import Store; import sys,os; s=Store(Path(sys.argv[1])); s.create('crash'); s.update('crash',status='running'); os._exit(17)"
    result=subprocess.run([sys.executable,"-c",child,str(db)])
    assert result.returncode==17
    assert Store(db).read("crash")[0]["status"]=="failed"
    # Output bomb is generated locally, never by model-provided code.
    tracemalloc.start()
    start=time.monotonic()
    try:
        execute([sys.executable,"-c","import os; data=b'x'*65536; [os.write(1,data) for _ in range(1024)]"],
                cwd=Path(tmp),env=os.environ,timeout=20)
        raise AssertionError("Oversized output was accepted")
    except OutputLimitExceeded:
        pass
    _,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak<80*1024*1024,peak
    result={"requests":len(times),"concurrency":12,"p50Ms":round(statistics.median(times),2),
            "p95Ms":round(sorted(times)[int(len(times)*.95)-1],2),"maxMs":round(max(times),2),
            "queueAccepted":2,"queueRejected":22,"cancelledRuns":2,"crashRecovery":True,
            "outputFloodRejected":True,"peakTracedPythonBytes":peak,"outputFloodSeconds":round(time.monotonic()-start,3),
            "scope":"In-process FastAPI TestClient fixture; not internet-scale load or whole-process RSS"}
    assert result["p95Ms"]<1000,result
(out/"engineering-report.json").write_text(json.dumps(result,indent=2))
print("ENGINEERING_STRESS_VERIFIED",json.dumps(result))
