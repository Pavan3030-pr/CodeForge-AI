import json
import os
import sys
import unittest

# The test source is untrusted and runs only inside the restricted container.
sys.path.insert(0, "/workspace")
os.chdir("/workspace")
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern="test*.py")
class CaseResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = {}
        self.duplicate = False

    def record(self, test, outcome):
        key = test.id()
        if key in self.cases:
            self.duplicate = True
        self.cases[key] = outcome

    def addSuccess(self, test):
        super().addSuccess(test)
        self.record(test, "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.record(test, "fail")

    def addError(self, test, err):
        super().addError(test, err)
        self.record(test, "error")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        # Subtest-level counts do not have the same cardinality as cases.
        # Withhold detailed evidence rather than inventing a case outcome.
        if err is not None:
            self.duplicate = True

result = unittest.TextTestRunner(stream=sys.stderr, verbosity=1, resultclass=CaseResult).run(suite)
print("CODEFORGE_RESULT " + json.dumps({"tests": result.testsRun,
      "failures": len(result.failures), "errors": len(result.errors),
      "skipped": len(result.skipped), "expectedFailures": len(result.expectedFailures),
      "unexpectedSuccesses": len(result.unexpectedSuccesses),
      "cases": result.cases if sys.argv[1] == "codeforge_checks" and not result.duplicate and len(result.cases) <= 50 else {}}), flush=True)
sys.exit(0 if result.wasSuccessful() else 1)
