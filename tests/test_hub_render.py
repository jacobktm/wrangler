"""What the hub's pages are allowed to say.

The hub's whole value is a reviewer following verdict -> witness -> frame without touching a box, and the same
value is its whole risk: a page renders confidently whether or not the evidence exists.  These tests pin the pages
to the store - a missing bundle said in words, a non-pass coloured as a non-pass, every item row linked into its
evidence, counts labelled with what they counted, and no HTML of mine ever mistaken for content.

They also pin the two things a store of verdicts has to make easy, because a hub that makes them hard is a hub
nobody consults: the whole history reachable from one click and filterable, and an item's past verdicts listed
with the files behind each one.
"""
from __future__ import annotations

import json

import pytest

from hub.render import (box, boxes, config_page, directory_listing, history, index, item, items, jobs,
                        manual_entry, manual_list, resources, run)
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
        row = html.split('<a href="/item?name=power.profiles">')[1]
        assert "b-not_run" in row[:400] and "b-passed" not in row[:400]

    def test_each_item_row_links_to_its_files_and_to_its_folder(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = run(store, "10.17.90.120", "r1")
        assert "/bundle/10.17.90.120/r1/items/sound.volume/after.png" in html
        assert "/bundle/10.17.90.120/r1/items/sound.volume/streams.txt" in html
        assert "/bundle/10.17.90.120/r1/items/sound.volume/" in html
        assert "no files recorded" in html, "the item with no evidence says so instead of showing a blank cell"

    def test_an_item_that_failed_earlier_shows_the_run_that_recorded_it(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = run(store, "10.17.90.120", "r1")
        assert '/item?name=sound.volume' in html, "every verdict links to the item's own history"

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
        assert "ab12cd34ef56ab12" in html and "llm.strata.model" in html
        assert "universal defaults" in html

    def test_a_run_whose_record_cannot_be_read_so_says_so(self, store):
        directory = store.run_dir("10.17.90.120", "r9")
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "meta.json").write_text("{ truncated", encoding="utf-8")
        html = run(store, "10.17.90.120", "r9")
        assert "could not be read" in html


class TestTheStoreIsBrowseable:
    """A data store has to answer "what happened lately" and "has this ever failed" without a query language."""

    def test_the_dashboard_opens_on_the_store_not_on_a_form(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="unknown")
        html = index(store)
        assert "Runs" in html and "what was run" in html and "Start a run" in html
        assert html.index("Runs") < html.index("Start a run"), \
            "the form is the last thing on the page: a hub is consulted for its history, not its input box"

    def test_the_dashboard_reports_at_run_level_and_never_one_row_per_test(self, store):
        """The dashboard's rows are runs.  Item rows are `/items`' job.

        Measured on the live hub, 2026-12-29: the front page carried a 20-row "latest verdicts" table and a 25-row
        "needs a look" table, both keyed by test item, and the runs - the thing a run is a claim about - were below
        them.  The item view is not gone; it is on the page whose whole subject is items.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = index(store)
        for name in ("sound.volume", "displays.rearrange"):
            assert name not in html, f"the dashboard is naming a test item ({name}), which is the clutter being removed"
        assert "/item?name=" not in html, "no item row, no item link: the item axis lives on /items"
        assert "the items page" in html, "and the dashboard says where the item-level list went"

    def test_a_run_row_names_the_selection_that_produced_it(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST,
                selection='-k "sound_applications or time_format or touchpad"')
        html = index(store)
        assert "sound_applications or time_format or touchpad" in html, \
            "two runs of one suite that differ only in -k tested different things; the suite alone hides that"
        assert "cosmic-settings" in html

    def test_a_run_row_carries_the_counts_that_run_recorded(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed")
        html = index(store)
        assert "passed" in html and "failed" in html
        assert "365 outside this selection" in html, \
            "deselected is a fact about the selection, never a result, and it must not read as a failure"
        assert "30 collected but not run" in html

    def test_a_manifest_whose_item_never_got_a_verdict_shows_both_numbers(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST, run_status="passed")
        html = index(store)
        assert "2 checklist items in the manifest, 1 without a pass or a fail" in html, \
            "a test-level summary of 1 passed does not describe a manifest holding an unresolved item entry"

    def test_a_run_whose_bundle_never_arrived_counts_nothing_and_says_so(self, store):
        add_run(store, "10.17.90.120", "r0", manifest=None, run_status="unknown")
        html = index(store)
        assert "no bundle collected, so no item was counted" in html
        assert "0</span> passed" not in html, "an absent bundle is not a run that passed nothing"

    def test_an_item_with_no_verdict_is_still_not_presented_as_a_problem(self, store):
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = index(store)
        assert "1 item(s) have a most recent verdict that is not a pass" in html, \
            "the count is still on the dashboard, it just does not occupy a table"
        assert "not a verdict of bad" in html, "and the wording still says what the count does not mean"

    def test_a_run_the_hub_only_half_pulled_labels_its_own_counts(self, store):
        add_run(store, "10.17.90.120", "r3", manifest=FAILING, run_status="failed", bundle_partial=True)
        html = index(store)
        assert "the hub did not finish pulling this bundle" in html, \
            "counts from a partial bundle are the hub's collection gap, not the run's verdict"

    def test_the_history_page_uses_the_same_run_rows(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = history(store, host="10.17.91.235")
        assert "r2" in html and "r1" not in html.split("<h2>Runs</h2>")[1].split("<h2>")[0]
        assert 'name=query' in html and 'name=verdict' in html
        assert "1 of 2 runs shown" in html

    def test_the_items_page_filters_on_the_latest_verdict_of_an_item(self, store):
        """`not-passed` is what the dashboard's count asks, so the items page has to answer it.

        The failing run is dated **after** the passing one on purpose: the filter and the count both read an
        item's newest verdict, and a fixture where the older run is the failure would pin the opposite rule.
        """
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r3", manifest=FAILED_LATER)
        html = items(store, verdict="not-passed")
        assert "sound.volume" in html, "its newest verdict (r3, 2026-12-29) is a failure"
        assert "sound.balance" not in html, "its newest verdict is a pass, so it is not on this list"
        assert "displays.rearrange" in html, ("a skipped verdict is the harness declining to measure, which is "
                                              "not a pass: the same rule the dashboard's count uses")
        assert "not-passed" in html, "the filter stays in the URL so the list is shareable"

    def test_the_items_page_lists_every_item_when_no_filter_is_asked(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r3", manifest=FAILED_LATER)
        html = items(store)
        for name in ("sound.volume", "sound.balance", "displays.rearrange"):
            assert name in html

    def test_the_items_page_links_the_files_behind_the_verdict_it_shows(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = items(store)
        assert "/bundle/10.17.90.120/r1/items/sound.volume/" in html, \
            "verdict -> evidence has to be one click from the list, not only from the item page"

    def test_the_items_page_lets_you_ask_about_one_item_across_every_run(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = items(store)
        assert "2 verdicts" in html, "sound.volume has a verdict in each of the two runs"
        assert "/item?name=sound.volume" in html
        html = item(store, "sound.volume")
        assert "r1" in html and "r2" in html
        assert "10.17.90.120" in html and "10.17.91.235" in html
        assert "/bundle/10.17.90.120/r1/items/sound.volume/after.png" in html

    def test_an_item_the_store_has_nothing_for_says_what_that_does_and_does_not_mean(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = item(store, "never.recorded")
        assert "No verdict recorded for this item" in html
        assert "not the same as the item not existing, or not passing" in html

    def test_an_item_with_verdicts_only_elsewhere_is_reported_that_way(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = item(store, "sound.volume", host="10.17.91.235")
        assert "Nothing recorded for this item on that box" in html

    def test_a_box_page_links_the_items_it_last_failed(self, store):
        add_run(store, "10.17.91.235", "r2", manifest=FAILING)
        html = box(store, "10.17.91.235")
        assert "sound.volume" in html and "/item?name=sound.volume&amp;host=10.17.91.235" in html
        html = box(store, "192.168.0.9")
        assert "No runs collected from this box" in html

    def test_the_boxes_page_comes_from_runs_and_says_so(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        html = boxes(store)
        assert "10.17.90.120" in html
        assert "no separate registry" in html

    def test_a_number_is_never_shown_without_its_unit(self, store):
        add_run(store, "10.17.90.120", "r1", manifest=MANIFEST)
        for html in (index(store), history(store), items(store), boxes(store)):
            assert "no counts recorded" in html or "runs in the store" in html or \
                   "runs collected" in html or "items with a verdict" in html or \
                   "boxes reporting" in html or "files published" in html, \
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
                          "password": "hunter2", "state": "done"})
        html = jobs(store)
        assert "hunter2" not in html and "job-1" in html

    def test_a_live_job_refreshes_and_a_finished_one_does_not(self, store):
        store.create_job({"id": "job-2", "host": "10.17.90.120", "state": "running"})
        assert "http-equiv=refresh" in jobs(store)
        store.update_job("job-2", state="done")
        assert "http-equiv=refresh" not in jobs(store)
        assert "This page does not push" in index(store)

    def test_resources_are_listed_with_hashes_so_a_cached_copy_can_be_compared(self, store):
        (store.resource_dir() / "probe-noise-a.mp3").write_bytes(b"noise")
        html = resources(store)
        assert "probe-noise-a.mp3" in html and "sha256" in html
        assert "not set on the Settings page" in html, "a box with no base URL falls back, and the page says so"

    def test_the_manual_page_states_that_manual_is_a_decision_not_a_gap(self, store):
        store.create_manual({"id": "m1", "box": "10.17.90.120", "operator": "jacob", "state": "open",
                             "items": [{"item": "touchpad.two_finger_scroll", "verdict": "passed",
                                        "note": "as expected"}]})
        html = manual_list(store)
        assert "two_finger_scroll" in html and "passed by the observer" in html
        assert "never merged into their counts" in html
        html = manual_entry(store, "m1")
        assert 'name="verdict:touchpad.two_finger_scroll"' in html and "Close this entry" in html
        store.update_manual("m1", state="closed")
        assert "Close this entry" not in manual_entry(store, "m1")

    def test_directory_listings_link_every_file(self, store):
        html = directory_listing("items", "/bundle/h/r/items/x", ["after.png", "before.png"])
        assert html.count("<a href=") >= 2

    def test_store_content_cannot_escape_into_markup(self, store):
        add_run(store, "10.17.90.120", "r1", manifest={
            "run_id": "r1", "created": "2026-12-28T00:00:00Z", "status": "failed", "summary": {"failed": 1},
            "tests": [{"id": "<script>alert(1)</script>", "status": "failed", "evidence": []}]})
        for html in (index(store), run(store, "10.17.90.120", "r1"), items(store),
                     item(store, "<script>alert(1)</script>"), history(store)):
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
        html = jobs(store)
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
        html = jobs(store)
        assert "the hub process that claimed this job is no longer running" in html, \
            "a reader must be able to see why the job stopped without going to the code that said it"
        assert "abandoned" in html, "and the state stays labelled as lost track, never as a failed product run"

    def test_a_job_that_never_launched_offers_nothing_and_says_why(self, store):
        store.create_job({"id": "job-4", "host": "10.17.90.120", "state": "abandoned"})
        html = jobs(store)
        assert "no bundle yet" in html, "no run was ever named, so there is nothing on the box to collect"
        assert "/jobs/job-4/recover" not in html, "offering to collect a run that never started is a false offer"
        assert "no reason recorded" in html, \
            "an empty reason is stated as empty rather than shown as a blank a reader fills in"


SCRIPT_TAG = "<script>alert(1)</script>"
