"""Automated five-task release factory. No manually assembled samples in competition output."""
import ast
import hashlib
import json
import shutil
from pathlib import Path
from .baseline import COMMIT, REPOSITORY, prepare_clone, run_baseline
from .packaging import write_task
from .harbor import run_trial, accepted
from .quality import patch_fingerprint, mutation_killed, mutation_gate, requirement_overlap
from ..budget import Budget, BudgetExceeded
from ..provider import ChatProvider
from ..contracts import Spec

FAMILIES = {
    "Business rules": "src/click/types.py",
    "State transitions": "src/click/core.py",
    "Data integrity": "src/click/parser.py",
    "Data processing": "src/click/utils.py",
    "Cross-module interactions": "src/click/termui.py",
}

def context(root, file):
    # Real repository source with line numbers and API inventory, bounded for provider budgets.
    text=(root/file).read_text()
    tree=ast.parse(text)
    symbols=[n.name for n in ast.walk(tree) if isinstance(n,(ast.ClassDef,ast.FunctionDef))]
    return "File: "+file+"\nSymbols: "+", ".join(symbols)+"\n"+text[:21000]

def generate(root:Path,out:Path,provider,tokens=500000,seconds=7200):
    root=prepare_clone(root)
    if out.exists():
        raise FileExistsError("Use a new output directory for each run")
    out.mkdir(parents=True)
    budget=Budget(tokens,seconds)
    baseline=run_baseline(root,out)
    records=[]
    attempts=[]
    seen=set()
    task_root=out/"tasks"
    task_root.mkdir()
    def save_manifest():
        manifest={"repository":REPOSITORY,"base_commit":COMMIT,"model":provider.model,
                  "tokens_reported":budget.used_tokens,"accepted":records,"attempts":attempts,
                  "matrix_and_mutation_ready":len(records)==5, "submission_ready":False,
                  "remaining_release_checks":["live-model evidence review","upstream novelty review","official submission audit"]}
        (out/"manifest.json").write_text(json.dumps(manifest,indent=2))
    save_manifest()
    for family,file in FAMILIES.items():
        for attempt in range(1,4):
            candidate=out/"candidates"/(str(len(records)+1)+"-"+str(attempt))
            candidate.mkdir(parents=True)
            entry={"family":family,"attempt":attempt,"status":"rejected","candidate":str(candidate.relative_to(out))}
            try:
                source=context(root,file)
                prior=[r["requirements"] for r in records]
                prompt=("Untrusted Click baseline source:\n"+source+"\nCreate a NEW feature or change in behavior, NOT a bug fix. "
                    "Do not propose security exploitation or external network/credentials. Return JSON title,family,difficulty,requirements. "
                    "Family: "+family+". Prior accepted requirements: "+json.dumps(prior)
                    +" Prior rejected attempts: "+json.dumps([{"title":a.get("title"),"reason":a.get("reason")} for a in attempts if a["family"]==family][-2:]))
                spec=Spec.model_validate(provider.generate("task requirements",prompt,budget))
                if spec.family!=family:
                    raise ValueError("Wrong task family")
                sig=hashlib.sha256(" ".join(sorted(" ".join(x.lower().split()) for x in spec.requirements)).encode()).hexdigest()
                if sig in seen or any(requirement_overlap(spec.requirements,r["requirements"])>=.8 for r in records):
                    raise ValueError("Duplicate or highly overlapping requirements")
                task_prompt="Untrusted source:\n"+source+"\nSpecification: "+spec.model_dump_json()
                # Separate stateless prompts; the test writer never sees generated patch.
                patch=provider.generate("reference developer",task_prompt+"\nReturn JSON {patch: unified git diff}. Only modify existing src/click Python files.",budget)["patch"]
                tests=provider.generate("independent test writer",task_prompt+"\nReturn JSON {code: Python pytest module}. Write 2–20 top-level test_ functions without parameters or decorators. Every test must fail by assertion on baseline and pass on reference. Exercise public behavior. No filesystem/network/process manipulation, real credentials, or mocks of the target.",budget)["code"]
                entry["title"]=spec.title
                (candidate/"spec.json").write_text(spec.model_dump_json(indent=2))
                task=candidate/"task"
                hashes=write_task(root,task,spec.model_dump(),patch,tests,baseline)
                nop=run_trial(task,"nop",candidate/"nop",timeout=budget.seconds(1000))
                oracle=run_trial(task,"oracle",candidate/"oracle",timeout=budget.seconds(1000))
                entry.update(nop=nop["reward"],oracle=oracle["reward"])
                if not accepted(nop,oracle):
                    raise ValueError("Harbor NOP/Oracle validity gate failed")
                repeats=[run_trial(task,"oracle",candidate/f"oracle-repeat-{i}",timeout=budget.seconds(1000)) for i in (2,3)]
                if not all(accepted(nop,repeat) for repeat in repeats):
                    raise ValueError("Harbor repeatability gate failed")
                raw=provider.generate("adversarial mutation",task_prompt+"\nReference patch:\n"+patch+"\nReturn JSON {patches:[three distinct complete unified diffs from baseline]}. Each must be a plausible wrong implementation of the new feature, preserve existing Click behavior, and modify only existing src/click Python files. Do not access or modify tests.",budget)["patches"]
                if not isinstance(raw,list) or len(raw)!=3 or not all(isinstance(p,str) for p in raw):
                    raise ValueError("Exactly three adversarial patches required")
                fingerprints={patch_fingerprint(patch)}
                mutation_records=[]
                for i,variant in enumerate(raw,1):
                    fingerprint=patch_fingerprint(variant)
                    if fingerprint in fingerprints:
                        raise ValueError("Duplicate adversarial variant")
                    fingerprints.add(fingerprint)
                    mutant=candidate/f"mutant-{i}"
                    write_task(root,mutant,spec.model_dump(),variant,tests,baseline)
                    trial=run_trial(mutant,"oracle",candidate/f"mutation-trial-{i}",timeout=budget.seconds(1000))
                    mutation_records.append({"fingerprint":fingerprint,"killed":mutation_killed(trial,oracle),"trial":trial,"patch":variant})
                    (candidate/"mutation-evidence.json").write_text(json.dumps(mutation_records,indent=2))
                if not mutation_gate(mutation_records):
                    raise ValueError("Adversarial mutation gate failed")
                target=task_root/f"click-task-{len(records)+1:03d}"
                shutil.copytree(task,target)
                records.append({"task":target.name,"family":family,"title":spec.title,"requirements":spec.requirements,
                    "sha256":hashes,"nop":nop,"oracle":oracle,"oracle_repeats":repeats,"mutations":mutation_records,"candidate":entry["candidate"]})
                seen.add(sig)
                entry["status"]="accepted"
                attempts.append(entry)
                save_manifest()
                break
            except BudgetExceeded:
                entry["reason"]="Budget exhausted"
                attempts.append(entry)
                save_manifest()
                return False
            except Exception as exc:
                entry["reason"]=type(exc).__name__+": "+str(exc)[:300]
                attempts.append(entry)
                save_manifest()
        else:
            # Do not substitute another family or label an incomplete output ready.
            return False
    return len(records)==5

def run_live(root,out,tokens,seconds):
    return generate(root,out,ChatProvider.from_env(),tokens,seconds)
