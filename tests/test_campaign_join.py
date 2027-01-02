"""A collected run has to join the campaign that asked for it.

Measured 2027-01-02 on the live hub, campaign `pop-os_cosmic-settings-testing-cosmic-settings-pr2333`:

```
candidate_runs   0
baseline         {'source': 'requested'}      # a placeholder, not a run
requested_runs   6
job-20270101T214843Z…  done        run_id=None
job-20270101T220722Z…  failed      run_id=None
job-20270102T000631Z…  failed      run_id=None
job-20270102T001734Z…  failed      run_id=None
job-20270102T002406Z…  abandoned   run_id=None
job-20270102T003132Z…  failed      run_id=None
```

So the campaign has never had a candidate side, and two separate defects keep it that way.  One is the `done` job with
no bundle, which is the queue's own bookkeeping and is fixed and pinned in `tests/test_job_outcome.py`.  The other is
this file's subject: `hub.campaigns.add_candidate` - the function that appends a run to `candidate_runs`, which *is*
the campaign's candidate side - has no caller anywhere in the hub.  Its sibling `choose_baseline` is wired to two
routes, so the baseline half can be filled by hand while the candidate half stays empty no matter how many runs are
collected.  The store's 11 older runs on that box all carry `campaign=None`, and the collect path that writes
`meta["campaign"]` never passes the run to the campaign.

Criteria 5 (compare two runs per checkbox), 10 (a newer candidate supersedes the one that found the regression) and
the manual-session gate all read that side, and each was pinned only against a campaign hand-populated in the fixture,
which is why none of them noticed.  The join now happens in the collect path and in the recovery path.  The baseline is
deliberately not auto-filled: which run is the baseline is a person's choice on the campaign page - `choose_baseline`
rejects runs measured against a different checklist revision precisely because that choice has to be deliberate.

The wiring pins at the bottom drive the two call sites by reading their source, following the precedent in
`tests/test_hub_config.py`.  They prove the call is there; they do not prove a run joins on a live box, which is what
the next campaign run has to show.

A second defect, found in this change's own first version: the join was called **before** `store.save_run`, and
`campaigns.add_candidate` asks the store what the run is, so a live run would have been refused with "that run tested
no suite".  The pins above did not catch it - their fixture saved the run record before calling the join, so they were
describing a record the collect path never builds.  `TestTheOrderTheRunIsSaved` pins the ordering now, and the lesson
is in the fixture: a setup that produces the state a path is supposed to produce hides exactly the defect that path
has.

A third thing, found by asking what a *recovered* run may claim.  Its build answer is read when the bundle is pulled,
not before the suite ran, so `matched` there means "this box reports this version now" and nothing more.  The class
`TestARecoveredRunsBuildClaim` pins the marking and the refusal that follows from it, and
`TestTheCampaignTreatsAPostRunAnswerAsUnsettled` pins that the campaign says its counts are not a release answer on
that strength.  Each has its control - the same versions, answered before the run, are accepted - because a refusal
with no control is a refusal that can pass for any reason at all.
"""
from __future__ import annotations

import inspect
import json

import pytest

from hub import campaigns, manual, worker
from hub import serve
from hub import vocabulary as words
from hub.render import campaign_page, run as run_page
from hub.store import Store

IDENT = "pop-os_cosmic-settings-testing-cosmic-settings-pr2333"
HOST = "10.17.90.120"
RUN = "20270102T003052Z-27c654"
JOB = "job-20270102T002406Z-cosmic-settings-candidate-1.12.0-1a796a7"
#: Both versions as the archives resolved them for this campaign (measured in the live campaign record), because the
#: build answer a recovered run is judged against is a version string, not a description.
BASELINE_VERSION = "1.12.0~1798041764~24.04~93fdf5e"
CANDIDATE_VERSION = "1.12.0~1798480931~24.04~1a796a7"

#: A checklist for the comparison calls to be built against: one checkbox is enough to make a row, and a row is what
#: the campaign's state and counts are computed from.
MANIFEST = {"items": [
    {"n": 1, "slug": "power", "checkbox": "Power profiles change.", "section": "Power", "subsection": "",
     "upstream": True, "items": ["power.mode"], "observed": [], "mode": "automated", "depth": 0, "parent": ""},
]}


