"""The comparison table: one checkbox per row, both sides' verdicts, one class, one counting rule.

This module exists so the campaign page and the markdown export cannot disagree (issue #1, acceptance criterion 7):
both call `table()` and both render what it returns, so a count that differs between the two is a bug by definition
rather than a plausible-looking difference in wording.

It takes the two things a comparison is actually made of - the checklist, and one run's verdicts per side - and
nothing else.  It does not read the store, so it can be pointed at any two runs in history (acceptance criterion 5:
any two historical runs of one checklist, compared per checkbox) as well as at a campaign's chosen pair.

Three rules do the work:

* **A checkbox's verdict comes from its coverage, not from a test name.**  A line is covered by the ids its test
  declares; each side's verdict is what the run recorded for those ids.  A line with no ids has an absence reason
  (`no test yet`, `manual pending`, `needs stand-in`), which is not a verdict and is never counted as one.
* **Absence is an attribute, not a class.**  `deselected` (a test exists, this run did not make it) hangs off the row
  beside `no verdict`, because the fix is a different selection, not a different product.
* **A parent line is decided by its children**, and says how many of them are proven - because upstream wrote two
  switchable-graphics headings as checkboxes themselves, and no test settles a heading.
"""
from __future__ import annotations

from typing import Any

from hub import vocabulary as words

#: One row, as the page and the export both receive it.
ROW_KEYS = ("n", "slug", "checkbox", "section", "subsection", "upstream", "coverage",
            "baseline", "candidate", "comparison", "reason", "absence", "evidence")


def _side_verdict(ids: list[str], recorded: dict[str, str]) -> tuple[str | None, list[str]]:
    """What one side says about one checkbox, and which of its coverage ids said it.

    Several ids can cover one line (item 1 has a disconnect test and a join test).  They are combined by the worst
    answer, because a line where one half failed is not proven: `failed` beats `passed`, which beats `unknown`.  No
    id recorded at all is `None` - that side has nothing to say - which is a different fact from `not run`.
    """
    seen = [(name, recorded[name]) for name in ids if name in recorded]
    if not seen:
        return None, []
    verdicts = {str(verdict) for _name, verdict in seen}
    if words.FAILED in verdicts:
        verdict = words.FAILED
    elif words.UNKNOWN in verdicts:
        verdict = words.UNKNOWN
    elif words.PASSED in verdicts:
        verdict = words.PASSED
    else:
        verdict = words.NOT_RUN
    return verdict, [name for name, _verdict in seen]


def _absence(item: dict[str, Any], ids: list[str], a: str | None, b: str | None, cls: str) -> str:
    """Why a line has no answer, in one of the vocabulary's four absences - or nothing, when the reason is elsewhere.

    The mode recorded in the checklist decides `no test yet` from `manual pending` from `needs stand-in`; a side that
    simply has no verdict - or recorded `not run` - while a test exists is `deselected`.  And when both sides produced
    a verdict and one of them was `unknown`, there is no absence to name at all: the class and its reason carry that
    fact, and inventing an absence here would be the site adding a sixteenth spelling of its own.
    """
    if words.settled(cls):
        return ""
    silent = [verdict for verdict in (a, b) if verdict is None or verdict == words.NOT_RUN]
    if not silent:
        return ""
    if ids:
        return words.DESELECTED
    mode = str(item.get("mode") or "")
    if mode == "manual":
        return words.MANUAL_PENDING
    if mode in ("needs-stand-in", "not-automated"):
        return words.NEEDS_STAND_IN
    return words.NO_TEST_YET


