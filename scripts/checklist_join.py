#!/usr/bin/env python3
"""Rebuild `checklists/<suite>.json` from the upstream document, with coverage joined by exact quote.

This replaces a generator that aligned coverage tables **by row position**, which is how a hub that reports on a
lab came to hold these defects (all measured on 2026-12-29):

* 3 of 36 cosmic-settings checkbox lines and 2 of 35 system76-power lines matched upstream `TESTING.md` verbatim;
  headings like `Desktop - Panel (2) and Dock` were invented, and upstream's 27 nested lines under
  `- [ ] Laptop with switchable graphics:` were flattened, losing two checkbox lines.
* position-aligned joins shifted onto the wrong claims: `test_display_rearrange.py` (docstring: *"Checklist item
  17: displays can be rearranged by dragging"*, quoting "Plug in a second display. Displays can be rearranged via
  dragging.") was attached to two **Dock** lines, and `test_dock_autohide.py` (*"Desktop -> Dock: 'Enable tiling…"*)
  to the two **Panel** lines - while the Displays line and the Dock lines it does not cover were left with none.
  `test_panel_autohide.py` (`desktop.panel_autohide_immediate`) existed the whole time and was never joined.

The rules this generator obeys:

1. **Upstream is the checklist.**  The lines come from `docs/upstream/<suite>-TESTING.md`, verbatim, with
   upstream's `### Section` / `#### Subsection` headings and its nesting preserved.  Nothing is reworded, because
   the QA export has to be the document a reviewer already knows.  A second document, `docs/additions/<suite>.md`,
   holds the claims this project's tests settle that upstream never asks about; it is parsed by the same parser,
   joined by the same quote rule, digested separately, and every line it contributes is marked
   `"upstream": false` in the manifest.  An addition may not duplicate an upstream line - the join belongs on the
   contract, not on a copy of it.
2. **A join is a quotation, not a guess.**  An item id joins to a checkbox line only when the covering test
   *names that line*: either an explicit `CHECKLIST = {<upstream text>: [<ids>]}` declaration in the test module,
   or the line's text appearing verbatim (whitespace-collapsed) in the module docstring.  Similar wording is not a
   join.  Position is never a join.
3. **A line with no join says so.**  It is recorded in `join_gaps` with the reason, exported unchecked with the
   reason printed beside it.  An unjoined line is a coverage gap the lab can act on; a wrong join is a false proof.
4. **A declared id that matches no line - upstream's or ours - is an error, not a warning** - it means someone wrote
   a join against a checkbox that does not exist, which is the failure mode this whole rebuild exists to stop.

usage: python3 scripts/checklist_join.py [suite ...]        # rewrite the manifests
       python3 scripts/checklist_join.py --check            # fail if a manifest is out of date
"""

from __future__ import annotations

import ast
import dataclasses
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hub import checklist_doc  # noqa: E402
from hub.checklist import MODES  # noqa: E402  the closed set a manifest's `mode` must fall inside

ROOT = Path(__file__).resolve().parent.parent

