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

import json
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


class TestAJobThatCollectedNothingIsNotFinished:
    """A run with no bundle is a refusal, whether or not anyone wrote down that it was one.

    Measured 2027-01-02, on the campaign job that had just succeeded in putting a candidate build on the 24.04 box
    (`job-20270102T003132Z-cosmic-settings-candidate-1.12.0-1a796a7`).  Two defects met in its record:

    * the run directory is made by `save_run`, and `versions.txt` was written with `Path.write_text` into
      `run_dir(host, run_id or "unidentified")` **before** that call, with a fallback name that differed from the
      record's own (`run_id or job["id"]`).  The driver named no new bundle, so the directory did not exist, the write
      raised `FileNotFoundError`, and the exception left `process_job` - taking with it the deploy step, the driver's
      streaming output, the box's version answers and its machine facts;
    * what the queue then stored was `error: "FileNotFoundError: [Errno 2] No such file or directory:
      '/srv/hub-store/wrangler/runs/10.17.90.120/unidentified/versions.txt'"`, which describes the hub's file
      handling rather than the lab.  The sentence a person could act on - *the driver named no new bundle* - was
      already written one line earlier in `process_job`, and was thrown away with everything else.

    The rule these pins hold: no bundle means no `done`, and the reason in the record is a sentence about the box.
    """

    def test_no_bundle_is_a_refusal_even_when_nobody_said_so(self, tmp_path):
        store = make_store(tmp_path)
        job_id = queued(store, note="")
        record_job_outcome(store, job_id, {"run_status": "unknown"})
        saved = store.job(job_id)
        assert saved["state"] == "failed", \
            f"a job that gathered nothing cannot read as finished: {saved['state']}"
        assert "no bundle" in (saved.get("error") or ""), saved

    def test_the_lab_sentence_survives_where_a_python_message_used_to_lands(self, tmp_path):
        """The exact shape `process_job` leaves for a driver that named no new bundle."""
        store = make_store(tmp_path)
        job_id = queued(store)
        sentence = ("the driver named no NEW bundle: a selection that matches nothing, or a launch that never "
                    "started, must not collect the bundle the pointer already held")
        record_job_outcome(store, job_id, {"run_status": "unknown", "error": "the driver named no new bundle",
                                           "note": sentence})
        saved = store.job(job_id)
        assert saved["state"] == "failed" and saved.get("run_id") is None, saved
        assert saved.get("note") == sentence, saved
        assert "FileNotFoundError" not in json.dumps(saved), \
            "the record must not quote the hub's own file handling as the reason a run stopped"

    def test_a_reprovision_job_keeps_the_ending_it_wrote_for_itself(self, tmp_path):
        """A reprovision outcome is an overlay answer, not a collected run: it must not be relabelled here.

        Both directions are pinned because the guard that protects it - `kind` - is a single field: if it goes, a
        successful plan either becomes `failed` for having no bundle, or loses its sentence to `status None`.
        """
        store = make_store(tmp_path)
        job_id = queued(store, kind="reprovision", plan="freshen",
                        note="reprovisioned 10.17.90.120: now running overlay @base")
        store.update_job(job_id, state="done")
        record_job_outcome(store, job_id, {"ok": True, "host": "10.17.90.120", "overlay": "@base"})
        saved = store.job(job_id)
        assert saved["state"] == "done", f"a job that did what the plan asked is not a refusal: {saved}"
        assert "now running overlay @base" in (saved.get("note") or ""), saved
        assert "status None" not in json.dumps(saved), saved


