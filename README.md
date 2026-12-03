# CodeForge AI

Repository-aware coding task factory for Innodata Challenge 01.

CodeForge generates scoped feature specifications, reference implementations, independent tests and Harbor packages for the pinned Click source revision. It retains observed NOP/Oracle, repeatability, mutation, traceability and package-integrity evidence. The React/TypeScript workbench uses the local FastAPI service and SQLite-backed run history.

## Live deployment

**[Open CodeForge AI](https://codeforge-ai-production.koreacentral.cloudapp.azure.com)** — Azure, Korea Central.

The compiled React frontend and FastAPI backend are served through an authenticated Nginx HTTPS gateway on a dedicated Ubuntu VM. Harbor 0.25.0 and Docker execute tasks on that host; SQLite and run artifacts use persistent storage. The demo requires an operator login; authorized judges can request access privately. The VM may be stopped outside demonstration windows to conserve student credits.

Deployment evidence (3 December 2026, release [`a45643a`](https://github.com/Pavan3030-pr/CodeForge-AI/commit/a45643ae6725f50e9e23b6a63f7e52494fd033c4)):

- Azure Harbor fixture: 2,434 baseline tests passed, zero failed, 25 skipped/expected failures; NOP 0.0, Oracle 1.0, three Oracle passes and three killed mutants; checkpoint recovery and evidence-tampering rejection passed.
- Authenticated HTTPS gateway: certificate, frontend, API, and request-origin checks passed.
- Live free-model connectivity: NVIDIA Nemotron 3 Ultra returned the expected JSON with reported inference cost of $0 for a single probe. This does not establish model availability for future requests or completion of genuine task generation.
- [Verified production release CI](https://github.com/Pavan3030-pr/CodeForge-AI/actions/runs/47037592114).

Genuine five-task generation, independent solver benchmarking and the final submission audit remain pending. External host security controls require separate verification. Never publish operator passwords, SSH keys or provider credentials.

## Quick start (Python 3.12, Node 22.12+, Docker)

Use Linux or macOS with Docker Desktop configured for Linux containers. Run the backend and frontend in separate terminals.

```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes --no-deps -r requirements-harbor.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
uvicorn codeforge.api:app --host 127.0.0.1 --port 8000
```

```sh
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite. Use Task factory to check the backend connection and review the pinned competition configuration. Configure authorized provider credentials in the backend environment only; never commit or paste keys into frontend code. Runs require explicit budget authorization in the UI.

## Verification and evidence

- [Competition pipeline, live evidence and security limitations](docs/COMPETITION.md)
- [Frontend API and workbench](docs/FRONTEND_API.md)
- [Backend development adapter](docs/BACKEND.md)
- [Consolidated engineering release gate and deployment-stage live evidence](docs/RELEASE_GATE.md)
- [GitHub Actions](https://github.com/Pavan3030-pr/CodeForge-AI/actions)

Backend CI enforces 100% line and branch coverage. Frontend CI checks production builds, desktop/mobile flows, accessibility and performance. The real Harbor integration validates five deterministic fixture packages and browser downloads. Engineering CI checks local concurrency, abrupt process recovery and host portability. Supply-chain CI checks pinned dependencies and emits CycloneDX SBOMs.

**Fixture packages are not competition submissions.** Genuine AI-generated tasks, live solver benchmarks, independent novelty review and the final submission audit require authorized provider execution. Local Docker runtime restrictions are defense in depth, not a guarantee against hostile code or a compromised host. macOS host tests do not establish full Docker Desktop integration.

For the production gateway boundary, see [release and deployment guidance](docs/RELEASE_GATE.md). Keep Harbor execution on a private trusted Docker-capable host.

The authenticated `/api/v1/readiness` route checks local host prerequisites without calling AI providers. See the release guide for SQLite snapshot and restore instructions.

The protected `/api/v1/metrics` endpoint and structured request/run logs support host monitoring without exposing provider secrets. See the release guide for logging boundaries.

For protected HTTPS deployment, see the [production gateway guide](deploy/README.md).

Production gateway CI emits a checksummed deployment archive for the exact revision; see [verified release and host preflight](deploy/README.md#verified-deployment-bundle-and-host-preflight). This does not provision a cloud server.

For Apple Silicon or Docker Desktop network-policy errors, use the [dedicated local Harbor verification runner](deploy/README.md#macos-local-verification-separate-from-public-deployment). It preserves the original no-network policy and existing Docker projects.
