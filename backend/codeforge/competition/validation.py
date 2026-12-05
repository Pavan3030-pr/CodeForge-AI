"""Shared real-Harbor quality gate used by generation and CI."""
import json
from .harbor import run_trial, accepted
from .packaging import write_task
from .generation_protocol import recount_patch
from .quality import patch_fingerprint, mutation_gate, mutation_killed

def validate_matrix(task, out, budget, progress=None):
    progress=progress or (lambda *args: None)
    progress('validation','running','Harbor NOP: verifying original behavior')
    nop=run_trial(task,"nop",out/"nop",timeout=budget.seconds(1000))
    progress("validation","running",f"NOP reward: {nop['reward']}; running Oracle")
    oracle=run_trial(task,"oracle",out/"oracle",timeout=budget.seconds(1000))
    progress("validation","running",f"Observed NOP {nop['reward']}, Oracle {oracle['reward']}")
    return nop,oracle

def validate_strength(root,task,spec,patch,tests,baseline,nop,oracle,variants,out,budget,progress=None):
    progress=progress or (lambda *args: None)
    if not accepted(nop,oracle):
        raise ValueError("Harbor NOP/Oracle validity gate failed")
    repeats=[]
    for i in (2,3):
        progress("validation","running",f"Oracle repetition {i}/3")
        repeat=run_trial(task,"oracle",out/f"oracle-repeat-{i}",timeout=budget.seconds(1000))
        repeats.append(repeat)
        if not accepted(nop,repeat):
            raise ValueError("Harbor repeatability gate failed")
    if not isinstance(variants,list) or len(variants)!=3 or not all(isinstance(p,str) for p in variants):
        raise ValueError("Exactly three adversarial patches required")
    seen={patch_fingerprint(patch)}
    records=[]
    for i,variant in enumerate(variants,1):
        variant=recount_patch(variant)
        fingerprint=patch_fingerprint(variant)
        if fingerprint in seen:
            raise ValueError("Duplicate adversarial variant")
        seen.add(fingerprint)
        mutant=out/f"mutant-{i}"
        write_task(root,mutant,spec,variant,tests,baseline)
        progress("validation","running",f"Adversarial mutation {i}/3")
        trial=run_trial(mutant,"oracle",out/f"mutation-trial-{i}",timeout=budget.seconds(1000))
        records.append({"fingerprint":fingerprint,"killed":mutation_killed(trial,oracle),"trial":trial,"patch":variant})
        (out/"mutation-evidence.json").write_text(json.dumps(records,indent=2))
    if not mutation_gate(records):
        raise ValueError("Adversarial mutation gate failed")
    return repeats,records
