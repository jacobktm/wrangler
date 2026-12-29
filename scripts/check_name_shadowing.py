#!/usr/bin/env python3
"""Fail when a name is defined twice in one scope - the bug class `py_compile` cannot see.

On 2026-12-29 a per-item build cell was added to `hub/render.py` under a name the run page already used.  Python
binds the second definition over the first at import time, so the run page quietly lost its "this run predates the
hub naming a build" sentence and its verdict badges while every unrelated test stayed green.  Nothing in the normal
toolchain objects: the code compiles, both names resolve, and the shadow is invisible until a page reads wrong.

A decorated redefinition is allowed, because that is what a `@property`/setter pair or an `@overload` stack *is*.

Static only: it reads files.  Run it from `hooks/pre-commit` or as a check on its own.
"""
from __future__ import annotations

import argparse
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIRECTORIES = ("hub", "probes", "scripts")


def duplicates_in(tree: ast.AST) -> list[str]:
    """Names bound more than once by an undecorated def/class in the same scope."""
    found: list[str] = []
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        plain: set[str] = set()
        for statement in body:
            if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if statement.decorator_list:
                continue
            if statement.name in plain:
                found.append(f"{type(statement).__name__} {statement.name!r} defined twice")
            plain.add(statement.name)
    return found


def modules(root: pathlib.Path = ROOT, targets: tuple[str, ...] = ()) -> list[pathlib.Path]:
    """The `.py` files to read: the app's own directories, or whatever the caller names."""
    if targets:
        found = []
        for name in targets:
            path = (root / name) if not pathlib.Path(name).is_absolute() else pathlib.Path(name)
            if path.is_dir():
                found.extend(path.glob("*.py"))
            elif path.suffix == ".py":
                found.append(path)
        return sorted(found)
    return sorted(path for name in DIRECTORIES for path in (root / name).glob("*.py"))


def check(root: pathlib.Path = ROOT, targets: tuple[str, ...] = ()) -> list[str]:
    problems = []
    for path in modules(root, targets):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for problem in duplicates_in(tree):
            problems.append(f"{path.relative_to(root)}: {problem}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="report names defined twice in one scope")
    parser.add_argument("targets", nargs="*", help="directories or files to read "
                                                  f"(default: {', '.join(DIRECTORIES)})")
    args = parser.parse_args(argv)
    found = check(ROOT, tuple(args.targets))
    if found:
        print("name shadowing:")
        for problem in found:
            print(f"  {problem}")
        return 1
    print(f"check_name_shadowing: OK - {len(modules(ROOT, tuple(args.targets)))} module(s), "
          "no name defined twice")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
