# Innodata Track 1 — competition factory

The standalone competition CLI is distinct from the original generic development API. It locks the source to pallets/click 8.5.1, commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1, BSD-3-Clause, and Harbor 0.25.0. The native pytest suite runs in the same Dockerfile used for task environments. Baseline platform skips are recorded and must remain unchanged. Existing passing tests are recorded as pass_to_pass; new feature test IDs are recorded as fail_to_pass.

## Run

Python 3.12+, Docker Desktop running, Git. From backend:
```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]' 'harbor==0.25.0'
python -m codeforge.competition baseline --source ../work/click --out ../work/baseline
```
Configure the authorized model endpoint, model and key in the process environment (see BACKEND.md). Then:
```sh
python -m codeforge.competition generate --source ../work/click --out ../work/run-001
```
Output directories must be new for generation. Each family has up to three candidate attempts. A failed candidate is retained with its logs; only validated tasks are copied into tasks/. No manual smoke fixture is eligible for submission. The factory requires actual Harbor NOP reward zero, Oracle reward one, passing existing regression tests, and a repeated Oracle validation. This is an initial competition path; semantic novelty verification, mutation checks, UI integration, independent security review and actual five-task live execution remain release blockers. The manifest readiness field only describes five matrix-validated packages, not full competition eligibility.

Do not expose the local backend publicly or use it to run arbitrary hostile source. Harbor retains containers per organizer commands; review and remove test containers after completion. The image base tag and system package resolution are not yet content-addressed.

## Baseline environment correction
The initial CI run exposed 24 pager assertions caused by a missing `less` system dependency in the container. Install `less` in the shared environment; do not modify Click or exclude its tests. Baseline logs and the observed inventory are retained even if the gate fails. Platform skips and expected failures are tracked as non-passing outcomes, never counted as successful tests.
