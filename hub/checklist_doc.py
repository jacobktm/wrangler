"""The upstream checklist documents, parsed faithfully - headings, nesting and wording included.

Why this exists at all
----------------------
The hub used to build its "checklist" from a paraphrase table in this repo's own docs, joined to coverage by
**row position**.  Two failures that produced, measured on 2026-12-29:

* of 36 cosmic-settings lines, **3** matched the upstream `TESTING.md` text verbatim; of 35 system76-power lines,
  **2**.  Headings were invented (`Desktop - Panel (2) and Dock` exists nowhere upstream) and upstream's nested
  `- [ ] Laptop with switchable graphics:` parents were flattened - upstream has 37 checkbox lines for
  system76-power, the hub had 35.
* position-aligned joins therefore shifted: `test_display_rearrange.py` (which quotes
  "Plug in a second display. Displays can be rearranged via dragging." in its own docstring) was attached to two
  **Dock** lines - "changing position on screen" and "all Style settings" - while the Displays line it covers had
  no coverage at all; and `test_dock_autohide.py`, which covers the two Dock auto-hide lines, was attached to the
  two **Panel** lines, leaving the Dock lines uncovered.

An exported QA report built on that would link a dock checkbox to a monitor-rearranging test and call it proof.
So the checklist's source of truth is the upstream document itself, and the parser preserves it exactly:

* `### Section` and `#### Subsection` headings, kept separate - upstream uses two levels and the export has to
  re-emit them;
* nesting: an upstream line may be a parent (`- [ ] Laptop with switchable graphics:`) with indented children,
  and the parent is itself a checkbox line upstream, so it is kept, with its children pointing at it;
* the checkbox text **verbatim**, punctuation and all - the export's fidelity gate compares it back to the
  document, so a paraphrase cannot survive.

Coverage is joined to a line by an **exact quote** in the covering test's own docstring (see
`scripts/checklist_join.py`), never by position and never by similar wording.  A line whose coverage cannot be
matched that way records a gap and exports unchecked with a stated reason.

This project's own claims - tests that settle something no upstream box asks - live in a separate document per
suite (`ADDITIONS`) and are marked as ours in the manifest.  They join by the same quote rule; they can never
impersonate an upstream line, because upstream's copies are the only thing `UPSTREAM` and its digest speak about.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Upstream sources, and where this repo keeps its copy of each.  The copy is checked in so the checklist a run
#: is measured against is readable and diffable offline; `check_upstream.py` re-fetches and reports drift rather
#: than silently adopting a new upstream revision under an existing report.
UPSTREAM = {
    "cosmic-settings": {
        "url": "https://raw.githubusercontent.com/pop-os/cosmic-settings/master/TESTING.md",
        "copy": "docs/upstream/cosmic-settings-TESTING.md",
    },
    "system76-power": {
        "url": "https://raw.githubusercontent.com/pop-os/system76-power/master/TESTING.md",
        "copy": "docs/upstream/system76-power-TESTING.md",
    },
}

#: A checkbox line, with its indentation preserved.  `(\s*)` is the nesting: upstream indents children four
#: spaces under a parent, and those children are separate claims.
CHECKBOX = re.compile(r"^(\s*)- \[( |x|X)\] (.*)$")


@dataclass
class Line:
    """One upstream checkbox line, exactly as upstream wrote it.

    `slug` is the stable key everything else hangs from: it is built from the text, so an upstream edit that
    reorders or inserts lines does not renumber the joins, which is precisely how the old positional join broke.
    `n` is display order only.
    """

    n: int
    text: str
    section: str
    subsection: str
    parent: str
    depth: int
    slug: str
    provenance: dict[str, Any] = field(default_factory=dict)

    @property
    def heading(self) -> str:
        """The section this line sits under, with the subsection beside it when upstream names one."""
        return f"{self.section} › {self.subsection}" if self.subsection else self.section


def slugify(text: str) -> str:
    """A stable key for a checkbox line's text.

    Lower-cased, punctuation dropped, words joined by `-`, capped in length with a short digest tail so two long
    lines that share a prefix cannot collide.  It is derived from upstream's words on purpose: if upstream reword
    a line, the key changes and the join that used to match it becomes a visible gap - which is the honest
    outcome, and much better than a join that silently follows the row number.
    """
    words = re.findall(r"[a-z0-9]+", text.lower())
    base = "-".join(words)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return f"{base[:80]}-{digest}" if len(words) > 12 else base[:80] or digest


def parse(document: str) -> list[Line]:
    """Every checkbox line in an upstream testing document, in document order.

    Only `- [ ]` / `- [x]` lines become items.  Prose between them (the "Tasks for a tester to verify…" lines, the
    `## How To` command blocks) is not a claim and is skipped - but a section or subsection heading carries down to
    the lines under it, because that hierarchy is how a reader finds a line again in the export.
    """
    lines: list[Line] = []
    section, subsection, parents = "", "", {}
    stack: list[tuple[int, str]] = []  # (indent, text) of the open parent lines, outermost first
    for raw in document.splitlines():
        heading = re.match(r"^(#{2,4})\s+(.*)$", raw)
        if heading:
            level, title = len(heading.group(1)), heading.group(2).strip()
            if level == 3:
                section, subsection = title, ""
                parents, stack = {}, []
            elif level == 4:
                subsection, parents, stack = title, {}, []
            continue
        match = CHECKBOX.match(raw)
        if not match:
            continue
        indent, _mark, text = len(match.group(1)), match.group(2), match.group(3).strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else ""
        item = Line(n=len(lines) + 1, text=text, section=section, subsection=subsection, parent=parent,
                    depth=len(stack), slug=slugify(text))
        parents[item.slug] = item.text
        stack.append((indent, item.text))
        lines.append(item)
    return lines


def digest(document: str) -> str:
    """The document's own sha256, so a run can name the checklist revision it was measured against."""
    return hashlib.sha256(document.encode("utf-8")).hexdigest()[:16]


