"""Bounded mutation-strength repair for the staged Gemini factory.

Preserves rejected trials and all original mutant patches; never changes the
reference or acceptance thresholds. The test writer receives only the public
specification, its own earlier tests and general coverage guidance.
"""
import json
import re
import shutil

from codeforge.competition import factory
from codeforge.competition.artifacts import read_json, load_manifest, verify_baseline, verify_task, safe_child
from codeforge.competition.recovery import restore_verified, copy_evidence
from codeforge.competition.usage_journal import JournaledProvider, recover_usage, VERSION
from codeforge.competition.quality import near_duplicate
from codeforge.contracts import Spec
from codeforge.provider import ProviderFailure
from codeforge.budget import BudgetExceeded, RunCancelled
from codeforge.competition.harbor import accepted
from codeforge.competition.policy import TEST_IMPORTS
from codeforge.competition.indexed_edits import named_trace
from codeforge.competition.quality import mutation_gate
from codeforge.competition.traceability import validate_trace, attach_observations
from gemini_matrix import normalize_tests

STRENGTH_FEEDBACK = (
    "The existing independent tests did not establish every specified behavior. "
    "Generate additional black-box tests, one per requirement, using distinct "
    "names test_r1_strength_description, test_r2_strength_description, etc. "
    "Check exact observable results, expected error messages with the actual "
    "required values (not a generic alternative word), error types, every "
    "listed allowed value, rejected near-misses, and meaningful boundary cases "
    "only when explicitly required by the specification. Prefer a single ordinary string input per "
    "requirement, and use the same public API activation conventions as the previous tests. "
    "Do not exercise unspecified dot normalization, case folding, directories, filesystem state, "
    "or other behaviors not in the specification. Do not add requirements, inspect "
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
    feedback = (STRENGTH_FEEDBACK + "\nApproved imports only: " + ", ".join(sorted(TEST_IMPORTS))
                + ". No unlisted imports, filesystem manipulation, or temporary files. "
                "Do not reuse any prior test function name."
                + "\nPrior independent test source (untrusted, retain all):\n" + original_tests)
    for attempt in range(2):
        try:
            additions, addition_trace = factory.independent_tests(
                provider, budget, context, spec.requirements, feedback)
            additions, _, normalization = normalize_tests(candidate, additions, addition_trace, spec.requirements, f"strength-{attempt+1}")
            merged = original_tests.rstrip() + "\n\n" + additions.rstrip() + "\n"
            trace = validate_trace(merged, spec.requirements, named_trace(merged, spec.requirements))
            break
        except (ValueError, SyntaxError, KeyError, TypeError) as exc:
            if attempt:
                raise
            # Do not weaken policy or strip offending imports. Ask the same
            # independent writer for a fresh, compliant test proposal.
            progress("tests", "running", "Strength proposal rejected by static validation; one regeneration")
            feedback += ("\nPrevious proposal violated static test validation: "
                         + type(exc).__name__ + ": " + str(exc)[:200]
                         + ". Generate a fresh compliant proposal using only the approved imports.")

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
    if normalization:
        repairs.append(normalization)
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


def recover_strength_checkpoints(parent, root, out, provider, budget, progress, max_tasks=5):
    """Revalidate prior rejected candidates without overwriting prior evidence.

    Only candidates that failed the actual mutation gate after a passing
    NOP/Oracle matrix qualify. Inherited model usage and accepted tasks are
    retained. New tests are generated by the model, not manually authored.
    """
    manifest = load_manifest(parent)
    if manifest.get("fixture_only") or manifest.get("draft_only") or manifest["model"] != provider.model:
        raise ValueError("Prior run is not same-model live evidence")
    inherited = recover_usage(parent, manifest)
    if not isinstance(inherited, list):
        raise ValueError("Prior usage ledger unavailable")
    prior_baseline = verify_baseline(parent)
    root = factory.prepare_clone(root, budget)
    out.mkdir(exist_ok=False)
    baseline = factory.run_baseline(root, out, budget)
    if prior_baseline != (set(baseline["passed"]), set(baseline["skipped"])):
        raise ValueError("Prior baseline inventory differs from fresh run")
    upstream = factory.upstream_snapshot(out/"upstream", budget)
    if upstream != manifest["upstream_commit"]:
        raise ValueError("Upstream changed; prior novelty review must be renewed")
    (out/"tasks").mkdir()
    records, recovery = restore_verified(parent, out, baseline, upstream, budget.seconds)
    journal = JournaledProvider(provider, out, inherited)
    attempts = []
    def persist():
        factory.write_json(out/"manifest.json", {
            "repository": factory.REPOSITORY, "base_commit": factory.COMMIT,
            "upstream_commit": upstream, "model": provider.model,
            "recovery": recovery, "tokens_reported": budget.used_tokens,
            "usage_journal_version": VERSION, "provider_usage": inherited + journal.usage,
            "accepted": records, "attempts": attempts,
            "matrix_and_mutation_ready": len(records) == 5, "submission_ready": False,
            "remaining_release_checks": ["Gemini billing reconciliation", "independent novelty review", "official submission audit"]})
    persist()
    indexed = factory.index(root)
    for a in manifest["attempts"]:
        if len(records) >= max_tasks:
            break
        if a.get("reason") != "ValueError: Adversarial mutation gate failed":
            continue
        family = a.get("family")
        if family not in factory.FAMILIES or any(r["family"] == family for r in records):
            continue
        relative = a.get("candidate", "")
        if not re.fullmatch(r"candidates/\d+-\d+", relative):
            raise ValueError("Invalid prior candidate path")
        old = safe_child(parent, relative)
        spec = Spec.model_validate(read_json(safe_child(old, "spec.json")))
        novelty = read_json(safe_child(old, "novelty-review.json"))
        if (spec.family != family or novelty.get("verdict") != "novel"
            or novelty.get("upstream_commit") != upstream or not novelty.get("citations")
            or any(near_duplicate(spec.requirements, r["requirements"]) for r in records)):
            continue
        candidate = out/relative
        copy_evidence(old, candidate, budget.seconds)
        file = factory.FAMILIES[family]
        excerpts = factory.retrieve(indexed, spec.title+" "+" ".join(spec.requirements), file)
        context = "Untrusted baseline source and existing tests:\n"+factory.render(excerpts)+"\nSpecification: "+spec.model_dump_json()
        entry = {"family": family, "attempt": a["attempt"], "candidate": relative,
                 "title": spec.title, "phase": "validation", "status": "rejected"}
        target = None
        try:
            progress("validation", "running", "Recovering previously rejected strength candidate: "+spec.title)
            task, evidence = strengthen_candidate(root, candidate, journal, budget, spec, context, baseline, progress)
            number = next(i for i in range(1,6) if not (out/"tasks"/f"click-task-{i:03d}").exists())
            target = out/"tasks"/f"click-task-{number:03d}"
            shutil.copytree(task, target)
            record = {"task": target.name, "family": family, "title": spec.title,
                "requirements": spec.requirements, "difficulty": spec.difficulty,
                "novelty_review": novelty, "candidate": relative, **evidence}
            verify_task(out, record)
            records.append(record)
            entry.update(status="accepted", phase="accepted", category="accepted")
            progress("validation", "passed", f"{len(records)}/5 tasks accepted after strength recovery")
        except (ProviderFailure, BudgetExceeded, RunCancelled) as exc:
            category = exc.category if isinstance(exc, ProviderFailure) else type(exc).__name__
            entry.update(reason=category, category=category)
            attempts.append(entry)
            persist()
            raise
        except (ValueError, RuntimeError, KeyError, TypeError, OSError) as exc:
            if target is not None and target.exists():
                target.rename(candidate/"rejected-export")
            entry.update(reason=type(exc).__name__+": "+str(exc)[:300], category="candidate_rejected")
        attempts.append(entry)
        persist()
        if entry["status"] == "rejected":
            progress("validation", "failed", entry.get("reason", "Candidate rejected"))
    return inherited + journal.usage
