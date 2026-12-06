"""Generate five feature challenges, with bounded independent review and repair."""
import hashlib
import json
import shutil
import time
from pathlib import Path
from .baseline import COMMIT, REPOSITORY, prepare_clone, run_baseline
from .packaging import write_task, validate_patch
from .generation_protocol import patch_from_response, test_response, mutation_patches
from .indexed_edits import numbered_source, coordinate_patch, EDIT_INSTRUCTIONS, compact_test_context, named_trace
from .harbor import accepted
from .quality import similarity_profile
from .intelligence import index, symbols, retrieve, render, upstream_snapshot, review_candidate
from .traceability import validate_trace, failed_requirements, attach_observations
from .validation import validate_matrix, validate_strength
from ..budget import Budget, BudgetExceeded, RunCancelled
from ..provider import ChatProvider, ProviderFailure
from ..contracts import Spec
from .usage_journal import JournaledProvider, recover_usage, VERSION

FAMILIES = {
    "Business rules": "src/click/types.py",
    "State transitions": "src/click/core.py",
    "Data integrity": "src/click/parser.py",
    "Data processing": "src/click/utils.py",
    "Cross-module interactions": "src/click/termui.py",
}

def write_json(path,value):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2))
    tmp.replace(path)

def normalize_difficulty(raw,entry):
    """Normalize only unambiguous difficulty labels before strict schema validation."""
    value=raw.get("difficulty")
    if isinstance(value,str):
        label=value.strip().lower()
        canonical={"low":"easy","high":"hard"}.get(label,label)
        if canonical in {"easy","medium","hard"} and canonical!=value:
            entry["difficulty_normalization"]={"reported":value,"canonical":canonical}
            return {**raw,"difficulty":canonical}
    return raw

def reference(provider,budget,context,feedback="",root=None):
    inventory, numbered = numbered_source(root, context) if root is not None else ({}, "")
    if inventory:
        raw = provider.generate("reference developer", context.rsplit("\nSpecification: ", 1)[-1] + "\nNumbered baseline source:\n" + numbered + "\n" + EDIT_INSTRUCTIONS + " " + feedback, budget)
        if "range_edits" in raw:
            return coordinate_patch(root, raw, inventory)
        return patch_from_response(root, raw)
    raw=provider.generate("reference developer",context+
        '\nReturn one JSON object {"edits":[{"path":"src/click/example.py","old":"exact source substring","new":"replacement"}]}. '
        "Use 1–12 small, unique exact replacements; include indentation. Preserve defaults and every explicit requirement, including exact exception types. "
        "Never invent source context or copy whole files. No prose. "+feedback,budget)
    return patch_from_response(root,raw)

def independent_tests(provider,budget,context,requirements,feedback=""):
    raw=provider.generate("independent test writer",compact_test_context(context, requirements)+
        '\nReturn only {"code":"pytest source"}. Name each test test_r1_description for requirement 1, test_r2_description for requirement 2, and so on. '
        "Use one concise top-level test function per requirement, without parameters or decorators. Cover every requirement; no prose, planning, comments or duplicated trace data. "
        "All tests must fail by assertion on the baseline and pass on the feature. If a new keyword or method is absent, catch the expected TypeError or AttributeError and explicitly assert False; do not expect absence to raise AssertionError. "
        "Even compatibility tests must exercise the new opt-in API. No filesystem/network/process manipulation, real credentials, or mocks of the target. "
        "Aim for fewer than 1500 output tokens. "+feedback,budget)
    if set(raw) == {"code"}:
        code = raw["code"]
        try:
            mapping = named_trace(code, requirements)
        except ValueError:
            code, mapping = test_response(raw)
    else:
        code,mapping=test_response(raw)
    return code,validate_trace(code,requirements,mapping)

def repair_target(nop,oracle):
    if nop["regression"]["failed"] or oracle["regression"]["failed"]:
        return "reference" if not nop["regression"]["failed"] else "reject"
    if nop["feature"]["passed"]:
        return "tests"
    if oracle["feature"]["failed"]:
        return "reference"
    return "reject"

