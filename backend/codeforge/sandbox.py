from dataclasses import dataclass, field
import json
import os
import selectors
import time
from pathlib import Path
import subprocess
import uuid
from .budget import Budget
from .traceability import case_outcomes

@dataclass(frozen=True)
class Result:
    tests: int = 0
    failures: int = 0
    errors: int = 0
    exit_code: int = -1
    detail: str = ""
    cases: dict[str, str] = field(default_factory=dict)

    @property
    def passed(self):
        return self.exit_code == 0 and self.tests > 0 and self.failures == 0 and self.errors == 0

    @property
    def behavioral_failure(self):
        return self.exit_code == 1 and self.tests > 0 and self.failures > 0 and self.errors == 0

class DockerSandbox:
    def __init__(self, image="codeforge-sandbox:local", *, compiled=False):
        self.image = image
        self.compiled = compiled

    def run(self, root: Path, directory: str, budget: Budget) -> Result:
        if directory not in {"tests", "test", "codeforge_checks"}:
            raise ValueError("Invalid test directory")
        name = "codeforge-" + uuid.uuid4().hex
        memory, pids, scratch = {False: ("256m", "64", "/tmp:rw,noexec,nosuid,size=32m"),
                                 True: ("768m", "128", "/tmp:rw,exec,nosuid,nodev,size=128m")}[self.compiled]
        cmd = ["docker", "run", "--pull", "never", "--name", name, "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", pids,
               "--memory", memory, "--memory-swap", memory, "--cpus", "1",
               "--user", "65534:65534", "--ulimit", "nofile=128:128", "--tmpfs", scratch,
               "--log-driver", "local", "--log-opt", "max-size=1m", "--log-opt", "max-file=1", "--log-opt", "compress=false", "--mount", f"type=bind,source={root.resolve()},target=/workspace,readonly",
               self.image, directory]
        # Docker CLI and credential helpers must not inherit API/operator secrets.
        env = {k:v for k,v in os.environ.items() if k in {
            "PATH","HOME","USER","LANG","LC_ALL","TMPDIR","DOCKER_CONFIG",
            "DOCKER_HOST","DOCKER_CONTEXT","DOCKER_TLS_VERIFY","DOCKER_CERT_PATH","XDG_RUNTIME_DIR"}}
        proc = None
        try:
            deadline = time.monotonic() + budget.seconds(45)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
            if proc.stdout is None:
                return Result(detail="Sandbox output pipe unavailable")
            output = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        return Result(detail="Sandbox timed out")
                    chunk = os.read(proc.stdout.fileno(), 8192)
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) > 1024 * 1024:
                        return Result(detail="Sandbox output exceeded 1 MiB")
            proc.wait(timeout=max(.1, deadline - time.monotonic()))
            # Retain the stopped container until its separate stdout/stderr logs are read.
            # Attached streams can interleave or lose their last frame at container exit.
            logs = subprocess.run(["docker", "logs", name], capture_output=True,
                                  timeout=budget.seconds(10), check=True, env=env)
            if len(logs.stdout) + len(logs.stderr) > 1024 * 1024:
                return Result(detail="Sandbox output exceeded 1 MiB")
            tail = logs.stdout.decode("utf-8", errors="replace")
            records = [s for s in tail.splitlines() if s.startswith("CODEFORGE_RESULT ")]
            if len(records) != 1:
                return Result(exit_code=proc.returncode, detail="Missing or ambiguous test report")
            obj = json.loads(records[0].split(" ", 1)[1])
            keys = ("tests", "failures", "errors", "skipped", "expectedFailures", "unexpectedSuccesses")
            if any(type(obj.get(k)) is not int or obj[k] < 0 for k in keys):
                return Result(detail="Invalid test counts")
            # Skips and expected failures do not prove behavior.
            if obj["skipped"] or obj["expectedFailures"] or obj["unexpectedSuccesses"]:
                return Result(detail="Skipped or expected-failure tests are not accepted")
            return Result(obj["tests"], obj["failures"], obj["errors"], proc.returncode,
                          f"{obj['tests']} tests; {obj['failures']} assertion failures; {obj['errors']} errors",
                          case_outcomes(obj))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            return Result(detail="Sandbox execution unavailable or invalid report")
        finally:
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if proc.stdout is not None:
                    proc.stdout.close()
                try:
                    subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10, env=env)
                except (OSError, subprocess.SubprocessError):
                    pass
