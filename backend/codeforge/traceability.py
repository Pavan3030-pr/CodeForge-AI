"""Advisory requirement associations bound to reported, not authenticated, execution outcomes."""

def case_outcomes(obj):
    cases = obj.get("cases")
    if not isinstance(cases, dict) or not 1 <= len(cases) <= 50 or len(cases) != obj["tests"]:
        return {}
    if any(not isinstance(k, str) or not 1 <= len(k) <= 200
           or not k.isascii() or not all(c.isalnum() or c in "._-" for c in k)
           or not isinstance(v, str) or v not in {"pass", "fail", "error"} for k, v in cases.items()):
        return {}
    values = list(cases.values())
    if values.count("fail") != obj["failures"] or values.count("error") != obj["errors"]:
        return {}
    return dict(sorted(cases.items()))


def trace_report(requirements, mapping, baseline, repeats, mutations):
    """Never infer a missing mapping or equate a passing old behavior with a failed NOP."""
    report = {"schemaVersion": 1, "status": "unavailable", "requirements": [],
              "scope": "Model-declared mapping with observed runner cases; not semantic proof or authenticated evidence."}
    ids = set(baseline)
    if not ids or not mapping:
        return report
    report["status"] = "incomplete"
    if (len(repeats) != 3 or any(set(r["cases"]) != ids for r in repeats)
            or any(set(m["cases"]) != ids for m in mutations)):
        return report
    seen, covered, rows = set(), set(), []
    for row in mapping:
        n, tests = row.get("requirement"), row.get("tests")
        if (type(n) is not int or not 1 <= n <= len(requirements) or n in seen
                or not isinstance(tests, list) or not tests
                or not all(isinstance(t, str) for t in tests)
                or len(set(tests)) != len(tests) or not set(tests) <= ids):
            return report
        seen.add(n)
        covered.update(tests)
        rows.append({"requirement": n, "tests": sorted(tests),
                     "baselineFailures": sum(baseline[t] == "fail" for t in tests),
                     "referencePassed": all(r["cases"][t] == "pass" for r in repeats for t in tests),
                     "mutationsDetected": sum(any(m["cases"][t] == "fail" for t in tests) for m in mutations)})
    if seen != set(range(1, len(requirements)+1)) or covered != ids:
        return report
    report.update(status="mapped", requirements=sorted(rows, key=lambda r: r["requirement"]),
                  baseline=baseline, reference=[r["cases"] for r in repeats],
                  mutations=[{"sha256": m["sha256"], "cases": m["cases"]} for m in mutations])
    return report
