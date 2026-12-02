"""Independent, fixed-budget patch solvers evaluated by actual Harbor verification.

The model never receives generated tests or reference code. Harbor's oracle agent
is used only as a patch application harness; results are labeled with solver
identity and never described as native Harbor model-agent trials.
"""
from pathlib import Path
from collections import defaultdict
import hashlib
import fcntl
import json
import math
import os
import re
import shutil
import stat
import subprocess
import time
from ..budget import Budget, BudgetExceeded, RunCancelled
from ..provider import ChatProvider, ProviderFailure
from .baseline import COMMIT, REPOSITORY, verify_clone
from .intelligence import index, retrieve, render
from .packaging import validate_patch
from .harbor import run_trial
from .usage_journal import journal_live, JournaledProvider, VERSION, verify_committed_usage

def write_json(path, value):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2,allow_nan=False))
    tmp.replace(path)

def models_from_env():
    """Non-secret model config in JSON; credentials are read only from named env vars."""
    config=json.loads(os.environ.get("CODEFORGE_SOLVER_MODELS","[]"))
    if not isinstance(config,list) or not 1<=len(config)<=5:
        raise ValueError("Configure 1–5 solver models in CODEFORGE_SOLVER_MODELS")
    result={}
    identities=set()
    for item in config:
        if not isinstance(item,dict) or set(item)!={"id","endpoint","model","key_env"}:
            raise ValueError("Each solver needs id, endpoint, model and key_env")
        ident=item["id"]
        if not isinstance(ident,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}",ident) or ident in result:
            raise ValueError("Invalid or duplicate solver id")
        key_name=item["key_env"]
        if not isinstance(key_name,str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,80}",key_name):
            raise ValueError("Invalid key environment variable name")
        key=os.getenv(key_name)
        if not key:
            raise ValueError("A configured solver key is missing")
        if not isinstance(item["model"],str) or not item["model"].strip() or len(item["model"])>200 or not isinstance(item["endpoint"],str):
            raise ValueError("Invalid solver endpoint or model")
        identity=item["model"].strip().casefold()
        if identity in identities:
            raise ValueError("Duplicate solver model identity")
        identities.add(identity)
        result[ident]=ChatProvider(item["endpoint"],key,item["model"])
    return result

MAX_PACKAGE_BYTES=32*1024*1024
MAX_PACKAGE_ENTRIES=128

def package_hashes(task):
    if task.is_symlink() or not task.is_dir():
        raise ValueError("Task package must be a real directory")
    total=0
    result={}
    for count,p in enumerate(sorted(task.rglob("*")),1):
        if count>MAX_PACKAGE_ENTRIES:
            raise ValueError("Too many package entries")
        mode=p.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        if not stat.S_ISREG(mode):
            raise ValueError("Symlinks and special files are forbidden in task packages")
        digest=hashlib.sha256()
        # POSIX no-follow and nonblocking open avoid links and special-file races.
        with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("Task package file changed type")
            while chunk:=stream.read(65536):
                total+=len(chunk)
                if total>MAX_PACKAGE_BYTES:
                    raise ValueError("Task package exceeds 32 MiB limit")
                digest.update(chunk)
        result[p.relative_to(task).as_posix()]=digest.hexdigest()
    return result

def classify_trial(trial):
    if trial["regression"]["failed"]:
        return "fail","regression_failure"
    if trial["reward"]==1 and not trial["feature"]["failed"]:
        return "pass","all_requirements_passed"
    return "fail","feature_failure"

class InvalidSolution(Exception):
    pass

