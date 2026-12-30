"""Conservative, dependency-free Python source index. Never imports scanned code."""
from __future__ import annotations
import ast
import hashlib
import json
import os
import re
import tokenize
import time
from collections import defaultdict
from pathlib import Path

SCHEMA = "code-observatory/1"
MAX_SOURCE = 64_000_000
MAX_FILE = 2_000_000
MAX_FILES = 8000
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
             "virtualenv", "site-packages", "dist", "build", ".tox", ".nox", ".mypy_cache",
             ".pytest_cache", ".ruff_cache", "vendor", "third_party"}
DEF_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

def source_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def qualified_module(path):
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)

def fmt(node):
    try:
        return ast.unparse(node)[:500]
    except (RecursionError, ValueError):
        return type(node).__name__

def absolute_import(module, level, file_module, package):
    if not level:
        return module or ""
    parts = (file_module if package else file_module.rpartition(".")[0]).split(".")
    if parts == [""]:
        parts = []
    if level > len(parts):
        return None
    parts = parts[:len(parts)-level+1]
    if module:
        parts += module.split(".")
    return ".".join(parts)

class Scope:
    def __init__(self, node, path, qual, parent, symbol=None):
        self.node, self.path, self.qual, self.parent, self.symbol = node, path, qual, parent, symbol
        self.bindings = defaultdict(list)
        self.special = set()
        self.wildcard = False
        self.events = defaultdict(list)
        self.call_nodes = []

    def bind(self, name, kind, value=None):
        self.bindings[name].append((kind, value))

    def event(self, name, line, kind):
        if self.symbol is not None:
            self.events[name].append({"l": line, "k": kind})

class Module:
    def __init__(self, path, text, tree):
        self.path, self.text, self.tree = path, text, tree
        self.module, self.package = qualified_module(path), Path(path).name == "__init__.py"
        self.scope = Scope(tree, path, "", None)
        self.scopes = [self.scope]
        self.records, self.imports = [], []
        self.id_counts = defaultdict(int)

    def define(self, node, parent):
        name = node.name
        q = ".".join((parent.qual, name)) if parent.qual else name
        self.id_counts[q] += 1
        id_ = self.path + "#" + q
        if self.id_counts[q] > 1:
            id_ += f"~{self.id_counts[q]}"
        decorators = getattr(node, "decorator_list", [])
        a = min([node.lineno] + [d.lineno for d in decorators])
        rec = {"id": id_, "n": name, "q": q,
               "k": "class" if isinstance(node, ast.ClassDef) else "function",
               "a": a, "b": node.end_lineno, "v": {}, "calls": []}
        scope = Scope(node, self.path, q, parent, rec)
        self.scopes.append(scope)
        self.records.append(rec)
        return scope

