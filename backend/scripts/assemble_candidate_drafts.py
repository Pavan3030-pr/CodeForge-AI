"""Combine five substantive assistant-authored draft packages after observed Harbor validation.

This integration artifact is explicitly not a live AI submission.
"""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from codeforge.competition.artifacts import archive, report, verify_baseline, trial_ids
from codeforge.competition.baseline import COMMIT, REPOSITORY

root=Path("draft-downloads")
out=Path("five-draft-verified")
out.mkdir()
records=[]
for n in range(1,6):
    shard=root/f"five-draft-{n}"
    row=json.loads((shard/"draft-record.json").read_text())
    assert row["task"]==f"click-task-{n:03d}"
    if n==1:
        for name in ("baseline.json","baseline-tests.log"):
            shutil.copyfile(shard/name,out/name)
    assert verify_baseline(shard)==verify_baseline(out)
    shutil.copytree(shard/"tasks"/row["task"],out/"tasks"/row["task"])
    shutil.copytree(shard/row["candidate"],out/row["candidate"])
    records.append(row)
(out/"manifest.json").write_text(json.dumps({"repository":REPOSITORY,"base_commit":COMMIT,
    "model":"assistant-authored-draft-replay","fixture_only":True,"draft_only":True,"accepted":records,
    "remaining_release_checks":["Independent review of novelty and test quality","Live factory generation and solver evidence","Official submission audit"],
    "matrix_and_mutation_ready":True,"submission_ready":False}))
audit=report(out)
assert audit["fivePackageGate"] and audit["verified"]==5,audit
assert len(set().union(*(trial_ids(r) for r in records)))==35
first=archive(out)
assert first==archive(out)
path=out/"candidate-drafts-NOT-FOR-SUBMISSION.zip"
path.write_bytes(first)
with zipfile.ZipFile(path) as z:
    assert len(z.namelist())==61 and z.testzip() is None
    for row in records:
        for name,digest in row["sha256"].items():
            assert hashlib.sha256(z.read(row["task"]+"/"+name)).hexdigest()==digest
(out/"integration-report.json").write_text(json.dumps({**audit,"fixture_only":True,
    "distinct_trials":35,"reproducible_archive":True,"archive_sha256":hashlib.sha256(first).hexdigest()},indent=2))
print("FIVE_DRAFT_PACKAGES_VERIFIED packages=5 distinct_trials=35 deterministic_archive=true")
