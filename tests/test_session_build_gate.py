"""A manual session is opened on a build, not on a hope.

Section 5.4.3 of issue #1 asks hand verdicts to carry "package-version attribution identical to automated verdicts".
Automated verdicts get that from the job: a run's build answer is read from the box *before the suite is armed*, and
`campaign_comparison` refuses to treat a side as a release answer when that answer is missing.  A manual session had no
equivalent step.  It inherited its run's identity - host, run id, checklist digest - and therefore also inherited that
run's build answer, however old.  Between a run and a session a lab box gets a box-switch, a re-image, or a hand
`apt-get install`, and the hand verdicts would then be filed under a build the box was never on, looking exactly like
attributed ones on the page, in the export and in the counts.

These pins hold the gate: the box is asked what it is running **at the moment the session opens**, a box on another
build is refused in words that name both builds, a box that will not answer is refused unless a person asks to be let
through - and a session opened that way says so on the session page and in the campaign's own honesty table.

No ssh here: the box's answer is handed in the shape `worker.session_build` produces, and the fixture answers say they
are fixtures.  What a real box answers is a separate measurement.
"""
from __future__ import annotations

import inspect
import json
from pathlib import Path

from hub import campaign_export, campaigns
from hub import manual as sessions
from hub import render, serve, vocabulary as words
from hub import worker
from hub.store import Store

SUITE = "cosmic-settings"
#: The repo's own checklist folder: an export needs the real manifest, because its lines are upstream's wording and a
#: fixture manifest would export a checkbox no reviewer recognises.
CHECKLISTS = Path(__file__).resolve().parents[1] / "checklists"
HOST = "10.17.90.120"
HAND_KEY = "touchpad.click_behaviour"
BASELINE_BUILD = "1.12.0~1798041764~24.04~93fdf5e"
CANDIDATE_BUILD = "1.12.0~1798480931~24.04~1a796a7"
SOME_OTHER_BUILD = "1.12.0~1799999999~24.04~deadbee"

#: The one line a person can settle, so a session always has something to ask.  A checklist with no hand join key
# gives no form at all, which is `tests/test_hub_manual_sessions.py`'s territory, not this file's.
MANIFEST = {"suite": SUITE, "items": [
    {"n": 1, "slug": "clicks", "checkbox": "All click behavior settings work as expected.", "section": "Input",
     "subsection": "Touchpad", "upstream": True, "items": [], "observed": [], "manual_ids": [HAND_KEY],
     "mode": "manual", "depth": 0, "parent": "", "needs": "a human check on this hardware"},
]}


def answer(version: str, *, unreadable: str = "") -> dict:
    """A box's `apt-cache policy` answer, in `worker.session_build`'s shape."""
    out = {"command": f"apt-cache policy {SUITE}", "subject": SUITE, "installed": version, "offered": [version]}
    if unreadable:
        out["unreadable"] = unreadable
    return out


def campaign_with_runs(store: Store, *, candidate_build: str = CANDIDATE_BUILD,
                       candidate_verdict: str = "matched") -> str:
    """A campaign whose both sides have a collected run, each with a build answer read during its job.

    `candidate_build=""` / `candidate_verdict="unverifiable"` builds the other case: a run that never established its
    own version, which is a fact about the hub's record and gets a different refusal than a box that will not answer.
    """
    camp = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2333", suite=SUITE)
    for host, run_id, version in ((HOST, "run-base", BASELINE_BUILD), (HOST, "run-cand", candidate_build)):
        store.save_run(host, run_id, {
            "host": host, "run_id": run_id, "suite": SUITE, "started": "2027-01-02T00:30:00+0000",
            "build": {"side": "baseline" if run_id.endswith("base") else "candidate",
                      "verdict": "matched" if run_id.endswith("base") else candidate_verdict,
                      "measured": "before the suite was armed", "found": {SUITE: {"installed": version}}},
            "checklist": {"digest": "abc123def4", "suites": {SUITE: {"items": 1}}},
        })
        bundle = store.run_dir(host, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps({"tests": [{"id": "power.mode", "status": "passed"}]}),
                                              encoding="utf-8")
    assert campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-base")["ok"]
    assert campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-cand")["ok"]
    return camp["id"]


def store_in(tmp_path, **kwargs) -> tuple[Store, str]:
    store = Store(str(tmp_path / "store"))
    return store, campaign_with_runs(store, **kwargs)


def open_on(tmp_path, side: str, *, live_build: dict | None, allow: bool = False) -> dict:
    store, ident = store_in(tmp_path)
    return store, ident, sessions.start(store, campaign_ident=ident, side=side, manifest=MANIFEST,
                                        live_build=live_build, allow_unread_build=allow)


