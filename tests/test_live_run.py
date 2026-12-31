"""The live path: a suite in flight is visible while it is running, not only after it is collected.

Asked on 2026-12-29 what a QA engineer wants first: *"setting up a specific test on a specific machine and easily
being able to pick out the test they want from the list of running tests to monitor"*.  The hub had a queue state
word and a finished-runs archive, and nothing in between - because `run_command` buffered `lab-run.sh`'s output
until the suite finished, which threw away every line `watch_run.sh` printed while polling the box.

These pins hold three things:

* the streaming call returns the **same shape** as the buffered one and hands each line to its sink as it arrives;
* the store keeps that output bounded, dated by its own mtime, and says when a job has written nothing yet;
* the page shows a suite on a machine - the unit a reader picks out of the list - and never lets a silent watcher
  look like a failure.

No box and no ssh: the streaming pins run real local commands (`bash`), and the page pins read a store the hub
itself would have written.
"""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta, timezone

from hub import render, worker
from hub.store import Store


def test_streaming_hands_each_line_to_its_sink_as_it_arrives(tmp_path):
    seen: list[str] = []
    done = worker.run_command(["bash", "-c", "echo one; echo two; echo three"], on_line=seen.append)
    assert seen == ["one", "two", "three"], "the sink must see the lines in order, not one blob at the end"
    assert done["rc"] == 0 and "two" in done["output"]


def test_streaming_returns_the_same_shape_as_the_buffered_call(tmp_path):
    """A caller must not be able to tell the two paths apart by the dict they get back.

    Every existing call site reads `rc` and `output`; if the streaming path returned a different shape, a long run
    would fail at the point where it is most expensive to find out.
    """
    buffered = worker.run_command(["bash", "-c", "echo same"])
    streamed = worker.run_command(["bash", "-c", "echo same"], on_line=lambda line: None)
    assert set(buffered) == set(streamed)
    assert sorted(buffered) == sorted(streamed)


def test_streaming_merges_stderr_into_the_line_order_the_command_wrote(tmp_path):
    seen: list[str] = []
    done = worker.run_command(["bash", "-c", "echo out; echo oops >&2"], on_line=seen.append)
    assert seen == ["out", "oops"], "a watcher's error line arriving after the poll it belongs to is misleading"
    assert done["rc"] == 0


def test_a_sink_that_cannot_write_loses_the_run_to_nobody(tmp_path):
    """The page's storage failing is a hub fault, and it must not swallow the evidence or the exit code.

    Without this, a permissions problem on `jobs/` mid-run would turn into "the driver produced nothing", which is
    a claim about a suite the hub was watching.
    """
    def broken(line: str) -> None:
        raise OSError("disk gone")

    done = worker.run_command(["bash", "-c", "echo evidence"], on_line=broken)
    assert done["rc"] == 0
    assert "evidence" in done["output"]
    assert "live sink failed" in done["output"], "the loss has to be recorded where the output is kept"


def test_the_timeout_still_reports_124_like_the_buffered_path(tmp_path):
    seen: list[str] = []
    done = worker.run_command(["bash", "-c", "echo starting; sleep 30"], timeout=1, on_line=seen.append)
    assert done["rc"] == 124, "a caller that distinguishes a cap from a failure must not have to know the path"
    assert "timed out after 1s" in done["output"]
    assert seen == ["starting"], "the watcher's lines before the cap are still kept"


