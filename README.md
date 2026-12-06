# CodeForge AI

**Repository-aware coding task factory for Innodata AI Hackathon — Challenge 01.**

TechGaint · Ch. PavanSai · CMR Technical Campus

CodeForge AI produces feature-development tasks from a pinned open-source repository and validates task packages through real Harbor executions. The workbench combines repository analysis, separate model roles, scoped reference changes, independent tests, and persistent validation evidence.

[Live prototype](https://codeforge-ai-production.koreacentral.cloudapp.azure.com) · [Submission and evidence](docs/submission/README.md) · [Technical pipeline](docs/COMPETITION.md) · [GitHub Actions](https://github.com/Pavan3030-pr/CodeForge-AI/actions)

## What it does

```text
Pinned repository → requirements → novelty screening → reference patch
                                              ↓
                              Independent tests + task package
                                              ↓
                       Harbor NOP / Oracle / repeatability / mutations
                                              ↓
                             Verified artifacts or rejected evidence
```

- **Repository-aware generation:** pinned source, source indexing, scoped edits and substantive feature requirements.
- **Evidence-first validation:** real NOP/Oracle execution, regression inventories, repeated Oracle runs, mutation detection and traceability.
- **Bounded recovery:** preserve accepted checkpoints, record rejected candidates and reconcile model usage.
- **Operator workbench:** React/TypeScript, FastAPI, SQLite run history and inspectable artifacts.

## Observed results

| Evidence | Result |
|---|---|
| Pinned Click baseline | 2,434 passed; 0 failed; 25 skipped/expected failures |
| Generated Path extension task | NOP 0.0; Oracle 1.0; 3/3 Oracle repeats; 3/3 mutants detected |
| Supplementary AI-assisted samples | 5 packages; 35 unique Harbor trials; 15/15 mutants detected |
| Archived regression outcomes | 85,190 passes; 0 failures |
| Final automated run | 1/5 accepted; 56 physical requests; incomplete |

The primary generated task was accepted after a documented deterministic test repair, according to the Azure operator transcript. Its raw package remains on Azure. The five assisted packages are separate evidence, not autonomous outputs. The required five-task automated generation target is **not complete**. See the [evidence boundaries and artifact index](docs/submission/README.md).

## Quick start

**Prerequisites:** Python 3.12, Node.js 22.12+, Git and a trusted Docker-capable Linux or macOS host.

Backend:
```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --require-hashes --no-deps -r requirements-harbor.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m pip check
uvicorn codeforge.api:app --host 127.0.0.1 --port 8000
```

Frontend (separate terminal):
```sh
cd frontend
npm ci
npm run dev
```

Open the Vite URL printed in the terminal. Configure authorized model credentials in the backend environment only; runs require explicit budget authorization. See [the competition guide](docs/COMPETITION.md) for Harbor setup and validation. The staged Gemini CLI is separate from the deployed web application.

## Architecture and documentation

| Area | Reference |
|---|---|
| Competition pipeline and security boundaries | [COMPETITION.md](docs/COMPETITION.md) |
| Backend | [BACKEND.md](docs/BACKEND.md) |
| Frontend API and workbench | [FRONTEND_API.md](docs/FRONTEND_API.md) |
| Release checks and engineering evidence | [RELEASE_GATE.md](docs/RELEASE_GATE.md) |
| Production gateway and host setup | [Deployment guide](deploy/README.md) |
| Submission results and provenance | [Submission folder](docs/submission/) |

## Deployment

The authenticated Azure prototype uses Nginx HTTPS, a FastAPI backend, a React frontend, Harbor 0.25.0, Docker and persistent SQLite/artifact storage. The previously verified deployment release is `c9f1dea8558edf64408914d6ddae82f740d0dba4`; the later staged generation runner is not deployed as part of that web release. Authorized judge access must be confirmed privately; the VM may be stopped outside demonstration windows.

Security controls are defense in depth, not a guarantee against hostile code. Keep credentials out of Git, use a private trusted execution host and share temporary gateway credentials only through an approved private channel.

## Reproducibility

Starter repository: [pallets/click](https://github.com/pallets/click), commit `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`. Harbor 0.25.0 and pytest. Engineering source checkpoint: [`c385e96`](https://github.com/Pavan3030-pr/CodeForge-AI/tree/c385e96d1eba5f1235ad0d79430d506ad88a0e2b).

At the December 6 check, all three CI workflows for this engineering checkpoint succeeded. Those checks do not certify five-task generation, current production access or future provider availability.
