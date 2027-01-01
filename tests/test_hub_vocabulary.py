"""The one status vocabulary, and the one comparison table it is read from.

Issue #1 asked for a hub organized around campaigns, and its section 6 asked for the site to have **one** status
vocabulary - because it had sixteen spellings of absence, each on its own page with a slightly different meaning, and
every one of them was somewhere a reviewer could mistake a gap for a failure.  These pins are what keep that closed:
the vocabulary is a module, the table is a module, and the pages are not allowed to invent a third answer.

Three things are pinned here rather than on a page, because a page can be rewritten and quietly start lying again:

* `compare()` answers every possible pair of side-verdicts with a class from one closed list - 25 combinations, no
  combination unmapped, and no class outside the list;
* colour follows meaning, so green means only `passed`/`proven` and red only `failed`/`regression` - the one rule the
  spec asked for, because a reader who learns it once can read every page;
* the comparison table combines several coverage ids by the **worst** answer, keeps observed-only ids out of the
  verdict, and names an absence only when a side really said nothing.
"""
from __future__ import annotations

import itertools

from hub import comparison
from hub import vocabulary as words

# --- one vocabulary --------------------------------------------------------------------------------------


def test_the_glossary_defines_every_term_and_nothing_else():
    """The glossary is the whole vocabulary: every family's terms, each exactly once.

    A term missing from the glossary is a term a reviewer cannot look up; a term in the glossary that no family
    declares is a sixth family of status creeping in.
    """
    entries = words.glossary()
    families = {family for family, _term, _meaning in entries}
    # `session state` is the sixth family, added deliberately for acceptance criterion 4: a manual session has a state
    # of its own, and giving it one is only honest if it is declared here rather than borrowed from a verdict or a
    # campaign.  What keeps it from being a loophole is pinned next door - neither of its words is an answer about the
    # software, so neither is green and none of them enters a comparison count.
    assert families == {"verdict", "absence reason", "comparison", "box state", "campaign state", "session state"}, \
        families
    terms = [(family, term) for family, term, _meaning in entries]
    assert len(terms) == len(set(terms)), "a term is defined twice, which is how two meanings start sharing a word"
    declared = {
        "verdict": set(words.VERDICTS),
        "absence reason": set(words.ABSENCE_REASONS),
        "comparison": set(words.COMPARISON_CLASSES),
        "box state": set(words.BOX_STATES),
        "campaign state": set(words.CAMPAIGN_STATES),
        "session state": set(words.SESSION_STATES),
    }
    for family, names in declared.items():
        assert {term for fam, term in terms if fam == family} == names, family
    for _family, term, meaning in entries:
        assert meaning and meaning[0].islower(), f"{term} is defined in a sentence that does not read like one"
        assert len(meaning) >= 20, f"{term}'s definition is too short to settle a question about it"


def test_colour_follows_meaning_and_never_invents_a_fifth_meaning():
    """Green only for passed and proven; red only for failed and regression; amber for unsure; grey for absent.

    This is the spec's rule, and it is pinned as a rule over the mapping rather than as a list of expected colours:
    the day someone gives `candidate only` a shade of green, the pin names it.
    """
    for term in (words.PASSED, words.PROVEN, words.BOX_READY, words.CAMPAIGN_COMPLETE):
        assert words.colour(term) == "passed", term
    for term in (words.FAILED, words.REGRESSION, words.FAILING_BOTH, words.BOX_ERROR, words.CAMPAIGN_ERROR,
                 words.BOX_UNREACHABLE):
        # A box that cannot be reached, and a campaign whose side failed to produce anything, mean the same thing in
        # another family as `failed` does in a verdict - so they wear the same colour, not a fifth one.
        assert words.colour(term) == "failed", term
    for term in (words.UNKNOWN, words.CAMPAIGN_WAITING_MANUAL, words.BOX_PROVISIONING, words.BOX_BUSY,
                 words.CAMPAIGN_RUNNING):
        assert words.colour(term) == "unknown", term
    for term in (words.NOT_RUN, words.NO_VERDICT, words.CANDIDATE_ONLY, words.BASELINE_ONLY, words.NO_TEST_YET,
                 words.MANUAL_PENDING, words.NEEDS_STAND_IN, words.DESELECTED, words.CAMPAIGN_DRAFT):
        assert words.colour(term) == "notrun", term
    assert words.colour("sixteen different kinds of nothing") == "notrun", \
        "an unknown term is grey, and never a page that refuses to render"


