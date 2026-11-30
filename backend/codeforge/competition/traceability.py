"""Require explicit independent test-to-requirement mapping."""
from .packaging import feature_ids

def validate_trace(code, requirements, mapping):
    ids=set(feature_ids(code))
    if not isinstance(mapping,list) or len(mapping)!=len(requirements):
        raise ValueError("One trace record required per requirement")
    seen=set()
    mapped=set()
    result=[]
    for row in mapping:
        if not isinstance(row,dict) or type(row.get("requirement")) is not int:
            raise ValueError("Invalid requirement index")
        n=row["requirement"]
        tests=row.get("tests")
        if n<1 or n>len(requirements) or n in seen or not isinstance(tests,list) or not tests or not all(isinstance(t,str) for t in tests):
            raise ValueError("Invalid traceability mapping")
        normalized={"test_feature.py::"+t for t in tests}
        if not normalized<=ids:
            raise ValueError("Trace references nonexistent tests")
        seen.add(n)
        mapped.update(normalized)
        result.append({"requirement":n,"text":requirements[n-1],"tests":sorted(normalized)})
    if mapped!=ids:
        raise ValueError("Every feature test must map to a requirement")
    return sorted(result,key=lambda r:r["requirement"])

def failed_requirements(trace, trial):
    failed=set(trial["feature"]["failed"])
    return [r["requirement"] for r in trace if failed.intersection(r["tests"])]

def attach_observations(trace,nop,oracle):
    return [{**r,"nop_failed":all(t in nop["feature"]["failed"] for t in r["tests"]),
             "oracle_passed":all(t in oracle["feature"]["passed"] for t in r["tests"])} for r in trace]
