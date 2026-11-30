from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import uuid
from .budget import Budget

@dataclass(frozen=True)
class Result:
    tests: int = 0
    failures: int = 0
    errors: int = 0
    exit_code: int = -1
    detail: str = ""

    @property
    def passed(self):
        return self.exit_code == 0 and self.tests > 0 and self.failures == 0 and self.errors == 0

    @property
    def behavioral_failure(self):
        return self.exit_code == 1 and self.tests > 0 and self.failures > 0 and self.errors == 0

class DockerSandbox:
    def __init__(self, image="codeforge-sandbox:local"):
        self.image = image

    def run(self, root: Path, directory: str, budget: Budget) -> Result:
        if directory not in {"tests", "test", "codeforge_checks"}:
            raise ValueError("Invalid test directory")
        name = "codeforge-" + uuid.uuid4().hex
        cmd = ["docker", "run", "--rm", "--name", name, "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
               "--memory", "256m", "--memory-swap", "256m", "--cpus", "1",
               "--user", "65534:65534", "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m",
               "--log-driver", "none", "--mount", f"type=bind,source={root.resolve()},target=/workspace,readonly",
               self.image, directory]
        try:
            # Bound captured output in a temporary file, not unbounded process memory.
            import tempfile
            with tempfile.TemporaryFile() as output:
                with subprocess.Popen(cmd, stdout=output, stderr=subprocess.STDOUT) as proc:
                    try:
                        proc.wait(timeout=budget.seconds(45))
                    except subprocess.TimeoutExpired:
                        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
                        proc.kill()
                        proc.wait()
                        return Result(detail="Sandbox timed out")
                size = output.tell()
                output.seek(max(0, size - 16000))
                tail = output.read().decode("utf-8", errors="replace")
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
                          f"{obj['tests']} tests; {obj['failures']} assertion failures; {obj['errors']} errors")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            return Result(detail="Sandbox execution unavailable or invalid report")
