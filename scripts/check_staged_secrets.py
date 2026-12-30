#!/usr/bin/env python3
"""Refuse a commit that would write a secret, or a network name, into this repository's history.

Why a gate and not a resolution: the same mistake happened three times in one day, in three different costumes.  A
docstring quoting the passphrase "to explain why not to ship it".  A sha256 prefix of that passphrase written into a
table as evidence.  A denylist of forbidden names and digests checked into the very script meant to catch them.  A
resolution is prose; this is a command that fails.

What it checks, on the **staged** content (`git show :path`), so it judges what would be committed rather than what
happens to be in the working tree:

1. **A credential written as a literal** - a quoted value under a name that says password/psk/passphrase/secret.
   Eight characters and up, because that is the length a real one reaches.
2. **A digest-shaped hex run in prose or shipped code** (16-64 hex characters in a `.md`, `.json`, `.sh` or
   test-recorded transcript).  We have already had to delete two sha256 prefixes of the lab's key from docs and
   tests; a digest of a ten-character passphrase *is* that passphrase for anyone willing to try a few thousand
   candidates.
3. **A forced radio scan** (`--rescan`, `wifi rescan`): it rewrites the list the Wi-Fi card is drawing, so nothing
   here may issue one.
4. **The values this hub currently holds**, fetched over ssh from the hub at check time and compared here, never
   stored in this repository.  A denylist of real names would be a copy of them, which is exactly the mistake this
   file is about.  When the hub cannot be reached the check says so and the other three still run: an unread check
   is reported as unread, not as clean.

A line may opt out only by carrying `hygiene: allow` and naming the reason, so an exception is visible in the file
that needs it rather than in this script.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
ALLOW = "hygiene: allow"

#: A credential written down: a field whose name says key/password/psk/passphrase/secret, given a quoted value of
#: eight characters or more.
CREDENTIAL_FIELD = r"""["']?(?:psk|wpa[-_]?psk|password|passwd|passphrase|secret|token)["']?\s*[:=]\s*"""
CREDENTIAL_LITERAL = re.compile(CREDENTIAL_FIELD + r"""["']([^"'\n]{8,})["']""", re.VERBOSE | re.I)
#: ...and the same field with its value on the next line, which is how a real one got past a line-by-line scan on
#: 2026-12-30: Python's implicit string concatenation split `"…psk:"` from `"s3cr3t-…\nipv4…"`, and no single line
#: held both halves.  This matches across the quote-newline-quote join, and the value is then checked in code, not by
#: lookahead: `passphrase=""` followed by `SUDO_PRIMED=true` is two statements, and a lookahead alone still captures
#: `SUDO_PRIME` out of the assignment, which is a finding nobody can act on.
CREDENTIAL_CONCAT = re.compile(CREDENTIAL_FIELD + r"""["']\s*["']\s*([^\s"',\\]{8,})""", re.VERBOSE | re.I)
#: The only credential literal this repository tolerates is one that announces that it is not real.  That is the whole
#: trick of the rule: without knowing the real value (which is not kept here), a placeholder can only be told from a
#: leak by what it says about itself.  Measured on 2026-12-30: none of the credential literals in this tree was the
#: hub's key, but `hunterhunter`, `abcdefghij` and `0123456789` were indistinguishable from one, so they were renamed
#: to `fake-key-1`/`not-a-real-key`, keeping the length each pin quotes.
SELF_DECLARING = re.compile(r"not.?a.?real|fake|fixture|placeholder|example|dummy|bogus|sample|invalid|wrong|test",
                            re.I)
#: A hex run that could be a digest: sixteen to sixty-four hex characters, and containing at least one letter a-f.
#: The letter is required because otherwise every long decimal number is a finding - a keysym mask like
#: `Unrecognized(72057594037927951)` and a recorded timestamp are not digests.  A digest of all digits is possible and
#: would slip through: the live comparison against the hub's key is what catches a real one regardless.
HEX_RUN = re.compile(r"\b[0-9a-f]{16,64}\b")
#: Hex-shaped things that are not digests of anything, and are named where they appear so the rule stays and the reason
#: is on the page: build ids, checklist revisions, git abbreviations, and the deployed-code state a run record quotes
#: (`144 ee31…f402e1`, `[code] 145 files, digest 1875…68aa` - the middle left out on purpose, because this file is the
#: one place a digest of a *key* must never be typed).  Those numbers are hashes of the source tree, and they are what a
#: later run is compared against: rewriting a recorded measurement to satisfy this rule is not on the table, so the
#: words that say what the number is get written here instead.
HEX_ALLOW = re.compile(r"sha256|revision|build|commit|abbrev|document_sha256|bundle|code:|code on the box|files ·"
                       r"|modifier|unrecognized|digest|deploy|tree", re.I)
SCAN_FLAGS = re.compile(r"--rescan|\bwifi\s+rescan\b")
#: Where the hub keeps what a box is given.  Read on the hub; never copied here.
HUB_DEFAULT = "system76@10.17.89.81"
STORE = "/srv/hub-store/wrangler/config.json"
FIELDS = ("ssid", "psk", "profile", "other_ssid")
PROSE_SUFFIXES = {".md", ".json", ".sh", ".txt", ".service", ".cfg", ""}


def staged_paths() -> list[str]:
    out = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
                         cwd=REPO, capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if line]


