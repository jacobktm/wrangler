#!/usr/bin/env python3
"""Every checklist item must carry a plain-language line, and every added test must say what it checks.

The ask this enforces: the checklist is the project's primary view of results, so a reader who opens the hub should
be able to read *what each item tests* without knowing the harness's vocabulary.  Two things make that rot the
moment nobody is looking - a new item added with only a checkbox fragment and an id, and a test this project added
itself (an `added.*` id) whose coverage exists but is never described in words anybody can read.  A checklist item
that cannot be read is a checklist item nobody reviews, which is the same as not having it.

Rules, and why each:

* `friendly` on every item: a sentence, 25-240 characters, ending in a full stop.  Short enough to be a row,
  specific enough to be a claim.
* no code identifiers in `friendly` (a backtick, or a dotted id like `sound.balance`): the line exists to be read by
  someone who does not know the ids.  The ids are one click away on the item's page.
* `coverage_friendly` on every item covered by a test **this project added** - an id starting `added.`: what our
  test actually does, including the half it does not check.  These are the items whose checkbox came from upstream
  but whose coverage is ours, and they are exactly where a friendly description is missing by default.
* a mode of `not-automated` with a `friendly` is fine; a `friendly` that reads like the checkbox cell repeated
  verbatim is not - the point is translation, not copying.
* every `added.*` id the code emits is either **claimed by a checklist item** or **declared** in
  `checklists/beyond-checklist.json` with a sentence saying what it measures and why no upstream checkbox asks for
  it.  Running this check for the first time found fifteen `added.*` ids in tests and probes joined to nothing: two
  panel sliders and a display-gap measurement whose tests exist, pass, and are recorded in the coverage document
  while answering no line of `TESTING.md`; plus page dumps and evidence suffixes that assert nothing on their own.
  A test nobody can point to on the checklist is work missing from the project's picture of itself.

Nothing here decides a verdict or a mode; it checks that each line can be read.

    python3 scripts/check_checklist_friendly.py [ROOT]
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

#: A dotted lowercase identifier, which is how this project names bundle items (`sound.balance`,
#: `added.sound_apps_streams_visible`).  Allowed in the machine fields, never in the friendly line.
_CODE_ID = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b")
_SENTENCE_END = re.compile(r"[.!?]$")
#: An item id as the code names it, in either quoting style.
_ADDED_ID = re.compile(r"[\"'](added\.[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*)[\"']")
#: Where bundle ids are emitted: the probes and drivers a run calls, and the suite tests under `tests/<suite>/`.
#: The harness's own unit tests (`tests/test_*.py`) talk *about* ids - including this gate's pins, which fabricate
#: bad ones to prove it speaks - so scanning them would report invented ids as missing coverage.
_SOURCES = ("tests", "drivers", "probes")


def added_ids_in_code(root: pathlib.Path) -> dict[str, list[str]]:
    """Every `added.*` id the code names, with the files that name it.

    Read from source text rather than by importing anything: the point is to ask what this project's tests and probes
    *emit*, without executing a line of them on a machine that has no lab box.
    """
    found: dict[str, set[str]] = {}
    for name_directory in _SOURCES:
        directory = root / name_directory
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.py")):
            relative = path.relative_to(root)
            if name_directory == "tests" and len(relative.parts) < 3:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for item_id in _ADDED_ID.findall(text):
                found.setdefault(item_id, set()).add(str(relative))
    return {name: sorted(paths) for name, paths in found.items()}


def declared_beyond(directory: pathlib.Path) -> dict[str, str]:
    """`checklists/beyond-checklist.json`: ids that answer no upstream checkbox, each with a reason."""
    path = directory / "beyond-checklist.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {key: str(value) for key, value in data.items() if not key.startswith("_") and not key.startswith("comment")}


def coverage_gaps(directory: pathlib.Path, claimed: set[str], *, root: pathlib.Path) -> list[str]:
    """Where the code's own tests are invisible to the checklist, in either direction.

    An id emitted by a test and claimed by no checkbox is work missing from the project's picture of itself; an id
    declared beyond the checklist *and* claimed by one is a stale declaration that would hide a real join.  Both are
    stated with the files involved, because the fix is a one-line join or a one-line declaration.
    """
    out: list[str] = []
    declared = declared_beyond(directory)
    for name, files in sorted(added_ids_in_code(root).items()):
        if name in claimed or name in declared:
            continue
        out.append(f"{name} is emitted by {', '.join(files[:2])} and claimed by no checklist item: join it to the "
                   "checkbox it answers by declaring it in that test module's `CHECKLIST`, or declare it in "
                   "`checklists/beyond-checklist.json` with what it measures")
    for name, why in sorted(declared.items()):
        if name in claimed:
            out.append(f"{name} is declared beyond the checklist but a checklist item claims it - the declaration is "
                       "stale and would hide a real join")
        elif len(why.strip()) < 40:
            out.append(f"{name}: its declaration is {len(why.strip())} characters - say what it measures and why no "
                       "upstream checkbox asks for it (40 minimum)")
    return out


def _problems(item: dict, *, suite: str) -> list[str]:
    number = item.get("n")
    out: list[str] = []
    friendly = (item.get("friendly") or "").strip()
    if not friendly:
        out.append(f"{suite} item {number}: no `friendly` line - the checklist is the primary view, so every item "
                   "needs one sentence a reader who has never seen this repo can understand")
    else:
        if len(friendly) < 25:
            out.append(f"{suite} item {number}: `friendly` is {len(friendly)} characters, too short to be a claim "
                       "(25 minimum)")
        if len(friendly) > 240:
            out.append(f"{suite} item {number}: `friendly` is {len(friendly)} characters; a row of the primary "
                       "view has to stay readable (240 maximum) - the longer prose belongs in `decision`/`needs`")
        if not _SENTENCE_END.search(friendly):
            out.append(f"{suite} item {number}: `friendly` does not end in a full stop, which is how a fragment "
                       "gets past a skim")
        if "`" in friendly or _CODE_ID.search(friendly):
            out.append(f"{suite} item {number}: `friendly` contains code identifiers "
                       f"({friendly!r}) - the point of the line is to be readable without knowing the ids")
        if friendly.lower().rstrip(".") == (item.get("checkbox") or "").lower().strip().rstrip("."):
            out.append(f"{suite} item {number}: `friendly` repeats the checkbox cell, which is copying, not "
                       "translating")
    ids = [str(name) for name in item.get("items") or []]
    if any(name.startswith("added.") for name in ids):
        note = (item.get("coverage_friendly") or "").strip()
        added = ", ".join(name for name in ids if name.startswith("added."))
        if not note:
            out.append(f"{suite} item {number}: covered by a test this project added ({added}) but there is no "
                       "`coverage_friendly` saying what that test checks - an added test needs writing up as a "
                       "checklist item, including the part of the checkbox it does not settle")
        elif len(note) < 60:
            out.append(f"{suite} item {number}: `coverage_friendly` is {len(note)} characters - a description of "
                       "what our test does has to name the action and the witness (60 minimum)")
        elif "`" in note:
            out.append(f"{suite} item {number}: `coverage_friendly` contains a backtick - describe the action in "
                       "words; the command is in the test file")
    return out


def check(directory: pathlib.Path, *, root: pathlib.Path | None = None) -> tuple[int, list[str]]:
    """Every suite manifest in `directory`, and the list of ways its items cannot be read.

    Returns the item count it examined as well, so a caller can tell "no problems" from "nothing examined" - the
    difference between a green gate and an empty one.  `root` is the project root the tests and probes are scanned
    in; it defaults to the manifests' parent, which is the repository for the shipped layout and an empty scan for a
    temporary tree, so a pin that fabricates manifests is not judged against the real test suite.
    """
    root = root if root is not None else directory.parent
    documents = sorted(path for path in directory.glob("*.json") if path.stem not in
                       ("decisions", "beyond-checklist") and not path.stem.startswith("_"))
    problems: list[str] = []
    total = 0
    claimed: set[str] = set()
    for path in documents:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            problems.append(f"{path.name}: cannot be read ({error})")
            continue
        items = data.get("items")
        if not isinstance(items, list):
            problems.append(f"{path.name}: no `items` list")
            continue
        total += len(items)
        for item in items:
            if isinstance(item, dict):
                problems += _problems(item, suite=path.stem)
                claimed.update(str(name) for name in item.get("items") or [])
    problems += coverage_gaps(directory, claimed, root=root)
    return total, problems


def main(argv: list[str]) -> int:
    root = pathlib.Path(argv[1]) if len(argv) > 1 else pathlib.Path(__file__).resolve().parents[1]
    directory = root / "checklists"
    if not directory.is_dir():
        print(f"check_checklist_friendly: {directory} does not exist - the checklist gate cannot be skipped "
              "silently", file=sys.stderr)
        return 1
    if not any(path for path in directory.glob("*.json")
               if not path.stem.startswith("_") and path.stem != "decisions"):
        print(f"check_checklist_friendly: no suite manifests in {directory}", file=sys.stderr)
        return 1

    total, problems = check(directory)
    if problems:
        for problem in problems:
            print(f"check_checklist_friendly: {problem}", file=sys.stderr)
        return 1
    added = sum(1 for path in directory.glob("*.json")
                if path.stem not in ("decisions",) and not path.stem.startswith("_")
                for item in json.loads(path.read_text(encoding="utf-8")).get("items", [])
                if any(str(name).startswith("added.") for name in (item.get("items") or [])))
    print(f"check_checklist_friendly: OK - {total} checklist items all read as sentences, "
          f"{added} of them covered by an added test and described in words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