class TestRunFilesLandInTheDirectoryThatHoldsTheirRun:
    """`versions.txt` belongs inside the run's own directory, and that directory has to exist."""

    def test_writing_a_run_text_file_makes_the_run_directory_rather_than_assuming_it(self, tmp_path):
        store = make_store(tmp_path)
        path = store.save_run_text("10.17.90.120", "20270102T003132Z-27c654", "versions.txt",
                                   "cosmic-settings:\n  Installed: 1.12.0~1798480931~24.04~1a796a7\n")
        assert path == store.run_dir("10.17.90.120", "20270102T003132Z-27c654") / "versions.txt"
        assert path.exists() and "1a796a7" in path.read_text(encoding="utf-8")

    def test_the_text_and_the_record_of_a_run_share_one_name(self, tmp_path):
        """The crash also misfiled: the file went under `unidentified`, the record under the job id."""
        store = make_store(tmp_path)
        run_key = "job-20270102T003132Z-cosmic-settings-candidate-1.12.0-1a796a7"
        store.save_run("10.17.90.120", run_key, {"run_id": None, "host": "10.17.90.120"})
        store.save_run_text("10.17.90.120", run_key, "versions.txt", "cosmic-settings:\n")
        directory = store.run_dir("10.17.90.120", run_key)
        assert (directory / "meta.json").exists() and (directory / "versions.txt").exists(), \
            [str(p.relative_to(store.root)) for p in sorted(store.root.rglob("*"))]
        assert not (store.root / "runs" / "10-17-90-120" / "unidentified").exists(), \
            "a second, near-empty run directory named for a gap is not a run"
class TestTheQueueRowForAJobThatCollectedNothing:
    """What a refusal looks like in the table a person reads, not only in the store.

    The row already offers the recover control when a job named a run this store never received.  What it did not do
    was report anything the job had actually gathered, so a person looking at a refusal saw the state word and a form
    button, while the driver's own sentence about why nothing launched stayed in the log.
    """

    def test_the_row_for_a_bundle_less_job_says_what_came_back(self, tmp_path):
        from hub.render import _job_rows

        store = make_store(tmp_path)
        job_id = queued(store, state="failed", run_name="hub-1798849446-10-17-90-120",
                        error="the driver named no new bundle",
                        job_evidence={"steps": [], "driver_tail": "collecting\u2026\nlab-run: NO TESTS COLLECTED",
                                      "versions": {}, "versions_raw": "", "machine": {}, "link": {}})
        table = _job_rows([store.job(job_id)])
        assert "NO TESTS COLLECTED" in table, table[-600:]
        assert "ask the box what this job launched" in table, "the recovery control has to survive this addition"

    def test_a_row_for_a_run_that_was_collected_does_not_carry_the_driver_line(self, tmp_path):
        """The added line belongs to a job with no bundle; a collected run says enough by its own link."""
        from hub.render import _job_rows

        store = make_store(tmp_path)
        job_id = queued(store, state="done", run_id="20270102T003052Z-27c654",
                        job_evidence={"driver_tail": "lab-run: NO TESTS COLLECTED"})
        table = _job_rows([store.job(job_id)])
        assert "the driver&#39;s last line" not in table, table[-600:]


