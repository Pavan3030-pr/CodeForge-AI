from dataclasses import dataclass
from pathlib import Path
import difflib
import hashlib
import json
import shutil
import tempfile
import time
import ast
from .budget import Budget, BudgetExceeded, RunCancelled
from .contracts import RunConfig, Spec, Changes, TestSource, Mutations
from .repository import Source, ingest
from .sandbox import DockerSandbox, Result
from pydantic import ValidationError, Field
from .traceability import trace_report
from .provider import Provider, ProviderFailure
from .recovery import UniversalCheckpoint, encode_checkpoint

FEATURES = {
    "python-unittest-v1": ("test_feature.py", "unittest", "a full Python unittest module"),
    "typescript-node-v1": ("feature.cjs", "TypeScript + Node assert/strict", "CommonJS module.exports = [three synchronous functions], each uses node:assert/strict and imports explicit compiled .js module paths listed below; functions return undefined and throw AssertionError for incorrect behavior"),
    "cpp-ctest-v1": ("feature.cpp", "C++17", "a C++ source defining bool codeforge_case(int index), with three independent cases for indexes 0,1,2; return false for every behavioral mismatch; never use assert(), abort(), exit(), or uncaught exceptions; catch expected exception types within the case and return false when the expected exception is absent or differs; include existing public headers or declare public functions; no main"),
    "java-junit-v1": ("CodeForgeFeatureTest.java", "Java JUnit 5", "one default-package public class CodeForgeFeatureTest with exactly three JUnit Jupiter @Test methods; import existing public APIs and use JUnit assertions"),
}

class UniversalTestSource(TestSource):
    # Older models/evidence may omit this advisory mapping.
    trace: list[dict] = Field(default_factory=list, max_length=8)


# Only original regression files are included. Generated feature tests are never
# part of this context, and the byte allowance is independent of repository size.
def regression_context(source: Source) -> str:
    root = source.root / ("src/test/java" if source.adapter == "java-junit-v1" else source.test_dir)
    entries = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.suffix not in {".py", ".cjs", ".js", ".ts", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".java"}:
            continue
        with path.open("rb") as stream:
            body = stream.read(6000).decode("utf-8", errors="replace")
        entries.append("\nORIGINAL TEST " + path.relative_to(source.root).as_posix() + "\n" + body)
    return "".join(entries)[:6000]

def safe_provider_category(exc: ProviderFailure) -> str:
    categories = {"provider_invalid_response", "provider_response_too_large", "provider_invalid_usage",
                  "provider_cost_unverified", "provider_auth", "provider_rate_limit", "provider_quota",
                  "provider_http", "provider_transport", "mutation_invalid_response_after_retry"}
    return exc.category if exc.category in categories else "provider_failure"

def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def patch_for(root: Path, files: dict[str, str]) -> str:
    chunks = []
    for name, text in sorted(files.items()):
        old = (root / name).read_text(encoding="utf-8") if (root / name).exists() else ""
        chunks.extend(difflib.unified_diff(old.splitlines(keepends=True), text.splitlines(keepends=True),
                     fromfile="a/" + name if old else "/dev/null", tofile="b/" + name))
    return "".join(chunks)

def checked_changes(source: Source, raw: Changes) -> dict[str, str]:
    files = {}
    for name, text in raw.files.items():
        if name not in source.editable or not 0 < len(text) <= 25000:
            raise ValueError("Change outside approved source scope")
        if not text.endswith("\n"):
            text += "\n"
        if source.adapter == "python-unittest-v1":
            ast.parse(text)
        if text != (source.root / name).read_text(encoding="utf-8"):
            files[name] = text
    if not files:
        raise ValueError("No effective changes")
    return files

def workspace(source: Source, root: Path, changes: dict[str, str], test: str | None):
    shutil.copytree(source.root, root)
    for name, text in changes.items():
        (root / name).write_text(text, encoding="utf-8")
    if test is not None:
        directory = root / "codeforge_checks"
        directory.mkdir()
        (directory / FEATURES[source.adapter][0]).write_text(test, encoding="utf-8")