def test_compare_answers_every_pair_of_side_verdicts_with_a_listed_class():
    """25 combinations of the two sides, and every one lands in the closed list.

    An unmapped pair is the shape that used to become a page's own wording - "not comparable", "one side only" - so
    the map is pinned by enumeration rather than by example.
    """
    sides = (words.PASSED, words.FAILED, words.UNKNOWN, words.NOT_RUN, None)
    for a, b in itertools.product(sides, sides):
        cls, reason = words.compare(a, b)
        assert cls in words.COMPARISON_CLASSES, (a, b, cls)
        assert reason, (a, b)


def test_the_classes_that_are_answers_and_the_ones_that_are_not():
    """`proven`, `regression`, `fixed`, `failing both` are answers; the other three are absences wearing a class."""
    assert words.compare(words.PASSED, words.PASSED)[0] == words.PROVEN
    assert words.compare(words.PASSED, words.FAILED)[0] == words.REGRESSION
    assert words.compare(words.FAILED, words.PASSED)[0] == words.FIXED
    assert words.compare(words.FAILED, words.FAILED)[0] == words.FAILING_BOTH
    assert words.compare(None, words.PASSED)[0] == words.CANDIDATE_ONLY
    assert words.compare(words.PASSED, None)[0] == words.BASELINE_ONLY
    assert words.compare(None, None)[0] == words.NO_VERDICT
    for cls in (words.PROVEN, words.REGRESSION, words.FIXED, words.FAILING_BOTH):
        assert words.settled(cls), cls
    for cls in (words.CANDIDATE_ONLY, words.BASELINE_ONLY, words.NO_VERDICT):
        assert not words.settled(cls), cls


def test_a_side_that_ran_and_could_not_tell_is_an_answer_about_nothing():
    """`unknown` against anything is `no verdict`, with both verdicts quoted - not a silent unchecked box.

    The spec leaves the exact class for this shape open (section 12); what is not open is that it never becomes a
    new spelling on one page.  Folding it into `no verdict` and quoting both sides is the declared answer.
    """
    cls, reason = words.compare(words.UNKNOWN, words.PASSED)
    assert cls == words.NO_VERDICT and "baseline unknown" in reason and "candidate passed" in reason, (cls, reason)
    assert words.compare(words.UNKNOWN, words.UNKNOWN)[0] == words.NO_VERDICT


def test_a_side_that_recorded_not_run_leaves_the_line_one_sided_not_unmeasured():
    """`not run` counts as that side having no verdict, which makes the pair one-sided.

    Declared here because it is a decision the spec does not spell out: a line the candidate never executed really
    was measured by the baseline, and calling that `no verdict` would hide which side has work outstanding.  The
    absence attribute beside it says why - `deselected`, when a test exists for the line.
    """
    cls, reason = words.compare(words.PASSED, words.NOT_RUN)
    assert cls == words.BASELINE_ONLY and "candidate side recorded not run" in reason, (cls, reason)
    assert words.compare(words.NOT_RUN, words.FAILED)[0] == words.CANDIDATE_ONLY
    assert words.compare(words.NOT_RUN, None)[0] == words.NO_VERDICT, \
        "neither side executing anything is not one-sided, it is unmeasured"
    table_rows = comparison.table(MANIFEST, {"network.wired": "passed", "network.wifi": "passed"}, {})
    line = by_n(table_rows)[1]
    assert line["comparison"] == words.BASELINE_ONLY and line["absence"] == words.DESELECTED, line


def test_a_one_sided_campaign_is_draft_rather_than_complete():
    """Verdicts on one side only is work outstanding, and `complete` would be a claim that the work is done."""
    one_sided = {"comparison": words.BASELINE_ONLY, "absence": words.DESELECTED}
    assert words.campaign_status([{"comparison": words.PROVEN, "absence": ""}, one_sided]) == words.CAMPAIGN_DRAFT


