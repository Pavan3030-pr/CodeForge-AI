"""Evidence gate for live workflow export. Local checks are not hostile-host attestation."""
import hashlib
from .artifacts import ArtifactError, archive, check_trial, load_manifest, read_json, report, safe_child
from .baseline import COMMIT
from .usage_journal import recover_usage, JOURNAL, verify_committed_usage
from .evaluation import classify_trial, package_hashes, summarize, calibrate

def require(condition, message):
    if not condition:
        raise ArtifactError(message)

def verify_live_evidence(run, review_dir, benchmark_dir):
    manifest=load_manifest(run)
    verification=report(run)
    require(verification["fivePackageGate"],"Five verified packages required")
    require(not manifest.get("fixture_only",False) and not manifest.get("draft_only",False),
            "Fixture or draft generation cannot qualify as live evidence")
    if "usage_journal_version" in manifest or (run/JOURNAL).exists() or (run/JOURNAL).is_symlink():
        require(recover_usage(run,manifest)==manifest.get("provider_usage"),"Generation usage journal is not fully committed")
    binding=hashlib.sha256(safe_child(run,"manifest.json").read_bytes()).hexdigest()
    packages={r["task"]:r["sha256"] for r in manifest["accepted"]}
    review=read_json(safe_child(review_dir,"independent-review.json"))
    benchmark=read_json(safe_child(benchmark_dir,"benchmark.json"))
    for evidence in (review,benchmark):
        require(evidence.get("base_commit")==COMMIT and evidence.get("source_manifest_sha256")==binding,
                "Evidence belongs to a different generation run")
    reviewer=review.get("reviewer")
    require(isinstance(reviewer,str) and bool(reviewer.strip()) and reviewer.strip().casefold()!=manifest["model"].strip().casefold()
            and review.get("generator")==manifest["model"],"Independent reviewer identity mismatch")
    verify_committed_usage(review_dir,reviewer,review.get("provider_usage"),review.get("usage_journal_version"))
    reviews=review.get("reviews",[])
    require(review.get("independent_screen_passed") is True and review.get("expected_tasks")==5 and len(reviews)==5
            and {r["task"] for r in reviews}==set(packages),"Incomplete independent review")
    for row in reviews:
        verdict=row["review"]
        require(row["package_sha256"]==packages[row["task"]] and verdict.get("verdict")=="novel"
                and bool(verdict.get("citations")) and verdict.get("upstream_commit")==review.get("upstream_commit"),
                "Independent review package, citation or verdict mismatch")
    require(benchmark.get("fixture") is False and benchmark.get("package_hashes")==packages,
            "Fixture or mismatched benchmark evidence")
    models=benchmark.get("model_identities",{})
    repetitions=benchmark.get("repetitions")
    require(isinstance(repetitions,int) and 3<=repetitions<=5 and len(models)>=2
            and len({m.strip().casefold() for m in models.values()})==len(models)
            and set(benchmark.get("models",[]))==set(models),"Incomplete benchmark model or repetition configuration")
    expected={(task,model,n) for task in packages for model in models for n in range(1,repetitions+1)}
    rows=benchmark["records"]
    actual={(r["taskId"],r["model"],r["repetition"]) for r in rows}
    require(actual==expected and len(rows)==len(expected)==benchmark["expected_attempts"],"Missing or duplicate benchmark attempts")
    trial_ids=set()
    for row in rows:
        require(row.get("fixture") is False and row["providerModel"]==models[row["model"]]
                and row["outcome"] in {"pass","fail"} and row["budget"]==benchmark["budget_per_attempt"],
                "Invalid benchmark attempt provenance or outcome")
        folder=safe_child(benchmark_dir,f'{row["taskId"]}/{row["model"]}/{row["repetition"]}')
        require(read_json(safe_child(folder,"result.json"))==row,"Benchmark attempt record mismatch")
        verify_committed_usage(folder,row["providerModel"],row.get("usage"),row.get("usage_journal_version"))
        if row["category"]=="invalid_solution":
            require(row["outcome"]=="fail" and row["reward"] is None and "trial" not in row,"Invalid solution cannot claim Harbor reward")
            continue
        variant=safe_child(folder,"evaluation-task")
        hashes=package_hashes(variant)
        expected_hashes=packages[row["taskId"]]
        require("solution/reference.patch" in hashes and {k:v for k,v in hashes.items() if k!="solution/reference.patch"}
                =={k:v for k,v in expected_hashes.items() if k!="solution/reference.patch"},
                "Solver variant modified the original tests or environment")
        require(hashes["solution/reference.patch"]==hashlib.sha256(safe_child(folder,"solver.patch").read_bytes()).hexdigest(),
                "Solver patch mismatch")
        trial=check_trial(safe_child(folder,"harbor"),row["trial"],"oracle",variant)
        require(trial["trial_id"] not in trial_ids and trial["reward"]==row["reward"]
                and classify_trial(trial)==(row["outcome"],row["category"]),"Benchmark trial identity or reward mismatch")
        trial_ids.add(trial["trial_id"])
    require(benchmark["summary"]==summarize(rows) and benchmark["difficulty"]==calibrate(rows,len(models)*repetitions),
            "Benchmark summary inconsistent with attempts")
    return {**verification,"liveEvidenceGate":True,"sourceManifestSha256":binding,
            "independentReviews":len(reviews),"benchmarkAttempts":len(rows),"observedSolverTrials":len(trial_ids),
            "submissionReady":False}

def export_live_evidence(run, review_dir, benchmark_dir, destination):
    verified=verify_live_evidence(run,review_dir,benchmark_dir)
    data=archive(run)
    # Exclusive creation preserves previously exported evidence; no silent overwrite.
    with destination.open("xb") as stream:
        stream.write(data)
    return {**verified,"archiveSha256":hashlib.sha256(data).hexdigest(),"archiveBytes":len(data)}
