"""What the hub's pages are allowed to say.

The hub's whole value is a reviewer following verdict -> witness -> frame without touching a box, and the same
value is its whole risk: a page renders confidently whether or not the evidence exists.  These tests pin the
page to the store - missing bundle said in words, `not_run` shown where it cannot be missed, every item row
linked into its evidence, and no HTML of mine ever mistaken for content.
"""
from __future__ import annotations

import json

import pytest

from hub.render import box, directory_listing, index, jobs, manual_entry, manual_list, resources, run
from hub.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


def add_run(store: Store, host: str, run_id: str, *, manifest: dict | None, **meta) -> None:
    store.save_run(host, run_id, {"host": host, "run_id": run_id, "started": "2026-12-28T21:04:45+0000",
                                  "suite": "cosmic-settings", "selection": '-k "audio or sound"', **meta})
    if manifest:
        path = store.run_dir(host, run_id) / "bundle" / "manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest), encoding="utf-8")


MANIFEST = {
    "run_id": "r1", "status": "unknown",
    "summary": {"passed": 1, "failed": 0, "skipped": 1, "unknown": 0, "not_run": 30, "deselected": 365},
    "tests": [{"id": "sound.volume", "status": "passed", "summary": "writes the sink",
               "tests": ["tests/cosmic-settings/test_sound_volume.py::one"]},
              {"id": "displays.rearrange", "status": "skipped", "summary": "area not bounded"}],
}

VERSIONS = {"cosmic-settings": {"installed": "1.12.0~1795559883~24.04~33991c1",
                                "candidate": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"}}


class TestTheRunPageTellsTheTruth:
    def test_a_missing_bundle_is_announced_not_blank(self, store):
        add_run(store, "h", "r1", manifest=None)
        html = run(store, "h", "r1")
        assert "No bundle collected" in html
        assert "class='banner'" in html, "the absence has to be the loudest thing on the page"

    def test_not_run_is_shown_at_the_top_of_a_run_that_was_cut_short(self, store):
        add_run(store, "h", "r1", manifest=MANIFEST)
        html = run(store, "h", "r1")
        assert "not_run 30" in html.split("Items")[0], ("`not_run` is the truncation signal; burying it under "
                                                        "the item table is how a cut-short run reads as a "
                                                        "complete one")

    def test_each_item_row_links_into_its_evidence(self, store):
        add_run(store, "h", "r1", manifest=MANIFEST)
        html = run(store, "h", "r1")
        assert '/bundle/h/r1/items/sound.volume/' in html
        assert '/bundle/h/r1/manifest.json' in html

    def test_versions_are_shown_with_the_commit_pulled_out(self, store):
        add_run(store, "h", "r1", manifest=MANIFEST, versions=VERSIONS,
                versions_raw="cosmic-settings:\n  Installed: 1.12.0~1795559883~24.04~33991c1\n")
        html = run(store, "h", "r1")
        assert "33991c1" in html
        assert "commit is the version suffix" in html

    def test_a_run_with_no_version_evidence_says_that_rather_than_showing_an_empty_table(self, store):
        add_run(store, "h", "r1", manifest=MANIFEST)
        assert "No version evidence" in run(store, "h", "r1")


class TestTheIndexGuidesWithoutInventing:
    def test_boxes_and_runs_are_hyperlinked_chains(self, store):
        add_run(store, "10.17.91.235", "r1", manifest=MANIFEST)
        html = index(store)
        assert 'href="/box/10.17.91.235"' in html
        assert 'href="/run/10.17.91.235/r1"' in html
        assert "NO BUNDLE" not in html

    def test_an_empty_hub_offers_the_submit_form_instead_of_a_blank_page(self, store):
        html = index(store)
        assert "Nothing collected yet" in html
        assert 'action=/submit' in html and 'name=tests' in html

    def test_the_selection_is_shown_so_a_partial_run_is_not_mistaken_for_the_suite(self, store):
        add_run(store, "h", "r1", manifest=MANIFEST)
        assert '-k &quot;audio or sound&quot;' in box(store, "h"), ("rendered escaped, and still readable: a "
                                                                     "focused run has to look focused")


class TestTheRestOfTheHub:
    def test_jobs_never_render_a_password(self, store):
        store.create_job({"id": "job-1", "state": "queued", "host": "10.17.91.235", "password": "hunter2",
                          "suite": "cosmic-settings", "tests": "", "created": "1"})
        html = jobs(store)
        assert "hunter2" not in html
        assert "job-1" in html

    def test_resources_are_listed_with_hashes_so_a_cached_copy_can_be_compared(self, store):
        (store.resource_dir() / "probe-noise-a.mp3").write_bytes(b"\x00" * 32)
        html = resources(store)
        assert "probe-noise-a.mp3" in html
        assert "sha256" in html

    def test_the_manual_page_states_that_manual_is_a_decision_not_a_gap(self, store):
        assert "by decision" in manual_list(store)

    def test_an_open_manual_session_offers_to_close_and_a_closed_one_does_not(self, store):
        store.create_manual({"id": "man-1", "box": "h", "operator": "me", "items": ["x"],
                             "started": "1", "state": "open"})
        assert "close session" in manual_entry(store, "man-1")
        store.update_manual("man-1", state="closed", ended="2")
        assert "close session" not in manual_entry(store, "man-1")

    def test_directory_listings_link_every_file(self, store):
        html = directory_listing("items", "/bundle/h/r1/items/sound.volume",
                                 ["action/001-aim.png", "verify/002-after.json"])
        assert "/bundle/h/r1/items/sound.volume/action/001-aim.png" in html

    def test_store_content_cannot_escape_into_markup(self, store):
        hostile = {"run_id": "r1", "status": "unknown", "summary": {},
                   "tests": [{"id": "<script>steal()</script>", "status": "passed", "summary": "x"}]}
        add_run(store, "h", "r1", manifest=hostile)
        html = run(store, "h", "r1")
        assert "<script>steal()</script>" not in html, ("an item id is data; a hub that renders it as markup "
                                                        "lets a box-side file inject into the reviewer's page")


class TestAnInterruptedJobHasAWayBack:
    def test_a_job_that_reached_the_launch_offers_to_collect(self, store):
        # The hub worker can be restarted mid-suite (mine was, 2026-12-28).  The job is then `abandoned`, and the
        # suite it launched is still running on the box, detached.  The page must offer the way back rather than
        # leaving the evidence stranded behind a word.
        store.create_job({"id": "job-a", "state": "abandoned", "host": "10.17.90.120", "created": "1",
                          "run_name": "hub-1-10-17-90-120"})
        html = jobs(store)
        assert "/jobs/job-a/recover" in html and "collect the run this job launched" in html

    def test_a_job_that_never_launched_offers_nothing(self, store):
        store.create_job({"id": "job-b", "state": "failed", "host": "10.17.90.120", "created": "1"})
        html = jobs(store)
        assert "/recover" not in html, ("no launch, nothing of this job's on the box - offering to collect would "
                                        "invite filing somebody else's run under this job")
