"""Private content-addressed dataset curation from saved run evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

MAX_INPUT = 5 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
MAX_SOURCES = 20
ADAPTERS = {"python-unittest-v1", "typescript-node-v1", "cpp-ctest-v1",
            "java-junit-v1", "click-harbor-0.25.0"}
REQUIRED = {"baseline_feature", "reference_feature", "regression", "repeatability"}
DIFFICULTIES = {"easy", "medium", "hard"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def string(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value.encode("utf-8")) <= limit


def gate(task):
    if task.get("status") != "accepted":
        return False
    checks = task.get("checks")
    if not isinstance(checks, list) or not 4 <= len(checks) <= 32:
        return False
    names = []
    for check in checks:
        if not isinstance(check, dict) or not string(check.get("name"), 128) or check.get("outcome") != "pass":
            return False
        names.append(check["name"])
    if len(names) != len(set(names)) or not REQUIRED <= set(names):
        return False
    counts = [task.get(k) for k in ("repeatsPassed", "repeatsTotal", "mutantsKilled", "mutantsTotal")]
    if any(type(v) is not int or not 0 <= v <= 1000 for v in counts):
        return False
    rp, rt, mk, mt = counts
    return (rp == rt and rt >= 3 and 3 <= mt and mk <= mt and 10 * mk >= 9 * mt
            and string(task.get("referencePatch"), 256 * 1024)
            and string(task.get("testPatch"), 256 * 1024))


def load_run(raw):
    if len(raw) > MAX_INPUT:
        raise ValueError("Source exceeds 5 MiB")
    e = json.loads(raw)
    if not isinstance(e, dict) or type(e.get("schemaVersion")) is not int or e["schemaVersion"] != 1:
        raise ValueError("Expected full version-1 run evidence")
    provenance = e.get("provenance")
    if (not string(e.get("repository"), 256)
            or not re.fullmatch(r"https://github\.com/[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*/?", e["repository"])
            or not string(e.get("runId"), 128)
            or not isinstance(e.get("commit"), str) or not re.fullmatch(r"[a-f0-9]{40}", e["commit"])
            or not isinstance(provenance, dict) or not isinstance(provenance.get("adapter"), str)
            or provenance["adapter"] not in ADAPTERS):
        raise ValueError("Invalid source identity")
    tasks = e.get("tasks")
    if not isinstance(tasks, list) or len(tasks) > 30:
        raise ValueError("Invalid task inventory")
    ids = set()
    for task in tasks:
        if not isinstance(task, dict) or not string(task.get("id"), 128) or task["id"] in ids:
            raise ValueError("Invalid or duplicate task id")
        ids.add(task["id"])
    return e


def normalized(value):
    return " ".join(value.casefold().split())


def curate(sources, family=None, difficulty=None):
    if not 1 <= len(sources) <= MAX_SOURCES or sum(map(len, sources)) > MAX_TOTAL:
        raise ValueError("Invalid total source count or bytes")
    if family is not None and not string(family, 128):
        raise ValueError("Invalid family filter")
    if difficulty is not None and difficulty not in DIFFICULTIES:
        raise ValueError("Invalid difficulty filter")
    inputs, candidates, excluded = [], {}, []
    for raw in sorted(sources, key=digest):
        source_hash = digest(raw)
        if any(i["sha256"] == source_hash for i in inputs):
            continue
        e = load_run(raw)
        provenance = e["provenance"]
        fixture = provenance.get("fixtureOnly")
        claim = "fixture" if fixture is True else "non_fixture_claim" if fixture is False else "unknown"
        if provenance.get("draftOnly") is True:
            claim = "draft"
        inputs.append({"sha256": source_hash, "runId": e["runId"], "claim": claim})
        for t in e["tasks"]:
            origin = {"sourceSha256": source_hash, "runId": e["runId"], "taskId": t["id"], "claim": claim}
            req = t.get("requirements")
            if not gate(t):
                excluded.append({**origin, "reason": "quality_gate"})
                continue
            if (not string(t.get("title"), 512) or not string(t.get("family"), 128)
                    or not isinstance(t.get("difficulty"), str) or t["difficulty"] not in DIFFICULTIES
                    or not isinstance(req, list) or not 1 <= len(req) <= 20
                    or not all(string(r, 4096) for r in req)):
                excluded.append({**origin, "reason": "invalid_specification"})
                continue
            normalized_req = sorted({normalized(r) for r in req})
            if len(normalized_req) != len(req):
                excluded.append({**origin, "reason": "duplicate_requirement"})
                continue
            identity = {"repository": e["repository"].rstrip("/"), "commit": e["commit"],
                        "adapter": provenance["adapter"], "family": normalized(t["family"]),
                        "requirements": normalized_req}
            key = digest(canonical(identity))
            # Never silently collapse case-sensitive literals or whitespace-
            # sensitive requirements. Normalized identity is only a conflict group.
            exact_requirements = sorted(req)
            version = digest(canonical([t["referencePatch"], t["testPatch"], t["difficulty"],
                                        t["family"], exact_requirements]))
            row = {"identitySha256": key, "versionSha256": version, **identity,
                   "family": t["family"], "requirements": exact_requirements,
                   "difficulty": t["difficulty"], "title": t["title"],
                   "referencePatch": t["referencePatch"], "testPatch": t["testPatch"],
                   "sourceRecords": [origin]}
            bucket = candidates.setdefault(key, {})
            if version in bucket:
                bucket[version]["sourceRecords"].append(origin)
            else:
                bucket[version] = row
    selected, conflicts = [], []
    for key, versions in sorted(candidates.items()):
        if len(versions) == 1:
            row = next(iter(versions.values()))
            if (family and row["family"] != family) or (difficulty and row["difficulty"] != difficulty):
                excluded.extend({**origin, "reason": "filter"} for origin in row["sourceRecords"])
            else:
                selected.append(row)
        else:
            conflicts.append({"identitySha256": key, "versions": [
                {"versionSha256": version, "sourceRecords": row["sourceRecords"]}
                for version, row in sorted(versions.items())]})
    body = {"schemaVersion": 1, "kind": "private-curated-dataset", "sourceFiles": inputs,
            "filters": {"family": family, "difficulty": difficulty},
            "tasks": selected, "conflicts": conflicts, "excluded": excluded,
            "provenanceVerified": False, "submissionReady": False, "modelCalls": 0}
    return {**body, "datasetSha256": digest(canonical(body))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--family")
    parser.add_argument("--difficulty", choices=sorted(DIFFICULTIES))
    args = parser.parse_args()
    try:
        if not 1 <= len(args.sources) <= MAX_SOURCES:
            raise ValueError("Too many sources")
        raw = []
        total = 0
        for path in args.sources:
            with path.open("rb") as stream:
                data = stream.read(MAX_INPUT + 1)
            total += len(data)
            if len(data) > MAX_INPUT or total > MAX_TOTAL:
                raise ValueError("Input exceeds byte limit")
            raw.append(data)
        report = curate(raw, args.family, args.difficulty)
        # Atomic exclusive publication: a serialization or write error cannot
        # leave a partial dataset at its final path.
        payload = canonical(report) + b"\n"
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            staged = Path(tmp) / "dataset.json"
            with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.link(staged, args.out)
        print("DATASET_CURATED", len(report["tasks"]), "records;", len(report["conflicts"]), "conflicts;",
              report["datasetSha256"])
        return 0
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, RecursionError) as exc:
        print("Dataset curation stopped:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
