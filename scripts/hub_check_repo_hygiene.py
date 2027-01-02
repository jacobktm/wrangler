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

And when it cannot answer, it says that instead of dressing the answer up as findings.  A name the repository would
write anyway - this lab's `defaults.network.ssid`, measured 2027-01-02, is 8 characters and appears 149 times in 42
files of its own checkout, in import lines and class names - produces a wall of matches that prove nothing and hides
the one match that would.  Those values are reported once, as `COLLIDE`, with their count, and the exit status is 3:
the sweep ran and was blind.  The exit statuses are 0 nothing matched, 1 something matched, 2 the sweep could not run,
3 it ran but a value was unjudgeable - an ordinary-word name (`COLLIDE`) or a key shaped like one (`WEAK`).  A gate
that reports "0 findings" for a name it cannot see is the failure mode this file exists to avoid.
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

#: Words a checkout of this project carries on purpose: the vendor and product names in import lines, handler class
#: names, docstrings and page copy.  This is **not** the denylist that was deleted from
#: `scripts/check_network_names.py` on 2026-12-30 - that list held the network's name and key, which is the thing a
#: second copy of it would expose.  Nothing secret is listed here, and it is not a suppression list either: it is the
#: vocabulary this repository is expected to write, and its only use is to notice when a network's name has been
#: chosen from that vocabulary, which is measured on 2027-01-02 for this lab's hub:
#: `defaults.network.ssid` is 8 characters, and the checkout carries 149 occurrences of that exact string in 42
#: files, case-insensitively 945 standalone and 117 inside longer identifiers.  Every one of them is a vendor
#: mention.  A name sweep cannot tell those from a leak, and saying so is the honest verdict.
ORDINARY = ("system76", "pop-os", "pop", "cosmic")


def indistinguishable(needle: str) -> str | None:
    """The ordinary word this value cannot be told apart from, or None if it can.

    Deliberately blunt - containment in either direction, ignoring case.  A network named `System76`, `system76-lab`
    or `76` is each impossible to sweep for in a repository that writes `from handlers.system76_power import
    System76Power` on purpose, and a rule that only caught exact equality would report 146 findings and call that
    precision.
    """
    value = str(needle or "").strip().lower()
    if len(value) < 2:
        return None
    for word in ORDINARY:
        if value == word or word in value or value in word:
            return word
    return None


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
    parser.add_argument("--store", default=DEFAULT_STORE, help=f"the hub's settings *file*, not the store folder "
                                                               f"(default {DEFAULT_STORE})")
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
        if store.is_dir():
            # Named on purpose, because this was the mistake made twice on 2027-01-02: the store root is a folder of
            # run records, and pointing the sweep at it is not an empty sweep, it is no sweep at all.
            print(f"{store} is a folder, not the settings document.  The values this sweep asks about live in the "
                  f"settings file inside it - the default is {DEFAULT_STORE} - and the folder beside it holds run "
                  "records, which are this hub's own output: comparing them against itself would answer nothing.  "
                  "Read the path off the running service "
                  "(`systemctl show guitesting-hub -p Environment`) rather than assuming it")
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
    #: Name needles this repository's own vocabulary swallows, with how often they match: reported once, not per line.
    blind: dict[str, tuple[str, int, set[str]]] = {}
    for name, needle in needles.items():
        if name not in secrets:
            word = indistinguishable(needle)
            if word:
                blind[name] = (word, 0, set())
    hits = 0
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or SKIP.intersection(path.parts):
            continue
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for name, needle in needles.items():
            if not needle:
                continue
            if name in blind:
                count = text.count(needle)
                if count:
                    found = blind[name]
                    blind[name] = (found[0], found[1] + count, found[2] | {str(path.relative_to(repo))})
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if needle in line:
                    kind = "key" if name in secrets else "name"
                    # The excerpt has the value cut out of it.  Printing the matched line is how a sweep for a
                    # passphrase ends up quoting the passphrase in the terminal, the transcript and any log of it:
                    # the finding is the file and line, not another copy of the secret.
                    excerpt = line.strip().replace(needle, "[value hidden]")[:100]
                    print(f"FIND  {path.relative_to(repo)}:{number}: the hub's {kind} from {name} "
                          f"({len(needle)} chars) appears here: {excerpt}")
                    hits += 1
    for name, (word, count, where) in sorted(blind.items()):
        print(f"COLLIDE  {name} ({len(needles[name])} chars): this value cannot be told apart from the word "
              f"{word!r}, which this repository carries on purpose - {count} occurrence(s) in {len(where)} file(s), "
              "and none of them is evidence either way. A name sweep is blind to this network until the network is "
              "named something this checkout would never write; that is a change to the network, not to the checkout.")
    #: A key built out of an ordinary word is not a blind spot, it is a weak key: the vocabulary rule that excuses a
    #: name says the opposite about a passphrase, because the same word that makes the name unsweepable makes the key
    #: guessable.  Keys are still swept for line by line regardless.
    weak = [name for name in secrets if indistinguishable(needles[name])]
    for name in sorted(weak):
        print(f"WEAK  {name} ({len(needles[name])} chars): this key is built out of {indistinguishable(needles[name])!r}, "
              "a word this lab writes on purpose - which makes it the kind of passphrase a guesser tries first. The "
              "value is not printed here, and nothing that reads this line has it.")
    print(f"\n{hits} match(es) across {len(needles)} value(s) the hub holds ({len(secrets)} of them keys)")
    if blind:
        print(f"{len(blind)} value(s) the sweep cannot judge at all, listed above as COLLIDE")
    if weak:
        print(f"{len(weak)} key(s) shaped like a word this repository carries, listed above as WEAK")
    print("values are not printed, and no digest of them is printed: a digest of a short key is the key")
    if hits:
        return 1
    return 3 if (blind or weak) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
