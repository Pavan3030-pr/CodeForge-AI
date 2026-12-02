import json, os, re, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from codeforge.free_policy import FREE_ENDPOINT, free_model

def require(condition, message):
    if not condition:
        raise SystemExit(message)

def https_endpoint(value):
    return value == FREE_ENDPOINT

def model(value):
    return free_model(value)

for name in ("GENERATION_TOKENS", "SOLVER_TOKENS", "REVIEW_TOKENS"):
    value = os.environ.get(name, "")
    require(value.isascii() and value.isdecimal() and len(value) <= 6
            and 1000 <= int(value) <= 500000, "Invalid token cap: " + name)
keys = ("CODEFORGE_AI_KEY", "CODEFORGE_REVIEW_KEY", "CODEFORGE_SOLVER_KEY_A", "CODEFORGE_SOLVER_KEY_B")
for name in keys:
    require(os.environ.get(name + "_PRESENT", "").lower() == "true", "Missing secret: " + name)
for name in ("CODEFORGE_AI_ENDPOINT", "CODEFORGE_REVIEW_ENDPOINT"):
    require(https_endpoint(os.environ.get(name)), "Invalid or missing HTTPS endpoint: " + name)
for name in ("CODEFORGE_AI_MODEL", "CODEFORGE_REVIEW_MODEL"):
    require(model(os.environ.get(name)), "Invalid or missing model: " + name)
require(os.environ["CODEFORGE_AI_MODEL"].strip().casefold() != os.environ["CODEFORGE_REVIEW_MODEL"].strip().casefold(), "Reviewer model must differ from generator")
try:
    solvers = json.loads(os.environ.get("CODEFORGE_SOLVER_MODELS", ""))
except (ValueError, RecursionError):
    raise SystemExit("Invalid solver configuration JSON") from None
require(isinstance(solvers, list) and len(solvers) == 2, "Exactly two solver models required")
ids, identities, key_names = set(), set(), set()
for item in solvers:
    require(isinstance(item, dict) and set(item) == {"id", "endpoint", "model", "key_env"}, "Invalid solver configuration fields")
    ident, key = item["id"], item["key_env"]
    require(isinstance(ident, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", ident) and ident not in ids, "Invalid or duplicate solver ID")
    require(isinstance(key, str) and key in keys[2:] and key not in key_names, "Use each dedicated solver key once")
    require(https_endpoint(item["endpoint"]), "Invalid solver HTTPS endpoint")
    require(model(item["model"]), "Invalid solver model")
    identity = item["model"].strip().casefold()
    require(identity not in identities, "Solver model identities must differ")
    ids.add(ident)
    key_names.add(key)
    identities.add(identity)
print("LIVE_CONFIGURATION_VALID: shape and secret presence only; no provider requests made.")
