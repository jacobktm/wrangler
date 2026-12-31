"""The QA export: the upstream checklist, marked from recorded evidence, every line linked to that evidence.

The artifact was specified on 2026-12-29 by showing it: the upstream `TESTING.md` itself - headings, wording and
nesting unchanged - with the boxes filled in, "but the report should have hyperlinks by each item to the evidence".
These pins hold three things at once.

**Fidelity to the contract.**  The export re-emits upstream's headings, wording, order and nesting.  A report that
rewords a checkbox reports on a checklist that does not exist, and a reviewer pasting it into a pull request would be
pasting a different contract than the one upstream maintains.

**Marks that only come from evidence.**  A `[x]` means the pair rule settled that line with verdicts from runs that
each proved which build they ran on.  The pair words here come from `hub.campaigns.pair_result`, not a second copy of
them, so the release call, the campaign page and this export change together or not at all.  Unsettled verdicts
(`unknown`, `skipped`, `error`), one-sided measurements, unattributed verdicts and uncovered lines each stay
unchecked, and each gets a **different** sentence: four kinds of absence, four sentences.

**Labels that name a build.**  The version string a box reported and the commit tail inside it - never a branch name.
A branch is a label that moves; `1.12.0~1798469446~26.04~081599f` names one set of bytes.

Every store here is synthetic and lives in a temp directory: nothing in this file touches a lab box or the hub.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from hub import checklist, checklist_doc, qareport
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]
SUITE = "cosmic-settings"
HOST = "10.17.91.235"
RUN_A, RUN_B = "20261229T170000Z-aaaaaa", "20261229T175933Z-5f1883"

#: Two builds, spelled as Pop!_OS spells them, commit tail last.  The tail is what the export must show; the branch
#: name attached to the candidate is provenance, and appears nowhere in a build label.
BASELINE = "1.12.0~1798041764~26.04~93fdf5e"
CANDIDATE = "1.12.0~1798469446~26.04~081599f"
BRANCH = "testing-cosmic-settings-pr2378"

#: The hub's own address, set in settings so an export's links resolve somewhere a reviewer can click.
BASE = "http://10.17.89.81:8080"


# --- fixtures --------------------------------------------------------------------------------------------

def make_store(tmp_path: Path, verdicts: dict[str, tuple[str | None, str | None]],
               *, build_verdict: str = "matched") -> Store:
    """One run per side, each verified to its own build, carrying these verdicts.

    `verdicts` maps a bundle id to its verdict on the baseline and on the candidate.  `None` means that run never
    recorded the item at all - a different absence from `unknown`, which means the harness measured and could not
    tell.  `build_verdict` is what the run's own `apt-cache policy` answer produced: `mismatch` means the run never
    proved which build it was taken on, so its verdicts join neither side.
    """
    store = Store(tmp_path / "store")
    for side, run_id, version in (("baseline", RUN_A, BASELINE), ("candidate", RUN_B, CANDIDATE)):
        store.save_run(HOST, run_id, {
            "host": HOST, "run_id": run_id, "suite": SUITE, "selection": "-k 'the whole checklist'",
            "run_status": "passed", "started": f"2026-12-29{'T17:00:00+0000' if side == 'baseline' else 'T18:00:00+0000'}",
            "build": {"side": side, "verdict": build_verdict, "subject": SUITE,
                      "expected": {"version": version, "branch": BRANCH},
                      "found": {SUITE: {"installed": version, "commit": version.split("~")[-1]}}},
        })
        index = 0 if side == "baseline" else 1
        bundle = store.run_dir(HOST, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps({
            "created": "2026-12-29T17:05:00+0000",
            "tests": [{"id": name, "status": pair[index], "summary": ""}
                      for name, pair in verdicts.items() if pair[index]]}), encoding="utf-8")
    store.save_config({"resources": {"base_url": BASE}, "defaults": {"targets": {SUITE: {
        "baseline": {"package": SUITE, "version": BASELINE},
        "candidate": {"package": SUITE, "version": CANDIDATE, "branch": BRANCH}}}}})
    return store


def committed_manifest(suite: str = SUITE) -> dict:
    """The manifest the hub actually serves - because a pin about an export should read the real checklist."""
    return json.loads((REPO / "checklists" / f"{suite}.json").read_text(encoding="utf-8"))


def export_rows(store: Store, suite: str = SUITE) -> list[dict]:
    """The export's rows: the manifest's checkboxes joined to this store's verdicts on both sides."""
    index = store.item_index()
    return checklist.paired(checklist.rows(committed_manifest(suite), index, store.manuals()), index, suite=suite)


def marks(store: Store, suite: str = SUITE) -> dict[int, tuple[str, str, str]]:
    return qareport.decide(export_rows(store, suite))


def uncovered(store: Store, suite: str = SUITE) -> list[tuple[int, str]]:
    """Upstream lines nobody has written a test for, as `(n, checkbox)`.

    Asked by property rather than by number.  A pin that named `marks(store)[1]` broke the day coverage was added
    to that line, because the number belongs to the checklist and not to the pin: the rule under test is about
    **uncovered** lines, so the pin asks for one.  Anchoring on the upstream wording - the same rule
    `scripts/checklist_join.py` uses, "a join is a quotation, never a position" - is what keeps a coverage change
    on one line from rewriting an unrelated pin.
    """
    gaps = []
    for row in export_rows(store, suite):
        # Four kinds of absence and this is the strongest one: no test id joined to the line, nothing that merely
        # looked at the area, and not a line a person decided stays manual.  The other three each get their own
        # sentence, and a pin that picked a line by number once coverage moved has already been measured.
        if row.get("item_ids") or row.get("observed") or row.get("mode") == "manual":
            continue
        gaps.append((row["n"], row.get("checkbox") or ""))
    return gaps


