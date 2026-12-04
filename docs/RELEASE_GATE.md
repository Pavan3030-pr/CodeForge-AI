# Consolidated engineering release gate

The consolidated GitHub Actions workflow runs the existing backend, source-grounded factory, frontend, reliability, five-package integration, candidate-draft and dependency audit workflows plus configuration regression tests, on one revision. The final job fails if any dependency fails, skips or is cancelled. Its JSON artifact identifies the commit and actual job conclusions; it does not claim a competition score or submission approval.

Run **Consolidated engineering release gate** manually before a release, or on changes to its orchestration file. Ordinary component CI remains active. The gate never dispatches the live model workflow or passes provider credentials to reusable jobs. Candidate preflight within the reusable job is presence-only and does not determine its engineering verdict.

## Deployment-stage provider execution

CodeForge's current backend is intentionally local/single-user, requires Docker access and only trusts loopback hosts. Do not expose it directly on the public internet or mount a Docker socket into an untrusted web service. A public multi-user service would need a separate authenticated gateway, isolation and resource controls; this release does not claim those capabilities.

You may run the genuine live evidence sequence on the trusted backend execution host instead of storing keys in GitHub Actions. Install the locked Harbor dependencies and configure the approved free-only OpenRouter endpoint and explicit :free model IDs in the server's secret manager. Do not send them to the frontend. Choose a generator and distinct reviewer, and two distinct solver identities; the solver JSON contains id, endpoint, model and key_env (not key values). The commands below assume a fresh working directory and explicit operator authorization for model requests.

From backend, after exporting CODEFORGE_AI_ENDPOINT, CODEFORGE_AI_MODEL and CODEFORGE_AI_KEY for the generator:
```sh
python -m codeforge.competition generate --source live-work/click --out live-work/generation --tokens 500000 --seconds 7200
```

Switch those three environment variables to the independently authorized reviewer configuration. Run:
```sh
python -m codeforge.competition audit --source live-work/click --run live-work/generation --out live-work/review --tokens 100000 --seconds 1800
```

Configure CODEFORGE_SOLVER_MODELS and the two solver key environment variables on the backend host. Run:
```sh
python -m codeforge.competition benchmark --source live-work/click --run live-work/generation --out live-work/benchmark --tokens 30000 --seconds 300 --repetitions 3
```

Only after all three commands succeed, verify and export:
```sh
python - <<'PY'
from pathlib import Path
from codeforge.competition.live_release import export_live_evidence
import json
root = Path("live-work")
result = export_live_evidence(root/"generation", root/"review", root/"benchmark", root/"verified-five-tasks.zip")
(root/"verification-report.json").write_text(json.dumps(result, indent=2))
PY
```

Review the archive and actual evidence before submission. The generation, review and solver caps are separate; 30 solver attempts are planned. Use an account without purchased credits, payment method, auto-recharge or BYOK; runtime enforces an explicit free model, a zero routing price ceiling and no fallback. Free-tier quotas may interrupt execution. No live result can be inferred from the credential-free engineering gate.

To continue a benchmark interrupted at a clean checkpoint, repeat its exact command with --resume and the original output directory. A partially written attempt is not automatically repeated, to avoid potentially duplicate provider charges. See COMPETITION.md for recovery limits.

## Optional operator access boundary
For a trusted single-operator backend, set CODEFORGE_OPERATOR_TOKEN to a randomly generated URL-safe secret of 32–256 characters. Every backend route then requires an Authorization: Bearer header, including health and docs. Keep the API loopback-only. A trusted authenticated reverse proxy can inject this header server-side after authenticating the operator; direct browser calls do not currently have an authentication UI. Never embed the token in a Vite build or expose the unauthenticated proxy. This is not a multi-user authentication system and does not make direct public deployment safe. Leave unset for the existing loopback development workbench. API responses disable caching.

## Production request boundary (Milestone 9)
Set CODEFORGE_PUBLIC_ORIGIN to the exact HTTPS browser origin (no path, query, or trailing slash). This requires a valid operator token and replaces development origins. The gateway must authenticate the operator, overwrite incoming Authorization with the backend token, preserve the browser Origin, rewrite Host to localhost, and keep the API bound to loopback. POST bodies are independently checked for a single Content-Length, no transfer encoding, a maximum of 16 KiB actual bytes, matching declared length, and a 10-second read deadline. The gateway must also enforce framing, body and connection timeouts. This is a single-operator security boundary, not public multi-tenant isolation. No host is provisioned by this change.

