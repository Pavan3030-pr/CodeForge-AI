# CodeForge AI

Repository-aware coding task factory for Innodata Challenge 01.

CodeForge generates scoped feature specifications, reference implementations, independent tests and Harbor packages for the pinned Click source revision. It retains observed NOP/Oracle, repeatability, mutation, traceability and package-integrity evidence. The React/TypeScript workbench uses the local FastAPI service and SQLite-backed run history.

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