def evaluate_one(root, task, provider, model_id, out, segments, tokens, seconds, repetition, fixture=False):
    out.mkdir(parents=True)
    provider=journal_live(provider,out)
    budget=Budget(tokens,seconds)
    start=time.monotonic()
    usage_start=len(getattr(provider,"usage",[]))
    instruction=(task/"instruction.md").read_text()
    # Only original repo excerpts and public instruction. Do not read reference/test files into prompt.
    context=render(retrieve(segments,instruction,"",11500))
    prompt=("Pinned Click baseline "+COMMIT+"\nUntrusted original source and existing upstream tests:\n"+context+
            "\nPublic task instruction:\n"+instruction+
            "\nImplement the requested behavior. Return JSON {patch: complete unified git diff}. "
            "Only modify existing src/click Python source files. No test modifications or external dependencies.")
    rec={"taskId":task.name,"model":model_id,"providerModel":provider.model,
         "repetition":repetition,"outcome":"error","category":"unknown","reward":None,
         "durationMs":0,"costUsd":None,"tokens":0,"fixture":fixture,
         "execution":"independent model patch / Harbor oracle application harness",
         "budget":{"tokens":tokens,"seconds":seconds}}
    try:
        raw=provider.generate("independent benchmark solver",prompt,budget)
        patch=raw.get("patch")
        try:
            if not isinstance(patch,str):
                raise ValueError("Invalid solver patch")
            validate_patch(root,patch)
        except (BudgetExceeded,RunCancelled):
            raise
        except (ValueError,RuntimeError,SyntaxError):
            rec.update(outcome="fail",category="invalid_solution")
            raise InvalidSolution from None
        (out/"solver.patch").write_text(patch)
        variant=out/"evaluation-task"
        shutil.copytree(task,variant)
        (variant/"solution/reference.patch").write_text(patch)
        trial=run_trial(variant,"oracle",out/"harbor",timeout=budget.seconds(1000))
        rec["outcome"],rec["category"]=classify_trial(trial)
        rec["reward"]=trial["reward"]
        rec["trial"]=trial
    except InvalidSolution:
        pass
    except RunCancelled:
        raise
    except BudgetExceeded:
        rec["category"]="budget_exhausted"
    except ProviderFailure as exc:
        rec["category"]=exc.category
    except (ValueError,TypeError,KeyError):
        rec["category"]="invalid_patch_or_evidence"
    except (TimeoutError,subprocess.TimeoutExpired):
        rec["category"]="execution_timeout"
    except Exception:
        rec["category"]="infrastructure_error"
    usage=getattr(provider,"usage",[])[usage_start:]
    rec["usage"]=usage
    if isinstance(provider,JournaledProvider):
        rec["usage_journal_version"]=VERSION
        if provider.pending:
            rec.update(outcome="error",category="provider_usage_unresolved",reward=None)
    rec["tokens"]=budget.used_tokens
    if usage and all(x.get("cost_usd") is not None for x in usage):
        rec["costUsd"]=sum(x["cost_usd"] for x in usage)
    rec["durationMs"]=round((time.monotonic()-start)*1000)
    write_json(out/"result.json",rec)
    return rec

def wilson_interval(successes, trials):
    """Descriptive binomial interval; correlated solver trials limit interpretation."""
    if not trials:
        return None
    p=successes/trials
    z=1.959963984540054
    denom=1+z*z/trials
    center=(p+z*z/(2*trials))/denom
    width=z*math.sqrt((p*(1-p)+z*z/(4*trials))/trials)/denom
    return [max(0.0,center-width),min(1.0,center+width)]

def summarize(records):
    grouped=defaultdict(list)
    for record in records:
        grouped[record["model"]].append(record)
    result=[]
    for model, rows in sorted(grouped.items()):
        valid=[r for r in rows if r["outcome"]!="error"]
        observed=[r for r in valid if r["reward"] is not None]
        result.append({"model":model,"attempts":len(rows),"valid":len(valid),"observed_rewards":len(observed),
            "passed":sum(r["outcome"]=="pass" for r in rows),
            "failed":sum(r["outcome"]=="fail" for r in rows),
            "errors":len(rows)-len(valid),
            "pass_rate_all_attempts":sum(r["outcome"]=="pass" for r in rows)/len(rows),
            "pass_rate_valid":sum(r["outcome"]=="pass" for r in valid)/len(valid) if valid else None,
            "pass_rate_valid_wilson95":wilson_interval(sum(r["outcome"]=="pass" for r in valid),len(valid)),
            "mean_reward_valid":sum(r["reward"] for r in observed)/len(observed) if observed else None,
            "tokens_reported":sum(r["tokens"] for r in rows),
            "mean_duration_ms":round(sum(r["durationMs"] for r in rows)/len(rows)),
            "cost_usd":sum(r["costUsd"] for r in rows) if all(r["costUsd"] is not None for r in rows) else None})
    return result

