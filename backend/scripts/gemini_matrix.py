"""Staged bounded matrix repair; production factory remains unchanged.

One repair per failure class (tests/reference), at most three matrices.
Preserve every original trial and log deterministic test normalizations.
"""
import json

from codeforge.budget import BudgetExceeded, RunCancelled
from codeforge.provider import ProviderFailure
from codeforge.competition import factory
from codeforge.competition.indexed_edits import named_trace
from codeforge.competition.traceability import validate_trace
from normalize_conversion_tests import normalize_success_conversions


def normalize_tests(candidate, code, trace, requirements, phase):
    changed, edits = normalize_success_conversions(code)
    if not edits:
        return code, trace, None
    mapped = validate_trace(changed, requirements, named_trace(changed, requirements))
    source = "tests-before-normalization-" + phase + ".py"
    (candidate/source).write_text(code)
    record = {"target": "test-assertion-normalization", "phase": phase,
              "original_source": source, "changes": edits, "new_model_requests": 0}
    factory.write_json(candidate/("test-normalization-" + phase + ".json"), record)
    return changed, mapped, record


def reference_with_truncation_retry(provider, budget, context, feedback, root):
    try:
        return factory.reference(provider,budget,context,feedback,root)
    except ProviderFailure as exc:
        # Each logical call gets its own journal entry; do not retry a pending
        # or unaccounted request, nor other invalid responses.
        usage = getattr(provider, "usage", [])
        if (exc.category != "provider_invalid_response"
                or getattr(provider, "pending", False)
                or not usage or usage[-1].get("response_status") != "MAX_TOKENS"):
            raise
        return factory.reference(provider,budget,context,feedback +
            "\nPrevious response was truncated. Use the smallest complete indexed edits. "
            "Return compact JSON without repeated code or commentary.",root)


