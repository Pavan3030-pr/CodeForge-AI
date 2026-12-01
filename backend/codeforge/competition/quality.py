"""Evidence gates for Harbor mutation trials and task variation."""
import hashlib
import re

def patch_fingerprint(patch):
    # Ignore diff headers and whitespace-only formatting when comparing variant changes.
    lines = [re.sub(r"\s+", "", line) for line in patch.splitlines()
             if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()

def mutation_killed(trial, reference):
    feature, original = trial["feature"], trial["regression"]
    expected = set(reference["feature"]["ids"])
    regression_ids = set(reference["regression"]["ids"])
    return (0 <= trial["reward"] < 1 and not original["failed"]
            and set(original["ids"]) == regression_ids
            and set(original["passed"]) == set(reference["regression"]["passed"])
            and set(feature["ids"]) == expected
            and bool(feature["failed"]) and not feature["invalid"]
            and not feature["skipped"])

def mutation_gate(records):
    return (len(records) >= 3 and len({r["fingerprint"] for r in records}) == len(records)
            and sum(r["killed"] is True for r in records) / len(records) >= .95)

def requirement_overlap(left, right):
    words = lambda values: set(re.findall(r"[a-z][a-z0-9_]+", " ".join(values).lower()))
    a,b = words(left), words(right)
    return len(a & b)/len(a | b) if a | b else 1.0

# Conservative paraphrase normalization; this is not embedding-based semantic proof.
_ALIASES={"permit":"allow","permits":"allow","allows":"allow","rejects":"reject",
          "disallow":"reject","disallows":"reject","accepts":"accept",
          "preserves":"preserve","retains":"preserve","retain":"preserve"}
_FILLER={"a","an","the","must","should","shall","to","please"}

def normalized_requirements(values):
    return frozenset(tuple(sorted(_ALIASES.get(word,word) for word in re.findall(
        r"[a-z0-9]+",text.casefold()) if word not in _FILLER)) for text in values)

def near_duplicate(left,right):
    return requirement_overlap(left,right)>=.8 or normalized_requirements(left)==normalized_requirements(right)
