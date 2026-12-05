"""Deterministic output normalization; never bypass source or evidence gates."""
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