def build_candidate(root,candidate,provider,budget,spec,context,baseline,allow_repair=True,progress=None):
    progress=progress or (lambda *args: None)
    progress('reference','running','Generating scoped reference patch')
    try:
        patch=reference_with_truncation_retry(provider,budget,context,"",root)
        factory.validate_patch(root,patch)
    except (BudgetExceeded, RunCancelled, ProviderFailure):
        raise
    except (ValueError,RuntimeError,KeyError,TypeError,SyntaxError):
        if not allow_repair:
            raise
        patch=reference_with_truncation_retry(provider,budget,context,"Previous output was invalid or out of scope. Use supplied source IDs and original line ranges when available; otherwise use exact unique anchors.",root)
        factory.validate_patch(root,patch)
    progress('reference','passed','Reference patch passed scope checks')
    progress('tests','running','Generating independent tests and traceability')
    try:
        tests,trace=factory.independent_tests(provider,budget,context,spec.requirements)
    except (ValueError,KeyError,TypeError,SyntaxError):
        if not allow_repair:
            raise
        tests,trace=factory.independent_tests(provider,budget,context,spec.requirements,"Previous test syntax or requirement mapping was invalid; correct it.")
    progress('tests','passed','Test structure and mapping validated')
    repairs=[]
    tests, trace, normalization = normalize_tests(candidate, tests, trace, spec.requirements, "initial")
    if normalization:
        repairs.append(normalization)
    used_repairs=set()
    iteration=0
    while True:
        folder=candidate/("validation-0" if iteration == 0 else "validation-1")
        if folder.exists():
            folder.rename(candidate/f"matrix-before-{iteration}")
        folder.mkdir()
        task=folder/"task"
        hashes=factory.write_task(root,task,spec.model_dump(),patch,tests,baseline)
        factory.write_json(folder/"trace.json",trace)
        progress('validation','running',f'Harbor matrix, attempt {iteration+1}')
        nop,oracle=factory.validate_matrix(task,folder,budget,progress)
        factory.write_json(folder/"matrix.json",{"nop":nop,"oracle":oracle})
        if factory.accepted(nop,oracle):
            progress("validation","running","Generating independent adversarial mutation proposals")
            inventory, numbered = factory.numbered_source(root, context)
            if inventory:
                raw = provider.generate("adversarial mutation", context.rsplit("\nSpecification: ", 1)[-1] + "\nReference patch:\n" + patch + "\nNumbered ORIGINAL baseline source:\n" + numbered + '\nReturn only JSON {"variants":[{"range_edits":[{"source":"S1","start":12,"end":13,"new":"replacement Python lines"}]}]}. Include exactly three independent variant objects, each with 1–12 nonoverlapping ranges of ORIGINAL absolute line numbers from the numbered source. Each variant must be a plausible incorrect implementation against the original baseline, preserve defaults and modify only existing Click source. No test access. No prose.' , budget)
                variants = raw.get("variants")
                if isinstance(variants, list) and len(variants) == 3 and set(raw) == {"variants"} and all(isinstance(v, dict) and "range_edits" in v for v in variants):
                    proposed = [factory.coordinate_patch(root, v, inventory) for v in variants]
                else:
                    proposed = factory.mutation_patches(root, raw)
            else:
                raw=provider.generate("adversarial mutation",context+"\nReference patch:\n"+patch+
                    "\nReturn one JSON object with key variants containing exactly three objects, each with an edits array of {path, old, new} exact source replacements against the ORIGINAL baseline, not the modified reference. Each variant must contain all necessary changes to implement a plausible incorrect feature. Use exact unique source anchors; no prose. "
                    "Each must be a plausible wrong implementation, preserve existing behavior, and modify only existing src/click Python files. No test access.",budget)
                proposed = factory.mutation_patches(root, raw)
            factory.write_json(folder/"mutation-proposals.json", proposed)
            factory.write_json(candidate/"repairs.json",repairs)
            progress("validation","running","Oracle repetitions and adversarial mutations")
            repeats,mutations=factory.validate_strength(root,task,spec.model_dump(),patch,tests,baseline,nop,oracle,proposed,folder,budget,progress)
            factory.write_json(candidate/"repairs.json",repairs)
            return task,{"sha256":hashes,"nop":nop,"oracle":oracle,"oracle_repeats":repeats,"mutations":mutations,
                "traceability":factory.attach_observations(trace,nop,oracle),"repairs":repairs,
                "validation_dir":str(folder.relative_to(candidate)), "first_matrix_passed":iteration==0}
        if not allow_repair or len(used_repairs) >= 2:
            break
        target=factory.repair_target(nop,oracle)
        if target not in {"reference", "tests"} or target in used_repairs:
            break
        used_repairs.add(target)
        progress("validation","running","Bounded repair: "+target)
        repairs.append({"target":target,"nop_reward":nop["reward"],"oracle_reward":oracle["reward"]})
        factory.write_json(candidate/"repairs.json",repairs)
        if target=="reference":
            # Never expose test code, names, assertions, or oracle/reference results to test writer.
            feedback="Repair implementation for requirement numbers "+json.dumps(factory.failed_requirements(trace,oracle))+". Preserve all existing tests; regression failures: "+str(len(oracle["regression"]["failed"]))+"." + "\nPrevious reference patch (untrusted):\n" + patch
            patch=reference_with_truncation_retry(provider,budget,context,feedback,root)
            factory.validate_patch(root,patch)
        elif target=="tests":
            tests,trace=factory.independent_tests(provider,budget,context,spec.requirements,
                "Some tests passed on the original baseline. Every test must explicitly exercise the new API, including default/compatibility tests. Strengthen checks of the specified NEW behavior; no implementation details provided.")
            tests, trace, normalization = normalize_tests(candidate, tests, trace, spec.requirements, "matrix-test-repair")
            if normalization:
                repairs.append(normalization)
                factory.write_json(candidate/"repairs.json", repairs)
        else:
            break
        iteration+=1
    raise ValueError("Harbor matrix failed after independent bounded repairs")


def install_matrix_repair():
    factory.build_candidate = build_candidate