def export(store: Store, suite: str = SUITE, base: str = BASE) -> str:
    return qareport.export(store, suite, committed_manifest(suite), base=base)


def line(exported: str, needle: str) -> str:
    """The exported line that names a checkbox, so a pin can assert about one claim at a time."""
    return next(row for row in exported.splitlines() if needle in row and row.lstrip().startswith("- ["))


# --- the marking rule, one pin per branch ----------------------------------------------------------------

class TestTheMarkingRule:
    """The rule as stated on 2026-12-29, and the sentence the export owes each case."""

    def test_passing_on_both_builds_is_checked(self, tmp_path):
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        mark, note, rule = marks(store)[17]
        assert mark == "x" and rule == "pair rule", (mark, note, rule)
        assert "both recorded passed" in note, note

    def test_failing_on_both_builds_is_unchecked_and_says_it_is_not_a_regression(self, tmp_path):
        """A line broken on the baseline was never working, so the export must not call it a regression."""
        store = make_store(tmp_path, {"added.sound_amplification_switch": ("failed", "failed"),
                                      "added.sound_amplification_ceiling": ("failed", "failed")})
        mark, note, _rule = marks(store)[21]
        assert mark == " " and note == "failing on both builds - not a regression", (mark, note)

    def test_failing_on_a_and_passing_on_b_is_checked(self, tmp_path):
        """An improvement is proven work: the candidate does what the baseline could not."""
        store = make_store(tmp_path, {"added.sound_balance_works": ("failed", "passed"),
                                      "added.sound_balance_after_volume": ("failed", "passed")})
        mark, note, _rule = marks(store)[20]
        assert mark == "x" and note == "failed on A, passes on B", (mark, note)

    def test_passing_on_a_and_failing_on_b_is_unchecked_and_called_a_regression(self, tmp_path):
        """The case the whole harness exists to catch, marked so it cannot be misread as a pass."""
        store = make_store(tmp_path, {"added.sound_output_volume": ("passed", "failed"),
                                      "added.sound_input_volume": ("passed", "failed"),
                                      "added.sound_volumes_independent": ("passed", "failed")})
        mark, note, _rule = marks(store)[19]
        assert mark == " " and "REGRESSION" in note, (mark, note)

    def test_a_regression_is_listed_at_the_top_of_the_export_as_well_as_on_its_line(self, tmp_path):
        store = make_store(tmp_path, {"added.sound_output_volume": ("passed", "failed"),
                                      "added.sound_input_volume": ("passed", "failed"),
                                      "added.sound_volumes_independent": ("passed", "failed")})
        header, body = export(store).split("# Testing", 1)
        assert "**Regressions**" in header and "line 19" in header, header
        assert "Output & Input volume sliders work independently" in header

    def test_an_unsettled_verdict_is_not_comparable_rather_than_a_failure(self, tmp_path):
        """The harness could not tell is not the software failed: a tooling gap never becomes a product finding."""
        for verdict in ("unknown", "skipped", "error"):
            store = make_store(tmp_path, {"system.hostname_changes": (verdict, verdict)})
            mark, note, _rule = marks(store)[36]
            assert mark == " " and "not comparable" in note, (verdict, mark, note)

    def test_a_verdict_on_one_build_only_proves_nothing_about_the_pair(self, tmp_path):
        store = make_store(tmp_path, {"time.twenty_four_hour_everywhere": (None, "passed")})
        mark, note, _rule = marks(store)[32]
        assert mark == " " and "one build only" in note, (mark, note)

    def test_a_line_no_test_covers_says_no_test_covers_this_line(self, tmp_path):
        """Not the same fact as "no verdict": nobody wrote the test, so nothing could be recorded."""
        store = make_store(tmp_path, {})
        gaps = uncovered(store)
        assert gaps, "every upstream line is covered, so this pin has nothing to report on and must go"
        number, checkbox = gaps[0]
        mark, note, rule = marks(store)[number]
        assert mark == " " and note == "no test covers this line" and rule == "no coverage", (number, checkbox,
                                                                                             mark, note, rule)

    def test_a_line_that_gained_a_test_stops_being_reported_as_uncovered(self, tmp_path):
        """Coverage is read from the committed manifest, so the export moves when a test module joins a line.

        Item 1 - "Able to disconnect from and connect to a network." - sat in `join_gaps` for a year with a
        parking note.  `tests/cosmic-settings/test_network_disconnect_rejoin.py` joins it by quotation, and this
        pin is the export half of that: the line must stop saying "no test covers this line" and must name the id
        that covers it, so a reviewer sees the evidence rather than the old excuse.
        """
        both = {"network.disconnect_is_witnessed": ("passed", "passed"),
                "network.forget_and_join_again": ("passed", "passed")}
        store = make_store(tmp_path, both)
        line = next(row for row in export_rows(store)
                    if "Able to disconnect from and connect to a network" in (row.get("checkbox") or ""))
        assert set(line["item_ids"]) == set(both), line
        mark, note, rule = marks(store)[line["n"]]
        assert mark == "x" and rule == "pair rule", (mark, note, rule)
        assert "no test covers this line" not in note, note

    def test_coverage_that_only_observed_the_area_says_it_settled_nothing(self, tmp_path):
        """An affordance being present is not a device reconnecting: those ids ran, and they prove nothing here."""
        store = make_store(tmp_path, {"bluetooth.affordances": ("passed", "passed")})
        mark, note, _rule = marks(store)[3]       # "Paired device can be disconnected & reconnected."
        assert mark == " " and "bluetooth.affordances" in note and "settle nothing" in note, (mark, note)

    def test_a_verdict_from_an_unverified_run_never_marks_a_line(self, tmp_path):
        """`build.verdict == matched` is what joins a verdict to a side; without it the side has no measurement."""
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")},
                           build_verdict="mismatch")
        mark, note, _rule = marks(store)[17]
        assert mark == " " and "no build-verified verdict" in note, (mark, note)

    def test_a_persons_verdict_is_reported_as_evidence_that_proves_no_build(self, tmp_path):
        """A manual entry names a person and a moment, not a build, so its checkbox stays empty and says why.

        This is the honest half of a rule the hub cannot work around: until a manual record carries a run, no export
        may attribute what a person saw to a version.  The verdict is still linked, because it is real evidence.
        """
        store = make_store(tmp_path, {})
        store.create_manual({"id": "man-2026-12-29-scroll", "operator": "jacob",
                             "started": "2026-12-29T05:00:00+0000", "state": "closed",
                             "items": ["touchpad.two_finger_scroll"],
                             "verdicts": {"touchpad.two_finger_scroll": "passed"},
                             "notes": {"touchpad.two_finger_scroll": "two fingers, both directions"}})
        rows = export_rows(store)
        scroll = next(row for row in rows if int(row["n"]) == 28)
        assert scroll["manual"], "the person's record has to reach the row"
        mark, note, _rule = qareport.decide(rows)[28]
        assert mark == " " and "no build attribution" in note and "jacob" in note, (mark, note)
        assert any("/manual/man-2026-12-29-scroll" in link for link in qareport.evidence_links(scroll, SUITE))
        exported = export(store)
        assert "no build attribution" in line(exported, "All scrolling settings work as expected."), exported

    def test_a_manual_line_with_no_record_says_a_person_owes_it(self, tmp_path):
        """Items 27/28 as they stand after 2026-12-30: no automated ids at all, and nobody has checked them yet.

        The line used to read "no test covers this line", which is true of a manual checkbox in the way it is true
        of the moon - and it hid the one fact a release call needs, that this is a human check with nothing
        recorded.  A missing test and an unmade human check are different work, and the export has to tell them
        apart for the rule about empty boxes to mean anything.
        """
        store = make_store(tmp_path, {})
        mark, note, rule = marks(store)[27]
        assert mark == " ", "nothing recorded means nothing ticked, whichever kind of absence it is"
        assert "a check a person makes by hand, by decision" in note and \
            "no manual verdict for it is recorded" in note, note
        assert rule == "manual by decision, nothing recorded", rule
        assert "no test covers this line" not in note, "a manual checkbox is not an unwritten test"

    def test_the_count_of_proven_boxes_counts_only_what_the_pair_rule_settled(self, tmp_path):
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed"),
                                      "added.sound_output_volume": ("passed", "failed"),
                                      "added.sound_input_volume": ("passed", "failed"),
                                      "added.sound_volumes_independent": ("passed", "failed")})
        report = qareport.summary(store, SUITE, committed_manifest())
        assert report["total"] == 40, report["total"]
        assert report["ours"] == 4, "the manifest's added lines are not counted apart from upstream's"
        assert report["proven"] == 1, report["proven"]
        assert [row["n"] for row in report["regressions"]] == [19], report["regressions"]


