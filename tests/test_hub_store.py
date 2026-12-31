"""The hub's store rules - the ones that keep a hub from being a machine that prints confident nonsense.

These are offline self-tests (no box, no desktop): they run anywhere, including the workstation, because what
they check is bookkeeping.  The thing they exist for is the failure mode a hub makes easy - **a page that looks
like a result**.  A run with no bundle, a status the manifest never said, a deselection counted as a failure to
run, or a password left in a job file are all invisible on the page and obvious here.
"""
from __future__ import annotations

import json
import os
import stat
import time

import pytest

from hub.store import (Store, host_allowed, parse_apt_policy, parse_version_commit,
                       version_evidence_text)

MANIFEST = {
    "run_id": "20261228T210445Z-e29b9d",
    "status": "unknown",
    "summary": {"passed": 3, "failed": 1, "skipped": 2, "unknown": 0, "not_run": 30, "deselected": 365},
    "tests": [
        {"id": "sound.volume", "status": "passed", "summary": "writes the sink",
         "tests": ["tests/cosmic-settings/test_sound_volume.py::one"], "evidence": []},
        {"id": "displays.rearrange", "status": "skipped", "summary": "area could not be bounded"},
    ],
}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


def write_manifest(store: Store, host: str, run_id: str, manifest: dict) -> None:
    path = store.run_dir(host, run_id) / "bundle" / "manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")


class TestRunsAreWhatTheirBundlesSay:
    def test_a_run_without_a_bundle_says_so_instead_of_looking_empty(self, store):
        store.save_run("10.17.91.235", "20261228T210445Z-e29b9d",
                       {"host": "10.17.91.235", "run_id": "20261228T210445Z-e29b9d",
                        "started": "2026-12-28T21:04:45+0000"})
        rows = store.runs()
        assert len(rows) == 1
        assert rows[0]["has_bundle"] is False, ("a collection failure must be a visible state; an empty table "
                                                "reads as 'the suite had nothing to say'")
        assert rows[0]["run_status"] == "unknown", "no bundle, no claimed status"

    def test_the_manifest_supplies_the_status_and_counts(self, store):
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "started": "2"})
        write_manifest(store, "h", "r1", MANIFEST)
        row = store.runs()[0]
        assert row["has_bundle"] is True
        assert row["run_status"] == "unknown", "the bundle's own status, chosen by the harness, not the hub"
        assert row["summary"]["not_run"] == 30
        assert row["items"] == 2

    def test_the_box_counts_come_from_runs_and_a_configured_box_is_a_row_without_one(self, store):
        """The numbers are still counted from runs; the *rows* now include boxes that have never run.

        Section 5.1.4 of the redesign: a box a person added but which has not reported is visible, with a state.  The
        counts still come from the runs, because nothing else can say what a box did.
        """
        for run_id, status in (("r1", "passed"), ("r2", "failed")):
            store.save_run("10.17.90.120", run_id, {"host": "10.17.90.120", "run_id": run_id,
                                                    "started": run_id})
            write_manifest(store, "10.17.90.120", run_id,
                           {"run_id": run_id, "status": status,
                            "summary": {"passed": 1 if status == "passed" else 0,
                                        "failed": 1 if status == "failed" else 0},
                            "tests": []})
        store.save_box({"host": "10.17.99.5", "user": "system76", "state": "ready",
                        "added": "2026-12-31T09:00:00+0000"})
        boxes = store.boxes()
        assert [box_["host"] for box_ in boxes] == ["10.17.90.120", "10.17.99.5"], "both boxes are rows"
        assert boxes[0]["runs"] == 2
        assert boxes[0]["last"] == "r2", "newest by the recorded start, and the start is what we stored"
        assert boxes[1]["runs"] == 0 and boxes[1]["state"] == "ready", \
            "a configured box with no runs is present, and says so, rather than being absent"


class TestVersionEvidence:
    def test_the_package_version_carries_the_commit(self):
        # The owner's example, verbatim: 1.12.0~1795559883~24.04~33991c1, commit suffix 33991c1.
        assert parse_version_commit("1.12.0~1795559883~24.04~33991c1") == "33991c1"

    def test_a_version_without_a_commit_answers_none(self):
        for version in ("1.12.0", "1.12.0-1", "1.12.0~24.04", "1.12.0~1795559883~24.04~nothex"):
            assert parse_version_commit(version) is None, (
                f"{version!r} has no commit in it; inventing one is how a hub becomes untrustworthy")

    def test_the_apt_policy_output_is_read_into_versions_and_commits(self):
        text = ("cosmic-settings:\n"
                "  Installed: 1.12.0~1795559883~24.04~33991c1\n"
                "  Candidate: 1.12.0~1795559883~24.04~33991c1\n"
                "  Version table:\n"
                " *** 1.12.0~1795559883~24.04~33991c1 500\n"
                "cosmic-comp:\n"
                "  Installed: (none)\n"
                "  Candidate: 1.1.0~1795000000~24.04~deadbee\n")
        parsed = parse_apt_policy(text)
        assert parsed["cosmic-settings"]["installed"] == "1.12.0~1795559883~24.04~33991c1"
        assert parsed["cosmic-settings"]["commit"] == "33991c1"
        assert parsed["cosmic-comp"]["installed"] is None, "(none) is not a version"
        assert parsed["cosmic-comp"]["commit"] == "deadbee", "the candidate tells us what WOULD be installed"
        assert "Version table" not in parsed

    def test_the_recorded_command_is_the_one_a_person_would_type(self):
        assert version_evidence_text().startswith("apt-cache policy cosmic-settings")


