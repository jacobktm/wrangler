"""Pins for putting probed values back - the box's owner complained that runs left them set.

Measured 2026-12-28 (bundle `6946a9`, a 33/33 pass): the aim-based volume restore left the sink at 51%
against a 40% start (`restore reached=False ... after 10 read(s)`) and the channels skewed
`{front-left: 51, front-right: 43}`, and `show_seconds = true` persisted long after its item passed.
Two rules follow: a **restore is hygiene, so it uses the mechanism with no aim error** (the server's own
`pactl` write, verified by re-reading it), and the **session reports its own residue** - an individual
test's WARNING cannot see what an interrupted run or another test left behind.
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
AUDIO = REPO / "harness" / "cosmic" / "audio.py"
VOLUME_TEST = REPO / "tests" / "cosmic-settings" / "test_sound_volume.py"
CONFTEST = REPO / "tests" / "cosmic-settings" / "conftest.py"


class TestServerSideRestore:
    def test_the_backstop_writes_with_the_server_and_verifies_by_rereading(self):
        body = AUDIO.read_text().split("def set_volume")[1].split("def amplification")[0]
        assert "set-sink-volume" in body and "set-source-volume" in body, ("the reset uses the server's "
                                                                          "own command, not an aim")
        assert "device_state(which)" in body, ("it verifies by re-reading the witness it just wrote, "
                                               "and reports ok/no rather than assuming")
        assert "AUTO_NULL" in body, ("the null fallback is never a device to restore onto - and never "
                                     "a device to measure either")

    def test_both_volume_restores_use_the_backstop(self):
        text = VOLUME_TEST.read_text()
        assert text.count("_restore_backstop(") >= 3, ("helper plus both finally-blocks: the volume item "
                                                       "and the independence item")
        assert "server-side restore" in text and "did not land either" in text, ("success and failure of "
                                                                                "the backstop are both "
                                                                                "printed")


class TestTheSessionReportsItsOwnResidue:
    def test_an_autouse_session_fixture_snapshots_and_rechecks(self):
        text = CONFTEST.read_text()
        body = text.split("def residue_report")[1].split("def cosmic")[0]
        assert "scope=\"session\", autouse=True" in text.split("def residue_report")[0][-120:], (
            "it must run for every cosmic module without anyone remembering to ask")
        assert "config_baseline" in body and "audio_baseline" in body, ("config keys AND device state are "
                                                                       "baselined before the first test")
        assert "[residue] this run LEFT" in body and "[residue] none" in body, (
            "both outcomes are stated - silence about residue is how it accumulates")

    def test_a_write_the_harness_itself_could_not_land_is_not_reported_as_the_apps_doing(self):
        """Three buckets, not two: left behind, unverifiable, and **our own restore failed**.

        Measured 2026-12-28 and again in review on 2026-12-29: a sink left at 51% against a 40% start is
        reported by the session check, but if the harness issued the `pactl` write and the server answered
        something else, the only line available said "this run LEFT these ... after restoring" - which sends
        the next person to read cosmic-settings when the thing to read is our write path.  A tooling gap
        reported as product behaviour is the same mistake as a tooling gap reported as a pass.
        """
        body = CONFTEST.read_text().split("def residue_report")[1]
        assert "restore_failed" in body and "OWN restore write" in body, ("the third bucket exists and says "
                                                                        "whose write it was")
        assert "elif attempted:" in body, ("the diff is filed against the write we just attempted, so it is "
                                           "not counted twice and not blamed on the app")
        assert "if not left and not gaps and not restore_failed" in body, ("a clean report requires all three "
                                                                          "buckets to be empty")

    def test_the_sound_half_of_the_report_cannot_be_silenced_by_its_own_bug(self):
        """A self-report that dies leaves no line, and no line reads as clean.

        Measured 2026-12-29 (run `20261229T042757Z-686942`): a `TypeError` inside the per-channel restore
        propagated out of the session fixture's teardown, so the collected `run.log` contained **no `[residue]`
        line at all** and the hub's own read-back reported "residue lines: 0" - indistinguishable from a run
        that left nothing behind.  The device check now catches its own failure and files it as a gap.
        """
        body = CONFTEST.read_text().split("def residue_report")[1]
        assert "the sound check itself failed" in body and "NOT counted as clean" in body, (
            "the failure is reported in the same channel as every other residue finding")
        assert "except Exception" in body, ("the arithmetic that can raise is inside the guard, not outside it")


class TestThePercentsAreReadAsTheShapeTheyArriveIn:
    """Behaviour pins, not source-text pins: the words in the source were already right when it crashed.

    The 2026-12-29 failure is a lesson about this file's own method.  Everything above this class reads
    `audio.py` for `"set-sink-volume"` and `"device_state(which)"` - and all of it passed on a function that
    raised `TypeError` on its only per-channel call.  A pin that reads the source can only ever prove the words
    are there; the arithmetic has to be run.
    """

    def test_channel_percents_reads_the_shape_device_state_actually_returns(self):
        from harness.cosmic.audio import channel_percents

        state = {"name": "@DEFAULT_SINK@", "percent": 50,
                 "channels": {"front-left": {"raw": 32768, "percent": 50, "db": -10.5},
                              "front-right": {"raw": 32768, "percent": 50, "db": -10.5}}}
        assert channel_percents(state) == {"front-left": 50, "front-right": 50}
        assert channel_percents({"channels": {"front-left": 43}}) == {"front-left": 43}, (
            "a plain map is the other shape callers hand over, and both are callers' reality")
        assert channel_percents(None) == {} and channel_percents({"channels": {}}) == {}
        read = channel_percents({"channels": {"front-left": {"percent": None},
                                              "front-right": {"percent": "65"},
                                              "aux": {"percent": True}}})
        assert read == {"front-right": 65}, ("a missing number and a boolean are not percents; text that says "
                                             "a number is")

    def test_target_percents_names_a_number_or_says_there_is_none(self):
        from harness.cosmic.audio import target_percents

        assert target_percents({"front-left": {"percent": 40}, "front-right": {"percent": 40}}) == (
            {"front-left": 40, "front-right": 40}, None)
        assert target_percents(35) == ({}, 35)
        assert target_percents("35") == ({}, 35)
        assert target_percents({"name": "@DEFAULT_SINK@", "channels": {}}) == ({}, None), (
            "a whole `device_state` handed over by mistake is refused, not raised on")

    def test_a_write_is_verified_channel_by_channel_and_never_raises(self, monkeypatch):
        """The crash, the fix, and the report-when-refusing, against a stand-in sound server."""
        from harness.cosmic import audio

        written: list[str] = []
        answered = {"channels": {"front-left": {"percent": 40}, "front-right": {"percent": 40}}}

        monkeypatch.setattr(audio, "default_device", lambda which: "@DEFAULT_SINK@")
        monkeypatch.setattr(audio, "run_witness",
                            lambda command, **kw: written.append(command) or {"stdout": ""})
        monkeypatch.setattr(audio, "device_state", lambda which: dict(answered))

        # The exact shape that raised on 2026-12-29: `device_state()["channels"]`, a map of maps.
        state = {"channels": {"front-left": {"raw": 32768, "percent": 40, "db": -10.5},
                              "front-right": {"raw": 32768, "percent": 40, "db": -10.5}}}
        result = audio.set_volume("sink", state["channels"])
        assert written and "set-sink-volume" in written[0] and "40% 40%" in written[0], written
        assert result["ok"] is True, result

        answered["channels"] = {"front-left": {"percent": 51}, "front-right": {"percent": 43}}
        result = audio.set_volume("sink", {"front-left": {"percent": 40}, "front-right": {"percent": 40}})
        assert result["ok"] is False, ("the server answered something else - the whole point of re-reading "
                                      "the witness it just wrote")
        assert "51" in result["note"] and "43" in result["note"], ("the note carries what the server said, "
                                                                  "so the next person is not guessing")

        result = audio.set_volume("sink", {"name": "@DEFAULT_SINK@", "note": "no channels"})
        assert result["ok"] is False and "no percent to write" in result["note"], (
            "a target with no number is refused in the field the caller reads, and no exception escapes")