def test_a_side_that_never_established_its_build_leaves_the_campaign_draft():
    """A full table of verdicts from an unverified box is not a release answer.  Declared, not assumed.

    The spec says a verdict counts for a side only when that run proved its build, and it says a campaign's counts are
    the release answer - but not what the state word should be when the newest candidate ran some *other* build.  Two
    answers were possible: a new word for that case, or `draft`.  `draft` is chosen because the open is the same one
    its definition already names (the sides are not resolved), and a new word would mean a reader had to learn that
    "1 proven" sometimes rests on a box nobody checked.  The sentence saying which run was set aside, and why the
    counts do not count, is `status_note`'s job - pinned in `tests/test_qareport.py`.
    """
    proven = {"comparison": words.PROVEN, "absence": ""}
    assert words.campaign_status([proven, proven], build_unsettled=True) == words.CAMPAIGN_DRAFT, \
        "the table can be entirely settled and the campaign still have no measured build on one side"
    assert words.campaign_status([proven], build_unsettled=True, running=True) == words.CAMPAIGN_RUNNING, \
        "live work is still the louder fact: a run in flight is what a reader acts on"
    assert words.campaign_status([proven], build_unsettled=True, collect_failed=True) == words.CAMPAIGN_ERROR, \
        "and a collection failure the hub is holding stays the loudest of all"


def test_the_harness_result_words_fold_into_the_four_verdicts_and_never_invent_a_fifth():
    """The bundle's manifest speaks `passed`/`failed`/`skipped`/`deselected`/`error`; the site speaks verdicts.

    The fold has to be one place, because a page that reads `skipped` as a verdict would colour it amber and count it
    as an answer, and `deselected` is the one word that carries an absence reason as well - it is not the same kind of
    not-happening as a test that does not exist.
    """
    assert words.verdict_of("passed") == words.PASSED
    assert words.verdict_of("failed") == words.FAILED
    for harness_word in ("skipped", "deselected", "not_run", "not run", ""):
        assert words.verdict_of(harness_word) == words.NOT_RUN, harness_word
    for harness_word in ("error", "unknown", "a word this harness has never seen"):
        assert words.verdict_of(harness_word) == words.UNKNOWN, harness_word
    assert set(words.HARNESS_STATUSES.values()) <= set(words.VERDICTS), \
        "the fold may only land on a verdict the glossary defines"
    assert words.absence_of("deselected") == words.DESELECTED
    assert words.absence_of("skipped") == "", "a deselected run is a selection decision; a skip is the harness's own"
    assert words.absence_of("passed") == ""


def test_campaign_state_is_read_from_the_table_and_names_the_next_action():
    """Each state is a different kind of open, and the order says which one the person acts on first.

    The decisions pinned here - declared in the implementing PR, because section 12 leaves the state machine open -
    are: a collection failure outranks everything (it needs a retry or a decision before any answer means anything);
    a side that was never run leaves the campaign `draft` rather than `error`; a coverage gap does **not** hold a
    campaign open, because upstream checklists contain things this lab cannot automate and a campaign that had to
    stay open for those would never be complete.
    """
    proven = {"comparison": words.PROVEN, "absence": ""}
    regression = {"comparison": words.REGRESSION, "absence": ""}
    manual = {"comparison": words.NO_VERDICT, "absence": words.MANUAL_PENDING}
    untested = {"comparison": words.NO_VERDICT, "absence": words.NO_TEST_YET}
    assert words.campaign_status([proven, proven]) == words.CAMPAIGN_COMPLETE
    assert words.campaign_status([proven, regression]) == words.CAMPAIGN_COMPLETE, \
        "a regression is the answer the site exists to give, not a fault in the site"
    assert words.campaign_status([proven, manual]) == words.CAMPAIGN_WAITING_MANUAL
    assert words.campaign_status([proven, manual, untested]) == words.CAMPAIGN_WAITING_MANUAL, \
        "the state names what a person can do next, and a coverage gap is not something they can do about today"
    assert words.campaign_status([proven, untested]) == words.CAMPAIGN_COMPLETE, \
        "a line this lab has no test for is listed with its reason and does not hold the campaign open"
    assert words.campaign_status([], side_missing=True) == words.CAMPAIGN_DRAFT
    assert words.campaign_status([proven], side_missing=True) == words.CAMPAIGN_DRAFT
    assert words.campaign_status([proven], collect_failed=True) == words.CAMPAIGN_ERROR
    assert words.campaign_status([proven], running=True) == words.CAMPAIGN_RUNNING
    assert words.campaign_status([proven], running=True, collect_failed=True) == words.CAMPAIGN_ERROR, \
        "a campaign with a live run and a failed collection is waiting on a decision, and the decision comes first"


