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
    def test_the_probe_noise_is_stereo_low_level_and_steady(self, tmp_path):
        path = audio.noise_wav_fallback(str(tmp_path / "n.wav"), rate=8000)
        with wave.open(path) as src:
            assert src.getnchannels() == 2 and src.getframerate() == 8000
            assert src.getnframes() == int(8000 * audio.NOISE_SECONDS)
            import array

            samples = array.array("h")
            samples.frombytes(src.readframes(src.getnframes()))
            loud = [s for s in samples[::2] if s != 0]
            assert loud, ("noise means signal throughout - no silent gaps (the old silence tail "
                          "was the chime era's answer; steady is what the meters read)")
            assert max(abs(s) for s in samples) <= audio.NOISE_PEAK + 1, (
                "nothing plays louder than the -32 dBFS rule")

    def test_sink_states_come_from_the_short_listing(self, monkeypatch):
        canned = ("60\talsa_output.hdmi\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n"
                  "61\talsa_output.analog\tPipeWire\ts32le 2ch 48000Hz\tRUNNING\n")
        monkeypatch.setattr(audio, "run_witness",
                            lambda cmd, **kw: {"stdout": canned, "answer": canned, "rc": 0})
        assert audio.sink_states() == {"alsa_output.hdmi": "SUSPENDED", "alsa_output.analog": "RUNNING"}

    def test_the_sound_page_fixture_holds_the_sink_live_and_cleans_up(self):
        body = CONFTEST.read_text().split("def probe_streams_running")[1].split("def sound_page")[0]
        assert "start_streams(2)" in body, ("two concurrent streams - the manual method's structure, "
                                            "without the browser or the network")
        assert "finally" in body and "stop_streams" in body, "streams never outlive the item"
        assert "sink_states()" in body, ("the state the reading was taken in is printed with every run: "
                                         "a SUSPENDED-sink witness and a RUNNING-sink witness are not "
                                         "the same measurement")
        page = CONFTEST.read_text().split("def sound_page")[1]
        assert "probe_streams_running" in page, ("every Sound item reaches the page with the streams "
                                                 "up - the live-sink regime is the default")


class TestStopStreamsCannotMatchItself:
    def test_the_kill_pattern_follows_the_bracket_rule(self):
        src = Path(audio.__file__).read_text()
        body = src.split("def stop_streams")[1].split("def sink_states")[0]
        assert "pw-[p]lay" in body, ("the bracketed pattern keeps pkill -f from matching its own "
                                     "command line - the rule measured for pgrep everywhere else")


class TestStreamPresenceIsWaitedForNotGuessed:
    """A single read cannot tell "not yet" from "never", and the caller's skip is about to claim one.

    Measured 2026-12-29 on 10.17.90.120: `start_streams()` returns when the players are launched and the
    sink inputs exist two seconds later.  `probes/sound_apps_rows.py` read immediately, got `{}`, and
    printed "no named streams on this box" about a box whose streams were starting fine.
    """

    def test_it_waits_and_says_how_long_it_waited(self, monkeypatch):
        answers = [{}, {}, {"probe-stream-a": {"index": 1}, "probe-stream-b": {"index": 2}}]
        calls = {"n": 0}

        def fake_probe():
            answer = answers[min(calls["n"], len(answers) - 1)]
            calls["n"] += 1
            return dict(answer)

        monkeypatch.setattr(audio, "probe_streams", fake_probe)
        settled = audio.wait_for_streams(("probe-stream-a", "probe-stream-b"), timeout=6.0, interval=0.05)
        out = settled["inputs"]
        assert "probe-stream-a" in out and "probe-stream-b" in out, \
            f"a stream that appears 2 s later is present; the waiter saw {out}"
        assert calls["n"] >= 3, "it re-asked rather than reading once"
        assert settled["wait"] > 0, "the wait is reported, so a witness can be read in the state it was taken"
        assert settled["missing"] == []

    def test_the_server_mapping_is_handed_on_unchanged(self, monkeypatch):
        """The envelope is not decoration: mixing the wait into the mapping broke a passing item.

        Measured in hub run `20261229T102735Z-95c21f`: the waiter put `_wait` (a float) into the same dict it
        returned, and `test_streams_appear_on_the_applications_subpage` did `v.get("volume_pct")` over every
        value - `AttributeError: 'float' object has no attribute 'get'`.  A harness's bookkeeping must not
        arrive dressed as a measurement, because the failure then reads as the item's.
        """
        server = {"probe-stream-a": {"index": 1}, "probe-stream-b": {"index": 2}, "_inputs": 3,
                  "_note": "3 sink inputs answered 2 distinct names"}
        monkeypatch.setattr(audio, "probe_streams", lambda: dict(server))
        settled = audio.wait_for_streams(("probe-stream-a", "probe-stream-b"), timeout=1.0, interval=0.05)
        assert settled["inputs"] == server, "the server's answer, key for key, nothing added inside it"
        assert all(isinstance(value, dict) or key.startswith("_")
                   for key, value in settled["inputs"].items())
        assert set(settled) == {"inputs", "wait", "missing"}, \
            f"what the waiter learned travels beside the answer: {sorted(settled)}"

    def test_a_box_that_never_gets_them_names_what_is_missing(self, monkeypatch):
        monkeypatch.setattr(audio, "probe_streams", lambda: {})
        settled = audio.wait_for_streams(("probe-stream-a", "probe-stream-b"), timeout=0.2, interval=0.05)
        assert settled["missing"] == ["probe-stream-a", "probe-stream-b"], (
            "an empty answer after the whole budget is a settled fact about the box, and the caller's "
            "skip should cite it rather than a first read's silence")
        assert settled["wait"] >= 0.2
        assert settled["inputs"] == {}

    def test_the_callers_use_the_waiter(self):
        probe = (REPO / "probes" / "sound_apps_rows.py").read_text()
        item = (REPO / "tests" / "cosmic-settings" / "test_sound_applications.py").read_text()
        fixture = (REPO / "tests" / "cosmic-settings" / "conftest.py").read_text()
        for name, text in (("probes/sound_apps_rows.py", probe),
                           ("test_sound_applications.py", item),
                           ("tests/cosmic-settings/conftest.py", fixture)):
            assert "wait_for_streams" in text, (f"{name} reads stream presence - it must use the waiter, "
                                                "or the 2026-12-29 race comes back")
