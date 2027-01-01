"""What the hub's pages are allowed to say.

The hub's whole value is a reviewer following verdict -> witness -> frame without touching a box, and the same
value is its whole risk: a page renders confidently whether or not the evidence exists.  These tests pin the pages
to the store - a missing bundle said in words, a non-pass coloured as a non-pass, every item row linked into its
evidence, counts labelled with what they counted, and no HTML of mine ever mistaken for content.

They also pin the two things a store of verdicts has to make easy, because a hub that makes them hard is a hub
nobody consults: the whole history reachable from one click and filterable, and an item's past verdicts listed
with the files behind each one.

Section 8 of issue #1 moved which page says what, and these pins moved with it rather than loosening.  The front door
is `/campaigns`: it carries campaign rows, and a campaign with a measured pair shows that comparison - which is where
the harness's item ids reappear, as the citation under a verdict rather than as a list a reader has to learn.  The
store's other axis, "what has this item ever done", used to be `/items` and `/item`; it is answered now by a run's own
page (its items, with their evidence) and by the checklist item page (every verdict recorded for the ids that checkbox
is settled by, with its run and box).  A claim left with no page to make it is deleted here with a line naming what
retired it, and reported - not softened until it passes.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from hub import render
from hub.render import (box, boxes, campaigns_home, campaign_page, checklist_item, checklist_page, config_page,
                        directory_listing, history, manual_entry, run)
from hub.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


def add_run(store: Store, host: str, run_id: str, *, manifest: dict | None, **meta) -> None:
    store.save_run(host, run_id, {"host": host, "run_id": run_id, "started": "2026-12-28T21:04:45+0000",
                                  "suite": "cosmic-settings", "selection": '-k "audio or sound"', **meta})
    if manifest:
        directory = store.run_dir(host, run_id) / "bundle"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        # Evidence the harness files per item, so a link has something real behind it.
        for test in manifest.get("tests") or []:
            item_dir = directory / "items" / str(test.get("id"))
            item_dir.mkdir(parents=True, exist_ok=True)
            for entry in test.get("evidence") or []:
                path = item_dir / str(entry["path"]).rsplit("/", 1)[-1]
                path.write_bytes(b"not a real frame")


MANIFEST = {
    "run_id": "r1", "created": "2026-12-28T21:15:06Z", "status": "unknown",
    "summary": {"passed": 1, "failed": 0, "skipped": 1, "unknown": 0, "not_run": 30, "deselected": 365},
    "tests": [{"id": "sound.volume", "status": "passed", "summary": "writes the sink",
               "tests": ["tests/cosmic-settings/test_sound_volume.py::one"],
               "evidence": [{"path": "items/sound.volume/after.png", "kind": "screenshot", "phase": "after"},
                            {"path": "items/sound.volume/streams.txt", "kind": "text", "phase": "witness"}]},
               {"id": "displays.rearrange", "status": "skipped", "summary": "area not bounded", "evidence": []}],
}

FAILING = {
    "run_id": "r2", "created": "2026-12-27T09:00:00Z", "status": "failed",
    "summary": {"passed": 0, "failed": 1},
    "tests": [{"id": "sound.volume", "status": "failed", "summary": "no stream appeared", "evidence": []}],
}
#: The same item, failing in a run dated **after** `MANIFEST`.  Newest-verdict rules cannot be pinned with a
#: failure that is older than the pass it is supposed to be superseded by, which is the mistake this fixture
#: replaces.
FAILED_LATER = {
    "run_id": "r3", "created": "2026-12-29T09:00:00Z", "status": "failed",
    "summary": {"passed": 1, "failed": 1, "deselected": 3},
    "tests": [{"id": "sound.volume", "status": "failed", "summary": "no stream appeared",
               "evidence": [{"path": "items/sound.volume/streams.txt", "kind": "text", "phase": "witness"}]},
              {"id": "sound.balance", "status": "passed", "summary": "two channels moved", "evidence": []}],
}

VERSIONS = {"cosmic-settings": {"installed": "1.12.0~1795559883~24.04~33991c1",
                                "candidate": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"}}


def declared_checklist(tmp_path) -> pathlib.Path:
    """A `checklists/` tree whose checkboxes are settled by the ids the fixture bundles report.

    `checklist.rows` joins a stored verdict to a manifest line only through that line's declared ids, so a pin about
    "what the store can say about a checkbox" needs the declaration as well as the bundle.  Item 4 declares an id no
    bundle reports, which is the state whose sentence is easiest to lose.
    """
    directory = pathlib.Path(tmp_path) / "checklists"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "cosmic-settings.json").write_text(json.dumps({
        "suite": "cosmic-settings", "items": [
            {"n": 1, "section": "Sound", "checkbox": "volume works and is remembered",
             "friendly": "Setting the volume, and it still being set afterwards.",
             "mode": "automated", "items": ["sound.volume"], "test": "tests/cosmic-settings/test_sound_volume.py"},
            {"n": 2, "section": "Sound", "checkbox": "balance works",
             "friendly": "Balance moving left and right.",
             "mode": "automated", "items": ["sound.balance"], "test": "tests/cosmic-settings/test_sound_balance.py"},
            {"n": 3, "section": "Displays", "checkbox": "rearranging displays works",
             "friendly": "Dragging a display to a new position and the pointer following it.",
             "mode": "automated", "items": ["displays.rearrange"],
             "test": "tests/cosmic-settings/test_displays_rearrange.py"},
            {"n": 4, "section": "Sound", "checkbox": "a line nobody has measured",
             "friendly": "A checkbox whose test has never reported to this hub.",
             "mode": "automated", "items": ["never.recorded"], "test": "tests/cosmic-settings/test_never.py"}]},
        indent=2), encoding="utf-8")
    return directory


def campaign_pair(store: Store, checklists: pathlib.Path) -> str:
    """A campaign with a measured pair: a failed candidate and a passing baseline, each with a bundle.

    The id comes from `hub.campaigns.campaign_id`, so the fixture cannot drift away from how a campaign is really
    named.  Both joins are asserted: a fixture that quietly produced a campaign with no sides would leave every pin
    that reads the comparison looking at an empty state, and passing.
    """
    from hub import campaigns as records

    ident = records.campaign_id("pop-os/cosmic-settings", "pr-2378")
    records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378", suite="cosmic-settings",
                         created="2026-12-28T20:00:00+0000")
    for host, run_id, side, status in (("10.17.90.120", "r-candidate", "candidate", "failed"),
                                       ("10.17.91.235", "r-baseline", "baseline", "passed")):
        store.save_run(host, run_id, {
            "host": host, "run_id": run_id, "suite": "cosmic-settings", "campaign": ident,
            "started": "2026-12-28T21:04:45+0000", "finished": "2026-12-28T21:35:00+0000", "run_status": status,
            "checklist": {"digest": "abc123def4"},
            "build": {"side": side, "verdict": "matched", "subject": "cosmic-settings",
                      "expected": {"version": "1.12.0~1798469446~26.04~081599f"},
                      "found": {"cosmic-settings": {"installed": "1.12.0~1798469446~26.04~081599f",
                                                     "commit": "081599f"}}}})
        bundle = store.run_dir(host, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps({
            "run_id": run_id, "created": "2026-12-28T21:35:00Z", "status": status,
            "summary": {"passed": 1, "failed": 1 if side == "candidate" else 0},
            "tests": [{"id": "sound.volume", "status": status, "summary": "the sink moved",
                       "evidence": [{"path": f"items/sound.volume/{side}.png", "kind": "screenshot"}]}]}),
            encoding="utf-8")
        joined = records.add_candidate(store, ident, host=host, run_id=run_id) if side == "candidate" \
            else records.choose_baseline(store, ident, host=host, run_id=run_id, current_digest="abc123def4")
        assert joined.get("ok"), f"the {side} run did not join the campaign: {joined.get('reason')}"
    return ident


class TestTheRunPageTellsTheTruth:
    def test_a_missing_bundle_is_announced_not_blank(self, store):
        add_run(store, "10.17.90.120", "r0", manifest=None, run_status="unknown")
        html = run(store, "10.17.90.120", "r0")
        assert "No manifest in this bundle" in html
        assert "not a result about the software under test" in html
        assert "0 item(s) in this bundle" not in html, "no bundle is not the same claim as an empty bundle"

    def test_the_counts_say_what_was_counted_and_what_the_run_was_asked(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="unknown", versions=VERSIONS)
        html = run(store, "10.17.90.120", "r1")
        assert "items passed" in html and "deselected" in html
        assert "2 item(s) in this bundle" in html, "the count is the manifest's own, not the store's"
        assert "-k &quot;audio or sound&quot;" in html, "a partial selection must be visible on the run page"

    def test_not_run_is_never_rendered_in_the_colour_of_a_pass(self, store):
        manifest = json.loads(json.dumps(MANIFEST))
        manifest["tests"].append({"id": "power.profiles", "status": "not_run", "summary": "cut short"})
        add_run(store, "10.17.90.120", "r1", manifest=manifest)
        html = run(store, "10.17.90.120", "r1")
        row = html.split('<code>power.profiles</code>')[1]
        assert "b-not_run" in row[:400] and "b-passed" not in row[:400]

    def test_each_item_row_links_to_its_files_and_to_its_folder(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = run(store, "10.17.90.120", "r1")
        assert "/bundle/10.17.90.120/r1/items/sound.volume/after.png" in html
        assert "/bundle/10.17.90.120/r1/items/sound.volume/streams.txt" in html
        assert "/bundle/10.17.90.120/r1/items/sound.volume/" in html
        assert "no files recorded" in html, "the item with no evidence says so instead of showing a blank cell"

    def test_an_item_that_failed_earlier_shows_the_run_that_recorded_it(self, store):
        """The non-pass is a claim about one run, and the box page links straight to that run.

        This pin used to follow an item link from the run page to a cross-run item history page.  Section 8 retired
        that page: an item's evidence lives under the run that recorded it, one click away.  What still has to be
        true - and what this now checks on the page about the box - is that seeing a failed item immediately names
        and links the run whose bundle holds the evidence, rather than leaving the reader to go find it.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = box(store, "10.17.91.235")
        row = html.split('<code>sound.volume</code>')[1]
        assert "/run/10.17.91.235/r2" in html.split('<code>sound.volume</code>')[0][-120:], \
            "the failed item links to the run that recorded it"
        assert "/bundle/10.17.91.235/r2/items/sound.volume/" in row[:600], \
            "and the evidence folder is on the same row: one click from verdict to evidence"

    def test_the_path_the_evidence_crossed_is_recorded_next_to_the_durations(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST,
                link={"wanted": "10.17.90.225", "used": "kernel route",
                      "note": "source 10.17.90.225 is not usable right now; this job fell back"})
        html = run(store, "10.17.90.120", "r1")
        assert "kernel route" in html and "asked for" in html
        assert "fell back" in html, "a fallback that the timings depend on must be on the page, not in a log"

    def test_the_hub_s_own_steps_are_labelled_as_the_hub_s(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST,
                steps=[{"step": "deploy", "rc": 1, "tail": "rsync: connection unexpected"}])
        html = run(store, "10.17.90.120", "r1")
        assert "The hub&#39;s own steps" in html or "hub's own steps" in html
        assert "never a statement about the software under test" in html

    def test_per_box_settings_are_named_on_the_run_that_used_them(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST,
                dut_config={"sha256": "ab12cd34ef56ab12", "provider": "strata", "address": "10.17.89.90",
                            "port": 8002, "model": "qwen3.6-35b", "note": "pushed"},
                profile={"profile": "10.17.90.120", "host_overrides": ["llm.strata.model"]})
        html = run(store, "10.17.90.120", "r1")
        assert "ab12cd34ef56ab12" in html and "llm.strata.model" in html  # hygiene: allow - a made-up build id
        assert "universal defaults" in html

    def test_a_run_whose_record_cannot_be_read_so_says_so(self, store):
        directory = store.run_dir("10.17.90.120", "r9")
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "meta.json").write_text("{ truncated", encoding="utf-8")
        html = run(store, "10.17.90.120", "r9")
        assert "could not be read" in html


