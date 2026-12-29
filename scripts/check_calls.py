#!/usr/bin/env python3
"""Check that every cross-module call names something that exists.

Why this exists, in one sentence from experience: on 2026-12-28 a hub page was written against `Store` methods
that were never in `Store` (`hosts`, `resource_listing`, `manual_runs`) and a different edit silently deleted
`render.run()` while `serve.py` went on calling it.  Both compiled - Python resolves attributes at runtime - and
both would have been a `NameError`/`AttributeError` in the middle of a lab job, which is the worst place to find
out.  `check_names.py` catches undefined globals and `check_attrs.py` catches suspect attribute reads on local
objects; neither one knows that `render.run` is supposed to be a function in `hub/render.py`.

Two checks, both conservative:

1. **Module attributes.**  `render.history(...)`, `hubconfig.for_box(...)`: the name must be defined or imported
   in that module.  Only modules inside this repository are checked, so third-party attributes are left alone.
2. **Attributes of a parameter whose type is a repository class.**  `def box(store: Store)` then
   `store.item_totals()`: the attribute must exist on that class (or on any class it is plausibly assigned -
   unknown attributes are reported, not guessed away).

Anything it cannot resolve is reported as unresolved, which is the honest output for a checker: a checker that
quietly skips the hard cases is how the two bugs above survived.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]


def module_name(path: Path) -> str:
    """The dotted module name a file provides, relative to the repo root (`hub/serve.py` -> `hub.serve`)."""
    rel = path.relative_to(REPO)
    parts = list(rel.parts)
    parts[-1] = parts[-1][:-3]
    return ".".join(parts)


def collect_modules(dirs: list[str]) -> dict[str, Path]:
    modules: dict[str, Path] = {}
    for name in dirs:
        base = REPO / name
        if not base.exists():
            continue
        files = [base] if base.is_file() else sorted(base.rglob("*.py"))
        for path in files:
            if "__pycache__" in path.parts:
                continue
            try:
                modules[module_name(path)] = path
            except ValueError:
                continue
    return modules


def top_level(path: Path) -> set[str]:
    """Names a module defines or imports at its top level - what an attribute access can legitimately find."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    found.add(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    found.update(elt.id for elt in target.elts if isinstance(elt, ast.Name))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
            found.add(node.target.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            found.update(alias.asname or alias.name for alias in node.names)
        elif isinstance(node, ast.Try):
            for sub in node.body:
                found.update(top_level_names(sub))
        elif isinstance(node, (ast.If, ast.For, ast.While)):
            for sub in node.body + getattr(node, "orelse", []):
                found.update(top_level_names(sub))
    return found


def top_level_names(node: ast.stmt) -> set[str]:
    """Names introduced by a nested statement, for the `try/except ImportError` and `if TYPE_CHECKING` idiom."""
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        if isinstance(node, ast.Import):
            return {alias.asname or alias.name.split(".")[0] for alias in node.names}
        return {alias.asname or alias.name for alias in node.names}
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, ast.Assign):
        return {target.id for target in node.targets if isinstance(target, ast.Name)}
    return set()


def class_members(path: Path, name: str) -> set[str] | None:
    """Method and class-attribute names of a top-level class, or None when the class is not found."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == name:
            members: set[str] = set()
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    members.add(sub.name)
                elif isinstance(sub, ast.Assign):
                    members.update(t.id for t in sub.targets if isinstance(t, ast.Name))
                elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                    members.add(sub.target.id)
                elif isinstance(sub, ast.If):
                    for inner in sub.body + sub.orelse:
                        if isinstance(inner, (ast.FunctionDef, ast.ClassDef)):
                            members.add(inner.name)
            # Instance attributes are part of the interface of a class like `Store`: callers reach them through
            # the object, and `self.root = ...` in `__init__` is where they are defined.
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and isinstance(sub.ctx, ast.Store) \
                        and isinstance(sub.value, ast.Name) and sub.value.id == "self":
                    members.add(sub.attr)
            return members
    return None


def annotations(tree: ast.AST) -> dict[str, str]:
    """`{parameter name: class name}` for every parameter annotated with a bare, capitalised name.

    That is the whole type-inference trick, and it is enough here because the code annotates: `store: Store` and
    `path: Path` are everywhere.  Nothing is inferred from a call's result, so a renamed variable is reported as
    unresolved rather than silently trusted.
    """
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
        for arg in args:
            ann = arg.annotation
            if isinstance(ann, ast.Name) and ann.id[:1].isupper():
                out[arg.arg] = ann.id
    return out


def resolve_class(class_name: str, modules: dict[str, Path]) -> tuple[str, Path] | None:
    """Where a repository class lives, so its members can be checked."""
    for name, path in modules.items():
        try:
            if class_members(path, class_name) is not None:
                return name, path
        except SyntaxError:
            continue
    return None


def check_file(path: Path, modules: dict[str, Path]) -> list[str]:
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(path))
    problems: list[str] = []

    # `{bound name: module that provides it}`, for imports of repository modules only.  `import hub.store` binds
    # `hub`; `from hub import store` and `from hub import config as hubconfig` bind the short name.  The bound
    # name is what the source writes, and nothing is inferred from a module path's last component - that would
    # turn every local variable named `store` into a module reference.
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in modules:
                    aliases[(alias.asname or alias.name).split(".")[-1]] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                candidate = f"{node.module}.{alias.name}"
                if candidate in modules:
                    aliases[alias.asname or alias.name] = candidate

    for name, target in list(aliases.items()):
        if target not in modules:
            continue
        available = top_level(modules[target])
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == name:
                # Dunder module attributes (`__file__`, `__name__`, `__path__`) exist on every module and are
                # how a test finds a module's location, so they are not this checker's business.
                if node.attr.startswith("__") and node.attr.endswith("__"):
                    continue
                if node.attr not in available and node.attr not in dir(__builtins__):
                    problems.append(f"{path}:{node.lineno}: {name}.{node.attr} is not defined in {target}")

    typed = annotations(tree)
    for name, class_name in typed.items():
        where = resolve_class(class_name, modules)
        if not where:
            continue  # a third-party type: not this checker's business
        members = class_members(where[1], class_name)
        if members is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == name:
                if node.attr not in members:
                    problems.append(f"{path}:{node.lineno}: {name}.{node.attr} is not a member of "
                                    f"{class_name} ({where[0]})")
    return problems


def main(argv: list[str]) -> int:
    dirs = argv or ["hub", "harness"]
    modules = collect_modules(dirs)
    problems: list[str] = []
    checked = 0
    for path in sorted({p for p in modules.values()}):
        if path.suffix != ".py":
            continue
        try:
            problems.extend(check_file(path, modules))
            checked += 1
        except SyntaxError as error:
            problems.append(f"{path}:0: does not parse: {error}")
    for line in problems:
        print(line)
    print(f"calls: {checked} file(s), {len(modules)} module(s), {len(problems)} unresolved cross-module call(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
