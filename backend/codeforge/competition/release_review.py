"""Independent release screening; no generated reference or test code enters prompts.

This is an additional model-assisted novelty audit, not a proof that a feature
does not exist or that a human organizer has approved the submission.
"""
import hashlib
from pathlib import Path
from .artifacts import load_manifest, report, safe_child, verify_task
from .baseline import COMMIT, verify_clone
from .intelligence import index, upstream_snapshot, review_candidate
from .evaluation import write_json
from .usage_journal import journal_live, JournaledProvider, VERSION
from ..budget import Budget
from ..contracts import Spec

def audit_release(root:Path,run:Path,out:Path,reviewer,tokens=100000,seconds=1800):
    verify_clone(root)
    manifest=load_manifest(run)
    if not report(run)["fivePackageGate"]:
        raise ValueError("Five verified packages required for independent review")
    generator=manifest.get("model")
    if not isinstance(generator,str) or not generator.strip() or reviewer.model.strip().casefold()==generator.strip().casefold():
        raise ValueError("Use an independent reviewer model distinct from the generation model")
    if not 1000<=tokens<=500000 or not 60<=seconds<=7200:
        raise ValueError("Invalid review budget")
    budget=Budget(tokens,seconds)
    out.mkdir(parents=True,exist_ok=False)
    upstream=upstream_snapshot(out/"upstream",budget)
    source=index(out/"upstream")
    reviewer=journal_live(reviewer,out)
    rows=[]
    binding=hashlib.sha256(safe_child(run,"manifest.json").read_bytes()).hexdigest()
    def save():
        result={"base_commit":COMMIT,"upstream_commit":upstream,"generator":generator,
                "reviewer":reviewer.model,"source_manifest_sha256":binding,
                "expected_tasks":5,"reviews":rows,"tokens_reported":budget.used_tokens,
                "independent_screen_passed":len(rows)==5 and all(r["review"]["verdict"]=="novel" for r in rows),
                "submission_ready":False,
                "limitation":"Distinct configured model, retrieved upstream excerpts and all other specs; human review still required."}
        if isinstance(reviewer,JournaledProvider):
            result.update(usage_journal_version=VERSION,provider_usage=reviewer.usage)
        write_json(out/"independent-review.json",result)
        return result
    save()
    for record in manifest["accepted"]:
        budget.seconds()
        verify_task(run,record)
        spec=Spec.model_validate({k:record[k] for k in ("title","family","difficulty","requirements")})
        others=[{k:r[k] for k in ("title","family","requirements")} for r in manifest["accepted"] if r["task"]!=record["task"]]
        review=review_candidate(reviewer,budget,spec,source,upstream,others)
        rows.append({"task":record["task"],"package_sha256":record["sha256"],"review":review})
        save()
    return save()