# --- upstream's structure, kept --------------------------------------------------------------------------

class TestUpstreamStructureSurvives:
    """The export is the contract, so the contract has to come back out unchanged but for its marks."""

    def test_an_export_with_nothing_recorded_checks_no_box_and_explains_every_line(self, tmp_path):
        """Zero evidence still makes a useful report: 40 empty boxes, each with the reason it is empty.

        This is the state the hub is in today for most of the checklist, and it is the state most likely to be
        misread as "the build failed".  Nothing is checked, every line says why, and the header counts it as zero.
        Forty, not 36: the 36 upstream boxes plus the 4 this project added, and the header keeps those two numbers
        apart so a reviewer never reads our count as the contract's.
        """
        store = make_store(tmp_path, {})
        header, rest = export(store).split("# Testing", 1)
        assert "- [x]" not in rest, "an export with no evidence has no right to check a box"
        unchecked = [row for row in rest.splitlines() if row.lstrip().startswith("- [ ]")]
        assert len(unchecked) == 40, len(unchecked)
        assert all("  — " in row for row in unchecked), \
            [row for row in unchecked if "  — " not in row][:3]
        assert "Result: 0 of 40 checkboxes proven on this pair (36 upstream, 4 this project added)" in header, header

    def test_headings_and_subsections_survive_into_the_export(self, tmp_path):
        """`### Desktop` and `#### Dock` are how a reader finds a line again; flattening them loses the map."""
        exported = export(make_store(tmp_path, {}))
        for heading in ("## Checklist", "### Network & Wireless", "#### Wi-Fi", "#### Bluetooth", "#### Wallpaper",
                        "#### Appearance", "#### Panel", "#### Dock", "### Displays", "### Sound",
                        "### Power & Battery", "### Input Devices", "#### Touchpad", "### Applications",
                        "#### Default Applications", "#### X11 Applications Compatibility", "### Time & Language",
                        "### System & Accounts", "#### About"):
            assert heading in exported, heading

    def test_the_checkboxes_are_upstream_words_in_upstream_order(self, tmp_path):
        """Word for word, number for number - the fidelity claim of the whole export, checked on the export itself.

        The check is done on the upstream part of the file, and separately on the section this project added:
        splicing our four lines into upstream's document would break this, and so would losing one of theirs.
        """
        exported = export(make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")}))
        _document, upstream = checklist_doc.load(SUITE, REPO)
        _additions, ours = checklist_doc.load_additions(SUITE, REPO)
        body = exported.split("# Testing", 1)[1]
        upstream_part, added_part = body.split("## Additions this project makes", 1)
        marks_out = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", upstream_part, flags=re.MULTILINE)
        assert len(marks_out) == len(upstream), (len(marks_out), len(upstream))
        assert [text for _mark, text in marks_out] == [item.text for item in upstream]
        added_marks = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", added_part, flags=re.MULTILINE)
        assert [text for _mark, text in added_marks] == [item.text for item in ours], \
            "the added lines are exported as ours, in the additions document's own words and order"

    def test_nesting_survives(self, tmp_path):
        """system76-power indents 13 claims under each switchable-graphics parent; the export keeps the indent."""
        exported = export(make_store(tmp_path, {}), suite="system76-power")
        body = exported.split("# Testing", 1)[1]
        nested = [row for row in body.splitlines() if row.startswith("    - [ ] ")]
        assert len(nested) == 27, len(nested)
        assert all("Switching from" in row or "graphics" in row for row in nested), nested[:3]

    def test_a_parent_line_is_marked_from_its_sub_items_and_names_that_as_its_rule(self, tmp_path):
        """Upstream made a heading a checkbox too; no test settles a heading, so its children decide it."""
        store = make_store(tmp_path, {})
        decided = marks(store, suite="system76-power")
        _document, lines = checklist_doc.load("system76-power", REPO)
        parents = [item for item in lines if any(child.parent == item.text for child in lines)]
        assert len(parents) == 2, [item.text for item in parents]
        for parent in parents:
            mark, note, rule = decided[parent.n]
            assert mark == " ", "no verdicts exist, so no parent may be checked"
            assert rule == "a parent line, decided by its sub-items", rule
            assert note.endswith("sub-items proven"), note

    def test_a_parent_line_is_checked_only_when_every_sub_item_is(self, tmp_path):
        """All children proven is the only road to a parent's box, and partial proof is counted in words."""
        rows = [{"n": 1, "depth": 0, "item_ids": [], "sides": {}},
                {"n": 2, "depth": 1, "item_ids": ["a.one"], "sides": {"baseline": {"verdict": "passed"},
                                                                     "candidate": {"verdict": "passed"}}},
                {"n": 3, "depth": 1, "item_ids": ["a.two"], "sides": {"baseline": {"verdict": "passed"},
                                                                     "candidate": {"verdict": "passed"}}}]
        decided = qareport.decide(rows)
        assert decided[1][:2] == ("x", "2 of 2 sub-items proven"), decided[1]
        rows[2]["sides"] = {"baseline": {"verdict": "passed"}, "candidate": {"verdict": "failed"}}
        decided = qareport.decide(rows)
        assert decided[1][:2] == (" ", "1 of 2 sub-items proven"), decided[1]
        assert decided[3][:1] == (" ",) and "REGRESSION" in decided[3][1], decided[3]

    def test_two_upstream_lines_that_share_a_text_keep_two_answers(self, tmp_path):
        """system76-power writes "Switching from Integrated to NVIDIA" under `### CLI` and again under `### GNOME Shell`.

        Matching by text would merge them: a `system76-powerctl` proof would check a desktop-app checkbox.  The
        join carries the section, so the export marks each line from its own evidence.
        """
        store = make_store(tmp_path, {})
        rows = [row for row in export_rows(store, "system76-power")
                if row["checkbox"] == "Switching from Integrated to NVIDIA"]
        assert len(rows) == 2, rows
        assert {row["section"] for row in rows} == {"CLI", "GNOME Shell"}
        assert rows[0]["item_ids"] != rows[1]["item_ids"], "different code, different ids"
        assert rows[0]["tests"] != rows[1]["tests"]


# --- a build is its version, not its branch -------------------------------------------------------------

class TestABuildIsItsVersion:
    """The identity question, answered 2026-12-29: the version string, and the commit tail inside it."""

    def test_the_commit_tail_of_a_pop_os_version(self):
        assert qareport.commit_of(CANDIDATE) == "081599f"
        assert qareport.commit_of("1.2.8~1797592678~26.04~03dd74e") == "03dd74e"

    def test_a_version_with_no_commit_shaped_tail_returns_nothing_rather_than_a_guess(self):
        assert qareport.commit_of("1.12.0-1") == ""
        assert qareport.commit_of("") == ""

    def test_both_build_columns_name_the_version_the_box_reported_and_its_commit(self, tmp_path):
        exported = export(make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")}))
        assert f"{SUITE} {BASELINE} (commit 93fdf5e)" in exported
        assert f"{SUITE} {CANDIDATE} (commit 081599f)" in exported

    def test_a_branch_name_never_names_a_build_in_the_export(self, tmp_path):
        """The branch is where the hub expected the build to come from; the label is what the box ran.

        `testing-cosmic-settings-pr2378` gets repushed, retired or reused.  `…1798469446~26.04~081599f` names one
        set of bytes forever, so it is the identity in the header, on the page and in the index.
        """
        exported = export(make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")}))
        assert BRANCH not in exported, "a branch name reached a build label"
        assert "081599f" in exported

    def test_a_side_that_was_declared_but_never_measured_says_so_and_shows_the_plan(self, tmp_path):
        """`not measured` is a fact about the lab.  It is printed instead of a version, never as a clean result."""
        store = make_store(tmp_path, {})
        for run_id in (RUN_A, RUN_B):
            store.run_dir(HOST, run_id).joinpath("meta.json").unlink()
        facts = qareport.campaign_side_facts(store, SUITE)
        assert facts["candidate"]["seen"] == {}, facts["candidate"]
        label = qareport.side_label(facts["candidate"], SUITE)
        assert label.startswith("not measured"), label
        assert CANDIDATE in label and BRANCH in label, "declared as a plan, labelled as a plan"

    def test_two_verified_builds_on_one_side_are_both_printed(self, tmp_path):
        """Two runs, two versions: collapsing them into one label would guess which run the reader means."""
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        older = "1.12.0~1798100000~26.04~deadbee"
        store.save_run(HOST, "20261228T100000Z-bbbbbb", {
            "host": HOST, "run_id": "20261228T100000Z-bbbbbb", "suite": SUITE,
            "started": "2026-12-28T10:00:00+0000",
            "build": {"side": "candidate", "verdict": "matched", "subject": SUITE,
                      "found": {SUITE: {"installed": older, "commit": "deadbee"}}}})
        label = qareport.side_label(qareport.campaign_side_facts(store, SUITE)["candidate"], SUITE)
        assert CANDIDATE in label and older in label, label
        assert label.count(";") == 1, label

    def test_a_version_with_no_commit_tail_says_there_is_none(self, tmp_path):
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        version = "1.12.0~1798000000~26.04"
        for run_id in (RUN_A, RUN_B):
            meta = store.read_meta(HOST, run_id)
            meta["build"]["found"][SUITE] = {"installed": version}
            meta["build"].pop("expected", None)
            store.save_run(HOST, run_id, meta)
        label = qareport.side_label(qareport.campaign_side_facts(store, SUITE)["baseline"], SUITE)
        assert version in label and "no commit tail" in label, label

    def test_a_run_that_did_not_prove_its_build_is_counted_as_unverified_not_hidden(self, tmp_path):
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")},
                           build_verdict="mismatch")
        facts = qareport.campaign_side_facts(store, SUITE)
        assert facts["candidate"]["seen"] == {} and facts["candidate"]["unverified_runs"] == 1, facts["candidate"]


# --- every claim is one click from its evidence ---------------------------------------------------------

class TestTheEvidenceLinks:
    """A reviewer must be able to check any box without asking anyone where it came from."""

    def test_a_marked_line_links_its_checkbox_page_its_ids_and_both_runs(self, tmp_path):
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        row = line(export(store), "Displays can be rearranged via dragging")
        assert f"/checklist/{SUITE}/17" in row, row
        assert (f"/bundle/{HOST}/{RUN_A}/items/displays.rearrange_by_dragging/" in row
                or f"/bundle/{HOST}/{RUN_B}/items/displays.rearrange_by_dragging/" in row), \
            "the id links into the bundle folder that recorded it - one click, not an item page in between"
        assert f"/run/{HOST}/{RUN_A}" in row and f"/run/{HOST}/{RUN_B}" in row, row

    def test_an_unmarked_line_still_links_its_checkbox_page(self, tmp_path):
        """The reader of an empty box needs to see what would settle it, so the line is still a way in."""
        row = line(export(make_store(tmp_path, {})), "Able to disconnect from and connect to a network")
        assert f"/checklist/{SUITE}/1" in row, row

    def test_links_stay_relative_until_the_hub_knows_its_own_address(self, tmp_path):
        """Unset `resources.base_url` and the export says its links are hub-relative instead of inventing a host."""
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        store.save_config({"defaults": {}})
        exported = export(store, base="")
        assert "hub-relative" in exported, exported.splitlines()[:10]
        body = exported.split("# Testing", 1)[1]
        assert "http://" not in body and "https://" not in body, "relative links, no invented host"

    def test_the_export_links_only_routes_the_hub_serves(self, tmp_path):
        """A dead link in an export is worse than no link: someone clicks it while making a release decision.

        Hub links have to be routes `hub.serve` answers, and the only outside links allowed are the upstream ones
        the manifest itself names.  A new route means updating both this pin and the router.
        """
        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed"),
                                      "bluetooth.affordances": ("passed", "passed")})
        store.create_manual({"id": "man-x", "operator": "jacob", "state": "open", "items": []})
        served = ("/checklist/", "/run/", "/history/manual/", "/resources/", "/bundle/")
        hub_links, outside = 0, []
        for target in re.findall(r"\]\((https?://[^)\s]+)\)", export(store)):
            if target.startswith(BASE):
                hub_links += 1
                assert target[len(BASE):].startswith(served), f"the export links {target}, which no route serves"
            else:
                outside.append(target)
        assert hub_links >= 4, hub_links
        assert all(target.startswith("https://github.com/pop-os/") for target in outside), outside

    def test_the_upstream_document_itself_is_linked(self, tmp_path):
        """The reader needs the contract next to the marks, and the digest of the revision measured against."""
        exported = export(make_store(tmp_path, {}))
        assert "https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md" in exported, \
            "the checklist is cited at the page a reviewer can read, not the raw endpoint a script fetches"
        assert "e384a4b3a81efac9" in exported, "the checklist revision, so a report names what it was measured against"
        assert "https://github.com/pop-os/cosmic-settings" in exported, "and where a commit tail can be looked up"

    def test_a_source_this_file_cannot_parse_is_still_cited_verbatim(self):
        """Rewriting a URL that does not match the known shapes would be inventing a citation."""
        assert qareport.blob({"source": "https://example.org/testing.md"}) == "https://example.org/testing.md"
        assert qareport.blob({}) == ""


