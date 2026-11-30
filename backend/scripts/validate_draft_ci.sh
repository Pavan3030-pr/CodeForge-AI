#!/usr/bin/env bash
# Retry only an explicit Docker availability failure on the isolated CI runner.
# Never retry behavioral failures, patch errors, or evidence-integrity failures.
set -euo pipefail
draft="${1:?Candidate number required}"
[[ "$draft" =~ ^[1-5]$ ]]

docker_ready() {
  for attempt in {1..12}; do
    if timeout 15s docker info >/dev/null 2>&1 && timeout 15s docker compose version >/dev/null 2>&1; then
      return 0
    fi
    if [[ "$attempt" == 1 && "${GITHUB_ACTIONS:-}" == true ]]; then
      sudo systemctl start docker || true
    fi
    sleep 5
  done
  echo "Docker readiness check failed" >&2
  return 1
}

docker_ready
if python scripts/validate_candidate_draft.py "$draft"; then
  exit 0
else
  result=$?
fi
# Only the exact daemon-unavailable message observed in Harbor's invocation
# log qualifies. Preserve all original logs and rerun from a fresh baseline.
if [[ -d five-draft/run ]] && find five-draft/run -name cli.log -type f \
    -exec grep -lFx 'Docker daemon is not running. Please start Docker and try again.' {} + | grep -q .; then
  echo "TRANSIENT_DOCKER_RETRY candidate=$draft attempt=2"
  mv five-draft five-draft-infra-attempt-1
  docker_ready
  python scripts/validate_candidate_draft.py "$draft"
else
  exit "$result"
fi
