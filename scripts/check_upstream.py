#!/usr/bin/env python3
"""Report whether the vendored checklist copies still match upstream.

The copies in `docs/upstream/` are checked in so a run can name the checklist revision it was measured against
offline, and so a diff of the contract is reviewable in a pull request.  The cost of a copy is that it can go stale,
and a stale copy means every report that cites it speaks about a checklist that no longer exists.

This reports; it does not adopt.  When upstream moves, a person should decide - because every run in the store was
measured against the old text, and quietly re-pointing the checklist at a new revision would make those verdicts
look like they were collected against the new one.

usage: python3 scripts/check_upstream.py            # report
       python3 scripts/check_upstream.py --refresh   # write the new copies, and fail so nothing else continues
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hub import checklist_doc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - the URLs are this file's own constants
        return response.read().decode("utf-8")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--refresh", action="store_true",
                        help="write the upstream text into the vendored copies instead of only reporting")
    arguments = parser.parse_args(argv)
    stale: list[str] = []
    for suite, meta in checklist_doc.UPSTREAM.items():
        path = ROOT / meta["copy"]
        try:
            live = fetch(meta["url"])
        except Exception as error:                                    # noqa: BLE001 - unreachable is a state
            print(f"{suite}: could not reach upstream ({error}); the copy in {meta['copy']} stands, "
                  "and this run says nothing about whether it is current")
            continue
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if live == current:
            print(f"{suite}: current - {meta['copy']} matches upstream ({checklist_doc.digest(live)})")
            continue
        before, after = checklist_doc.parse(current), checklist_doc.parse(live)
        print(f"{suite}: OUT OF DATE - {meta['copy']} has {len(before)} checkbox lines, upstream has {len(after)}")
        for line in after:
            if line.text not in {item.text for item in before}:
                print(f"  upstream added: {line.text!r}")
        for line in before:
            if line.text not in {item.text for item in after}:
                print(f"  upstream removed: {line.text!r}")
        stale.append(suite)
        if arguments.refresh:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(live, encoding="utf-8")
            print(f"  wrote {meta['copy']}")
    if stale:
        print("\nEvery run in the store was measured against the copy that was in the tree when it ran. Regenerating"
              "\nthe copy does not re-measure them: re-run `python3 scripts/checklist_join.py`, review the manifests,"
              "\nand treat reports citing the old digest as history, not as the current contract.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
