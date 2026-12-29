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
