# Backend milestone 1 — Python coding task factory

## Architecture

FastAPI -> bounded single-worker queue -> Git snapshot -> AST context -> requirements agent -> reference agent and independent test agent -> restricted Docker validation -> mutation checks -> SQLite evidence.

The initial adapter supports public GitHub Python repositories with dependency-free, unittest-compatible tests in tests/ or test/. It deliberately rejects unsupported sources. It does not install arbitrary dependencies. Java/Node adapters, multi-model controlled comparisons, official submission packaging, semantic deduplication, stronger adversarial integrity, and production multi-tenant infrastructure are separate milestones.

## Local setup

Install Docker Desktop and Python 3.11+; start Docker Desktop.

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
docker build -t codeforge-sandbox:local sandbox
export CODEFORGE_AI_ENDPOINT='https://YOUR_AUTHORIZED_PROVIDER/v1/chat/completions'
export CODEFORGE_AI_MODEL='YOUR_AUTHORIZED_MODEL'
# Enter the organizer-provided key without saving it in shell history:
read -rs CODEFORGE_AI_KEY
export CODEFORGE_AI_KEY
uvicorn codeforge.api:app --host 127.0.0.1 --port 8000
```

The provider uses an OpenAI-compatible chat completions endpoint with reported token usage. Confirm organizer API compatibility before configuring. No credential is shipped. Run the frontend in another terminal; Vite proxies /api/v1 to port 8000. Use one backend process only. The service is designed for local single-user use, not public deployment.

## Verification

```sh
CODEFORGE_DOCKER_TEST=1 pytest -q
```

The deterministic integration fixture executes original regression tests, independent behavioral tests, three reference repetitions, and three incorrect implementations in real containers. This is a test of orchestration and validation, not a claim of live model quality. Live model calls require credentials. A separate solver prompt sees only the original repository and requirements. Its attempted solution is tested against the same feature and regression suites, and recorded as an observed benchmark result. The CI fixture uses deterministic answers, not a live model. Each accepted task includes patch hashes, repeat observations and mutation patches; budget exhaustion stops additional work and retains completed records.

## Security boundary

Public GitHub only, explicit path allowlists, no repository checkout hooks, no submodule execution, archive extraction rejects links, bounded source sizes and time/token budgets, read-only source mounts, no network, non-root user, dropped capabilities and restricted container resources, bounded retained execution logs with explicit container cleanup. Docker runs untrusted code; do not expose the Docker socket to the frontend or an untrusted public client. Docker alone is not a hardened multi-tenant security boundary; hostile code can manipulate test reports. Remote git fetching also needs enforced disk/egress quotas before production. The worker has a queue limit but no public authentication or tenant isolation. Do not publish this backend as-is.