# --- the one comparison table ----------------------------------------------------------------------------

MANIFEST = {
    "items": [
        {"n": 1, "slug": "network-works", "checkbox": "Network works.", "section": "Network", "subsection": "",
         "upstream": True, "items": ["network.wired", "network.wifi"], "observed": [], "mode": "automated",
         "depth": 0, "parent": ""},
        {"n": 2, "slug": "panel-parent", "checkbox": "Laptop with switchable graphics:", "section": "Displays",
         "subsection": "", "upstream": True, "items": [], "observed": [], "mode": "automated", "depth": 0,
         "parent": ""},
        {"n": 3, "slug": "panel-child-a", "checkbox": "Plugging in works.", "section": "Displays", "subsection": "",
         "upstream": True, "items": ["displays.plugin"], "observed": [], "mode": "automated", "depth": 1,
         "parent": "Laptop with switchable graphics:"},
        {"n": 4, "slug": "panel-child-b", "checkbox": "Unplugging works.", "section": "Displays", "subsection": "",
         "upstream": True, "items": ["displays.unplug"], "observed": [], "mode": "automated", "depth": 1,
         "parent": "Laptop with switchable graphics:"},
        {"n": 5, "slug": "manual-line", "checkbox": "The touchpad feels right.", "section": "Input", "subsection": "",
         "upstream": True, "items": [], "observed": [], "mode": "manual", "depth": 0, "parent": ""},
        {"n": 6, "slug": "uncovered-line", "checkbox": "Switching GPUs works.", "section": "Displays",
         "subsection": "", "upstream": True, "items": [], "observed": [], "mode": "not-automated", "depth": 0,
         "parent": ""},
        {"n": 7, "slug": "added-line", "checkbox": "The radio switch works.", "section": "Network", "subsection": "",
         "upstream": False, "items": ["added.radio"], "observed": [], "mode": "automated", "depth": 0, "parent": ""},
        {"n": 8, "slug": "observed-line", "checkbox": "The slider is present.", "section": "Sound", "subsection": "",
         "upstream": True, "items": [], "observed": ["added.slider_rows"], "mode": "automated", "depth": 0,
         "parent": ""},
    ]
}


def rows(baseline, candidate):
    return comparison.table(MANIFEST, baseline, candidate)


def by_n(rows_):
    return {int(row["n"]): row for row in rows_}


def test_a_line_covered_by_two_tests_is_decided_by_the_worst_answer():
    """Item 1 has a disconnect test and a join test: one failure means the line is not proven."""
    line = by_n(rows({"network.wired": "passed", "network.wifi": "failed"},
                     {"network.wired": "passed", "network.wifi": "passed"}))[1]
    assert line["baseline"] == "failed", line
    assert line["comparison"] == words.FIXED, line
    both = by_n(rows({"network.wired": "passed", "network.wifi": "unknown"},
                     {"network.wired": "passed", "network.wifi": "unknown"}))[1]
    assert both["baseline"] == "unknown" and both["comparison"] == words.NO_VERDICT, both
    assert both["absence"] == "", "both sides spoke; inventing an absence here is a sixteenth spelling of nothing"


def test_a_test_that_exists_and_was_not_run_is_deselected_not_uncovered():
    """The difference decides who acts: a different selection, or a test that has to be written."""
    line = by_n(rows({}, {}))[1]
    assert line["comparison"] == words.NO_VERDICT and line["absence"] == words.DESELECTED, line
    assert by_n(rows({}, {}))[6]["absence"] == words.NEEDS_STAND_IN
    assert by_n(rows({}, {}))[5]["absence"] == words.MANUAL_PENDING


def test_a_line_with_no_coverage_and_no_decision_is_no_test_yet():
    """The fourth absence: nobody wrote a test for this line, and nobody decided against one either.

    Distinguished from `needs stand-in` and `manual pending` by the checklist's own `mode`, because the three reasons
    mean three different pieces of work - write a test, get a second GPU, or ask a person.
    """
    manifest = {"items": [{"n": 1, "slug": "uncovered", "checkbox": "Nothing covers this yet.", "section": "S",
                           "subsection": "", "upstream": True, "items": [], "observed": [], "mode": "",
                           "depth": 0, "parent": ""}]}
    row = comparison.table(manifest, {}, {})[0]
    assert row["comparison"] == words.NO_VERDICT and row["absence"] == words.NO_TEST_YET, row


