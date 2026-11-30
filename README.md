# CodeForge AI

Repository-aware coding task factory for Innodata Challenge 01.

## Frontend workbench

React/TypeScript workspaces for source inspection, run configuration, validation evidence, code patches, benchmark comparison and exports.

## Backend milestone 1

FastAPI, SQLite, repository-aware Python/unittest adapter, OpenAI-compatible provider, separate requirements/reference/test prompts and Docker validation. See [backend setup and limitations](docs/BACKEND.md). Live model quality is not yet verified without authorized credentials.

## Run frontend

```sh
cd frontend
npm install
npm run dev
```

Frontend verification: `npm test`, `npm run build`, `npx playwright install chromium`, `npm run test:e2e`.

Backend verification: see [backend guide](docs/BACKEND.md). Never commit secrets.
