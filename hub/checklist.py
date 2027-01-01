"""The checklist as data: the upstream items, how this project covers each one, and what that coverage proves.

Why this module exists
----------------------
The project's contract is a checklist: `system76-power/TESTING.md` and `cosmic-settings/TESTING.md`, each a list
of checkboxes.  A hub that reports "30 items passed" without saying which checkbox that answers has thrown away
the only reason to run them.  So the checklist is parsed, joined to the store's verdicts, and rendered: every item
gets a mode, a link to the test that covers it (or the words saying none does), the latest verdict the harness
recorded for it, and the evidence behind that verdict.

Two sources, with different authority, and the difference is deliberate:

* the **item map** in `docs/cosmic-settings-checklist.md` and the coverage tables in `docs/checklist-coverage.md`
  are the human record - the checkbox's own words, the witness, the prose about what a half-claim proves.  The
  item text and the section grouping are parsed from there, so they cannot drift from the prose;
* `checklists/<suite>.json` is the reviewed machine view: for each numbered item, the mode (`automated`,
  `manual`, `user-stand-in`, `not-automated`), the bundle item ids that carry its verdict, the test, and the
  reason for a decision.  Mode decisions belong to a person - "finger/touchpad events are manual by decision,
  because a synthetic pointer is not a touch device" is not something a parser should infer from prose - and the
  test in `tests/test_hub_checklist.py` proves the machine view still agrees with the documents it came from.

Nothing here decides a verdict.  A checklist row's status comes from the store's item index, which comes from a
bundle, which comes from machine state.  Where a checklist item has no test, the row says no test covers it; where
a test exists but the store has no verdict for it, the row says no verdict is recorded.  Neither is rendered as a
pass, and an item marked manual is never shown with an automated verdict next to it.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

#: Modes a person can assign to a checklist item.  Each one is rendered differently, and the set is closed so a
#: typo in a manifest is reported instead of silently becoming a category.
MODES = ("automated", "manual", "user-stand-in", "not-automated", "unknown")

#: How the item map's own verdict column is worded, mapped onto the modes above.  The docs say "automated" in
#: some rows and "automatable" in others; the distinction matters - one has a test, the other is a plan.
_MAP_MARKER = {
    "automated": "automated",
    "automatable": "not-automated",
    "partial": "automated",
    "blocked": "not-automated",
    "manual": "manual",
}

_DOC_TABLE_ROW = re.compile(r"^\|(.+)\|\s*$")
_SECTION = re.compile(r"^###\s+(?P<title>.+?)\s*\((?P<count>\d+)\)\s*$")


def _cells(line: str) -> list[str]:
    """A markdown table row's cells, or an empty list for a line that is not one.

    Documents contain lines that merely start with a pipe - table fragments inside code blocks, wrapped cells -
    and a parser that crashes on them is a parser that breaks the dashboard for a reason nobody can see.
    """
    match = _DOC_TABLE_ROW.match(line)
    if not match:
        return []
    return [cell.strip() for cell in match.group(1).split("|")]


def parse_item_map(document: Path) -> list[dict[str, Any]]:
    """The numbered checklist items in `docs/cosmic-settings-checklist.md`'s `## Item map`.

    The documents write each subsection as `### Bluetooth (3)` followed by a `checkbox | action | witness |
    verdict` table, and the counts in the headings sum to the 36 checkboxes the upstream file contains.  The
    ordinal is therefore the same numbering the coverage notes use when they say "items 27, 28" - which is what
    lets a decision written in prose ("touchpad behaviour is manual by decision") be attached to a specific
    checkbox without anybody renumbering anything by hand.
    """
    text = document.read_text(encoding="utf-8")
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("## Item map")), None)
    if start is None:
        raise ValueError(f"{document}: no '## Item map' section to parse")
    items: list[dict[str, Any]] = []
    section = ""
    in_map = True
    for line in lines[start + 1:]:
        if line.startswith("## ") and not line.startswith("## Item map"):
            in_map = False
            break
        if not in_map:
            break
        heading = _SECTION.match(line)
        if heading:
            section = heading.group("title").strip()
            continue
        if not line.startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 4 or cells[0] in ("checkbox", "---") or set(cells[0]) <= {"-"}:
            continue
        marker = next((mode for word, mode in _MAP_MARKER.items()
                       if f"**{word}" in cells[3].lower() or f"**{word}" in cells[3]), "unknown")
        items.append({"n": len(items) + 1, "suite": "cosmic-settings", "section": section,
                      "checkbox": cells[0], "action": cells[1], "witness": cells[2],
                      "doc_verdict": cells[3], "map_mode": marker})
    return items


def parse_coverage_tables(document: Path, *, sections: tuple[str, ...] = ()) -> list[dict[str, str]]:
    """The `Checklist item | Test | Item id` tables in `docs/checklist-coverage.md`.

    Used for `system76-power`, where the upstream checklist is prose-per-item rather than numbered: the table's
    first column *is* the checklist item, and the third is the id the bundle records the verdict under.

    Tables are read one at a time and only collected when their header has that shape, and each row carries the
    heading it sits under.  Both guards are load-bearing: the same document holds a `Test | Item id | Why` table
    for the harness's own trustworthiness tests and a `need | items it holds up` table for gaps, and reading those
    as checklist coverage would invent items - while the COSMIC Settings tables further down the file belong to a
    different suite with a different numbering.
    """
    rows: list[dict[str, str]] = []
    heading = ""
    pending: list[list[str]] | None = None
    collecting = False
    for line in document.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
            pending = None
            collecting = False
            continue
        if not line.startswith("|"):
            pending = None
            collecting = False
            continue
        cells = _cells(line)
        if not cells:
            continue
        if len(cells) == 3 and cells[0].lower().startswith("checklist item"):
            pending = []
            collecting = not sections or any(name.lower() in heading.lower() for name in sections)
            continue
        if pending is None or not collecting or len(cells) != 3 or set("".join(cells)) <= {"-"}:
            continue
        pending.append(cells)
        rows.append({"checklist": cells[0], "test": cells[1], "item_id": cells[2], "section": heading})
    return rows


def join_faults(manifest: dict[str, Any]) -> list[str]:
    """What is wrong with this manifest's coverage join, in words - and only what is actually wrong.

    `join_gaps` records several kinds of gap and they are not equal.  A line no test covers is a **plan**, and a
    manifest full of them can be perfectly correct - what makes a manifest untrustworthy is a gap nobody explained,
    an id no checkbox uses, a test whose verdicts reach the store and never a checkbox, or a manifest generated from
    a different revision of the checklist than the one in the tree.  Telling those apart is the difference between a
    page that reports work to do and a page that cries wolf.
    """
    gaps = manifest.get("join_gaps")
    if not isinstance(gaps, dict):
        # A manifest from before this shape: the page cannot read its gaps, and says so instead of assuming none.
        return [] if gaps is None else ["its gap record is in a shape this hub does not read"]
    faults: list[str] = []
    for key, words in (("unexplained", "no reason given for leaving it uncovered"),
                       ("ids_not_attributed", "named by a test and joined to no checkbox"),
                       ("tests_joining_nothing", "a suite test that joins nothing, so its verdicts never reach a "
                                                 "checkbox"),
                       ("lines_without_decision", "with no plain-language line, so the page cannot show a checkbox a "
                                                  "reader can read")):
        for entry in gaps.get(key) or []:
            label = entry if isinstance(entry, str) else (f"line {entry.get('n')} ({str(entry.get('checkbox'))[:60]})")
            faults.append(f"{label}: {words}")
    return faults


def load_manifest(directory: Path, suite: str) -> dict[str, Any]:
    """`checklists/<suite>.json`, or a reported failure.

    A missing or malformed manifest is an error object rather than an empty list: a coverage page that renders
    "no checklist" because a file was misnamed would read as "this project has no checklist to satisfy", and
    that is a statement about the hub's files, not about the lab.
    """
    path = directory / f"{suite}.json"
    if not path.is_file():
        return {"suite": suite, "_unreadable": f"{path} does not exist"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return {"suite": suite, "_unreadable": f"{path}: {error}"}
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"suite": suite, "_unreadable": f"{path}: expected an object with an 'items' list"}
    unknown = sorted({str(item.get("mode")) for item in data["items"] if item.get("mode") not in MODES})
    if unknown:
        return {"suite": suite, "_unreadable": f"{path}: mode(s) {unknown} are not one of {list(MODES)}"}
    return data


def digest(directory: Path) -> str:
    """A short hash of the checklist documents, recorded on a run.

    A verdict is a claim against a checklist revision: the upstream files gain and lose checkboxes, and "23 of 53
    items covered" means different things in different months.  The hash is of the documents in the tree the hub
    deployed, so a run says which checklist it was measured against.
    """
    if not directory.is_dir():
        return ""
    joined = b""
    for path in sorted(directory.iterdir()):
        if path.suffix in (".json", ".md"):
            joined += path.name.encode() + path.read_bytes()
    return hashlib.sha256(joined).hexdigest()[:10] if joined else ""


def _manual_records(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """A manual entry's per-item records, in one shape.

    The store keeps `items` as a list of names with `verdicts` and `notes` maps beside them; older and test
    entries carry dicts.  Both mean "this person checked this item and saw this", and the coverage page should
    not lose a human verdict because of a schema difference.
    """
    verdicts = entry.get("verdicts") or {}
    notes = entry.get("notes") or {}
    records: list[dict[str, Any]] = []
    for item in entry.get("items") or []:
        if isinstance(item, dict):
            records.append(item)
            continue
        name = str(item)
        records.append({"item": name, "verdict": verdicts.get(name), "note": notes.get(name)})
    named = {str(record.get("item")) for record in records}
    for name, verdict in verdicts.items():
        if name not in named:
            records.append({"item": name, "verdict": verdict, "note": notes.get(name)})
    return records


def paired(rows: list[dict[str, Any]], index: dict[str, list[dict[str, Any]]], *,
           suite: str | None = None) -> list[dict[str, Any]]:
    """Attach each checklist item's newest verdict on **each side** of the A/B pair.

    An item can be covered by more than one bundle id; the pair is reported per item, not per id, because a
    person reads the item.  A side with no entry stays None and renders as "none", which is the fact: the
    comparison has not been run on that side.
    """
    from hub import builds

    pairs = builds.pair_state(index, suite=suite)
    keys = (*builds.SIDES, "unattributed")
    for row in rows:
        sides: dict[str, Any] = {key: None for key in keys}
        for name in row.get("item_ids") or []:
            entry = pairs.get(name) or {}
            for key in keys:
                if entry.get(key) and not sides[key]:
                    sides[key] = entry[key]
        row["sides"] = sides
    return rows


def rows(manifest: dict[str, Any], index: dict[str, list[dict[str, Any]]],
         manuals: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Join every checklist item to the verdicts the store actually holds for it.

    `verdict` is the newest recorded verdict among the item's bundle ids, or `None` when there is none - and
    `None` renders as "no verdict recorded", which is a different fact from "failed" and a different fact again
    from "not covered by a test".
    """
    manual_items: dict[str, list[dict[str, Any]]] = {}
    for entry in manuals or []:
        for record in _manual_records(entry):
            manual_items.setdefault(str(record.get("item")), []).append(
                {"entry": entry.get("id"), "verdict": record.get("verdict"),
                 "operator": entry.get("operator"), "started": entry.get("started"),
                 "note": record.get("note"), "evidence": record.get("evidence")})
    out: list[dict[str, Any]] = []
    for item in manifest.get("items") or []:
        ids = [str(name) for name in item.get("items") or []]
        # A manual-mode checkbox has no bundle item to join on - the join key is the name a person types into
        # the manual form (`manual_ids` from the decisions file).  Measured 2026-12-29: this join read only
        # `ids`, so a recorded human verdict rendered on its entry page and joined to **nothing** on
        # `/coverage` - the manual half of the dashboard not working for exactly the items it exists for.
        keys = ids + [str(name) for name in item.get("manual_ids") or []]
        recorded: list[dict[str, Any]] = []
        for name in ids:
            recorded.extend(index.get(name, []))
        recorded.sort(key=lambda entry: str(entry.get("started") or ""), reverse=True)
        newest = recorded[0] if recorded else None
        hand = [record for name in keys for record in manual_items.get(name, [])]
        out.append({
            "n": item.get("n"), "section": item.get("section"), "checkbox": item.get("checkbox"),
            # Whose line this is.  Upstream's `TESTING.md` is the contract; the lines this project added join the
            # checklist through `docs/additions/` and must never render as though the vendor wrote them.
            "upstream": bool(item.get("upstream", True)),
            # The upstream hierarchy, carried through: `### Section` / `#### Subsection` and upstream's own nesting
            # are how a reader finds a line again in an export, and `hub.qareport` needs `depth`/`parent` to tell a
            # parent checkbox ("Laptop with switchable graphics:") from the claims nested under it.
            "slug": item.get("slug") or "", "subsection": item.get("subsection") or "",
            "parent": item.get("parent") or "", "depth": int(item.get("depth") or 0),
            # The plain-language line, and (for a checkbox this project covers with its own test) the sentence
            # describing what that test does.  They travel with the row because the checklist is the hub's primary
            # view of results: a reader who does not know this repo's vocabulary should be able to read the list,
            # and `scripts/check_checklist_friendly.py` refuses a manifest whose items cannot be read.
            "friendly": item.get("friendly") or "", "coverage_friendly": item.get("coverage_friendly") or "",
            "mode": item.get("mode") or "unknown", "test": item.get("test") or "",
            "item_ids": ids, "manual_ids": [str(name) for name in item.get("manual_ids") or []], "decision": item.get("decision") or "", "decided": item.get("decided") or "",
            "needs": item.get("needs") or "",
            # Coverage that looked at the area and settled nothing, and every file that joined this line: a report
            # that links evidence has to be able to say where the join came from.
            "observed": [str(name) for name in item.get("observed") or []],
            "tests": [str(path) for path in item.get("tests") or []],
            "join_by": {str(ident): [str(path) for path in files]
                        for ident, files in (item.get("join_by") or {}).items()},
            "join_method": item.get("join_method") or "",
            "verdict": (newest or {}).get("verdict"), "run_id": (newest or {}).get("run_id"),
            "host": (newest or {}).get("host"), "started": (newest or {}).get("started"),
            "paths": (newest or {}).get("paths") or [], "verdicts": len(recorded),
            "manual": hand,
        })
    return out