#: The two declaration forms a test module may use.  `CHECKLIST` asserts that the listed bundle ids' verdicts
#: settle the named upstream line; `CHECKLIST_OBSERVED` asserts only that they looked at that area - an affordance
#: being present is not a device reconnecting - and an observed-only line can never be marked proven in the QA
#: export.  Both are explicit, both are reviewable in the test file itself, and neither depends on a row order:
#:
#:     CHECKLIST = {"Switching from Integrated to NVIDIA": ["cli.graphics_transition.nvidia"]}
DECLARATIONS = ("CHECKLIST", "CHECKLIST_OBSERVED")


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _declared_mapping(tree: ast.Module, name: str) -> dict[str, list[str]] | None:
    """A module-level `CHECKLIST = {<upstream line>: [<item id>, ...]}`, or `None` if the module declares none.

    `None` and `{}` are different answers: a module that declares an empty dict has said "this test settles no
    checkbox", which is a reply the join gate accepts; a module that declares nothing has not replied at all.
    """
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        if not any(isinstance(target, ast.Name) and target.id == name for target in targets):
            continue
        value = node.value
        try:
            literal = ast.literal_eval(value)
        except (ValueError, TypeError):
            raise SystemExit(f"{name} must be a literal dict of upstream line -> item ids")
        if not isinstance(literal, dict):
            raise SystemExit(f"{name} must be a dict of upstream line -> item ids")
        out: dict[str, list[str]] = {}
        sections: dict[str, tuple[str, ...]] = {}
        for key, ids in literal.items():
            if isinstance(key, tuple):
                # `("CLI", "Switching from Integrated to NVIDIA"): [...]` - for a line upstream writes in more than
                # one section, the key says which one this test settles.
                if len(key) != 2 or not all(isinstance(part, str) for part in key):
                    raise SystemExit(f"{name}: a (section, line) key must be two strings")
                text = key[1]
                sections.setdefault(text, tuple(key))
                out[text] = [str(ident) for ident in ids]
                continue
            if not isinstance(key, str):
                raise SystemExit(f"{name}: each key must be an upstream line, or a (section, line) pair")
            out[str(key)] = [str(ident) for ident in ids]
        return out, sections
    return None


_ID = re.compile(r'"([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)"')

#: Strings that look like item ids but are not claims: config keys, D-Bus names, module paths, filenames, and the
#  harness's own preparation.  `setup.*` is the one that used to bite: a setup failure cascades into the items
#  beside it, so joining a setup id to a checkbox would report the cascade as coverage of that checkbox.
_NOT_AN_ID = re.compile(r"^(tests?|harness|probes|drivers|com|org|io|net|ui|setup)\.|[/-]|\.(png|json|txt|log|py|service)$")


def _item_ids(source: str) -> set[str]:
    """Dotted lowercase names a test module names as its bundle item ids.

    Deliberately narrow: a bundle id is `page.thing` in lower case, and a scan that also took `com.system76.…`
    config keys or `permission_test.png` filenames would invent coverage out of strings that are not claims.
    Each candidate is checked against the store's own vocabulary by the manifest diff: an id no bundle emits
    shows up as `unattributed`, never as a joined checkbox.
    """
    return {name for name in _ID.findall(source) if not _NOT_AN_ID.search(name)}


def _decisions(suite: str, all_lines: list[checklist_doc.Line] | None = None
               ) -> dict[tuple[str, str], dict[str, Any]]:
    """The human layer for one suite, keyed by (section, line text).

    `checklists/decisions.json` holds what only a person decides - a checkbox's mode and the reason, the plain
    language line, the manual join key.  It is keyed by the line's own words with `n` beside it, and this function
    is where a stale entry is caught rather than applied: an entry naming a line that is not in the checklist
    (upstream's or ours), or whose `n` does not point at the line its text names, stops the build.  Applying such
    an entry would put a person's decision on the wrong checkbox, which is the class of fault the positional join
    used to allow.
    """
    path = ROOT / "checklists" / "decisions.json"
    if not path.is_file():
        return {}
    document = json.loads(path.read_text(encoding="utf-8"))
    lines = all_lines if all_lines is not None else checklist_doc.parse(checklist_doc.load(suite, ROOT)[0])
    by_key: dict[tuple[str, str], Any] = {}
    for line in lines:
        if (line.section, line.text) in by_key:
            raise SystemExit(f"{suite}: the checklist has two identical lines {line.text!r} in section "
                             f"{line.section!r}, which a text-keyed decision cannot address")
        by_key[(line.section, line.text)] = line
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in document.get(suite) or []:
        text = entry.get("checkbox") or ""
        # Resolved by section *and* text: upstream repeats a line ("Switching from Integrated to NVIDIA" is under
        # both `### CLI` and `### GNOME Shell`, and "Laptop with switchable graphics:" heads each list), so text
        # alone cannot say which one a decision is about and picking the first occurrence would misplace it.
        line = by_key.get((str(entry.get("section") or ""), text))
        if line is None:
            raise SystemExit(f"checklists/decisions.json: {suite} has a decision for {text!r} under section "
                             f"{entry.get('section')!r}, which is not a line in "
                             f"{checklist_doc.UPSTREAM[suite]['copy']}")
        if entry.get("n") not in (None, line.n):
            raise SystemExit(f"checklists/decisions.json: {suite}'s decision for {text!r} says line {entry['n']}, "
                             f"but that line is {lines[entry['n'] - 1].text!r}")
        key = (line.section, text)
        if key in out:
            raise SystemExit(f"checklists/decisions.json: {suite} has two decisions for {key}")
        if entry.get("mode") and entry["mode"] not in MODES:
            raise SystemExit(f"checklists/decisions.json: {suite} line {line.n} has mode {entry['mode']!r}; "
                             f"the modes are {', '.join(MODES)}")
        out[key] = entry
    return out


