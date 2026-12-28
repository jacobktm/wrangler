"""Pins for audio probe hygiene - the loudness rule (stated 2026-12-28).

The precondition streams the Sound items need were once two 120-second sines at -13 dBFS played
through whatever volume the sink happened to sit at (40-51% on the lab boxes, and the balance
reproduction pushes higher).  The person sharing the room: "a really annoying buzz that gets
really loud ... don't do that", plus: never probe at 100% volume, don't make noise for too long,
and (settled 2026-12-28) use low-level white noise with enough structure to separate the two
streams.  These pins keep that regime intact:

- noise peaks at NOISE_PEAK=620 (~-32 dBFS): meter-readable, soft even at 150% amplification;
- low verification is WITNESSED (per-node peaks, monitor band power), never assumed;
- the two streams are different files with different app names - separation is provable;
- a sink above the cap is dropped for the streams' duration and restored when they stop;
- resource resolution never hard-fails: cache -> hub -> repo -> fallback.
"""
from __future__ import annotations

from pathlib import Path

AUDIO = Path(__file__).resolve().parents[1] / "harness" / "cosmic" / "audio.py"


class TestAudioProbeHygiene:
    def text(self):
        return AUDIO.read_text()

    def test_the_fallback_is_low_and_steady(self):
        text = self.text()
        assert "NOISE_PEAK = 620" in text, "peak ~-32 dBFS: readable on the meters, soft at 150%"
        assert "rng.randint(-NOISE_PEAK, NOISE_PEAK)" in text
        assert "default_rng(seed)" in text and "random.Random(seed)" in text, (
            "deterministic both ways: a fallback run is as readable as an asset run")
        assert "3000 * math.sin" not in text, "the unbroken sine is what earned the buzz complaint"

    def test_low_level_is_verified_not_assumed(self):
        text = self.text()
        assert "def stream_peaks()" in text and "peak:" in text, (
            "at -32 dBFS the room barely hears it, so the SERVER's meters must see it: "
            "verification at low level is a peak witness, not hope")
        conftest = (Path(__file__).resolve().parents[1] / "tests" / "cosmic-settings" /
                    "conftest.py").read_text()
        assert "peaks={stream_peaks()}" in conftest, "every sound item logs the peaks it started with"

    def test_streams_cap_and_restore_sink_volume(self):
        text = self.text()
        assert "STREAM_VOLUME_CAP_PCT = 30" in text
        start = text.index("def start_streams")
        stop = text.index("def stop_streams")
        assert "dropped_from" in text[start:stop] and 'set_volume("sink"' in text[start:stop], (
            "no probe plays through a 100% sink")
        assert "dropped_from" in text[stop:] and 'set_volume("sink"' in text[stop:], (
            "the cap is a courtesy during playback; the device returns to where it was found")

    def test_resource_resolution_never_hard_fails(self):
        text = self.text()
        order = [text.index(marker) for marker in
                 ('if cache.exists()', 'config_section("resources")', 'repo = Path',
                  'noise_wav_fallback')]
        assert order == sorted(order), "cache -> hub -> repo copy -> fallback, in that order"

    def test_the_loop_works_with_and_without_the_pw_play_flag(self):
        text = self.text()
        assert '"--loop" in' in text and "while :; do PW_APP_NAME=" in text, (
            "the shell-loop fallback keeps the per-stream app name too")

    def test_the_two_streams_are_different_by_design(self):
        # "we need 2 different ones so you can test the 2 different audio streams
        # simultaneously with enough data to separate the streams": distinct assets AND distinct
        # PipeWire names - two identical `pw-play` rows prove count, not two streams.
        audio = self.text()
        assert 'probe-noise-a.mp3' in audio and 'probe-noise-b.mp3' in audio
        assert 'application.name={app_name} media.name={app_name}' in audio, (
            "naming rides on the -P flag: measured 2026-12-28, PW_APP_NAME in the environment "
            "changes nothing on this lab's PipeWire - the pin keeps the mechanism honest")
        assert 'props = "--properties" in help_text' in audio, (
            "the flag is probed from the tool's own help, not assumed per release")
        a = (Path(__file__).resolve().parents[1] / "assets" / "probe-noise-a.mp3").read_bytes()
        b = (Path(__file__).resolve().parents[1] / "assets" / "probe-noise-b.mp3").read_bytes()
        assert a and b and a != b, "the two probe streams must be different files"

    def test_separation_is_witnessed_not_assumed(self):
        text = self.text()
        assert "def stream_bands(" in text and "pw-record" in text, (
            "one monitor recording answers both bands at -32 dBFS: narrowband power is the "
            "processing gain that verifies low-level streams apart")
        assert "application.name" in text, "peaks keyed per-stream, not one aggregate blob"


class TestPerStreamWitnesses:
    """"Vary each stream independently and verify the correct stream is altered" needs per-stream state.

    Stated 2026-12-28; these pins keep the witnesses that make it provable honest: the server's
    per-sink-input state keyed BY STREAM NAME, a name collision that is recorded rather than
    silently overwriting, restores addressed by the index the witness reported, and a per-stream
    kill whose pattern separates A from B.
    """

    def text(self):
        return AUDIO.read_text()

    def test_probe_streams_keys_by_name_and_records_collisions(self):
        text = self.text()
        assert 're.compile(r\'application\\.name\\s*=\\s*"([^"]+)"\')' in text
        assert "sink inputs answered" in text, (
            "two inputs answering the same name must not collapse into one dict entry unnoticed - "
            "the caller deciding 'are the streams distinguishable?' has to see the collision")

    def test_stream_volume_restore_uses_the_witnessed_index(self):
        text = self.text()
        assert "set-sink-input-volume {index}" in text, (
            "restoring A must not touch B: the address is the index probe_streams reported, "
            "not a pattern that could match either stream")

    def test_single_stream_stop_separates_the_streams(self):
        text = self.text()
        assert 'pkill -f "{stem}[.]"' in text, (
            "the whole asset stem distinguishes probe-noise-a from probe-noise-b, and the bracket "
            "keeps the pattern from matching its own command line")

    def test_the_applications_items_witness_the_other_stream_and_the_sink(self):
        apps = (Path(__file__).resolve().parents[1] / "tests" / "cosmic-settings" /
                "test_sound_applications.py").read_text()
        assert "both directions" in apps and "for name in STREAM_NAMES" in apps, (
            "independence needs both rows aimed - one direction passes on a shared-control bug")
        assert "also moved" in apps and "moved the SINK" in apps, (
            "the claim is that only the selected stream changed: B and the sink are asserted too")
        assert "SETUP_PCT = 50" in apps, "app sliders are never probed at 100"