## Host readiness and database recovery
Authenticated GET /api/v1/readiness returns 200 only when the run database is readable, artifact storage has at least 1 GiB free and accepts a temporary write, Git and the Docker daemon are available, the provider configuration is locally valid, and (competition mode) Harbor 0.25.0 is installed and available on PATH. Docker is probed with a bounded timeout. No provider connectivity check or paid execution is made. The existing health route remains a liveness probe. Readiness does not guarantee space for a full run or isolation from hostile tasks.

From backend, snapshot committed SQLite data using its backup API (including WAL data) into a new path: `python scripts/backup_database.py data/runs.sqlite3 backups/runs-2026-12-02.sqlite3`. Create a private backup directory first. Snapshot integrity is checked before exclusive publication; no existing file is overwritten. Restore into a NEW database path with the same command using the backup as source, then point CODEFORGE_DB at that path. For a consistent full application backup, stop the worker, copy the matching competition-runs tree separately, keep its permissions, and verify restored packages before using them. Do not copy provider secrets into backup files. Off-host encryption, retention and a host-level restore drill remain deployment operations.

## Production telemetry
The authenticated GET `/api/v1/metrics` endpoint returns fixed-cardinality process-local request counts, status classes, mutually exclusive latency buckets, in-flight requests, unhandled failures and worker lifecycle event counters. Counters reset on restart; they are not durable billing or audit records. Requests receive generated X-Request-ID values; structured JSON events in the Uvicorn error logger record the route template, status and duration, never headers, request bodies, raw URLs, provider secrets or exception messages. Unhandled pre-response exceptions return a generic 500 with the correlation ID; streaming exceptions after response start cannot be replaced. Run event counts are transitions, not distinct runs or persisted states. Disable ordinary Uvicorn access logs (`--no-access-log`) in production to avoid logging raw URLs. Configure external retention, alerting and log collection on the deployment host.

## Authenticated HTTPS gateway
The [gateway deployment template](../deploy/README.md) provides a same-origin nginx frontend, separate browser authentication, private API token injection, POST origin enforcement and resource limits. Production gateway CI exercises TLS and authentication against the actual FastAPI service using disposable credentials. No host or live provider is configured by this template.

The consolidated gate now includes the production HTTPS gateway and launcher contract, including the production frontend build. The systemd deployment template and persistent state layout are documented in deploy/README.md. The gate still uses disposable credentials only and does not claim a deployed production host.

## Phase 2 — ₹0 inference policy
All real model requests now require the exact HTTPS endpoint https://openrouter.ai/api/v1/chat/completions and a named :free model; generic paid routes and automatic model routers are rejected. A zero prompt/completion/request price ceiling and disabled provider fallback are sent on every request. A provider-reported usage.cost of exactly zero is required to accept a response; unknown or nonzero cost, 401/403, 402 and 429 latch the adapter closed. Generation stops on these failures and retains its checkpoint. No blind retries, no payment escalation. The model account must have no purchased credits, attached payment method, auto-recharge or BYOK; these external settings cannot be verified by local readiness. GitHub live-evidence workflow is configuration regression only and cannot access provider keys or execute inference. Use the backend host for actual generation, review and benchmarks, preserving genuine evidence and verified checkpoints.

Candidate models (catalog checked 2026-12-02, not authenticated): qwen/qwen3-coder:free for generation, openai/gpt-oss-120b:free for independent review, particle-ai/particle-1:free and meta-llama/llama-3.3-70b-instruct:free for distinct solvers. Confirm availability and actual quota immediately before deployment. OpenRouter lists 50 free requests/day for the free account, shared across models; do not assume the complete generation, independent review and 30-attempt benchmark fit one quota window. Split stages across legitimate quota windows; do not create multiple accounts to bypass limits. See https://openrouter.ai/pricing and https://openrouter.ai/collections/free-models. No authenticated requests or actual charges have been made for this implementation.

### Phase 3 deployment handoff
The gateway CI now includes release-bundle and preflight regression tests plus a manifest-verified archive artifact containing only committed deployment sources and the compiled frontend. Use the archive from the exact successful commit. A dedicated Linux execution host, real TLS hostname/certificate, operator authentication, persistent storage and free-provider account remain required for actual deployment. No server has been provisioned and no provider request is made by these checks.

### Phase 4 — Resumable generation and final package checks

The live CLI now supports `generate --resume-from <previous> --out <new>`, with same-model and zero-cost ledger checks, verified accepted-task recovery, and a separately recomputed five-package gate. See COMPETITION.md. This is engineering verification, not evidence that five genuine tasks have been generated. No credentials are required or used in CI.

