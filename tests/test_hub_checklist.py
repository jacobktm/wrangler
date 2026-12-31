"""The checklist as data: what the hub may claim about coverage.

The hub's coverage page is the bridge between "a run passed 30 items" and "the upstream checklist is satisfied",
and that bridge is where an overclaim is easiest to make and hardest to notice.  These tests pin three things: the
machine view still agrees with the documents it was generated from, an item's status comes only from a recorded
verdict, and the three kinds of absence - no test, no verdict, deliberately manual - stay distinguishable.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from hub import checklist
from hub.render import checklist_page, coverage, index
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]
MANIFESTS = REPO / "checklists"


def test_the_manifests_still_match_the_documents_they_came_from():
    """The drift guard.

    `checklists/*.json` is generated from `docs/upstream/<suite>-TESTING.md` and then reviewed.  If somebody edits
    the vendored copy, or edits a manifest by hand, the dashboard and the QA export would report a checklist that
    does not exist upstream - which is worse than reporting nothing, because the export is pasted into a review.
    This compares the checkbox texts **verbatim and in order**, and the counts upstream is known to have.

    Measured on 2026-12-29, before this guard existed: 3 of 36 COSMIC checkboxes and 2 of 35 system76-power ones
    matched upstream's wording, invented headings like `Desktop - Panel (2) and Dock` had crept in, and upstream's
    two `- [ ] Laptop with switchable graphics:` parent lines were missing altogether.
    """
    from hub import checklist_doc

    for suite, expected in (("cosmic-settings", 36), ("system76-power", 37)):
        manifest = checklist.load_manifest(MANIFESTS, suite)
        assert not manifest.get("_unreadable"), manifest
        document, lines = checklist_doc.load(suite, REPO)
        assert len(lines) == expected, f"{suite}: upstream has {len(lines)} checkbox lines, expected {expected}"
        # Upstream's lines and ours are compared against their own documents: the guard catches a hand-edited
        # manifest either way, and it catches an added line pretending to be upstream's (or the reverse).
        theirs = [item for item in manifest["items"] if item.get("upstream", True)]
        ours = [item for item in manifest["items"] if not item.get("upstream", True)]
        assert [item["checkbox"] for item in theirs] == [line.text for line in lines], suite
        additions_document, addition_lines = checklist_doc.load_additions(suite, REPO)
        assert [item["checkbox"] for item in ours] == [line.text for line in addition_lines], \
            f"{suite}: the manifest's added lines are not the ones in docs/additions/{suite}.md"
        assert manifest["document_sha256"] == checklist_doc.digest(document), \
            f"{suite}: the manifest was generated from a different revision of the document than the copy in the tree"
        assert manifest.get("additions_sha256", "") == (
            checklist_doc.digest(additions_document) if additions_document else ""), \
            f"{suite}: the additions digest does not name the additions document in the tree"


def test_every_manifest_declares_a_mode_the_hub_knows():
    for suite in ("cosmic-settings", "system76-power"):
        manifest = checklist.load_manifest(MANIFESTS, suite)
        assert not manifest.get("_unreadable"), manifest
        for item in manifest["items"]:
            assert item["mode"] in checklist.MODES, item
            assert item["checkbox"], "an item with no text is not a checklist row"


def test_a_mode_decision_carries_its_reason():
    """A manual item without a reason is a checkbox nobody can re-litigate.

    The decision that the touchpad items are manual is worth keeping *with* its argument: the next person (or the
    next model) is going to ask why the harness does not just send a scroll event, and the answer is a measurement
    about libinput's touch pipeline, not a preference.
    """
    manifest = checklist.load_manifest(MANIFESTS, "cosmic-settings")
    manual = [item for item in manifest["items"] if item["mode"] == "manual"]
    assert manual, "the touchpad items are manual by decision"
    for item in manual:
        assert item.get("decision") and item.get("decided"), item
        assert "libinput" in item["decision"] or "touch" in item["decision"], item["decision"]


def test_the_touchpad_checkboxes_carry_no_automated_half():
    """2026-12-30, on instruction: "these are supposed to be manual so unit tests shouldn't exist for them at all".

    `tests/cosmic-settings/test_touchpad_settings.py` existed as a "settings half" of items 27/28 - one radio
    writes `click_method: Some(ButtonAreas)` into `com.system76.CosmicComp/v1/input_touchpad`, a switch moves
    `tap_config` - and it declared those ids in a `CHECKLIST` block naming the two upstream lines, which is
    exactly what lets the QA export tick a checkbox.  None of those assertions is the checkbox's claim: the claim
    is what the touchpad does when a finger does the clicking, and the harness has measured that it cannot produce
    a finger (dotool injects keyboard and virtual-mouse events; libinput's touch pipeline never sees them).  A test
    wired to a manual checkbox turns an unmeasured claim into a green row, which is the failure this whole harness
    exists to refuse.  The module is deleted and the join is cut.

    Re-derived from the tree, not read out of the manifest: `checklist_join.join()` scans the real test modules for
    `CHECKLIST` declarations, so a module that joins one of these lines again fails here and a person has to
    decide - the pin is the decision, kept where it can be argued with.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("checklist_join", REPO / "scripts" / "checklist_join.py")
    joiner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(joiner)

    derived = joiner.join("cosmic-settings")
    by_number = {int(item["n"]): item for item in derived["items"]}
    for number, key in ((27, "touchpad.click_behaviour"), (28, "touchpad.two_finger_scroll")):
        item = by_number[number]
        assert item["mode"] == "manual", item
        assert item["items"] == [], f"item {number} carries automated ids: {item['items']}"
        assert item["test"] == "" and not item["join_by"], f"item {number} is joined to a test: {item['join_by']}"
        assert item["manual_ids"] == [key], "the human half keeps its join key, or a recorded verdict reaches nothing"
        assert any(int(gap["n"]) == number for gap in derived["join_gaps"]["lines_without_coverage"]), \
            f"item {number} should be reported as a line with no coverage, not left looking settled"

    shipped = checklist.load_manifest(MANIFESTS, "cosmic-settings")
    for number in (27, 28):
        item = next(entry for entry in shipped["items"] if int(entry["n"]) == number)
        assert item["items"] == [], "the manifest on disk agrees with the tree, ids and all"
    joined = [str(path) for entry in shipped["items"]
              for path in ([entry.get("test")] + list(entry.get("tests") or []) + list((entry.get("join_by") or {}).values()))]
    assert not any("test_touchpad_settings.py" in path for path in joined), \
        "no join field points at the deleted module (its name survives only in the decision's history)"
    assert not (REPO / "tests" / "cosmic-settings" / "test_touchpad_settings.py").exists()


def test_an_item_with_no_test_is_reported_as_no_test_not_as_a_gap_in_the_run():
    rows = checklist.rows({"items": [{"n": 1, "checkbox": "a checkbox", "mode": "not-automated",
                                      "items": [], "test": ""}]}, index={})
    assert rows[0]["verdict"] is None
    assert rows[0]["verdicts"] == 0
    html = _coverage_html({"not-automated": rows})
    assert "no test covers this item" in html
    assert "no verdict recorded" in html


def test_a_verdict_comes_from_the_store_and_nothing_else():
    manifest = {"items": [{"n": 7, "checkbox": "panel auto-hide", "mode": "automated",
                           "items": ["desktop.panel_autohide_immediate"], "test": "tests/x.py"}]}
    index_with = {"desktop.panel_autohide_immediate":
                  [{"run_id": "r1", "host": "10.17.90.120", "started": "2026-12-28T21:15:06Z",
                    "verdict": "passed", "paths": ["items/desktop.panel_autohide_immediate/after.png"]}]}
    row = checklist.rows(manifest, index_with)[0]
    assert row["verdict"] == "passed" and row["run_id"] == "r1"
    assert checklist.rows(manifest, {})[0]["verdict"] is None, \
        "the same checklist item with no collected bundle has no verdict, and the page must say so"


def test_a_manual_item_shows_the_person_s_entry_beside_it():
    manifest = {"items": [{"n": 27, "checkbox": "click behaviour as expected", "mode": "manual",
                           "items": ["input.touchpad_click_settings_write"], "test": ""}]}
    manuals = [{"id": "m1", "operator": "jacob", "started": "2026-12-28T20:00:00Z", "state": "open",
                "items": [{"item": "input.touchpad_click_settings_write", "verdict": "passed",
                           "note": "two-finger scroll worked"}]}]
    row = checklist.rows(manifest, {}, manuals)[0]
    assert row["manual"][0]["entry"] == "m1"
    html = _coverage_html({"manual": [row]})
    assert "/manual/m1" in html and "manual by decision" in html


def test_the_counts_add_up_and_name_what_they_counted():
    manifest = {"items": [
        {"n": 1, "checkbox": "a", "mode": "automated", "items": ["x.one"], "test": "t"},
        {"n": 2, "checkbox": "b", "mode": "manual", "items": ["x.two"], "test": ""},
        {"n": 3, "checkbox": "c", "mode": "not-automated", "items": [], "test": ""}]}
    rows = checklist.rows(manifest, {"x.one": [{"run_id": "r", "host": "h", "started": "s", "verdict": "failed",
                                                "paths": []}]})
    tally = checklist.counts(rows)
    assert tally["checklist items"] == 3
    assert tally["automated"] == 1 and tally["manual"] == 1 and tally["not-automated"] == 1
    assert tally["failed"] == 1 and tally["with a verdict"] == 1


def test_our_added_lines_are_labelled_as_ours_everywhere_the_hub_shows_a_line():
    """A line we wrote must never read as a line Pop!_OS wrote, in the data or on the page.

    The additions join the checklist by the same rules as upstream's lines, which is what makes them useful and
    also what makes them easy to mistake for the contract: same manifest, same pages, same marks.  So the marker
    travels with the line - `upstream: false` from the manifest through `rows()` into the table, and the counts
    keep the two totals apart.
    """
    manifest = checklist.load_manifest(MANIFESTS, "cosmic-settings")
    rows = checklist.rows(manifest, {})
    ours = [row for row in rows if not row["upstream"]]
    assert len(ours) == 4 and all(row["item_ids"] for row in ours), \
        "the added lines reach the row view marked, and each still carries its test's id"
    tally = checklist.counts(rows)
    assert tally["checklist items"] == 40 and tally["upstream lines"] == 36 \
        and tally["added by this project"] == 4, tally

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "store")
        index_html = checklist_page(store, checklists=MANIFESTS)
        detail_html = checklist_page(store, checklists=MANIFESTS, suite="cosmic-settings")
    assert index_html.count("4 line(s) this project added") == 1, \
        "the list of checklists cites the additions and their digest beside the contract's"
    assert detail_html.count("our line, not upstream") == 4, detail_html.count("our line, not upstream")
    assert "40 checkbox(es) (36 upstream, 4 this project added)" in detail_html, \
        "the detail page splits its own count instead of letting 40 read as the vendor's"