class TestJobsAndSecrets:
    def test_a_job_file_is_private_and_its_password_never_survives_the_listing(self, store):
        store.create_job({"id": "job-1", "state": "queued", "host": "10.17.91.235", "password": "not-a-real-key",
                          "created": "1"})
        path = store.root / "jobs" / "job-1.json"
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, ("a submitted password sits in this file until the "
                                                            "job finishes; group-readable is not acceptable")
        assert all("password" not in job for job in store.jobs())

    def test_the_secret_is_dropped_when_the_work_is_done(self, store):
        store.create_job({"id": "job-2", "state": "queued", "host": "10.17.91.235", "password": "p",
                          "created": "1"})
        store.drop_job_secret("job-2")
        assert "password" not in json.loads((store.root / "jobs" / "job-2.json").read_text())

    def test_only_one_job_is_claimed_at_a_time(self, store):
        # Two hub workers launching into one desktop is the interleaving disaster the local gates refuse
        # (bundles 9eb06e/9dfefd): the queue is single-consumer by construction.
        store.create_job({"id": "job-a", "state": "queued", "host": "h", "created": "1"})
        store.create_job({"id": "job-b", "state": "queued", "host": "h", "created": "2"})
        first = store.claim_next_job()
        assert first["id"] == "job-a", "oldest first"
        assert first["state"] == "running"
        assert store.claim_next_job() is None, "job-b stays queued while a job is running"

    def test_a_crashed_worker_does_not_wedge_the_queue(self, store):
        # The rule above needs a door out: a job left `running` when the hub process died would make every
        # later claim return None - a hub that looks idle and refuses all work, forever.
        store.create_job({"id": "job-c", "state": "queued", "host": "h", "password": "p", "created": "1"})
        assert store.claim_next_job()["id"] == "job-c"
        (store.root / "jobs" / "job-c.lock").touch()      # what a kill mid-claim leaves behind

        reopened = store.reconcile_orphans()
        assert reopened["abandoned"] == ["job-c"] and reopened["locks"] == ["job-c.lock"]
        record = json.loads((store.root / "jobs" / "job-c.json").read_text())
        assert record["state"] == "abandoned", ("the hub stopped knowing about this job; that is not a verdict "
                                                "on the product run, so it is not `failed`")
        assert "bundle" in record["error"], "the note has to point at the box's bundle, which IS the record"
        assert "password" not in record, "an abandoned job keeps no password either"

        store.create_job({"id": "job-d", "state": "queued", "host": "h", "created": "2"})
        assert store.claim_next_job()["id"] == "job-d", "after reconciling, the queue drains again"

    def test_an_unreadable_store_file_is_reported_not_silently_empty(self, store):
        path = store.root / "jobs" / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        assert store.job("broken")["_unreadable"], "a half-written or corrupt record must be visible"


class TestTheSubmitGate:
    @pytest.mark.parametrize("host,allowed", [
        ("10.17.91.235", True), ("10.17.4.9", True), ("qa-testing.local", False),
        ("lab-box-1.local", True), ("evil.example.com", False), ("127.0.0.1", False),
        ("10.18.0.5", False), ("", False), ("10.17.91.235; rm -rf /", False),
    ])
    def test_only_lab_addresses_can_be_submitted(self, host, allowed):
        assert host_allowed(host) is allowed, ("submitting is the one hub action that touches a machine, so "
                                               "the address space is the permission boundary")


class TestManualRegistry:
    def test_a_session_opens_records_and_closes(self, store):
        entry = {"id": "man-1", "box": "10.17.90.120", "operator": "me",
                 "items": ["touchpad.two_finger_click"], "started": "1", "state": "open",
                 "verdicts": {}, "notes": {}}
        store.create_manual(entry)
        store.update_manual("man-1", verdicts={"touchpad.two_finger_click": "works"},
                            notes={"touchpad.two_finger_click": "as expected"})
        store.update_manual("man-1", state="closed", ended="2")
        row = store.manuals()[0]
        assert row["state"] == "closed"
        assert row["verdicts"]["touchpad.two_finger_click"] == "works"

    def test_a_manual_entry_carries_versions_or_says_it_does_not(self, store):
        store.create_manual({"id": "man-2", "box": "h", "operator": "me", "items": [],
                             "started": "1", "state": "open"})
        entry = store.manual("man-2")
        assert "versions" not in entry, ("the evidence collector fills versions in; the page must be able to "
                                         "tell 'not collected yet' from 'collected and empty'")


class TestWitnessAnswers:
    """The manual entry's machine evidence has to survive its own formatting.

    Measured 2026-12-29 on 10.17.91.235: `session_type` came back as `"64 ## outputs 0 0"` because the
    query ended in `tr '\\n' ' '` - no newline - and the next marker arrived mid-line.  One command corrupted
    two answers, and the entry page displayed the muddle with full confidence.
    """

    def test_every_requested_key_returns_and_no_answer_eats_another_marker(self):
        import subprocess

        from hub.worker import WITNESS_QUERIES, parse_witness_answers, witness_script
        done = subprocess.run(["bash", "-c", witness_script()], capture_output=True, text=True, timeout=120)
        answers = parse_witness_answers(done.stdout)
        assert set(answers) == set(WITNESS_QUERIES), (
            f"a question lost an answer: {set(WITNESS_QUERIES) - set(answers)}")
        for name, answer in answers.items():
            assert "##" not in answer, f"{name} swallowed another marker: {answer!r}"
        assert answers["kernel"], "kernel is answerable on any Linux box; an empty one means the split broke"

    def test_a_leading_blank_before_a_marker_still_splits(self):
        from hub.worker import parse_witness_answers
        answers = parse_witness_answers("## kernel\n 6.17\n   ## outputs\n2\n")
        assert answers.get("outputs") == "2", ("a marker indented by a value that ate its newline is still "
                                               "a marker once stripped - the parser must not lose the key")
