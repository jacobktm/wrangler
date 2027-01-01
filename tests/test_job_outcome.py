"""What a finished job says about itself, and what the hub installs when it moves a box.

Both halves come from one live job, measured 2027-01-01: `job-20270101T214843Z-cosmic-settings-candidate-1.12.0-1a796a7`,
a campaign's candidate side started with the box-switch ticked.  Two defects were in its record:

* the box was asked to install `1.12.0~1798041764~24.04~93fdf5e` - the number on the Settings page - while the same job
  was judged against the campaign's archive answer `1.12.0~1798480931~24.04~1a796a7`.  An archives-resolved campaign
  could never pass its own box-switch, because the install and the judgment used different yardsticks;
* after that failure, `process_job` stored `state="failed"` with the two versions and the remedy, and the queue loop
  wrote `state="done"` with the note "build switch failed" over the top of it.  The queue showed a finished job, the
  job page quoted a fragment instead of the reason, and the campaign page showed no attempt at all.

Nothing here touches a box or the network: the recording step and the command the install would run are what is under
test, and the install is aimed at an address that has no box behind it, the way the existing install pins do.
"""
from __future__ import annotations

import re

from hub.serve import record_job_outcome
from hub.store import Store

#: A Settings-page declaration, deliberately **different** from the campaign's archive answer below, so a pin that
#: confuses the two cannot pass by coincidence.
DECLARED = {"defaults": {"targets": {"cosmic-settings": {
    "baseline": {"version": "1.12.0~1700000000~24.04~abcdef1", "commit": "abcdef1"},
    "candidate": {"version": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"}}}}}

#: What the archives said when the campaign was named, for the same suite and side.
FROM_ARCHIVES = {"version": "1.12.0~1798480931~24.04~1a796a7", "commit": "1a796a7"}


def make_store(tmp_path) -> Store:
    store = Store(str(tmp_path / "store"))
    store.save_config(dict(DECLARED))
    return store


def queued(store: Store, **changes) -> str:
    job = {"id": "job-20270101T214843Z-cosmic-settings-candidate-1.12.0-1a796a7", "state": "running",
           "host": "10.17.90.120", "user": "system76", "suite": "cosmic-settings", "build": "candidate",
           "campaign": "pop-os_cosmic-settings-testing-cosmic-settings-pr2333", "switch_build": True,
           "expected": dict(FROM_ARCHIVES), "expected_from": "archives"}
    job.update(changes)
    store.create_job(job)
    return job["id"]


def test_an_error_with_no_run_keeps_the_reason_the_worker_wrote(tmp_path):
    """The overwrite, pinned.

    The shape is exactly what `process_job` leaves behind for a refused run: state `failed`, and a note naming both
    versions and what to do next.  Recording the outcome must not replace that sentence with the internal error key.
    """
    store = make_store(tmp_path)
    job_id = queued(store)
    detail = ("the box could not be moved to the candidate build this suite is a claim about: cosmic-settings: "
              "a session is required and this box gave no start time for the running instance")
    store.update_job(job_id, state="failed", note=detail)

    record_job_outcome(store, job_id, {"error": "build switch failed", "build": {}, "switch": {}})

    saved = store.job(job_id)
    assert saved["state"] == "failed", \
        f"a job that produced no run must not read as finished: {saved['state']}"
    assert saved.get("note") == detail, "the reason a person can act on must survive the loop's own bookkeeping"
    assert saved.get("run_id") is None, "no run was collected, and the record must not imply one"


def test_a_refused_job_still_says_something_when_nobody_wrote_a_reason(tmp_path):
    """The other direction: an error with no note at all must not come out blank."""
    store = make_store(tmp_path)
    job_id = queued(store, note="")

    record_job_outcome(store, job_id, {"error": "deploy failed"})

    saved = store.job(job_id)
    assert saved["state"] == "failed"
    assert saved.get("note") == "deploy failed", "a failed job with an empty note is a dead end on the page"


def test_a_run_that_came_back_with_a_problem_is_done_and_names_the_problem(tmp_path):
    """A bundle exists, so the job is done - and "done" must not read as "clean"."""
    store = make_store(tmp_path)
    job_id = queued(store)

    record_job_outcome(store, job_id, {"run_id": "20270101T215300Z-1c2d3e", "run_status": "failed",
                                       "error": "deploy failed"})

    saved = store.job(job_id)
    assert saved["state"] == "done" and saved["run_id"] == "20270101T215300Z-1c2d3e"
    assert "status failed" in saved["note"] and "deploy failed" in saved["note"], saved["note"]


def test_the_queue_loop_itself_records_a_refusal_as_failed(tmp_path):
    """The wiring, not just the rule.

    A pin that imports `record_job_outcome` proves the rule exists; this one drives `worker_loop` with a stubbed
    `process_job` - the stub stands in for the ssh and the box - so an edit that inlines different bookkeeping back
    into the loop is caught.  Patching is done by hand rather than with a decorator, because this repository's offline
    runner calls test functions directly and would skip a decorator.
    """
    import threading

    import hub.serve as serve

    store = make_store(tmp_path)
    job_id = queued(store, state="queued")
    detail = "the box could not be moved to the candidate build this suite is a claim about: version mismatch"

    def pretending_process_job(_store, _repo, job):
        # What the real function leaves in the store before it returns: the state and the specific reason.
        _store.update_job(job["id"], state="failed", note=detail)
        stop.set()
        return {"error": "build switch failed", "build": {}, "switch": {}}

    class StubHub:
        def __init__(self):
            self.store = store
            self.repo = tmp_path
            self.working = False

    original = serve.process_job
    stop = threading.Event()
    serve.process_job = pretending_process_job
    try:
        serve.worker_loop(StubHub(), stop)
    finally:
        serve.process_job = original

    saved = store.job(job_id)
    assert saved["state"] == "failed", f"the loop put it back to {saved['state']!r}"
    assert saved.get("note") == detail, saved.get("note")


def test_a_clean_run_reads_as_its_status(tmp_path):
    store = make_store(tmp_path)
    job_id = queued(store)

    record_job_outcome(store, job_id, {"run_id": "20270101T215300Z-1c2d3e", "run_status": "passed"})

    saved = store.job(job_id)
    assert saved["state"] == "done" and saved["note"] == "status passed", saved


def test_the_box_move_installs_the_build_the_run_is_judged_against(tmp_path):
    """One resolution, so the install and the verdict answer the same question.

    The job carries the campaign's archive answer; the Settings page declares a different version for the same side.
    The command the hub sends the box must name the archive version, and must say where it came from.
    """
    from hub.worker import install_build

    store = make_store(tmp_path)
    job_id = queued(store)
    record = install_build(store, store.job(job_id), host="127.0.0.1", user="nobody-not-this-box",
                           suite="cosmic-settings", to_side="candidate",
                           expected=dict(FROM_ARCHIVES), expected_from="archives")

    assert record["wanted"] == FROM_ARCHIVES["version"], \
        f"the box was told to install {record['wanted']!r}, not the build this run is a claim about"
    assert FROM_ARCHIVES["version"] in record["command"], record["command"]
    assert record.get("expected_from") == "archives", \
        "the record has to say where the version came from, or a reader cannot tell which promise was kept"


def test_a_job_with_no_answer_of_its_own_falls_back_to_the_declaration(tmp_path):
    """Every run that is not campaign-resolved is still judged, and installed, against the Settings page."""
    from hub.worker import install_build

    store = make_store(tmp_path)
    job_id = queued(store, expected=None, expected_from=None, campaign=None)
    declared = DECLARED["defaults"]["targets"]["cosmic-settings"]["candidate"]["version"]

    record = install_build(store, store.job(job_id), host="127.0.0.1", user="nobody-not-this-box",
                           suite="cosmic-settings", to_side="candidate")

    assert record["wanted"] == declared, record["wanted"]
    assert record.get("expected_from") == "settings", record.get("expected_from")


def test_the_job_table_shows_the_sentence_rather_than_the_internal_key(tmp_path):
    """The page half of the same defect.

    The store keeps two fields for one failure: `error`, a short key, and `note`, a sentence.  The campaign page
    measured 2027-01-01 printed "build switch failed" - the key - while the sentence naming both versions and the
    remedy sat one field away, unread.  And when only the key exists (an abandoned job), it still has to appear.
    """
    from hub.render import _job_rows

    detail = ("the box could not be moved to the candidate build this suite is a claim about: cosmic-settings: "
              "the display is held by cosmic-greeter and system76 has no session on any seat")
    table = _job_rows([
        {"id": "job-20270101T214843Z-cosmic-settings-candidate-1.12.0-1a796a7", "state": "failed",
         "host": "10.17.90.120", "suite": "cosmic-settings", "created": "2027-01-01T21:48:43+0000",
         "error": "build switch failed", "note": detail},
        {"id": "job-20261229T150657Z-cosmic-settings-candidate", "state": "abandoned", "host": "10.17.91.235",
         "suite": "cosmic-settings", "created": "2026-12-29T15:06:57+0000",
         "error": "the hub restarted while this job was running", "note": ""},
    ])
    plain = re.sub(r"<[^>]+>", " ", table)
    assert "the display is held by cosmic-greeter" in plain, plain[:400]
    assert "build switch failed" not in plain, \
        "the key was printed where the sentence belongs"
    assert "the hub restarted while this job was running" in plain, \
        "a job whose only reason is the key must not come back blank"


def test_the_two_sources_are_actually_different_in_this_fixture(tmp_path):
    """Keeps the pin above from passing because both sides happen to agree."""
    declared = DECLARED["defaults"]["targets"]["cosmic-settings"]["candidate"]["version"]
    assert declared != FROM_ARCHIVES["version"], "the fixture stopped testing anything"
