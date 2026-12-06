"""Normalize expected-success conversions without changing their assertions.

Only an assignment of a direct public .convert() call immediately followed by
an assertion about the assigned value is eligible. An escaping Click
BadParameter is a behavioral rejection of that expected-success operation.
All unrelated exceptions remain untouched. This is a deterministic test-source
repair, not a verifier modification.
"""
import ast


def normalize_success_conversions(code):
    tree = ast.parse(code)
    if not any(isinstance(n, ast.Import) and any(a.name == "click" and a.asname is None for a in n.names)
               for n in tree.body):
        return code, []
    edits = {}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or not fn.name.startswith("test_"):
            continue
        for parent in ast.walk(fn):
            for _, body in ast.iter_fields(parent):
                if not isinstance(body, list):
                    continue
                for current, following in zip(body, body[1:]):
                    if not (isinstance(current, ast.Assign) and len(current.targets) == 1
                            and isinstance(current.targets[0], ast.Name)
                            and isinstance(current.value, ast.Call)
                            and isinstance(current.value.func, ast.Attribute)
                            and current.value.func.attr == "convert"
                            and isinstance(following, ast.Assert)
                            and any(isinstance(n, ast.Name) and n.id == current.targets[0].id
                                    for n in ast.walk(following.test))
                            and current.lineno == current.end_lineno):
                        continue
                    edits[current.lineno] = fn.name
    lines = code.splitlines(keepends=True)
    for line in sorted(edits, reverse=True):
        original = lines[line-1].rstrip("\r\n")
        indent = original[:len(original)-len(original.lstrip())]
        if "\t" in indent:
            raise ValueError("Unsupported tab indentation")
        lines[line-1:line] = [
            indent + "try:\n",
            "    " + original + "\n",
            indent + "except click.BadParameter as rejection:\n",
            indent + '    raise AssertionError("Expected successful conversion, but input was rejected") from rejection\n',
        ]
    result = "".join(lines)
    ast.parse(result)
    return result, [{"test": edits[n], "original_line": n,
                     "normalization": "expected_success_domain_rejection_to_assertion"}
                    for n in sorted(edits)]