def _spoke_for_itself(suite: str) -> set[str]:
    """Suite tests that carry a `CHECKLIST`/`CHECKLIST_OBSERVED` assignment, even an empty one.

    A module may legitimately answer "nothing on the checklist" - the empty pair is a valid reply, and evidence-only
    ids belong in `checklists/beyond-checklist.json` instead.  What is not allowed is silence: measured 2026-12-29,
    two panel-slider tests and a display-overlap reproduction passed and recorded while naming no line at all; they
    now settle their own lines in the additions document.  The gate is that every module **answers**, not that every
    test is checklist coverage.
    """
    out: set[str] = set()
    for path in (ROOT / "tests" / suite).rglob("*.py"):
        if path.name in ("conftest.py", "__init__.py"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(_declared_mapping(tree, name) is not None for name in DECLARATIONS):
            out.add(str(path.relative_to(ROOT)))
    return out


def _beyond_checklist() -> set[str]:
    """Item ids a person has already said answer no checkbox, so they are not missing coverage."""
    path = ROOT / "checklists" / "beyond-checklist.json"
    if not path.is_file():
        return set()
    document = json.loads(path.read_text(encoding="utf-8"))
    return {str(key) for key in document if not key.startswith("_")}


def join(suite: str) -> dict[str, Any]:
    """The manifest for one suite: upstream's lines, then ours, and the coverage each one can prove."""
    document, lines = checklist_doc.load(suite, ROOT)
    additions_document, addition_lines = checklist_doc.load_additions(suite, ROOT)
    # An addition may not duplicate an upstream line: the same claim would then sit in two checkboxes, and only
    # one of them is the contract `check_upstream.py` watches.  The join belongs on the upstream one.
    upstream_texts = {_collapse(line.text) for line in lines}
    duplicates = sorted({line.text for line in addition_lines if _collapse(line.text) in upstream_texts})
    if duplicates:
        raise SystemExit(f"{suite}: the additions document repeats upstream's line(s) "
                         + "; ".join(repr(text) for text in duplicates)
                         + " - delete the addition and join the upstream line instead")
    # Additions continue the numbering (display order only - `slug` is the key) and carry a provenance marker,
    # so a reader of the manifest can tell which claims upstream wrote and which are ours.
    all_lines = [*lines, *[dataclasses.replace(line, n=len(lines) + offset, provenance={"upstream": False})
                           for offset, line in enumerate(addition_lines, start=1)]]
    declared = _declared_by_suite(suite)
    decided = _decisions(suite, all_lines)
    manifest: dict[str, Any] = {
        "suite": suite,
        "source": checklist_doc.UPSTREAM[suite]["url"],
        "copy": checklist_doc.UPSTREAM[suite]["copy"],
        "document_sha256": checklist_doc.digest(document),
        # This project's own lines, digested separately: the upstream digest keeps naming only the contract, and
        # a report can still say which additions revision it was measured against.
        "additions_sha256": checklist_doc.digest(additions_document) if additions_document else "",
        "join_rule": "an id joins a line only when a test quotes that line verbatim or declares it in CHECKLIST",
        "items": [],
        "join_gaps": {"lines_without_coverage": [], "ids_not_attributed": [], "ambiguous": []},
    }
    covered: set[str] = set()
    claims = [(name, claim) for name, info in declared.items() for claim in info["claims"]]
    # A declaration that names no line - upstream's or ours - is an error, not a warning: it means someone wrote
    # a join against a checkbox that does not exist, which is the failure mode this generator exists to catch.
    # Silently matching nothing would leave the test's coverage invisible and the checklist quietly short.
    unmatched = sorted({text for _name, (text, _sections, test) in claims
                        if not any(_collapse(text) == _collapse(line.text) for line in all_lines)})
    if unmatched:
        raise SystemExit(f"{suite}: a test declares coverage of a line that is in neither "
                         f"{checklist_doc.UPSTREAM[suite]['copy']} nor the additions document: "
                         + "; ".join(repr(text) for text in unmatched))
    # A line upstream writes twice ("Switching from Integrated to NVIDIA" under `### CLI` and again under
    # `### GNOME Shell`) cannot be joined by an unscoped declaration: the join would settle both, and one of them
    # would be a proof the test never offered.
    ambiguous = sorted({text for _name, (text, sections, _test) in claims
                        if not sections and sum(1 for line in all_lines if _collapse(line.text) == _collapse(text)) > 1})
    if ambiguous:
        raise SystemExit(f"{suite}: a test names {', '.join(repr(text) for text in ambiguous)}, which upstream "
                         f"writes in more than one section; say which one the test settles with "
                         f"CHECKLIST_SCOPE = (\"CLI\",) or (\"GNOME Shell\",)")
    for line in all_lines:
        named = {name: info for name, info in declared.items()
                 if any(_matches(line, claim) for claim in info["claims"])}
        ids = sorted(name for name, info in named.items() if info["settles"])
        observed = sorted(name for name, info in named.items() if not info["settles"])
        tests = sorted({test for info in named.values() for test in info["tests"]})
        # Which file joins which id, for this line.  A report that links evidence has to be able to say where an id
        # came from, and a gate that checks "the id is in the file it is credited to" needs the pairing rather than
        # the union - one checkbox can legitimately be settled by ids from two different test files.
        join_by = {name: sorted({test for text, sections, test in named[name]["claims"] if _matches(line, (text, sections, test))})
                   for name in (*ids, *observed)}
        covered.update(ids)
        human = decided.get((line.section, line.text)) or {}
        # A checkbox's mode says how it gets settled.  A person's decision wins; with none on record the mode is not
        # invented, it is what the coverage in front of us is - a test settles it, or no test does - and
        # `mode_source` says which of those the value came from.  A decision overriding coverage is deliberate: the
        # touchpad lines stay `manual` even though the settings half has a test, because the "as expected" half
        # needs a person's fingers.
        mode = str(human.get("mode") or ("automated" if ids else "not-automated"))
        manifest["items"].append({
            "n": line.n, "slug": line.slug, "checkbox": line.text, "section": line.section,
            "subsection": line.subsection, "parent": line.parent, "depth": line.depth,
            # Whose claim this is: upstream's words, or ours (from the additions document).  An export that marks
            # boxes must not let one of ours be read as the vendor's, and a reviewer skimming the manifest should
            # not have to know which document each line came from.
            "upstream": bool(line.provenance.get("upstream", True)),
            "items": ids, "observed": observed, "join_by": join_by,
            "test": tests[0] if len(tests) == 1 else "", "tests": tests,
            "join_method": "declared" if ids else ("observed only" if observed else ""),
            # The human layer, carried through unchanged: a checkbox's mode is a decision, not an inference, and
            # the hub shows the reason next to the item rather than a bare category.
            "mode": mode, "mode_source": "decided" if human.get("mode") else "derived from coverage",
            "decision": human.get("why") or "",
            "decided": human.get("decided") or "", "needs": human.get("needs") or "",
            "friendly": human.get("friendly") or "", "coverage_friendly": human.get("coverage_friendly") or "",
            "manual_ids": [str(name) for name in human.get("manual_ids") or []],
        })
    manifest["join_gaps"]["lines_without_decision"] = [
        {"n": item["n"], "checkbox": item["checkbox"], "section": item["section"]}
        for item in manifest["items"] if not item["friendly"]]
    # A checkbox no test settles and no person has said *why* is the one gap nobody can act on: the export will
    # print an empty box and no reader can tell whether it is blocked hardware, unwritten harness, or somebody's
    # lost thread.  Recorded rather than guessed, and `tests/test_checklist_join.py` refuses a committed manifest
    # that carries one.
    manifest["join_gaps"]["unexplained"] = [
        {"n": item["n"], "checkbox": item["checkbox"], "mode": item["mode"]}
        for item in manifest["items"]
        if not item["items"] and not (item["needs"] or "").strip() and not item["observed"]]
    manifest["join_gaps"]["lines_without_coverage"] = [
        {"n": item["n"], "checkbox": item["checkbox"], "section": item["section"],
         "observed": item["observed"]}
        for item in manifest["items"] if not item["items"]]
    known = _store_vocabulary()
    # An id named only in `CHECKLIST_OBSERVED` is not unattributed - it is attributed to a line it does not
    # settle.  Listing it as "joined to no line" would state something false about a join that exists.
    observed_only = sorted(name for name, info in declared.items()
                           if not info["settles"] and any(info["lines"]))
    manifest["join_gaps"]["observed_only"] = observed_only
    # A suite test that joins nothing is coverage the checklist cannot use: its verdicts reach the store and never
    # reach a checkbox.  Counted by module, because the fix is made in a module.
    silent = sorted({str(path.relative_to(ROOT)) for path in (ROOT / "tests" / suite).rglob("*.py")
                     if path.name not in ("conftest.py", "__init__.py")
                     and str(path.relative_to(ROOT)) not in {test for info in declared.values()
                                                             for test in info["tests"]}
                     and str(path.relative_to(ROOT)) not in _spoke_for_itself(suite)})
    manifest["join_gaps"]["tests_joining_nothing"] = silent
    beyond = _beyond_checklist()
    manifest["join_gaps"]["ids_not_attributed"] = sorted(
        name for name in declared if name not in covered and name not in observed_only and name not in beyond
        and (not known or name in known))
    return manifest


def _module_scope(tree: ast.Module) -> frozenset[str]:
    """A module's `CHECKLIST_SCOPE = ("CLI",)`, if it declares one.

    Upstream repeats some lines: "Switching from Integrated to NVIDIA" is a checkbox under `### CLI` **and** under
    `### GNOME Shell`, and they are different claims - one is `system76-powerctl`, the other is the desktop app.  A
    test that declares such a line without saying which section it speaks about would join both, which is a false
    proof for one of them, so the joiner refuses and asks for the scope.
    """
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        if not any(isinstance(target, ast.Name) and target.id == "CHECKLIST_SCOPE" for target in targets):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            raise SystemExit("CHECKLIST_SCOPE must be a literal tuple of section names")
        if not isinstance(value, (tuple, list)) or not all(isinstance(item, str) for item in value):
            raise SystemExit("CHECKLIST_SCOPE must be a tuple of section names, e.g. (\"CLI\",)")
        return frozenset(value)
    return frozenset()


def _declared_by_suite(suite: str) -> dict[str, dict[str, Any]]:
    """`{item id: {"lines": {upstream text…}, "tests": {path…}, "settles": bool}}`.

    The test path travels with the id: a report that links evidence has to say which file joined the line, and a
    join that cannot name its source is not reviewable.  An id named in both dicts settles the line - the
    stronger claim wins, because `CHECKLIST` is the assertion that its verdict settles it.
    """
    out: dict[str, dict[str, Any]] = {}
    checklist_lines = [item.text for item in checklist_doc.parse(checklist_doc.load(suite, ROOT)[0])]
    # The quote-join path speaks to this project's added lines too: a module with no `CHECKLIST` declaration that
    # quotes one of ours verbatim has made the same claim, in the same way.
    _additions_document, additions = checklist_doc.load_additions(suite, ROOT)
    checklist_lines += [item.text for item in additions]

    def record(name: str, text: str, test: str, settles: bool, sections: frozenset = frozenset()) -> None:
        entry = out.setdefault(name, {"lines": set(), "tests": set(), "settles": False, "claims": []})
        entry["lines"].add(text)
        entry["tests"].add(test)
        entry["settles"] = entry["settles"] or settles
        entry["claims"].append((text, sections, test))

    for path in sorted((ROOT / "tests" / suite).rglob("*.py")):
        if path.name in ("conftest.py", "__init__.py"):
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        test = str(path.relative_to(ROOT))
        scope_default = _module_scope(tree)
        declared = False
        for name, settles in (("CHECKLIST", True), ("CHECKLIST_OBSERVED", False)):
            parsed = _declared_mapping(tree, name)
            if parsed is None:
                continue
            declared = True
            mapping, keyed_sections = parsed
            for text, ids in mapping.items():
                scope = frozenset(keyed_sections.get(text, ())) or scope_default
                for ident in ids:
                    record(ident, text, test, settles, scope)
        if declared:
            # The module answered the question, in one of the two accepted ways.  Its docstring is not consulted
            # for joins after that: a docstring that happens to repeat a checklist line while the declaration
            # deliberately names none would otherwise join coverage the author refused to claim.
            continue
        doc = _collapse(ast.get_docstring(tree) or "")
        if not doc:
            continue
        for text in checklist_lines:
            if _collapse(text) in doc:
                for ident in _item_ids(source):
                    record(ident, text, test, True, scope_default)
    return out


def _matches(line: checklist_doc.Line, claim: tuple[str, frozenset, str]) -> bool:
    """Does one declaration settle this upstream line?

    Exact text, whitespace-collapsed - and if the declaring module named a `CHECKLIST_SCOPE`, the line must sit in
    one of those sections.  Nothing here matches on similarity: a near-miss joins the wrong evidence, which is the
    defect this file was written to remove.
    """
    text, sections, _test = claim
    return _collapse(text) == _collapse(line.text) and (not sections or line.section in sections)


def _store_vocabulary() -> set[str]:
    """Item ids this repo's own code can emit, so an unjoined id can be reported honestly.

    Read from the tests/probes/drivers as text: a name no bundle can produce is a typo in a declaration, and it
    should be said out loud rather than shown as a checkbox with no coverage.
    """
    names: set[str] = set()
    for directory in ("tests", "probes", "drivers", "harness"):
        for path in (ROOT / directory).rglob("*.py") if (ROOT / directory).is_dir() else []:
            names.update(_item_ids(path.read_text(encoding="utf-8")))
    return names


def main(argv: list[str]) -> int:
    check = "--check" in argv
    out_dir = ROOT / "checklists"
    if "--out" in argv:
        out_dir = Path(argv[argv.index("--out") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
    suites = [arg for arg in argv if not arg.startswith("-") and arg != str(out_dir)] or list(checklist_doc.UPSTREAM)
    problems = 0
    for suite in suites:
        manifest = join(suite)
        path = out_dir / f"{suite}.json"
        gaps = manifest["join_gaps"]
        added_lines = sum(1 for item in manifest["items"] if not item["upstream"])
        print(f"{suite}: {len(manifest['items'])} lines"
              f"{f' ({added_lines} ours, added to the checklist by this project)' if added_lines else ''}, "
              f"{sum(1 for item in manifest['items'] if item['items'])} with joined coverage, "
              f"{len(gaps['lines_without_coverage'])} without, "
              f"{len(gaps['ids_not_attributed'])} id(s) joined to no line, "
              f"{len(gaps['observed_only'])} observed-only id(s), "
              f"{len(gaps['tests_joining_nothing'])} test module(s) that join nothing")
        for module in gaps["tests_joining_nothing"]:
            print(f"  no join declared in {module}")
        if check:
            current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            if current.get("document_sha256") != manifest["document_sha256"] or current.get("items") != manifest["items"]:
                print(f"  OUT OF DATE: {path} does not match {manifest['copy']}")
                problems += 1
            continue
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"  wrote {path if path.is_relative_to(ROOT) else path}")
        for item in gaps["ids_not_attributed"]:
            print(f"  unjoined id: {item}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