def build_candidate(root,candidate,provider,budget,spec,context,baseline,allow_repair=True,progress=None):
    progress=progress or (lambda *args: None)
    progress('reference','running','Generating scoped reference patch')
    try:
        patch=reference(provider,budget,context,"",root)
        validate_patch(root,patch)
    except (BudgetExceeded, RunCancelled, ProviderFailure):
        raise
    except (ValueError,RuntimeError,KeyError,TypeError,SyntaxError):
        if not allow_repair:
            raise
        patch=reference(provider,budget,context,"Previous output was invalid or out of scope. Use supplied source IDs and original line ranges when available; otherwise use exact unique anchors.",root)
        validate_patch(root,patch)
    progress('reference','passed','Reference patch passed scope checks')
    progress('tests','running','Generating independent tests and traceability')
    try:
        tests,trace=independent_tests(provider,budget,context,spec.requirements)
    except (ValueError,KeyError,TypeError,SyntaxError):
        if not allow_repair:
            raise
        tests,trace=independent_tests(provider,budget,context,spec.requirements,"Previous test syntax or requirement mapping was invalid; correct it.")
    progress('tests','passed','Test structure and mapping validated')
    repairs=[]
    iteration=0
    while True:
        folder=candidate/f"validation-{iteration}"
        folder.mkdir()
        task=folder/"task"
        hashes=write_task(root,task,spec.model_dump(),patch,tests,baseline)
        write_json(folder/"trace.json",trace)
        progress('validation','running',f'Harbor matrix, attempt {iteration+1}')
        nop,oracle=validate_matrix(task,folder,budget,progress)
        write_json(folder/"matrix.json",{"nop":nop,"oracle":oracle})
        if accepted(nop,oracle):
            progress("validation","running","Generating independent adversarial mutation proposals")
            inventory, numbered = numbered_source(root, context)
            if inventory:
                raw = provider.generate("adversarial mutation", context.rsplit("\nSpecification: ", 1)[-1] + "\nReference patch:\n" + patch + "\nNumbered ORIGINAL baseline source:\n" + numbered + '\nReturn only JSON {"variants":[{"range_edits":[{"source":"S1","start":12,"end":13,"new":"replacement Python lines"}]}]}. Include exactly three independent variant objects, each with 1–12 nonoverlapping ranges of ORIGINAL absolute line numbers from the numbered source. Each variant must be a plausible incorrect implementation against the original baseline, preserve defaults and modify only existing Click source. No test access. No prose.' , budget)
                variants = raw.get("variants")
                if isinstance(variants, list) and len(variants) == 3 and set(raw) == {"variants"} and all(isinstance(v, dict) and "range_edits" in v for v in variants):
                    proposed = [coordinate_patch(root, v, inventory) for v in variants]
                else:
                    proposed = mutation_patches(root, raw)
            else:
                raw=provider.generate("adversarial mutation",context+"\nReference patch:\n"+patch+
                    "\nReturn one JSON object with key variants containing exactly three objects, each with an edits array of {path, old, new} exact source replacements against the ORIGINAL baseline, not the modified reference. Each variant must contain all necessary changes to implement a plausible incorrect feature. Use exact unique source anchors; no prose. "
                    "Each must be a plausible wrong implementation, preserve existing behavior, and modify only existing src/click Python files. No test access.",budget)
                proposed = mutation_patches(root, raw)
            progress("validation","running","Oracle repetitions and adversarial mutations")
            repeats,mutations=validate_strength(root,task,spec.model_dump(),patch,tests,baseline,nop,oracle,proposed,folder,budget,progress)
            return task,{"sha256":hashes,"nop":nop,"oracle":oracle,"oracle_repeats":repeats,"mutations":mutations,
                "traceability":attach_observations(trace,nop,oracle),"repairs":repairs,
                "validation_dir":str(folder.relative_to(candidate)), "first_matrix_passed":iteration==0}
        if iteration or not allow_repair:
            break
        target=repair_target(nop,oracle)
        progress("validation","running","Bounded repair: "+target)
        repairs.append({"target":target,"nop_reward":nop["reward"],"oracle_reward":oracle["reward"]})
        write_json(candidate/"repairs.json",repairs)
        if target=="reference":
            # Never expose test code, names, assertions, or oracle/reference results to test writer.
            feedback="Repair implementation for requirement numbers "+json.dumps(failed_requirements(trace,oracle))+". Preserve all existing tests; regression failures: "+str(len(oracle["regression"]["failed"]))+"."
            patch=reference(provider,budget,context,feedback,root)
            validate_patch(root,patch)
        elif target=="tests":
            tests,trace=independent_tests(provider,budget,context,spec.requirements,
                "Some tests passed on the original baseline. Strengthen checks of the specified NEW behavior; no implementation details provided.")
        else:
            break
        iteration+=1
    raise ValueError("Harbor matrix failed after bounded repair")