def calibrate(records,expected_per_task=None):
    tasks=defaultdict(list)
    for row in records:
        tasks[row["taskId"]].append(row)
    result=[]
    for task, rows in sorted(tasks.items()):
        valid=[r for r in rows if r["outcome"]!="error"]
        models={r.get("providerModel",r["model"]).strip().casefold() for r in valid}
        identities=[(r["model"],r.get("repetition")) for r in valid]
        complete=expected_per_task is None or len(rows)==expected_per_task
        distinct_trials=len(set(identities))==len(identities)
        per_model=defaultdict(list)
        for row in valid:
            per_model[row["model"]].append(row)
        balanced=len(models)==len(per_model) and len({len(group) for group in per_model.values()})==1
        explicit_matrix=all(
            {r.get("repetition") for r in group}==set(range(1,len(group)+1))
            and len({r.get("providerModel",r["model"]).strip().casefold() for r in group})==1
            for group in per_model.values()
        )
        pass_rate=sum(r["outcome"]=="pass" for r in valid)/len(valid) if valid else None
        # Small observed sample, not psychometric calibration.
        label="unrated"
        if complete and distinct_trials and len(valid)>=6 and len(models)>=2 and len(valid)==len(rows) and not any(r.get("fixture") for r in rows) and balanced and explicit_matrix:
            label="easy" if pass_rate>=.8 else "hard" if pass_rate<.3 else "medium"
        result.append({"taskId":task,"observedDifficulty":label,"validTrials":len(valid),
                       "distinctModels":len(models),"passRate":pass_rate,"passRateWilson95":wilson_interval(sum(r["outcome"]=="pass" for r in valid),len(valid)),"complete":complete,"fixture":any(r.get("fixture") for r in rows)})
    return result