def test_a_manifest_whose_join_cannot_be_accounted_for_says_so_on_the_coverage_page(tmp_path):
    """The join is only as honest as a check that reads both sides, and the page has to say when it cannot.

    A join that has drifted is wrong in a direction the page cannot see by itself: a wired checkbox sitting in the
    "no test covers this" column, or an id that no test file contains being counted as coverage.  The generator
    refuses to write such a manifest, so the page's job is to refuse to present the numbers as settled when one
    arrives anyway - hand-written, or from an older checkout.
    """
    (tmp_path / "suite.json").write_text(json.dumps({
        "suite": "suite", "source": "https://github.com/pop-os/suite/blob/master/TESTING.md",
        "join_gaps": {"unexplained": [{"n": 27, "checkbox": "all scrolling settings work as expected",
                                        "mode": "not-automated"}],
                      "ids_not_attributed": ["input.touchpad_click_settings_write"],
                      "tests_joining_nothing": ["tests/cosmic-settings/test_widget_settings.py"],
                      "lines_without_coverage": [], "observed_only": [], "lines_without_decision": []},
        "items": [{"n": 1, "checkbox": "a", "mode": "automated", "items": ["x.one"], "test": "tests/t.py"},
                  {"n": 2, "checkbox": "b", "mode": "manual", "items": ["x.two"], "test": "tests/t.py"}]}),
        encoding="utf-8")
    html = coverage(Store(tmp_path / "store"), checklists=tmp_path)
    assert "coverage join is not accountable" in html, "the page has to name the join it cannot vouch for"
    assert "input.touchpad_click_settings_write" in html, "and name the specific id, so it is fixable"
    assert "test_widget_settings.py" in html, "and the test whose verdicts reach no checkbox"


