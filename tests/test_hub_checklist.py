"""Coverage: what this hub can say about a checklist, and what it refuses to imply.

Section 8 of issue #1 retired the standalone coverage page.  The checklist is the hub's statement of what a project
promises, so a reader asking "what does this project claim to have checked" is answered by `/checklists` (one row per
checklist) and `/checklists/<suite>` (one row per checkbox), not by a fifth page repeating both.  What the retired page
was for is still pinned here, at the pages that received it: that an item with a test and no reading is neither a pass
nor a failure, that an item no test claims is a different kind of absent, and that a manifest which cannot account for
its own join says so instead of rendering a quiet column.

`hub.checklist` keeps a manifest's claims separate from the store's verdicts; these pins keep them separate in the
other direction - the manifest may say what it likes about coverage, and a page may repeat only what it can show.  A
manifest whose `join_gaps` hold only plans (a line no test covers yet, a line only observed) is correct and raises no
banner; one with an id joined to no checkbox, or a test whose verdicts reach no checkbox, is not, and
`checklist.join_faults` is the rule that tells those apart.

The fixture manifests use the shipped manifests' own keys - `items` for the harness ids a checkbox is joined on,
`manual_ids` for the name a person records under, `test` for the file that holds the tests - because the join is what is
under test here, and a fixture that renamed the join keys would be testing the fixture.  `scripts/checklist_join.py
--check` and `scripts/check_checklist_friendly.py` keep the shipped files honest; these pins build their own tree in a
temporary directory rather than damaging the shipped one, so those gates keep reading what they expect and a fixture
edit cannot silence a page's duty to report damage.
"""
from __future__ import annotations

import copy
import json
import pathlib

from hub import checklist, render
from hub.store import Store

ORIGINAL = {
    "suite": "cosmic-settings",
    "source": "https://raw.githubusercontent.com/pop-os/cosmic-settings/trunk/tests/cosmic_settings_suite/docs/checklist.md",
    "join_gaps": {"lines_without_coverage": [], "ids_not_attributed": [], "tests_joining_nothing": [],
                  "unexplained": [], "lines_without_decision": [], "observed_only": [], "ambiguous": []},
    "items": [
        {"n": 1, "slug": "dark-mode", "section": "Appearance", "checkbox": "- [ ] dark mode changes the panel",
         "mode": "automated", "items": ["dark.panel"], "test": "tests/cosmic-settings/test_dark_mode.py",
         "tests": ["tests/cosmic-settings/test_dark_mode.py"], "join_method": "declared",
         "coverage_friendly": "The test reads the panel's theme from the settings daemon and screenshots it.",
         "friendly": "Dark mode changes the panel."},
        {"n": 2, "slug": "the-theme-follows-the-clock", "section": "Appearance",
         "checkbox": "- [ ] the theme follows the clock", "mode": "manual", "items": [],
         "manual_ids": ["theme.clock"], "decision": "Manual by decision: the harness cannot be at the box at dusk.",
         "friendly": "The theme follows the clock."},
        {"n": 3, "slug": "the-mic-works-after-suspend", "section": "Sound",
         "checkbox": "- [ ] the mic works after suspend", "mode": "not-automated", "items": [],
         "friendly": "The microphone works after suspend."},
    ],
}