def generate(root:Path,out:Path,provider,tokens=500000,seconds=7200,progress=None,checkpoint=None,resume_from=None,inherited_usage=None,durable_usage=False,one_task=False):
    progress=progress or (lambda *args: None)
    budget=Budget(tokens,seconds,checkpoint=checkpoint)
    budget.seconds()
    live_provider = isinstance(provider, ChatProvider)
    if live_provider:
        progress("repository", "running", "Checking remaining free-model requests (no inference)")
        try:
            remaining = provider.check_free_quota(budget)
        except ProviderFailure as exc:
            progress("repository", "failed", exc.category + "; no repository work or inference started")
            raise
        progress("repository", "running", f"Free-model quota available: {remaining} requests")
    progress('repository','running','Cloning pinned Click baseline')
    root=prepare_clone(root,budget)
    if out.exists():
        raise FileExistsError("Use a new output directory for each run")
    out.mkdir(parents=True)
    budget.seconds()
    progress('repository','running','Running native Click pytest baseline')
    baseline=run_baseline(root,out,budget)
    budget.seconds()
    progress("repository","running","Fetching official upstream snapshot and indexing source")
    upstream=out/"upstream"
    upstream_sha=upstream_snapshot(upstream,budget)
    baseline_index=index(root)
    upstream_index=index(upstream)
    budget.seconds()
    progress('repository','passed',f'{len(baseline["passed"])} native tests passed; pinned source verified')
    records,attempts,seen=[],[],set()
    task_root=out/"tasks"
    task_root.mkdir()
    recovery=None
    if resume_from is not None:
        from .recovery import restore_verified
        records,recovery=restore_verified(resume_from,out,baseline,upstream_sha,budget.seconds)
        seen={hashlib.sha256(" ".join(sorted(" ".join(x.lower().split()) for x in r["requirements"])).encode()).hexdigest() for r in records}
        progress("validation","running",f"Recovered {len(records)} verified task checkpoints")
    if durable_usage:
        provider=JournaledProvider(provider,out,inherited_usage or [])
    def save_manifest():
        write_json(out/"manifest.json",{"repository":REPOSITORY,"base_commit":COMMIT,"upstream_commit":upstream_sha,
            "model":provider.model,"recovery":recovery,"tokens_reported":budget.used_tokens,
            **({"usage_journal_version":VERSION} if durable_usage else {}),"provider_usage":[*(inherited_usage or []),*getattr(provider,"usage",[])],"accepted":records,"attempts":attempts,
            "matrix_and_mutation_ready":len(records)==5,"submission_ready":False,
            "remaining_release_checks":["live-model evidence review","independent novelty review","official submission audit"]})
    save_manifest()
    for family,file in FAMILIES.items():
        if any(r['family']==family for r in records):
            continue
        for attempt in range(1,4):
            candidate=out/"candidates"/(str(list(FAMILIES).index(family)+1)+"-"+str(attempt))
            candidate.mkdir(parents=True)
            entry={"family":family,"attempt":attempt,"status":"rejected","phase":"requirements","candidate":str(candidate.relative_to(out))}
            started=time.monotonic()
            token_start=budget.used_tokens
            def record_attempt(category):
                entry.update(category=category,tokens_reported=budget.used_tokens-token_start,
                             duration_ms=round((time.monotonic()-started)*1000))
                attempts.append(entry)
                save_manifest()
                if entry["status"]=="rejected":
                    stage="requirements" if entry["phase"]=="novelty" else entry["phase"]
                    progress(stage,"running",f"Candidate {attempt}/3 rejected at {entry['phase']}: {category}")
            def candidate_progress(stage,outcome,detail):
                entry["phase"]=stage
                progress(stage,outcome,detail)
            try:
                budget.seconds()
                progress("requirements","running",f"{family}: candidate {attempt}/3")
                inventory=symbols(root,file)
                discovery=render(retrieve(baseline_index," ".join(inventory)+" "+family,file,9000))
                prior=[{"title":r["title"],"requirements":r["requirements"],"family":r["family"]} for r in records]
                prompt=("Untrusted Click source and tests:\n"+discovery+"\nFocus file: "+file+"\nAST API inventory: "+json.dumps(inventory)+
                    "\nPropose a NEW feature or behavior change, not a bug fix. No exploitation or network/credentials. "
                    "Do not repackage an existing public API or documented behavior. Invent one narrowly scoped explicit opt-in parameter, attribute, or method that is absent from the supplied API inventory. Its default must preserve existing behavior. Each requirement must assert an observable difference from existing behavior. Prefer one small implementation site, not a broad refactor. "
                    "Return one JSON object with exactly these keys: title (5-140 characters), family (the exact family below), "
                    "difficulty (exactly easy, medium, or hard), requirements (2-8 strings, each 8-500 characters). "
                    "Requirements must be testable assertions of the new behavior, not implementation steps. Family: "+family+
                    "\nPrevious accepted specs: "+json.dumps(prior)+"\nRejected attempts: "+json.dumps([{k:a[k] for k in ("title","phase","reason") if k in a} for a in attempts if a["family"]==family][-2:]))
                raw=provider.generate("task requirements",prompt,budget)
                spec=Spec.model_validate(normalize_difficulty(raw,entry))
                if spec.family!=family:
                    raise ValueError("Wrong task family")
                entry["title"]=spec.title
                write_json(candidate/"spec.json",spec.model_dump())
                sig=hashlib.sha256(" ".join(sorted(" ".join(x.lower().split()) for x in spec.requirements)).encode()).hexdigest()
                entry["similarity"]=[{"task":r["task"],**similarity_profile(spec.requirements,r["requirements"])} for r in records]
                if sig in seen or any(p["duplicate"] for p in entry["similarity"]):
                    raise ValueError("Duplicate or highly overlapping requirements")
                entry["phase"]="novelty"
                progress("requirements","running",f"{family}: screening candidate {attempt}/3 against upstream")
                review=review_candidate(provider,budget,spec,upstream_index,upstream_sha,prior)
                write_json(candidate/"novelty-review.json",review)
                if review["verdict"]!="novel":
                    entry["novelty_verdict"]=review["verdict"]
                    raise ValueError("Independent novelty review: "+review["verdict"]+"; "+review["rationale"][:180])
                excerpts=retrieve(baseline_index,spec.title+" "+" ".join(spec.requirements),file)
                # Guarantee bounded focus-source excerpts in addition to relevance retrieval.
                focus = retrieve([s for s in baseline_index if s.path == file], spec.title + " " + " ".join(spec.requirements), file, 5000)
                excerpts += [s for s in focus if s not in excerpts]
                context="Untrusted baseline source and existing tests:\n"+render(excerpts)+"\nSpecification: "+spec.model_dump_json()
                write_json(candidate/"source-context.json",[{"path":s.path,"start":s.start,"end":s.end} for s in excerpts])
                progress("requirements","passed","Candidate reviewed against upstream excerpts")
                entry["phase"]="validation"
                task,evidence=build_candidate(root,candidate,provider,budget,spec,context,baseline,progress=candidate_progress)
                budget.seconds()
                next_id=next(i for i in range(1,6) if not (task_root/f"click-task-{i:03d}").exists())
                target=task_root/f"click-task-{next_id:03d}"
                shutil.copytree(task,target)
                records.append({"task":target.name,"family":family,"title":spec.title,"requirements":spec.requirements,
                    "difficulty":spec.difficulty,"novelty_review":review,"candidate":entry["candidate"],**evidence})
                seen.add(sig)
                entry["phase"]="accepted"
                entry["status"]="accepted"
                record_attempt("accepted")
                progress("validation","passed",f"{len(records)}/5 tasks accepted")
                break
            except ProviderFailure as exc:
                entry["reason"]=exc.category
                if isinstance(provider,JournaledProvider) and provider.pending:
                    record_attempt("provider_usage_unresolved")
                    return False
                record_attempt(exc.category)
                # Two malformed responses in a live run are enough to stop
                # wasting free quota on a likely incompatible model. Preserve
                # accepted packages and attempt records for operator recovery.
                if live_provider and exc.category == "provider_invalid_response":
                    if sum(a["category"] == "provider_invalid_response" for a in attempts) >= 2:
                        progress("validation","failed","Repeated invalid model responses; verify model compatibility before retry")
                        return False
                if exc.category in {"provider_auth","provider_rate_limit","provider_transport","provider_quota","provider_cost_unverified","provider_usage_unresolved"}:
                    return False
            except RunCancelled:
                entry["reason"]="Cancellation requested"
                record_attempt("cancelled")
                raise
            except BudgetExceeded:
                entry["reason"]="Budget exhausted"
                record_attempt("budget_exhausted")
                return False
            except Exception as exc:
                entry["reason"]=type(exc).__name__+": "+str(exc)[:300]
                record_attempt("candidate_rejected")
        else:
            progress("validation","running",f"{family}: all attempts rejected; continuing other families")
        if one_task:
            progress("validation","running","Single-family diagnostic ended; five-package gate remains incomplete")
            break
    progress("export","running","Preparing persistent evidence")
    return len(records)==5

