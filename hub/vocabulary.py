"""One status vocabulary for the whole hub, defined once and used everywhere - including in URLs and colours.

The redesign spec (issue #1, section 6) asked for this because the site had grown sixteen spellings of absence:
"no verdict recorded", "not measured", "no coverage", "neither side", "one side only", "not comparable" and the rest
each carried a slightly different meaning on a slightly different page, and a reader comparing two pages could not
tell whether they were looking at the same fact.  A page that needs a paragraph to explain what its numbers do not
mean has the wrong numbers, so the meaning moves here, into named states, and the pages get one line each.

Six families, kept apart because they answer different questions:

* **verdicts** - what one checkbox measured on one side: `passed`, `failed`, `unknown` (it ran and no determination
  was possible), `not run`.
* **absence reasons** - attributes of a verdict, never verdicts themselves: `no test yet`, `manual pending`,
  `needs stand-in`, `deselected`.  "We do not have a test for this" and "this run did not select it" are different
  work for different people, and neither is a result about the product.
* **comparison classes** - what two sides say together: `proven`, `regression`, `fixed`, `failing both`,
  `candidate only`, `baseline only`, `no verdict`.  This is the headline of a campaign; a single side's count never is.
* **states** - a box's lifecycle, a campaign's lifecycle, and whether a manual session is still being filled in.

Colour follows meaning across all of them: green only for `passed` and `proven`, red only for `failed` and
`regression`, amber for `unknown` and anything waiting, grey for absence.  A reader who has learned one colour can
read any page in the site.
"""
from __future__ import annotations

from typing import Any

# --- verdicts ---------------------------------------------------------------------------------------------

PASSED, FAILED, UNKNOWN, NOT_RUN = "passed", "failed", "unknown", "not run"
VERDICTS = (PASSED, FAILED, UNKNOWN, NOT_RUN)

#: A verdict that settled nothing.  `not run` is deliberately not here: it is an absence, and absences are named by
#: a reason attribute, not smuggled in as a third kind of result.
UNSETTLED = (UNKNOWN,)

#: The harness's own result words, folded into the four verdicts, because the bundle speaks one dialect and the site
#: must speak another.  A skipped test ran nothing, so it is `not run`; an errored harness could not tell, so it is
#: `unknown`; a deselected test is `not run` too, and the reason it is missing is `deselected`, which is an attribute
#: of the row rather than a verdict of it.  An unrecognised word is `unknown`, never silently `passed`.
HARNESS_STATUSES = {
    "passed": PASSED, "failed": FAILED,
    "skipped": NOT_RUN, "deselected": NOT_RUN, "not_run": NOT_RUN, "not run": NOT_RUN, "": NOT_RUN,
    "error": UNKNOWN, "unknown": UNKNOWN,
}


def verdict_of(status: Any) -> str:
    """The verdict a harness status means, in the site's one vocabulary - or `unknown` if it means nothing known."""
    return HARNESS_STATUSES.get(str(status or "").strip().lower(), UNKNOWN)


def absence_of(status: Any) -> str:
    """The absence reason a harness status carries, when it carries one (`deselected` does, `passed` does not)."""
    return DESELECTED if str(status or "").strip().lower() == "deselected" else ""

# --- absence reasons (attributes, never verdicts) --------------------------------------------------------

NO_TEST_YET = "no test yet"
MANUAL_PENDING = "manual pending"
NEEDS_STAND_IN = "needs stand-in"
DESELECTED = "deselected"
ABSENCE_REASONS = (NO_TEST_YET, MANUAL_PENDING, NEEDS_STAND_IN, DESELECTED)

# --- comparison classes ---------------------------------------------------------------------------------

PROVEN = "proven"
REGRESSION = "regression"
FIXED = "fixed"
FAILING_BOTH = "failing both"
CANDIDATE_ONLY = "candidate only"
BASELINE_ONLY = "baseline only"
NO_VERDICT = "no verdict"
COMPARISON_CLASSES = (PROVEN, REGRESSION, FIXED, FAILING_BOTH, CANDIDATE_ONLY, BASELINE_ONLY, NO_VERDICT)