def build_manifest(broken: str | None = None) -> dict:
    """The fixture manifest, in one of the shapes a real manifest can be seen in.

    The names describe the failure each shape causes, because that is what the page has to say out loud:
    `unjoined-id` is a harness id no checkbox claims, `silent-test` is a test whose verdicts reach the store and never a
    checkbox, `unexplained` is a line left uncovered with no reason given, `bare-lines` is a manifest whose items carry
    no plain-language sentence, `unreadable-gaps` is a gap record in a shape this hub cannot read.  `plan` is the
    counterweight: a manifest whose only gap is a line no test covers, which is a plan and not a fault.
    """
    manifest = copy.deepcopy(ORIGINAL)
    if broken == "unjoined-id":
        manifest["join_gaps"]["ids_not_attributed"] = ["dark.gone"]
    elif broken == "silent-test":
        manifest["join_gaps"]["tests_joining_nothing"] = ["test_theme_follows_clock"]
    elif broken == "unexplained":
        manifest["join_gaps"]["unexplained"] = [{"n": 3, "checkbox": ORIGINAL["items"][2]["checkbox"]}]
    elif broken == "bare-lines":
        manifest["join_gaps"]["lines_without_decision"] = [{"n": 3, "checkbox": ORIGINAL["items"][2]["checkbox"]}]
        for item in manifest["items"]:
            item.pop("friendly", None)
    elif broken == "unreadable-gaps":
        manifest["join_gaps"] = ["dark.gone"]
    elif broken == "plan":
        manifest["join_gaps"]["lines_without_coverage"] = [{"n": 3, "checkbox": ORIGINAL["items"][2]["checkbox"]}]
    return manifest


def other_suite(items: list[dict] | None = None) -> dict:
    """A second suite, so "one row per checklist" has more than one row to mean."""
    return {"suite": "system76-power",
            "source": "https://raw.githubusercontent.com/pop-os/system76-power/trunk/TESTING.md",
            "join_gaps": {}, "items": items if items is not None else []}


def write_manifest(directory: pathlib.Path, manifest: dict) -> pathlib.Path:
    path = pathlib.Path(directory) / f"{manifest['suite']}.json"
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return path


def checklist_tree(tmp_path, *manifests: dict) -> pathlib.Path:
    """A checklist directory holding exactly these manifests.

    Built per pin rather than shared: a pin about damage has to own its damage, and a shared tree would let one pin's
    corrupted file decide what the next pin saw.
    """
    directory = pathlib.Path(tmp_path) / "checklists"
    directory.mkdir(parents=True, exist_ok=True)
    for manifest in manifests:
        write_manifest(directory, manifest)
    return directory


def record_bundle(store: Store, run_id: str, items: list[dict], *, host: str = "10.17.90.120") -> None:
    """One collected run, and the item verdicts its bundle recorded for it.

    Written the way the harness writes them: a `manifest.json` in the bundle directory, `tests` carrying one entry per
    harness id, and each entry's `evidence` a list of objects with a `path` - the shape `store.item_index()` reads.
    Evidence written as bare strings indexes as nothing, and a pin about evidence would then be asserting against a
    shape no bundle has.
    """
    store.save_run(host, run_id, {"host": host, "run_id": run_id, "suite": "cosmic-settings",
                                  "started": "2026-12-28T09:15:00+0000"})
    bundle = store.run_dir(host, run_id) / "bundle"
    (bundle / "artifacts").mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps({"run_id": run_id, "tests": items}), encoding="utf-8")


class TestManifestIsHonest:
    """The loader reports a bad manifest instead of returning an empty one."""

    def test_a_missing_manifest_is_an_error_not_an_empty_checklist(self, tmp_path):
        loaded = checklist.load_manifest(pathlib.Path(tmp_path), "cosmic-settings")
        assert "_unreadable" in loaded

    def test_a_malformed_manifest_is_an_error(self, tmp_path):
        directory = checklist_tree(tmp_path)
        write_manifest(directory, build_manifest()).write_text("{not json", encoding="utf-8")
        assert "_unreadable" in checklist.load_manifest(directory, "cosmic-settings")

    def test_an_unknown_mode_is_an_error(self, tmp_path):
        broken = build_manifest()
        broken["items"][0]["mode"] = "sometimes"
        loaded = checklist.load_manifest(checklist_tree(tmp_path, broken), "cosmic-settings")
        assert "_unreadable" in loaded and "sometimes" in loaded["_unreadable"]

    def test_a_manifest_whose_only_gaps_are_plans_has_no_faults(self):
        """A manifest full of "no test yet" lines can still be perfectly correct."""
        assert checklist.join_faults(build_manifest()) == []
        assert checklist.join_faults(build_manifest("plan")) == []

    def test_an_id_no_checkbox_uses_is_a_fault(self):
        faults = checklist.join_faults(build_manifest("unjoined-id"))
        assert any("joined to no checkbox" in fault for fault in faults), faults

    def test_a_test_whose_verdicts_reach_no_checkbox_is_a_fault(self):
        faults = checklist.join_faults(build_manifest("silent-test"))
        assert any("never reach a checkbox" in fault for fault in faults), faults

    def test_an_uncovered_line_with_no_reason_is_a_fault(self):
        """The uncovered line is a plan; the missing reason is the fault, and the fault names the line."""
        faults = checklist.join_faults(build_manifest("unexplained"))
        assert any("no reason given for leaving it uncovered" in fault for fault in faults), faults

    def test_a_gap_record_this_hub_cannot_read_is_said_rather_than_assumed_empty(self):
        """A manifest from before this shape has no gap record to read; reporting "no gaps" would invent one."""
        assert checklist.join_faults(build_manifest("unreadable-gaps")) == \
            ["its gap record is in a shape this hub does not read"]


