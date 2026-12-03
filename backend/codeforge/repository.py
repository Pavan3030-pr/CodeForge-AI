import ast
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from .budget import Budget
from .contracts import RunConfig

MAX_FILES = 500
MAX_BYTES = 12 * 1024 * 1024
MAX_FILE = 512 * 1024
RESERVED = {"codeforge_checks", ".git"}

@dataclass(frozen=True)
class Source:
    root: Path
    commit: str
    test_dir: str
    editable: tuple[str, ...]
    context: str
    adapter: str = "python-unittest-v1"

def safe_path(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if (p.is_absolute() or not p.parts or any(part in {"..", ".", ""} for part in p.parts)
            or "\\" in name or any(part in RESERVED for part in p.parts)):
        raise ValueError("Unsafe or reserved source path")
    return p

def extract_archive(archive: Path, root: Path):
    root.mkdir()
    total = 0
    count = 0
    with tarfile.open(archive, "r:") as tar:
        for item in tar:
            path = safe_path(item.name)
            dest = root.joinpath(*path.parts)
            if item.isdir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            if not item.isfile():
                raise ValueError("Symlinks and special files are unsupported")
            count += 1
            total += item.size
            if count > MAX_FILES or total > MAX_BYTES or item.size > MAX_FILE:
                raise ValueError("Repository exceeds adapter limits")
            dest.parent.mkdir(parents=True, exist_ok=True)
            reader = tar.extractfile(item)
            if reader is None:
                raise ValueError("Unreadable source archive")
            with dest.open("xb") as out:
                out.write(reader.read(MAX_FILE + 1))

def analyze(root: Path, commit: str) -> Source:
    test_dir = next((name for name in ("tests", "test") if (root / name).is_dir()
                     and any((root / name).rglob("test*.py"))), None)
    if not test_dir:
        raise ValueError("Python adapter requires tests/ or test/ with unittest-compatible tests")
    editable = []
    sections = []
    length = 0
    for p in sorted(root.rglob("*.py")):
        rel = p.relative_to(root).as_posix()
        if p.is_symlink() or p.stat().st_size > 24000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (UnicodeError, SyntaxError):
            continue
        symbols = [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        entry = f"\nFILE {rel}\nSYMBOLS {', '.join(symbols[:30])}\n{text}\n"
        if length + len(entry) <= 36000:
            sections.append(entry)
            length += len(entry)
            if (rel.split("/")[0] not in {test_dir, "scripts"} and not p.name.startswith("test")
                    and p.name not in {"setup.py", "conftest.py", "__init__.py"}):
                editable.append(rel)
    if not editable or not sections:
        raise ValueError("No supported Python modules found")
    return Source(root, commit, test_dir, tuple(editable), "".join(sections))

COMPILED_ROOTS = {
    "typescript-node-v1": ("src", (".ts",)),
    "cpp-ctest-v1": ("src", (".cpp", ".cc", ".cxx", ".h", ".hpp")),
    "java-junit-v1": ("src/main/java", (".java",)),
}

def analyze_compiled(root: Path, commit: str, adapter: str) -> Source:
    directory, suffixes = COMPILED_ROOTS[adapter]
    editable, sections = [], []
    length = 0
    for path in sorted((root / directory).rglob("*")):
        if (not path.is_file() or path.is_symlink() or path.suffix not in suffixes
                or path.name.endswith((".test.ts", ".spec.ts", ".d.ts"))
                or path.stat().st_size > 24000):
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except UnicodeError:
            continue
        rel = path.relative_to(root).as_posix()
        entry = "\nFILE " + rel + "\n" + source + "\n"
        if length + len(entry) <= 36000:
            sections.append(entry)
            length += len(entry)
            editable.append(rel)
    if not editable:
        raise ValueError("No supported editable source modules found for " + adapter)
    return Source(root, commit, "tests", tuple(editable), "".join(sections), adapter)

def ingest(config: RunConfig, root: Path, budget: Budget) -> Source:
    with tempfile.TemporaryDirectory(prefix="codeforge-git-") as tmp:
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tmp,
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
               "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https"}
        git = ["git", "-c", "http.followRedirects=false", "-c", "core.hooksPath=/dev/null"]
        def call(*args):
            return subprocess.run(git + list(args), cwd=tmp, env=env, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=budget.seconds()).stdout
        call("init", "--quiet")
        call("remote", "add", "origin", config.repository)
        call("fetch", "--quiet", "--no-tags", "--depth=1", "origin", config.ref)
        commit = call("rev-parse", "FETCH_HEAD^{commit}").decode().strip()
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise ValueError("Invalid resolved commit")
        archive = Path(tmp) / "source.tar"
        # Export only committed files; no checkout, hooks or submodule execution.
        call("archive", "--format=tar", "--output=" + str(archive), commit)
        if archive.stat().st_size > MAX_BYTES + 1024 * 1024:
            raise ValueError("Repository archive too large")
        extract_archive(archive, root)
    adapter = getattr(config, "adapter", "python-unittest-v1")
    return analyze(root, commit) if adapter == "python-unittest-v1" else analyze_compiled(root, commit, adapter)
