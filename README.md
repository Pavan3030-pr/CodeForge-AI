# CodeForge AI

Repository-aware coding task factory for Innodata Challenge 01.

## Frontend workbench

The frontend supports repository drafts, public GitHub source inspection, task-run configuration, evidence import and retrieval, validation, task inspection, benchmark and diversity analytics, quality reporting and evidence export. It never manufactures execution results. Actual generation and sandbox execution require the backend; API contracts are documented in docs/FRONTEND_API.md. Imported evidence is structurally validated but not authenticated.

## Run locally

Node.js 22 recommended.

```sh
cd frontend
npm install
npm run dev
```

## Verify

```sh
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Browser tests use explicit test fixtures, never displayed as production data. Do not commit secrets or private source artifacts.