class TestWhatTheStoreCanSayAboutACheckbox:
    """`rows` and `paired` join a manifest line to stored verdicts, and say plainly when there are none."""

    def test_an_item_with_no_verdict_is_not_reported_as_a_pass(self, tmp_path, store):
        rows = checklist.paired(checklist.rows(build_manifest(), store.item_index(), store.manuals()),
                                store.item_index(), suite="cosmic-settings")
        assert all(not row.get("verdict") for row in rows)
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert "no verdict recorded" in page

    def test_a_stored_verdict_reaches_the_row_that_declares_its_id(self, store):
        record_bundle(store, "run-1", [{"id": "dark.panel", "status": "passed",
                                       "evidence": [{"path": "artifacts/dark-panel.png"}]}])
        rows = checklist.paired(checklist.rows(build_manifest(), store.item_index(), store.manuals()),
                                store.item_index(), suite="cosmic-settings")
        dark = next(row for row in rows if row["n"] == 1)
        assert dark["verdict"] == "passed"
        sides = dark["sides"]
        assert not sides["baseline"] and not sides["candidate"], \
            "this run recorded no side, so its verdict is not a claim about either build of a pair"
        assert sides["unattributed"], \
            "the verdict is real and is counted in its own column rather than dropped for want of a build"

    def test_a_verdict_recorded_by_hand_reaches_the_manual_line_it_belongs_to(self, store):
        """The join one coverage page missed: a hand verdict stored under a name, joined to the line naming it."""
        store.create_manual({"id": "man-20261228-clock", "box": "10.17.90.120", "operator": "jacob",
                             "state": "closed", "started": "2026-12-28T16:00:00+0000",
                             "items": [{"item": "theme.clock", "verdict": "passed", "note": "watched it change"}]})
        rows = checklist.rows(build_manifest(), store.item_index(), store.manuals())
        theme = next(row for row in rows if row["n"] == 2)
        assert theme["manual"], "the person's record must reach the line, or the work is invisible"
        assert not theme["verdict"], "and it must not be dressed up as a harness verdict"

    def test_the_counts_name_what_each_number_counted(self, store):
        counts = checklist.counts(checklist.paired(checklist.rows(build_manifest(), store.item_index(),
                                                                 store.manuals()),
                                                   store.item_index(), suite="cosmic-settings"))
        for key in ("checklist items", "with a verdict", "not-automated", "manual", "upstream lines",
                    "added by this project", "not attributed to a build"):
            assert key in counts, f"{key} missing: a count without a label is a number nobody can use"