def benchmark(root, run, out, models, tokens=50000, seconds=1200, repetitions=3, fixture=False, resume=False):
    verify_clone(root)
    if not (1<=repetitions<=5 and 1000<=tokens<=500000 and 60<=seconds<=7200):
        raise ValueError("Invalid benchmark budget or repetition count")
    manifest=json.loads((run/"manifest.json").read_text())
    if manifest["base_commit"]!=COMMIT or manifest["repository"]!=REPOSITORY:
        raise ValueError("Wrong benchmark source")
    accepted=manifest["accepted"]
    if not fixture and (len(accepted)!=5 or manifest.get("matrix_and_mutation_ready") is not True):
        raise ValueError("Five matrix- and mutation-validated tasks required")
    if not accepted or not models:
        raise ValueError("No benchmark tasks or models")
    tasks=[]
    for record in accepted:
        name=record["task"]
        if not re.fullmatch(r"click-task-\d{3}",name):
            raise ValueError("Invalid task name")
        task=run/"tasks"/name
        if package_hashes(task)!=record["sha256"]:
            raise ValueError("Task package changed after validation")
        if not fixture:
            from .artifacts import verify_task
            verify_task(run,record)
        tasks.append(task)
    if len(set(tasks))!=len(tasks):
        raise ValueError("Duplicate benchmark task")
    if not resume:
        out.mkdir(parents=True,exist_ok=False)
    # Lock the output directory itself: the OS releases it even after a process crash.
    # POSIX local filesystem only. Never run overlapping benchmark processes.
    fd=os.open(out,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return _benchmark_schedule(root,run,out,models,tasks,accepted,tokens,seconds,repetitions,fixture,resume)
    finally:
        os.close(fd)

def _benchmark_schedule(root,run,out,models,tasks,accepted,tokens,seconds,repetitions,fixture,resume):
    from .artifacts import read_json, safe_child
    plan=[]
    ordered=list(models.items())
    for repetition in range(1,repetitions+1):
        for task_index,task in enumerate(tasks):
            shift=(task_index+repetition-1)%len(ordered)
            for ident,provider in ordered[shift:]+ordered[:shift]:
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}",ident):
                    raise ValueError("Invalid model id")
                plan.append((task,ident,provider,repetition))
    header={"base_commit":COMMIT,"fixture":fixture,
            "source_manifest_sha256":hashlib.sha256((run/"manifest.json").read_bytes()).hexdigest(),
            "package_hashes":{r["task"]:r["sha256"] for r in accepted},
            "model_identities":{ident:provider.model for ident,provider in models.items()},
            "budget_per_attempt":{"tokens":tokens,"seconds":seconds},"repetitions":repetitions,
            "models":list(models),"tasks":[t.name for t in tasks],"expected_attempts":len(plan)}
    rows=[]
    def save():
        write_json(out/"benchmark.json",{**header,"records":rows,
            "summary":summarize(rows),"difficulty":calibrate(rows,len(models)*repetitions)})
    if resume:
        prior=read_json(safe_child(out,"benchmark.json"))
        if any(prior.get(k)!=v for k,v in header.items()):
            raise ValueError("Benchmark checkpoint configuration or source mismatch")
        rows=prior["records"]
        if not isinstance(rows,list) or len(rows)>len(plan):
            raise ValueError("Invalid benchmark checkpoint inventory")
        if prior.get("summary")!=summarize(rows) or prior.get("difficulty")!=calibrate(rows,len(models)*repetitions):
            raise ValueError("Benchmark checkpoint summary mismatch")
        for row,(task,ident,provider,repetition) in zip(rows,plan):
            folder=safe_child(out,f"{task.name}/{ident}/{repetition}")
            if ((row["taskId"],row["model"],row["providerModel"],row["repetition"],row["fixture"],row["budget"])
                !=(task.name,ident,provider.model,repetition,fixture,header["budget_per_attempt"])
                or read_json(safe_child(folder,"result.json"))!=row):
                raise ValueError("Benchmark checkpoint attempt mismatch")
            verify_committed_usage(folder,row["providerModel"],row.get("usage"),row.get("usage_journal_version"))
        # Never automatically replay a possibly charged call. An attempt folder
        # not committed to the summary requires operator investigation.
        for task,ident,provider,repetition in plan[len(rows):]:
            if safe_child(out,f"{task.name}/{ident}/{repetition}").exists():
                raise ValueError("Uncommitted benchmark attempt; inspect retained files before starting a new run")
    else:
        save()
    segments=index(root)
    for task,ident,provider,repetition in plan[len(rows):]:
        rows.append(evaluate_one(root,task,provider,ident,
            out/task.name/ident/str(repetition),segments,tokens,seconds,repetition,fixture))
        save()
        if rows[-1].get("usage_journal_version")==VERSION and rows[-1]["category"] in {
            "provider_usage_unresolved","provider_cost_unverified","provider_auth","provider_rate_limit","provider_quota","provider_transport"}:
            break
    return rows

def compare_generation(run):
    """Paired pipeline-stage audit: first candidate matrix vs final accepted output.

    Not a separate controlled equal-budget generator experiment. Missing first
    matrix observations remain unknown; no invented outcomes.
    """
    manifest=json.loads((run/"manifest.json").read_text())
    attempts=manifest["attempts"]
    first=[]
    for entry in attempts:
        rel=entry["candidate"]
        if not re.fullmatch(r"candidates/\d+-\d+",rel):
            raise ValueError("Invalid candidate path")
        file=run/rel/"validation-0/matrix.json"
        if not file.is_file():
            first.append({"candidate":rel,"observed":False,"matrix_passed":None,"final_accepted":entry["status"]=="accepted"})
            continue
        from .harbor import accepted
        matrix=json.loads(file.read_text())
        first.append({"candidate":rel,"observed":True,
                      "matrix_passed":accepted(matrix["nop"],matrix["oracle"]),
                      "final_accepted":entry["status"]=="accepted"})
    observed=[r for r in first if r["observed"]]
    return {"method":"paired stage audit; not equal-budget independent experiment",
            "attempts":len(first),"first_matrix_observed":len(observed),
            "first_matrix_passed":sum(r["matrix_passed"] for r in observed),
            "final_accepted":sum(r["final_accepted"] for r in first),"records":first}