def tracked_paths() -> list[str]:
    out = subprocess.run(["git", "-c", "core.quotePath=false", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if line]


def staged_text(path: str) -> str:
    """The bytes as they would be committed - not the working tree's copy of the same name."""
    proc = subprocess.run(["git", "show", f":{path}"], cwd=REPO, capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else ""


def worktree_text(path: str) -> str:
    file = REPO / path
    return file.read_text(errors="ignore") if file.exists() else ""


def hub_needles(hub: str) -> tuple[dict[str, str], str]:
    """The values the hub holds, fetched for the length of this run and kept in memory only."""
    if not shutil.which("ssh"):
        return {}, "ssh is not available here, so the hub's values could not be compared"
    script = (
        "import json,sys;"
        f"d=json.load(open({STORE!r}));"
        f"F={list(FIELDS)};"
        "o={};"
        "s=(d.get('defaults') or {}).get('network') or {};"
        "[o.update({f'defaults.network.{k}':str(v)}) for k,v in s.items() if k in F and str(v or '')];"
        "[o.update({f'{h}.network.{k}':str(v)}) for h,e in sorted((d.get('hosts') or {}).items())"
        " for k,v in ((e or {}).get('network') or {}).items() if k in F and str(v or '')];"
        "print(json.dumps(o))"
    )
    proc = subprocess.run(["ssh", "-o", "ConnectTimeout=12", "-o", "BatchMode=yes", hub,
                           f"python3 -c {script!r}"], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        return {}, (f"the hub ({hub}) did not answer: {(proc.stderr or proc.stdout).strip()[:160] or 'no message'}")
    try:
        return {str(k): str(v) for k, v in json.loads(proc.stdout).items() if str(v or "")}, ""
    except ValueError:
        return {}, "the hub answered, but not with values I could read"


def needle_matches(text: str, needle: str) -> list[re.Match[str]]:
    """Where a name or key appears in this text **as itself**, and nowhere the text merely resembles it.

    Three things have to be true at once, and each one has already gone wrong in this lab:

    * separators may be spelled any way - a scan says `ExampleNet-Front`, a card's OCR reads `ExampleNet Front`, a
      docstring writes `example.net.front`, and all three are the same name;
    * the characters on either side must not continue the name, or the vendor's vocabulary becomes a finding and a
      neighbour network is mistaken for the named one: `System76Power` is a class, `system76-power` is a suite, and
      `ExampleNet-Front` is a different access point - the kind this harness once joined by mistake;
    * it must not be read as separate words: `holds ExampleNet One` is one appearance of a two-word name, and a
      word-at-a-time scan flattens the phrase into something that matches nothing.
    """
    parts = [re.escape(part) for part in re.split(r"[^A-Za-z0-9]+", needle) if part]
    if not parts:
        return []  # a needle of no letters or digits can only match nothing
    pattern = re.compile(r"[._\s/-]*".join(parts), re.I)
    found: list[re.Match[str]] = []
    for match in pattern.finditer(text):
        before = text[match.start() - 1] if match.start() else ""
        after = text[match.end()] if match.end() < len(text) else ""

        #: A letter, digit, hyphen or underscore on either side means the text is a longer name, and a longer name is
        #: another network.  A full stop is not: a name at the end of a sentence is still that name.  The empties are
        #: tested first on purpose - `"" in "-_"` is true in Python, so a name at the very start or end of a line would
        #: otherwise be read as continuing a name and never be reported at all.
        def continues(character: str) -> bool:
            return bool(character) and (character.isalnum() or character in "-_")

        if continues(before) or continues(after):
            continue
        found.append(match)
    return found


#: The product's own vocabulary, which is public and is not a network name.  This matters because this lab's hub
#: happens to name its network with one of these words: a rule that refused every `System76` would refuse the product's
#: name too, and a gate that cries wolf gets switched off.  So a name-shaped match to a vendor word is reported for a
#: human to read (`ask`), while a key, or a name that is not a product word, is refused (`block`).
VENDOR_WORDS = {"system76", "system76 power", "system76-power", "system76power", "pop", "pop os"}


def needle_is_vendor_word(needle: str) -> bool:
    """Is this value one of the product's own words, spelled as the product spells it?"""
    def spread(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    return spread(needle) in {spread(word) for word in VENDOR_WORDS}


def check_text(rel: str, text: str, needles: dict[str, str]) -> list[tuple[str, str]]:
    """Every finding as `("block" | "ask", what and where)`.  Only a `block` refuses the commit."""
    findings: list[tuple[str, str]] = []
    suffix = pathlib.Path(rel).suffix.lower()
    lines = text.splitlines()
    #: A credential is matched across the whole file rather than line by line: a fixture once held a key-looking value
    #: by joining `"…psk:"` to `"s3cr3t-…"` with a newline between the quotes, and a line-by-line scan called that clean.
    matches = [(match.group(1), match.start(), match.end(), False) for match in CREDENTIAL_LITERAL.finditer(text)]
    for match in CREDENTIAL_CONCAT.finditer(text):
        value = match.group(1)
        #: An assignment is not a continued string: `SUDO_PRIMED=true` after `passphrase=""` is the next statement.
        if "=" in value:
            continue
        matches.append((value, match.start(), match.end(), True))
    for value, start, end, _joined in matches:
        if SELF_DECLARING.search(value):
            continue
        field_line = text.count("\n", 0, start)
        value_line = text.count("\n", 0, end)
        if any(ALLOW in lines[index] for index in (field_line, value_line) if index < len(lines)):
            continue
        findings.append(("block", f"{rel}:{value_line + 1}: a credential literal that does not say it is a fixture "
                                  f"(len {len(value)}): {lines[value_line].strip()[:110]}"))
    for number, line in enumerate(lines, 1):
        if ALLOW in line:
            continue
        if suffix in PROSE_SUFFIXES and HEX_RUN.search(line) and not HEX_ALLOW.search(line):
            for run in HEX_RUN.findall(line):
                if not re.search(r"[a-f]", run):
                    continue
                findings.append(("block", f"{rel}:{number}: a {len(run)}-character hex run in prose or a script, the "
                                          f"shape of a digest: {line.strip()[:100]}"))
        if SCAN_FLAGS.search(line):
            findings.append(("block", f"{rel}:{number}: a forced radio scan, which rewrites the list the page is "
                                      f"drawing: {line.strip()[:110]}"))
        for name, needle in needles.items():
            if not needle or not needle_matches(line, needle):
                continue
            if "psk" in name or not needle_is_vendor_word(needle):
                kind = "block"
                why = "key" if "psk" in name else "network name"
            else:
                kind = "ask"
                why = f"network name, which is also this product's own word ({needle!r})"
            findings.append((kind, f"{rel}:{number}: the hub's {why} from {name} ({len(needle)} chars) appears here: "
                                   f"{line.strip()[:100]}"))
    return findings


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Refuse secrets and network names in staged content.")
    parser.add_argument("--hub", default=HUB_DEFAULT, help=f"hub to read the live values from (default {HUB_DEFAULT})")
    parser.add_argument("--no-hub", action="store_true", help="skip the live-value comparison (and say so loudly)")
    parser.add_argument("--all", action="store_true", help="check every tracked file, not only what is staged")
    args = parser.parse_args(argv)

    needles: dict[str, str] = {}
    note = ""
    if args.no_hub:
        note = "--no-hub given: the hub's current values were NOT compared"
    else:
        needles, note = hub_needles(args.hub)

    paths = tracked_paths() if args.all else staged_paths()
    read = worktree_text if args.all else staged_text
    if not paths:
        print("nothing staged")
        return 0

    blocked = asked = 0
    for path in paths:
        text = read(path)
        if not text:
            continue
        for kind, finding in check_text(path, text, needles):
            print(f"{kind.upper()}   {finding}")
            if kind == "block":
                blocked += 1
            else:
                asked += 1
    compared = f"{len(needles)} live value(s) compared" if needles else "NO live values compared"
    print(f"\n{blocked} blocked, {asked} to read, in {len(paths)} file(s); {compared}")
    if note:
        print(f"NOTE  {note}")
    if asked:
        print("ASK lines match the hub's configured network name, which is also the product's own word: read them, and "
              "change the hub's setting if the network should not carry a product name")
    if blocked:
        print("a key, a digest of a key, and a network's name belong in the hub's settings, not in this history")
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
