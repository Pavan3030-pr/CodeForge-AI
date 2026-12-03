from typing import Literal
from urllib.parse import urlsplit
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .free_policy import free_model

FAMILIES = ("Business rules", "State transitions", "Data integrity", "Authorization", "Data processing", "Cross-module interactions")
STAGES = ("repository", "requirements", "reference", "tests", "validation", "export")

class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    repository: str = Field(max_length=256)
    ref: str = Field(min_length=1, max_length=128)
    count: int = Field(ge=1, le=30)
    families: list[str] = Field(min_length=1, max_length=6)
    maxTokens: int = Field(ge=1000, le=500000)
    maxSeconds: int = Field(ge=60, le=7200)

    @field_validator("repository")
    @classmethod
    def repository_url(cls, value):
        url = urlsplit(value)
        if (url.scheme != "https" or url.netloc != "github.com" or url.query or url.fragment
                or not re.fullmatch(r"/[A-Za-z0-9_-][\w.-]*/[A-Za-z0-9_-][\w.-]*/?", url.path, re.ASCII)):
            raise ValueError("Only public GitHub HTTPS repository URLs are supported")
        return "https://github.com" + url.path.rstrip("/")

    @field_validator("ref")
    @classmethod
    def revision(cls, value):
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", value) or ".." in value
                or "//" in value or value.endswith(("/", ".")) or any(
                    p.startswith(".") or p.endswith(".lock") for p in value.split("/"))):
            raise ValueError("Invalid revision")
        return value

    @field_validator("families")
    @classmethod
    def family_names(cls, value):
        if len(set(value)) != len(value) or any(f not in FAMILIES for f in value):
            raise ValueError("Use distinct supported task families")
        return value

class UniversalRunConfig(RunConfig):
    """Explicitly authorized bounded language profile."""
    adapter: Literal["python-unittest-v1", "typescript-node-v1", "cpp-ctest-v1", "java-junit-v1"]
    difficulty: Literal["easy", "medium", "hard", "mixed"]
    authorized: Literal[True]
    model: str | None = Field(default=None, max_length=200)

    @field_validator("model")
    @classmethod
    def named_free_model(cls, value):
        if value is not None and not free_model(value):
            raise ValueError("Select an explicit named :free model")
        return value

class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=5, max_length=140)
    family: Literal["Business rules", "State transitions", "Data integrity", "Authorization", "Data processing", "Cross-module interactions"]
    difficulty: Literal["easy", "medium", "hard"]
    requirements: list[str] = Field(min_length=2, max_length=8)

    @field_validator("requirements")
    @classmethod
    def requirement_text(cls, value):
        if any(not 8 <= len(r.strip()) <= 500 for r in value):
            raise ValueError("Each requirement must be explicit and bounded")
        return value

class Changes(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    files: dict[str, str] = Field(min_length=1, max_length=4)

class TestSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: str = Field(min_length=20, max_length=25000)

class Mutations(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    variants: list[Changes] = Field(min_length=3, max_length=5)