def campaign_store(tmp_path) -> Store:
    """A campaign as the hub stores one after the confirm step: expectation resolved, no runs yet."""
    store = Store(str(tmp_path / "store"))
    store.save_campaign({
        "id": IDENT, "suite": "cosmic-settings", "package": "cosmic-settings", "created": "2027-01-01T21:31:34+0000",
        "baseline": None, "candidate_runs": [], "failed_runs": [], "events": [],
        "expectation": {"box": HOST, "suite": "cosmic-settings", "branch": "testing-cosmic-settings-pr2333",
                        "baseline": {"ok": True, "version": BASELINE_VERSION, "commit": "93fdf5e",
                                     "archive": "release"},
                        "candidate": {"ok": True, "version": CANDIDATE_VERSION, "commit": "1a796a7",
                                      "archive": "staging", "branch": "testing-cosmic-settings-pr2333"}}})
    return store


def with_bundle(store: Store, run_id: str = RUN, suite: str = "cosmic-settings") -> str:
    """A run record plus the bundle that makes it a run rather than a launch."""
    store.save_run(HOST, run_id, {"run_id": run_id, "host": HOST, "suite": suite,
                                  "started": "2027-01-02T00:30:52+0000",
                                  "checklist": {"digest": "4d2f"}, "run_status": "finished"})
    bundle = store.run_dir(HOST, run_id) / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps(
        {"status": "finished", "metadata": {"suite": suite}, "items": [], "summary": {}}), encoding="utf-8")
    return run_id


def asked(*, build: str = "candidate", campaign: str = IDENT) -> dict:
    """The job as the live hub stores it, fields for fields.

    `expected` and `expected_from` are not decoration: they are what the abandoned campaign job carried
    (`expected={'version': '1.12.0~1798480931~24.04~1a796a7', 'commit': '1a796a7'}`, `expected_from=archives`), and a
    job without them is a different animal - the build check falls back to the Settings declaration and answers
    `not declared`.  A fixture that left them out would test a job this campaign never started.
    """
    version = CANDIDATE_VERSION if build == "candidate" else BASELINE_VERSION
    commit = "1a796a7" if build == "candidate" else "93fdf5e"
    return {"id": JOB, "host": HOST, "user": "system76", "suite": "cosmic-settings", "build": build,
            "campaign": campaign, "expected": {"version": version, "commit": commit}, "expected_from": "archives"}


