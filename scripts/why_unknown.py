#!/usr/bin/env python3
"""Answer "why is this run not `passed`?" from one bundle, without hand-reading `manifest.json`.

The report says `Run status: unknown` and lists unresolved item ids; what it cannot say from its own text is *why* an
item has no verdict - whether the test that wrote it failed on another boot, skipped, or was never attributed to a
test at all.  Those are different findings and I have guessed wrong between them (24.04 bundle
`20261227T024546Z-2edb05`: two `time.*` items had `tests: None`, which is an attribution gap in the harness, not a
product result, and the run status followed from it).

usage: why_unknown.py <bundle>            # defaults to the box's own last-run pointer
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _pointer() -> str | None:
    path = Path.home() / ".local" / "share" / "gui-testing" / "last-run"
    return path.read_text().strip() if path.exists() else None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bundle", nargs="?", default=_pointer(),
                    help="run bundle directory (default: ~/.local/share/gui-testing/last-run)")
    args = ap.parse_args(argv)
    if not args.bundle:
        print("no bundle given and no last-run pointer here", file=sys.stderr)
        return 2
    bundle = Path(args.bundle)
    manifest = json.loads((bundle / "manifest.json").read_text())
    results = (manifest.get("metadata") or {}).get("pytest_results") or {}
    unresolved = (manifest.get("metadata") or {}).get("pytest_unresolved_items") or []
    not_run = (manifest.get("metadata") or {}).get("pytest_not_run") or []
    deselected = (manifest.get("metadata") or {}).get("pytest_deselected") or []

    print(f"bundle: {bundle}")
    print(f"run status: {manifest.get('status')}")
    print(f"outcomes: {len(results)}  not_run: {len(not_run)}  deselected: {len(deselected)}")
    if not_run:
        print("\nNOT RUN (a run cut short - this is what makes a run unknown):")
        for nodeid in not_run:
            print(f"  {nodeid}")

    print("\nitems with no verdict behind them:")
    for entry in manifest.get("tests", []):
        if entry.get("status") not in (None, "unknown"):
            continue
        tests = entry.get("tests")
        item = entry.get("id", "")
        evidence = len(entry.get("evidence") or [])
        if not tests:
            reason = ("UNATTRIBUTED - no pytest item was recorded as writing this evidence, so no verdict can ever "
                      "settle it; a harness gap, not a product one")
        else:
            verdicts = {nodeid: results.get(nodeid, "no verdict in this run") for nodeid in tests}
            reason = "written by " + "; ".join(f"{nodeid.split('::')[-1]}={verdict}"
                                               for nodeid, verdict in verdicts.items())
        print(f"  {item}  [{evidence} evidence]  {reason}")
        if item in unresolved:
            print("      (named in the report's unresolved list)")

    verdicts = {nodeid.split("::")[-1]: verdict for nodeid, verdict in results.items()}
    print("\nthis run's verdicts:")
    for name, verdict in verdicts.items():
        print(f"  {verdict:8s} {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
