#!/usr/bin/env python3
"""Every `finalize(status=...)` call must use a status the artifact store accepts.

Measured on a lab box, 2026-12-29: `probes/sound_device_profiles.py` called `artifacts.finalize(status="ok")` -
a word the store has never recognised - and the probe died *after* printing its whole measurement:

    harness/artifacts.store.ArtifactError: invalid run status: 'ok'

The geography of item 22 survived only because the print came first.  `check_names.py`, `check_attrs.py` and
`check_calls.py` are all silent on this: `finalize` exists, `status` is a real keyword, and the value is a plain
string literal.  So this gate looks at the **value**, and it reads the accepted set out of
`harness/artifacts/manifest.py` rather than restating it, so the gate cannot drift from the store it polices.

A status that comes from a variable (the session-wide `run_status` in `conftest.py`) is not judged: this gate
catches invented words written at the call site, not derived values.

    python3 scripts/check_finalize_statuses.py [ROOT]
"""
from __future__ import annotations

import ast
import pathlib
import sys

DEFAULT_TARGETS = ("hub", "harness", "workflows", "tests", "probes", "scripts")


def accepted_statuses(root: pathlib.Path) -> set[str]:
    """The statuses `RunArtifacts.finalize` will accept, read from the store's own AST.

    `finalize` raises unless the normalised status is in `{STATUS_PASSED, STATUS_FAILED, STATUS_UNKNOWN}` (the
    file's own literals), so those constants are parsed rather than assumed.  If the store's check cannot be
    found, this returns an empty set and the caller reports that loudly - a gate that silently accepts
    everything is the failure mode this file exists to prevent.
    """
    path = root / "harness" / "artifacts" / "manifest.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = str(node.value.value)
    want = {"STATUS_PASSED", "STATUS_FAILED", "STATUS_UNKNOWN"}
    if not want <= names.keys():
        return set()
    return {names[name] for name in want}


def _literal_keyword(call: ast.Call, keyword: str):
    """The string literal passed as `keyword=`, or None when it is not a literal."""
    for kw in call.keywords:
        if kw.arg == keyword and isinstance(kw.value, ast.Constant):
            return str(kw.value.value)
    return None


def check(root: pathlib.Path, targets: tuple[str, ...], accepted: set[str]) -> list[str]:
    found: list[str] = []
    for relative in targets:
        base = root / relative
        files = [base] if base.is_file() else sorted(base.rglob("*.py")) if base.is_dir() else []
        for path in files:
            if "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "finalize"):
                    continue
                status = _literal_keyword(node, "status")
                if status is None:
                    continue
                if status.strip().lower() not in accepted:
                    found.append(f"{path.relative_to(root)}:{node.lineno}: finalize(status={status!r}) is not a "
                                 f"status the store accepts ({', '.join(sorted(accepted))})")
    return found


def main(argv: list[str]) -> int:
    root = pathlib.Path(argv[1] if len(argv) > 1 else ".").resolve()
    accepted = accepted_statuses(root)
    if not accepted:
        print("check_finalize_statuses: CANNOT READ the accepted statuses from "
              "harness/artifacts/manifest.py - fix this checker before trusting it")
        return 1
    found = check(root, DEFAULT_TARGETS, accepted)
    for line in found:
        print(line)
    if found:
        print(f"check_finalize_statuses: {len(found)} invented status(es); the store accepts "
              f"{', '.join(sorted(accepted))}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