class TestTheChecklistPageSaysWhatItCanAndDoesNotSayWhatItCannot:
    """Four numbers, not one, and no invented states."""

    def test_an_item_with_a_test_and_no_reading_says_which_of_the_two_it_is(self, tmp_path, store):
        """Not just the state word: the sentence beside it is what stops "no verdict recorded" reading as a failure."""
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert "no verdict recorded" in page
        assert "a test exists, but no collected bundle in this store reported it" in page

    def test_an_item_no_test_covers_is_counted_apart_from_an_item_no_one_recorded(self, tmp_path, store):
        """The two absences a reader most often confuses.

        One is a plan - nobody has written the test - and the other is a run that did not settle this line.  Folding
        them into one "not covered" number is the mistake the coverage page was built to avoid.
        """
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert "no test yet" in page and "no test in this project claims this checkbox" in page
        assert "no test covers them yet" in page and "with a recorded verdict" in page

    def test_a_need_for_a_person_is_not_reported_as_a_result(self, tmp_path, store):
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert "needs a person" in page
        assert "judgement by decision, and nothing has recorded one" in page

    def test_four_numbers_not_one(self, tmp_path, store):
        """Four metrics, one per kind of count - the retired coverage page's shape, kept on the checklist."""
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        for label in ("checkboxes in this suite", "with a recorded verdict", "of those, not a pass",
                      "no test covers them yet"):
            assert label in page, f"{label} missing: four counts are four different claims"

    def test_a_page_of_unsettled_lines_says_none_of_it_is_a_failure(self, tmp_path, store):
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert "Nothing on this page is a failure" in page, \
            "a wall of 'no verdict recorded' otherwise reads as a wall of quiet failures"

    def test_an_item_with_no_plain_language_wording_says_the_page_is_falling_back(self, tmp_path, store):
        """What a page owes a reader when the friendly gate is not holding.

        The shipped manifests pass `scripts/check_checklist_friendly.py`, so this is measured against the fixture: a
        page that quietly shows a raw checkbox line is the defect that gate exists to prevent, and the page still has
        to say it is showing one.
        """
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest("bare-lines")),
                                     suite="cosmic-settings")
        assert "have no plain-language description in the manifest" in page
        assert "(no plain-language description in the manifest for this item)" in page

    def test_an_unreadable_manifest_says_which_file_it_could_not_read(self, tmp_path, store):
        """A page that says "no checklist" over a misnamed file makes a statement about the wrong thing."""
        directory = checklist_tree(tmp_path, build_manifest())
        (directory / "cosmic-settings.json").write_text("{not json", encoding="utf-8")
        page = render.checklist_page(store, checklists=directory, suite="cosmic-settings")
        assert "cosmic-settings.json" in page and "could not be read" in page
        assert "does not exist" not in page, "a parse failure is not a missing file"

    def test_a_manifest_with_no_items_says_it_holds_no_items(self, tmp_path, store):
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, other_suite()), suite="system76-power")
        assert "This manifest holds no items." in page, \
            "an empty table with a header reads as 'this project has no promises', which is a different claim"