#: The order a campaign page lists classes in: what is wrong first, what is settled second, what is missing last.
#: The spec's own order, and the reason the headline can be generated from a table rather than written by hand.
COMPARISON_ORDER = (REGRESSION, FAILING_BOTH, NO_VERDICT, CANDIDATE_ONLY, BASELINE_ONLY, FIXED, PROVEN)

#: A class that means "this campaign has work outstanding".  Used to decide whether a campaign needs attention.
NEEDS_ATTENTION = (REGRESSION, FAILING_BOTH)

# --- box and campaign states ----------------------------------------------------------------------------

#: `not checked` exists for one shape the hub can genuinely be in: it has a row for a machine - migrated from an older
#: store, or typed in by hand - and has never since asked that machine anything.  It is not `unreachable` (the hub did
#: not try and fail) and not `provisioning` (nobody is setting it up), and inventing either of those would be the hub
#: reporting a contact it never made.
BOX_UNREACHABLE, BOX_PROVISIONING, BOX_READY, BOX_BUSY, BOX_ERROR = (
    "unreachable", "provisioning", "ready", "busy", "error")
BOX_UNCHECKED = "not checked"
BOX_STATES = (BOX_UNREACHABLE, BOX_PROVISIONING, BOX_READY, BOX_BUSY, BOX_ERROR, BOX_UNCHECKED)

CAMPAIGN_DRAFT, CAMPAIGN_RUNNING = "draft", "running"
CAMPAIGN_WAITING_MANUAL, CAMPAIGN_COMPLETE, CAMPAIGN_ERROR = "waiting on manual", "complete", "error"
CAMPAIGN_STATES = (CAMPAIGN_DRAFT, CAMPAIGN_RUNNING, CAMPAIGN_WAITING_MANUAL, CAMPAIGN_COMPLETE, CAMPAIGN_ERROR)

# --- manual session states -------------------------------------------------------------------------------
#
# Two words, because there is one transition: a person starts a session, and a person ends it.  Ending it is the same
# action whether or not anything was recorded, which is why there is no `abandoned`: a session that was started and
# walked away from ends with no verdicts, the campaign keeps asking for those checkboxes, and a third state would let
# an incomplete session look like a settled question.
#
# Neither word is green.  A sealed session is not a judgement about the product - the judgements inside it are, and
# those are already `passed` and `failed` - so the colour rule ("green only for passed and proven") stays intact and
# the session's own state stays grey.

SESSION_OPEN, SESSION_SEALED = "in progress", "sealed"
SESSION_STATES = (SESSION_OPEN, SESSION_SEALED)

# --- colour, by meaning ---------------------------------------------------------------------------------

#: CSS custom properties, not hex codes: the theme owns the palette, this owns the meaning.
COLOUR = {
    PASSED: "passed", FAILED: "failed",
    PROVEN: "passed", REGRESSION: "failed", FIXED: "passed", FAILING_BOTH: "failed",
    UNKNOWN: "unknown", CAMPAIGN_WAITING_MANUAL: "unknown", BOX_PROVISIONING: "unknown",
    CAMPAIGN_RUNNING: "unknown", BOX_BUSY: "unknown",
    NOT_RUN: "notrun", NO_VERDICT: "notrun", CANDIDATE_ONLY: "notrun", BASELINE_ONLY: "notrun",
    NO_TEST_YET: "notrun", MANUAL_PENDING: "notrun", NEEDS_STAND_IN: "notrun", DESELECTED: "notrun",
    BOX_READY: "passed", BOX_UNREACHABLE: "failed", BOX_ERROR: "failed", CAMPAIGN_ERROR: "failed",
    CAMPAIGN_COMPLETE: "passed", CAMPAIGN_DRAFT: "notrun", BOX_UNCHECKED: "notrun",
    SESSION_OPEN: "unknown", SESSION_SEALED: "notrun",
}


def colour(name: str) -> str:
    """The CSS custom property name for a term - green, red, amber or grey, never a fifth meaning.

    An unknown term is reported as grey rather than raising: a hub page that will not render is worse for a reviewer
    than a badge with no colour.  The pins over this module are what keep the vocabulary closed; the page is not the
    place to discover a typo.
    """
    return COLOUR.get(str(name), "notrun")


