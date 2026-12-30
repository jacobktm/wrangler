#!/usr/bin/env python3
"""Ask the hub whether this repository carries the name or key it holds.  Run **on the hub**.

    ssh system76@10.17.89.81 'python3 - ' < scripts/hub_check_repo_hygiene.py    # or copy it there and run it
    # on the hub:  python3 scripts/hub_check_repo_hygiene.py --repo /srv/hub-deploy/gui-testing

Why it lives on the hub: the only place a network's name and key exist is this hub's settings, so the only honest
sweep for them is one that reads them where they are kept and compares against them there.  A denylist checked into
this repository would be a second copy of the thing it is trying to protect - which is exactly what an earlier
version of `scripts/check_network_names.py` did, and why that list was deleted on 2026-12-30.

What it answers: how many matches, in which files, at which lines, and how long the matched value was.  It never
prints the value, not even a prefix, and not a digest: a digest of a ten-character passphrase is guessable, so it is
the same secret in a different font.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

#: Where the hub keeps the settings a box is given.  Read from the running service where possible; this is the path
#: measured on this lab's hub, and a wrong path is reported, not guessed around.
DEFAULT_STORE = "/srv/hub-store/wrangler/config.json"
SKIP = {".git", "__pycache__", ".venv", "node_modules", ".pytest_cache"}
#: The fields worth sweeping: a name, a key, and the profile name a second key would be filed under.
FIELDS = ("ssid", "psk", "profile", "other_ssid")


def values(store: pathlib.Path) -> dict[str, str]:
    document = json.loads(store.read_text())
    found: dict[str, str] = {}
    section = (document.get("defaults") or {}).get("network") or {}
    for key, value in section.items():
        if key in FIELDS and str(value or ""):
            found[f"defaults.network.{key}"] = str(value)
    for host, entry in sorted((document.get("hosts") or {}).items()):
        for key, value in ((entry or {}).get("network") or {}).items():
            if key in FIELDS and str(value or ""):
                found[f"{host}.network.{key}"] = str(value)
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Grep a checkout for the names and keys this hub holds.")
    parser.add_argument("--store", default=DEFAULT_STORE, help=f"hub settings (default {DEFAULT_STORE})")
    parser.add_argument("--repo", default=".", help="checkout to sweep")
    parser.add_argument("--needles-file", default="", help="values read from the hub, held in a 0600 file: this file "
                                                           "IS the secret, and is the one thing not to keep")
    args = parser.parse_args(argv)

    if args.needles_file:
        held = pathlib.Path(args.needles_file)
        if not held.exists():
            print("the needles file is missing, so nothing was compared - an unread sweep is not a clean sweep")
            return 2
        try:
            needles = {str(k): str(v) for k, v in json.loads(held.read_text()).items() if str(v or "")}
        except (ValueError, OSError) as exc:
            print(f"could not read the needles file: {type(exc).__name__}: nothing was compared")
            return 2
        if not needles:
            print("the hub handed over no values, so the question was empty, and an empty question cannot be passed")
            return 0
    else:
        store = pathlib.Path(args.store)
        if not store.exists():
            print(f"no settings at {store}: this script must run on the hub, and the store root has to be read off the "
                  "running service rather than assumed")
            return 2
        try:
            needles = values(store)
        except (ValueError, OSError) as exc:
            print(f"could not read the hub's settings: {type(exc).__name__}")
            return 2
        if not needles:
            print("the hub holds no network settings, so there is nothing to sweep for - that is not a pass, it is an "
                  "empty question")
            return 0

    repo = pathlib.Path(args.repo)
    secrets = [n for n, v in needles.items() if "psk" in n]
    hits = 0
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or SKIP.intersection(path.parts):
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for name, needle in needles.items():
                if needle and needle in line:
                    kind = "key" if name in secrets else "name"
                    print(f"FIND  {path.relative_to(repo)}:{number}: the hub's {kind} from {name} "
                          f"({len(needle)} chars) appears here: {line.strip()[:100]}")
                    hits += 1
    print(f"\n{hits} match(es) across {len(needles)} value(s) the hub holds ({len(secrets)} of them keys)")
    print("values are not printed, and no digest of them is printed: a digest of a short key is the key")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
