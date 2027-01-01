"""The comparison table: one checkbox per row, both sides' verdicts, one class, one counting rule.

This module exists so the campaign page and the markdown export cannot disagree (issue #1, acceptance criterion 7):
both call `table()` and both render what it returns, so a count that differs between the two is a bug by definition
rather than a plausible-looking difference in wording.

It takes the two things a comparison is actually made of - the checklist, and one run's verdicts per side - and
nothing else.  It does not read the store, so it can be pointed at any two runs in history (acceptance criterion 5:
any two historical runs of one checklist, compared per checkbox) as well as at a campaign's chosen pair.

Three rules do the work:

* **A checkbox's verdict comes from its coverage, not from a test name.**  A line is covered by the ids its test
  declares *and* by the hand join keys the decisions file declares for it (`manual_ids`); each side's verdict is what
  that side recorded for those ids.  A line with no ids at all has an absence reason (`no test yet`, `manual pending`,
  `needs stand-in`), which is not a verdict and is never counted as one.
* **A person's verdict and a test's verdict go through the same rule.**  A hand-recorded verdict arrives as a verdict
  on one side - `passed` or `failed` - and `compare()` decides its class exactly as it decides a machine's, which is
  what lets a checkbox checked by hand on both sides come out `proven` (issue #1, acceptance criterion 4).  Where both
  kinds exist for one line, the test's verdict is the one shown and the disagreement is written into the row: neither
  is dropped, and neither silently overrules the other.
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


def _side(item: dict[str, Any], recorded: dict[str, str], records: dict[str, dict[str, Any]],
          *, coverage: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """One side's answer for one checkbox, from both kinds of witness.

    `recorded` is what that run's bundle measured, keyed by coverage id.  `records` is what a person recorded in a
    sealed manual session, keyed by the same line's hand join key, each value carrying `{verdict, session, at, note}`.
    The join keys a human uses come from the checklist itself (`manual_ids`), which is the same convention
    `hub.checklist.coverage` joins the item index with - a hand verdict that reached the checkbox page but not the
    comparison would be a verdict with half a home.

    The rule when both speak is declared, not inferred: the test's verdict is the one the row carries, because it is
    reproducible on a box, and the person's verdict is kept beside it as a disagreement when they differ.  Silently
    preferring either one would throw away a fact - a machine that disagrees with a person is exactly the kind of
    thing a reviewer needs to see.
    """
    auto_ids = list((coverage or {}).get(str(item.get("slug")), []) or [str(name) for name in item.get("items") or []])
    hand_ids = [str(name) for name in item.get("manual_ids") or []]
    machine, machine_ids = _side_verdict(auto_ids, recorded)
    hand_seen = [(name, words.verdict_of((records.get(name) or {}).get("verdict"))) for name in hand_ids
                 if records.get(name)]
    hand: str | None = None
    if hand_seen:
        values = {verdict for _name, verdict in hand_seen}
        hand = (words.FAILED if words.FAILED in values else words.UNKNOWN if words.UNKNOWN in values
                else words.PASSED if words.PASSED in values else words.NOT_RUN)
    verdict = machine if machine is not None else hand
    disagreement = ""
    if machine is not None and hand is not None and machine != hand:
        disagreement = (f"a person recorded {hand} and this run's test recorded {machine} for the same line")
    return {"verdict": verdict,
            "auto_ids": machine_ids, "hand_ids": [name for name, _verdict in hand_seen],
            "hand": [dict(records[name], id=name) for name in hand_ids if records.get(name)],
            "disagreement": disagreement, "coverage": auto_ids + [name for name in hand_ids
                                                                  if name not in auto_ids]}


def _absence(item: dict[str, Any], auto_ids: list[str], hand_ids: list[str],
             a: str | None, b: str | None, cls: str) -> str:
    """Why a line has no answer, in one of the vocabulary's four absences - or nothing, when the reason is elsewhere.

    The mode recorded in the checklist decides `no test yet` from `manual pending` from `needs stand-in`; a side that
    simply has no verdict - or recorded `not run` - while a test exists is `deselected`.  And when both sides produced
    a verdict and one of them was `unknown`, there is no absence to name at all: the class and its reason carry that
    fact, and inventing an absence here would be the site adding a sixteenth spelling of its own.

    A line with a declared hand join key is a line a person can settle, so its absence is `manual pending` whatever
    its mode says - the mode explains why the *machine* does not settle it, which is a different fact.  That is a
    decision, and it is why this function takes the two id kinds apart instead of one merged list.
    """
    if words.settled(cls):
        return ""
    silent = [verdict for verdict in (a, b) if verdict is None or verdict == words.NOT_RUN]
    if not silent:
        return ""
    if auto_ids:
        return words.DESELECTED
    if hand_ids or str(item.get("mode") or "") == "manual":
        return words.MANUAL_PENDING
    if str(item.get("mode") or "") in ("needs-stand-in", "not-automated"):
        return words.NEEDS_STAND_IN
    return words.NO_TEST_YET


def _hand_sentence(row_manual: dict[str, list[dict[str, Any]]]) -> str:
    """How much of this line came from a person, said once, in the row.

    The wording lives here because the campaign page and the export print the same row (acceptance criterion 7): a
    sentence about *how a verdict was made* that one of them added at render time would be exactly the kind of
    difference the spec calls a bug by definition.  `proven` by two hands and `proven` by two tests are the same class
    and different evidence, and a reviewer pasting this into a pull request needs to know which one they are reading.
    """
    sides = [side for side in ("baseline", "candidate") if row_manual.get(side)]
    if not sides:
        return ""
    sessions = ", ".join(sorted({str(record.get("session") or "") for side in sides
                                 for record in row_manual[side]}))
    if len(sides) == 2:
        return f"recorded by hand on both sides (session {sessions})"
    which = sides[0]
    return f"recorded by hand on the {which} side (session {sessions}); the other side came from this run's test"


def table(manifest: dict[str, Any], baseline: dict[str, str], candidate: dict[str, str], *,
          coverage: dict[str, list[str]] | None = None,
          manual: dict[str, dict[str, dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    """Every checkbox of one checklist, with both sides and the class two sides make.

    `baseline` and `candidate` map a coverage id to the verdict one run recorded for it.  `coverage` can override the
    ids a line is covered by (a campaign may scope a run); by default the manifest's join is used, which is the same
    join the checklist pages show.  `manual` carries each side's hand-recorded verdicts, keyed the same way, and a
    side that has none answers `{}` - the absence of a session is not a verdict.
    """
    items = manifest.get("items") or []
    hands = manual or {}
    rows: list[dict[str, Any]] = []
    for item in items:
        a = _side(item, baseline, hands.get("baseline") or {}, coverage=coverage)
        b = _side(item, candidate, hands.get("candidate") or {}, coverage=coverage)
        cls, reason = words.compare(a["verdict"], b["verdict"])
        # The absence rule is asked about the ids this line *declares*, not the ids each side recorded: "a test exists
        # and this run did not select it" (`not run`) and "no test exists for this line" are different facts, and
        # filtering the ids first would collapse the first into the second.
        declared = list((coverage or {}).get(str(item.get("slug")), [])
                        or [str(name) for name in item.get("items") or []])
        hand_declared = [str(name) for name in item.get("manual_ids") or []]
        absence = _absence(item, declared, hand_declared, a["verdict"], b["verdict"], cls)
        row_manual = {"baseline": a["hand"], "candidate": b["hand"]}
        disagreement = "; ".join(text for text in (a["disagreement"], b["disagreement"]) if text)
        if disagreement:
            # The row has to say it out loud, in the same place the class is stated: a line where a person and a
            # test disagree is not settled by picking one, and `proven` would be a lie either way.
            reason = f"{reason} - {disagreement}" if reason else disagreement
        if by_hand := _hand_sentence(row_manual):
            reason = f"{reason} - {by_hand}" if reason else by_hand
        rows.append({
            "n": item.get("n"), "slug": item.get("slug"), "checkbox": item.get("checkbox"),
            "section": item.get("section"), "subsection": item.get("subsection"),
            "upstream": bool(item.get("upstream", True)),
            "coverage": a["coverage"], "observed": [str(name) for name in item.get("observed") or []],
            "baseline": a["verdict"], "candidate": b["verdict"], "comparison": cls, "reason": reason,
            "absence": absence,
            "evidence": {"baseline_ids": a["auto_ids"], "candidate_ids": b["auto_ids"],
                         "baseline_hand": a["hand_ids"], "candidate_hand": b["hand_ids"],
                         # An id that only *looked* at the area settles nothing, and the row says so rather than
                         # leaving the reviewer to discover it by opening each one.
                         "observed_ids": [str(name) for name in item.get("observed") or []]},
            # The hand records behind this line, per side, so the page and the export can cite the session a verdict
            # came from instead of asserting it was made by a test.
            "manual": row_manual,
            "disagreement": disagreement,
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
    sub-items are **answered** and what classes they were, because upstream wrote two switchable-graphics headings as
    checkboxes and no test settles a heading.  "Answered" is the word on purpose (issue #3): `fixed` is an answer, and a
    sentence that counts only `proven` children reports an answer as a gap.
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
        answered = sum(1 for cls in classes if words.settled(cls))
        proven = sum(1 for cls in classes if cls == words.PROVEN)
        row["comparison"] = candidate_class
        if proven == len(children):
            row["reason"] = f"{proven} of {len(children)} sub-items proven"
        else:
            # Issue #3.  The old sentence counted only `proven` children, so a heading with one `fixed` child and one
            # `proven` child - two answers, one of them "it used to fail and this build fixed it" - read "1 of 2
            # sub-items proven", and the only thing a reader could infer about the other child was that it was
            # unproven.  Counting **answers** is what the class list actually means, and naming the classes is what
            # stops a count from hiding the difference between `fixed`, `no verdict` and `regression`.  The classes are
            # listed in `COMPARISON_ORDER` - worst first - because that is the order every other table on this site
            # ranks them in, so a reader who meets the list twice meets it the same way round.
            kinds = ", ".join(f"{classes.count(cls)} {cls}" for cls in words.COMPARISON_ORDER if cls in classes)
            row["reason"] = f"{answered} of {len(children)} sub-items answered ({kinds})"
        row["absence"] = "" if words.settled(candidate_class) else \
            "; ".join(sorted({str(child["absence"]) for child in children if child.get("absence")}))
        row["children"] = [child["n"] for child in children]
        row["coverage"] = sorted({name for child in children for name in child["coverage"]})
        # A disagreement under a heading belongs to the heading too.  The parent's own sentence counts its
        # sub-items, and a count that quietly averaged away "a person and a test disagree about item 12" would
        # make the heading less informative than the line under it.
        row["disagreement"] = "; ".join(sorted({str(child["disagreement"]) for child in children
                                                if child.get("disagreement")}))
        if row["disagreement"]:
            row["reason"] = f"{row['reason']} - {row['disagreement']}"
        if by_hand := _hand_sentence(row["manual"]):
            row["reason"] = f"{row['reason']} - {by_hand}"
        for side in ("baseline", "candidate"):
            row["manual"][side] = [record for child in children for record in child["manual"][side]]
            row["evidence"][f"{side}_hand"] = sorted({name for child in children
                                                      for name in child["evidence"][f"{side}_hand"]})


def counts_sentence(headline: dict[str, Any]) -> str:
    """The one sentence that says what the counts counted, shared by the campaign page and the export.

    Written once on purpose: criterion 7 asks the document and the page to show identical counts, and two sentences
    that mean the same thing but are typed twice are how they stop agreeing.  The sentence names both levels, because
    a number that does not say whether it includes sub-items is a number a reader cannot compare with the checklist.
    """
    settled = headline.get("settled", 0)
    total = headline.get("total", 0)
    subitems = headline.get("subitems", 0)
    out = (f"{settled} of {total} claims this checklist makes have a comparison that is an answer; the rest are "
           "absences, and each one says why.")
    if subitems:
        out += (f" {subitems} sub-item line(s) under a heading are not counted here: each one is part of its "
                "heading's claim, and the heading says how many of its sub-items are proven.  They are still listed "
                "in the table and any of them that regressed is named in the attention lists.")
    return out


def top_level(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines that carry a claim on their own: every line that is not someone else's sub-step.

    A parent heading stays - it is the claim - and it already inherited its children's worst class in `_apply_parents`.
    A child does not: upstream wrote a heading as a checkbox and put the actual claims underneath it, so a child is a
    fragment of a claim, not a second claim.  Counting fragments at the top level is how "proven 12" appears above a
    campaign that has 10 things to prove.
    """
    return [row for row in rows if row.get("depth", 0) in (0, None)]