def compare(baseline: str | None, candidate: str | None) -> tuple[str, str]:
    """The one rule for what two sides say together, in the vocabulary's own words.

    `baseline`/`candidate` are verdicts (`passed`, `failed`, `unknown`, `not run`) or `None` when that side has no
    verdict at all.  Returns `(class, reason)`; the reason is a sentence a table prints beside the class, because
    `no verdict` for a line nothing covers and `no verdict` for a line both sides failed to determine are different
    work.

    Three rules decide the shape, and all three are declared here rather than invented per page:

    * a side that recorded `not run` counts as **not having a verdict**, because nothing was executed.  That makes the
      pair one-sided - `candidate only` or `baseline only` - rather than `no verdict`, which is more true: one side
      really did measure it, and the fix is a different selection, not a different product.
    * `unknown` is a verdict that settled nothing, so an `unknown` against an answer has no class of its own and folds
      into `no verdict` with both verdicts quoted.  Section 12 of the spec leaves this open; the implementing PR
      declares it.
    * the four settled classes are the only ones that count as answers, so no absence can inflate a campaign's total.
    """
    a_speaks = baseline not in (None, NOT_RUN)
    b_speaks = candidate not in (None, NOT_RUN)
    if not a_speaks and not b_speaks:
        return NO_VERDICT, "no verdict on either side"
    if not a_speaks:
        return CANDIDATE_ONLY, (f"only the candidate side has a verdict ({candidate}); the baseline side recorded "
                                f"{baseline or 'nothing'}")
    if not b_speaks:
        return BASELINE_ONLY, (f"only the baseline side has a verdict ({baseline}); the candidate side recorded "
                               f"{candidate or 'nothing'}")
    if baseline in UNSETTLED or candidate in UNSETTLED:
        return NO_VERDICT, f"baseline {baseline}, candidate {candidate}"
    if baseline == PASSED and candidate == PASSED:
        return PROVEN, "passed on both sides"
    if baseline == PASSED and candidate == FAILED:
        return REGRESSION, "passed on the baseline, failed on the candidate"
    if baseline == FAILED and candidate == PASSED:
        return FIXED, "failed on the baseline, passed on the candidate"
    if baseline == FAILED and candidate == FAILED:
        return FAILING_BOTH, "failed on both sides"
    return NO_VERDICT, f"baseline {baseline}, candidate {candidate}"


def settled(cls: str) -> bool:
    """Whether a class is an answer rather than an absence - what makes a campaign worth reporting at all."""
    return cls in (PROVEN, REGRESSION, FIXED, FAILING_BOTH)