def validate_live_parent(previous,out,model):
    """Only resume a same-model live checkpoint; never modify the parent."""
    from .artifacts import load_manifest, safe_child
    parent=previous.resolve()
    target=out.resolve()
    if target==parent or parent in target.parents or target in parent.parents:
        raise ValueError("Resume output and checkpoint must be separate directories")
    # Reject symlinked manifest paths before opening the checkpoint.
    safe_child(previous,"manifest.json")
    manifest=load_manifest(previous)
    if manifest.get("fixture_only") or manifest.get("draft_only"):
        raise ValueError("Fixture or draft checkpoint cannot be resumed as live generation")
    if manifest.get("model")!=model:
        raise ValueError("Resume requires the original explicit free generation model")
    usage=recover_usage(previous,manifest)
    if not isinstance(usage,list):
        raise ValueError("Checkpoint has no valid provider usage ledger")
    if manifest["accepted"] and not usage:
        raise ValueError("Accepted live tasks require recorded model usage")
    for row in usage:
        if (not isinstance(row,dict) or row.get("model")!=model
                or type(row.get("cost_usd")) not in (int,float) or row["cost_usd"]!=0
                or type(row.get("total_tokens")) is not int or row["total_tokens"]<0):
            raise ValueError("Checkpoint includes unverified or nonzero inference cost")
    return {**manifest,"provider_usage":usage}

def run_live(root,out,tokens,seconds,resume_from=None,one_task=False):
    from .artifacts import report
    provider=ChatProvider.from_env()
    if not 1000<=tokens<=500000 or not 60<=seconds<=7200:
        raise ValueError("Invalid generation budget")
    if out.exists():
        raise FileExistsError("Use a new output directory for each generation")
    if one_task and resume_from is not None:
        raise ValueError("Single-task diagnostic requires fresh output")
    inherited=[]
    if resume_from is not None:
        inherited=validate_live_parent(resume_from,out,provider.model)["provider_usage"]
    def progress(stage,outcome,detail):
        print(f"[{stage}] {outcome}: {detail}",flush=True)
    complete=generate(root,out,provider,tokens,seconds,progress=progress,resume_from=resume_from,
                      inherited_usage=inherited,durable_usage=True,one_task=one_task)
    verification=report(out)
    if one_task:
        print(f'DIAGNOSTIC_VERIFIED {verification["verified"]}/1; not a complete submission',flush=True)
        return verification["verified"]==1 and verification["fixtureOnly"] is False
    print(f'GENERATION_VERIFIED {verification["verified"]}/5; submission audit still required',flush=True)
    return bool(complete and verification["fivePackageGate"])
