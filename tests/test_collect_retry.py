"""A collect that the box's teardown interrupts is retried, and a bundle that still arrives incomplete says so.

Measured on the deployed hub, run `20261229T102735Z-95c21f` (2026-12-29): the box rebooted as its own teardown
in the middle of the collect, and the store's copy of that bundle is a set of **empty directories** -

    collect rc=255: rsync: connection unexpectedly closed (24417 bytes received so far) [receiver]
    log     rc=255: Connection reset by 10.17.90.120 port 22

- while the run page quoted the box's own report, including "Artifacts (9): items/cosmic_settings.session/…"
  whose files are not in this store.  A reader following those names finds nothing.  So the hub now (a) tries
  the pull again instead of accepting the first torn transfer, and (b) states the gap at the top of the page
  where the artifact names are about to be read, instead of leaving it to be discovered in a folder listing.
"""
from __future__ import annotations

import json

from hub.render import run as run_page
from hub.store import Store
from hub.worker import pull_bundle

HOST = "10.17.90.120"
RUN = "20261229T102735Z-95c21f"


class TestThePullIsRetriedNotAcceptedOnce:
    def test_a_torn_first_attempt_is_tried_again(self):
        calls, sleeps = [], []

        def fake_rsync(argv, **kwargs):
            calls.append(argv)
            return {"rc": 255 if len(calls) == 1 else 0, "output": "connection unexpectedly closed"}

        steps, rc = pull_bundle(fake_rsync, source="box:gui-testing/artifacts/x/", dest="/tmp/dest/",
                                options=None, env={}, sleep=sleeps.append)
        assert rc == 0, f"the second attempt lands; a torn transfer is not the end of the collect ({steps})"
        assert len(calls) == 2, "the retry re-ran rsync rather than trusting the first answer"
        assert [step["step"] for step in steps] == ["collect 1", "collect 2"], \
            "every attempt is recorded - a retry nobody logged is a hub action nobody can audit"
        assert steps[0]["rc"] == 255, "the failed attempt keeps its own exit code in the record"
        assert sleeps == [20], "it waits past a reboot between attempts, and not after a success"

    def test_a_box_that_stays_gone_leaves_the_fact_behind(self):
        calls, sleeps = [], []

        def fake_rsync(argv, **kwargs):
            calls.append(argv)
            return {"rc": 255, "output": "connection reset by peer"}

        steps, rc = pull_bundle(fake_rsync, source="box:gui-testing/artifacts/x/", dest="/tmp/dest/",
                                options=None, env={}, sleep=sleeps.append)
        assert rc == 255 and len(calls) == 3, "three tries, then the hub stops and says so"
        assert all(step["rc"] == 255 for step in steps)
        assert sleeps == [20, 40], "the spacing grows, because a box that is rebooting needs a moment"

    def test_the_command_crosses_the_same_link_as_the_rest_of_the_job(self):
        seen = []

        def fake_rsync(argv, **kwargs):
            seen.append(argv)
            return {"rc": 0, "output": ""}

        pull_bundle(fake_rsync, source="box:gui-testing/artifacts/x/", dest="/tmp/dest/",
                    options=["-b", "10.17.90.225"], env={}, sleep=lambda _s: None)
        assert "-e" in seen[0] and "10.17.90.225" in seen[0][seen[0].index("-e") + 1], \
            "a 60 MB bundle must not silently fall back to the wireless link"


def _store_with(tmp_path, steps):
    store = Store(tmp_path / "store")
    store.save_run(HOST, RUN, {
        "run_id": RUN, "host": HOST, "suite": "cosmic-settings", "run_status": "failed",
        "submitted_by_job": "job-20261229T102123Z", "steps": steps,
    })
    bundle = store.run_dir(HOST, RUN) / "bundle"
    (bundle / "items" / "added.sound_apps_streams_visible" / "verify").mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps({
        "run_id": RUN, "status": "failed", "summary": {"passed": 12, "failed": 1},
        "tests": [{"id": "added.sound_apps_streams_visible", "status": "failed",
                   "summary": "AttributeError: 'float' object has no attribute 'get'", "evidence": []}],
    }), encoding="utf-8")
    (bundle / "test_report.txt").write_text(
        "TEST RESULT REPORT\nRun ID: %s\nRun status: failed\n\nPytest results:\n"
        "  [FAILED] tests/cosmic-settings/test_sound_applications.py::"
        "test_streams_appear_on_the_applications_subpage\n" % RUN, encoding="utf-8")
    return store


CLEAN = [{"step": "collect 1", "rc": 0, "tail": "Number of regular files transferred: 412"}]
TORN = [{"step": "collect 1", "rc": 255, "tail": "rsync: connection unexpectedly closed (24417 bytes)"},
        {"step": "collect 2", "rc": 255, "tail": "rsync: connection unexpectedly closed (24417 bytes)"},
        {"step": "collect 3", "rc": 255, "tail": "rsync: connection unexpectedly closed (24417 bytes)"}]


class TestAnIncompleteBundleSaysSoWhereItWillBeRead:
    def test_a_torn_collect_puts_the_warning_on_the_run_page(self, tmp_path):
        html = run_page(_store_with(tmp_path, TORN), HOST, RUN)
        assert "incomplete" in html.lower(), \
            "the store holds empty directories for this run; the page must not read like a full bundle"
        assert "rc255" in html or "rc 255" in html, "the warning names the exit codes it is talking about"
        assert "job-20261229T102123Z" in html, \
            "and it points at the job whose recover action can try the pull again while the box still has it"

    def test_a_clean_collect_does_not_cry_incomplete(self, tmp_path):
        html = run_page(_store_with(tmp_path, CLEAN), HOST, RUN)
        assert "This bundle is incomplete" not in html, \
            "a run that arrived whole is not labelled damaged - the warning has to mean something"

    def test_the_hub_still_labels_its_own_steps_as_hubs(self, tmp_path):
        """The run page's own rule: a hub failure is never a statement about the software under test."""
        html = run_page(_store_with(tmp_path, TORN), HOST, RUN)
        assert "never a result about the software under test" in html
