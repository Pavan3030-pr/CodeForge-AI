import json
import os
import sys
import unittest

# The test source is untrusted and runs only inside the restricted container.
sys.path.insert(0, "/workspace")
os.chdir("/workspace")
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern="test*.py")
result = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(suite)
print("CODEFORGE_RESULT " + json.dumps({"tests": result.testsRun,
      "failures": len(result.failures), "errors": len(result.errors),
      "skipped": len(result.skipped), "expectedFailures": len(result.expectedFailures),
      "unexpectedSuccesses": len(result.unexpectedSuccesses)}), flush=True)
sys.exit(0 if result.wasSuccessful() else 1)
