"""Fixed, local-image adapter profiles. No user-supplied images or commands."""
from .sandbox import DockerSandbox

PROFILES = (
    ("python-unittest-v1", "Python", "unittest", "codeforge-sandbox:local", False),
    ("typescript-node-v1", "TypeScript", "tsc + Node test runner", "codeforge-typescript:local", True),
    ("cpp-ctest-v1", "C++", "CMake + CTest", "codeforge-cpp:local", True),
    ("java-junit-v1", "Java", "javac + JUnit 5", "codeforge-java:local", True),
)
_BY_ID = {p[0]: p for p in PROFILES}

def adapter_catalog():
    return [{"id": ident, "language": language, "framework": framework,
             "availability": "requires_local_image", "universalExecution": False}
            for ident, language, framework, _image, _compiled in PROFILES]

def runner_for(ident):
    """Internal execution only; the public API does not accept an adapter selector."""
    profile = _BY_ID[ident]
    return DockerSandbox(profile[3], compiled=profile[4])