class Scan(ast.NodeVisitor):
    def __init__(self, module, scope, module_paths, conditional=False):
        self.module, self.scope, self.module_paths, self.conditional = module, scope, module_paths, conditional

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.scope.event(node.id, node.lineno, "read")
        elif isinstance(node.ctx, (ast.Store, ast.Del)):
            self.scope.event(node.id, node.lineno, "write")
            self.scope.bind(node.id, "unknown")

    def visit_AugAssign(self, node):
        if isinstance(node.target, ast.Name):
            self.scope.event(node.target.id, node.target.lineno, "read")
        self.generic_visit(node)

    def visit_Global(self, node):
        self.scope.special.update(node.names)

    visit_Nonlocal = visit_Global

    def visit_Attribute(self, node):
        self.generic_visit(node)
        # A write through an imported module alias may invalidate its attributes.
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            base = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                self.scope.bind(base.id, "unknown")

    def _definition(self, node):
        child = self.module.define(node, self.scope)
        # Definition may be rebound by a decorator (including class decorators).
        # Conditional definitions may not execute; never assign a definite static target.
        ambiguous = self.conditional or bool(node.decorator_list)
        self.scope.bind(node.name, "unknown" if ambiguous else "def", child.symbol["id"])
        self.scope.event(node.name, node.lineno, "write")
        # defaults/decorators/bases are evaluated in the enclosing scope.
        for dec in node.decorator_list:
            self.visit(dec)
        if isinstance(node, ast.ClassDef):
            for item in node.bases + [kw.value for kw in node.keywords]:
                self.visit(item)
        else:
            for item in node.args.defaults + [x for x in node.args.kw_defaults if x]:
                self.visit(item)
            for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs + [x for x in (node.args.vararg, node.args.kwarg) if x]:
                child.bind(arg.arg, "unknown")
                child.event(arg.arg, arg.lineno, "arg")
                if arg.annotation:
                    self.visit(arg.annotation)
            if node.returns:
                self.visit(node.returns)
        visitor = Scan(self.module, child, self.module_paths)
        for statement in node.body:
            visitor.visit(statement)

    visit_FunctionDef = _definition
    visit_AsyncFunctionDef = _definition
    visit_ClassDef = _definition

    def visit_Call(self, node):
        self.scope.call_nodes.append(node)
        self.generic_visit(node)

    def visit_Import(self, node):
        for ali in node.names:
            self.module.imports.append({"l": node.lineno, "n": ali.name, "t": self.module_paths.get(ali.name)})
            # Bare 'import pkg.mod' binds pkg; 'import pkg.mod as alias' binds pkg.mod.
            local = ali.asname or ali.name.split(".")[0]
            root = ali.name if ali.asname else local
            value = ali.name if ali.asname else ali.name  # only known imported submodule, not arbitrary pkg.other
            self.scope.bind(local, "unknown" if self.conditional else "module", (root, value))
            self.scope.event(local, node.lineno, "write")

    def visit_ImportFrom(self, node):
        target = absolute_import(node.module, node.level, self.module.module, self.module.package)
        label = "." * node.level + (node.module or "")
        for ali in node.names:
            child = (target + "." + ali.name) if target else ali.name
            # Import-from could refer to an attribute in the package, or a submodule.
            self.module.imports.append({"l": node.lineno, "n": label + " : " + ali.name,
                                        "t": self.module_paths.get(target) or self.module_paths.get(child)})
            if ali.name == "*":
                self.scope.wildcard = True
                continue
            local = ali.asname or ali.name
            self.scope.bind(local, "unknown" if self.conditional or target is None else "from", (target, ali.name))
            self.scope.event(local, node.lineno, "write")

    def visit_ExceptHandler(self, node):
        if node.name:
            self.scope.bind(node.name, "unknown")
            self.scope.event(node.name, node.lineno, "write")
        self._conditional_body(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.scope.bind(node.name, "unknown")
            self.scope.event(node.name, node.lineno, "write")
        self.generic_visit(node)

    def visit_MatchStar(self, node):
        if node.name:
            self.scope.bind(node.name, "unknown")
            self.scope.event(node.name, node.lineno, "write")

    def visit_MatchMapping(self, node):
        if node.rest:
            self.scope.bind(node.rest, "unknown")
            self.scope.event(node.rest, node.lineno, "write")
        self.generic_visit(node)

    def visit_Lambda(self, node):
        # No function symbol for lambdas; default expressions still run in outer scope.
        for item in node.args.defaults + [x for x in node.args.kw_defaults if x]:
            self.visit(item)

    def visit_ListComp(self, node):
        # Comprehensions carry their own scope; indexing inside as outer scope can invent edges.
        # The outer iterable is evaluated in the containing scope.
        if node.generators:
            self.visit(node.generators[0].iter)
        # Walrus assignment can escape the comprehension and shadow module names.
        for inner in ast.walk(node):
            if isinstance(inner, ast.NamedExpr) and isinstance(inner.target, ast.Name):
                self.scope.bind(inner.target.id, "unknown")
                self.scope.event(inner.target.id, inner.target.lineno, "write")

    visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_ListComp

    def _conditional_body(self, node):
        old = self.conditional
        self.conditional = True
        try:
            self.generic_visit(node)
        finally:
            self.conditional = old

    visit_If = visit_For = visit_AsyncFor = visit_While = visit_Try = visit_TryStar = visit_With = visit_AsyncWith = visit_Match = _conditional_body

def binding(scope, name):
    """Conservative lexical candidate; class namespaces are not function closures."""
    cursor = scope
    while cursor:
        if name in cursor.special or cursor.wildcard:
            return None
        records = cursor.bindings.get(name)
        if records is not None:
            return records[0] if len(records) == 1 and records[0][0] != "unknown" else None
        next_ = cursor.parent
        while next_ and isinstance(next_.node, ast.ClassDef):
            next_ = next_.parent
        cursor = next_
    return None

def exported_def(modules, module, name):
    src = modules.get(module)
    if src is None or src.scope.wildcard or name in src.scope.special:
        return None
    entries = src.scope.bindings.get(name, [])
    if len(entries) == 1 and entries[0][0] == "def":
        return entries[0][1]
    return None

def resolve(scope, node, modules):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.reverse()
    entry = binding(scope, node.id)
    if not entry:
        return None
    kind, value = entry
    if kind == "def" and not parts:
        return value
    if kind == "from":
        base, item = value
        if not parts:
            return exported_def(modules, base, item)
        if len(parts) == 1:
            parent = modules.get(base)
            # If the package explicitly defines the imported name, do not confuse it with a child module.
            if parent and (parent.scope.wildcard or item in parent.scope.bindings):
                return None
            return exported_def(modules, (base + "." + item) if base else item, parts[0])
    if kind == "module" and parts:
        root, imported = value
        requested = ".".join([root] + parts[:-1])
        # Only resolve the actual imported module (not arbitrary attributes or adjacent modules).
        if requested == imported:
            return exported_def(modules, requested, parts[-1])
    return None

def index(root, project=None):
    start = time.perf_counter()
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("root must be an existing directory")
    modules, issues, paths = [], [], []
    total, skipped = 0, 0
    def issue(path, line, kind, message):
        issues.append({"path": path, "line": int(line or 1), "kind": kind, "message": str(message)[:600]})
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") and not (Path(base)/d).is_symlink())
        for name in sorted(files):
            if not name.endswith(".py") or name.startswith("."):
                continue
            p = Path(base)/name
            if p.is_symlink():
                continue
            path = p.relative_to(root).as_posix()
            paths.append((path, p))
            if len(paths) > MAX_FILES:
                break
        if len(paths) > MAX_FILES:
            issue(".", 1, "limit", f"Only first {MAX_FILES} Python files are indexed.")
            break
    for rel, p in sorted(paths[:MAX_FILES]):
        try:
            size = p.stat().st_size
            if size > MAX_FILE or total + size > MAX_SOURCE:
                skipped += 1
                issue(rel, 1, "limit", "File omitted by size limit")
                continue
            # tokenize.open honours source encoding declarations; newline normalization is documented.
            with tokenize.open(p) as stream:
                text = stream.read(MAX_FILE + 1)
            if len(text) > MAX_FILE:
                skipped += 1
                issue(rel, 1, "limit", "File omitted by decoded size limit")
                continue
            total += size
        except (OSError, UnicodeError, SyntaxError, LookupError) as exc:
            skipped += 1
            issue(rel, 1, "read", type(exc).__name__)
            continue
        try:
            tree = ast.parse(text, filename=rel)
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            # Preserve inspectable source while excluding invalid AST from edge creation.
            issue(rel, getattr(exc, "lineno", 1), "syntax", getattr(exc, "msg", type(exc).__name__))
            tree = ast.Module(body=[], type_ignores=[])
        modules.append(Module(rel, text, tree))
    candidates = defaultdict(list)
    for m in modules:
        candidates[m.module].append(m)
        if m.module.startswith("src."):
            candidates[m.module[4:]].append(m)
    module_map = {k: rows[0] for k, rows in candidates.items() if len(rows) == 1}
    module_paths = {k: v.path for k, v in module_map.items()}
    for mod in modules:
        try:
            visitor = Scan(mod, mod.scope, module_paths)
            for node in mod.tree.body:
                visitor.visit(node)
        except (RecursionError, ValueError, MemoryError) as exc:
            issue(mod.path, 1, "analysis", "Partial AST indexing: " + type(exc).__name__)
            mod.scopes, mod.records, mod.imports = [Scope(mod.tree, mod.path, "", None)], [], []
            mod.scope = mod.scopes[0]
    calls, resolved, symbols, variable_events, imports = 0, 0, 0, 0, 0
    result = []
    for mod in modules:
        for scope in mod.scopes:
            if not scope.symbol:
                continue
            scope.symbol["v"] = {
                name: sorted(events, key=lambda e: (e["l"], {"arg": 0, "read": 1, "write": 2}[e["k"]]))
                for name, events in sorted(scope.events.items())
            }
            variable_events += sum(map(len, scope.symbol["v"].values()))
            for call in scope.call_nodes:
                target = resolve(scope, call.func, module_map)
                calls += 1
                resolved += int(target is not None)
                scope.symbol["calls"].append({"n": fmt(call.func), "l": call.lineno, "t": target})
        symbols += len(mod.records)
        imports += len(mod.imports)
        result.append({"path": mod.path, "text": mod.text, "sha256": source_sha(mod.text),
                       "symbols": mod.records, "imports": mod.imports})
    return {"schema": SCHEMA, "project": project or root.name, "modules": result, "issues": issues,
            "changes": [], "case": None, "resources": {},
            "meta": {"language": "Python", "parser": "CPython AST", "sourceFiles": len(result),
                     "sourceLines": sum(len(m["text"].splitlines()) for m in result),
                     "sourceBytes": total, "symbols": symbols, "calls": calls, "resolvedCalls": resolved,
                     "imports": imports, "variableEvents": variable_events, "skippedFiles": skipped,
                     "indexMs": round((time.perf_counter()-start)*1000, 2),
                     "limitation": "Lexical static candidates; runtime verification is separate."}}

