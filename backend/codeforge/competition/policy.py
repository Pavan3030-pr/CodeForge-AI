"""Conservative static guardrails; not a security sandbox."""
import ast
from collections import Counter

TEST_IMPORTS={"click","pytest","unittest","typing","collections","functools","itertools","math",
              "decimal","enum","datetime","re","json","string","textwrap","operator","dataclasses",
              "contextlib","io","shlex"}
SENSITIVE_IMPORTS={"os","sys","subprocess","socket","ctypes","pickle","marshal","importlib",
                   "builtins","urllib","requests","httpx","http","ftplib","ssl","multiprocessing","pty"}
SENSITIVE_CALLS={"eval","exec","compile","open","__import__","breakpoint","globals","locals","vars",
                 "os.system","os.popen","subprocess.run","subprocess.Popen","socket.socket","os.execv",
                 "os.execve","os.spawnv","os.fork","os.kill","os.remove","os.unlink",
                 "os.chmod","os.chown","os.getenv","os.putenv","os.environ.get",
                 "sys.exit","sys.settrace","sys.setprofile","importlib.import_module",
                 "pathlib.Path.write_text","pathlib.Path.write_bytes","shutil.rmtree"}

def dotted(node):
    if isinstance(node,ast.Name):
        return node.id
    if isinstance(node,ast.Attribute):
        return dotted(node.value)+"."+node.attr
    return ""

def imports(tree):
    for node in ast.walk(tree):
        if isinstance(node,ast.Import):
            yield from (a.name.split(".")[0] for a in node.names)
        elif isinstance(node,ast.ImportFrom) and node.module and node.level==0:
            yield node.module.split(".")[0]

def check_feature_source(code):
    if not isinstance(code,str) or len(code.encode())>25000:
        raise ValueError("Feature test source exceeds limit")
    tree=ast.parse(code)
    if any(name not in TEST_IMPORTS for name in imports(tree)):
        raise ValueError("Feature tests import an unsupported module")
    for n in tree.body:
        if isinstance(n,(ast.Import,ast.ImportFrom,ast.FunctionDef)):
            continue
        if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str):
            continue
        if isinstance(n,(ast.Assign,ast.AnnAssign)):
            try:
                ast.literal_eval(n.value)
                continue
            except (ValueError,TypeError):
                pass
        raise ValueError("Feature tests must not execute arbitrary module-level code")
    for node in ast.walk(tree):
        if isinstance(node,ast.Attribute) and node.attr.startswith("__"):
            raise ValueError("Feature tests may not manipulate Python internals")
        if isinstance(node,ast.FunctionDef) and (node.name.startswith("pytest_") or node.name in {"setup_module","teardown_module","setup_function","teardown_function"}):
            raise ValueError("Feature tests may not replace pytest lifecycle hooks")
        if isinstance(node,ast.Call):
            call=dotted(node.func)
            if (call in SENSITIVE_CALLS or call in {"setattr","delattr","getattr","pytest.skip","pytest.xfail","pytest.exit","pytest.main"}
                or call.endswith((".write_text",".write_bytes",".unlink",".rmdir",".chmod",".setenv",".delenv"))):
                raise ValueError("Feature test attempts prohibited runtime manipulation")
    for fn in (n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name.startswith("test_")):
        if not any(isinstance(n,ast.Assert) or isinstance(n,ast.Call) and dotted(n.func) in {"pytest.raises","pytest.warns"} for n in ast.walk(fn)):
            raise ValueError("Each feature test needs a behavioral assertion")
    return tree

def sensitive_surface(code):
    tree=ast.parse(code)
    result=Counter("import:"+n for n in imports(tree) if n in SENSITIVE_IMPORTS)
    result.update("call:"+dotted(n.func) for n in ast.walk(tree)
                  if isinstance(n,ast.Call) and dotted(n.func) in SENSITIVE_CALLS)
    return result

def check_source_change(before,after):
    if sensitive_surface(after)-sensitive_surface(before):
        raise ValueError("Patch introduces sensitive execution, I/O or import capabilities")