def test_an_honest_gap_is_work_to_do_rather_than_a_broken_join(tmp_path):
    """A manifest where every uncovered line is explained must not be dressed up as a fault.

    15 of cosmic-settings' 36 checkboxes have no test yet, each with a reason.  Crying "broken join" about those
    would teach a reader to ignore the banner that matters - and hiding them would understate the work.
    """
    (tmp_path / "suite.json").write_text(json.dumps({
        "suite": "suite", "source": "https://github.com/pop-os/suite/blob/master/TESTING.md",
        "join_gaps": {"unexplained": [], "ids_not_attributed": [], "tests_joining_nothing": [],
                      "observed_only": ["bluetooth.affordances"], "lines_without_decision": [],
                      "lines_without_coverage": [{"n": 3, "checkbox": "paired device can be reconnected",
                                                  "section": "Bluetooth", "observed": ["bluetooth.affordances"]}]},
        "items": [{"n": 1, "checkbox": "a", "mode": "automated", "items": ["x.one"], "test": "tests/t.py"},
                  {"n": 2, "checkbox": "b", "mode": "not-automated", "items": [], "test": "",
                   "needs": "a second box to cut its own network from"}]}), encoding="utf-8")
    html = coverage(Store(tmp_path / "store"), checklists=tmp_path)
    assert "coverage join is not accountable" not in html, "nothing here is unaccounted for"
    assert "Not on the harness yet" in html, "and the honest gap is still stated, as coverage to write"