def table(manifest: dict[str, Any], baseline: dict[str, str], candidate: dict[str, str],
          *, coverage: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """Every checkbox of one checklist, with both sides and the class two sides make.

    `baseline` and `candidate` map a coverage id to the verdict one run recorded for it.  `coverage` can override the
    ids a line is covered by (a campaign may scope a run); by default the manifest's join is used, which is the same
    join the checklist pages show.
    """
    items = manifest.get("items") or []
    rows: list[dict[str, Any]] = []
    for item in items:
        ids = list((coverage or {}).get(str(item.get("slug")), []) or [str(name) for name in item.get("items") or []])
        observed = [str(name) for name in item.get("observed") or []]
        a, a_ids = _side_verdict(ids, baseline)
        b, b_ids = _side_verdict(ids, candidate)
        cls, reason = words.compare(a, b)
        absence = _absence(item, ids, a, b, cls)
        rows.append({
            "n": item.get("n"), "slug": item.get("slug"), "checkbox": item.get("checkbox"),
            "section": item.get("section"), "subsection": item.get("subsection"),
            "upstream": bool(item.get("upstream", True)),
            "coverage": ids, "observed": observed,
            "baseline": a, "candidate": b, "comparison": cls, "reason": reason, "absence": absence,
            "evidence": {"baseline_ids": a_ids, "candidate_ids": b_ids,
                         # An id that only *looked* at the area settles nothing, and the row says so rather than
                         # leaving the reviewer to discover it by opening each one.
                         "observed_ids": observed},
            "depth": item.get("depth", 0), "parent": item.get("parent"), "mode": item.get("mode"),
        })
    _apply_parents(rows)
    return rows


def children_of(rows: list[dict[str, Any]]) -> dict[int, list[int]]:
    """`{parent row n: [child row n, …]}`, recovered from the parse's depth.

    One implementation, used by the comparison table and by both exports.  Upstream nests children under a parent
    checkbox and the faithful parser records `depth`; the nearest preceding row one level up is that row's parent.
    Text is not used, because the same parent text (`Laptop with switchable graphics:`) heads two different lists in
    one document and matching on text would merge them into one parent with twice the children.
    """
    out: dict[int, list[int]] = {}
    stack: list[tuple[int, int]] = []
    for row in rows:
        depth = int(row.get("depth") or 0)
        while stack and stack[-1][0] >= depth:
            stack.pop()
        if stack:
            out.setdefault(stack[-1][1], []).append(int(row["n"]))
        stack.append((depth, int(row["n"])))
    return out


def _apply_parents(rows: list[dict[str, Any]]) -> None:
    """A parent line is decided by its sub-items, in the vocabulary's order: worst class first.

    A parent is `proven` only when every child is proven; one regression anywhere in the children makes the parent a
    regression, because a heading that contains a broken claim is a broken claim.  The line then says how many of its
    sub-items are proven, because upstream wrote two switchable-graphics headings as checkboxes and no test settles a
    heading.
    """
    by_n = {int(row["n"]): row for row in rows}
    for parent_n, child_ns in children_of(rows).items():
        row = by_n.get(parent_n)
        children = [by_n[child] for child in child_ns if child in by_n]
        if not row or not children:
            continue
        classes = [str(child["comparison"]) for child in children]
        for candidate_class in words.COMPARISON_ORDER:
            if candidate_class in classes:
                break
        else:
            candidate_class = words.NO_VERDICT
        proven = sum(1 for cls in classes if cls == words.PROVEN)
        row["comparison"] = candidate_class
        row["reason"] = f"{proven} of {len(children)} sub-items proven"
        row["absence"] = "" if words.settled(candidate_class) else \
            "; ".join(sorted({str(child["absence"]) for child in children if child.get("absence")}))
        row["children"] = [child["n"] for child in children]
        row["coverage"] = sorted({name for child in children for name in child["coverage"]})


def headline(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The counts a campaign page leads with, and the regressions it lists first.

    One counting rule, used by the page and the export alike: `counts` is every class that exists in the table,
    `attention` is the rows that are answers about the product going wrong, and `settled` counts only classes that
    are answers (`proven`, `regression`, `fixed`, `failing both`) so an absence never inflates a total.
    """
    counts = {cls: 0 for cls in words.COMPARISON_CLASSES}
    for row in rows:
        counts[str(row["comparison"])] = counts.get(str(row["comparison"]), 0) + 1
    attention = [row for row in rows if str(row["comparison"]) in words.NEEDS_ATTENTION]
    return {
        "counts": counts,
        "total": len(rows),
        "settled": sum(count for cls, count in counts.items() if words.settled(cls)),
        "proven": counts[words.PROVEN],
        "regressions": [row for row in attention if str(row["comparison"]) == words.REGRESSION],
        "failing_both": [row for row in attention if str(row["comparison"]) == words.FAILING_BOTH],
        "absences": [row for row in rows if not words.settled(str(row["comparison"]))],
    }