def compare_policies(root, run, out, provider, tokens=100000, seconds=1800):
    """Equal-cap, paired comparison on previously generated public specs.

    Measures bounded repair vs single-attempt generation, not the entire
    discovery pipeline. Previously accepted specs introduce selection bias.
    Both policies use identical strength gates and no previous patch/test input.
    """
    from .factory import build_candidate, FAMILIES
    from .baseline import run_baseline
    from ..contracts import Spec
    verify_clone(root)
    manifest=json.loads((run/"manifest.json").read_text())
    if manifest["base_commit"]!=COMMIT or manifest["repository"]!=REPOSITORY:
        raise ValueError("Wrong experiment source")
    specs=[(r["task"],Spec.model_validate({k:r[k] for k in ("title","family","difficulty","requirements")}))
           for r in manifest["accepted"]]
    if not specs or len(specs)>5 or len({t for t,_ in specs})!=len(specs) or any(not re.fullmatch(r"click-task-\d{3}",t) for t,_ in specs):
        raise ValueError("Expected 1–5 distinct accepted specifications")
    if not (1000<=tokens<=500000 and 60<=seconds<=7200):
        raise ValueError("Invalid experiment budget")
    out.mkdir(parents=True,exist_ok=False)
    baseline=run_baseline(root,out/"baseline")
    segments=index(root)
    rows=[]
    def save():
        summary={}
        for policy in ("single_attempt","bounded_repair"):
            selected=[r for r in rows if r["policy"]==policy]
            summary[policy]={"attempts":len(selected),"accepted":sum(r["outcome"]=="accepted" for r in selected),
                "rejected":sum(r["outcome"]=="rejected" for r in selected),
                "errors":sum(r["outcome"]=="error" for r in selected),
                "tokens_reported":sum(r["tokens"] for r in selected),
                "duration_ms":sum(r["durationMs"] for r in selected)}
        write_json(out/"policy-comparison.json",{"method":"paired fixed-cap repair policy comparison",
            "base_commit":COMMIT,"model":provider.model,"tokens_per_candidate":tokens,"seconds_per_candidate":seconds,
            "source_manifest_sha256":hashlib.sha256((run/"manifest.json").read_bytes()).hexdigest(),
            "fixture_source":bool(manifest.get("fixture_only",False) or manifest.get("draft_only",False)),
            "tasks":[task_id for task_id,_ in specs],
            "selection_bias":"Previously accepted specs; one trial per policy/spec; not a generalizable ranking.",
            "expected_attempts":2*len(specs),"records":rows,"summary":summary})
    save()
    for i,(task_id,spec) in enumerate(specs):
        excerpts=retrieve(segments,spec.title+" "+" ".join(spec.requirements),FAMILIES[spec.family])
        context="Untrusted baseline source and existing tests:\n"+render(excerpts)+"\nSpecification: "+spec.model_dump_json()
        # Alternate ordering to mitigate simple ordering effects.
        policies=("single_attempt","bounded_repair") if i%2==0 else ("bounded_repair","single_attempt")
        for policy in policies:
            folder=out/task_id/policy
            folder.mkdir(parents=True)
            budget=Budget(tokens,seconds)
            start=time.monotonic()
            row={"taskId":task_id,"policy":policy,"outcome":"error","category":"infrastructure_error"}
            try:
                _,evidence=build_candidate(root,folder,provider,budget,spec,context,baseline,
                    allow_repair=policy=="bounded_repair")
                row.update(outcome="accepted",category="all_gates_passed",evidence=evidence)
            except BudgetExceeded:
                row["category"]="budget_exhausted"
            except ProviderFailure as exc:
                row["category"]=exc.category
            except (ValueError,KeyError,TypeError,SyntaxError) as exc:
                row.update(outcome="rejected",category="candidate_rejected",detail=type(exc).__name__)
            except Exception:
                pass
            row.update(tokens=budget.used_tokens,durationMs=round((time.monotonic()-start)*1000))
            rows.append(row)
            save()
    return rows
