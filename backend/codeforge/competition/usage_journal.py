"""Durable, local-only usage checkpoint for live CLI generation."""
import json
import os
from ..provider import ProviderFailure, ChatProvider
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
        self.persist(False)

    @property
    def usage(self):
        return self.provider.usage[self.offset:]

    def persist(self, pending):
        self.pending = True
        try:
            durable_write(self.path, {"version": VERSION, "model": self.model,
                "pending": pending, "usage": self.inherited + self.usage})
        except (OSError, ValueError):
            raise ProviderFailure("provider_usage_unresolved") from None
        self.pending = pending

    def generate(self, role, prompt, budget):
        if self.pending:
            raise ProviderFailure("provider_usage_unresolved")
        count = len(self.usage)
        self.persist(True)
        try:
            result = self.provider.generate(role, prompt, budget)
        except (ProviderFailure, BudgetExceeded, RunCancelled) as exc:
            if len(self.usage) == count + 1 or (
                len(self.usage) == count and isinstance(exc, ProviderFailure)
                and exc.category in REJECTED
            ):
                self.persist(False)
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
        raise ArtifactError("Unresolved provider request; reconcile with the provider before starting a new run")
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