def glossary() -> list[tuple[str, str, str]]:
    """The glossary itself: `(family, term, meaning)`, rendered on one page and linked from the footer.

    This is the site's only status vocabulary: every badge, table cell and export marker on every page is one of
    these terms, and the pins over this module are what stop a sixteenth spelling of absence appearing on one page
    while the others stay quiet.
    """
    return [
        ("verdict", PASSED, "this checkbox ran and the witness said the thing worked"),
        ("verdict", FAILED, "this checkbox ran and the witness said it did not"),
        ("verdict", UNKNOWN, "it ran, and no determination was possible - a witness was missing or unreadable"),
        ("verdict", NOT_RUN, "no execution of this checkbox exists on this side"),
        ("absence reason", NO_TEST_YET, "this project has no test for this checkbox yet"),
        ("absence reason", MANUAL_PENDING, "a person is meant to check it, and has not recorded a verdict"),
        ("absence reason", NEEDS_STAND_IN, "the check needs something this lab cannot provide, like a second GPU"),
        ("absence reason", DESELECTED, "a test exists and this run was not asked to make it"),
        ("comparison", PROVEN, "passed on the baseline and passed on the candidate"),
        ("comparison", REGRESSION, "passed on the baseline, failed on the candidate - the change broke it"),
        ("comparison", FIXED, "failed on the baseline, passed on the candidate - the change fixed it"),
        ("comparison", FAILING_BOTH, "failed on both sides - not this change's doing, and still broken"),
        ("comparison", CANDIDATE_ONLY, "only the candidate side has a verdict, so nothing is comparable yet"),
        ("comparison", BASELINE_ONLY, "only the baseline side has a verdict, so nothing is comparable yet"),
        ("comparison", NO_VERDICT, "neither side settled it, or a side recorded something that settles nothing"),
        ("box state", BOX_UNREACHABLE, "the hub could not open a session to it"),
        ("box state", BOX_PROVISIONING, "the hub is installing itself and reading what the machine is"),
        ("box state", BOX_READY, "configured, reachable, able to take a run"),
        ("box state", BOX_BUSY, "a run or session holds it now"),
        ("box state", BOX_ERROR, "setup or the last contact failed in a way a person has to look at"),
        ("box state", BOX_UNCHECKED, "this hub has a row for the machine and has asked it nothing since that row existed"),
        ("campaign state", CAMPAIGN_DRAFT, "named, with sides not yet resolved or started"),
        ("campaign state", CAMPAIGN_RUNNING, "at least one side is executing"),
        ("campaign state", CAMPAIGN_WAITING_MANUAL, "automated sides are done and manual checkboxes remain"),
        ("campaign state", CAMPAIGN_COMPLETE, "every checkbox has a class that is an answer"),
        ("campaign state", CAMPAIGN_ERROR, "a side or a collection failed in a way that needs a decision"),
        ("session state", SESSION_OPEN, "someone is checking it now; nothing in it is a verdict on the campaign yet"),
        ("session state", SESSION_SEALED, "ended; what it recorded is now that side's answer, beside that side's run"),
    ]


def campaign_status(rows: list[dict[str, Any]], *, running: bool = False,
                    side_missing: bool = False, collect_failed: bool = False,
                    build_unsettled: bool = False) -> str:
    """A campaign's state read off its comparison table and its live work, not typed in by a person.

    The order is the order a reviewer cares about, and each branch is a different kind of open:

    * `error` - a side failed to collect, so the campaign is holding a failure a person has to decide about
      (acceptance criterion 10 keeps this next to the campaign, not in a job table elsewhere);
    * `running` - a side is executing, queued or waiting on a box (section 5.3: that live state belongs to the
      campaign, because there is no running page any more);
    * `draft` - no candidate run measured yet, or a side that was never run at all: the sides are not resolved, and
      a comparison the hub has not made is not a result;
    * `draft` as well when a side's run **never proved which build it ran on** (`build_unsettled`): the table can be
      full of verdicts and still be measuring a build this campaign is not about.  This is the same word because it is
      the same open - the side is not resolved - and a new word would make a reader learn that "1 proven" sometimes
      rests on an unverified box.  Declared here rather than decided silently: a campaign whose candidate did not
      prove its build has no release answer, and its page and export say which run was set aside and why;
    * `waiting on manual` - the only lines without an answer are the ones a person has not recorded a verdict for;
    * `complete` - nothing is live, nothing is waiting on a person, and what is left unsettled is a gap in this
      lab's coverage (`no test yet`, `needs stand-in`), which the campaign page still lists, with its reason.

    The last point is a decision, not an inference: upstream checklists contain things this lab cannot automate, so
    a campaign that had to stay open for those would never be complete and the word would stop meaning anything.
    Section 12 of the spec does not settle it; the PR that implements this states it.
    """
    if collect_failed:
        return CAMPAIGN_ERROR
    if running:
        return CAMPAIGN_RUNNING
    if side_missing or build_unsettled or not rows:
        return CAMPAIGN_DRAFT
    unsettled = [row for row in rows if not settled(str(row.get("comparison")))]
    absences = [str(row.get("absence") or "") for row in unsettled]
    classes = [str(row.get("comparison")) for row in unsettled]
    if MANUAL_PENDING in absences:
        return CAMPAIGN_WAITING_MANUAL
    if any(cls in (CANDIDATE_ONLY, BASELINE_ONLY) for cls in classes):
        return CAMPAIGN_DRAFT
    return CAMPAIGN_COMPLETE
