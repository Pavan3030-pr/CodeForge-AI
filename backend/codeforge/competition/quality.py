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

def constraint_signature(values):
    """Preserve numeric literals and meaningful qualifiers that bag-of-words loses."""
    text=" ".join(values).casefold()
    return sorted(re.findall(r"\d+(?:\.\d+)?|\b(?:not|never|without|except|unless|only|before|after|minimum|maximum)\b",text))

def similarity_profile(left,right):
    overlap=requirement_overlap(left,right)
    a,b=normalized_requirements(left),normalized_requirements(right)
    equivalent=a==b
    high_overlap=overlap>=.8
    if (equivalent or high_overlap) and constraint_signature(left)!=constraint_signature(right):
        kind="constraint_difference"
    elif equivalent:
        kind="normalized_match"
    elif high_overlap:
        kind="high_overlap"
    elif a & b:
        kind="shared_requirement"
    else:
        kind="distinct"
    return {"overlap":overlap,"shared_requirements":len(a & b),"kind":kind,
            "duplicate":kind in {"normalized_match","high_overlap"}}

def near_duplicate(left,right):
    return similarity_profile(left,right)["duplicate"]