class TestACollectedRunJoinsItsCampaign:
    def test_the_candidate_side_is_the_run_that_arrived(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        outcome = worker.join_campaign(store, asked(), {"run_id": RUN})
        assert outcome["joined"] is True, outcome
        assert [run["run_id"] for run in store.campaign(IDENT)["candidate_runs"]] == [RUN], outcome
        assert campaigns.sides(store, IDENT)["candidate"]["run_id"] == RUN, "the side a page reads is the point"

    def test_the_comparison_gate_opens_once_the_side_exists(self, tmp_path):
        """Criterion 5's refusal, before and after: it is the same call either way."""
        store = campaign_store(tmp_path)
        with_bundle(store)
        before = campaigns.compare_runs(store, store.campaign(IDENT)["baseline"],
                                        campaigns.sides(store, IDENT)["candidate"], {})
        assert before["rows"] == [] and "both sides need a bundle" in before["reason"], before
        worker.join_campaign(store, asked(), {"run_id": RUN})
        candidate = campaigns.sides(store, IDENT)["candidate"]
        assert candidate and candidate["has_bundle"], candidate

    def test_a_hand_verdict_stops_being_refused(self, tmp_path):
        """The manual-session gate, in both directions, because this is what blocked that feature.

        `manual.recordable` refuses a session on a side with no measured run, and it was right to: a verdict filed
        against a run the hub cannot read joins nothing.  What was wrong was that no side ever had a run.
        """
        store = campaign_store(tmp_path)
        with_bundle(store)
        refused = manual.recordable(store, IDENT, "candidate")
        assert refused["ok"] is False and "no run on that side" in refused["reason"], refused
        worker.join_campaign(store, asked(), {"run_id": RUN})
        allowed = manual.recordable(store, IDENT, "candidate")
        assert allowed["ok"] is True, allowed

    def test_a_newer_candidate_supersedes_without_losing_the_one_that_found_it(self, tmp_path):
        """Criterion 10: the branch is the same, the commit changes, the campaign keeps both runs."""
        store = campaign_store(tmp_path)
        older, newer = "20270102T003052Z-27c654", "20270102T014400Z-88ab12"
        with_bundle(store, older)
        with_bundle(store, newer)
        worker.join_campaign(store, asked(), {"run_id": older})
        worker.join_campaign(store, asked(), {"run_id": newer})
        sides = campaigns.sides(store, IDENT)
        assert sides["candidate"]["run_id"] == newer, sides
        assert [run["run_id"] for run in sides["history"]] == [older], sides


class TestWhatDoesNotJoin:
    def test_the_baseline_is_a_choice_and_not_whichever_run_arrived_first(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        outcome = worker.join_campaign(store, asked(build="baseline"), {"run_id": RUN})
        assert outcome["joined"] is False, outcome
        assert "chosen on the campaign page" in outcome["reason"], outcome
        assert outcome.get("next", "").startswith("/campaigns/"), outcome
        assert store.campaign(IDENT)["candidate_runs"] == [], "a baseline run must not land in the candidate column"

    def test_a_run_nobody_asked_for_says_so(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        outcome = worker.join_campaign(store, asked(campaign=""), {"run_id": RUN})
        assert outcome["joined"] is False and "not asked for by a campaign" in outcome["reason"], outcome

    def test_a_run_with_no_bundle_here_is_not_joined(self, tmp_path):
        store = campaign_store(tmp_path)
        outcome = worker.join_campaign(store, asked(), {"run_id": ""})
        assert outcome["joined"] is False and "no bundle" in outcome["reason"], outcome

    def test_a_run_of_another_suite_carries_the_campaigns_own_refusal(self, tmp_path):
        """The reason is not rewritten on the way past: the campaign's sentence is the one worth reading."""
        store = campaign_store(tmp_path)
        with_bundle(store, suite="system76-power")
        outcome = worker.join_campaign(store, asked(), {"run_id": RUN})
        assert outcome["joined"] is False, outcome
        assert "system76-power" in outcome["reason"] and "cosmic-settings" in outcome["reason"], outcome


class TestTheRunSaysWhatHappened:
    def test_the_run_page_shows_the_refusal_with_its_reason(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        meta_join = worker.join_campaign(store, asked(build="baseline"), {"run_id": RUN})
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "campaign_join": meta_join})
        page = run_page(store, HOST, RUN)
        assert "did not join a campaign" in page, page[-800:]
        assert "chosen on the campaign page" in page, page[-800:]

    def test_the_run_page_shows_a_join_by_name(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        meta_join = worker.join_campaign(store, asked(), {"run_id": RUN})
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "campaign_join": meta_join})
        page = run_page(store, HOST, RUN)
        assert f"joined <a href=\"/campaigns/{IDENT}\">" in page, page[-800:]
        assert "1 candidate run(s)" in page, page[-800:]


class TestACampaignHoldsItsFailedCollections:
    """Section 5.3: a run that failed to collect belongs to the campaign that was waiting for it.

    `campaigns.record_failure` was written for that, and nothing called it.  Measured 2027-01-02 on the live hub,
    campaign `pop-os_cosmic-settings-testing-cosmic-settings-pr2333`: six jobs, four of them `failed`, and
    `failed_runs: 0`.  So the campaign page's banner ("N run(s) on this campaign failed to collect"), its
    "waiting on a retry or a decision" note and its `error` state were all unreachable, and a campaign that had been
    failing six times looked exactly like a campaign nobody had ever started a run for.
    """

    def campaign_job(self, tmp_path, **job_overrides) -> tuple[Store, dict]:
        store = campaign_store(tmp_path)
        job = {**asked(), **job_overrides}
        store.create_job(job)
        return store, job

    def test_a_job_with_no_bundle_is_a_failure_the_campaign_can_see(self, tmp_path):
        from hub import serve

        store, job = self.campaign_job(tmp_path)
        serve.record_job_outcome(store, job["id"], {"run_id": None, "error": "the box refused the install"})
        record = store.campaign(IDENT)
        assert len(record["failed_runs"]) == 1, record
        assert record["failed_runs"][0]["host"] == HOST, record
        assert "refused the install" in record["failed_runs"][0]["reason"], record
        assert any("failed to collect" in event["text"] for event in record["events"]), record["events"][-2:]

    def test_the_campaign_stops_reading_as_untouched(self, tmp_path):
        """The state is the point: an empty campaign and a failing campaign are different facts."""
        from hub import serve

        store, job = self.campaign_job(tmp_path)
        before = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        assert before["state"] != words.CAMPAIGN_ERROR, before
        assert before["status_note"] != "", before
        serve.record_job_outcome(store, job["id"], {"run_id": None, "error": "the box refused the install"})
        answer = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        assert answer["failures"] and answer["state"] == words.CAMPAIGN_ERROR, answer["status_note"]
        assert "waiting on a retry or a decision" in answer["status_note"], answer["status_note"]

    def test_a_hub_side_crash_is_a_failure_the_campaign_can_see_too(self, tmp_path):
        """The worker's own `except` path: the run is not coming, and the campaign is the place to say so."""
        from hub import serve

        store, job = self.campaign_job(tmp_path)
        with pytest.raises(RuntimeError):
            raise RuntimeError("the hub's collect raised")
        serve.record_crash_outcome(store, job["id"], RuntimeError("the hub's collect raised"))
        record = store.campaign(IDENT)
        assert len(record["failed_runs"]) == 1, record
        assert "stopped part-way through" in record["failed_runs"][0]["reason"], record["failed_runs"][0]

    def test_a_run_that_arrives_supersedes_the_failure(self, tmp_path):
        """The retry path, and the event that says the failure was superseded - one sentence, one place."""
        from hub import serve

        store, job = self.campaign_job(tmp_path)
        serve.record_job_outcome(store, job["id"], {"run_id": None, "error": "the box refused the install"})
        assert len(store.campaign(IDENT)["failed_runs"]) == 1
        with_bundle(store)
        worker.store_run_and_join(store, asked(), {"run_id": RUN, "host": HOST, "suite": "cosmic-settings",
                                                  "started": "2027-01-02T00:30:52+0000",
                                                  "checklist": {"digest": "4d2f"}})
        record = store.campaign(IDENT)
        assert record["failed_runs"] == [], record
        assert any("ended by a later run on that box" in event["text"] for event in record["events"]), record["events"][-2:]

    def test_a_job_nobody_asked_for_records_nothing(self, tmp_path):
        """No campaign, no campaign failure: the absence is recorded on the job, which is where it belongs."""
        from hub import serve

        store = campaign_store(tmp_path)
        job = {**asked(campaign=""), "id": "job-no-campaign-1"}
        store.create_job(job)
        serve.record_job_outcome(store, job["id"], {"run_id": None, "error": "the box was busy"})
        assert store.campaign(IDENT)["failed_runs"] == [], store.campaign(IDENT)
        assert store.job(job["id"])["state"] == "failed", store.job(job["id"])

    def test_the_clear_is_a_decision_a_person_can_actually_make(self, tmp_path):
        """The `or a decision` half of the note needs a control, or the campaign is stuck in error forever.

        A box that is retired will never produce the superseding run, so without this the campaign's `error` state -
        which is the state the campaigns home sorts first - is permanent.
        """
        from hub import serve

        store, job = self.campaign_job(tmp_path)
        serve.record_job_outcome(store, job["id"], {"run_id": None, "error": "the box was retired"})
        assert campaigns.campaign_comparison(store, IDENT, MANIFEST)["state"] == words.CAMPAIGN_ERROR
        page = campaign_page(store, IDENT)
        assert "clear-failure" in page, page[-900:]
        outcome = campaigns.clear_failure(store, IDENT, host=HOST)
        assert outcome["failed_runs"] == [], outcome
        assert any("ended by a decision on this page" in event["text"] for event in outcome["events"]), outcome["events"][-2:]
        assert campaigns.campaign_comparison(store, IDENT, MANIFEST)["state"] != words.CAMPAIGN_ERROR


class TestTheOrderTheRunIsSaved:
    """The run has to be *in the store* before the campaign can be told about it.

    `campaigns.add_candidate` asks the store what the run is - `run_brief` reads `meta.json` - so a join attempted
    before the record exists is refused with a sentence about the run's suite that is not true of it.  The first
    version of this fix joined first, and none of the pins above noticed: their fixture had saved the record before
    calling the join, so they were answering about a record the collect path never builds.  That is the same class of
    blind spot as the missing caller this change is about, one level down, which is why these pins drive the ordering
    and not only the rule.
    """

    def bundle_only(self, store: Store) -> None:
        """The state the collect tail is really in: the bundle is on disk, the record is not."""
        bundle = store.run_dir(HOST, RUN) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps(
            {"status": "finished", "metadata": {"suite": "cosmic-settings"}, "items": [], "summary": {}}),
            encoding="utf-8")

    def test_a_run_that_is_not_in_the_store_yet_cannot_be_added_to_a_campaign(self, tmp_path):
        store = campaign_store(tmp_path)
        self.bundle_only(store)
        outcome = worker.join_campaign(store, asked(), {"run_id": RUN})
        assert outcome["joined"] is False, outcome
        assert "no suite" in outcome["reason"], \
            "the refusal a premature join produces, quoted so the ordering pin below means something"

    def test_saving_then_joining_uses_the_same_bundle_and_succeeds(self, tmp_path):
        store = campaign_store(tmp_path)
        self.bundle_only(store)
        meta = {"run_id": RUN, "host": HOST, "suite": "cosmic-settings",
                "started": "2027-01-02T00:30:52+0000", "checklist": {"digest": "4d2f"}, "run_status": "finished"}
        worker.store_run_and_join(store, asked(), meta)
        assert [run["run_id"] for run in store.campaign(IDENT)["candidate_runs"]] == [RUN], meta["campaign_join"]
        assert meta["campaign_join"]["joined"] is True, meta["campaign_join"]
        assert store.read_meta(HOST, RUN)["campaign_join"]["joined"] is True, "the answer has to be on disk"

    def test_the_revision_the_campaign_records_is_the_one_on_the_run(self, tmp_path):
        """The join is what makes a run a claim about a checklist, so the digest has to travel through it."""
        store = campaign_store(tmp_path)
        self.bundle_only(store)
        worker.store_run_and_join(store, asked(), {"run_id": RUN, "host": HOST, "suite": "cosmic-settings",
                                                   "started": "2027-01-02T00:30:52+0000",
                                                   "checklist": {"digest": "4d2f"}})
        brief = store.campaign(IDENT)["candidate_runs"][0]
        assert brief["checklist_digest"] == "4d2f", brief
        assert brief["suite"] == "cosmic-settings" and brief["has_bundle"], brief