def test_an_observed_only_id_never_settles_a_line():
    """Looking at the area is evidence and not a verdict, so it cannot make a comparison."""
    line = by_n(rows({"added.slider_rows": "passed"}, {"added.slider_rows": "passed"}))[8]
    assert line["baseline"] is None and line["candidate"] is None
    assert line["comparison"] == words.NO_VERDICT and line["evidence"]["observed_ids"] == ["added.slider_rows"]


def test_a_fixed_sub_item_is_counted_as_an_answer_not_a_gap():
    """Issue #3: "1 of 2 sub-items proven" reported a `fixed` child as though nothing was known about it.

    One child that used to fail and now passes, one that has always passed: the heading's class is `fixed` - correct -
    and its sentence has to say so, because the old count named only the proven child and left the reader to guess what
    the other one was.
    """
    table = by_n(rows({"displays.plugin": "failed", "displays.unplug": "passed"},
                      {"displays.plugin": "passed", "displays.unplug": "passed"}))
    assert table[2]["comparison"] == words.FIXED, table[2]["comparison"]
    assert table[2]["reason"] == "2 of 2 sub-items answered (1 fixed, 1 proven)", table[2]["reason"]


def test_a_heading_that_mixes_answers_and_absences_names_both():
    """A count that hides which children are missing is how "2 of 4" becomes an argument."""
    table = by_n(rows({"displays.plugin": "failed", "displays.unplug": "passed"},
                      {"displays.plugin": "passed"}))
    # `plugin` is answered (fixed); `unplug` was seen only on the baseline, which is an absence, so the count of
    # **answers** is 1 and the class list is what tells the reader the other child is not simply unknown.
    assert table[2]["reason"] == "1 of 2 sub-items answered (1 baseline only, 1 fixed)", table[2]["reason"]
    table = by_n(rows({}, {}))
    assert table[2]["reason"] == "0 of 2 sub-items answered (2 no verdict)", table[2]["reason"]


def test_a_parent_line_is_decided_by_its_children_and_says_how_many_are_proven():
    """Upstream wrote two headings as checkboxes; no test settles a heading, so its sub-items do."""
    table = by_n(rows({"displays.plugin": "passed", "displays.unplug": "passed"},
                      {"displays.plugin": "passed", "displays.unplug": "passed"}))
    assert table[2]["comparison"] == words.PROVEN and table[2]["reason"] == "2 of 2 sub-items proven", table[2]
    table = by_n(rows({"displays.plugin": "passed", "displays.unplug": "passed"},
                      {"displays.plugin": "failed", "displays.unplug": "passed"}))
    assert table[2]["comparison"] == words.REGRESSION, \
        "a heading that contains a broken claim is a broken claim"
    assert table[2]["coverage"] == ["displays.plugin", "displays.unplug"], "a parent inherits its children's evidence"
    table = by_n(rows({"displays.plugin": "passed", "displays.unplug": "failed"},
                      {"displays.plugin": "passed", "displays.unplug": "failed"}))
    assert table[2]["comparison"] == words.FAILING_BOTH, table[2]["comparison"]


def test_any_two_runs_of_one_checklist_compare_with_the_same_machinery():
    """Acceptance criterion 5: history's ad hoc comparison is not a second implementation.

    `table()` reads verdict maps, so the campaign's pair and two runs picked out of history are the same call - and
    the same call a page and an export both render.
    """
    campaign = rows({"network.wired": "passed"}, {"network.wired": "failed"})
    history = rows({"network.wired": "passed"}, {"network.wired": "failed"})
    assert campaign == history
    assert by_n(campaign)[1]["comparison"] == words.REGRESSION


