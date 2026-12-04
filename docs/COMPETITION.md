# Innodata Track 1 — competition factory

The standalone competition CLI is distinct from the original generic development API. It locks the source to pallets/click 8.5.1, commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1, BSD-3-Clause, and Harbor 0.25.0. The native pytest suite runs in the same Dockerfile used for task environments. Baseline platform skips are recorded and must remain unchanged. Existing passing tests are recorded as pass_to_pass; new feature test IDs are recorded as fail_to_pass.

## Run

Python 3.12+, Docker Desktop running, Git. From backend:
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes --no-deps -r requirements-harbor.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
python -m codeforge.competition baseline --source ../work/click --out ../work/baseline
```
Configure the authorized model endpoint, model and key in the process environment (see BACKEND.md). Then:
```sh
python -m codeforge.competition generate --source ../work/click --out ../work/run-001
```
Output directories must be new for generation. Each family has up to three candidate attempts. A failed candidate is retained with its logs; only validated tasks are copied into tasks/. No manual smoke fixture is eligible for submission. The factory requires actual Harbor NOP reward zero, Oracle reward one, passing existing regression tests, and two additional Oracle repetitions (three total). This is an initial competition path; semantic novelty verification, UI integration, independent security review and actual five-task live execution remain release blockers. The manifest distinguishes matrix-and-mutation readiness from submission readiness; it never asserts full eligibility automatically.

Do not expose the local backend publicly or use it to run arbitrary hostile source. Harbor retains containers per organizer commands; review and remove test containers after completion. The image base tag and system package resolution are not yet content-addressed.

## Baseline environment correction
The initial CI run exposed 24 pager assertions caused by a missing `less` system dependency in the container. Install `less` in the shared environment; do not modify Click or exclude its tests. Baseline logs and the observed inventory are retained even if the gate fails. Platform skips and expected failures are tracked as non-passing outcomes, never counted as successful tests.

## Adversarial validation
Each candidate must pass three Oracle trials and have three distinct plausible incorrect implementation patches detected by the feature suite while preserving existing regressions. Failed candidates and mutation observations are retained. Retries use previous rejection summaries; lexical overlap is a screening heuristic, not semantic novelty proof. Live provider quality and actual five-task production remain unverified.

## Advanced generation (milestone 1)
AST inventories and bounded line-numbered source/test/doc retrieval ground prompts. An independent reviewer receives a separate official upstream snapshot and earlier accepted requirements, and must return a supported novelty verdict with valid source citations. This is model-assisted screening, not exhaustive novelty proof. Each requirement and each generated test must have a trace mapping. Feature test runtime exceptions are not accepted as baseline assertion failures. One targeted matrix repair is permitted per candidate, without exposing generated tests to the reference developer or the solution to the test writer. Three Oracle trials and three distinct regression-preserving wrong implementations must be verified by Harbor. The CI smoke fixture deliberately starts with an incorrect reference and exercises the same repair/validation functions; its outputs are not competition tasks. Live generation, human novelty assessment and hostile-code security remain outstanding.

## Milestone 2 — evaluation
Configure `CODEFORGE_SOLVER_MODELS` as a JSON array with fields id, endpoint (full HTTPS chat completions endpoint), model and key_env (name of the environment variable holding the authorized API key). Do not put key values in the JSON or repository.
```sh
python -m codeforge.competition benchmark --source ../work/click --run ../work/run-001 --out ../work/eval-001 --tokens 50000 --seconds 1200 --repetitions 3
python -m codeforge.competition compare --run ../work/run-001 --out ../work/comparison-001
```
Each solver receives the public instruction and original repository excerpts only. Its patch is validated and applied by Harbor's oracle harness in a copy of the task package, preserving original verification tests. This evaluates a stateless patch-generation model, not a native interactive Harbor agent. All model/task/repetition combinations have the same configured per-attempt budget. Failed solutions and infrastructure errors are separate; missing monetary usage remains null. Difficulty is an empirical pass-rate label, only assigned with at least six valid attempts across two models and no errors. It is not a standardized difficulty estimate. The comparison command audits the first candidate matrix versus final gated acceptance on the same attempted candidates; this is not an independent equal-budget comparison. The real CI fixture uses deterministic providers and is not evidence of live model performance.

### Controlled policy experiment
```sh
python -m codeforge.competition experiment --source ../work/click --run ../work/run-001 --out ../work/policy-001 --tokens 100000 --seconds 1800
```
This separate experiment compares single-attempt generation with bounded repair on the same previously accepted public specs and model, equal per-candidate resource caps, alternating policy order, and identical actual Harbor final gates. It records acceptance, rejection, errors, consumed tokens and elapsed time. Selection bias and the small sample are explicitly disclosed. It does not claim the full discovery pipeline has been independently compared. Live execution needs credentials. USD usage is recorded only when the provider explicitly reports USD cost, not inferred from token counts.

## Milestone 3 — local API
By default `uvicorn codeforge.api:app --host 127.0.0.1 --port 8000` now uses the Click/Harbor factory, not the old generic engine. Install Harbor 0.25.0 in that environment. Set `CODEFORGE_MODE=development` only to use the generic adapter. The frontend competition-specific controls are a later milestone; use the following API contract in the interim.

- GET /api/v1/competition/config: exact pinned source, count and task families.
- POST /api/v1/runs: same RunConfig schema; repository must be Click, ref pinned SHA or 8.5.1, count 5, all five designated families. Configure authorized AI credentials first.
- GET /api/v1/runs: latest 50 persisted runs.
- GET /api/v1/runs/{id}: status, config, recent stage events, cancellation state.
- POST /api/v1/runs/{id}/cancel with {}: queued runs cancel immediately; active runs request cooperative cancellation at safe boundaries. An active Docker/Harbor invocation may finish first. Do not interpret the request as immediate container termination.
- POST /api/v1/runs/{id}/retry with {}: failed or cancelled run starts over using saved config under new ID, preserving original evidence. Restart marks interrupted runs failed/cancelled; no mid-container resume.
- GET /api/v1/runs/{id}/evidence: frontend-compatible evidence from verified stored artifacts (terminal runs only).
- GET /api/v1/runs/{id}/report: per-task integrity and validation gate status.
- GET /api/v1/runs/{id}/tasks/{taskId}/passport: provenance, actual rewards, traceability and mutation records.
- GET /api/v1/runs/{id}/packages/{taskId}: individual verified Harbor ZIP.
- GET /api/v1/runs/{id}/packages: five-package ZIP only after all five distinct packages pass recorded artifact checks. This is not final organizer submission approval.
Run storage is adjacent to CODEFORGE_DB in competition-runs/. Never delete it while a job is active. Only one local worker process is supported. Current API is intentionally local/single-user; do not expose publicly. Benchmark execution remains a separate CLI command. Package hashes and trial logs are rechecked on reads, but local writable artifacts are not cryptographically authenticated against a hostile host or malicious generated code. Clone, baseline and upstream preparation use the remaining run budget to cap their subprocess calls. Active subprocesses may still require cleanup after timeout; full immediate cancellation and strict end-to-end resource accounting need additional hardening. Stage events identify individual NOP, Oracle, repeat and mutation phases.

## Integrity hardening
The host recomputes rewards from exact pytest inventories and cross-checks Harbor result, reward file, verifier JSON and stdout; unique trial IDs and SHA-256 evidence digests are recorded. Export requires exact task structure, accepted instructions and metadata, original trusted runner scripts and the verified native baseline inventory. Archive files are rehashed as they are written with stable paths, timestamps and script permissions. Existing artifacts without these newer digests require a fresh validation run; they are not automatically trusted. Static source and test restrictions reduce accidental or obvious unsafe code, but are not a sandbox or protection against a determined malicious model or writable host. Live AI evaluation is still required.

## Execution lifecycle and checkpoint recovery
Active host subprocesses are checked for cancellation every 250 ms; POSIX process groups receive TERM then KILL if needed. Baseline cleanup targets its unique random container name; Harbor cleanup targets the exact trial Compose project, without global prune. Provider HTTP calls remain bounded by request timeout and acknowledge cancellation after response. Docker daemon failures can still prevent cleanup and require operator intervention. The API POST /api/v1/runs/{id}/resume with {} creates a new run from verified task checkpoints. It repeats baseline verification and requires the same upstream review commit; if either changes, use retry for a fresh run. Reused artifacts are reverified, missing task families regenerated, and parent usage disclosed separately. No mid-container state is resumed. Coverage reports are now generated in Backend CI; measured coverage is not assumed to be 95%.

The benchmark refuses duplicate configured model identities, counts invalid patches as unsuccessful solutions without inventing a reward, and does not assign observed difficulty until the planned trial sample is complete and distinct. Fixture trials cannot produce a live difficulty label. Competition CI measures coverage across both focused tests and real Harbor smoke execution.

## Coverage quality gate
Backend CI requires 100% executable-line coverage of the codeforge package, including the optional development adapter. Competition CI separately requires 100% executable-line coverage of the competition package after its focused unit/API tests and actual Harbor integration fixture. Coverage is measured with coverage.py, with no new production-code exclusions. External AI responses and fault conditions use deterministic test doubles; the Docker/Harbor fixture exercises actual containers. Line coverage is not branch coverage or proof of correct behavior for every possible input. Live AI task generation and independent novelty/quality review remain separate release gates.

## Independent release screening and benchmark uncertainty
After generating and verifying all five packages, set the standard provider environment variables to a separately authorized reviewer model (distinct from the generator). Run:
```sh
python -m codeforge.competition audit --source ../work/click --run ../work/run-001 --out ../work/review-001 --tokens 100000 --seconds 1800
```
This revalidates every package, fetches the current official upstream snapshot, screens each public specification against the other four and upstream excerpts, and persists a hash-bound review report after each task. It never passes generated tests or reference patches to the reviewer. A non-novel or uncertain review prevents an independent screening pass; even five novel verdicts do not imply human approval. A model name distinct from the generator is a configuration check, not proof of independent training or model provenance. Benchmark scheduling rotates model order to reduce ordering effects and reports descriptive Wilson 95% intervals alongside observed rates; repeated trials can be correlated and these intervals are not a guarantee of generalization. Budget exhaustion and cancellation during patch validation are not classified as incorrect model solutions. Package verification now rejects any unapproved task.toml settings, including extra environment variables, MCP servers or resource overrides.

### Optional live evidence workflow
The **Live competition evidence** workflow is manually dispatched on main, requires an explicit paid-execution confirmation, and never runs on push. Set GitHub repository Actions variables CODEFORGE_AI_ENDPOINT, CODEFORGE_AI_MODEL, CODEFORGE_REVIEW_ENDPOINT, CODEFORGE_REVIEW_MODEL, and CODEFORGE_SOLVER_MODELS (two entries with key_env CODEFORGE_SOLVER_KEY_A and CODEFORGE_SOLVER_KEY_B). Store CODEFORGE_AI_KEY, CODEFORGE_REVIEW_KEY, CODEFORGE_SOLVER_KEY_A and CODEFORGE_SOLVER_KEY_B as Actions secrets. Do not commit keys. This workflow may incur provider charges. Configured token caps apply to generation, review, and each of the 30 benchmark attempts separately; the provider may exceed a requested cap, which is recorded and causes the affected attempt to stop. The workflow has a five-hour job timeout; a timeout or unsuccessful gate is not a successful submission. It preserves evidence on unsuccessful steps where possible. Review the actual artifacts before submission. The separate controlled repair experiment remains a CLI command requiring its own explicit budget.

## Bounded host execution and linked live evidence
Host subprocesses now stream both pipes in bounded chunks and fail closed when their combined raw output exceeds 16 MiB. Cancellation and timeout checks remain active even after a child closes its pipes. Cleanup waits without draining unbounded output; truncated execution logs retain the bounded prefix and a stopped marker. This is a host memory guard, not an exhaustive sandbox or disk quota.
The manually authorized workflow now checks that the independent review and full benchmark refer to the same generation manifest hash and five accepted packages. It requires complete distinct model/task/repetition records, checks each record against its persisted result, rejects fixture and infrastructure-error attempts, verifies observed solver trial evidence and patch provenance, and recomputes summary and difficulty metrics. Invalid solver patches are recorded as failed attempts without fabricated Harbor rewards. Only then does the workflow export the archive. This is a local integrity check, not a signed attestation or human approval. The controlled experiment is still a separate opt-in command.

On interrupted execution the runner also cleans the original process group when its leader has already exited, so a descendant holding inherited output pipes cannot outlive the timeout. Normal successful executions are not force-killed. POSIX process-group cleanup does not contain a deliberately detached process or replace Docker-level isolation.

## Full five-package integration and branch measurements
The five-package CI workflow executes five distinct deterministic fixtures in parallel, with seven real Harbor trials each, then assembles and independently verifies all five packages and 35 distinct trial IDs. It checks byte-identical ZIP reproduction and every exported file hash. These test-only packages are explicitly not a hackathon submission and do not establish live generation quality or novelty. Export reports reject cross-package reuse of trial identities. ZIP report entries now use fixed metadata just like package entries. Backend CI now enforces separate 100% line and combined branch coverage gates.

Package hashing now streams bounded ordinary files, rejects symbolic links and special files, and limits total bytes and directory entries before export verification. This protects against oversized artifacts; it does not establish integrity against an attacker who controls the entire host filesystem. Fixture-only provenance is explicitly carried into the verification report.

## Milestone 5 host execution isolation
Each CodeForge-launched Harbor trial now writes a fixed host-owned Compose overlay and passes it via Harbor 0.25.0's --extra-docker-compose option. The main service uses network_mode none, no added privileges, all capabilities dropped, no-new-privileges, a 256 PID limit, and bounded Docker log rotation. CPU/memory constraints still come from trusted task.toml. The overlay is retained beside the trial logs. This strengthens local CodeForge execution, but ordinary exported Harbor tasks run by an external organizer use their own runtime policy, not this local overlay. Docker isolation and static AST guardrails are not a guarantee against all hostile code or a compromised host. The pinned source, build dependencies and test fixture remain unchanged; the base image tag and OS packages are not digest-pinned.

The full backend suite now enforces 100% combined executable-line and branch coverage as a separate mandatory CI gate, in addition to the original line-coverage gate. The measured baseline on c9a573f was 2,262 lines and 718 branch destinations, all covered. Coverage does not imply exhaustive input coverage or security against hostile code.

## Milestone 5 engineering verification and dependency policy
Python 3.12 test and Harbor runtime dependency sets are resolved as exact versions in backend/requirements-test.lock and backend/requirements-harbor.lock; npm uses the generated lockfile and npm ci. Regenerate intentionally via Resolve reproducible dependency inputs, review differences, then rerun all gates. CI installs the locked Python dependencies and checks pip consistency. The current lockfiles include distribution SHA-256 hashes and build-tool versions; Debian apt packages are not snapshot locked. The two Python base images use the observed multi-architecture registry digest sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016. CI actions are pinned to resolved full commit IDs and checkout does not persist credentials. Supply Chain and SBOM audits locked dependencies and produces CycloneDX artifacts.
The real Harbor runtime verification inspects Docker HostConfig, effective capability and no-new-privileges flags, verifies absent provider-secret sentinel and Docker socket, checks the exact image contains neither solution nor tests, then cancels an active test-only trial and checks its scoped containers, networks and volumes are removed. This verifies the tested execution path, not isolation against a compromised host. Shared verifier execution does not constitute cryptographic hidden-test secrecy against malicious code. The separate Linux/macOS workflow measures 240 local in-process API reads, queue admission under concurrency, abrupt child-process recovery, and bounded allocation during an output flood. It does not establish public internet capacity or Docker Desktop compatibility on macOS. MacOS Docker execution requires a separately configured Apple Silicon machine with Docker Desktop; hosted runners test the portable host contracts and frontend build only.

On macOS a redundant process-group signal can return EPERM for a zombie-only group. The cleanup fallback checks the exact process-group ID against the local process table; it suppresses the error only when no live group members remain, and otherwise fails visibly. Regression tests cover both cases.

The subsequent resolver run added SHA-256 distribution hashes and exact setuptools/wheel versions to both Python lockfiles. CI now requires hashes, installs only locked distributions, builds the editable local project without network-dependent build isolation, and runs pip check. The release dependency installation commands for Python 3.12 are `python -m pip install --require-hashes --no-deps -r requirements-harbor.lock`, then `python -m pip install --no-deps --no-build-isolation -e .`, then `python -m pip check`. Use `npm ci` in frontend. Debian system packages remain resolved at image build time rather than through a frozen apt snapshot.

## Benchmark clean-checkpoint recovery
The benchmark CLI accepts --resume with the same source, generation run, output directory, ordered model identities, repetition count and per-attempt budgets. It revalidates source packages, checks the manifest binding, summary and the exact committed attempt prefix against saved result records, and uses a nonblocking POSIX directory lock to prevent overlapping writers. Completed attempts, including errors, are retained; no selection or rerolling occurs. An uncommitted attempt directory causes recovery to fail closed because a provider request may already have incurred charges. Inspect that directory and explicitly authorize a new run if necessary. This does not resume a model call or container mid-execution, and the final live export still independently revalidates Harbor evidence. Recovery assumes a trusted local filesystem; it is not hostile-host attestation.

Novelty review now reserves bounded retrieval space for each requirement before global ranking and retains the ranges actually screened. This reduces dominant-query bias without proving exhaustive semantic novelty. Final live export rejects draft/fixture generation even when other reports match, includes the SHA-256 and byte count of the exported ZIP, and refuses to overwrite an existing archive. A failed disk write can still leave a partial file; verify the reported digest and remove partial exports manually.

## Milestone 7: advanced intelligence
Generation records the last observed candidate phase (requirements, novelty, validation, accepted); legacy records remain unclassified. A shared conservative paraphrase normalization screen augments the existing word-overlap gate during generation and artifact verification; it is not embedding-based semantic proof. Diversity analytics displays all pairwise signals, Quality reports recommends actions from reported gate failures, and the benchmark studio computes observed difficulty only for complete, bound, non-fixture attempt matrices with six valid attempts and two models. Wilson intervals remain descriptive; the browser does not authenticate imported JSON. No additional AI request is needed for these views. The existing fixed-cap policy comparison CLI remains the route for a genuine paid repair-policy experiment.

The strategy comparison report now binds the exact source manifest and task inventory and distinguishes fixture-derived specifications. Quality reports accepts the matching policy-comparison.json, recomputes paired outcomes, token/time totals, and treats missing or failed infrastructure attempts as inconclusive. Similarity analysis is bounded to the first 50 imported tasks (all five in a competition run). The UI does not perform live provider calls.

Milestone 7 refinement: similarity profiles now distinguish high overlap, normalized matches, shared requirements and numeric/qualifier differences. Constraint differences are review signals and do not independently block generation. Candidate attempts retain explicit stage, outcome category, elapsed time and reported token delta. Observed difficulty requires balanced, explicit, distinct repetition identities and independent model identities; the UI additionally shows model pass-rate spread. Legacy reports without explicit repetitions remain unrated. This remains a bounded heuristic, not a semantic equivalence proof.

## Milestone 8: evidence analytics and explainability
The verified passport now exposes an interactive requirement-to-test map, per-feature-test adversarial mutation matrix, and expandable package hashes. Missing or inconsistent trial inventories suppress the matrix instead of inferring results. The verification report shows explicit pending release checks and usage grouped by provider role, while the benchmark studio reports tokens and complete recorded cost per successful attempt with descriptive uncertainty. Quality reports adds a consolidated evidence dashboard. These views use existing verified server artifacts or clearly labeled imported records; they do not call a provider, authenticate imported JSON, or establish final submission approval.

Milestone 8 final audit rejects incomplete/duplicate traceability mappings, suppresses mutation matrices when invalid or skipped feature observations are present, and resets the benchmark view when a generation manifest changes. Browser assertions cover reported token efficiency and missing cost data in addition to real API mutation evidence.

## Live generation: interruption-safe CLI

From the trusted backend host, configure the original explicit free model and key privately. Start a generation in a new output directory, for example:

```sh
python -m codeforge.competition generate --source work/live/click --out work/live/generation-01 --tokens 500000 --seconds 7200
```

The CLI prints stage progress and a final independently rechecked package count. Exit 0 requires all five packages to pass the evidence report; exit 2 indicates incomplete or invalid evidence. If free quota or a run budget interrupts generation, retain the directory. After the legitimate quota reset, with the same model and a new output path:

```sh
python -m codeforge.competition generate --source work/live/click --out work/live/generation-02 --resume-from work/live/generation-01 --tokens 500000 --seconds 7200
```

Resume revalidates the accepted package checkpoints and native baseline inventory, requires the same upstream novelty snapshot, and skips already accepted families. The prior directory is retained unchanged. Interrupted or rejected candidates are regenerated, not resumed mid-container. Fixture/draft checkpoints, differing model identity, overlapping output paths and unknown/nonzero reported cost are rejected. The inherited provider usage ledger is preserved in every new manifest; tokens_reported is the current window only. No automatic quota retries, account switching, paid fallback or guarantee of completing within a free quota window. If upstream HEAD changes, the previous accepted tasks require renewed novelty review rather than silently reusing stale evidence. The independent final reviewer, actual solver benchmark and human submission audit remain separate gates.

### Durable CLI inference accounting

New live CLI generations write provider-usage.json before each model request and durably replace it with observed usage before returning the model result. The journal contains only model identity, pending state and reported usage metadata; no prompt, response content or credential. On resume, the prior manifest's usage must be an exact prefix of the journal. A clean journal can recover reported usage even if the process stopped before the next candidate checkpoint. A pending request, inconsistent journal or missing versioned journal prevents automatic recovery; reconcile the request against the provider's own activity records before starting a new run. Authentication, rate-limit and quota HTTP rejections may close an intent without a usage row; unknown outcomes remain unresolved. An older checkpoint without a journal can still resume using its recorded manifest but cannot prove that no usage was lost. This is local durability, not independently authenticated provider evidence, and an interrupted request cannot be guaranteed to have zero cost. Final live export requires a versioned journal to match the committed manifest. These guarantees cover live CLI generation, not every API, review or solver request.

### Phase 5 — inference accounting across execution paths

Real ChatProvider API runs now use the same durable generation journal and validate inherited usage before resume. Independent release review uses a separate journal and records its usage ledger in the review report. Each real solver attempt gets an isolated journal; the benchmark stops on unresolved requests, quota/auth failures or unverified cost, retaining the partial schedule. Resuming a benchmark and exporting live evidence recheck committed per-attempt usage and review usage. Legacy reports without journals retain their limitations. This is a local integrity check, not independent provider attestation. The separate optional repair-policy experiment and generic development adapter are not covered by these competition execution-path guarantees.

### Live candidate formatting and retry feedback

Generation prompts now specify the exact task schema and distinguish a new observable behavior from an existing public API. Unambiguous difficulty aliases (low/easy, high/hard) and capitalization/whitespace are normalized before strict validation; the original and canonical values are retained in the attempt metadata. Unknown labels and all other invalid schema fields remain rejected. Rejected candidate titles, phases and reasons inform the next bounded attempt. CLI progress includes the rejected phase/category without printing raw model output. The novelty, mutation, native regression and Harbor gates remain unchanged.

### Live execution incident diagnostics

Set the three CODEFORGE_AI variables on the trusted backend host, never in frontend variables or tracked files. The example model is illustrative; availability can change. Inspect a generation with `python -m codeforge.competition status --run live-work/generation-03`. This is read-only and makes no provider calls. A pending request may be active, interrupted or missing verifiable accounting: preserve the directory, check the actual process and provider activity, and do not manually clear the pending flag. Older journals lack request metadata; the failure cannot be reconstructed from that alone. New journals include request role, UTC start and known failure category (no prompt or key). Locally rejected budget/cancellation before dispatch does not create unresolved accounting. Unknown network outcomes remain fail-closed. CLI exits cleanly on checkpoint/configuration errors; no automatic paid fallback or quota bypass is used.


## M13 — quota-aware live diagnostic and execution feedback

The real competition generation path checks the account's free-model remaining
request count through the fixed OpenRouter metadata endpoint before repository
preparation. An exhausted or unverifiable allowance blocks the worker without
an inference call; the run timeline records the reason. This is a point-in-time
check, not a reservation. Per-minute, provider-specific and concurrent external
usage restrictions can still reject later requests. Two invalid model responses
in the same live run stop additional candidate generation; prior evidence and
accepted packages are retained. No automatic quota retry, paid fallback, or
relaxed validation is introduced.

From the private backend host, while production generation is idle, use
`python -m codeforge.competition generate --source /private/new/click --out /private/new/evidence --one-task`
to test only the first required family with the existing full validation gates
and normal attempt limit. A verified result is a single genuine package, not a
completed five-task competition run. The manifest remains explicitly incomplete.
The same-model checkpoint may be reused by the existing CLI resume workflow only
if all original source, novelty and usage verification conditions still pass.
Never run this private CLI concurrently with the production worker.
The browser now polls run status immediately and every two seconds until a
terminal state or a status-request error. Polling does not simulate progress or
shorten external inference or native test execution.
