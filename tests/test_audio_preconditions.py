"""Pins for the audio preconditions: a real device, and the state the reading was taken in.

Measured 2026-12-28 (24.04, late in a decaying session): `pactl list cards short` answered nothing and
the only sink was PipeWire's `auto_null` fallback - which answers volume queries like a real device, so
a row measured against it would be measured against a thing that swallows sound.  Separately: every
automated audio reading so far was taken with both sinks `SUSPENDED`, while the audio checks are done
**by hand** with real streams - "more than one YouTube video in Firefox tabs".  The balance presses
that left the channels stuck (`b50259`/`82da46`) have only ever been witnessed suspended.  So the
harness treats `auto_null` as **no device** (skip) and reproduces the manual method's structure - two
concurrent streams - as two looping, band-limited, low-level noise streams with distinct PipeWire
app names (see `test_audio_hygiene_pins` for the loudness/separation rules), printing the sink state
with every run so a witness answer can be read in the state it was taken in.
"""
from __future__ import annotations

import wave
from pathlib import Path

from harness.cosmic import audio

REPO = Path(__file__).resolve().parents[1]
CONFTEST = REPO / "tests" / "cosmic-settings" / "conftest.py"


class TestAutoNullIsNoDevice:
    def test_the_null_fallback_skips_instead_of_answering(self, monkeypatch):
        monkeypatch.setattr(audio, "default_device", lambda which: audio.AUTO_NULL)
        state = audio.device_state("sink")
        assert state.get("channels") == {}, ("auto_null reports volumes like a real sink; treating it as "
                                             "a device would measure the lab, not the product")
        assert "no real output device" in state.get("note", "")


class TestTheStreamsReproduceTheManualMethod:
    def test_two_tones_are_written_stereo_and_playable(self, tmp_path):
        path = audio.tone_wav(str(tmp_path / "t.wav"), seconds=1, hz=330, rate=8000)
        with wave.open(path) as src:
            assert src.getnchannels() == 2 and src.getframerate() == 8000
            assert src.getnframes() == 8000

    def test_sink_states_come_from_the_short_listing(self, monkeypatch):
        canned = ("60\talsa_output.hdmi\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
                  "61\talsa_output.analog\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n")
        monkeypatch.setattr(audio, "run_witness",
                            lambda cmd, **kw: {"stdout": canned, "answer": canned, "rc": 0})
        assert audio.sink_states() == {"alsa_output.hdmi": "SUSPENDED", "alsa_output.analog": "RUNNING"}

    def test_the_sound_page_fixture_holds_the_sink_live_and_cleans_up(self):
        body = CONFTEST.read_text().split("def sound_page")[1]
        assert "start_streams(2)" in body, ("two concurrent streams - the manual method's structure, "
                                            "without the browser or the network")
        assert "finally" in body and "stop_streams" in body, "tones never outlive the item"
        assert "sink_states()" in body, ("the state the reading was taken in is printed with every run: "
                                         "a SUSPENDED-sink witness and a RUNNING-sink witness are not "
                                         "the same measurement")


class TestStopStreamsCannotMatchItself:
    def test_the_kill_pattern_follows_the_bracket_rule(self):
        src = Path(audio.__file__).read_text()
        body = src.split("def stop_streams")[1].split("def sink_states")[0]
        assert "pw-[p]lay" in body, ("the bracketed pattern keeps pkill -f from matching its own "
                                     "command line - the rule measured for pgrep everywhere else")