def load(suite: str, root: Path = Path(".")) -> tuple[str, list[Line]]:
    """The vendored copy of a suite's upstream document, and its lines."""
    copy = Path(root) / UPSTREAM[suite]["copy"]
    document = copy.read_text(encoding="utf-8")
    return document, parse(document)


#: The additions this project makes to each suite's checklist, read by the same parser.  Upstream stays upstream:
#: the `UPSTREAM` copies remain byte- and digest-pinned, and an addition carries `"upstream": false` in the
#: manifest so no export can pass one off as the vendor's own claim.  An addition joins by the same quote rule as
#: an upstream line, and it may not duplicate one - two checkboxes for the same claim means only one of them is
#: the contract, and the join has to sit on that one.
ADDITIONS = {
    "cosmic-settings": "docs/additions/cosmic-settings.md",
}


def load_additions(suite: str, root: Path = Path(".")) -> tuple[str, list[Line]]:
    """This project's own lines for a suite: empty when the suite has none, and never a paraphrase of upstream."""
    relative = ADDITIONS.get(suite)
    if not relative:
        return "", []
    path = Path(root) / relative
    if not path.is_file():
        return "", []
    document = path.read_text(encoding="utf-8")
    return document, parse(document)


def reemit(document: str, states: dict[int, tuple[str, str]]) -> str:
    """The upstream document, with each checkbox's mark replaced and its evidence linked.

    This is the QA export the project works from: the same document, in upstream's own words and order, with the
    boxes marked as the hub has evidence for them, and a link after each line.  Upstream's structure is not
    reflowed, so the result can be pasted into a PR or a QA review and still read as the checklist.

    `states` maps a checkbox's **number in document order** - the same `n` `parse` assigns - to `(checked, suffix)`,
    where `checked` is `x` or a space and `suffix` is the evidence link and the state words.  A checkbox that is not
    in `states` is left exactly as upstream wrote it - an unchecked box with no comment - which is what a line the hub
    has never heard of should look like.

    Keyed by position rather than by text, because upstream's documents really do say the same thing twice:
    system76-power has two `Laptop with switchable graphics:` parents and thirteen `Switching from …` lines.  Keying
    by the slugified text made one row's state print on **every** line sharing that text, so the export disagreed with
    its own comparison table - the one thing the two documents are supposed to make impossible.  A number is not a
    stable identity across an upstream edit, which is why the joins elsewhere hang from the slug; inside one document,
    in one export run, the number is the only key that cannot collide.
    """
    out: list[str] = []
    seen = 0
    for raw in document.splitlines():
        match = CHECKBOX.match(raw)
        if not match:
            out.append(raw)
            continue
        seen += 1
        indent, _mark, text = match.group(1), match.group(2), match.group(3).strip()
        state = states.get(seen)
        if not state:
            out.append(raw)
            continue
        checked, suffix = state
        out.append(f"{indent}- [{checked}] {text}{suffix}")
    marked = "\n".join(out)
    # Fidelity: a document that ended with a newline still does, so an export with no states is the document
    # byte for byte.  A report that silently reformats the contract is a report a reviewer cannot diff against it.
    return marked + ("\n" if document.endswith("\n") else "")
