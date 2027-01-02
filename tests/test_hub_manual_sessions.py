"""Manual sessions: a person checking the boxes no test can check, inside a campaign, on one side.

Acceptance criterion 4 of issue #1 is short - "a manual checkbox completed in a session on both sides exports as
checked and proven" - and it is the criterion the old site could not meet: `/manual` entries existed, their verdicts
were stored, and the comparison table still called the same checkbox `manual pending`, because the table read bundle
manifests and nothing else.  These pins are what makes the new rule real rather than a page with a form on it.

What they hold:

* a sealed session's verdict enters the comparison as that side's verdict, and two of them make `proven` - the same
  `hub.vocabulary.compare` rule a test's verdict goes through, with no second counting rule;
* an **open** session changes nothing, so `waiting on manual` stays true while someone is at the box (section 5.4.3);
* the attribution comes from the run the session hangs off - a session is stored under it - which is why a side with
  no measured run cannot have a session at all;
* a hand verdict and a test's verdict that disagree are both shown, and neither overrules the other silently;
* capture is this project's work, so a capture that failed is recorded as a failed capture and does not touch a verdict.
"""
from __future__ import annotations

import json
from pathlib import Path

from hub import campaign_export, campaigns, checklist
from hub import manual as sessions
from hub import vocabulary as words
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]
REPO_NAME = "pop-os/cosmic-settings"
BRANCH = "pr-2378"
SUITE = "cosmic-settings"
HOST = "10.17.91.235"
HOST_B = "10.17.90.120"
CURRENT_DIGEST = "e384a4b3a81e"
HAND_KEY = "touchpad.click_behaviour"

#: The two builds this fixture's runs measured, and the build its boxes answer with.  They match on purpose: a session
#: is only meant to open on a box that is on the build the side measured.
BASELINE_BUILD = "1.12.0~aaaaaaa"
CANDIDATE_BUILD = "1.12.0~bbbbbbb"

#: One automated line, one line only a person can settle, and one line nobody settles.  `manual_ids` is the join key
#: the checklist's own decisions file declares - the same convention `hub.checklist.coverage` joins the item index
#: with, and the reason a hand verdict reaches its checkbox at all.
MANIFEST = {"suite": SUITE, "items": [
    {"n": 1, "slug": "net", "checkbox": "Network works.", "section": "Network", "subsection": "", "upstream": True,
     "items": ["network.wifi"], "observed": [], "mode": "automated", "depth": 0, "parent": ""},
    {"n": 2, "slug": "clicks", "checkbox": "All click behavior settings work as expected.", "section": "Input",
     "subsection": "Touchpad", "upstream": True, "items": [], "observed": [], "manual_ids": [HAND_KEY],
     "mode": "manual", "depth": 0, "parent": "", "needs": "a human check on this hardware"},
    {"n": 3, "slug": "gpu", "checkbox": "Second GPU hotplugs.", "section": "Graphics", "subsection": "",
     "upstream": True, "items": [], "observed": [], "mode": "not-automated", "depth": 0, "parent": ""},
]}


def box_on(side: str) -> dict:
    """What a box says it is running, in the shape `worker.session_build` answers.

    `sessions.start` refuses a session whose box was never asked (section 5.4.3's attribution has to be read, not
    inherited), so every session in these pins is opened on a box that answered with the version this fixture's run
    measured.  `tests/test_session_build_gate.py` pins the refusals, including a box on some other build.
    """
    return {"command": "apt-cache policy cosmic-settings", "subject": SUITE,
            "installed": {"baseline": BASELINE_BUILD, "candidate": CANDIDATE_BUILD}[side], "offered": []}


def answer_for(version: str) -> dict:
    """A box answer naming a particular version, for pins that measure a side on a build of their own."""
    return {"command": "apt-cache policy cosmic-settings", "subject": SUITE, "installed": version, "offered": []}


def open_session(store: Store, **kwargs) -> dict:
    """`sessions.start` with this fixture's box answer supplied, which is what the hub's route does."""
    return sessions.start(store, live_build=box_on(kwargs["side"]), **kwargs)