# --- the hub's surface ----------------------------------------------------------------------------------

class TestTheHubSurface:
    """The export is a page, a file and a row per suite - and all three come from one call."""

    def test_the_export_page_shows_marks_as_anchors_a_person_can_click(self, tmp_path):
        from hub.render import export_page

        html = export_page(make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")}),
                           SUITE, checklists=REPO / "checklists")
        assert "1 of 40 checkboxes are proven" in html, html[:600]
        assert 'href="/checklist/cosmic-settings/17"' in html, "markdown links have to become real anchors"
        assert "☑" in html and "Plug in a second display" in html

    def test_the_markdown_file_and_the_page_agree_on_every_mark(self, tmp_path):
        """One rule, one rendering: a page that checks a box the file leaves empty is two reports, one wrong."""
        from hub.render import export_page, report_markdown

        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed"),
                                      "added.sound_output_volume": ("passed", "failed"),
                                      "added.sound_input_volume": ("passed", "failed"),
                                      "added.sound_volumes_independent": ("passed", "failed")})
        html = export_page(store, SUITE, checklists=REPO / "checklists")
        markdown = report_markdown(store, SUITE, checklists=REPO / "checklists")
        assert "1 regression" in html and "**REGRESSION**" in markdown
        # Counted as the rendered marks, not any matching glyph: a CSS comment that mentions a box would otherwise
        # agree with a wrong page.
        assert markdown.count("- [x]") == html.count("class=qamark>☑"), "page and file disagree about what is proven"
        assert markdown.count("- [ ]") == html.count("class=qamark>☐"), "same, for the lines still open"

    def test_the_markdown_starts_at_the_header_and_ends_with_the_document(self, tmp_path):
        """It is a file someone pastes: a header that names the pair, then the checklist, nothing else.

        "Nothing else" includes not burying our own lines in the contract: upstream's document ends where upstream
        wrote it, and the lines this project added follow it in a section that says whose they are.
        """
        from hub.render import report_markdown

        markdown = report_markdown(make_store(tmp_path, {}), SUITE, checklists=REPO / "checklists")
        assert markdown.startswith("# Regression checklist")
        assert "# Testing" in markdown
        upstream_part = markdown.split("## Additions this project makes", 1)[0]
        last = upstream_part.rstrip().splitlines()[-1]
        assert "Changing hostname works (check terminal prompt)." in last, last
        assert "/checklist/cosmic-settings/36" in last, "the last line of the contract is still linked"
        final = markdown.rstrip().splitlines()[-1]
        assert "Displays cannot be made to overlap" in final, final
        section = markdown.split("## Additions this project makes", 1)[1]
        assert "not upstream" in " ".join(section.splitlines()[:4]).lower(), \
            "the added section has to say, on its first lines, that these are not the vendor's boxes"

    def test_the_page_links_are_relative_and_the_file_links_are_absolute(self, tmp_path):
        """Same evidence, two audiences: the reader is on the hub, the pull request is not.

        A relative link on the hub works and stays honest if the hub is only reachable by hostname.  The same link
        pasted into a pull request resolves against github.com and becomes a dead end, so the file spells out the
        address the hub's settings name - and says so on its first lines when that address is unset.
        """
        from hub.render import export_page, report_markdown

        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        html = export_page(store, SUITE, checklists=REPO / "checklists")
        markdown = report_markdown(store, SUITE, checklists=REPO / "checklists")
        assert 'href="/checklist/cosmic-settings/17"' in html, "the page links within itself"
        assert f"{BASE}/checklist/{SUITE}/17" in markdown, "the file names the hub a reviewer cannot guess"
        assert "The markdown file" in html and "absolute links" in html, "and the page says which is which"

    def test_the_export_cites_the_readable_upstream_page_not_the_fetch_url(self, tmp_path):
        """A reviewer clicking a citation wants line numbers and history, not a wall of text from a raw endpoint.

        The manifest stores the raw URL because that is what a script can read; both renderings rewrite it to the
        blob page, and both leave the fetch URL out, so the claims checker can assert the absence.
        """
        from hub.render import export_page, report_markdown

        store = make_store(tmp_path, {})
        html = export_page(store, SUITE, checklists=REPO / "checklists")
        markdown = report_markdown(store, SUITE, checklists=REPO / "checklists")
        for rendered in (html, markdown):
            assert "github.com/pop-os/cosmic-settings/blob/master/TESTING.md" in rendered
            assert "raw.githubusercontent.com" not in rendered

    def test_a_marked_line_is_three_tiers_of_type_rather_than_one_long_sentence(self, tmp_path):
        """The claim at reading size, why it is or is not proven beneath it, the links smallest.

        Inline made a 36-line checklist one 760-word paragraph, which is how a report of a contract stops being
        scannable.  The grouping rows are upstream's own headings, one `<h3>` per section or subsection, so the
        structure a reviewer knows is still the structure they see.
        """
        from hub.render import export_page

        store = make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")})
        html = export_page(store, SUITE, checklists=REPO / "checklists")
        assert '<span class=qatext>Plug in a second display' in html, "the claim, at reading size"
        assert '<span class=qareason>both recorded passed</span>' in html, "the reason, under it"
        assert '<span class=qalinks>' in html, "and the links, smallest"
        _document, lines = checklist_doc.load(SUITE, REPO)
        headings = []
        for line in lines:
            if line.depth == 0:
                heading = f"{line.section} › {line.subsection}" if line.subsection else line.section
                if heading not in headings:
                    headings.append(heading)
        # One more group than upstream has: ours, headed and labelled as ours, after upstream's last section.
        expected_groups = len(headings) + (1 if checklist_doc.load_additions(SUITE, REPO)[1] else 0)
        assert html.count('<div class=qagroup><h3>') == expected_groups, \
            f"{html.count('<div class=qagroup><h3>')} groups rendered, the checklist has {expected_groups}"
        assert "<h3>Additions this project makes</h3>" in html, "the added lines get their own heading, not a splice"

    def test_a_suite_with_no_manifest_says_which_file_is_missing(self, tmp_path):
        """Not an empty checklist: a statement about the hub's own files, worded that way, in both renderings."""
        from hub.render import export_page, report_markdown

        store = Store(tmp_path / "store")
        html = export_page(store, "no-such-suite", checklists=tmp_path / "checklists")
        assert "could not be read" in html and "no-such-suite.json" in html, html[:400]
        assert report_markdown(store, "no-such-suite", checklists=tmp_path / "checklists") is None

    def test_the_index_lists_one_export_per_suite_with_both_builds_named(self, tmp_path):
        from hub.render import export_index

        html = export_index(make_store(tmp_path, {"displays.rearrange_by_dragging": ("passed", "passed")}),
                            checklists=REPO / "checklists")
        assert "/export/cosmic-settings" in html and "/export/system76-power" in html
        assert "93fdf5e" in html, "the cosmic-settings build the pair was measured on"
        assert "not measured" in html, "system76-power's pair has no runs here, and the row says so"
        assert "/export/cosmic-settings.md" in html, "and the file a person can paste into a pull request"

    def test_the_export_is_an_action_on_a_campaign_not_a_page_in_the_nav(self, tmp_path):
        """The redesign retires the export page: a campaign is the thing with an export (issue #1, section 8).

        This pin used to assert `/export` was in the nav, which was the page-shaped answer.  The question it is really
        guarding is still answered here, and answered harder: an export nobody can click is an export nobody reads, so
        what must exist is a link from the campaign to its own marked checklist, and a nav that no longer offers a
        suite-wide export page that would compete with it.
        """
        from hub import campaigns, render
        from hub.theme import NAV

        assert ("/export", "QA exports") not in NAV, \
            "a suite-wide export page in the nav states a headline the campaign page already states"
        store = Store(tmp_path / "store")
        camp = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                      suite="cosmic-settings")
        html = render.campaign_page(store, camp["id"], checklists=REPO / "checklists")
        assert f'href="/campaigns/{camp["id"]}/checklist.md"' in html, \
            "the campaign page has to offer its own export, in one click"