class TestTheBoxIsAskedFirst:
    """A session whose box was never asked is a refusal, not a session with a blank field."""

    def test_a_session_opened_without_asking_the_box_is_refused(self, tmp_path):
        _store, _ident, outcome = open_on(tmp_path, "candidate", live_build=None)
        assert outcome["ok"] is False, outcome
        assert "build was never read" in outcome["reason"], outcome["reason"]
        assert "fix ssh" in outcome["next"], outcome["next"]

    def test_a_box_on_the_side_s_build_opens(self, tmp_path):
        """The control for every refusal below: without it they could pass because opening stopped working."""
        _store, _ident, outcome = open_on(tmp_path, "candidate", live_build=answer(CANDIDATE_BUILD))
        assert outcome["ok"], outcome
        session = outcome["session"]
        assert session["build_answer"] == CANDIDATE_BUILD, session
        assert session["build_read"] is True, session

    def test_the_session_keeps_the_answer_it_was_opened_on(self, tmp_path):
        """Stored in the session, not looked up later: the box moves, and a sealed session has to answer afterwards."""
        store, ident = store_in(tmp_path)
        opened = sessions.start(store, campaign_ident=ident, side="candidate", manifest=MANIFEST,
                                live_build=answer(CANDIDATE_BUILD))
        assert opened["ok"], opened
        stored = store.find_session(opened["session"]["id"])
        assert stored["build_answer"] == CANDIDATE_BUILD and stored["run_version"] == CANDIDATE_BUILD, stored

    def test_the_page_says_which_build_the_session_was_opened_on(self, tmp_path):
        store, ident = store_in(tmp_path)
        opened = sessions.start(store, campaign_ident=ident, side="candidate", manifest=MANIFEST,
                                live_build=answer(CANDIDATE_BUILD))
        page = render.session_page(store, opened["session"]["id"]).replace("&#x27;", "'")
        assert "Build at session open" in page, page[:400]
        assert CANDIDATE_BUILD in page, "the version has to be the one on the page, not a sentence about it"


class TestABoxOnAnotherBuildIsRefused:
    def test_the_two_builds_are_named_in_the_refusal(self, tmp_path):
        _store, _ident, outcome = open_on(tmp_path, "candidate", live_build=answer(SOME_OTHER_BUILD))
        assert outcome["ok"] is False, outcome
        assert SOME_OTHER_BUILD in outcome["reason"], outcome["reason"]
        assert CANDIDATE_BUILD in outcome["reason"], outcome["reason"]
        assert "run-cand" in outcome["reason"], "the refusal should say which run measured the version it quotes"

    def test_the_refusal_names_the_two_moves_that_would_work(self, tmp_path):
        _store, _ident, outcome = open_on(tmp_path, "candidate", live_build=answer(SOME_OTHER_BUILD))
        assert "put the box back" in outcome["next"], outcome["next"]
        assert "start a run" in outcome["next"], outcome["next"]

    def test_a_baseline_side_is_checked_against_the_baseline_build_not_the_candidate_s(self, tmp_path):
        """The sides are two builds; a gate that compared every session against one of them would be a bug factory."""
        _store, _ident, refused = open_on(tmp_path, "baseline", live_build=answer(CANDIDATE_BUILD))
        assert refused["ok"] is False, refused
        assert BASELINE_BUILD in refused["reason"], refused["reason"]
        _store, _ident, allowed = open_on(tmp_path, "baseline", live_build=answer(BASELINE_BUILD))
        assert allowed["ok"], allowed

    def test_a_side_whose_run_never_recorded_a_version_refuses_by_name(self, tmp_path):
        """Not the same refusal as a silent box: this is the hub's own record being empty."""
        store, ident = store_in(tmp_path, candidate_build="", candidate_verdict="unverifiable")
        outcome = sessions.start(store, campaign_ident=ident, side="candidate", manifest=MANIFEST,
                                 live_build=answer(SOME_OTHER_BUILD))
        assert outcome["ok"] is False, outcome
        assert "never recorded a version" in outcome["reason"], outcome["reason"]
        assert "collect a run" in outcome["next"], outcome["next"]


class TestAnUnreadableBoxIsARefusalYouCanChoosePast:
    def test_a_box_that_gives_no_answer_is_refused(self, tmp_path):
        _store, _ident, outcome = open_on(tmp_path, "candidate",
                                          live_build=answer("", unreadable="the box gave no apt-cache policy answer"))
        assert outcome["ok"] is False, outcome
        assert "no apt-cache policy answer" in outcome["reason"], outcome["reason"]
        assert "unattributed tick" in outcome["next"], "the way through has to be in the refusal"

    def test_the_tick_opens_the_session_and_says_it_was_not_attributed(self, tmp_path):
        _store, _ident, outcome = open_on(tmp_path, "candidate",
                                          live_build=answer("", unreadable="the box gave no apt-cache policy answer"),
                                          allow=True)
        assert outcome["ok"], outcome
        session = outcome["session"]
        assert session["build_read"] is False, session
        assert any("not attributed to a build" in event["text"] for event in session["events"]), session["events"]

    def test_a_forced_session_says_so_on_its_own_page(self, tmp_path):
        store, ident = store_in(tmp_path)
        opened = sessions.start(store, campaign_ident=ident, side="candidate", manifest=MANIFEST,
                                live_build=answer("", unreadable="the box gave no apt-cache policy answer"),
                                allow_unread_build=True)
        assert opened["ok"], opened
        page = render.session_page(store, opened["session"]["id"]).replace("&#x27;", "'")
        assert "without reading the box" in page, page[:600]
        assert CANDIDATE_BUILD in page, "the refusal of a claim has to say what was never confirmed"

    def test_the_tick_does_not_let_a_mismatched_build_through(self, tmp_path):
        """The tick is for an unread box, not a licence to file verdicts about a third build."""
        _store, _ident, outcome = open_on(tmp_path, "candidate", live_build=answer(SOME_OTHER_BUILD), allow=True)
        assert outcome["ok"] is False, outcome
        assert SOME_OTHER_BUILD in outcome["reason"], outcome["reason"]