def add_run(store: Store, run_id: str, verdicts: dict[str, str], *, version: str, side: str,
            host: str = HOST, digest: str = CURRENT_DIGEST,
            started: str = "2026-12-31T10:00:00+0000") -> None:
    """A collected run: the meta the hub wrote, and the bundle manifest its verdicts live in."""
    store.save_run(host, run_id, {
        "host": host, "run_id": run_id, "suite": SUITE, "started": started,
        "build": {"side": side, "verdict": "matched", "found": {SUITE: {"installed": version}}},
        "checklist": {"digest": digest, "suites": {SUITE: {"items": 3}}},
    })
    bundle = store.run_dir(host, run_id) / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps(
        {"created": started, "tests": [{"id": name, "status": status} for name, status in verdicts.items()]}),
        encoding="utf-8")


def pair(store: Store) -> dict:
    """A campaign with a baseline run and one candidate run, both measured against this checklist."""
    camp = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
    add_run(store, "run-base", {"network.wifi": "passed"}, version=BASELINE_BUILD, side="baseline")
    add_run(store, "run-cand", {"network.wifi": "passed"}, version=CANDIDATE_BUILD, side="candidate",
            host=HOST_B, started="2026-12-31T11:00:00+0000")
    assert campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-base")["ok"]
    assert campaigns.add_candidate(store, camp["id"], host=HOST_B, run_id="run-cand")["ok"]
    return camp


def row_of(answer: dict, row_n: int) -> dict:
    return next(row for row in answer["rows"] if row["n"] == row_n)


def complete(store: Store, campaign_ident: str, side: str, verdict: str = words.PASSED,
             note: str = "clicked, it followed the setting") -> dict:
    """Start a session for one side, record one line in it, and seal it.  The criterion-4 flow, in one call."""
    started = open_session(store, campaign_ident=campaign_ident, side=side, manifest=MANIFEST)
    assert started["ok"], started
    session_id = started["session"]["id"]
    recorded = sessions.record(store, session_id, {f"verdict:{HAND_KEY}": verdict, f"note:{HAND_KEY}": note})
    assert recorded["ok"], recorded
    sealed = sessions.seal(store, session_id)
    assert sealed["ok"], sealed
    return sealed["session"]