def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Coverage counts, each keyed by what was counted.

    Deliberately not one number: `automated items`, `items with a recorded verdict`, `manual items` and `items no
    test covers` are four different claims and a reader needs all four to know what a run did and did not settle.

    The four `side` categories - `paired on both builds`, `baseline (A) only`, `candidate (B) only`, `measured on
    neither side` - are a partition of the rows, and the suite page prints them (`hub.render._sides_sentence`).  They
    used to be computed and rendered nowhere; issue #2 settled that by wiring them rather than deleting them, because
    "how much of this checklist has actually been measured on both builds?" is a question this page should answer.
    """
    out = {mode: 0 for mode in MODES}
    for row in rows:
        out[row["mode"]] = out.get(row["mode"], 0) + 1
    out["with a verdict"] = sum(1 for row in rows if row.get("verdict"))
    out["passed"] = sum(1 for row in rows if row.get("verdict") == "passed")
    out["failed"] = sum(1 for row in rows if row.get("verdict") == "failed")
    out["manual entries"] = sum(len(row.get("manual") or []) for row in rows)
    out["checklist items"] = len(rows)
    # Counted apart because they are claimed apart: "40 checkboxes" read next to a vendor's TESTING.md invites the
    # reader to believe upstream wrote 40 of them.  It wrote 36; the rest are this project's claims.
    out["upstream lines"] = sum(1 for row in rows if row.get("upstream", True))
    out["added by this project"] = len(rows) - out["upstream lines"]
    sides = [(row.get("sides") or {}) for row in rows]
    out["paired on both builds"] = sum(1 for side in sides if side.get("baseline") and side.get("candidate"))
    out["baseline (A) only"] = sum(1 for side in sides if side.get("baseline") and not side.get("candidate"))
    out["candidate (B) only"] = sum(1 for side in sides if side.get("candidate") and not side.get("baseline"))
    # The fourth side category, counted here rather than subtracted at render time (issue #2): these four do not
    # overlap, so a page can print them as a partition of the checklist's checkboxes.  `not attributed to a build`,
    # counted below, deliberately does overlap with them - a checkbox can have a side and an unattachable verdict too.
    out["measured on neither side"] = sum(1 for side in sides
                                         if not any(side.get(key) for key in ("baseline", "candidate", "unattributed")))
    # Verdicts this store holds but cannot attach to a build: recorded before the hub asked the box what it was
    # running, or on a side nobody declared, or on a box that would not answer.  They are real observations and they
    # are not sides of a comparison, so they are counted in their own column rather than left out.
    out["not attributed to a build"] = sum(1 for side in sides if side.get("unattributed"))
    return out