### Phase 4 follow-up — durable live CLI usage journal

Live CLI generation now persists request intent and provider-reported usage at individual inference boundaries. A new output's journal is atomically replaced and fsynced; ambiguous in-flight requests block automatic resume, and a clean journal can supply usage newer than the last candidate checkpoint. Final live export rejects a mismatched versioned journal. This does not authenticate provider data or eliminate the need to check provider account activity. Existing unjournaled runs retain their legacy limitations. API generation, reviewer and solver usage are not covered by this new CLI journal.

### Phase 5 — competition inference boundaries

Production API generation/resume, independent release review and individual solver attempts now share the durable provider journal. Solver ledgers exclude prior calls made through the same provider object. Unresolved usage and quota/auth/cost failures stop a live benchmark instead of continuing its schedule. The final live evidence gate and benchmark checkpoint reader reconcile versioned journals with committed reports. No external model requests are made by the regression tests. The optional policy experiment and development adapter remain outside this protection.

### Defense-in-depth API privacy

Production uses a single HTTPS origin and a private, single-operator API. All production POST requests must contain the configured origin even when reaching the private API directly; duplicate Origin or Authorization headers are rejected. There is intentionally no cross-origin CORS grant: the frontend uses a same-origin gateway. OpenAPI and interactive API documentation are disabled in production. Validation failures return a generic schema error rather than reflecting submitted values or arbitrary field names; provider setup errors are also generic. Security headers apply to success and error responses, including same-origin resource protection and disabled camera/microphone/location permissions. These changes do not provide multi-tenant identity, encryption at rest, or protection against a compromised Docker host; deploy on a dedicated trusted VM with private state, encrypted storage and backups, TLS, restricted network ingress and rotated credentials.

## Universal task replay (private operator)

From a trusted checkout, with the pinned adapter images and locked backend environment installed, use `cd backend && .venv/bin/python scripts/replay_universal.py /private/evidence.json task-001 --out /private/replay.json`. Run as the isolated execution service user while generation is idle. Input is a saved version-1 Universal evidence record (for a smoke envelope, extract its evidence member privately). The command refetches the exact source commit, checks the passport hashes and canonical scoped patches, and runs the original suite, baseline, three fresh reference runs and all three to five saved mutations. It never calls an AI provider or modifies a production database. It writes a new private report; exit 2 means rejection or failure. Fixture source identities assigned by the live smoke runner are synthetic and cannot be fetched as actual task sources; use the deterministic real-container replay test for those. This is a private host CLI, not an internet-facing execution endpoint. A matching report proves the observed replay only, not semantic novelty or authenticity of imported evidence.

## Consolidated workbench closeout

Private dataset selection filters only gate-eligible tasks by family/difficulty and retains only associated benchmark rows. The separate dataset envelope is not a competition artifact and explicitly denies submission approval and provenance authentication. Client gates now reject fewer than three mutants, failed additional checks and duplicate check names. The inspector displays supplied structured reference execution records as historical evidence, not a replay. Settings exposes bounded, credential-free host readiness including failed checks returned with HTTP 503; it never calls inference. Existing same-origin authentication and Harbor package validation remain unchanged. The consolidated CI workflow must pass on the final revision before deployment. Live competition approval remains separate.

Frontend closeout retains the 110 KiB compressed JavaScript and 20 KiB CSS budgets. Static table headings and manifest rows share semantic renderers; readiness reuses the existing bounded transport. This avoids duplicate presentation code without raising performance thresholds.

Static SVG assets retain the original 110 KiB JS and 20 KiB CSS limits plus a separate 4 KiB icon sprite limit. Gateway integration resolves fragment-free asset URLs, verifies authenticated bytes and SVG symbol inventory, and checks each distinct asset once. Dataset filters expose explicit accessible names for both desktop and mobile.

## Private dataset curation and replay closeout

The production archive includes the operator-only replay and dataset curation commands. Compiled adapter integration tests replay actual generated fixture evidence from TypeScript, C++, and Java, in addition to the Python replay test. Replay remains a private, credential-free command, not a public execution endpoint.