class TestTheChecklistListingIsAListOfChecklists:
    """`/checklists` answers "which checklist am I looking for", not "what is in all of them"."""

    def test_one_row_per_checklist(self, tmp_path, store):
        directory = checklist_tree(tmp_path, build_manifest(), other_suite())
        page = render.checklist_page(store, checklists=directory)
        assert "One row per checklist" in page
        assert "cosmic-settings" in page and "system76-power" in page

    def test_the_lines_are_one_click_away_and_not_on_this_page(self, tmp_path, store):
        """Two suites of 36 and 35 readable lines is 71 rows on one page, which nobody reads."""
        directory = checklist_tree(tmp_path, build_manifest(), other_suite())
        assert "how it checks it" not in render.checklist_page(store, checklists=directory)
        suite = render.checklist_page(store, checklists=directory, suite="cosmic-settings")
        assert "how it checks it" in suite, \
            "the link into an item page lives on the suite page: the listing's silence is a choice, not an absence"

    def test_the_page_cites_the_document_rather_than_the_endpoint_it_was_fetched_from(self, tmp_path, store):
        """The manifest stores the raw URL because a script reads it; a person gets the page with line numbers."""
        directory = checklist_tree(tmp_path, build_manifest(), other_suite())
        page = render.checklist_page(store, checklists=directory)
        assert "raw.githubusercontent.com" not in page
        assert "upstream <code>TESTING.md</code>" in page

    def test_the_absence_columns_are_named_as_two_different_kinds(self, tmp_path, store):
        """The listing's own half of the rule the suite page holds."""
        directory = checklist_tree(tmp_path, build_manifest(), other_suite())
        page = render.checklist_page(store, checklists=directory)
        assert "A checkbox with no verdict is not a failed checkbox" in page

    def test_a_checklist_with_no_upstream_document_says_that_rather_than_citing_nothing(self, tmp_path, store):
        directory = checklist_tree(tmp_path, {"suite": "no-upstream", "source": "", "join_gaps": {},
                                              "items": [{"n": 1, "slug": "x", "checkbox": "- [ ] x",
                                                         "mode": "not-automated", "items": [],
                                                         "friendly": "X."}]})
        page = render.checklist_page(store, checklists=directory)
        assert "no upstream document named" in page, \
            "an empty citation cell reads as an oversight; the page has to say the manifest names nothing"

    def test_an_unreadable_manifest_is_listed_as_unreadable_rather_than_dropped(self, tmp_path, store):
        """Dropping the row would hide the fault; the listing has to carry it and say what is wrong with it."""
        directory = checklist_tree(tmp_path, build_manifest())
        (directory / "system76-power.json").write_text("{not json", encoding="utf-8")
        page = render.checklist_page(store, checklists=directory)
        assert "manifest unreadable" in page and "system76-power" in page

    def test_the_join_warning_is_stated_for_a_suite_whose_manifest_cannot_be_vouched_for(self, tmp_path, store):
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest("unjoined-id")))
        assert "coverage join nobody can vouch for" in page
        assert "checklist_join.py" in page, "the warning names the command that regenerates the manifest"

    def test_the_healthy_manifest_raises_no_warning_anywhere(self, tmp_path, store):
        """The other half of a warning pin: a manifest that is accounted for gets silence, not an alarm."""
        directory = checklist_tree(tmp_path, build_manifest())
        listing = render.checklist_page(store, checklists=directory)
        suite = render.checklist_page(store, checklists=directory, suite="cosmic-settings")
        assert "not accountable" not in suite and "nobody can vouch for" not in listing


class TestAJoinFaultIsReportedOnThePageThatUsesIt:
    """A manifest that cannot account for its own join says so, on the page that reads the join."""

    def test_a_test_whose_verdicts_reach_no_checkbox_says_so_on_the_suite(self, tmp_path, store):
        """The dangerous case: the join exists, and it leaves real verdicts with no line to land on."""
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest("silent-test")),
                                     suite="cosmic-settings")
        assert "coverage join is not accountable" in page
        assert "may be missing verdicts that exist" in page, \
            "a fault in the join makes the verdict column unreliable, so the page says which column to distrust"
        assert "never reach a checkbox" in page, "and names the fault rather than only announcing that one exists"

    def test_a_plan_is_reported_as_a_plan(self, tmp_path, store):
        """The counterweight to the pin above, so the banner cannot become a general alarm."""
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest("plan")),
                                     suite="cosmic-settings")
        assert "not accountable" not in page
        assert "no test yet" in page, "the plan is still visible; it is simply not an alarm"

    def test_a_gap_record_in_an_unknown_shape_is_said_on_the_page(self, tmp_path, store):
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest("unreadable-gaps")),
                                     suite="cosmic-settings")
        assert "a shape this hub does not read" in page, \
            "an unreadable gap record is not the same as an empty one, and the page must not choose for the reader"


    def test_a_line_the_harness_skipped_reads_as_not_run_in_the_table_too(self, tmp_path, store):
        """The suite table and the counts under it have to speak about the same bundle the same way.

        The counts already folded `skipped` into a recorded verdict and a non-pass; the row's word did not, so a page
        said "no verdict recorded: no collected bundle reported it" three columns from "3 with a recorded verdict /
        2 of those, not a pass".
        """
        record_bundle(store, "run-skip", [{"id": "dark.panel", "status": "skipped", "summary": "area not bounded",
                                          "evidence": []}])
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path, build_manifest()),
                                     suite="cosmic-settings")
        assert 'class="badge b-notrun">not run<' in page, "the row speaks the glossary's word"
        assert "the harness skipped this item in the newest run" in page, \
            "and its note says the harness declined, which is neither a pass nor a failure of the box"