def headline(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The counts a campaign page leads with, and the regressions it lists first.

    One counting rule, used by the page and the export alike: `counts` is every class that exists **among the top-level
    claims**, `attention` is the rows that are answers about the product going wrong, and `settled` counts only classes
    that are answers (`proven`, `regression`, `fixed`, `failing both`) so an absence never inflates a total.

    The sub-items are counted apart, in `subitem_counts`, and never folded into the top-level numbers: a checkbox under
    a heading is a piece of that heading's claim, so it belongs on the table and in its parent's "sub-items 11 of 14
    proven", not beside the claims as a second one.  They are still counted - hiding them would hide work that was done -
    just under a label that says what they are.

    `attention` deliberately spans every row, sub-items included: a fragment that regressed is a regression someone has
    to look at, even though it does not add to the count of things this campaign had to prove.
    """
    claims = top_level(rows)
    claim_ids = {id(row) for row in claims}
    counts = {cls: 0 for cls in words.COMPARISON_CLASSES}
    for row in claims:
        counts[str(row["comparison"])] = counts.get(str(row["comparison"]), 0) + 1
    subitems = {cls: 0 for cls in words.COMPARISON_CLASSES}
    for row in rows:
        if id(row) not in claim_ids:
            subitems[str(row["comparison"])] = subitems.get(str(row["comparison"]), 0) + 1
    attention = [row for row in rows if str(row["comparison"]) in words.NEEDS_ATTENTION]
    return {
        "counts": counts,
        "total": len(claims),
        "subitem_counts": subitems,
        "subitems": len(rows) - len(claims),
        "settled": sum(count for cls, count in counts.items() if words.settled(cls)),
        "proven": counts[words.PROVEN],
        "regressions": [row for row in attention if str(row["comparison"]) == words.REGRESSION],
        "failing_both": [row for row in attention if str(row["comparison"]) == words.FAILING_BOTH],
        "absences": [row for row in claims if not words.settled(str(row["comparison"]))],
    }