class TestARecoveredRunsBuildClaim:
    """A recovered bundle's build answer is a different kind of evidence, and has to look different.

    The normal path asks the box what it is running *before* the suite starts, so `matched` means the verdicts on this
    run were measured on the build the campaign is about.  A recovered run's answer is read when the bundle is pulled -
    hours later, and after any number of installs - so the same word would mean something weaker.  Both halves are
    pinned: the marking, and the refusal that follows from it, with the control that shows the refusal is not vacuous.
    """

    def candidate_answer(self) -> dict:
        """The box's own `apt-cache policy` answer, as the recovery parses it, naming the candidate it was asked for."""
        return {"cosmic-settings": {"installed": CANDIDATE_VERSION, "candidate": CANDIDATE_VERSION,
                                    "commit": "1a796a7"}}

    def test_the_claim_says_when_it_was_read(self, tmp_path):
        store = campaign_store(tmp_path)
        claim = worker.recovered_build(asked(), store, evidence=("policy answer", self.candidate_answer()))
        assert claim["verdict"] == "matched", claim
        assert claim["measured"] == "after the run, when the bundle was recovered", claim
        assert "not what the suite ran on" in claim["note"], claim

    def test_the_campaign_record_carries_that_qualifier(self, tmp_path):
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "build": worker.recovered_build(
            asked(), store, evidence=("policy answer", self.candidate_answer()))})
        assert campaigns.run_brief(store, HOST, RUN)["build_measured"].startswith("after the run"), \
            store.read_meta(HOST, RUN)["build"]

    def test_a_recovered_run_is_refused_as_the_baseline_even_when_the_versions_agree(self, tmp_path):
        """The point of the marking: `matched` from a post-run read cannot make a side of a comparison."""
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "build": worker.recovered_build(
            asked(), store, evidence=("policy answer", self.candidate_answer()))})
        outcome = campaigns.choose_baseline(store, IDENT, host=HOST, run_id=RUN)
        assert outcome["ok"] is False, outcome
        assert "read after the run finished" in outcome["reason"] and "starting a run" in outcome["reason"], outcome
        assert store.campaign(IDENT).get("baseline") is None, "the refusal has to leave the side empty"

    def test_a_run_whose_build_was_answered_before_it_ran_is_accepted(self, tmp_path):
        """The control: without the marker the same versions are accepted, so the refusal above is not vacuous."""
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)),
                                   "build": worker.build_check(store, HOST, "cosmic-settings", "candidate",
                                                               expected={"version": CANDIDATE_VERSION,
                                                                         "commit": "1a796a7"},
                                                               expected_from="archives",
                                                               evidence=("policy answer", self.candidate_answer()))})
        assert campaigns.run_brief(store, HOST, RUN)["build_verdict"] == "matched", store.read_meta(HOST, RUN)["build"]
        outcome = campaigns.choose_baseline(store, IDENT, host=HOST, run_id=RUN)
        assert outcome["ok"] is True, outcome

    def test_a_recovered_run_still_joins_as_a_candidate(self, tmp_path):
        """The asymmetry on purpose: history is useful, a side of a comparison is a claim about a build.

        `join_campaign` accepts the recovered run - its verdicts are real evidence about that box and the campaign page
        shows it - while `choose_baseline` refuses it, because the baseline is the thing every comparison is measured
        against.  If that asymmetry ever becomes a single rule, one of these two pins fails.
        """
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "build": worker.recovered_build(
            asked(), store, evidence=("policy answer", self.candidate_answer()))})
        assert worker.join_campaign(store, asked(), {"run_id": RUN})["joined"] is True
        assert campaigns.choose_baseline(store, IDENT, host=HOST, run_id=RUN)["ok"] is False


    def test_the_run_page_prints_the_qualifier(self, tmp_path):
        """The page a person lands on first, not only the campaign table."""
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "build": worker.recovered_build(
            asked(), store, evidence=("policy answer", self.candidate_answer()))})
        page = run_page(store, HOST, RUN)
        assert "This build answer was read after the run, when the bundle was recovered" in page, page[-900:]
        assert "cannot be picked as one side of a comparison" in page, page[-900:]


