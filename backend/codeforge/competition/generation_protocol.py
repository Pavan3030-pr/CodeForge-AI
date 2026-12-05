"""Deterministic output normalization; never bypass source or evidence gates."""
import ast
import difflib
import re

_HUNK = re.compile(r'(?m)^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@([^\n]*)\n((?:^[ +\-][^\n]*(?:\n|$)|^\\ No newline at end of file(?:\n|$))*)')


def recount_patch(patch):
    """Repair only redundant hunk counts; Git and source-policy gates still apply."""
    if not isinstance(patch, str):
        return patch

    def recount(match):
        lines = match[6].splitlines()
        old = sum(line.startswith((' ', '-')) for line in lines)
        new = sum(line.startswith((' ', '+')) for line in lines)
        if old == int(match[2] or 1) and new == int(match[4] or 1):
            return match[0]
        return f'@@ -{match[1]},{old} +{match[3]},{new} @@{match[5]}\n{match[6]}'

    return _HUNK.sub(recount, patch)


def citation_inventory(selected):
    return {f'E{i}': {'path': s.path, 'start': s.start, 'end': s.end}
            for i, s in enumerate(selected, 1)}


def resolve_citations(response, inventory):
    """Resolve provided IDs exactly; never guess, broaden or invent evidence."""
    if 'citation_ids' not in response:
        return response.get('citations')
    ids = response['citation_ids']
    if not isinstance(ids, list) or not ids:
        raise ValueError('Invalid novelty review')
    if any(not isinstance(i, str) or i not in inventory for i in ids):
        raise ValueError('Unverifiable upstream citation')
    citations = [inventory[i] for i in ids]
    if 'citations' in response and response['citations'] != citations:
        raise ValueError('Conflicting upstream citations')
    return citations


def patch_from_response(root, response):
    """Turn exact, bounded source replacements into a Git diff. No semantic repair."""
    if "edits" not in response:
        return recount_patch(response["patch"])
    if "patch" in response:
        raise ValueError("Ambiguous reference response")
    edits = response["edits"]
    if not isinstance(edits, list) or not 1 <= len(edits) <= 12:
        raise ValueError("Invalid edit inventory")
    originals, changed = {}, {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}:
            raise ValueError("Invalid edit record")
        name, old, new = (edit[k] for k in ("path", "old", "new"))
        if not all(isinstance(v, str) for v in (name, old, new)):
            raise ValueError("Invalid edit values")
        if not re.fullmatch(r"src/click/[A-Za-z0-9_./-]+\.py", name) or ".." in name.split("/"):
            raise ValueError("Edit outside Click source")
        if name not in originals:
            path = root / name
            if len(originals) >= 4 or not path.is_file() or not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > 500000:
                raise ValueError("Invalid edit target")
            originals[name] = changed[name] = path.read_text()
        if not old or old == new or len(old) + len(new) > 30000 or changed[name].count(old) != 1:
            raise ValueError("Non-unique or invalid edit anchor")
        changed[name] = changed[name].replace(old, new, 1)
    parts = []
    for name, before in originals.items():
        after = changed[name]
        if before == after:
            raise ValueError("No net source change")
        ast.parse(after)
        parts.append("diff --git a/" + name + " b/" + name + "\n" + "".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="a/" + name, tofile="b/" + name)))
    return "".join(parts)


def test_response(response):
    """Recover only a literal trailing trace assignment; preserve test semantics."""
    code = response["code"]
    if "trace" in response:
        return code, response["trace"]
    if not isinstance(code, str) or len(code.encode()) > 25000:
        raise ValueError("Invalid test response")
    body = ast.parse(code).body
    if not body or not isinstance(body[-1], ast.Assign):
        raise ValueError("Missing trace")
    node = body[-1]
    if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name) or node.targets[0].id != "trace":
        raise ValueError("Missing trace")
    mapping = ast.literal_eval(node.value)
    return "".join(code.splitlines(keepends=True)[:node.lineno - 1]), mapping


def mutation_patches(root, response):
    """Accept three baseline-relative edit inventories, or legacy diff arrays."""
    if "variants" not in response:
        return response["patches"]
    if "patches" in response:
        raise ValueError("Ambiguous mutation response")
    variants = response["variants"]
    if not isinstance(variants, list) or len(variants) != 3:
        raise ValueError("Exactly three mutation variants required")
    return [patch_from_response(root, variant) for variant in variants]