def test_the_headline_counts_each_class_once_and_never_counts_an_absence_as_settled():
    """Acceptance criterion 7's foundation: one counting rule, and the page and the export read the same numbers."""
    table = rows({"network.wired": "passed", "network.wifi": "passed", "displays.plugin": "passed",
                  "displays.unplug": "passed", "added.radio": "passed"},
                 {"network.wired": "passed", "network.wifi": "failed", "displays.plugin": "passed",
                  "displays.unplug": "failed", "added.radio": "passed"})
    head = comparison.headline(table)
    assert head["total"] == 6
    # One of the six claims is proven, two are regressions (one of them the parent line, decided by its broken child),
    # three are absences - and the absence of a manual line never joins the settled total.
    assert head["counts"][words.PROVEN] == 1, head["counts"]
    assert head["counts"][words.REGRESSION] == 2 and head["counts"][words.NO_VERDICT] == 3, head["counts"]
    assert head["settled"] == sum(1 for row in comparison.top_level(table)
                                 if words.settled(str(row["comparison"]))), "never a total of 6"
    assert head["settled"] == 3 and head["proven"] == 1, head
    assert [row["n"] for row in head["regressions"]] == [1, 2, 4], "the parent rides with its broken child"


def test_a_sub_item_is_never_a_top_level_count_but_is_never_hidden_either():
    """Acceptance criterion 6's second half, measured on the checklist that actually has nesting.

    `Laptop with switchable graphics:` is a heading upstream wrote as a checkbox, with two real claims under it.
    Counting those two claims as top-level would report eight things to prove for a checklist that makes six claims,
    and a reviewer comparing that number with the document would be comparing two different kinds of thing.  The
    sub-items are therefore counted in their own field, the attention lists still name them, and the sentence that
    explains the split is written once, so the page and the export cannot drift apart on it.
    """
    table = rows({"network.wired": "passed", "network.wifi": "passed", "displays.plugin": "passed",
                  "displays.unplug": "passed", "added.radio": "passed"},
                 {"network.wired": "passed", "network.wifi": "failed", "displays.plugin": "passed",
                  "displays.unplug": "failed", "added.radio": "passed"})
    head = comparison.headline(table)
    assert head["total"] == 6 and head["subitems"] == 2, head
    assert sum(head["counts"].values()) == 6, "the counts add up to the claims, not to the rows"
    assert head["subitem_counts"][words.PROVEN] == 1 and head["subitem_counts"][words.REGRESSION] == 1, \
        head["subitem_counts"]
    assert sum(head["subitem_counts"].values()) == head["subitems"]
    assert [row["n"] for row in head["regressions"]] == [1, 2, 4], \
        "the sub-item that regressed is still named where a person looks for something to fix"
    assert all(row["n"] in (3, 4) for row in table if row["depth"] == 1), "and they are still on the table"
    sentence = comparison.counts_sentence(head)
    assert "6 claims this checklist makes" in sentence and "2 sub-item line(s)" in sentence, sentence
    flat = comparison.headline([row for row in table if row["depth"] == 0])
    assert "sub-item" not in comparison.counts_sentence(flat), \
        "a checklist with no nesting does not talk about sub-items"
    assert [row["n"] for row in head["failing_both"]] == []
    assert sorted(head["counts"]) == sorted(words.COMPARISON_CLASSES), "every class is counted, even at zero"


def test_an_added_line_is_marked_ours_in_the_table_that_every_page_shares():
    """The hub's extra automated coverage travels with its provenance into the comparison and the export."""
    line = by_n(rows({"added.radio": "passed"}, {"added.radio": "passed"}))[7]
    assert line["upstream"] is False and line["comparison"] == words.PROVEN
    assert all(by_n(rows({}, {}))[n]["upstream"] for n in (1, 2, 3, 4, 5, 6, 8))


def test_every_term_the_site_can_print_has_a_colour_and_no_colour_is_undocumented():
    """A status word with no colour is a badge that renders unstyled - and a vocabulary the theme does not know."""
    known = set(words.VERDICTS) | set(words.COMPARISON_CLASSES) | set(words.ABSENCE_REASONS) \
        | set(words.BOX_STATES) | set(words.CAMPAIGN_STATES) | set(words.SESSION_STATES)
    for term in known:
        assert term in words.COLOUR, f"{term} can appear on a page and has no colour"
    for term in words.COLOUR:
        assert term in known, f"{term} has a colour but belongs to no family - a fifth status vocabulary starting"
    assert set(words.COLOUR.values()) <= {"passed", "failed", "unknown", "notrun"}, \
        "the palette has four meanings; a fifth is a new status spelled in colour instead of in words"
