"""Durable, local-only usage checkpoint for live CLI generation."""
import json
import os
from datetime import datetime, timezone
from ..provider import ProviderFailure, ChatProvider, PreflightBudgetExceeded, PreflightCancelled
from ..budget import BudgetExceeded, RunCancelled

JOURNAL = "provider-usage.json"
VERSION = 1
REJECTED = {"provider_auth", "provider_rate_limit", "provider_quota"}


def durable_write(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, separators=(",", ":"), allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class JournaledProvider:
    """Persist request intent and observed usage before exposing a result."""
    def __init__(self, provider, out, inherited):
        self.provider = provider
        self.model = provider.model
        self.offset = len(provider.usage)
        self.inherited = list(inherited)
        self.path = out / JOURNAL
        self.pending = False
        self.request = None
        self.persist(False)

    @property
    def usage(self):
        return self.provider.usage[self.offset:]

    def persist(self, pending):
        self.pending = True
        try:
            durable_write(self.path, {"version": VERSION, "model": self.model,
                "pending": pending, "usage": self.inherited + self.usage,
                **({"request": self.request} if pending and self.request else {})})
        except (OSError, ValueError):
            raise ProviderFailure("provider_usage_unresolved") from None
        self.pending = pending

    def generate(self, role, prompt, budget):
        if self.pending:
            raise ProviderFailure("provider_usage_unresolved")
        count = len(self.usage)
        self.request = {"role": role, "started_at": datetime.now(timezone.utc).isoformat()}
        self.persist(True)
        try:
            result = self.provider.generate(role, prompt, budget)
        except (ProviderFailure, BudgetExceeded, RunCancelled) as exc:
            if len(self.usage) == count + 1 or (
                len(self.usage) == count and isinstance(exc, ProviderFailure)
                and exc.category in REJECTED
            ) or (len(self.usage) == count and isinstance(exc, (PreflightBudgetExceeded, PreflightCancelled))):
                self.persist(False)
            else:
                self.request["failure"] = exc.category if isinstance(exc, ProviderFailure) else type(exc).__name__
                self.persist(True)
            raise
        if len(self.usage) != count + 1:
            raise ProviderFailure("provider_usage_unresolved")
        self.persist(False)
        return result


def recover_usage(run, manifest):
    """A stale manifest may be a prefix, but never contradict the journal."""
    from .artifacts import ArtifactError, read_json, safe_child
    version = manifest.get("usage_journal_version")
    path = run / JOURNAL
    if version is None and not path.exists() and not path.is_symlink():
        return manifest.get("provider_usage")
    if type(version) is not int or version != VERSION:
        raise ArtifactError("Invalid usage journal version")
    state = read_json(safe_child(run, JOURNAL))
    if not isinstance(state, dict) or state.get("version") != VERSION or state.get("model") != manifest.get("model"):
        raise ArtifactError("Usage journal identity mismatch")
    if state.get("pending") is not False:
        raise ArtifactError("Unresolved provider request; check status --run and provider activity; do not edit the journal")
    saved, actual = manifest.get("provider_usage"), state.get("usage")
    if not isinstance(saved, list) or not isinstance(actual, list) or actual[:len(saved)] != saved:
        raise ArtifactError("Usage journal contradicts manifest")
    return actual

def journal_live(provider, out):
    """Production providers are journaled; deterministic test adapters stay isolated."""
    return JournaledProvider(provider, out, []) if isinstance(provider, ChatProvider) else provider


def verify_committed_usage(run, model, usage, version):
    from .artifacts import ArtifactError
    actual = recover_usage(run, {"model": model, "provider_usage": usage,
                                "usage_journal_version": version})
    if actual != usage:
        raise ArtifactError("Usage journal is not fully committed")

def generation_status(run):
    """Read-only diagnostic for interrupted or incomplete generation; no provider calls."""
    from .artifacts import ArtifactError, load_manifest, read_json, safe_child
    manifest=load_manifest(run)
    state=read_json(safe_child(run,JOURNAL))
    if (not isinstance(state,dict) or type(state.get("version")) is not int
            or state["version"]!=VERSION or state.get("model")!=manifest.get("model")
            or type(state.get("pending")) is not bool):
        raise ArtifactError("Invalid usage journal identity or state")
    actual,saved=state.get("usage"),manifest.get("provider_usage")
    if not isinstance(actual,list) or not isinstance(saved,list) or actual[:len(saved)]!=saved:
        raise ArtifactError("Usage journal contradicts manifest")
    zero=all(isinstance(row,dict) and row.get("model")==manifest["model"]
        and type(row.get("cost_usd")) in (int,float) and row["cost_usd"]==0
        and type(row.get("total_tokens")) is int and row["total_tokens"]>=0 for row in actual)
    attempts=manifest.get("attempts",[])
    last=attempts[-1] if attempts else {}
    return {"model":manifest["model"],"accepted":len(manifest["accepted"]),
        "recorded_requests":len(actual),"recorded_zero_cost":zero,"pending":state["pending"],
        "request":state.get("request") if state["pending"] else None,
        "last_attempt":{k:last[k] for k in ("family","attempt","phase","category") if k in last},
        "usage_checkpoint_resolved":not state["pending"] and zero,
        "note":"Pending may mean active or interrupted; never resume until stopped and reconciled. Status does not certify Harbor packages."}