def test_the_store_keeps_one_live_log_per_job_and_its_last_word(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    store.create_job({"id": "job-20261229T200000Z-cosmic-settings-candidate-1.12.0-081599f",
                      "host": "10.17.91.235", "suite": "cosmic-settings", "state": "running"})
    store.append_live("job-20261229T200000Z-cosmic-settings-candidate-1.12.0-081599f",
                      "### watching 10.17.91.235; pointer before this watcher: none (read at watcher start)")
    for number in range(20):
        store.append_live("job-20261229T200000Z-cosmic-settings-candidate-1.12.0-081599f",
                          f"poll {number}: pytest=1 markers=2 resume=activating")
    read = store.read_live("job-20261229T200000Z-cosmic-settings-candidate-1.12.0-081599f", tail=5)
    assert read["count"] == 21 and len(read["lines"]) == 5
    assert read["lines"][-1] == "poll 19: pytest=1 markers=2 resume=activating"
    assert read["updated"], "the file's own mtime is the only honest answer to when the box last spoke"


def test_a_job_that_has_written_nothing_yet_says_so(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    store.create_job({"id": "job-empty", "host": "10.17.91.235", "suite": "cosmic-settings", "state": "queued"})
    read = store.read_live("job-empty")
    assert read["lines"] == [] and read["count"] == 0
    assert "no output yet" in read["note"], "an empty log is a fact about a job early in its life, not a silence"


def test_the_cap_is_written_into_the_log_rather_than_leaving_it_to_look_complete(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    for number in range(60):
        store.append_live("job-long", f"poll {number}: " + "x" * 40, keep=1000)
    text = store.live_log("job-long").read_text(encoding="utf-8")
    assert "earlier lines dropped" in text, "a truncated log that looks complete invites a wrong conclusion"
    assert "poll 59" in text, "the newest lines are the point of a live log"


def _in_flight(store: Store) -> dict:
    """One job as the store would hold it while a suite is running on a box.

    The stamps are the shapes the worker writes: `created`, `claimed` and a `run_name`; `started` is never
    written for a job, which is why the elapsed cell measures from `claimed`.  They are computed relative to the
    clock rather than hard-coded: a fixture in the future makes the elapsed cell say "the record's timestamp is
    in the future", which is true and would make this pin fail for a reason unrelated to what it tests.
    """
    from datetime import datetime, timedelta, timezone

    began = (datetime.now(timezone.utc) - timedelta(minutes=12)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    claimed = (datetime.now(timezone.utc) - timedelta(minutes=11, seconds=56)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    job = {"id": "job-20261229T200000Z-cosmic-settings-candidate-1.12.0-081599f",
           "host": "10.17.91.235", "suite": "cosmic-settings", "tests": '-k "sound_applications"',
           "state": "running", "build": "candidate", "created": began,
           "claimed": claimed, "run_name": "cosmic-2604-live1"}
    store.create_job(job)
    store.append_live(job["id"], "### watching 10.17.91.235; pointer before this watcher: none")
    store.append_live(job["id"], "poll 7: pytest=1 markers=2 resume=inactive")
    return job


def test_the_running_page_shows_a_suite_on_a_machine_with_its_watcher_lines(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    _in_flight(store)
    html = render.running(store)
    assert "10.17.91.235" in html and "cosmic-settings" in html, "the unit is a suite on a machine"
    assert "sound_applications" in html, "which tests it is running is part of picking the right one out"
    assert "poll 7: pytest=1" in html, "the watcher's own line, copied"
    assert "watch_run.sh" in html, "the page names where these words come from"
    assert "Nothing is in flight" not in html


def test_a_running_job_with_no_lines_yet_says_why_rather_than_showing_nothing(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    store.create_job({"id": "job-early", "host": "10.17.90.120", "suite": "system76-power", "state": "deploying",
                      "created": "2026-12-29T20:00:00+0000"})
    html = render.running(store)
    assert "no output yet" in html
    assert "legitimately has no lines yet" in html, "deploying before the watcher starts is a normal state"


def test_an_empty_running_page_says_so_in_words_and_offers_the_other_pages(tmp_path):
    store = Store(pathlib.Path(tmp_path) / "store")
    store.create_job({"id": "job-done", "host": "10.17.90.120", "suite": "system76-power", "state": "done",
                      "created": "2026-12-29T20:00:00+0000"})
    html = render.running(store)
    assert "Nothing is in flight" in html
    assert "/history" in html and "/jobs" in html
    assert "a suite someone started by hand on a box is invisible here" in html, \
        "the hub's queue is not the whole lab: a hand-launched run needs saying, or this page reads as all of it"


def test_only_a_page_with_something_in_flight_refreshes_itself(tmp_path):
    """Auto-refresh is for liveness, and an idle page that refreshes implies a liveness it has no evidence for."""
    store = Store(pathlib.Path(tmp_path) / "store")
    assert "http-equiv=refresh" not in render.running(store)
    _in_flight(store)
    assert "http-equiv=refresh" in render.running(store)


def test_the_elapsed_time_is_measured_from_the_stamp_the_store_writes(tmp_path):
    """`started` is never written for a job; measuring from it would report a queue wait as a run time."""
    store = Store(pathlib.Path(tmp_path) / "store")
    _in_flight(store)
    html = render.running(store)
    assert "since a worker took it" in html
    # Stamps relative to now: a hard-coded date turns into "the record's timestamp is in the future" the moment
    # the clock passes it, and a pin that fails for a reason unrelated to the rule teaches people to ignore pins.
    now = datetime.now(timezone.utc)
    stamp = lambda seconds: (now - timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    queued = {"id": "job-queued", "host": "10.17.90.120", "suite": "cosmic-settings", "state": "queued",
              "created": stamp(9 * 60)}
    cell = render._elapsed_cell(queued)
    assert "since it was queued" in cell and "9 min" in cell, cell
    taken = {"id": "job-running", "host": "10.17.90.120", "suite": "cosmic-settings", "state": "running",
             "created": stamp(40 * 60), "claimed": stamp(3 * 60)}
    assert "since a worker took it" in render._elapsed_cell(taken)
    assert "no timestamp" in render._elapsed_cell({"id": "job-no-stamp"})
    assert "unreadable stamp" in render._elapsed_cell({"id": "job-bad", "claimed": "yesterday-ish"})


def test_live_state_reaches_the_campaign_pages_rather_than_its_own_page(tmp_path):
    """The redesign retires `Running now` as a page: live state belongs to the campaign and the box (issue #1, 5.3).

    What this pin guarded is unchanged - a QA engineer has to be able to see what is in flight from the front door -
    and the new front door is the campaigns home.  A run in flight that **no** campaign claimed is the case no
    campaign page can show, so the campaigns home has to name it rather than leave the reader to conclude nothing is
    running.
    """
    from hub.theme import NAV

    assert ("/running", "Running now") not in NAV, \
        "a running page in the nav would be a second place live state lives, and the two would disagree"
    store = Store(pathlib.Path(tmp_path) / "store")
    store.create_job({"id": "job-in-flight", "state": "running", "host": "10.17.91.235",
                      "created": "2026-12-31T10:00:00+0000"})
    html = render.campaigns_home(store, checklists=pathlib.Path(__file__).resolve().parents[1] / "checklists")
    assert "no campaign claimed" in html, "an unclaimed run in flight has to be visible from the front door"
    assert "job-in-flight" not in html, "the home page names how many are in flight, not a job table"


def test_a_campaign_page_shows_its_own_job_and_its_watcher_lines(tmp_path):
    """Section 8's other half: the live state moves to the pages that own the job.

    The old page listed jobs by when they were started; a person watching *their pull request* wants the lines on
    the campaign they started, with the same wording the old page used - including the sentence that keeps an empty
    watcher output from reading as a dead run.
    """
    from hub import campaigns

    store = Store(pathlib.Path(tmp_path) / "store")
    record = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                    suite="cosmic-settings")
    job = _in_flight(store)
    store.update_job(job["id"], campaign=record["id"])
    html = render.campaign_page(store, record["id"])
    assert "watcher output" in html and "poll 7" in html, "the campaign page carries its own watcher lines"
    assert "http-equiv=refresh" in html, "and refreshes while the job is in flight"
    assert "no separate" not in html  # the page does not defer watching to another page


def test_a_box_page_shows_what_is_in_flight_on_it(tmp_path):
    """The box page is where "is this machine busy, and with what" gets answered, next to its runs."""
    store = Store(pathlib.Path(tmp_path) / "store")
    _in_flight(store)
    html = render.box(store, "10.17.91.235")
    assert "Requests for this box" in html
    assert "poll 7" in html, "the watcher lines for this box, on this box's page"
    assert "http-equiv=refresh" in html, "and it refreshes while something is running on it"
    html = render.box(store, "10.17.90.120")
    assert "never been asked to do anything on this box" in html
    assert "http-equiv=refresh" not in html, "an idle box's page does not refresh itself"
