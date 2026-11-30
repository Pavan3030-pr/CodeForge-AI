"""Seed test-only API state from independently verified real Harbor fixtures."""
import shutil
from pathlib import Path
from codeforge.store import Store
from codeforge.competition.artifacts import report
from codeforge.competition.baseline import REPOSITORY, COMMIT
from codeforge.competition.factory import FAMILIES

source=Path("five-fixture-verified")
audit=report(source)
assert audit["fivePackageGate"] and audit["fixtureOnly"]
run_id="f"*32
db=Path("browser-fixture/runs.sqlite3")
store=Store(db)
store.create(run_id,{"repository":REPOSITORY,"ref":COMMIT,"count":5,
    "families":list(FAMILIES),"maxTokens":100000,"maxSeconds":1800},"competition")
target=db.parent/"competition-runs"/run_id/"output"
target.mkdir(parents=True)
for name in ("manifest.json","baseline.json","baseline-tests.log"):
    shutil.copyfile(source/name,target/name)
for name in ("tasks","candidates"):
    shutil.copytree(source/name,target/name)
assert report(target)["fivePackageGate"]
store.update(run_id,status="completed",reason="Deterministic Harbor integration fixture only; not a submission")
print("BROWSER_FIXTURE_READY",run_id)