class TestAnUnattributedVerdictCannotCarryAReleaseAnswer:
    def sealed_on(self, tmp_path, *, allow: bool) -> tuple[Store, str]:
        store, ident = store_in(tmp_path)
        live = answer("", unreadable="the box gave no apt-cache policy answer") if allow else answer(CANDIDATE_BUILD)
        opened = sessions.start(store, campaign_ident=ident, side="candidate", manifest=MANIFEST,
                                live_build=live, allow_unread_build=allow)
        assert opened["ok"], opened
        sessions.record(store, opened["session"]["id"], {f"verdict:{HAND_KEY}": words.PASSED})
        sealed = sessions.seal(store, opened["session"]["id"])
        assert sealed["ok"], sealed
        return store, ident

    def test_a_verdict_from_a_forced_session_is_marked_as_having_no_build_under_it(self, tmp_path):
        store, _ident = self.sealed_on(tmp_path, allow=True)
        verdicts = sessions.verdicts(store, HOST, "run-cand")
        assert verdicts, "the person's verdict is still there"
        assert all(entry["build_read"] is False for entry in verdicts.values()), verdicts

    def test_a_session_with_no_build_under_it_keeps_the_campaign_from_reading_as_an_answer(self, tmp_path):
        """`draft`, not a new word: the same open as a run that never proved its build (see `campaign_status`)."""
        store, ident = self.sealed_on(tmp_path, allow=True)
        answer = campaigns.campaign_comparison(store, ident, MANIFEST)
        assert any("without this hub reading the build" in str(item.get("claim"))
                   for item in answer["unverified_builds"]), answer["unverified_builds"]
        assert "no measured build on that side" in answer["status_note"], answer["status_note"]
        assert answer["state"] == words.CAMPAIGN_DRAFT, answer["state"]
        assert answer["state"] not in (words.CAMPAIGN_COMPLETE, words.CAMPAIGN_WAITING_MANUAL), \
            "a sealed hand verdict on an unread build must not read as an answer"

    def test_an_attributed_session_does_not(self, tmp_path):
        """The control: the state above must not be a blanket accusation of every hand verdict."""
        store, ident = self.sealed_on(tmp_path, allow=False)
        verdicts = sessions.verdicts(store, HOST, "run-cand")
        assert all(entry["build_read"] is True for entry in verdicts.values()), verdicts
        answer = campaigns.campaign_comparison(store, ident, MANIFEST)
        assert not answer["unverified_builds"], answer["unverified_builds"]
        assert answer["state"] != words.CAMPAIGN_ERROR, answer["state"]

    def test_the_export_carries_the_same_honesty_as_the_page(self, tmp_path):
        """The export is the document read without the hub beside it, so the unread build has to travel in it."""
        store, ident = self.sealed_on(tmp_path, allow=True)
        text = render.campaign_export_markdown(store, ident, CHECKLISTS) or ""
        assert text, "no export at all, which would make this pin pass about nothing"
        assert "no measured build on that side" in text, text[:900]


class TestTheRouteAsksBeforeItOpens:
    """The gate is only real if the route runs it.  Read as call sites, like the join ordering pins."""

    def test_the_session_route_asks_the_box_and_passes_the_answer(self):
        source = inspect.getsource(serve.Handler._session_start)
        assert "worker.session_build(" in source, source
        assert "live_build=live_build" in source, source
        assert "allow_unread_build=" in source, source

    def test_the_campaign_page_offers_the_tick_it_needs_to_choose_past_a_silent_box(self):
        """A refusal that tells a person about a tick the page does not print is its own defect."""
        text = inspect.getsource(render)
        assert 'name=unknown_build' in text, "the form has to carry the choice the refusal mentions"

    def test_the_worker_answer_is_read_from_the_suite_s_own_packages(self):
        source = inspect.getsource(worker.session_build)
        assert "builds.packages_for(suite)" in source, source
        assert "version_evidence" in source, source