class TestTheCampaignTreatsAPostRunAnswerAsUnsettled:
    """The campaign's counts may not be read as a release answer on the strength of a post-run build answer.

    The run's verdicts stay on the table - they are real evidence about that box - but the campaign has to say that its
    candidate side is not established as this campaign's build.  Without this, a recovered run would make a campaign
    look settled when the only thing proving its build was read hours later.
    """

    def recovered_candidate(self, store: Store) -> None:
        with_bundle(store)
        claim = worker.recovered_build(asked(), store, evidence=("policy answer",
                                                                {"cosmic-settings": {
                                                                    "installed": CANDIDATE_VERSION,
                                                                    "candidate": CANDIDATE_VERSION,
                                                                    "commit": "1a796a7"}}))
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)), "build": claim})
        worker.join_campaign(store, asked(), {"run_id": RUN})

    def test_the_side_is_listed_as_not_established(self, tmp_path):
        store = campaign_store(tmp_path)
        self.recovered_candidate(store)
        answer = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        listed = answer["unverified_builds"]
        assert [item["side"] for item in listed] == ["candidate"], listed
        assert "read after the run" in listed[0]["verdict"], listed[0]
        assert "not a release answer" in answer["status_note"], answer["status_note"]

    def test_the_same_run_answered_before_it_ran_leaves_the_side_settled(self, tmp_path):
        """The control inside the campaign: it is the post-run reading that unsettles it, not recovery itself."""
        store = campaign_store(tmp_path)
        with_bundle(store)
        store.save_run(HOST, RUN, {**(store.read_meta(HOST, RUN)),
                                   "build": worker.build_check(store, HOST, "cosmic-settings", "candidate",
                                                               expected={"version": CANDIDATE_VERSION,
                                                                         "commit": "1a796a7"},
                                                               expected_from="archives",
                                                               evidence=("policy answer",
                                                                         {"cosmic-settings": {
                                                                             "installed": CANDIDATE_VERSION,
                                                                             "candidate": CANDIDATE_VERSION,
                                                                             "commit": "1a796a7"}}))})
        worker.join_campaign(store, asked(), {"run_id": RUN})
        answer = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        assert answer["unverified_builds"] == [], answer["status_note"]

    def test_the_document_carries_the_qualifier_too(self, tmp_path):
        """Page and document cannot describe the same side's build differently - the rule the export shares."""
        from hub import campaign_export

        store = campaign_store(tmp_path)
        self.recovered_candidate(store)
        answer = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        text = campaign_export.export(answer, MANIFEST, base="http://hub")
        assert "read after the run, when the bundle was recovered" in text, \
            [line for line in text.splitlines() if "candidate (B)" in line]


