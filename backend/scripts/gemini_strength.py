"""Bounded mutation-strength repair for the staged Gemini factory.

Preserves rejected trials and all original mutant patches; never changes the
reference or acceptance thresholds. The test writer receives only the public
specification, its own earlier tests and general coverage guidance.
"""
import json

from codeforge.competition import factory
from codeforge.competition.artifacts import read_json
from codeforge.competition.harbor import accepted
from codeforge.competition.indexed_edits import named_trace
from codeforge.competition.quality import mutation_gate
from codeforge.competition.traceability import validate_trace, attach_observations

STRENGTH_FEEDBACK = (
    "The existing independent tests did not establish every specified behavior. "
    "Generate additional black-box tests, one per requirement, using distinct "
    "names test_r1_strength_description, test_r2_strength_description, etc. "
    "Check exact observable results, expected error messages with the actual "
    "required values (not a generic alternative word), error types, every "
    "listed allowed value, rejected near-misses, and meaningful boundary cases "
    "where required by the specification. Do not add requirements, inspect "
    "implementation details, use test-specific branches, or test unspecified "
    "behavior. Each new test must fail by assertion on the baseline and pass "
    "on a correct implementation. All earlier tests will be retained."
)


def strengthen_candidate(root, candidate, provider, budget, spec, context, baseline, progress=None):
    progress = progress or (lambda *args: None)
    folders = [p for p in (candidate/"validation-1", candidate/"validation-0")
               if (p/"mutation-evidence.json").is_file()]
    if not folders:
        raise ValueError("Missing original mutation evidence")
    old = folders[0]
    matrix = read_json(old/"matrix.json")
    mutants = read_json(old/"mutation-evidence.json")
    if not accepted(matrix["nop"], matrix["oracle"]) or len(mutants) != 3 or mutation_gate(mutants):
        raise ValueError("No eligible failed strength gate")
    if any(r["trial"]["regression"]["failed"] or r["trial"]["feature"]["invalid"] or
           r["trial"]["feature"]["skipped"] for r in mutants):
        raise ValueError("Mutation failure is not a clean test-strength defect")
    if not any(r["trial"]["reward"] == 1.0 and not r["killed"] for r in mutants):
        raise ValueError("No surviving mutation to strengthen")
    reference = (old/"task/solution/reference.patch").read_text()
    original_tests = (old/"task/tests/test_feature.py").read_text()
    variants = [r["patch"] for r in mutants]
    progress("tests", "running", "One bounded independent test-strengthening pass; retain original mutants")
    additions, _ = factory.independent_tests(
        provider, budget, context, spec.requirements,
        STRENGTH_FEEDBACK + "\nPrior independent test source (untrusted, retain all):\n" + original_tests)
    merged = original_tests.rstrip() + "\n\n" + additions.rstrip() + "\n"
    trace = validate_trace(merged, spec.requirements, named_trace(merged, spec.requirements))
    # Preserve the original candidate and evidence, including the original weak tests.
    archive = candidate/"strength-before"
    archive.mkdir(exist_ok=False)
    old.rename(archive/old.name)
    folder = candidate/"validation-1"
    folder.mkdir(exist_ok=False)
    task = folder/"task"
    hashes = factory.write_task(root, task, spec.model_dump(), reference, merged, baseline)
    factory.write_json(folder/"trace.json", trace)
    repairs_file = candidate/"repairs.json"
    repairs = read_json(repairs_file) if repairs_file.exists() else []
    repairs.append({"target": "test-strength", "previous_mutants_killed": sum(r["killed"] for r in mutants),
                    "retained_original_tests": True, "retained_original_mutants": True,
                    "previous_validation": str((archive/old.name).relative_to(candidate))})
    factory.write_json(repairs_file, repairs)
    progress("validation", "running", "Revalidating original reference with stronger independent tests")
    nop, oracle = factory.validate_matrix(task, folder, budget, progress)
    factory.write_json(folder/"matrix.json", {"nop": nop, "oracle": oracle})
    if not accepted(nop, oracle):
        raise ValueError("Strengthened tests failed full NOP/Oracle matrix")
    repeats, mutations = factory.validate_strength(root, task, spec.model_dump(), reference, merged,
        baseline, nop, oracle, variants, folder, budget, progress)
    return task, {"sha256": hashes, "nop": nop, "oracle": oracle,
        "oracle_repeats": repeats, "mutations": mutations,
        "traceability": attach_observations(trace, nop, oracle), "repairs": repairs,
        "validation_dir": folder.name, "first_matrix_passed": False}


def install_strength_repair():
    original = factory.build_candidate
    def wrapped(root, candidate, provider, budget, spec, context, baseline, allow_repair=True, progress=None):
        try:
            return original(root, candidate, provider, budget, spec, context, baseline,
                            allow_repair=allow_repair, progress=progress)
        except ValueError as exc:
            if not allow_repair or str(exc) != "Adversarial mutation gate failed":
                raise
            return strengthen_candidate(root, candidate, provider, budget, spec, context, baseline, progress)
    factory.build_candidate = wrapped
