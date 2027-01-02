"""The campaign export: the upstream checklist, marked by the comparison classes, linked to both sides' evidence.

This is the markdown a reviewer pastes into a pull request, and it is generated from the **same** comparison table the
campaign page renders (`hub.comparison.table`, reached through `hub.campaigns.campaign_comparison`).  Section 5.6 says
the page and the export disagreeing is a bug by definition, so there is no second counting rule here: the header's
counts come from `comparison.headline(rows)`, the marks come from the rows' classes, and the class names are the
glossary's.

What each class marks
---------------------
Rendering is rules-based per class (decision 11.6), with the COSMIC regression checklists as the reference shape:

* `proven` - `[x]`, and for two tests nothing more is owed: passed on the baseline and on the candidate.  A line a
  person checked by hand on both sides earns the same mark plus one sentence naming the sessions it came from
  (acceptance criterion 4) - the class is the same, the evidence is not, and this document is the thing a reviewer
  pastes into a pull request.
* `regression` - `[ ]` and **REGRESSION** in words: passed on A, failed on B.  This is the line a reviewer is reading
  the document for, so it also appears at the top.
* `fixed` - `[x]`, noted as improving on the candidate.
* `failing both` - `[ ]`, stated as not this change's doing and still broken, because leaving it unchecked with no
  sentence would read as a regression.
* `candidate only` / `baseline only` - `[ ]`, stated as measured on one side only: one verdict is an observation and
  not a comparison.
* `no verdict` - `[ ]`, with the reason, and the reason is always one of four absences or the two verdicts quoted:
  "no test in this project covers this line yet", "a check a person makes by hand, and no session has recorded a
  verdict", "this lab cannot provide what the check needs", "a test exists and neither run selected it".  A silently
  unchecked box is the one thing every one of these must never become.

A parent line keeps the rule the pair export uses: upstream wrote two switchable-graphics headings as checkboxes, no
test settles a heading, so the mark comes from its sub-items and the sentence counts them.

Lines this project **added** to the checklist (`docs/additions/<suite>.md`) are exported in their own section, marked
by the same rules and labelled as ours - never spliced into upstream's text.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from hub import builds, checklist_doc, vocabulary as words
from hub import campaigns
from hub.comparison import counts_sentence, top_level
from hub.qareport import ROOT, blob, commit_of, repository

#: The mark each comparison class earns.  The **sentence** comes from the row's own reason, which
#: `hub.vocabulary.compare` wrote - one wording per fact, so the campaign page, the table and the export cannot each
#: phrase the same class differently.  `None` for `no verdict` means the sentence is the row's absence reason instead,
#: and that is the difference between naming a gap and naming a result.
MARK = {
    words.PROVEN: "x",
    words.REGRESSION: " ",
    words.FIXED: "x",
    words.FAILING_BOTH: " ",
    words.CANDIDATE_ONLY: " ",
    words.BASELINE_ONLY: " ",
    words.NO_VERDICT: " ",
}

#: Framing this export adds to a class's own sentence, because a reviewer reading a marked checklist needs to know
#: whether to act.  A regression is the reason the document exists; a line failing on both sides is not this change's
#: fault and should not be read as one.
FRAMING = {
    words.REGRESSION: "**REGRESSION**",
    words.FAILING_BOTH: "not this change's doing, and still broken",
}

#: Four absences, four sentences.  A reviewer who cannot tell them apart starts fixing the wrong one, which is why
#: this list is closed: a fifth absence has to be added to the vocabulary first, where its pins are.
ABSENCE_SENTENCE = {
    words.NO_TEST_YET: "no test in this project covers this line yet",
    words.MANUAL_PENDING: "a check a person makes by hand, and no session has recorded a verdict on either side",
    words.NEEDS_STAND_IN: "this lab cannot provide what this check needs",
    words.DESELECTED: "a test exists and covers this line; neither run selected it",
}

#: Which rule produced a mark, printed beside it when it is not the ordinary one, so a reader comparing two exports
#: can see that a parent line was settled by its sub-items and every other line by the two sides.
RULE_LABEL = {
    words.CANDIDATE_ONLY: "one side only",
    words.BASELINE_ONLY: "one side only",
    # No entry for `no verdict`, and that absence is deliberate.  The class covers several different facts - neither
    # side recorded anything, one side recorded `unknown`, a line was never selected - and `hub.vocabulary.compare`
    # already writes each row's own sentence naming which ("baseline passed, candidate unknown").  A fixed label
    # saying "no verdict on either side" contradicted that sentence on rows where a side had spoken, which is the
    # export arguing with the table it was generated from.
}


def states(answer: dict[str, Any]) -> dict[int, tuple[str, str, str]]:
    """`{row n: (mark, sentence, which rule)}` for every checkbox in the campaign's comparison table.

    Same three-part shape the pair export uses, deliberately: a reader who knows one export can read the other, and
    the rule label is where a mark that means something weaker says so.
    """
    out: dict[int, tuple[str, str, str]] = {}
    for row in answer.get("rows") or []:
        cls = str(row.get("comparison") or words.NO_VERDICT)
        mark = MARK.get(cls, " ")
        reason = str(row.get("reason") or "")
        absence = str(row.get("absence") or "")
        hands = row.get("manual") or {}
        by_hand = bool(hands.get("baseline")) or bool(hands.get("candidate"))
        if cls == words.NO_VERDICT:
            note = ABSENCE_SENTENCE.get(absence) or reason or "neither side settled this line"
        elif cls == words.PROVEN:
            # A line settled by two tests owes no sentence - that is the ordinary case section 5.6 describes.  A line
            # settled by a person does: the mark is the same, the evidence is not, and a reviewer deciding whether to
            # trust a check mark is entitled to know which kind they are looking at.
            note = reason if by_hand else ""
        elif cls in FRAMING:
            note = f"{FRAMING[cls]}: {reason}" if cls == words.REGRESSION else f"{reason} - {FRAMING[cls]}"
        else:
            note = reason
        rule = RULE_LABEL.get(cls, "")
        if row.get("children"):
            rule = "a parent line, decided by its sub-items"
            note = reason or note
        if by_hand:
            rule = f"{rule}; " if rule else ""
            rule += "a person recorded this line by hand, in a session on one of the two runs"
        out[int(row["n"])] = (mark, note, rule)
    return out


def links(row: dict[str, Any], answer: dict[str, Any], suite: str, *, base: str = "") -> list[str]:
    """The links behind one checkbox: its own page, then each side's run and the evidence that settled it.

    Every verdict is one click from its proof, which is acceptance criterion 6, and the two sides are labelled A and B
    because a link that does not say which build it proves cannot support a claim about a build.  A verdict a person
    recorded links the **session** they recorded it in, and the capture that ran while they were doing it: a reviewer
    who cannot open what a hand check saw has been handed an assertion, not evidence.
    """
    out = [f"[this checkbox]({base}/checklist/{suite}/{row['n']})"]
    for which, short in (("baseline", "A"), ("candidate", "B")):
        side = answer.get(which) or {}
        if not side.get("run_id"):
            continue
        host, run_id = str(side.get("host") or ""), str(side.get("run_id") or "")
        out.append(f"[{short} run `{run_id}`]({base}/runs/{run_id})")
        for name in (row.get("evidence") or {}).get(f"{which}_ids") or []:
            out.append(f"[`{name}` {short} evidence]({base}/bundle/{host}/{run_id}/items/{name})")
        for record in (row.get("manual") or {}).get(which) or []:
            session = str(record.get("session") or "")
            if session:
                out.append(f"[{short} session `{session}`]({base}/sessions/{session})")
            for path in record.get("evidence") or []:
                out.append(f"[{short} capture taken by hand]({base}/bundle/{host}/{run_id}/{path})")
    observed = (row.get("evidence") or {}).get("observed_ids") or []
    if observed and not any(side.get("run_id") for side in (answer.get("baseline"), answer.get("candidate"))):
        out.append("*looked at: " + ", ".join(f"`{name}`" for name in observed) + " - settles nothing*")
    return out


def side_line(which: str, answer: dict[str, Any], machine: Any,
              expectation: dict[str, Any] | None = None) -> str:
    """One side, in the words a reviewer needs: package version, commit tail, box model, run, and how it was chosen.

    The build claim is stated, not assumed.  A version string with a commit tail is only what the run *says* it
    installed; what the hub checked that against is `build_verdict`, recorded when the run was collected.  A measured
    candidate that failed that check used to print its version and a commit and nothing else, so a reviewer reading
    only this document was told "B run `<id>`" and never learned the run did not prove it ran the PR's build - the one
    fact that decides whether any B verdict in the table is about this PR at all.

    An unmeasured side names the build it is waiting for when the campaign resolved one.  "not measured" on its own
    left a reader unable to say what the missing run was supposed to install, which is the question this document is
    most often opened to answer.
    """
    side = answer.get(which) or {}
    label = "baseline (A)" if which == "baseline" else "candidate (B)"
    if not side.get("run_id"):
        extra = " (a fresh run was requested and has not been measured)" if side.get("source") == "requested" else ""
        asked = campaigns.asked_to_install(expectation, which)
        if asked:
            extra += f" - a run from this campaign would be asked to install `{asked}`"
        return f"| {label} | not measured{extra} | — | — |"
    version = str(side.get("version") or "")
    commit = commit_of(version)
    build = f"`{version}` (commit {commit})" if commit else \
            (f"`{version}` (no commit tail in this version, so the commit was never checked)" if version
             else "package version not recorded")
    claim = builds.build_claim(side.get("build_verdict"))
    build += f" - {claim}"
    # The same qualifier the campaign page prints: when the build answer was read is part of what it is worth, and a
    # document that dropped it would present a recovered run's post-run answer as the run's own preflight.
    measured = str(side.get("build_measured") or "")
    if measured:
        build += f" (read {measured})"
    model = str(machine(str(side.get("host") or "")).get("model") or "model not reported")
    return f"| {label} | {build} | {model} | `{side.get('run_id')}` |"


def header(answer: dict[str, Any], manifest: dict[str, Any], *, base: str = "",
           machine: Any = lambda host: {}) -> list[str]:
    """Which two builds, which boxes, what the comparison came to, and what went wrong - before a single box.

    The counts are the campaign page's counts, from `comparison.headline`: same rows, same classes, same rule.  A
    document whose totals were computed a second way is the bug section 5.6 forbids.
    """
    headline = answer.get("headline") or {}
    counts = headline.get("counts") or {}
    rows = answer.get("rows") or []
    claims = top_level(rows)
    campaign = answer.get("campaign") or {}
    suite = str(answer.get("suite") or "")
    # Counted over the claims, because that is what the "of N claims" figure counts: the same mixture of levels the
    # counts line refuses is a mixture this sentence would make twice.
    upstreams = sum(1 for row in claims if row.get("upstream", True))
    ours = len(claims) - upstreams
    composition = f" ({upstreams} upstream, {ours} this project added)" if ours else ""
    #: The document-level fact, kept apart: how many lines this project's additions file contributed to the checklist,
    #  whether or not one of them nests under a heading.
    ours_all = len(rows) - sum(1 for row in rows if row.get("upstream", True))
    out = [f"# Regression checklist: {campaign.get('repo') or ''} {campaign.get('branch') or ''}".strip(),
           "",
           f"Checklist: <{blob(manifest)}> (document sha256 `{manifest.get('document_sha256')}`)."]
    if manifest.get("additions_sha256"):
        out += ["", f"Additions: `docs/additions/{suite}.md` (sha256 `{manifest['additions_sha256']}`) - "
                    f"{ours_all} line(s) this project added, joined by the same quote rule and marked as ours below."]
    out += ["",
            "A box is marked when the comparison settles it: proven (passed on both sides) or fixed (failed on the "
            "baseline, passing on the candidate).  Everything else is left unchecked with its reason beside the line "
            "- a regression, a failure on both sides, a line measured on one side only, and each kind of absence each "
            "get their own sentence.",
            "",
            "| side | package it was measured on | box | run |",
            "| --- | --- | --- | --- |",
            side_line("baseline", answer, machine, campaign.get("expectation")),
            side_line("candidate", answer, machine, campaign.get("expectation")),
            "",
            f"Branch `{campaign.get('branch') or 'not stated'}`; opened "
            f"{campaign.get('created') or 'not stated'}.",
            "",
            # The state word the campaign page's banner carries, plus the sentence saying what is holding it open.
            # Criterion 7 asks the document and the page to agree, and the case where they most need to agree is the
            # one where the numbers below are real but are not a release answer: a side whose run never established
            # which build it was taken on.
            *([f"Campaign state: **{answer['state']}**" + (f" - {answer['status_note']}"
               if answer.get("status_note") else "")] if answer.get("state") else []),
            "",
            f"Result: {counts.get(words.PROVEN, 0)} proven, {counts.get(words.REGRESSION, 0)} regression(s), "
            f"{counts.get(words.FIXED, 0)} fixed, {counts.get(words.FAILING_BOTH, 0)} failing both, "
            f"{counts.get(words.CANDIDATE_ONLY, 0)} candidate only, {counts.get(words.BASELINE_ONLY, 0)} baseline "
            f"only, {counts.get(words.NO_VERDICT, 0)} no verdict - of {headline.get('total', len(rows))} "
            f"claims this checklist makes{composition}.  {counts_sentence(headline)}",
            ""]
    regressions = headline.get("regressions") or []
    if regressions:
        out += ["**Regressions** - passed on the baseline, failed on the candidate:", ""]
        out += [f"- line {row['n']}: {row['checkbox']}" for row in regressions]
        out.append("")
    failing = headline.get("failing_both") or []
    if failing:
        out += ["**Failing on both sides** - not this change's doing, and still broken:", ""]
        out += [f"- line {row['n']}: {row['checkbox']}" for row in failing]
        out.append("")
    if answer.get("failures"):
        out += ["**Runs that failed to collect** - the hub losing evidence, not a result about the software:", ""]
        out += [f"- {failure.get('host')}: {failure.get('reason')}" for failure in answer["failures"]]
        out.append("")
    if not answer.get("rows"):
        out += ["**No comparison yet**: both sides need a measured run of this checklist, so nothing below can be "
                "called proven.", ""]
    repo = repository(manifest)
    if repo:
        out += [f"Commit tails name builds in <https://github.com/{repo}>.", ""]
    if not base:
        out += ["*Links are hub-relative. Set **Resources → base URL** in the hub's settings for absolute links a "
                "pull request can resolve.*", ""]
    return out


def marked_documents(answer: dict[str, Any], suite: str, mark_states: dict[int, tuple[str, str, str]], *,
                     base: str = "", root: Path | None = None) -> str:
    """Upstream's document, marked; then ours, in its own section.

    The row numbers in a comparison table are the manifest's, which number our lines after upstream's in the same
    order, so the additions section reaches them with the same offset the pair export uses.  Wording, order and
    sectioning are shared with that export on purpose: two exports that differ only in how a mark is earned must not
    also differ in what a mark looks like.
    """
    rows_by_n = {int(row["n"]): row for row in answer.get("rows") or []}

    def mark_for(row_n: int, line_n: int, into: dict[int, tuple[str, str]]) -> None:
        state = mark_states.get(row_n)
        if not state:
            return
        mark, note, rule = state
        row = rows_by_n.get(row_n)
        pieces = [note] if note else []
        if rule:
            pieces.append(f"*{rule}*")
        row_links = links(row, answer, suite, base=base) if row else []
        suffix = ("  — " + "; ".join(pieces)) if pieces else ""
        into[line_n] = (mark, suffix + (" · " + " · ".join(row_links) if row_links else ""))

    document = checklist_doc.load(suite, root or ROOT)[0]
    lines = checklist_doc.parse(document)
    states_map: dict[int, tuple[str, str]] = {}
    for line in lines:
        mark_for(line.n, line.n, states_map)
    out = checklist_doc.reemit(document, states_map) + "\n"

    additions_document, addition_lines = checklist_doc.load_additions(suite, root or ROOT)
    if addition_lines:
        offset = len(lines)
        addition_states: dict[int, tuple[str, str]] = {}
        for line in addition_lines:
            mark_for(offset + line.n, line.n, addition_states)
        out += ("\n## Additions this project makes\n\n"
                "The lines below are **not upstream's**: they are claims this project's tests settle that "
                f"`TESTING.md` never asks, from `docs/additions/{suite}.md`. Same marks, same rules, and their "
                "checkbox pages say so too.\n\n"
                + checklist_doc.reemit(additions_document, addition_states) + "\n")
    return out


def export(answer: dict[str, Any], manifest: dict[str, Any], *, base: str = "",
           root: Path | None = None, machine: Any = lambda host: {}) -> str:
    """The campaign's markdown: the header's counts, then the contract itself, marked by the comparison."""
    suite = str(answer.get("suite") or "")
    mark_states = states(answer)
    out = "\n".join(header(answer, manifest, base=base, machine=machine)) + "\n"
    return out + marked_documents(answer, suite, mark_states, base=base, root=root)