class TestTheCallSites:
    """The wiring, pinned by reading the source, as `tests/test_hub_config.py` does for other unreachable seams.

    These two functions need ssh, a box and a driver to run, so the call inside them cannot be driven offline.  What
    is pinned here is that the call exists in both paths - the collect and the recovery - because the original defect
    was a function with no caller, and a helper alone would not have prevented its return.
    """

    def test_the_collect_path_joins(self):
        source = inspect.getsource(worker.process_job)
        assert "store_run_and_join(store, job, meta)" in source, "the collect path stopped joining its campaign"

    def test_the_recovery_path_joins_too(self):
        source = inspect.getsource(worker.recover_run)
        assert "store_run_and_join(store, job, meta)" in source, \
            "a run pulled back from a box after the worker died would arrive in its store and join nothing"

    def test_neither_path_joins_before_the_record_exists(self):
        """The ordering bug, pinned at the call sites: calling `join_campaign` there means calling it too early."""
        for name in ("process_job", "recover_run"):
            source = inspect.getsource(getattr(worker, name))
            assert "join_campaign(store, job, meta)" not in source, \
                f"{name} calls join_campaign directly; the run has to be saved first - see store_run_and_join"

    def test_the_join_is_recorded_on_the_run_not_only_returned(self):
        """Both paths must *store* the answer: a run that joined nothing has to be able to say why."""
        source = inspect.getsource(worker.store_run_and_join)
        assert 'meta["campaign_join"] = join_campaign(' in source, source
        assert source.count("store.save_run(") == 2, \
            "the record is written before the join and again after it, so the answer is on disk either way"