Run `cd backend && .venv/bin/python scripts/curate_dataset.py /private/run-a.json /private/run-b.json --out /private/dataset.json` to create a private content-addressed dataset. Supply full version-1 run evidence, not a filtered dataset or smoke wrapper. Optional `--family` and `--difficulty` restrict selection. Identical source/revision/adapter/family/normalized-requirement identities with identical patches and difficulty collapse to one record with source lineage. Conflicting versions are quarantined rather than chosen automatically. The report records source SHA-256, exclusions, dataset digest and fixture/non-fixture/unknown claims; no claim is authenticated. This command performs no inference, patch execution, benchmark merging or submission approval. Use original evidence for execution and review.

## Evidence integrity and staged release verification

Replay now rejects incomplete or internally inconsistent accepted task records before loading source: all original quality gates, three recorded successful reference executions, and the complete killed, regression-preserving mutation inventory are required. A report binds the selected task digest and, for CLI invocations, the input file digest. These are integrity identifiers, not signatures. Curation preserves exact requirement text; case/whitespace normalization groups potential conflicts but does not establish semantic equivalence. Different exact requirements within a normalized group are quarantined, even if a requested difficulty filter would otherwise conceal a conflicting version. Replay and curated dataset reports are published exclusively only after writing and flushing a complete private temporary file. Release staging independently checks the extracted manifest, every file checksum, inventory, file type and writable mode before returning success. This check applies before venv installation; it is not host attestation.

## M7 Universal traceability

The independent test response can include a numbered requirement-to-case mapping without an extra provider call. Feature runners report actual individual outcomes (Python unittest IDs, Java method names, compiled C++ and TypeScript case indices). The host checks case inventory and counts, then associates baseline, reference repeats and mutation observations only when every declared requirement and observed test is mapped. The passport binds the trace payload by SHA-256. Baseline passing preservation requirements are reported honestly. Old runner images or omitted/malformed mappings yield unavailable/incomplete trace rather than inferred evidence; existing aggregate acceptance gates are unchanged. This is an advisory model-declared association, not semantic proof, authenticated test output or new acceptance certification. Rebuild all four adapter images from the final release checkout before enabling new trace collection. The inspector exposes the association and original aggregate evidence; full case outcomes are retained in private run evidence.

M7 replay additionally checks the trace passport digest, reconstructs mapped
requirement summaries from the saved case records, and compares every freshly
executed case outcome with its recorded outcome. A legacy or unavailable trace
does not claim per-case replay verification. The deployment archive includes
the exact sandbox runner sources needed to build the four adapter images.

## M8 — controlled Universal benchmark matrix

The private operator CLI `backend/scripts/benchmark_universal.py` requires explicit `--live` authorization, an accepted run evidence file, one to five selected task IDs, and two to five distinct explicitly named free models configured through the existing `CODEFORGE_SOLVER_MODELS` environment contract. Every task must pass fresh runtime replay before any model is called. All solvers receive the same pinned original source and task instruction, identical per-attempt token and time limits, and fresh isolated test execution. Model order rotates between repetitions; three repetitions are the default. The private, exclusive output directory retains per-attempt usage journals and durable partial matrix reports. Provider rejection or unresolved usage stops the remaining matrix. Fixture results are never certified comparable live results. A complete non-fixture matrix without execution errors and with explicit zero charges is a descriptive controlled comparison, not a statistical or official contest ranking. Run only while the production worker is stopped and idle; this CLI does not modify the production database. A separate future live run with credentials is required. No new public execution endpoint is exposed.

Universal benchmark reports now import through the existing Benchmark Studio. Load the original generation evidence first, then the private matrix report. The browser checks the run, repository, revision, adapter, task specifications, recorded patch passport identifiers and prompt/budget consistency. Imported identifiers are compared, not cryptographically authenticated against a trusted server. Fixture and incomplete matrices remain descriptive only. Existing Harbor report imports are unchanged.

## M11 operations acceptance

Gateway CI now tests bounded private health history, degradation/recovery transitions, stale recent runs, resource thresholds, unsafe history rejection and actual age-encrypted paired restore drills. The production archive includes the monitor, timer and restore verifier. Operational readiness on Azure remains unverified until activation, timer execution, backup recovery and alert delivery have been checked on the host. No provider calls are required.

## M12 — security acceptance hardening

The packaged host preflight supports a separate root-only, credential-free runtime security audit of secret-file ownership/modes, effective systemd restrictions and local listener exposure. Regression tests cover wildcard/IPv6 API binds, conventional Docker TCP ports, malformed probe output, unsafe file metadata and unprivileged execution. This audit is intentionally separate from the ordinary service-account preflight. Azure execution, network security controls, encryption, actual TLS, independent security review and live evidence remain separate acceptance gates. See deploy/README.md for the command and scope.