class TestThePerBundleExport:
    """One bundle's own QA export: the contract marked from that bundle alone, and every gap given a reason.

    The store-wide export answers "can this build go out?", and only the pair rule can answer that.  A person holding
    one bundle is asking a different question - *which lines did this run settle, and which did it leave unspoken* -
    and reusing the pair-rule file for that gets the wrong answer twice over: with one side measured nothing is
    checked, so the report reads like a wall of failures, and if a mark were loosened instead, one run would be making
    a release claim.  So the per-bundle file earns its marks from the bundle, and names the weaker rule above them.

    It exists because the hub had no answer at all for the second question: a run page showed its own verdicts, and
    the only checklist-shaped artifact was the pair export, which showed nothing settled for a run that had just
    settled three things on one build.
    """

    def run_export(self, tmp_path, verdicts, run_id, **kwargs):
        store = make_store(tmp_path, verdicts, **kwargs)
        return store, qareport.run_export(store, HOST, run_id, SUITE, committed_manifest(), base=BASE, root=REPO)

    def test_a_bundle_checks_what_it_recorded_and_the_file_names_the_weaker_rule(self, tmp_path):
        """The line this run passed is checked here and unchecked in the pair export, and both say why."""
        store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")}, RUN_B)
        marked = [row for row in text.splitlines() if row.startswith("- [x]")]
        assert len(marked) == 1 and "Plug in a second display" in marked[0], marked
        assert "this run recorded passed" in marked[0]
        assert "*this bundle's own verdicts, one build*" in marked[0], "the rule that earned the mark is named"
        assert ("not a release claim" in text
                and "pair rule on the export of the campaign this run belongs to" in text), text[:900]
        pair = export(store)
        assert "[x]" not in line(pair, "Plug in a second display"), \
            "the pair export must not check what one side measured, even though this bundle's file can"

    def test_every_line_this_bundle_left_unspoken_is_listed_with_its_reason(self, tmp_path):
        """Four absences, four sentences, none of them silent.

        This is the point of a per-run report: a run that selected three tests and passed one has still said nothing
        about 39 lines, and a reviewer has to be able to tell *not selected* from *no test covers it* from *skipped*.
        """
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed"),
                                                  "network.disconnect_is_witnessed": (None, "skipped"),
                                                  "added.sound_output_volume": (None, "failed")}, RUN_B)
        body = text.split("# Testing", 1)[1]
        boxes = [row for row in body.splitlines() if row.lstrip().startswith("- [")]
        assert len(boxes) == 40, len(boxes)
        unchecked = [row for row in boxes if not row.lstrip().startswith("- [x]")]
        assert all("  — " in row for row in unchecked), [row[:90] for row in unchecked if "  — " not in row][:3]
        joined = "\n".join(boxes)
        assert "this run skipped it" in joined, "a skip is a precondition not met - not a pass, not a gap"
        assert "this run recorded **failed**" in joined
        assert "nothing in this bundle recorded a verdict for this line" in joined
        assert "no test covers this line" in joined
        assert "Result: 1 of 40 lines settled by this bundle (36 upstream, 4 this project added)" in text, text[:900]

    def test_another_bundle_s_verdict_does_not_reach_this_bundle_s_marks(self, tmp_path):
        """Scoping is the claim: a pass filed by a different bundle cannot colour this file."""
        verdicts = {"displays.rearrange_by_dragging": ("passed", "failed")}
        _store, text = self.run_export(tmp_path, verdicts, RUN_B)
        row = next(row for row in text.splitlines() if "Plug in a second display" in row
                   and row.lstrip().startswith("- ["))
        assert row.startswith("- [ ]"), row[:120]
        assert "this run recorded **failed**" in row, row[:180]
        _store, baseline = self.run_export(tmp_path, verdicts, RUN_A)
        row = next(row for row in baseline.splitlines() if "Plug in a second display" in row
                   and row.lstrip().startswith("- ["))
        assert row.startswith("- [x]"), "the same line, the opposite answer, from the bundle that measured it"

    def test_a_build_this_run_never_proved_is_stated_at_the_top(self, tmp_path):
        """Marks stay, claims do not: an unverified run can report its own verdicts and must say what they attach to."""
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")},
                                       RUN_B, build_verdict="mismatch")
        assert "not proven" in text and "mismatch" in text, text[:900]
        assert "- [x]" in text, "the bundle's own pass is still a fact about the bundle"

    def test_the_per_bundle_file_keeps_upstream_s_words_and_ours_apart(self, tmp_path):
        """Same fidelity rule as the pair export: upstream's document, then our section, neither spliced."""
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")}, RUN_B)
        _document, upstream = checklist_doc.load(SUITE, REPO)
        _additions, ours = checklist_doc.load_additions(SUITE, REPO)
        upstream_part, added_part = text.split("# Testing", 1)[1].split("## Additions this project makes", 1)
        marks_out = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", upstream_part, flags=re.MULTILINE)
        assert [words for _mark, words in marks_out] == [item.text for item in upstream]
        added_marks = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", added_part, flags=re.MULTILINE)
        assert [words for _mark, words in added_marks] == [item.text for item in ours]

    def test_the_route_exists_because_the_ladder_promises_it(self):
        """A documented route that the handler does not serve is the defect this hub had with its search box."""
        from hub import serve
        from hub.render import LADDER

        source = Path(serve.__file__).read_text(encoding="utf-8")
        assert 'parts[3] == "checklist.md"' in source, "the ladder promises `/run/<box>/<id>/checklist.md`"
        assert any(href.endswith("/checklist.md") for href, _clause in LADDER), \
            "the ladder has to name it, or a reader cannot find it from anywhere"

    def test_a_bundle_that_names_no_suite_gives_a_reason_rather_than_an_empty_file(self, tmp_path):
        from hub.render import run_report_markdown

        store = Store(tmp_path / "store")
        store.save_run(HOST, "run-no-suite", {"host": HOST, "run_id": "run-no-suite", "suite": ""})
        assert run_report_markdown(store, HOST, "run-no-suite", checklists=REPO / "checklists") is None, \
            "no suite means no checklist to mark; the route turns `None` into the run page, which says which"

    def test_the_run_page_links_its_own_export_and_says_what_a_mark_there_means(self, tmp_path):
        from hub.render import run

        store = make_store(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")})
        html = run(store, HOST, RUN_B)
        assert f'href="/run/{HOST}/{RUN_B}/checklist.md"' in html, "the export is one click from the run"
        assert "this run" in html and "pair" in html, "the link cannot promise a release claim"