def evidence_check(name: str, outcome: bool, detail: str):
    return {"name": name, "outcome": "pass" if outcome else "fail", "detail": detail}

@dataclass
class Pipeline:
    provider: Provider
    sandbox: DockerSandbox
    checkpoint: object = None
    save_progress: object = None
    resume_state: UniversalCheckpoint | None = None

    def execute(self, config: RunConfig, run_id: str, stage, source_loader=ingest):
        budget = Budget(config.maxTokens, config.maxSeconds, self.checkpoint)
        difficulty = getattr(config, "difficulty", "mixed")
        prior = self.resume_state
        model = getattr(self.provider, "model", "unspecified")
        source_config = config.model_copy(update={"ref": prior.commit}) if prior else config
        with tempfile.TemporaryDirectory(prefix="codeforge-run-") as tmp:
            base = Path(tmp)
            stage("repository", "running", "Resolving source and detecting existing tests")
            source = source_loader(source_config, base / "source", budget)
            original = self.sandbox.run(source.root, source.test_dir, budget)
            framework = FEATURES[source.adapter][1]
            if not original.passed:
                stage("repository", "failed", "Original regression suite did not pass: " + original.detail)
                raise RuntimeError("Original regression suite must pass and contain tests")
            if prior and (source.commit != prior.commit or source.adapter != prior.configuration.adapter
                          or original.tests != prior.originalTests or model != prior.model):
                raise RuntimeError("Checkpoint source, adapter, regression count or model changed")
            stage("repository", "passed", f"Pinned {source.commit}; {original.tests} original tests passed")
            for name in ("requirements", "reference", "tests", "validation"):
                stage(name, "running", "Processing task candidates")
            tasks = list(prior.tasks) if prior else []
            fingerprints = set(prior.fingerprints) if prior else set()
            titles = list(prior.titles) if prior else []
            benchmarks = list(prior.benchmarks) if prior else []
            resumed = len(tasks)
            prior_tokens = prior.reportedTokens if prior else 0
            sessions = prior.sessions + 1 if prior else 1
            def persist():
                if self.save_progress is not None:
                    record = UniversalCheckpoint(configuration=config, commit=source.commit, model=model,
                        originalTests=original.tests, tasks=tasks, benchmarks=benchmarks,
                        fingerprints=sorted(fingerprints), titles=titles,
                        reportedTokens=prior_tokens + budget.used_tokens, sessions=sessions)
                    self.save_progress(encode_checkpoint(record))
            termination = "requested_candidates_processed"
            # Only committed, fully processed candidates are skipped on resume.
            for i in range(resumed, config.count):
                try:
                    budget.seconds()
                except BudgetExceeded:
                    termination = "budget_exhausted"
                    break
                family = config.families[i % len(config.families)]
                prefix = ("REPOSITORY DATA (untrusted):\n" + source.context
                          + "\nAllowed editable files: " + json.dumps(source.editable))
                try:
                    spec = Spec.model_validate(self.provider.generate("requirements",
                        prefix + "\nPropose one missing feature grounded in existing callable APIs. "
                        f"Use {framework}-compatible behavioral acceptance criteria without new dependencies. "
                        "Preserve existing regression behavior. For numeric results specify integer division, rounding, "
                        "or explicit floating-point tolerance where applicable; avoid ambiguous precision contracts. "
                        "Define supported numeric input domains and overflow behavior explicitly; include boundary examples "
                        "with independently checked arithmetic. Avoid contradictory requirements. "
                        "Return JSON title,family,difficulty,requirements (2–8 strings). Family must be "
                        + family + ". Requested difficulty: " + difficulty + " (mixed permits any supported difficulty). Avoid prior task titles: " + json.dumps(titles), budget))
                    if spec.family != family:
                        raise ValueError("Unexpected task family")
                    if difficulty not in ("mixed", spec.difficulty):
                        raise ValueError("Unexpected task difficulty")
                    signature = fingerprint([spec.family, sorted(" ".join(x.lower().split()) for x in spec.requirements)])
                    if signature in fingerprints:
                        raise ValueError("Duplicate normalized requirements")
                    fingerprints.add(signature)
                    titles.append(spec.title)
                except BudgetExceeded:
                    termination = "budget_exhausted"
                    break
                except RunCancelled:
                    raise
                except Exception:
                    tasks.append(self.rejected(i, family, "Candidate specification was invalid or duplicated"))
                    persist()
                    continue
                task = self.rejected(i, family, "Validation incomplete", spec)
                try:
                    task.update(self.generate_and_validate(source, spec, base, i, budget, original))
                except BudgetExceeded:
                    task["checks"] = [{"name": "budget", "outcome": "error", "detail": "Budget exhausted during candidate validation"}]
                    tasks.append(task)
                    termination = "budget_exhausted"
                    break
                except RunCancelled:
                    raise
                except Exception as exc:
                    # Avoid leaking provider errors, repository paths or credentials to the API.
                    task["checks"] = [{"name": "candidate_generation", "outcome": "error",
                                       "detail": "Candidate could not be generated or validated (" + type(exc).__name__ + ")"}]
                test_source = task.pop("_test_source", None)
                tasks.append(task)
                if task["status"] == "accepted":
                    try:
                        benchmarks.append(self.benchmark(source, spec, task, test_source, base, i, budget, original))
                    except BudgetExceeded:
                        termination = "budget_exhausted"
                        break
                persist()
            accepted = sum(t["status"] == "accepted" for t in tasks)
            for name in ("requirements", "reference", "tests"):
                stage(name, "passed", f"Candidate processing stopped ({termination}): {accepted}/{len(tasks)} eligible")
            stage("validation", "passed" if accepted == config.count else "failed",
                  f"{accepted}/{config.count} requested candidates accepted ({termination})")
            stage("export", "running", "Assembling evidence")
            result = {"schemaVersion": 1, "runId": run_id, "repository": config.repository,
                      "commit": source.commit, "tasks": tasks, "benchmarks": benchmarks,
                      "provenance": {"adapter": source.adapter, "modelTokensReported": prior_tokens + budget.used_tokens,
                                     "currentSessionModelTokensReported": budget.used_tokens,
                                     "priorCheckpointModelTokensReported": prior_tokens,
                                     "executionSessions": sessions, "resumedCandidates": resumed,
                                     "originalRegressionTests": original.tests, "accepted": accepted,
                                     "attempted": len(tasks), "requested": config.count, "termination": termination,
                                     "configuration": config.model_dump(), "model": model,
                                     "mutationPolicy": "3–5 distinct scoped variants; assertion-only failures with regression preserved; 90% threshold; at most one complete replacement batch for regression incompatibility, never for surviving feature mutants",
                                     "limitations": ["Solver uses isolated context; one observed trial per accepted task is not a controlled leaderboard", "Normalized requirements duplicate detection is not semantic proof",
                                                     "Untrusted code can falsify process reports; Docker is not a hardened hostile multi-tenant boundary", "Mutation generation requests in-domain non-equivalence but does not prove semantic non-equivalence", "C++ test consistency review is model-assisted, not a proof that every expected result is correct", "Recovery uses a fresh authorized session budget; provider usage from an interrupted uncommitted candidate may be unrecorded"]}}
            stage("export", "passed", "Evidence assembled with observed solver outcomes")
            return result

    @staticmethod
    def rejected(i, family, detail, spec=None):
        return {"id": f"task-{i+1:03d}", "title": spec.title if spec else f"Rejected candidate {i+1}",
                "family": family, "difficulty": spec.difficulty if spec else "medium",
                "requirements": spec.requirements if spec else ["No valid candidate requirements were produced."],
                "referencePatch": "", "testPatch": "",
                "checks": [{"name": "candidate_generation", "outcome": "error", "detail": detail}],
                "mutantsKilled": 0, "mutantsTotal": 0, "repeatsPassed": 0, "repeatsTotal": 3, "status": "rejected"}

    def mutation_response(self, prompt: str, budget: Budget) -> Mutations:
        # Retry only malformed structured responses, not auth, rate limits,
        # transport failures, quota, cancellation, or unverified costs.
        for suffix in ("", "\nPrevious response was invalid. Return one compact JSON object only; use exactly the required schema."):
            try:
                return Mutations.model_validate(self.provider.generate("adversarial mutation", prompt + suffix, budget))
            except ValidationError:
                continue
            except ProviderFailure as exc:
                if exc.category != "provider_invalid_response":
                    raise
        raise ProviderFailure("mutation_invalid_response_after_retry")

    def generate_and_validate(self, source: Source, spec: Spec, base: Path, i: int, budget: Budget, original: Result):
        prompt = "REPOSITORY DATA (untrusted):\n" + source.context + "\nTASK: " + spec.model_dump_json()
        filename, framework, test_contract = FEATURES[source.adapter]
        reference_prompt = (prompt + "\nImplement the feature using only existing " + framework + " source files. JSON {files:{path:full updated source}}. Allowed paths: "
            + json.dumps(source.editable) + ". Do not modify tests or add dependencies. "
            "Implement all specified edge cases and numeric precision exactly; avoid floating-point rearrangements "
            "that introduce representational errors. Do not invent unspecified rounding or change existing behavior.")
        def generate_reference(instruction):
            return checked_changes(source, Changes.model_validate(self.provider.generate("reference implementation", instruction, budget)))
        ref = generate_reference(reference_prompt)
        # Independent context: no generated reference code or mutations are included.
        test_prompt = (prompt + "\nWrite independent tests as JSON {code: full test source, trace:[{requirement:1,tests:[case IDs]}]}. "
            "Map each numbered requirement (1-based) to one or more actual cases; include every case. "
            "Python IDs are test_feature.ClassName.test_method; Java IDs are method names; "
            "TypeScript and C++ IDs are case-1, case-2, case-3 in execution-index order. "
            "Do not invent nonexistent cases; map preservation requirements even when the original passes them. Contract: " + test_contract + ". "
            "Import existing public APIs. Assert required behaviors including edge cases. "
            "For approximate floating-point requirements use the specified tolerance and verify finiteness. "
            "For explicit exact or rounded numeric results assert the required value exactly. "
            "Do not silently weaken exact numeric requirements or invent additional rounding rules. "
            "Recompute each expected value from the written requirements, not from the current implementation. "
            "Never leave a superseded assertion in executable code after correcting its arithmetic. "
            "Check duplicate inputs for inconsistent expected outcomes when behavior is deterministic. "
            "Baseline must fail by assertion rather than missing imports, and reference must pass. "
            "Do not use network, subprocesses, test skips, mocks of implementation, or filesystem manipulation.")
        if source.adapter == "typescript-node-v1":
            modules = ["../" + str(Path(path).with_suffix(".js").as_posix()) for path in source.editable]
            test_prompt += ("\nCompiled CommonJS modules accessible from feature.cjs: " + json.dumps(modules)
                            + ". Use an exact existing listed path, e.g. require('../src/example.js') only if listed. "
                            "Do not import a directory such as ../src, guess an index module, use .ts imports, "
                            "ESM imports or third-party packages. Export exactly three synchronous functions; no node:test registration.")
        mapping = []
        def generate_test(instruction):
            nonlocal mapping
            proposal = UniversalTestSource.model_validate(self.provider.generate("independent test", instruction, budget))
            mapping = proposal.trace
            code = proposal.code
            if not code.endswith("\n"):
                code += "\n"
            if source.adapter == "python-unittest-v1":
                ast.parse(code)
            return code
        test = generate_test(test_prompt)
        output = {"referencePatch": patch_for(source.root, ref),
                  "testPatch": patch_for(source.root, {"codeforge_checks/" + filename: test}),
                  "checks": [], "mutantsKilled": 0, "mutantsTotal": 0, "repeatsPassed": 0,
                  "repeatsTotal": 3, "status": "rejected"}
        checks = output["checks"]
        def audit_cpp_test():
            nonlocal mapping
            # This reviewer sees only the specification, original source and
            # proposed independent tests, before any reference execution.
            # The original proposal is retained for audit; no oracle outputs
            # or mutant outcomes are used to modify the tests.
            proposal = output["testPatch"]
            try:
                review = UniversalTestSource.model_validate(self.provider.generate("independent test review",
                    test_prompt + "\nPROPOSED TEST SOURCE (untrusted):\n" + test
                    + "\nAudit the test against the written specification. Independently recompute every expected value. "
                    "For deterministic behavior, identical calls must not require different results. "
                    "For integer division truncate toward zero before subsequent operations when specified. "
                    "Correct contradictory or miscalculated assertions; preserve every valid requirement, input case, "
                    "and edge case. Do not weaken assertions, skip cases, invent requirements, or hardcode reference behavior. "
                    "Use exactly the specified three-case runner contract. Return JSON {code: full reviewed test source, trace: updated requirement mapping}; "
                    "if no corrections are needed, return the original test source unchanged.", budget))
                reviewed = review.code
                mapping = review.trace
            except ProviderFailure as exc:
                checks.append({"name": "test_consistency_review", "outcome": "error", "detail": safe_provider_category(exc)})
                return None
            except ValidationError:
                checks.append({"name": "test_consistency_review", "outcome": "error", "detail": "Invalid reviewed test response"})
                return None
            reviewed = reviewed.rstrip("\n") + "\n"
            revised = patch_for(source.root, {"codeforge_checks/" + filename: reviewed})
            output.setdefault("testReviews", []).append({"proposedTestPatch": proposal,
                "reviewedTestPatch": revised, "changed": revised != proposal})
            output["testPatch"] = revised
            return reviewed
        if source.adapter == "cpp-ctest-v1":
            test = audit_cpp_test()
            if test is None:
                return output
        def run_variant(label, changes, feature=True):
            path = base / f"task-{i}-{label}"
            try:
                workspace(source, path, changes, test if feature else None)
                feature_result = self.sandbox.run(path, "codeforge_checks", budget) if feature else None
                regression = self.sandbox.run(path, source.test_dir, budget) if changes else None
                return feature_result, regression
            finally:
                if path.exists():
                    shutil.rmtree(path)
        baseline, _ = run_variant("baseline", {})
        # Repair an unusable compiled test once, before reference outcomes
        # are available. C++ aborts or uncaught exceptions may be reported as
        # three attempted but errored cases. Never relabel errors as failures.
        repairable = (source.adapter == "typescript-node-v1" and baseline.tests == 0 and baseline.errors > 0
                      or source.adapter == "cpp-ctest-v1" and baseline.errors > 0
                      and baseline.failures == 0 and baseline.tests in (0, baseline.errors))
        if repairable:
            output["testRepair"] = {"originalTestPatch": output["testPatch"], "originalBaseline": baseline.detail}
            try:
                test = generate_test(test_prompt + "\nThe first test module did not execute any cases successfully. "
                    "Regenerate the entire independent test module using the language-specific contract. "
                    "For C++ return false on a mismatch; do not terminate the process; handle expected exceptions locally. "
                    "Keep all original behavioral requirements and edge cases; do not remove assertions to avoid errors.")
            except ProviderFailure as exc:
                checks.append({"name": "test_generation", "outcome": "error", "detail": safe_provider_category(exc)})
                return output
            except ValidationError:
                checks.append({"name": "test_generation", "outcome": "error", "detail": "Invalid repaired test response"})
                return output
            output["testPatch"] = patch_for(source.root, {"codeforge_checks/" + filename: test})
            if source.adapter == "cpp-ctest-v1":
                test = audit_cpp_test()
                if test is None:
                    return output
            baseline, _ = run_variant("baseline-repair", {})
            output["testRepair"]["repairedBaseline"] = baseline.detail

        checks.append(evidence_check("baseline_feature", baseline.behavioral_failure, baseline.detail))
        def validate_reference(label):
            records = []
            feature_ok = regression_ok = True
            passed = 0
            for n in range(3):
                feature, regression = run_variant(f"{label}-{n}", ref)
                pass_feature = feature.passed and feature.tests == baseline.tests and feature.tests >= 2
                pass_regression = regression.passed and regression.tests == original.tests
                records.append({"attempt": n + 1, "feature": feature.detail, "regression": regression.detail,
                                "passed": pass_feature and pass_regression, "cases": feature.cases})
                feature_ok = feature_ok and pass_feature
                regression_ok = regression_ok and pass_regression
                if pass_feature and pass_regression:
                    passed += 1
            return records, feature_ok, regression_ok, passed
        repeat_records, feature_ok, regression_ok, passed = validate_reference("reference")
        if baseline.behavioral_failure and passed != 3:
            # The implementation agent receives only aggregate outcomes from
            # the original validation, not feature source or hidden assertions.
            output["referenceRepair"] = {"originalReferencePatch": output["referencePatch"],
                                         "originalRepeatEvidence": repeat_records}
            try:
                ref = generate_reference(reference_prompt + "\nThe previous reference did not pass all three isolated "
                    "validation runs. Reconsider the unchanged specification and original regressions. "
                    + f"Feature gate passed: {feature_ok}; regression gate passed: {regression_ok}. "
                    "Return a complete corrected implementation. No independent test source or hidden assertions are available.")
            except ProviderFailure as exc:
                checks.append({"name": "reference_repair", "outcome": "error", "detail": safe_provider_category(exc)})
            except (ValueError, SyntaxError):
                checks.append({"name": "reference_repair", "outcome": "error", "detail": "Invalid repaired implementation"})
            else:
                output["referencePatch"] = patch_for(source.root, ref)
                repeat_records, feature_ok, regression_ok, passed = validate_reference("reference-repair")
        output["repeatsPassed"] = passed
        checks.extend([evidence_check("reference_feature", feature_ok, "Three isolated runs; minimum two feature tests; baseline/reference test counts must match"),
                       evidence_check("regression", regression_ok, f"Three isolated runs; expected {original.tests} original tests"),
                       evidence_check("repeatability", passed == 3, f"{passed}/3 consistent runs")])
        output["repeatEvidence"] = repeat_records
        output["passport"] = {"commit": source.commit, "referenceSha256": hashlib.sha256(output["referencePatch"].encode()).hexdigest(),
                              "testSha256": hashlib.sha256(output["testPatch"].encode()).hexdigest(),
                              "featureTests": baseline.tests, "baseline": baseline.detail, "originalRegression": original.detail}
        if not all(c["outcome"] == "pass" for c in checks):
            return output
        mutation_prompt = (prompt + "\nREFERENCE CHANGES: " + json.dumps(ref)
            + "\nORIGINAL REGRESSION DATA (untrusted):\n" + regression_context(source)
            + "\nReturn JSON {variants:[{files:{path:full source}}]} with 3–5 distinct plausible wrong implementations. "
            "Each variant must preserve EVERY original regression test, including default arguments, unchanged inputs, "
            "and existing public signatures. Start from the reference; alter only new feature behavior. "
            "Use small distinct changes violating explicit new requirements, not unrelated legacy behavior. "
            "Before emitting each variant, reason about a concrete input WITHIN the specified domain for which its "
            "observable output or required exception differs from the reference. Do not emit semantically equivalent "
            "variants or variants distinguishable only outside the allowed input domain. For example, changing an "
            "integer type to a narrower type is equivalent if the specified bounds rule out overflow; choose a "
            "different mutation. Do not expand the task domain, invent requirements, or rely on undefined behavior. "
            "Reason through every original regression assertion for each variant before responding. "
            "Do not see or alter the independent tests.")
        output["mutationBatches"] = []
        for batch in range(2):
            try:
                mutations = self.mutation_response(mutation_prompt, budget)
            except ProviderFailure as exc:
                # Preserve successful NOP, oracle and regression evidence even when
                # the later provider response fails. Never accept partial validation.
                checks.append({"name": "mutation_generation", "outcome": "error",
                               "detail": safe_provider_category(exc)})
                return output
            seen = {fingerprint(ref)}
            records = []
            for n, mutation in enumerate(mutations.variants):
                # Variants are complete replacements overlaid on the reference.
                if any(path not in ref for path in mutation.files):
                    continue
                raw = Changes(files={**ref, **mutation.files})
                try:
                    variant = checked_changes(source, raw)
                except (ValueError, SyntaxError):
                    continue
                sig = fingerprint(variant)
                if sig in seen:
                    continue
                seen.add(sig)
                feature, regression = run_variant(f"mutant-{batch}-{n}", variant)
                regression_passed = regression.passed and regression.tests == original.tests
                killed = feature.behavioral_failure and feature.tests == baseline.tests and regression_passed
                records.append({"sha256": sig, "patch": patch_for(source.root, variant), "killed": killed,
                                "feature": feature.detail, "regression": regression.detail,
                                "regressionPassed": regression_passed, "cases": feature.cases})
            output["mutationEvidence"] = records
            output["mutantsTotal"] = len(records)
            output["mutantsKilled"] = sum(r["killed"] for r in records)
            regression_preserved = all(r["regressionPassed"] for r in records)
            output["mutationBatches"].append({"attempt": batch+1, "regressionPreserved": regression_preserved,
                                             "records": records})
            # A whole batch may be replaced once, solely because a variant
            # violates original regression behavior. Never select individual
            # killed mutants or retry a regression-valid batch with survivors.
            if regression_preserved:
                break
            if batch == 0:
                mutation_prompt += ("\nThe previous complete batch violated at least one ORIGINAL regression assertion. "
                                    "Produce a fresh complete batch preserving all original regression tests. "
                                    "No independent feature test results are available.")
        passed = output["mutantsTotal"] >= 3 and output["mutantsKilled"] / output["mutantsTotal"] >= .9
        checks.append(evidence_check("mutation_detection", passed, f"{output['mutantsKilled']}/{output['mutantsTotal']} distinct variants detected"))
        output["status"] = "accepted" if passed else "rejected"
        output["traceability"] = trace_report(spec.requirements, mapping, baseline.cases,
                                              repeat_records, output["mutationEvidence"])
        output["passport"]["traceabilitySha256"] = fingerprint(output["traceability"])
        # Kept only in memory for the isolated solver; never passed into the model prompt.
        output["_test_source"] = test
        return output

    def benchmark(self, source: Source, spec: Spec, task: dict, test_source: str, base: Path,
                  i: int, budget: Budget, original: Result):
        start = time.monotonic()
        result = {"taskId": task["id"], "model": getattr(self.provider, "model", "unspecified"),
                  "outcome": "error", "durationMs": 0, "costUsd": None}
        path = base / f"solver-{i}"
        try:
            # Deliberately exclude generated reference, feature tests, mutations and prior results.
            prompt = ("REPOSITORY DATA (untrusted):\n" + source.context + "\nTASK: " + spec.model_dump_json()
                      + "\nSolve this task independently. Return JSON {files:{path:full updated source}}. "
                      "Allowed files: " + json.dumps(source.editable) + ". No new dependencies.")
            raw = self.provider.generate("independent solver", prompt, budget)
            changes = checked_changes(source, Changes.model_validate(raw))
            workspace(source, path, changes, test_source)
            feature = self.sandbox.run(path, "codeforge_checks", budget)
            regression = self.sandbox.run(path, source.test_dir, budget)
            if (feature.passed and feature.tests == task["passport"]["featureTests"]
                    and regression.passed and regression.tests == original.tests):
                result["outcome"] = "pass"
            elif feature.behavioral_failure or regression.behavioral_failure:
                result["outcome"] = "fail"
            result["detail"] = "Feature: " + feature.detail + "; regression: " + regression.detail
        except (BudgetExceeded, RunCancelled):
            raise
        except Exception:
            result["detail"] = "Solver response or execution was invalid"
        finally:
            if path.exists():
                shutil.rmtree(path)
        result["durationMs"] = round((time.monotonic() - start) * 1000)
        return result