class TestACheckedByHandOnBothSidesIsProven:
    """Criterion 4, stated as the criterion states it."""

    def test_two_hand_verdicts_make_the_line_proven(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        complete(store, camp["id"], "baseline")
        complete(store, camp["id"], "candidate")

        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        row = row_of(answer, 2)
        assert row["baseline"] == words.PASSED and row["candidate"] == words.PASSED, \
            f"a person's verdict has to be the side's verdict, not a note beside it: {row}"
        assert row["comparison"] == words.PROVEN, row
        assert row["absence"] == "", "a settled line owes no absence"
        assert "recorded by hand on both sides" in row["reason"], row["reason"]

    def test_the_campaign_headline_counts_it(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        complete(store, camp["id"], "baseline")
        complete(store, camp["id"], "candidate")
        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        assert answer["headline"]["counts"][words.PROVEN] == 2, answer["headline"]
        assert answer["state"] != words.CAMPAIGN_WAITING_MANUAL, \
            "the manual line is answered, so the campaign is no longer waiting on a person"

    def test_the_export_checks_the_box_and_names_the_sessions(self, tmp_path):
        """The markdown a reviewer pastes into a pull request, per criterion 4's "exports as checked and proven"."""
        store = Store(tmp_path / "store")
        camp = pair(store)
        baseline = complete(store, camp["id"], "baseline")
        candidate = complete(store, camp["id"], "candidate")
        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        states = campaign_export.states(answer)
        mark, note, rule = states[2]
        assert mark == "x", "checked - that is the half of criterion 4 that a reviewer sees first"
        assert "recorded by hand on both sides" in note, note
        assert "a person recorded this line by hand" in rule, rule
        for session in (baseline["id"], candidate["id"]):
            assert session in note, f"{session} should be named in the sentence a reviewer reads: {note}"

    def test_a_hand_proven_line_is_not_marked_like_a_machine_proven_one(self, tmp_path):
        """The class is the same; the evidence is not, and the document says which is which."""
        store = Store(tmp_path / "store")
        camp = pair(store)
        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        machine = campaign_export.states(answer)[1]
        assert machine[0] == "x" and machine[1] == "" and machine[2] == "", \
            "a line two tests settled owes no sentence (section 5.6)"
        complete(store, camp["id"], "baseline")
        complete(store, camp["id"], "candidate")
        hand = campaign_export.states(campaigns.campaign_comparison(store, camp["id"], MANIFEST))[2]
        assert hand[1] and hand[2], "a line a person settled owes both"


class TestAnOpenSessionIsNotAnAnswer:
    """Section 5.4.3: ending the session is what seals the evidence into the campaign."""

    def test_a_recorded_verdict_in_an_open_session_moves_nothing(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        sessions.record(store, started["session"]["id"], {f"verdict:{HAND_KEY}": words.PASSED})

        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        row = row_of(answer, 2)
        assert row["comparison"] == words.NO_VERDICT and row["absence"] == words.MANUAL_PENDING, row
        assert answer["state"] == words.CAMPAIGN_WAITING_MANUAL, answer["state"]

    def test_sealing_is_one_action_and_a_second_says_so(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        session_id = started["session"]["id"]
        assert sessions.seal(store, session_id)["ok"]
        again = sessions.seal(store, session_id)
        assert not again["ok"] and "already sealed" in again["notice"], again

    def test_a_session_sealed_with_nothing_recorded_leaves_the_line_waiting(self, tmp_path):
        """No third state: an ended session with no verdicts keeps asking, it does not settle anything."""
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        assert sessions.seal(store, started["session"]["id"])["ok"]
        answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
        assert row_of(answer, 2)["absence"] == words.MANUAL_PENDING
        assert answer["state"] == words.CAMPAIGN_WAITING_MANUAL


class TestTheVerdictBelongsToTheRun:
    """Section 5.4.3's attribution requirement, which is why a session lives under a run."""

    def test_the_session_is_stored_under_the_run_it_was_started_for(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        session = complete(store, camp["id"], "baseline")
        on_disk = store.run_dir(HOST, "run-base") / "manual" / session["id"] / "session.json"
        assert on_disk.is_file(), "the session has to sit where the run's own evidence sits"
        assert session["campaign"] == camp["id"] and session["side"] == "baseline"
        assert session["checklist_digest"] == CURRENT_DIGEST, \
            "the revision it answers is copied from the run, not typed by a person"

    def test_a_side_with_no_measured_run_cannot_have_a_session(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
        refused = sessions.recordable(store, camp["id"], "candidate")
        assert not refused["ok"] and "no run on that side yet" in refused["reason"], refused
        assert refused["next"], "and the refusal says what to do next"

    def test_a_run_whose_bundle_is_not_here_is_refused_rather_than_asked(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
        add_run(store, "run-lost", {"network.wifi": "passed"}, version="1.12.0~ccccccc", side="candidate")
        campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-lost")
        (store.run_dir(HOST, "run-lost") / "bundle" / "manifest.json").unlink()
        refused = sessions.recordable(store, camp["id"], "candidate")
        assert not refused["ok"] and "no bundle in this hub" in refused["reason"], refused

    def test_a_line_with_no_declared_hand_key_gives_no_form_at_all(self, tmp_path):
        """A verdict with no join key lands nowhere, so the hub does not offer to record one."""
        store = Store(tmp_path / "store")
        camp = pair(store)
        keyless = {"items": [dict(item, manual_ids=[]) for item in MANIFEST["items"]]}
        refused = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=keyless)
        assert not refused["ok"] and "no line carries a hand join key" in refused["reason"], refused
        _recordable, keyless_lines = sessions.lines(keyless)
        assert [line["n"] for line in keyless_lines] == [2], "and the page can say which lines those are"

    def test_two_open_sessions_on_one_side_are_refused_naming_the_one_that_is_open(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        first = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        second = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        assert not second["ok"], "two open sessions would leave the comparison not knowing which is the side's answer"
        assert first["session"]["id"] in second["reason"], second["reason"]
        assert open_session(store, campaign_ident=camp["id"], side="candidate",
                             manifest=MANIFEST)["ok"], "the other side is a different question"


class TestWhatAPersonMayRecord:
    """The form's rules, in the store, where a test can hold them without a browser."""

    def test_a_word_that_is_not_a_verdict_is_refused_and_named(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        for word in ("not_run", "maybe", "cannot tell"):
            outcome = sessions.record(store, started["session"]["id"], {f"verdict:{HAND_KEY}": word})
            assert not outcome["ok"] and word in outcome["notice"], (word, outcome)
        assert sessions.verdicts(store, HOST, "run-base") == {}, "a refused word files no verdict"

    def test_a_note_without_a_verdict_is_kept_as_a_note(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        outcome = sessions.record(store, started["session"]["id"], {f"note:{HAND_KEY}": "could not find the switch"})
        assert "note only" in outcome["notice"], outcome
        assert sessions.verdicts(store, HOST, "run-base") == {}, "a note settles nothing"

    def test_a_line_this_session_was_not_opened_for_is_named_not_stored(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        outcome = sessions.record(store, started["session"]["id"], {"verdict:touchpad.other": words.PASSED})
        assert not outcome["ok"] and "not opened for that line" in outcome["notice"], outcome
        assert outcome["refused"], "the receipt lists what it threw away"

    def test_a_submission_with_no_rows_records_nothing_and_says_so(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        outcome = sessions.record(store, started["session"]["id"], {"operator": "me"})
        assert not outcome["ok"] and "carried no line rows" in outcome["notice"], outcome

    def test_a_sealed_session_records_nothing_further(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        session = complete(store, camp["id"], "baseline")
        outcome = sessions.record(store, session["id"], {f"verdict:{HAND_KEY}": words.FAILED})
        assert not outcome["ok"] and "sealed" in outcome["notice"], outcome
        assert sessions.verdicts(store, HOST, "run-base")[HAND_KEY]["verdict"] == words.PASSED, \
            "the sealed verdict is still the side's answer"

    def test_the_newer_sealed_session_is_the_side_s_answer(self, tmp_path):
        """Two sessions on one side is ordinary - lines checked on Monday and Tuesday - and the later one wins."""
        store = Store(tmp_path / "store")
        camp = pair(store)
        first = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        sessions.record(store, first["session"]["id"], {f"verdict:{HAND_KEY}": words.PASSED})
        sessions.seal(store, first["session"]["id"])
        older = store.find_session(first["session"]["id"])
        older["started"] = "2026-01-01T00:00:00+0000"
        store.save_session(older)
        second = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        sessions.record(store, second["session"]["id"], {f"verdict:{HAND_KEY}": words.FAILED,
                                                         f"note:{HAND_KEY}": "checked again on the fixed build"})
        sessions.seal(store, second["session"]["id"])
        kept = sessions.verdicts(store, HOST, "run-base")[HAND_KEY]
        assert kept["verdict"] == words.FAILED and kept["session"] == second["session"]["id"], kept
        assert row_of(campaigns.campaign_comparison(store, camp["id"], MANIFEST), 2)["baseline"] == words.FAILED


class TestADisagreementIsShown:
    """A person and a test that answer differently: neither is dropped, and the line is not silently settled."""

    def test_the_test_s_verdict_is_the_one_carried_and_the_person_s_is_said(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        both = {"items": [dict(MANIFEST["items"][1], items=["touchpad.click_auto"], manual_ids=[HAND_KEY])]}
        run_both_build = "1.12.0~ddddddd"
        add_run(store, "run-both", {"network.wifi": "passed", "touchpad.click_auto": "failed"},
                version=run_both_build, side="candidate", host=HOST_B, started="2026-12-31T12:00:00+0000")
        assert campaigns.add_candidate(store, camp["id"], host=HOST_B, run_id="run-both")["ok"]
        # The candidate side has moved to `run-both`, so the box answer has to be that run's build: this pin is about
        # two verdicts on one line, not about a session opened on a box that has moved to a third build (the hub
        # refuses that, and `tests/test_session_build_gate.py` pins the refusal and its wording).
        started = sessions.start(store, campaign_ident=camp["id"], side="candidate", manifest=both,
                                 live_build=answer_for(run_both_build))
        assert started["ok"], started
        sessions.record(store, started["session"]["id"], {f"verdict:{HAND_KEY}": words.PASSED})
        sessions.seal(store, started["session"]["id"])

        answer = campaigns.campaign_comparison(store, camp["id"], both)
        row = answer["rows"][0]
        assert row["candidate"] == words.FAILED, "the reproducible witness is the verdict the row carries"
        assert "a person recorded passed and this run's test recorded failed" in row["reason"], row["reason"]


class TestCapture:
    """Capture is the hub's own work, so its failure is its own fact."""

    def test_a_capture_that_worked_is_kept_beside_the_session_and_linked_from_the_verdict(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        session_id = started["session"]["id"]
        outcome = sessions.capture(store, session_id, HAND_KEY, command="libinput debug-events",
                                   outcome={"rc": 0, "output": "event8 - BUTTON_DOWN\nevent8 - BUTTON_UP\n"})
        assert outcome["ok"], outcome
        on_disk = store.run_dir(HOST, "run-base") / "manual" / session_id / "capture-touchpad.click_behaviour.log"
        assert on_disk.is_file() and "BUTTON_DOWN" in on_disk.read_text(encoding="utf-8")
        sessions.record(store, session_id, {f"verdict:{HAND_KEY}": words.PASSED})
        sessions.seal(store, session_id)
        row = row_of(campaigns.campaign_comparison(store, camp["id"], MANIFEST), 2)
        evidence = row["manual"]["baseline"][0]["evidence"]
        assert evidence == [f"manual/{session_id}/capture-touchpad.click_behaviour.log"], \
            "a store-relative path under the run, which is what the bundle route serves in one click"

    def test_a_capture_that_failed_is_written_down_and_changes_no_verdict(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        session_id = started["session"]["id"]
        outcome = sessions.capture(store, session_id, HAND_KEY, command="libinput debug-events",
                                   outcome={"rc": 1, "output": "sudo: a password is required"})
        assert not outcome["ok"] and "produced nothing" in outcome["notice"], outcome
        sessions.record(store, session_id, {f"verdict:{HAND_KEY}": words.PASSED})
        sessions.seal(store, session_id)
        row = row_of(campaigns.campaign_comparison(store, camp["id"], MANIFEST), 2)
        assert row["baseline"] == words.PASSED, "a tool that did not run is not a result about the product"
        assert row["manual"]["baseline"][0]["evidence"] == []

    def test_a_line_with_no_declared_capture_says_so_instead_of_being_silent(self):
        why = sessions.capture_for("bluetooth.pairing")
        assert why["command"] == "" and "declares no capture" in why["why"]

    def test_starting_the_session_starts_the_capture_each_line_declares(self, tmp_path):
        """Section 5.4.1: the hub starts the log capture as the session opens, not afterwards on request.

        The box is answered by a stand-in, because a pin that dialled a lab machine would be a product test wearing
        a test framework's clothes.
        """
        asked: list[str] = []

        def fake(argv, **_kwargs):
            asked.append(str(argv[-1]))
            return {"argv": argv, "rc": 0, "output": ""}

        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST,
                                 runner=fake, target="tester@10.17.91.235")
        assert started["ok"], started
        assert len(asked) == 1 and "libinput debug-events" in asked[0], asked
        session = store.find_session(started["session"]["id"])
        assert [entry["id"] for entry in session["captures"]] == [HAND_KEY]
        assert session["captures"][0]["started"], "the page has to be able to say it is running now"

    def test_ending_the_session_stops_the_capture_and_files_what_it_produced(self, tmp_path):
        """Section 5.4.3: ending the session stops capture and seals the evidence with the verdicts."""
        asked: list[str] = []

        def fake(argv, **_kwargs):
            asked.append(str(argv[-1]))
            return ({"argv": argv, "rc": 0, "output": ""} if "setsid" in argv[-1]
                    else {"argv": argv, "rc": 0, "output": "event7 - MOTION\n" * 3})

        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST,
                                 runner=fake, target="tester@10.17.91.235")
        session_id = started["session"]["id"]
        sessions.record(store, session_id, {f"verdict:{HAND_KEY}": words.PASSED})
        sealed = sessions.seal(store, session_id, runner=fake, target="tester@10.17.91.235")
        assert sealed["ok"] and sealed["session"]["captures"][0]["file"], sealed
        assert any("kill $(cat" in command for command in asked), "the stop command stops this capture by its pid"
        row = row_of(campaigns.campaign_comparison(store, camp["id"], MANIFEST), 2)
        assert row["manual"]["baseline"][0]["evidence"] == [
            f"manual/{session_id}/capture-touchpad.click_behaviour.log"], row["manual"]["baseline"]

    def test_a_session_on_a_box_this_hub_cannot_dial_says_its_capture_is_missing(self, tmp_path):
        """No box, no logs - and the hub says which, instead of leaving a reviewer to guess.

        This is the shape a session takes on a box nobody has added to /boxes: the person's verdicts are still worth
        recording, and what is missing is the witness, so the page names the missing thing rather than going quiet.
        """
        store = Store(tmp_path / "store")
        camp = pair(store)
        started = open_session(store, campaign_ident=camp["id"], side="baseline", manifest=MANIFEST)
        session_id = started["session"]["id"]
        entry = store.find_session(session_id)["captures"][0]
        assert not entry["started"] and "does not know how to reach" in \
            " ".join(str(event["text"]) for event in store.find_session(session_id)["events"]), entry
        sessions.record(store, session_id, {f"verdict:{HAND_KEY}": words.PASSED})
        assert sessions.seal(store, session_id)["ok"], "the missing capture does not block the verdict"
        assert row_of(campaigns.campaign_comparison(store, camp["id"], MANIFEST), 2)["baseline"] == words.PASSED

    def test_the_touchpad_lines_declare_the_witness_the_decisions_file_points_at(self):
        """Read from the repo's own checklist, because a declaration that drifts from the decision is the defect."""
        recordable, _keyless = sessions.lines(checklist.load_manifest(REPO / "checklists", SUITE))
        keys = {line["id"] for line in recordable}
        assert keys == {"touchpad.click_behaviour", "touchpad.two_finger_scroll"}, \
            f"the checklist declares these as the hand lines: {sorted(keys)}"
        for key in keys:
            assert sessions.capture_for(key)["command"] == "libinput debug-events", key

    def test_the_capture_commands_detach_and_stop_their_own_process(self):
        commands = sessions.capture_commands("manual-20261231T100000Z-abcdef", HAND_KEY, "libinput debug-events")
        assert "setsid nohup" in commands["start"], "the capture has to outlive the ssh call that started it"
        assert "sudo -n" in commands["start"], "it asks for no password: a session is outside a run's sudoers grant"
        assert f"kill $(cat {commands['path']}.pid" in commands["stop"], "it stops the capture it started"
        assert commands["path"].startswith("/tmp/gui-testing-manual-20261231T100000Z-abcdef-"), commands["path"]


class TestTheVocabularyCarriesIt:
    """Criterion 9: one status vocabulary, and a new kind of object has to join it, not invent one."""

    def test_both_session_states_are_in_the_glossary(self):
        terms = {term for _family, term, _meaning in words.glossary()}
        assert words.SESSION_OPEN in terms and words.SESSION_SEALED in terms

    def test_neither_session_state_is_green(self):
        assert words.colour(words.SESSION_OPEN) == "unknown", "an open session is waiting, and amber is waiting"
        assert words.colour(words.SESSION_SEALED) == "notrun", \
            "a sealed session is not a judgement about the product; green belongs to passed and proven"

    def test_the_session_states_are_the_only_two_there_are(self):
        assert words.SESSION_STATES == (words.SESSION_OPEN, words.SESSION_SEALED)


class TestTheCampaignRecordHearsAboutIt:
    """A session is campaign activity, so it belongs in the campaign's own timeline."""

    def test_opening_and_sealing_are_both_in_the_campaign_s_activity(self, tmp_path):
        store = Store(tmp_path / "store")
        camp = pair(store)
        complete(store, camp["id"], "baseline")
        texts = " | ".join(str(event.get("text")) for event in store.campaign(camp["id"])["events"])
        assert "a manual session for the baseline side was opened" in texts, texts
        assert "the manual session for the baseline side was sealed: 1 of 1 line(s) recorded" in texts, texts