class TestAnItemPageKeepsItsVocabularyHonest:
    def test_a_bundles_own_word_is_folded_into_the_sites_word_and_still_quoted(self, tmp_path, store):
        """Criterion 5 on the two tables that print one verdict per row, and the fact the fold would hide.

        A bundle says `skipped`; this hub means `not run`, and the glossary is the only status vocabulary a page may
        print in a badge.  The bundle's word is kept beside the folded one because "the harness declined to measure",
        "the harness could not tell" and "the box failed" are three different facts, and a page that prints only the
        vocabulary word loses which one happened.
        """
        record_bundle(store, "run-skip", [{"id": "dark.panel", "status": "skipped", "summary": "area not bounded",
                                          "evidence": []}])
        page = render.checklist_item(store, "cosmic-settings", "1",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert 'class="badge b-notrun">not run<' in page, \
            "the badge speaks the glossary's word, the same word the counts on the suite page use"
        assert "the harness said" in page and "<code>skipped</code>" in page, \
            "and the bundle's own word is quoted next to it, not silently replaced"

    def test_a_skipped_verdict_is_not_introduced_as_a_verdict_that_was_never_recorded(self, tmp_path, store):
        """The sentence this page used to print about a `skipped` line was about a different fact.

        The row fell through the recorded-verdict branch into the mode branch, so a store holding a skipped verdict was
        described as having no bundle report the item at all - contradicting the counts on the same page, which
        recorded it and called it a non-pass.
        """
        record_bundle(store, "run-skip", [{"id": "dark.panel", "status": "skipped", "summary": "area not bounded",
                                          "evidence": []}])
        page = render.checklist_item(store, "cosmic-settings", "1",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "no collected bundle in this store reported it" not in page, \
            "one did report it: the harness ran nothing and wrote that down"
        assert "the harness skipped this item in the newest run" in page, \
            "and the page says what the store actually holds, including that it is not a failure of the box"

    """A `/checklists/<suite>/<n>` page names the ids a verdict is joined on, and says when there are none."""

    def test_an_item_with_no_test_says_no_verdict_can_be_joined(self, tmp_path, store):
        page = render.checklist_item(store, "cosmic-settings", "3",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "no test file covers this checkbox" in page
        assert "none - no verdict can be joined to this checkbox" in page
        assert "No bundle item id is wired to this checkbox" in page

    def test_an_item_with_an_id_and_no_bundle_shows_the_id_without_inventing_a_verdict(self, tmp_path, store):
        """The id is what the join claims; if no bundle reported it, the page has to show that and stop."""
        page = render.checklist_item(store, "cosmic-settings", "1",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "dark.panel" in page
        assert "no collected bundle in this store has reported any of these item ids" in page, \
            "an empty verdict table with no sentence reads as 'nothing to see', which is a different claim"

    def test_a_manual_item_names_the_key_a_person_records_under(self, tmp_path, store):
        page = render.checklist_item(store, "cosmic-settings", "2",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "theme.clock" in page
        assert "(a person's record is joined on this name)" in page

    def test_a_persons_record_is_labelled_as_a_persons_record(self, tmp_path, store):
        store.create_manual({"id": "man-20261228-clock", "box": "10.17.90.120", "operator": "jacob",
                             "state": "closed", "started": "2026-12-28T16:00:00+0000",
                             "items": [{"item": "theme.clock", "verdict": "passed", "note": "watched it change"}]})
        page = render.checklist_item(store, "cosmic-settings", "2",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "a person recorded this; the harness cannot observe it" in page
        assert "It never becomes a harness verdict." in page, \
            "a hand verdict must not be allowed to look like a machine one"

    def test_the_decision_on_a_line_is_shown_with_the_line(self, tmp_path, store):
        """Why a line is manual is a decision, and the page that states the state states the reason."""
        page = render.checklist_item(store, "cosmic-settings", "2",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "The decision on this item" in page
        assert "the harness cannot be at the box at dusk" in page

    def test_an_item_number_the_suite_does_not_have_says_which_numbers_it_does(self, tmp_path, store):
        page = render.checklist_item(store, "cosmic-settings", "999",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "No item 999" in page
        assert "Nothing was invented to fill the gap" in page

    def test_an_item_whose_verdict_arrives_is_shown_with_the_run_it_came_from(self, tmp_path, store):
        record_bundle(store, "run-1", [{"id": "dark.panel", "status": "failed",
                                       "evidence": [{"path": "artifacts/dark-panel.png"}]}])
        page = render.checklist_item(store, "cosmic-settings", "1",
                                     checklists=checklist_tree(tmp_path, build_manifest()))
        assert "Verdicts the harness recorded for it" in page
        assert "run-1" in page and "dark-panel.png" in page
        assert "build not recorded" in page, \
            "the verdict is shown, and so is the fact that its run never proved which build it was taken on: an " \
            "unattributed verdict belongs to no side of a pair, and the row has to be able to say that"
        assert "no build attributed" not in page, \
            "the sentence the row printed for every verdict, proved or not: the item index has never carried a " \
            "`side` key, it carries `build` and `build_verdict`, and the cell was reading the wrong one"


class TestWhichSideMeasuredEachCheckbox:
    """Issue #2: `checklist.counts()` computed three A/B tallies that no page ever printed.

    Resolved by wiring them, because "how much of this checklist has been measured on both builds?" is a question this
    page should answer - and by saying out loud what the numbers count, since a checklist page counts **checkbox lines**
    and a campaign page counts **claims**, and a reader who takes one for the other is reading a different number.
    """

    def _rows(self) -> list[dict]:
        def item(**sides):
            return {"mode": "automated", "verdict": "passed" if any(sides.values()) else None,
                    "sides": {"baseline": None, "candidate": None, "unattributed": None, **sides}}

        return [item(baseline={"v": 1}, candidate={"v": 1}),          # paired on both builds
                item(baseline={"v": 1}),                              # baseline (A) only
                item(candidate={"v": 1}),                             # candidate (B) only
                item(unattributed={"v": 1}),                          # a verdict, no build named for it
                item()]                                               # never measured anywhere

    def test_the_four_side_categories_count_what_they_say(self):
        from hub import checklist

        tally = checklist.counts(self._rows())
        assert tally["paired on both builds"] == 1, tally
        assert tally["baseline (A) only"] == 1 and tally["candidate (B) only"] == 1, tally
        assert tally["measured on neither side"] == 1, tally
        assert tally["not attributed to a build"] == 1, tally

    def test_the_sentence_prints_those_numbers_and_names_its_unit(self):
        from hub import checklist

        page = render._sides_sentence(checklist.counts(self._rows()))
        for number, words in (("1 on both builds", "paired"), ("1 on the baseline (A) only", "A only"),
                              ("1 on the candidate (B) only", "B only"), ("1 on neither side", "neither")):
            assert number in page, f"{words}: {page}"
        assert "5 checkbox line(s), and where this store has measured them" in page, page
        assert "cannot attach to a build" in page, "an unattributed verdict is stated apart, not folded in"
        assert "These count <b>checkbox lines in this checklist</b>, not the claims " in page, \
            "the count that can be confused with a campaign's is the one that has to say what it counts"
        assert "a count counts claims, not fragments" in page, "and it links to the glossary's own sentence"

    def test_the_suite_page_prints_it_for_real(self, tmp_path):
        """The point of the issue: the numbers reach a page, not only a dict."""
        store = Store(tmp_path / "store")
        record_bundle(store, "run-one", [{"id": "dark.panel", "status": "passed",
                                          "evidence": [{"path": "items/a.png"}]}])
        page = render.checklist_page(store, checklists=checklist_tree(tmp_path / "cl", build_manifest()),
                                     suite="cosmic-settings")
        assert "and where this store has measured them" in page, page[:2000]
        assert "on neither side" in page and "on both builds" in page, page[:2000]
        assert "cannot attach to a build at all" in page, \
            "this fixture has a verdict from a run that named no build, and the page has to say so rather than " \
            "leave the checkbox counted nowhere"
        assert "not the claims of a campaign comparison" in page
