#!/usr/bin/env python3
"""The structural half of the network-hygiene rule, with no secrets and no network names of its own.

The rule: a network's name and key live only in the hub's running settings; this repository keeps neither.

A first version of this script carried the denylist - the lab's SSIDs and the passphrase's digest - as literals,
which is the leak wearing a detector's costume: a list of forbidden secrets is a copy of them, and it would be
pushed with everything else.  Removed on 2026-12-30 the same day it was written.

So the split is:

* **this script**, offline, holds no value it is looking for.  It asks only structural questions - does a command
  force a radio scan, does a credential-shaped literal appear where a name or key would be used, is there a hex run
  the length of the digests we have already had to delete.  Those findings are printed, and a human reads them;
* **`scripts/hub_check_repo_hygiene.py`** runs **on the hub**, where the settings already live, greps a checkout of
  this repository for the configured name and key, and answers in counts and locations.  The value never leaves the
  hub, and the answer never becomes a file in the repository.

Neither can prove absence for a name it has never seen.  What they can do is make the accident loud.
"""
from __future__ import annotations

import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
SKIP = {".git", "__pycache__", ".venv", "node_modules", ".pytest_cache", "artifacts", "bundles"}

#: A command line that makes NetworkManager re-scan, and so rewrites the list the Wi-Fi card is drawing.  Nothing here
#: may issue one: the card fills in by itself, and the harness's job is to wait and re-read.  Both forms are ones
#: `nmcli` really accepts; prose that merely says "a forced rescan" is not a command, and the word alone is not a
#: finding.
SCAN_FLAGS = re.compile(r"--rescan|\bwifi\s+rescan\b")  # hygiene: allow - this is the rule's own pattern

#: Prose that *names* a flag is not a command: the probe's docstring says "there is no ``--rescan`` here", and that
#: sentence is the rule being stated, not broken.  ReST code spans are removed before the search, which is how this
#: file and its docs mark such mentions; a real command line never wraps its flag in double backticks.
CODE_PROSE = re.compile(r"``[^`]*``")

#: A credential written down: an assignment or a field whose name says key/password/psk/passphrase, given a quoted
#: value of eight characters or more.  This catches the mistake without knowing the value - which is the whole point.
CREDENTIAL_LITERAL = re.compile(r"""["']?(?:psk|wpa[-_]?psk|password|passwd|passphrase|secret)["']?
                                   \s*[:=]\s*(["'][^"']{8,}["'])""", re.VERBOSE | re.I)

#: A hex run of 12 to 64 characters: long enough to be a digest, short enough to be one of a weak passphrase.  We have
#: already had to delete two sha256 prefixes of the lab's key, and a digest of a ten-character password is guessable.
HEX_RUN = re.compile(r"\b[0-9a-f]{12,64}\b")

#: Hex runs that are not digests of anything secret, because they are something else entirely.  They used to be named
#: by their digits - three eight-character fragments in a comment like this one - which was wrong twice: those are the
#: leading segments of **UUIDs** in measured transcripts (a UUID's last segment is itself 12 hex characters, the length
#: this rule looks for), and a detector that hardcodes values is the habit that put a key's digest in a script once.  A
#: fragment of a secret and a fragment of a device UUID cannot be told apart by looking, so the shape is matched
#: instead of remembered.
UUID_SHAPE = re.compile(r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b", re.I)
#: What else says a hex run is a measurement and not a key: the words that name it.  Same list the commit gate uses,
#: so a recorded checksum or a code digest is not rewritten to satisfy one rule and then flagged by the other.
HEX_ALLOW = re.compile(r"90-NM-|uuid|parttype|sgdisk|lsblk|initrd|cmdline|k-[0-9a-f]{8}|sha256|revision|build"
                       r"|commit|abbrev|bundle|code|digest|deploy|tree|modifier|unrecognized|2025-07-24", re.I)

#: A credential literal that announces itself as not real - the same allowance `scripts/check_staged_secrets.py`
#: applies, so the two gates cannot reach opposite verdicts on one line.  Without the real value to compare against,
#: which is not kept here, a fixture can only be recognised by what it says about itself.
SELF_DECLARING = re.compile(r"not.?a.?real|fake|fixture|placeholder|example|dummy|bogus|sample|invalid|wrong|test",
                            re.I)

#: A line that carries a forbidden-looking string on purpose, and says so where a reader can see it.  One spelling for
#: both gates: `scripts/check_staged_secrets.py` already honours this marker, and a second opt-out word would mean a
#: line could be exempt from one check and guilty of the other.
ALLOW = "hygiene: allow"


def files():
    for path in sorted(REPO.rglob("*")):
        if not path.is_file() or SKIP.intersection(path.parts):
            continue
        yield path


def main() -> int:
    bad = 0
    for path in files():
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        rel = path.relative_to(REPO)
        file_allows = ALLOW in "\n".join(text.splitlines()[:40])
        for number, line in enumerate(text.splitlines(), 1):
            if ALLOW in line or file_allows:
                continue
            if SCAN_FLAGS.search(CODE_PROSE.sub("", line)):
                print(f"FIND  {rel}:{number}: a forced radio scan, which rewrites the list the page is drawing: "
                      f"{line.strip()[:110]}")
                bad += 1
            literal = CREDENTIAL_LITERAL.search(line)
            if literal and not SELF_DECLARING.search(literal.group(1)):
                print(f"FIND  {rel}:{number}: a credential literal that does not say it is a fixture: "
                      f"{line.strip()[:110]}")
                bad += 1
            inside_uuid = {run for match in UUID_SHAPE.finditer(line) for run in HEX_RUN.findall(match.group())}
            for run in HEX_RUN.findall(line):
                #: A run of only digits is a number, not a digest - `Unrecognized(72057594037927951)` is a keysym mask
                #: quoted from a measured X11 reply, and the number a later run is compared against.  Same rule, same
                #: reasoning, as `scripts/check_staged_secrets.py`.
                if not re.search(r"[a-f]", run) or HEX_ALLOW.search(line) or run in inside_uuid:
                    continue
                print(f"ASK   {rel}:{number}: a hex run the length of a digest ({len(run)} chars): "
                      f"{line.strip()[:110]}")
                bad += 1
    print(f"\n{bad} finding(s); this script carries no network name and no key, and cannot find a name it has never "
          "seen - run scripts/hub_check_repo_hygiene.py on the hub for that")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