class TestTheStoreIsBrowseable:
    """A data store has to answer "what happened lately" and "has this ever failed" without a query language.

    These rows used to be pinned on the dashboard.  Section 8 retired that page - the campaigns home answers
    "what needs looking at" and the history page answers "what ran" - and the rows themselves are the same
    `_run_rows` cells either way, so they are pinned on history, where they now live.
    """

    def test_a_run_row_names_the_selection_that_produced_it(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST,
                selection='-k "sound_applications or time_format or touchpad"')
        html = history(store)
        assert "sound_applications or time_format or touchpad" in html, \
            "two runs of one suite that differ only in -k tested different things; the suite alone hides that"
        assert "cosmic-settings" in html

    def test_a_run_row_is_a_brief_summary_of_a_run(self, store):
        """Asked on 2026-12-29: a row shows start time, duration and counts, and clicks into the detail.

        The summary has to carry the three things a reader scans for - when it ran, how long the record says it
        took, and what it counted.  What used to be pinned *against* the dashboard - that the hub's own link and
        the selection expression do not crowd a summary row - is pinned here against the campaigns home, which is
        the page that must stay about campaigns rather than runs.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed",
                started="2026-12-29T17:54:33+0000", finished="2026-12-29T18:05:43+0000",
                selection='-k "zz-selection-belongs-to-the-runs-page"',
                link={"used": "10.17.90.225", "device": "zz-interface-not-on-the-front-door"})
        html = history(store)
        assert "2026-12-29T17:54:33+0000" in html, "start time"
        assert "11 min" in html and "deploy → collect" in html, \
            "the duration, labelled with the window the record actually measures"
        assert "checklist items recorded" in html and "harness counts" in html, \
            "two count columns, because a run has two honest counts and neither replaces the other"
        assert "zz-interface-not-on-the-front-door" not in campaigns_home(store), \
            "the front door stays about campaigns: a run's wire detail belongs on the run's pages"

    def test_the_job_window_is_never_invented_from_the_bundles_write_time(self, store):
        """Measured on the deployed store: a manifest records `created` and nothing else.

        No `started`, no `finished`, no duration.  So the hub states its own job window from meta, and when a run
        has no end stamp it says there is no duration - not a number derived from when the bundle happened to be
        written, which would be a made-up measurement.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed",
                started="2026-12-29T17:54:33+0000")
        html = history(store)
        assert "no end recorded, so no duration" in html

    def test_a_run_row_links_to_its_evidence_and_never_to_a_bundle_that_never_arrived(self, store):
        """The build label is the row's link; the bundle link stays guarded on the run page.

        Asked on 2026-12-30: "summary bundle isn't necessary at all if the version is a hyperlink".  So the row
        links once, from the version the box reported to the run page - and the rule that made the old proof
        column honest still runs where the bundle link lives: no bundle, no bundle link.
        """
        add_run(store, "10.17.90.120", "r1", manifest=None, run_status="unknown")
        html = history(store)
        assert "/run/10.17.90.120/r1" in html, "the row is still one click from whatever record exists"
        assert "no bundle collected, so no item was counted" in html
        assert "/bundle/10.17.90.120/r1/" not in html, \
            "a link to a bundle the hub never collected is a click that leads nowhere and implies evidence"
        add_run(store, "10.17.90.120", "r2", manifest=MANIFEST)
        assert "/bundle/10.17.90.120/r2/" not in history(store), \
            "and not when the bundle IS here either: the row's link is the build, and the bundle lives " \
            "one page deeper - two links to the same place in one row is the clutter that was asked about"

    def test_a_run_row_carries_the_counts_that_run_recorded(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed")
        html = history(store)
        assert "passed" in html and "failed" in html
        assert "365 outside this selection" in html, \
            "deselected is a fact about the selection, never a result, and it must not read as a failure"
        assert "30 collected but not run" in html

    def test_a_manifest_whose_item_never_got_a_verdict_shows_both_numbers(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed")
        html = history(store)
        assert "2 checklist items in the manifest, 1 without a pass or a fail" in html, \
            "a test-level summary of 1 passed does not describe a manifest holding an unresolved item entry"

    def test_a_run_whose_bundle_never_arrived_counts_nothing_and_says_so(self, store):
        add_run(store, "10.17.90.120", "r0", manifest=None, run_status="unknown")
        html = history(store)
        assert "no bundle collected, so no item was counted" in html
        assert "0</span> passed" not in html, "an absent bundle is not a run that passed nothing"

    def test_a_run_the_hub_only_half_pulled_labels_its_own_counts(self, store):
        add_run(store, "10.17.90.120", "r3", manifest=FAILING, run_status="failed", bundle_partial=True)
        html = history(store)
        assert "the hub did not finish pulling this bundle" in html, \
            "counts from a partial bundle are the hub's collection gap, not the run's verdict"

    def test_the_history_page_uses_the_same_run_rows(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = history(store, host="10.17.91.235")
        assert "r2" in html and "r1" not in html.split("<h2>Runs</h2>")[1].split("<h2>")[0]
        assert 'name=query' in html and 'name=verdict' in html
        assert "1 of 2 runs shown" in html

    def test_a_checklists_line_reports_the_newest_verdict_of_its_ids(self, store, tmp_path):
        """`not a pass` is what the counts ask, and a line's verdict is its **newest** verdict.

        The failing run is dated **after** the passing one on purpose: the suite page's counts and the row's state
        word both read an item's newest verdict, and a fixture where the older run is the failure would pin the
        opposite rule.  This is the rule `/items` used to answer a filter with; the page that answers it now is the
        checklist line, because the line - not the bundle id - is what a reader asked about.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r3", manifest=FAILED_LATER)
        html = checklist_page(store, checklists=declared_checklist(tmp_path), suite="cosmic-settings")
        assert "<div class=metric>3<small>with a recorded verdict</small></div>" in html, \
            "volume (failed newest), balance (passed) and rearrange (skipped) are all readings of this store"
        assert "<div class=metric>2<small>of those, not a pass</small></div>" in html, \
            "a skipped verdict is the harness declining to measure, which is not a pass - and a superseded pass " \
            "does not make the line a pass either"
        assert ">failed<" in html and html.count(">passed<") >= 1, \
            "the line that failed most recently is coloured as a failure, not as the pass it used to be"

    def test_a_run_page_lists_every_item_it_settled(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r3", manifest=FAILED_LATER)
        html = run(store, "10.17.90.120", "r1")
        for name in ("sound.volume", "displays.rearrange"):
            assert name in html, "every item this run's bundle reported is on the run's own page"
        assert "Items in this run" in html

    def test_a_run_page_links_the_files_behind_the_verdict_it_shows(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = run(store, "10.17.90.120", "r1")
        assert "/bundle/10.17.90.120/r1/items/sound.volume/" in html, \
            "verdict -> evidence has to be one click from the list, not only from the item page"

    def test_a_checklist_line_lets_you_ask_about_one_item_across_every_run(self, store, tmp_path):
        """The item page's verdict table is the store's other axis: one row per verdict, whichever run and box."""
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = checklist_item(store, "cosmic-settings", "1", checklists=declared_checklist(tmp_path))
        assert "Verdicts the harness recorded for it" in html
        assert "r1" in html and "r2" in html, "both runs that reported this id"
        assert "10.17.90.120" in html and "10.17.91.235" in html, "each verdict named with its box"
        assert "/bundle/10.17.90.120/r1/items/sound.volume/after.png" in html

    def test_a_line_whose_ids_no_bundle_reported_says_what_that_does_and_does_not_mean(self, store, tmp_path):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = checklist_item(store, "cosmic-settings", "4", checklists=declared_checklist(tmp_path))
        assert "no collected bundle in this store has reported any of these item ids" in html
        assert "no verdict recorded" in html, \
            "a line whose test never reported is a missing reading, not a failure and not a pass"

    def test_a_line_measured_on_one_box_only_names_the_box_it_was_measured_on(self, store, tmp_path):
        """The verdict table's box column is what replaced `/item`'s host filter.

        `/item?name=…&host=…` used to answer "has this box ever measured it" by filtering.  The item page now shows
        every verdict with the box it came from, which answers the same question without implying that the other box
        has an answer: this line was measured only on the second box, and only that box appears.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r3", manifest=FAILED_LATER)
        html = checklist_item(store, "cosmic-settings", "2", checklists=declared_checklist(tmp_path))
        assert "10.17.91.235" in html, "the box that measured it is named on the row"
        assert "10.17.90.120" not in html, \
            "and the page does not borrow a verdict from the box that has none"

    def test_a_box_page_links_the_items_it_last_failed(self, store):
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = box(store, "10.17.91.235")
        assert "sound.volume" in html and "/run/10.17.91.235/r2" in html
        assert "/bundle/10.17.91.235/r2/items/sound.volume/" in html, \
            "the row carries its evidence folder too: the verdict is one click from what proves it"
        html = box(store, "192.168.0.9")
        assert "No runs collected from this box" in html

    def test_a_reporting_box_that_was_never_added_says_so(self, store):
        """The registry is real now, so the page says which kind of row each box is.

        This pin used to assert "no separate registry" - the old page's promise that it derived everything from
        runs.  Section 5.1.4 changed the rule: a configured box is listed whether or not it has reported.  What did
        not change, and what is still worth pinning, is that a box the hub only knows from collected runs says so
        rather than borrowing a state it never earned.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = boxes(store)
        assert "10.17.90.120" in html
        assert "not added to this hub" in html

    def test_a_number_is_never_shown_without_its_unit(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        for html in (history(store), boxes(store), box(store, "10.17.90.120")):
            assert "no counts recorded" in html or "runs in the store" in html or \
                   "runs collected" in html or "items with a verdict" in html or \
                   "boxes configured" in html or "files published" in html, \
                   "every strip on a store page must name what it counted"


class TestTheSettingsModelIsVisible:
    """Defaults, per-box differences, and only the selected provider's fields.

    The wording is the part under test: a form that shows a box the defaults plus its overrides without saying
    which is which leaves a person guessing what a change will do to the other boxes.
    """

    def test_only_the_selected_provider_s_rows_are_shown(self, store):
        store.save_config({"defaults": {"llm": {"provider": "strata",
                                                "strata": {"host": "10.17.89.90", "port": 8002}}},
                           "hosts": {}})
        html = config_page(store, store.load_config())
        assert 'data-provider=strata' in html and 'data-provider=ollama' in html
        assert 'class="row provider-fields"' in html
        assert 'class="row provider-fields" hidden' in html, "the provider not selected is hidden, not deleted"
        assert 'select[name="llm.provider"]' in html and "provider-fields" in html, \
            "the dropdown drives the visibility on the client as well as on the server"

    def test_the_hub_s_own_link_is_a_separate_form_and_is_not_editable_per_box(self, store):
        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                           "hub": {"bind_address": "10.17.90.225"}, "hosts": {"10.17.90.120": {}}})
        html = config_page(store, store.load_config(), editing="10.17.90.120")
        assert 'name="hub.bind_address"' not in html.split("<h2>10.17.90.120")[1], \
            "a per-box form must not be able to set the hub's socket"
        assert "The hub&#39;s own link" in html or "hub's own link" in html
        assert 'action=/settings/hub' in html

    def test_a_box_form_shows_what_is_inherited_and_what_is_its_own(self, store):
        store.save_config({"defaults": {"llm": {"provider": "strata", "timeout": "300",
                                                "strata": {"host": "10.17.89.90", "port": 8002,
                                                           "model": "qwen3.6-35b"}}},
                           "hosts": {"10.17.90.120": {"llm": {"strata": {"model": "other-model"}}}}})
        html = config_page(store, store.load_config(), editing="10.17.90.120")
        assert "overrides default" in html and "other-model" in html
        assert "default: 300" in html, "a value the box inherits must be labelled as inherited"
        assert "What a box receives" in html

    def test_the_defaults_page_names_the_boxes_that_would_follow(self, store):
        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                           "hosts": {"10.17.90.120": {"llm": {"timeout": "600"}}}})
        html = config_page(store, store.load_config())
        assert "boxes with their own settings" in html and "llm.timeout" in html
        assert "every box that never overrode it" in html

    def test_no_setting_is_editable_from_two_forms_that_write_the_same_document(self, store):
        """Two forms writing the same document must not share a name, because a blank submission **removes**.

        This caught a real pair on 2026-12-29: the declared-build inputs appeared both in the A/B block and in the
        defaults form, and both forms write the universal defaults.  Saving the defaults form - with those boxes
        blank in the browser - deleted the builds the hub had been told, and nothing on the page would have shown
        it happening.

        The rule is per destination, not per page: a defaults field and the same field in a box's form share a
        name legitimately, because one writes the defaults and the other writes `hosts.<box>`.
        """
        import re

        from hub import config as hubconfig

        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                           "hosts": {"10.17.90.120": {}}})
        for html in (config_page(store, store.load_config()),
                     config_page(store, store.load_config(), editing="10.17.90.120")):
            seen: dict[str, int] = {}
            for form in re.findall(r"<form\b.*?</form>", html, re.S):
                action = re.search(r'action="?([^ >"]+)', form)
                host = re.search(r'name=host value="?([^ >"]+)', form)
                destination = f"{action.group(1) if action else '?'}::{host.group(1) if host else '-'}"
                for name in set(re.findall(r'name="([^"]+)"', form)):
                    if not hubconfig.field(name):
                        continue  # `host` and the rest are form keys, not settings
                    seen[f"{destination}::{name}"] = seen.get(f"{destination}::{name}", 0) + 1
            shared = sorted(key for key, count in seen.items() if count > 1)
            assert not shared, f"{shared} can be submitted twice into one document, last write silently wins"

    def test_a_box_page_declares_its_own_builds(self, store):
        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                           "hosts": {"10.17.91.235": {"targets": {"cosmic-settings": {
                               "candidate": {"version": "2.0.0~1~26.04~abcdef1", "commit": "abcdef1"}}}}}})
        html = config_page(store, store.load_config(), editing="10.17.91.235")
        assert "The builds this box is expected to run" in html
        assert 'value="2.0.0~1~26.04~abcdef1"' in html, "the box's own declaration is what the form offers"
        assert 'action=/settings/host' in html and 'name=host value="10.17.91.235"' in html


class TestTheRestOfTheHub:
    def test_jobs_never_render_a_password(self, store):
        store.create_job({"id": "job-1", "host": "10.17.90.120", "suite": "cosmic-settings",
                          "password": "not-a-real-key", "state": "done"})
        html = box(store, "10.17.90.120")
        assert "not-a-real-key" not in html and "job-1" in html

    def test_a_live_job_refreshes_and_a_finished_one_does_not(self, store):
        store.create_job({"id": "job-2", "host": "10.17.90.120", "state": "running"})
        assert "http-equiv=refresh" in box(store, "10.17.90.120")
        assert "http-equiv=refresh" in campaigns_home(store), \
            "a run in flight that no campaign claimed is still something in flight on a box"
        store.update_job("job-2", state="done")
        assert "http-equiv=refresh" not in box(store, "10.17.90.120")
        assert "http-equiv=refresh" not in campaigns_home(store), (
            "a finished job stops refreshing anything: a self-refreshing page about nothing makes a stale "
            "snapshot look like a live feed")

    def test_resources_are_listed_with_hashes_so_a_cached_copy_can_be_compared(self, store):
        (store.resource_dir() / "probe-noise-a.mp3").write_bytes(b"noise")
        html = config_page(store, store.load_config())
        assert "probe-noise-a.mp3" in html and "sha256" in html
        assert "not set on this page" in html, "a box with no base URL falls back, and the page says so"

    def test_a_legacy_manual_entry_is_history_and_says_what_it_cannot_prove(self, store):
        store.create_manual({"id": "m1", "box": "10.17.90.120", "operator": "jacob", "state": "open",
                             "items": [{"item": "touchpad.two_finger_scroll", "verdict": "passed",
                                        "note": "as expected"}]})
        html = history(store)
        assert "m1" in html and "Manual entries recorded outside a campaign" in html
        assert "never counts them toward proven" in html, "the listing itself says what these entries cannot settle"
        html = manual_entry(store, "m1")
        assert 'name="verdict:touchpad.two_finger_scroll"' not in html, \
            "the entry is readable history, not a form: recording happens in a session inside a campaign"
        assert "Close this entry" not in html
        assert "never counts toward proven" in html and "manual session" in html, \
            "and the page names the surface that replaced it"

    def test_directory_listings_link_every_file(self, store):
        html = directory_listing("items", "/bundle/h/r/items/x", ["after.png", "before.png"])
        assert html.count("<a href=") >= 2

    def test_store_content_cannot_escape_into_markup(self, store):
        add_run(store, "10.17.90.120", "r1", manifest={
            "run_id": "r1", "created": "2026-12-28T00:00:00Z", "status": "failed", "summary": {"failed": 1},
            "tests": [{"id": "<script>alert(1)</script>", "status": "failed", "evidence": []}]})
        store.create_job({"id": "job-9", "host": "10.17.90.120", "state": "done"})
        for html in (campaigns_home(store, checklists=REPO / "checklists"), history(store),
                     run(store, "10.17.90.120", "r1"), box(store, "10.17.90.120")):
            assert "<script>alert(1)</script>" not in html.replace(SCRIPT_TAG, ""), \
                "content from a bundle is never a script tag"

    def test_a_run_is_listed_even_when_its_bundle_never_arrived(self, store):
        add_run(store, "10.17.90.120", "r5", manifest=None, run_status="unknown")
        html = history(store)
        assert "r5" in html and "no bundle" in html.replace("<br>", " ").lower() or "no bundle" in html


class TestAnInterruptedJobHasAWayBack:
    def test_a_job_that_reached_the_launch_offers_the_real_recover_action(self, store):
        """The control, not the word for it.

        Measured on the deployed hub, job `job-20261229T150657Z` - abandoned 14 s after it was created because a
        redeploy restarted the hub mid-job.  Its row's "run" column read `retry` as a link to `/jobs`, the page
        it was already on: a dead self-link wearing the costume of an action, and an earlier version of this pin
        demanded exactly that word.  The hub does have a recover action (`POST /jobs/<id>/recover`, which asks
        the box for the bundle the job named), so the row now carries it.
        """
        store.create_job({"id": "job-3", "host": "10.17.90.120", "state": "abandoned",
                          "run_name": "hub-1-10-17-90-120"})
        html = box(store, "10.17.90.120")
        assert "/jobs/job-3/recover" in html, \
            "the row must offer the action that actually asks the box for the run this job named"
        assert "method=post" in html, "recover is a POST on the hub, so a GET link would do nothing"
        assert "ask the box what this job launched" in html, \
            "the label says what happens; a bare 'retry' says nothing about which side is retried"

    def test_an_abandoned_job_carries_the_reason_the_store_wrote(self, store):
        """The reason lives in `error`.  Reading only `note` left every abandoned job unexplained on the page."""
        store.create_job({"id": "job-5", "host": "10.17.90.120", "state": "abandoned",
                          "run_name": "hub-2-10-17-90-120",
                          "error": "the hub process that claimed this job is no longer running; the suite it "
                                   "launched may still be on the box - that box's bundle is the record"})
        html = box(store, "10.17.90.120")
        assert "the hub process that claimed this job is no longer running" in html, \
            "a reader must be able to see why the job stopped without going to the code that said it"
        assert "abandoned" in html, "and the state stays labelled as lost track, never as a failed product run"

    def test_a_job_that_never_launched_offers_nothing_and_says_why(self, store):
        """/jobs is gone; a box's own request rows are where a dead job is explained.

        Same three claims as the pin above, on the page that now carries the rows: no offer without something to
        collect, the absence stated, and an empty reason named as empty.
        """
        store.create_job({"id": "job-4", "host": "10.17.90.120", "state": "abandoned"})
        html = box(store, "10.17.90.120")
        assert "no bundle yet" in html, "no run was ever named, so there is nothing on the box to collect"
        assert "/jobs/job-4/recover" not in html, "offering to collect a run that never started is a false offer"
        assert "no reason recorded" in html, \
            "an empty reason is stated as empty rather than shown as a blank a reader fills in"


SCRIPT_TAG = "<script>alert(1)</script>"


REPO = pathlib.Path(__file__).resolve().parent.parent


class TestTheChecklistIsThePrimaryView:
    """The checklist is the contract; the dashboard reports its numbers and the lines live one click away.

    The ask, from someone reading the live hub, twice: first that the primary view for the tests is the checklist -
    friendly by default, detail accessible - and then, on 2026-12-30, that its block does not belong on the
    dashboard at all.  These pins hold both halves: a checkbox line a person can read on the checklist page, and
    the item ids, witnesses and evidence reachable from it but never printed on the front page.
    """

    def manifests(self, tmp_path):
        """A miniature `checklists/` directory, so each state word can be pinned exactly.

        The shipped manifests are pinned too (next class), but a fixture is the only way to put an item in each
        state - covered and passed, covered and failed, covered with no verdict, not covered, manual with a
        person's record - and check which word the page chooses.  A helper rather than a pytest fixture so the
        offline shim that pre-checks these pages can call it too.
        """
        directory = pathlib.Path(tmp_path) / "checklists"
        directory.mkdir()
        (directory / "cosmic-settings.json").write_text(json.dumps({
            "suite": "cosmic-settings", "items": [
                {"n": 1, "section": "Sound", "checkbox": "output balance works and not reset by the volume slider",
                 "friendly": "Balance moving left and right, and surviving a volume change.",
                 "mode": "automated", "items": ["sound.balance"], "test": "tests/test_sound_balance.py"},
                {"n": 2, "section": "Sound", "checkbox": "device profiles change and reflect on the main page",
                 "friendly": "Changing a sound device's profile and the page agreeing with the sound server.",
                 "mode": "not-automated", "items": [], "test": "", "needs": "no second card on this box"},
                {"n": 3, "section": "Input Devices - Touchpad", "checkbox": "all scrolling settings work as expected",
                 "friendly": "Every scrolling setting behaving as labelled, judged by a person's fingers.",
                 "mode": "manual", "items": [], "manual_ids": ["touchpad.two_finger_scroll"]},
                {"n": 4, "section": "Sound", "checkbox": "applications using sound appear on the Applications page",
                 "friendly": "Apps that are playing sound appearing on the Applications sub-page.",
                 "mode": "automated", "items": ["added.sound_apps_streams_visible"],
                 "coverage_friendly": "Our test starts two named streams and requires both names to appear on the "
                                      "Applications sub-page, with the server's stream list as the second witness.",
                 "test": "tests/test_sound_applications.py"},
            ]}, indent=2), encoding="utf-8")
        return directory

    def test_the_front_page_keeps_its_own_numbers_and_loses_the_block(self, store, tmp_path):
        """Asked on 2026-12-29, and again on 2026-12-30, by the same person reading the live hub.

        First the dashboard had grown a copy of `/checklist/<suite>`; it was cut to one row of counts per suite.
        Then the ask was smaller and firmer: "the checklist block just doesn't belong on the dashboard, we have a
        checklist link in the navigation menu at the top".  Section 8 then moved the front door itself: `/` is
        `/campaigns` now, and a front door about pull requests carries no checklist block either.  So the block is
        gone from both, and the checklist's own counts live on the page that lists the checklists - because a number
        is not a block, and the nav bar reaches the real page from every page without scrolling.  Pinned from both
        sides: the readable lines absent from the front door, present on the suite page.
        """
        add_run(store, "h", "r1", manifest=FAILED_LATER)
        directory = self.manifests(tmp_path)
        front = campaigns_home(store, checklists=directory)
        assert "<h2>The checklist</h2>" not in front, \
            "the block is gone, not capped: a front-door copy of the checklist grows with the tree"
        assert 'href="/checklists"' in front, "and the nav bar is how a reader gets from one to the other"
        for sentence in ("Balance moving left and right, and surviving a volume change.",
                         "Apps that are playing sound appearing on the Applications sub-page."):
            assert sentence not in front, f"{sentence!r} is a checkbox line, and those live a click away now"
        listing = checklist_page(store, checklists=directory)
        assert "checkboxes" in listing and "with a verdict" in listing, \
            "the contract's numbers are on the page that lists the checklists, labelled with what they counted"
        suite_page = checklist_page(store, checklists=directory, suite="cosmic-settings")
        for sentence in ("Balance moving left and right, and surviving a volume change.",
                         "Apps that are playing sound appearing on the Applications sub-page."):
            assert sentence in suite_page, f"{sentence!r} is the readable rundown, and /checklists/<suite> has it"

    def test_the_front_page_does_not_make_the_reader_learn_the_item_ids(self, store, tmp_path):
        add_run(store, "h", "r1", manifest=FAILED_LATER)
        html = campaigns_home(store, checklists=self.manifests(tmp_path))
        for vocabulary in ("added.sound_apps_streams_visible", "sound.balance", "touchpad.two_finger_scroll"):
            assert vocabulary not in html, \
                f"{vocabulary!r} is the harness's vocabulary; it belongs on the item's detail page, not in the " \
                "default view"

    def test_each_kind_of_absence_gets_its_own_word(self, store, tmp_path):
        add_run(store, "h", "r1", manifest={"run_id": "r1", "created": "2026-12-29T09:00:00Z", "status": "failed",
                                            "summary": {"failed": 1},
                                            "tests": [{"id": "sound.balance", "status": "failed",
                                                       "summary": "the ratio did not survive", "evidence": []}]})
        html = checklist_page(store, checklists=self.manifests(tmp_path), suite="cosmic-settings")
        assert "no test yet" in html, "item 2 has no test: the page says that rather than showing a blank"
        assert "no verdict recorded" in html, \
            "item 4 has a test but this store holds no verdict for it - not a failure, and not a pass"
        assert ">failed<" in html, "item 1 has a recorded failure and is coloured as one"

    def test_a_persons_manual_record_is_labelled_as_a_persons(self, store, tmp_path):
        store.create_manual({"id": "man-1", "box": "h", "operator": "rosa", "state": "open",
                             "started": "2026-12-29T10:00:00+0000", "items": ["touchpad.two_finger_scroll"]})
        store.update_manual("man-1", verdicts={"touchpad.two_finger_scroll": "works"})
        html = checklist_page(store, checklists=self.manifests(tmp_path), suite="cosmic-settings")
        assert "by hand: works" in html
        assert "a person recorded this; the harness cannot observe it" in html, \
            "the record is shown, and shown as what it is"

    def test_the_checklist_page_is_a_list_of_checklists_not_every_checklist_laid_out(self, store, tmp_path):
        """Asked on 2026-12-29: `/checklist` should be a list of checklists, with the lines one click away.

        Two suites at 36 and 35 items is 71 rows on one page, which is the clutter being asked about.  Pinned from
        both sides: the directory carries a row per checklist and none of the sentences; the suite page carries the
        sentences and the item links.
        """
        directory = self.manifests(tmp_path)
        listing = checklist_page(store, checklists=directory)
        assert 'href="/checklist/cosmic-settings"' in listing, "one row per checklist, clicking into its lines"
        assert "checkboxes" in listing and "with a verdict" in listing, "the counts that make a row worth reading"
        for sentence in ("Balance moving left and right, and surviving a volume change.",
                         "Every scrolling setting behaving as labelled, judged by a person's fingers."):
            assert sentence not in listing, f"{sentence!r} is a checkbox line: it belongs on the suite page"

    def test_the_suite_page_lists_every_item_and_links_its_detail(self, store, tmp_path):
        html = checklist_page(store, suite="cosmic-settings", checklists=self.manifests(tmp_path))
        assert 'href="/checklist/cosmic-settings/1"' in html
        assert 'href="/checklist/cosmic-settings/4"' in html
        assert "Every scrolling setting behaving as labelled" in html
        assert "checkboxes in this suite" in html
        assert "upstream document" not in html, "the directory's column heading has no business on a suite page"

    def test_an_unknown_suite_names_the_ones_that_exist(self, store, tmp_path):
        html = checklist_page(store, suite="bluetooth", checklists=self.manifests(tmp_path))
        assert "No such checklist" in html and "cosmic-settings" in html, \
            "a wrong name is answered with what is there, not with an empty page"

    def test_an_item_page_shows_the_words_the_front_page_left_out(self, store, tmp_path):
        add_run(store, "h", "r1", manifest={"run_id": "r1", "created": "2026-12-29T09:00:00Z", "status": "failed",
                                            "summary": {"failed": 1},
                                            "tests": [{"id": "sound.balance", "status": "failed",
                                                       "summary": "the ratio did not survive",
                                                       "evidence": [{"path": "items/sound.balance/channels.txt",
                                                                    "kind": "text", "phase": "witness"}]}]})
        html = checklist_item(store, "cosmic-settings", "1", checklists=self.manifests(tmp_path))
        assert "output balance works and not reset by the volume slider" in html, "the checkbox's own words"
        assert "/bundle/h/r1/items/sound.balance/channels.txt" in html, "the witness behind the verdict"
        assert "recorded it from machine state" in html

    def test_an_added_test_gets_its_own_written_up_description(self, store, tmp_path):
        html = checklist_item(store, "cosmic-settings", "4", checklists=self.manifests(tmp_path))
        assert "What our test does" in html
        assert "requires both names to appear on the Applications sub-page" in html
        assert "added.sound_apps_streams_visible" in html
        assert "No bundle item id is wired" not in html, "this one is wired, so the page must not say it isn't"

    def test_an_item_with_no_test_says_so_in_its_strongest_form(self, store, tmp_path):
        html = checklist_item(store, "cosmic-settings", "2", checklists=self.manifests(tmp_path))
        assert "No bundle item id is wired to this checkbox" in html
        assert "no second card on this box" in html

    def test_an_unknown_item_number_names_the_numbers_that_exist(self, store, tmp_path):
        html = checklist_item(store, "cosmic-settings", "77", checklists=self.manifests(tmp_path))
        assert "No item 77" in html and "1, 2, 3, 4" in html

    def test_a_hub_without_manifests_says_what_is_missing(self, store, tmp_path):
        """A manifest-less checkout is a fact about the hub's files, and each page says its own half.

        The old pin read both halves off the dashboard, which used to render the checklist block and the run table on
        one page.  Section 8 separated them: the checklist page reports the missing manifests, and the store's own
        view - history - survives without them, because a hub with no checklists still has runs to show.
        """
        page = checklist_page(store, checklists=tmp_path / "nowhere")
        assert "No checklist manifests" in page, "the page says what is absent, and that it is about the hub"
        assert "fact about the hub" in page, "not a statement that the project has no checklist"
        assert "Runs" in history(store), \
            "the run-level view survives, because a hub with no manifests still has a store"

    def test_the_nav_offers_the_checklist_as_a_page_of_its_own(self, store, tmp_path):
        html = campaigns_home(store, checklists=self.manifests(tmp_path))
        assert 'href="/checklists"' in html, \
            "the front door reaches the checklist from its own navigation, which is what let the block go"


class TestTheShippedChecklistIsReadable:
    """The real manifests: every checkbox has a sentence, and the tests this project added describe themselves."""

    def test_the_shipped_checklist_pages_read_as_a_checklist(self, store):
        """Every suite's own page must read as sentences - that is where the rundown lives now.

        The front door is pinned in the opposite direction: it carries neither these lines nor a copy of the suite
        table, so a front page stays a front page.  The counts that make a checklist row worth reading live on the
        listing, which is the page that answers "which checklist am I looking for".
        """
        for suite, sentence in (("cosmic-settings", "Balance moving left and right, and surviving a volume change."),
                                ("cosmic-settings", "Changing the power mode, and the top-panel applet showing "
                                                    "the new one."),
                                ("system76-power", "Pointing the machine at NVIDIA graphics from Integrated")):
            html = checklist_page(store, suite=suite, checklists=REPO / "checklists")
            assert sentence in html, f"{suite}'s checklist page lost a readable line"
        front = campaigns_home(store, checklists=REPO / "checklists")
        assert "Balance moving left and right" not in front, "the rundown is a click away, not the front door"
        assert "<h2>The checklist</h2>" not in front
        listing = checklist_page(store, checklists=REPO / "checklists")
        assert "checkboxes" in listing and "with a verdict" in listing, "what the listing does carry, labelled"

    def test_the_shipped_item_pages_describe_the_tests_this_project_added(self, store):
        for number in ("20", "23", "24", "25"):
            html = checklist_item(store, "cosmic-settings", number, checklists=REPO / "checklists")
            assert "What our test does" in html, f"item {number} is covered by an added test and says nothing"
        html = checklist_item(store, "cosmic-settings", "24", checklists=REPO / "checklists")
        assert "no aim on that page has been found" in html, \
            "the honest half: the mute part of that checkbox is measured and came back negative, and the item " \
            "page says so"


    def test_a_nesting_checklist_says_which_lines_are_claims_and_which_are_sub_items(self, store):
        """Criterion 6's second half, on the page that lists lines rather than comparisons.

        `system76-power` is the shipped checklist with nesting: two headings upstream wrote as checkboxes, with 27
        lines underneath them.  A page that announces "37 checkboxes" next to a campaign page that says "10 claims"
        leaves the reader to work out that the two numbers count different kinds of thing - so this page names the
        split itself, in the same words the glossary defines.
        """
        nested = checklist_page(store, suite="system76-power", checklists=REPO / "checklists")
        assert "sub-items underneath a heading" in nested, nested[:1200]
        assert "10 of them are claims in their own right and 27 are" in nested
        flat = checklist_page(store, suite="cosmic-settings", checklists=REPO / "checklists")
        assert "sub-items underneath a heading" not in flat, \
            "a flat checklist does not talk about nesting it does not have"


class TestTheChecklistRowSaysWhyNotJustWhatIsMissing:
    """A column that repeats one generic sentence twenty times gets skipped, so the row quotes the manifest.

    Measured while writing this view: every uncovered item printed "the manifest says nothing covers this
    checkbox", which told a reader nothing about item 2 (no Bluetooth device in range) versus item 17 (no second
    display plugged in).  The manifest already holds the reason in `needs`, so the row quotes its first sentence.
    """

    def _html(self, store, tmp_path, needs):
        """The suite page, not the dashboard: this is the row-level prose, and it lives one click in now."""
        directory = pathlib.Path(tmp_path) / "checklists"
        directory.mkdir()
        (directory / "cosmic-settings.json").write_text(json.dumps({"suite": "cosmic-settings", "items": [
            {"n": 1, "section": "Bluetooth", "checkbox": "device connects",
             "friendly": "Pairing and connecting a real Bluetooth device from the Bluetooth page.",
             "mode": "not-automated", "items": [], "test": "", "needs": needs}]}, indent=2), encoding="utf-8")
        return checklist_page(store, suite="cosmic-settings", checklists=directory)

    def test_the_manifests_own_reason_appears_on_the_row(self, store, tmp_path):
        html = self._html(store, tmp_path, "**blocked**: adapter is powered but `bluetoothctl devices` is empty")
        assert "adapter is powered" in html, "the row carries the reason, not a boilerplate sentence"
        assert html.count("the manifest says no test covers this checkbox") == 0

    def test_a_long_reason_is_cut_short_rather_than_becoming_a_paragraph(self, store, tmp_path):
        html = self._html(store, tmp_path, "needs " + "a very long explanation " * 30)
        assert "…" in html
        assert "a very long explanation a very long explanation a very long explanation a very long explanation " \
               "a very long explanation a very long explanation a very long explanation" not in html

    def test_an_item_with_no_reason_at_all_still_gets_a_word(self, store, tmp_path):
        html = self._html(store, tmp_path, "")
        assert "no test yet" in html and "no test in this project claims this checkbox" in html, \
            "an item with no reason recorded still gets a word rather than a blank"


class TestTheFrontPageKeepsTheHarnessVocabularyOut:
    """The front door's rows and the checklist pages keep the bundle ids out; a comparison cites them in words.

    Not a style preference: the primary view is for someone who has not read this repository, and the ids are how
    the harness names its claims.  The rule changed shape in section 8 rather than going away.  The front door used to
    be one dashboard with a checklist block; it is now the campaigns page, whose rows carry comparison counts, and a
    campaign with a measured pair also shows that comparison - where a verdict cell names the bundle id the verdict
    came from.  That is a citation beside a sentence a reader can read, not a reader being asked to learn the ids.
    What is still forbidden, and pinned here, is an id in the rows a reader scans on the way in, or on the pages where
    the contract itself is read.  Listing every id in the shipped manifests rather than naming three examples is what
    keeps the rule true when a new item is wired: the day a checkbox gains `added.something_new`, this pin checks the
    pages still do not print it.
    """

    @staticmethod
    def every_id() -> set[str]:
        vocabulary: set[str] = set()
        for suite in ("cosmic-settings", "system76-power"):
            manifest = json.loads((REPO / "checklists" / f"{suite}.json").read_text(encoding="utf-8"))
            for entry in manifest["items"]:
                vocabulary.update(str(name) for name in entry.get("items") or [])
                vocabulary.update(str(name) for name in entry.get("manual_ids") or [])
        return vocabulary

    def test_no_bundle_id_appears_on_the_pages_where_the_contract_is_read(self, store):
        vocabulary = self.every_id()
        assert len(vocabulary) >= 40, f"only {len(vocabulary)} ids found; the manifests are not being read"
        for name, html in (("the checklist listing", checklist_page(store, checklists=REPO / "checklists")),
                           ("cosmic-settings' page", checklist_page(store, checklists=REPO / "checklists",
                                                                    suite="cosmic-settings")),
                           ("system76-power's page", checklist_page(store, checklists=REPO / "checklists",
                                                                    suite="system76-power"))):
            leaked = sorted(item for item in vocabulary if item in html)
            assert not leaked, f"these ids are the harness's vocabulary and belong on the item's page, not on " \
                               f"{name}: {leaked}"

    def test_the_campaign_rows_count_in_classes_a_reviewer_acts_on(self, store, tmp_path):
        """The rows carry counts in the shared vocabulary, and none of them is a bundle id.

        Built with a measured pair on purpose: an empty store would make this pin true without testing anything, and
        the day a row starts naming the items behind its numbers, this is the pin that says so.
        """
        ident = campaign_pair(store, declared_checklist(tmp_path))
        html = campaigns_home(store, checklists=declared_checklist(tmp_path))
        rows = html.split("<h2>All campaigns")[1]
        leaked = sorted(item for item in self.every_id() if item in rows)
        assert ident in rows, "and the row names the campaign it is a row for"
        assert "0 / 1" in rows, \
            "the row's two numbers are proven and regression for this pair: the counts are there instead of the ids"
        assert not leaked, f"a scanned row is not the place to meet a harness id: {leaked}"

    def test_a_front_door_comparison_is_written_in_the_checklists_own_words(self, store, tmp_path):
        """The other half of the arrangement: the id arrives as a citation, under a line a reader can read.

        Section 8 moved the comparison onto the front door, so the id is back in view - and what keeps that honest is
        that the row leads with the checklist's own wording, and the id sits under the verdict as the name of the
        measurement.  A row that showed only ids would be the harness talking to itself.
        """
        campaign_pair(store, declared_checklist(tmp_path))
        html = campaigns_home(store, checklists=declared_checklist(tmp_path))
        table = html[html.find("<h3>Regressions"):html.find("<h2>All campaigns")]
        assert "volume works and is remembered" in table, "the line is written in the checklist's words"
        assert "sound.volume" in table, "and the measurement is cited by name beside the verdict it produced"
        assert ">regression<" in table and ">passed<" in table and ">failed<" in table, \
            "both sides and the class they make together are on the row"

    def test_the_detail_page_shows_what_the_front_page_left_out(self, store):
        """The other half of the arrangement: the words are hidden, not lost."""
        html = checklist_item(store, "cosmic-settings", "20", checklists=REPO / "checklists")
        assert "added.sound_balance_works" in html, "the bundle ids, on the page a reader clicked through to"
        assert "20261228T215233Z-2c45a6" in html, "the manifest's own reason, quoted here rather than hinted at"
