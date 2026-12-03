"""Candidate-boundary recovery for trusted, private development state.

The digest detects accidental state corruption, not tampering by a host operator.
Checkpoint payloads are internal SQLite evidence records, never public packages.
"""
import hashlib
import json
from pydantic import BaseModel, ConfigDict, Field
from .contracts import UniversalRunConfig

KIND = "universal-checkpoint-v1"

class UniversalCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    configuration: UniversalRunConfig
    commit: str = Field(pattern=r"^[a-f0-9]{40}$")
    model: str = Field(min_length=1, max_length=200)
    originalTests: int = Field(gt=0)
    tasks: list[dict] = Field(min_length=1, max_length=30)
    benchmarks: list[dict] = Field(max_length=30)
    fingerprints: list[str] = Field(max_length=30)
    titles: list[str] = Field(max_length=30)
    reportedTokens: int = Field(ge=0)
    sessions: int = Field(ge=1)

def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def is_checkpoint(value):
    return isinstance(value, dict) and value.get("kind") == KIND

def encode_checkpoint(checkpoint: UniversalCheckpoint):
    payload = checkpoint.model_dump()
    return {"kind": KIND, "sha256": digest(payload), "payload": payload}

def decode_checkpoint(saved, config: UniversalRunConfig):
    if not is_checkpoint(saved) or saved.get("sha256") != digest(saved.get("payload")):
        raise ValueError("Checkpoint missing or integrity check failed")
    checkpoint = UniversalCheckpoint.model_validate(saved["payload"])
    if checkpoint.configuration != config or len(checkpoint.tasks) > config.count:
        raise ValueError("Checkpoint configuration mismatch")
    return checkpoint