class TestACampaignCanRebuildItsFailuresFromItsJobs:
    """The failures that happened before the hub was taught to record them.

    `record_failure` gained its caller today, so every failed collection this hub already ran is missing from its
    campaign.  Measured on the live hub at `b40f429`: the campaign's six jobs read 5 failed / 1 abandoned and its
    `failed_runs` is still 0, because all six ended before the deploy.  The job records are the only remaining witness,
    and a repair that reads them must not become a machine for inventing failures: these pins hold that it adds only
    what a job says, adds it once, labels it as rebuilt, and leaves a campaign with no such jobs untouched.
    """

    def failed_jobs(self, store: Store) -> list[dict]:
        for n, (state, note) in enumerate((("failed", "the launch reported nothing"),
                                           ("failed", ""),
                                           ("abandoned", "the hub restarted while this job was running"))):
            job = {**asked(), "id": f"job-repair-{n}", "state": state}
            if note:
                job["note"] = note
            store.create_job(job)
        return store.jobs()

    def test_the_campaign_asks_its_own_jobs_what_it_does_not_know(self, tmp_path):
        store = campaign_store(tmp_path)
        self.failed_jobs(store)
        missing = campaigns.missing_failures(store, IDENT)
        assert len(missing) == 3, missing
        assert all(entry["job_id"] and entry["host"] == HOST for entry in missing), missing
        assert any(entry["reason"] == "the launch reported nothing" for entry in missing), missing
        assert any(entry["state"] == "abandoned" for entry in missing), missing

    def test_a_job_that_produced_a_run_is_not_read_as_a_failure(self, tmp_path):
        store = campaign_store(tmp_path)
        self.failed_jobs(store)
        store.create_job({**asked(), "id": "job-repair-run", "state": "failed", "run_id": RUN})
        assert len(campaigns.missing_failures(store, IDENT)) == 3, "a failed job with a run has a run to join, not a failure"

    def test_the_repair_writes_the_failure_once_and_labels_its_own_provenance(self, tmp_path):
        store = campaign_store(tmp_path)
        self.failed_jobs(store)
        outcome = campaigns.backfill_failures(store, IDENT)
        assert outcome["added"] == 3 and outcome["ok"], outcome
        record = store.campaign(IDENT)
        assert len(record["failed_runs"]) == 3, record["failed_runs"]
        assert all(failure.get("rebuilt") for failure in record["failed_runs"]), \
            "a failure the hub rebuilt from a record has to say so, next to the failure"
        assert all("ended `" in failure["reason"] for failure in record["failed_runs"]), \
            "the job's own state belongs in the reason, not in an invented explanation"
        campaigns.backfill_failures(store, IDENT)
        assert len(store.campaign(IDENT)["failed_runs"]) == 3, "the repair has to be safe to press twice"
        assert any("rebuilt into this campaign" in event["text"] for event in record["events"]), record["events"]

    def test_the_campaign_page_then_reads_as_a_campaign_with_a_failure(self, tmp_path):
        """The point of the repair: an empty campaign and a campaign that failed three times are different facts."""
        store = campaign_store(tmp_path)
        self.failed_jobs(store)
        before = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        assert not before["failures"] and before["missing_failures"], before["missing_failures"]
        campaigns.backfill_failures(store, IDENT)
        after = campaigns.campaign_comparison(store, IDENT, MANIFEST)
        assert len(after["failures"]) == 3, after["failures"]
        assert not after["missing_failures"], "offered once, and gone once done"
        assert after["state"] == words.CAMPAIGN_ERROR, after["state"]
        assert "waiting on a retry or a decision" in after["status_note"], after["status_note"]

    def test_a_campaign_with_no_such_jobs_adds_nothing(self, tmp_path):
        """The control: without it, the three pins above could pass because the repair added failures to everything."""
        store = campaign_store(tmp_path)
        assert campaigns.missing_failures(store, IDENT) == []
        outcome = campaigns.backfill_failures(store, IDENT)
        assert outcome["added"] == 0, outcome
        assert store.campaign(IDENT)["failed_runs"] == [], store.campaign(IDENT)["failed_runs"]

    def test_a_job_the_old_hub_called_done_with_no_run_under_it_is_still_no_run(self, tmp_path):
        """The rule is about the run, not about the word in the state column.

        `record_job_outcome`'s predecessor wrote `state="done"` whatever happened, and that is how the live campaign's
        oldest job reads: `done`, `run_id: null`, note "build switch failed".  A repair that trusted the word would
        leave that campaign holding a run nobody will start.
        """
        store = campaign_store(tmp_path)
        store.create_job({**asked(), "id": "job-repair-old-done", "state": "done"})
        missing = campaigns.missing_failures(store, IDENT)
        assert len(missing) == 1 and missing[0]["state"] == "done", missing
        outcome = campaigns.backfill_failures(store, IDENT)
        assert outcome["added"] == 1, outcome
        assert "ended `done`" in store.campaign(IDENT)["failed_runs"][0]["reason"], \
            store.campaign(IDENT)["failed_runs"][0]["reason"]

    def test_a_job_still_queued_is_not_read_as_a_failure(self, tmp_path):
        """The other half of the same rule: a run that has not finished yet is not a run that is not coming."""
        store = campaign_store(tmp_path)
        store.create_job({**asked(), "id": "job-repair-queued", "state": "queued"})
        store.create_job({**asked(), "id": "job-repair-running", "state": "running"})
        assert campaigns.missing_failures(store, IDENT) == []

    def test_a_failure_recorded_by_the_live_path_is_not_duplicated_by_the_repair(self, tmp_path):
        store = campaign_store(tmp_path)
        job = {**asked(), "id": "job-repair-live", "state": "failed"}
        store.create_job(job)
        serve.record_campaign_failure(store, job, "the run produced no bundle")
        assert len(store.campaign(IDENT)["failed_runs"]) == 1, store.campaign(IDENT)["failed_runs"]
        outcome = campaigns.backfill_failures(store, IDENT)
        assert outcome["added"] == 0, outcome
        assert len(store.campaign(IDENT)["failed_runs"]) == 1, "the live record wins; the repair fills holes, not rows"
