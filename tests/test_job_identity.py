"""A job identifier that says what the job is a claim about, without inventing a build.

Asked after reading the live queue: the timestamp is useful, but program name and version tested are friendlier.  A
column of `job-20261229T175422Z` rows is a list nobody can tell apart, especially when a pair queues two jobs within
a second of each other.

The pins hold both halves of the change.  The friendly half: the id carries the package, the side of the A/B pair,
and the version this hub declared for that box, so `job-…-cosmic-settings-baseline-1.12.0-abcdef1` and
`…-candidate-1.12.0-33991c1` say which is which.  The honest half: nothing is named that nobody declared -
a side with no declaration says `no-version-declared` - and ids that already exist are never rewritten, because an
identifier is a citation the pages and notes already quote.
"""
from __future__ import annotations

import pytest

from hub import builds
from hub.render import jobs
from hub.store import Store

DECLARED = {"defaults": {"targets": {
    "cosmic-settings": {
        "baseline": {"version": "1.12.0~1700000000~24.04~abcdef1", "commit": "abcdef1"},
        "candidate": {"version": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"}}}}}

#: Measured on the lab boxes: a 24.04 and a 26.04 machine are declared different builds of the same package, so a
#: job id has to resolve the declaration per box rather than globally.
PER_BOX = {"defaults": {"targets": {"cosmic-settings": {"candidate": {"version": "1.11.9~1~24.04~old1111"}}}},
           "hosts": {"10.17.91.235": {"targets": {"cosmic-settings": {
               "candidate": {"version": "1.12.0~1798041764~26.04~93fdf5e"}}}}}}


def job(**changes) -> dict:
    base = {"host": "10.17.90.120", "user": "system76", "suite": "cosmic-settings", "build": "candidate",
            "tests": '-k "time_format or sound_applications"'}
    base.update(changes)
    return base


class TestTheVersionTail:
    def test_a_pop_version_keeps_its_package_version_and_commit(self):
        """The epoch and release repeat what the box and timestamp already say; the commit is what identifies a build."""
        assert builds.version_tail("1.12.0~1798041764~24.04~93fdf5e") == "1.12.0-93fdf5e"

    def test_a_version_with_no_commit_shaped_tail_keeps_what_it_says(self):
        assert builds.version_tail("1.12.0~1798041764~24.04") == "1.12.0-1798041764-24.04"[:28]
        assert builds.version_tail("2.0") == "2.0"

    def test_the_tail_is_safe_in_an_identifier_and_carries_no_tilde(self):
        cleaned = builds.version_tail("1.12.0~1798041764~24.04~93fdf5e")
        assert "~" not in cleaned and all(char.isalnum() or char in ".+-" for char in cleaned)


class TestTheJobSlug:
    def test_a_declared_job_names_the_program_the_side_and_the_version(self):
        slug = builds.job_slug(DECLARED, job())
        assert slug == "cosmic-settings-candidate-1.12.0-33991c1", slug

    def test_the_two_sides_of_a_pair_get_ids_that_say_which_is_which(self):
        """The whole point of a pair job is that the two runs differ, and `-other-side` said nothing about how."""
        baseline = builds.job_slug(DECLARED, job(build="baseline"))
        candidate = builds.job_slug(DECLARED, job(build="candidate"))
        assert baseline != candidate
        assert "baseline-1.12.0-abcdef1" in baseline and "candidate-1.12.0-33991c1" in candidate

    def test_a_job_with_nothing_declared_says_so_instead_of_naming_a_build(self):
        """The hub refuses to install an undeclared build; its identifier must not name one either."""
        slug = builds.job_slug({}, job())
        assert slug == "cosmic-settings-candidate-no-version-declared", slug

    def test_the_declaration_is_resolved_for_the_box_that_was_asked(self):
        """Two lab boxes, two declared builds: the id follows the box, not a global default.

        A version with no commit-shaped tail keeps all its parts rather than picking one, because guessing which
        segment identifies a build is how an id ends up naming the wrong one.
        """
        assert builds.job_slug(PER_BOX, job()) == "cosmic-settings-candidate-1.11.9-1-24.04-old1111"
        assert builds.job_slug(PER_BOX, job(host="10.17.91.235")) == "cosmic-settings-candidate-1.12.0-93fdf5e"

    def test_a_reprovision_job_is_identified_by_the_overlay_it_will_create(self):
        slug = builds.job_slug(DECLARED, {"kind": "reprovision", "host": "10.17.90.120", "plan": "reset",
                                          "overlay": "campaign-a"})
        assert slug == "overlay-campaign-a"
        assert builds.job_slug(DECLARED, {"kind": "reprovision", "host": "h", "plan": "reset"}) == "overlay-unnamed"


class TestTheStoreKeepsLongIdsApart:
    def test_two_jobs_asked_for_in_one_second_do_not_overwrite_each_other(self, tmp_path):
        store = Store(tmp_path / "store")
        first = store.next_job_id("job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1")
        store.create_job({"id": first, "state": "queued"})
        second = store.next_job_id("job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1")
        assert second != first and second.endswith("-2")
        store.create_job({"id": second, "state": "queued"})
        assert len(store.jobs()) == 2, "the second job replaced the first in the store"

    def test_a_long_id_survives_the_filename_and_the_round_trip(self, tmp_path):
        store = Store(tmp_path / "store")
        job_id = "job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1"
        store.create_job({"id": job_id, "state": "queued", "suite": "cosmic-settings"})
        assert store.job(job_id)["state"] == "queued"
        store.update_job(job_id, state="done", run_id="20261229T175422Z-49af00")
        assert store.job(job_id)["run_id"] == "20261229T175422Z-49af00"
        files = list((tmp_path / "store" / "jobs").glob("*.json"))
        assert len(files) == 1 and "~" not in files[0].name


class TestTheFollowUpJobOfAPairNamesItsOwnBuild:
    def test_the_queued_other_side_carries_its_own_declaration(self, tmp_path):
        store = Store(tmp_path / "store")
        store.save_config(DECLARED)
        from hub.worker import queue_follow_up

        parent = dict(job(id="job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1", pair="other-side",
                          switch_build=True))
        follow = queue_follow_up(store, parent, {"run_id": "20261229T175422Z-49af00"})
        assert follow and follow["build"] == "baseline"
        assert "baseline-1.12.0-abcdef1" in follow["id"], \
            f"the follow-up id {follow['id']!r} must say which build it is a claim about"
        assert follow["parent_job"] == parent["id"] and follow["id"] != parent["id"]


class TestTheJobsPageShowsWhatAnIdMeans:
    @pytest.fixture
    def store(self, tmp_path):
        return Store(tmp_path / "store")

    def test_the_table_prints_the_informative_id_whole(self, store):
        store.create_job({"id": "job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1",
                          "state": "queued", "suite": "cosmic-settings", "host": "10.17.90.120",
                          "build": "candidate", "created": "2026-12-29T17:54:22+0000", "tests": "-k sound"})
        html = jobs(store)
        assert "job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1" in html
        assert "when, what, which build" in html, "the column header says how to read the id"

    def test_the_page_explains_the_slots_and_says_what_an_undeclared_job_says(self, store):
        store.create_job({"id": "job-20261229T180000Z-cosmic-settings-baseline-no-version-declared",
                          "state": "failed", "suite": "cosmic-settings", "host": "10.17.90.120",
                          "build": "baseline", "created": "2026-12-29T18:00:00+0000",
                          "error": "no version is declared for cosmic-settings on the A · baseline side"})
        html = jobs(store)
        assert "no-version-declared" in html
        assert "does not name a build the Settings page never promised" in html

    def test_an_older_job_keeps_the_id_it_was_given(self, store):
        """An identifier is a citation: notes, job records and run pages already quote the old form."""
        store.create_job({"id": "job-20261229T150657Z", "state": "abandoned", "suite": "cosmic-settings",
                          "host": "10.17.90.120", "created": "2026-12-29T15:06:57+0000", "run_name": "box-run-7"})
        html = jobs(store)
        assert "job-20261229T150657Z" in html
        assert "ask the box what this job launched" in html, "the recovery control still hangs off the old id"

    def test_the_time_shown_is_when_a_worker_took_the_job_not_when_it_was_queued(self, store):
        """A job that waited 20 minutes behind another one must not read as if it started then.

        The store writes the claim stamp as `claimed`; the table was reading `started`, which nothing writes, and
        falling back to `created` - so the queue's wait time was invisible and the start time was wrong.
        """
        store.create_job({"id": "job-20261229T180000Z-cosmic-settings-candidate-1.12.0-33991c1",
                          "state": "running", "suite": "cosmic-settings", "host": "10.17.90.120",
                          "created": "2026-12-29T18:00:00+0000", "claimed": "2026-12-29T18:21:00+0000"})
        html = jobs(store)
        assert "2026-12-29T18:21:00+0000" in html, \
            "the claimed time is the one that answers 'how long has this been running'"
        assert "2026-12-29T18:00:00+0000" not in html, "the queued time is not the start time"
        assert "started (claimed)" in html, "the column says which of the two times it prints"
