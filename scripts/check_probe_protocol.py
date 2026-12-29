#!/usr/bin/env python3
"""Bind a box-side protocol to the hub code that reads it, and flag the quoting bug that breaks one silently.

Two checks, both learned the hard way on 2026-12-29 while branch support was being added:

1. **A parser and its producer have to be checked against each other.**  `parse_branch_probe` reads keys
   (`CODENAME`, `SOURCE`, `PIN`, ...) from `scripts/apt_branch.sh probe`.  The first draft of that script emitted
   everything the parser wanted except two keys, and nothing noticed until the probe was run on a box: a parser
   written against a protocol nobody verifies is a fiction, which is why this project refuses to parse output from
   tools it has not interrogated.  Here the producer is ours, so it can be checked: every key the parser names must
   appear in the script as something it prints.
2. **`bash -n` does not catch nested quoting.**  A word written `echo 'not in this box\'s repolib'` parses cleanly
   and then swallows the following lines into an unterminated single-quoted string: the script ran, exited 0, and
   quietly skipped a whole block of its own output.  In this lab's scripts that matters more than usual, because the
   output of a probe is what a page states as fact.

Usage: scripts/check_probe_protocol.py [path ...]   (extra paths are quoting-checked; the pairs are always checked)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Which hub parser reads which script, and which key list to hold it to.  Data rather than code so a new protocol
#: is one line, and so the message can say which side of the pair is missing something.
PROTOCOLS = [
    {"script": "scripts/apt_branch.sh", "reader": "hub/store.py",
     "reader_symbol": "parse_branch_probe", "keys_symbol": "BRANCH_PROBE_KEYS"},
    {"script": "scripts/restart_effect.sh", "reader": "hub/restarts.py",
     "reader_symbol": "parse_witness", "keys_symbol": "RESTART_KEYS"},
]

#: A key the parser names must be emitted by the script: an `echo "KEY ..."`, a `printf` whose format starts with the
#: key (indented sub-keys included, since these scripts indent them under their package), or a key injected by `sed`
#: while prefixing another command's output.
PRINTED = r"""(?:echo\s+"?|printf\s+['"]|sed\s+['"]s/\^/)\s*{key}\b"""

#: Commands whose programs are routinely written as a quoted block across lines.  A single-quoted word spanning lines
#: is otherwise suspicious - that is how the probe block got swallowed - but `awk '...'` across lines is house style
#: in these scripts, so it is allowed by name rather than by a general waiver.
INLINE_PROGRAMMERS = ("awk", "sed", "python3", "python")


def shell_quoting_risks(text: str) -> list[tuple[int, str]]:
    """Lines whose quoting can silently change what a script runs.

    Two signatures, the second being the bug this check exists for:

    * an escaped apostrophe inside a single-quoted word.  Bash gives a backslash no power inside single quotes, so
      that apostrophe **ends** the word and what follows continues as separate words;
    * a single-quoted word that opens on one line and closes on a later one, when the command opening it is not one
      of the inline-programmer commands above.  That is what happened to `apt_branch.sh probe`: an apostrophe in an
      echoed word opened a string that ran to the next quoted word several lines down, and a block of the probe's own
      output vanished.  `bash -n` said nothing, because what ran was valid bash - just not the script that was meant
      to run.

    The walk models bash's quoting where it matters: outside a quoted word a backslash escapes the next character;
    inside single quotes only the closing apostrophe counts; a double-quoted string may span lines and cannot start a
    command; the contents of a `$( ... )` inside a double-quoted string are their own shell - which is where this
    bug was hiding; and everything after an unquoted `#` is a comment, apostrophes and all (an inline comment about
    "the package's own script" opened a string in this checker's first draft, which is how a lint becomes noisier
    than the thing it inspects).  Whole-line comments are skipped, because bash does.
    """
    hits: list[tuple[int, str]] = []
    in_double = False
    in_single = False
    open_line: int | None = None
    open_command = ""
    substitutions = 0  # `$(` openings that were inside a double-quoted string
    word = ""
    for number, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith("#"):
            continue
        index = 0
        while index < len(raw):
            char = raw[index]
            if in_single:
                if char == "'":
                    in_single = False
                    if open_line != number and not any(name in open_command for name in INLINE_PROGRAMMERS):
                        hits.append((open_line, f"a single-quoted word opened here and did not close until line "
                                                f"{number}, so lines {open_line}-{number} were one string rather "
                                                "than commands"))
                    open_line = None
                elif char == "\\" and raw[index + 1:index + 2] == "'":
                    hits.append((number, "an escaped apostrophe inside a single-quoted word: the backslash has no "
                                         "power there, so bash ends the word at that apostrophe and reads the rest "
                                         "as more words"))
                index += 1
                continue
            if in_double:
                # Inside double quotes, an apostrophe is an ordinary character - the mistake this function makes
                # itself if the order is wrong - and only `\`, `"`, `$(` and a matching `)` change the state.
                if char == "\\":
                    index += 2
                    continue
                if char == '"':
                    in_double = False
                    index += 1
                    continue
                if raw[index:index + 2] == "$(":
                    in_double, substitutions, word = False, substitutions + 1, ""
                    index += 1
                    continue
                index += 1
                continue
            if char == "\\":
                index += 2
                continue
            if char == '"':
                in_double = True
                index += 1
                continue
            if char == "'":
                in_single, open_line, open_command = True, number, word
                word = ""
                index += 1
                continue
            if char == ")" and substitutions:
                substitutions, in_double = substitutions - 1, True
                index += 1
                continue
            if char == "#":
                break  # the rest of the line is a comment, apostrophes and all - an inline `#` is why this is here
            if not char.isspace():
                word += char
            index += 1
        word = ""
    if in_single and open_line is not None:
        hits.append((open_line, "a single-quoted word is never closed in this file"))
    return hits


def check(root: Path) -> list[str]:
    """Every protocol pair, checked against the files as they are now."""
    problems: list[str] = []
    for entry in PROTOCOLS:
        script, reader = root / entry["script"], root / entry["reader"]
        if not script.is_file() or not reader.is_file():
            problems.append(f"{entry['script']} or {entry['reader']} is missing: the protocol pair is incomplete")
            continue
        source = reader.read_text(encoding="utf-8")
        match = re.search(rf"^{entry['keys_symbol']} = \(([^)]*)\)", source, re.M)
        if not match:
            problems.append(f"{entry['reader']} declares no {entry['keys_symbol']}: a parser must name the keys it "
                            f"reads so {entry['script']} can be checked against it")
            continue
        script_text = script.read_text(encoding="utf-8")
        for key in re.findall(r'"([^"]+)"', match.group(1)):
            if not re.search(PRINTED.format(key=re.escape(key)), script_text):
                problems.append(f"{entry['script']} never prints {key!r}, which {entry['reader_symbol']} says it "
                                "reads: the parser would record an absence that is really a protocol gap")
        for number, why in shell_quoting_risks(script_text):
            problems.append(f"{entry['script']}:{number}: {why}: bash would run something other than what is "
                            "written there")
    return problems


def main(argv: list[str]) -> int:
    problems = check(ROOT)
    for argument in argv[1:]:
        path = Path(argument)
        if not path.is_file():
            continue
        for number, why in shell_quoting_risks(path.read_text(encoding="utf-8")):
            problems.append(f"{path}:{number}: {why}")
    if problems:
        print("probe protocol problems:")
        for problem in problems:
            print("  " + problem)
        return 1
    pairs = ", ".join(f"{entry['script']} <-> {entry['reader']}" for entry in PROTOCOLS)
    print(f"probe protocols agree with their producers: {pairs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