def test_an_unreadable_manifest_is_reported_rather_than_emptied(tmp_path):
    (tmp_path / "broken.json").write_text("{ not json", encoding="utf-8")
    manifest = checklist.load_manifest(tmp_path, "broken")
    assert manifest.get("_unreadable")
    store = Store(tmp_path / "store")
    html = coverage(store, checklists=tmp_path)
    assert "could not be read" in html
    assert "0 checklist items" not in html, "an unreadable manifest is not zero items"


def test_a_generated_manifest_is_up_to_date_with_its_documents():
    """The generator, run in check mode: the committed manifests match the upstream documents right now.

    Run as a subprocess rather than by importing the script, so this pins the same command a person would run -
    `python3 scripts/checklist_join.py --check` - and a green test means that command would be green.
    """
    import subprocess
    import sys

    done = subprocess.run([sys.executable, str(REPO / "scripts" / "checklist_join.py"), "--check"],
                          capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_person_s_manual_entry_reaches_the_row_it_belongs_to():
    """The store keeps a manual entry as names plus `verdicts`/`notes` maps; the coverage page must still find it.

    Two shapes for the same fact is exactly how a human verdict gets silently dropped from a coverage page.
    """
    entry = {"id": "m2", "operator": "jacob", "started": "2026-12-28T20:00:00Z", "state": "open",
             "items": ["input.touchpad_scroll_settings_write"],
             "verdicts": {"input.touchpad_scroll_settings_write": "passed"},
             "notes": {"input.touchpad_scroll_settings_write": "two-finger scroll, as expected"}}
    manifest = {"items": [{"n": 28, "checkbox": "scrolling as expected", "mode": "manual",
                          "items": ["input.touchpad_scroll_settings_write"], "test": ""}]}
    row = checklist.rows(manifest, {}, [entry])[0]
    assert row["manual"][0]["verdict"] == "passed"
    assert "as expected" in row["manual"][0]["note"]


def test_a_missing_manifest_is_reported_as_a_missing_file(tmp_path):
    manifest = checklist.load_manifest(tmp_path, "no-such-suite")
    assert manifest.get("_unreadable") and "does not exist" in manifest["_unreadable"], \
        "a coverage page that renders 'no checklist' because a file is misnamed is a claim about our files"


def test_the_dashboard_sums_up_each_suite_and_says_when_there_are_no_manifests(tmp_path):
    """The dashboard keeps the counts and the link; `/checklist/<suite>` keeps the rundown.  Both halves pinned.

    Asked on 2026-12-29 because the front page had grown a copy of the checklist page: twelve friendly sentences
    per suite is a page nobody scans.  Asked again on 2026-12-30, and the block went: "the checklist block just
    doesn't belong on the dashboard, we have a checklist link in the navigation menu at the top".  What survives is
    what a dashboard can say without growing - counts - and the way to the page that has the lines.
    """
    store = Store(tmp_path / "store")
    html = index(store, checklists=MANIFESTS)
    assert "<h2>The checklist</h2>" not in html, "the block is gone rather than capped at a smaller size"
    assert "checkboxes" in html and "with a verdict" in html, "the counts a reader uses to choose where to click"
    assert "suite(s)" in html, "a count says how many checklists it came from, so two and twenty differ in words"
    assert 'href=/checklist' in html, "and the page says where the checklist is, since it is not here"
    assert "how it checks it" not in html, "the per-checkbox rundown belongs on /checklist/<suite>"
    listing = checklist_page(store, checklists=MANIFESTS)
    for suite in ("cosmic-settings", "system76-power"):
        assert suite in listing, f"{suite} is named on the page that lists checklists, not on the dashboard"
    empty = index(store, checklists=tmp_path / "nothing-here")
    assert "No checklist manifests in this hub" in empty, "the banner apostrophe is an HTML entity, so the " \
        "needle stops before it rather than pretending to know how a theme escapes text"


def test_the_files_that_are_not_suites_are_not_rendered_as_suites(tmp_path):
    """`decisions.json` and `beyond-checklist.json` are registries, and a missing `items` list is not a fault.

    The hub used to list `beyond-checklist.json` as a suite and print "this suite's manifest could not be read"
    about a file that was never a manifest - a false alarm about the hub's own files on a page meant to report
    facts about the lab.  `scripts/check_checklist_friendly.py` skips the same names, so this pins the two lists
    against each other: a skip-list nobody checks is how one page starts lying while the other stays quiet.
    """
    from hub import render

    store = Store(tmp_path / "store")
    assert "beyond-checklist" not in render.checklist_suites(REPO / "checklists")
    assert "beyond-checklist" not in index(store, checklists=REPO / "checklists")
    assert "manifest unreadable" not in index(store, checklists=REPO / "checklists"), \
        "no registry file may be reported as an unreadable manifest"
    gate = (REPO / "scripts" / "check_checklist_friendly.py").read_text(encoding="utf-8")
    for name in render.NON_SUITES:
        assert f'"{name}"' in gate, f"the friendly gate and the hub disagree about whether {name!r} is a suite"


def test_a_run_names_the_checklist_revision_it_was_measured_against():
    from hub.worker import _checklist_record

    record = _checklist_record(REPO)
    assert record["digest"], "the hub tree has manifests, so a run must be able to name them"
    # 36 upstream lines plus the four this project added, counted apart: the run's claim is against a named
    # contract *and* a named set of our own additions.
    cosmic = record["suites"]["cosmic-settings"]
    assert cosmic["items"] == 40 and cosmic["added"] == 4, cosmic
    assert record["suites"]["system76-power"] == {"items": 37}, "a suite with no additions carries no `added` key"
    missing = _checklist_record(REPO / "no-such-directory")
    assert missing["suites"] == {} and "no checklists directory" in missing["note"], \
        "a missing tree is recorded as missing, never as zero items"


def test_a_checklist_digest_changes_when_a_checklist_changes(tmp_path):
    (tmp_path / "suite.json").write_text(json.dumps({"items": [{"n": 1, "checkbox": "one"}]}), encoding="utf-8")
    first = checklist.digest(tmp_path)
    (tmp_path / "suite.json").write_text(json.dumps({"items": [{"n": 1, "checkbox": "one"},
                                                              {"n": 2, "checkbox": "two"}]}), encoding="utf-8")
    assert first and first != checklist.digest(tmp_path)


def _coverage_html(by_mode: dict[str, list[dict]]) -> str:
    """Render one fake suite through the real page, so the pins are about the HTML a reviewer sees."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        items = [{"n": row["n"], "checkbox": row["checkbox"], "mode": row["mode"], "items": row["item_ids"],
                  "test": row["test"], "decision": row.get("decision", ""), "needs": row.get("needs", "")}
                 for rows in by_mode.values() for row in rows]
        (directory / "suite.json").write_text(json.dumps({"suite": "suite", "source": "example/TESTING.md",
                                                          "parsed_from": "docs/test.md", "items": items}),
                                              encoding="utf-8")
        store = Store(Path(tmp) / "store")
        for rows in by_mode.values():
            for row in rows:
                if row.get("run_id"):
                    store.save_run(row["host"], row["run_id"], {"host": row["host"], "run_id": row["run_id"],
                                                                "started": row["started"]})
        for entry_id in ("m1",):
            store.create_manual({"id": entry_id, "box": "h", "operator": "jacob", "state": "open",
                                 "items": [{"item": "input.touchpad_click_settings_write", "verdict": "passed",
                                            "note": "two-finger scroll worked"}]})
        return coverage(store, checklists=directory)
