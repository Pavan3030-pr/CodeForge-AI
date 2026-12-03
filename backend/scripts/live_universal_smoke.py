"""Private, serial live-generation smoke on the existing dedicated Linux VM.

Controlled source fixtures, actual OpenRouter inference and actual Docker validation.
No competition database writes, listening socket, or service restart.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile

from codeforge.adapters import runner_for
from codeforge.contracts import UniversalRunConfig
from codeforge.pipeline import Pipeline
from codeforge.provider import ChatProvider
from codeforge.repository import analyze, analyze_compiled

FIXTURES = {
    "python-unittest-v1": {
        "shop.py": "def total(price, discount=0):\n    return price\n",
        "tests/test_shop.py": "import unittest\nfrom shop import total\nclass OriginalTests(unittest.TestCase):\n    def test_original(self):\n        self.assertEqual(total(100), 100)\n",
    },
    "typescript-node-v1": {
        "src/shop.ts": "export function total(price:number, discount:number=0):number { return price; }\n",
        "tests/shop.test.cjs": "const test=require('node:test');const assert=require('node:assert/strict');const {total}=require('../src/shop.js');test('original',()=>assert.equal(total(100),100));\n",
    },
    "cpp-ctest-v1": {
        "CMakeLists.txt": "cmake_minimum_required(VERSION 3.21)\nproject(shop LANGUAGES CXX)\nenable_testing()\nadd_executable(shop tests/shop.cpp src/shop.cpp)\nadd_test(NAME original COMMAND shop)\n",
        "src/shop.cpp": "int total(int price,int discount=0){return price;}\n",
        "tests/shop.cpp": "int total(int,int);int main(){return total(100,0)==100?0:1;}\n",
    },
    "java-junit-v1": {
        "src/main/java/Shop.java": "public class Shop { public static int total(int price,int discount){return price;} }\n",
        "src/test/java/ShopTest.java": "import org.junit.jupiter.api.Test;import static org.junit.jupiter.api.Assertions.*;class ShopTest {@Test void original(){assertEquals(100,Shop.total(100,0));}}\n",
    },
}

def active_runs(database):
    # Existing production state is inspected without migrating or updating it.
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=5) as db:
        return sum(json.loads(row[0])["status"] in {"queued", "running"}
                   for row in db.execute("SELECT state FROM runs"))

def write_private(path, data):
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600),
        "w", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())

def loader_for(adapter, revision):
    def loader(config, root, budget):
        root.mkdir()
        for name, content in FIXTURES[adapter].items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        source = analyze(root, revision) if adapter == "python-unittest-v1" else analyze_compiled(root, revision, adapter)
        return source
    return loader

def preflight(database, profiles, revision):
    if os.getuid() == 0 or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Run as the unprivileged service account with an exact release SHA")
    if active_runs(database):
        raise RuntimeError("Production runs are active; no live smoke started")
    if shutil.disk_usage(database.parent).free < 4 * 1024**3:
        raise RuntimeError("Less than 4 GiB free state storage")
    for adapter in profiles:
        subprocess.run(["docker", "image", "inspect", runner_for(adapter).image],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=15)
    provider = ChatProvider.from_env()  # validates fixed endpoint and :free model; no dispatch
    return {"model": provider.model, "profiles": profiles, "productionIdle": True,
            "imagesPresent": True, "modelCalls": 0, "release": revision}

def run_profile(adapter, revision, count, max_tokens, max_seconds, provider, output):
    config = UniversalRunConfig(repository="https://github.com/Pavan3030-pr/CodeForge-AI",
        ref=revision, count=count, families=["Business rules"], maxTokens=max_tokens,
        maxSeconds=max_seconds, adapter=adapter, difficulty="easy", authorized=True, model=provider.model)
    result = None
    failure = None
    # Docker's non-root user must read the mounted source. The surrounding
    # output directory is private; only the temporary source mounts are readable.
    old_mask = os.umask(0o022)
    try:
        result = Pipeline(provider, runner_for(adapter)).execute(config, adapter,
            lambda name, status, detail: print(adapter, name, status, flush=True),
            source_loader=loader_for(adapter, revision))
    except Exception as exc:
        failure = type(exc).__name__
    finally:
        os.umask(old_mask)
    usage = provider.usage
    accepted = result["provenance"]["accepted"] if result else 0
    zero_cost = bool(usage) and all(type(u.get("cost_usd")) in (int, float) and u["cost_usd"] == 0 for u in usage)
    summary = {"adapter": adapter, "sourceKind": "controlled-source-fixture",
        "liveProvider": True, "model": provider.model, "attempted": result["provenance"]["attempted"] if result else 0,
        "accepted": accepted, "requested": count, "modelCalls": len(usage),
        "reportedTokens": sum(u["total_tokens"] for u in usage), "allReportedCostsZero": zero_cost,
        "providerBlocked": provider.blocked, "failure": failure,
        "rejections": [{"taskId": task["id"], "checks": [check for check in task["checks"]
                        if check["outcome"] != "pass"]} for task in (result or {}).get("tasks", [])
                       if task["status"] != "accepted"],
        "passed": accepted == count and zero_cost and not provider.blocked and failure is None}
    if result:
        result["provenance"].update(sourceKind="controlled-source-fixture", fixtureOnly=True,
            release=revision, liveProvider=True, notForSubmission=True)
    write_private(output / (adapter + ".json"), {"summary": summary, "usage": usage, "evidence": result})
    print(json.dumps(summary), flush=True)
    return summary

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", required=True)
    parser.add_argument("--database", type=Path, default=Path("/var/lib/codeforge/runs.sqlite3"))
    parser.add_argument("--profile", choices=["all", *FIXTURES], default="all")
    parser.add_argument("--live", action="store_true", help="Explicitly authorize actual zero-price model calls")
    parser.add_argument("--count", type=int, choices=[1, 2, 3], default=1)
    args = parser.parse_args()
    profiles = list(FIXTURES) if args.profile == "all" else [args.profile]
    try:
        report = preflight(args.database, profiles, args.release)
        print("M5_PREFLIGHT " + json.dumps(report), flush=True)
        if not args.live:
            return 0
        # No new network endpoint, state migration, or production service change.
        # Run only during an operator-controlled idle window; the read-only
        # check cannot prevent another operator from starting a production run.
        os.umask(0o077)
        output = Path(tempfile.mkdtemp(prefix="m5-live-", dir=args.database.parent))
        print("Private evidence directory:", output, flush=True)
        results = []
        for adapter in profiles:
            if active_runs(args.database):
                print("Production activity detected; stopping further profiles.", flush=True)
                break
            provider = ChatProvider.from_env()
            summary = run_profile(adapter, args.release, args.count, 60000, 900, provider, output)
            results.append(summary)
            if provider.blocked or (summary["modelCalls"] and not summary["allReportedCostsZero"]):
                print("Provider or cost gate blocked further calls.", flush=True)
                break
        passed = len(results) == len(profiles) and all(item["passed"] for item in results)
        write_private(output / "summary.json", {"passed": passed, "results": results,
            "scope": "Live inference on controlled source fixtures, not competition submission or arbitrary repository verification"})
        print("M5_LIVE_" + ("VERIFIED" if passed else "INCOMPLETE"), flush=True)
        return 0 if passed else 2
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print("M5 verification stopped:", type(exc).__name__, flush=True)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