class TestAJobTheHubItselfBroke:
    """What a job record says when the hub, not the box, is what failed.

    The measured case is `job-20270102T003132Z-cosmic-settings-candidate-1.12.0-1a796a7`: the queue's `except` branch
    wrote `state` and `error` and nothing else, so the record read `note: null`, `finished: None`, and an error string
    quoting a path under `/srv/hub-store`.  Read back a week later, that is a fault on the box.
    """

    def test_a_crash_closes_the_job_with_a_time_and_a_lab_sentence(self, tmp_path):
        import hub.serve as serve

        store = make_store(tmp_path)
        job_id = queued(store)
        try:
            raise FileNotFoundError(2, "No such file or directory",
                                    "/srv/hub-store/wrangler/runs/10.17.90.120/unidentified/versions.txt")
        except FileNotFoundError as error:
            serve.record_crash_outcome(store, job_id, error)
        saved = store.job(job_id)
        assert saved["state"] == "failed", saved
        assert saved.get("finished"), f"a dead job with no finish time sorts in with live work: {saved}"
        assert saved["error"].startswith("FileNotFoundError:"), saved["error"]
        assert "not a verdict about the box" in (saved.get("note") or ""), saved.get("note")
        assert saved.get("run_id") is None, "a crash collected nothing; it must not name a run"

    def test_the_hub_message_and_the_lab_sentence_are_two_different_fields(self, tmp_path):
        """`error` is for whoever debugs the hub; `note` is what the page shows the lab.

        They used to be one field, which is why one of them was the file path.
        """
        import hub.serve as serve

        store = make_store(tmp_path)
        job_id = queued(store)
        try:
            raise RuntimeError("the queue tripped over its own paths")
        except RuntimeError as error:
            serve.record_crash_outcome(store, job_id, error)
        saved = store.job(job_id)
        assert saved["note"] != saved["error"], saved
        assert "hub-store" not in saved["note"], saved["note"]

    def test_the_traceback_is_kept_for_the_person_debugging_it(self, tmp_path):
        import hub.serve as serve

        store = make_store(tmp_path)
        job_id = queued(store)
        try:
            raise RuntimeError("boom")
        except RuntimeError as error:
            serve.record_crash_outcome(store, job_id, error)
        trace = str(store.job(job_id).get("crash_traceback") or "")
        assert "Traceback" in trace and "record_crash_outcome" not in trace.split("Traceback")[0], trace[:120]
        assert "RuntimeError: boom" in trace, trace[-200:]

    def test_a_crash_that_echoes_the_password_still_never_records_it(self, tmp_path):
        """The traceback is stored, so it goes through the same redaction as every other kept log.

        A box can echo its own passphrase - a verbose ssh, a command that prints its environment - and an exception
        message built from that output would otherwise land in a JSON file and be readable forever.
        """
        import hub.serve as serve

        store = make_store(tmp_path)
        secret = "not-a-real-lab-passphrase"
        job_id = queued(store, password=secret)
        try:
            raise RuntimeError(f"the box refused the password {secret} on stdin")
        except RuntimeError as error:
            serve.record_crash_outcome(store, job_id, error)
        blob = json.dumps(store.job(job_id))
        assert secret not in blob, "a crash record repeated the passphrase"
        assert "not recorded here" in blob, blob[:400]

    def test_a_note_the_worker_already_wrote_is_not_lost(self, tmp_path):
        """A crash usually happens after some work, and what was learned is the part worth keeping."""
        import hub.serve as serve

        store = make_store(tmp_path)
        job_id = queued(store, note="installed 1.12.0~1798480931~24.04~1a796a7 on the box")
        try:
            raise FileNotFoundError(2, "no such directory")
        except FileNotFoundError as error:
            serve.record_crash_outcome(store, job_id, error)
        note = str(store.job(job_id).get("note") or "")
        assert "installed 1.12.0~1798480931~24.04~1a796a7" in note, note
        assert "part-way through" in note, note

    def test_the_queue_loop_itself_closes_a_crashing_job_this_way(self, tmp_path):
        """The wiring, not just the helper: an edit that inlines the old two-field write is caught here."""
        import threading

        import hub.serve as serve

        store = make_store(tmp_path)
        job_id = queued(store, state="queued", password="not-a-real-lab-passphrase")

        class StubHub:
            def __init__(self):
                self.store = store
                self.repo = tmp_path
                self.working = False

        def exploding_process_job(_store, _repo, _job):
            # Set the stop flag before raising: the loop is supposed to survive one job crashing, and a stub that
            # never asks it to stop would sit in its 15s wait until this pin timed out.
            stop.set()
            raise FileNotFoundError(2, "No such file or directory",
                                    "/srv/hub-store/wrangler/runs/10.17.90.120/unidentified/versions.txt")

        stop = threading.Event()
        original = serve.process_job
        serve.process_job = exploding_process_job
        try:
            serve.worker_loop(StubHub(), stop)
        finally:
            serve.process_job = original

        saved = store.job(job_id)
        assert saved["state"] == "failed", saved
        assert saved.get("finished") and "not a verdict about the box" in (saved.get("note") or ""), saved
        assert "password" not in saved, "the loop's own secret cleanup has to survive this path"
        assert "FileNotFoundError" in (saved.get("error") or ""), saved
