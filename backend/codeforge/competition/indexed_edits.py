"""Bounded coordinate-based edit protocol over trusted baseline excerpts."""
import ast
import difflib
import json
import re

_HEADER = re.compile(r"(?m)^\[(src/click/[A-Za-z0-9_./-]+\.py):(\d+)-(\d+)\]$")


def numbered_source(root, context):
    """Build an inventory from exact on-disk lines, not model-echoed old text."""
    inventory = {}
    blocks = []
    for match in _HEADER.finditer(context.split("\nSpecification: ", 1)[0]):
        name, start, end = match.group(1), int(match.group(2)), int(match.group(3))
        if ".." in name.split("/"):
            continue
        path = root / name
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > 500000:
            continue
        lines = path.read_text().splitlines(keepends=True)
        if not 1 <= start <= end <= len(lines) or end - start >= 45:
            continue
        key = f"S{len(inventory) + 1}"
        inventory[key] = (name, start, end)
        blocks.append(f"[{key}: {name}]\n" + "".join(
            f"{i}: {lines[i - 1].rstrip(chr(10))}\n" for i in range(start, end + 1)))
    return inventory, "\n".join(blocks)


def coordinate_patch(root, response, inventory):
    """Resolve nonoverlapping original line ranges and emit an ordinary Git diff."""
    if set(response) != {"range_edits"}:
        raise ValueError("Ambiguous indexed reference response")
    edits = response["range_edits"]
    if not isinstance(edits, list) or not 1 <= len(edits) <= 12:
        raise ValueError("Invalid indexed edit inventory")
    groups = {}
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"source", "start", "end", "new"}:
            raise ValueError("Invalid indexed edit record")
        key, start, end, new = (edit[k] for k in ("source", "start", "end", "new"))
        if not isinstance(key, str) or key not in inventory or type(start) is not int or type(end) is not int or not isinstance(new, str):
            raise ValueError("Invalid indexed edit values")
        name, lo, hi = inventory[key]
        if not lo <= start <= end <= hi or len(new) > 12000 or "\x00" in new or "\r" in new:
            raise ValueError("Indexed edit outside supplied source range")
        groups.setdefault(name, []).append((start, end, new))
    if len(groups) > 4:
        raise ValueError("Too many indexed edit targets")
    parts = []
    for name, replacements in sorted(groups.items()):
        path = root / name
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > 500000:
            raise ValueError("Invalid indexed target")
        before = path.read_text()
        lines = before.splitlines(keepends=True)
        last = len(lines) + 1
        for start, end, new in sorted(replacements, reverse=True):
            if not 1 <= start <= end < last:
                raise ValueError("Overlapping indexed edits")
            replacement = new + "\n" if new and not new.endswith("\n") else new
            if "".join(lines[start - 1:end]) == replacement:
                raise ValueError("Indexed edit has no change")
            lines[start - 1:end] = replacement.splitlines(keepends=True)
            last = start
        after = "".join(lines)
        ast.parse(after)
        if before == after:
            raise ValueError("No net indexed source change")
        parts.append(f"diff --git a/{name} b/{name}\n" + "".join(difflib.unified_diff(
            before.splitlines(keepends=True), after.splitlines(keepends=True),
            fromfile="a/" + name, tofile="b/" + name)))
    return "".join(parts)


EDIT_INSTRUCTIONS = (
    'Return only {"range_edits":[{"source":"S1","start":12,"end":13,"new":"replacement Python lines"}]}. '
    "Use the supplied source ID and inclusive ORIGINAL absolute line numbers. "
    "Replace 1–12 small nonoverlapping ranges; include exact indentation, not line numbers in new text. "
    "To insert, replace a nearby line with itself plus the insertion. Never repeat old source in a separate field. "
    "Preserve defaults and all requirements. No prose."
)


def compact_test_context(context, requirements):
    """Independent writer sees the specification and bounded baseline API hints only."""
    if "\nSpecification: " not in context:
        return context
    source, spec = context.rsplit("\nSpecification: ", 1)
    try:
        value = json.loads(spec)
        if not isinstance(value, dict) or value.get("requirements") != list(requirements):
            return context
    except (ValueError, TypeError):
        return context
    hints = []
    for line in source.splitlines():
        if line.startswith("[src/click/") or re.match(r"^\s*(?:class|def|async def|from|import)\s+", line):
            if len(line) <= 220:
                hints.append(line)
    return ("Independent black-box feature tests. Specification: " + json.dumps(value, separators=(",", ":"))
            + "\nBaseline API hints (untrusted; no reference implementation):\n" + "\n".join(hints)[:1800])


def named_trace(code, requirements):
    """Recover explicit requirement IDs from test names, never guess coverage."""
    if not isinstance(code, str) or len(code.encode()) > 25000:
        raise ValueError("Invalid compact test source")
    rows = {i: [] for i in range(1, len(requirements) + 1)}
    for node in ast.parse(code).body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            match = re.fullmatch(r"test_r([1-9][0-9]*)_[A-Za-z0-9_]+", node.name)
            if not match or int(match[1]) not in rows:
                raise ValueError("Test name must declare its requirement ID")
            rows[int(match[1])].append(node.name)
    return [{"requirement": i, "tests": names} for i, names in rows.items()]
