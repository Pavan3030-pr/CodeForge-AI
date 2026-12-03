# Frontend integration contract (proposed)

The web frontend uses same-origin JSON requests at /api/v1. No API keys are held in the browser. The server must authenticate callers as appropriate, validate all configuration independently, and enforce execution budgets.

- GET /health -> {"status":"ok"}
- POST /runs -> {"runId":"..."}. Request schema is RunConfig in frontend/src/features/pipeline/model.ts.
- GET /runs/{runId}/evidence -> Evidence schema in frontend/src/features/evidence/model.ts. Return non-2xx while unavailable, with JSON error where possible.

Evidence imports are structurally validated, not authenticated. A baseline_feature pass denotes successful detection of the missing feature, not a passing baseline feature test. The server must independently enforce all gates and protect hidden tests and reference patches from benchmark solvers. The browser export is not a substitute for the official challenge submission package. Configure same-origin proxy routing in deployment.

## Optional execution status (v0.6)
GET /runs/{runId} returns {runId,status,stages:[{name,status,detail}]}. Run states: queued, running, completed, failed, cancelled. Stage names: repository, requirements, reference, tests, validation, export. Stage states: pending, running, passed, failed, skipped. Unknown or unavailable stages are displayed as unknown; the browser never infers completion. A failed status request stops optional 4-second polling. The last receipt is retained per browser session. The backend must implement this endpoint before live monitoring works against real runs.

## Competition mode integration
The task factory uses the official pinned Click 8.5.1 revision and exactly five required families. Repository drafts remain available for source exploration only. Connection checks verify the competition config and provider configuration; history, cancellation, retry and checkpoint resume are real backend actions. Validation and Submission display reverified server reports and download actual Harbor ZIPs, while Task Inspector retrieves the verified Quality Passport. Imported JSON never enables backend package controls. Browser tests use explicitly mocked API contracts; real Harbor execution is separately verified by backend CI. Live benchmarking remains a CLI workflow; no benchmark results are invented.

The five-package Harbor workflow additionally seeds a test-only SQLite run with actual assembled Harbor artifacts and launches FastAPI plus the built frontend. Desktop/mobile browser tests fetch the real history, evidence, report and passport endpoints and compare the downloaded archive SHA-256 to the integration report. This verifies the browser/API delivery path; it does not execute a paid generation request.

All generation and retry/resume controls now require explicit budget authorization; starting a new run also checks the server contract and configured provider. Run-monitor controls serialize polling and mutations. Fixture-only provenance is surfaced throughout the workspace and passports, and the local preview origin is permitted for API calls without expanding access beyond loopback. The real browser test sends a deliberately invalid POST to verify that preview-origin requests reach API validation without initiating paid execution.

Benchmark evidence now exposes the exact generation manifest SHA-256 and file hashes for successfully reverified packages. The browser rejects mismatched manifests, fixture flags, package hashes and inconsistent outcome/reward records. Legacy imports lacking both binding fields remain visibly unbound and are not treated as verified run matches. Matching hashes across imported documents do not authenticate their origin against a hostile file author.

### Operating mode isolation (M3)

The Task factory defaults to Competition Mode on entry and reload. Switching modes resets execution authorization without changing saved competition receipts or evidence. Competition Mode retains the existing pinned source and five-family contract. Universal Mode is an offline planner for saved public repository drafts: its JSON export is an explicitly non-executable envelope (`schemaVersion: 1`, `mode: "universal"`, `execution: "planning-only"`, `config`, `difficulty`). It does not call the run API, change server mode, authorize provider spend, or produce competition packages. The strict existing run contract rejects the envelope and unexpected mode fields. Actual universal execution requires later adapter and task factory milestones; development mode is not a public universal execution adapter.

### Language adapter profiles (M4)

`GET /api/v1/adapters` returns the registered, fixed local-image profiles. This is a capability catalog, not a Docker availability or readiness probe. The Python unittest runner remains unchanged by default. TypeScript supports dependency-free `src/**/*.ts` and `tests/**/*.test.cjs` with tsc and Node tests; C++ supports root CMake projects with CTest; Java supports `src/main/java` and `src/test/java` with javac and JUnit 5. Compiled profiles use restricted Docker, a read-only source mount, offline execution, bounded resources and private writable scratch storage. Their results conservatively classify nonpassing tests as errors, not independent behavioral validation. No arbitrary image or command input, dependency installation at runtime, Maven/Gradle execution or Vitest/Jest execution is supported. Universal task generation remains disabled until M5. Competition execution and Harbor verification are unchanged.

Local setup (from backend): `docker build -t codeforge-sandbox:local sandbox`; for each language `typescript`, `cpp`, `java`, run `docker build --build-arg ADAPTER=LANGUAGE -t codeforge-LANGUAGE:local sandbox/adapters`. Run `CODEFORGE_DOCKER_TEST=1 pytest -q tests/test_adapters.py` to verify local images. CI uses the same build and tests; source fixtures are not live AI-generated tasks.
