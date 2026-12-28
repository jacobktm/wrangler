"""Pins for audio probe hygiene - the loudness rule (stated 2026-12-28).

The precondition streams the Sound items need were once two 120-second sines at -13 dBFS played
through whatever volume the sink happened to sit at (40-51% on the lab boxes, and the balance
reproduction pushes higher).  The person sharing the room: "a really annoying buzz that gets
really loud ... don't do that", plus two more rules: never probe at 100% volume, and probes run
only as long as verifying the slider needs.  These pins keep the quiet form quiet:

- the synthesized fallback peaks at ~900/32767 (-31 dBFS), never the old 3000;
- streams play a chime with SILENCE in it, not an unbroken tone;
- a sink above the cap is dropped for the streams' duration and restored when they stop;
- resource resolution never hard-fails: cache -> hub -> repo -> fallback.
"""
from __future__ import annotations

from pathlib import Path

AUDIO = Path(__file__).resolve().parents[1] / "harness" / "cosmic" / "audio.py"


class TestAudioProbeHygiene:
    def text(self):
        return AUDIO.read_text()

    def test_the_fallback_is_quiet(self):
        text = self.text()
        assert "int(900 * env * v)" in text, "peak amplitude ~-31 dBFS, not the old 3000/32767"
        assert "3000 * math.sin" not in text, "the unbroken sine is what earned the buzz complaint"

    def test_the_probe_sound_is_announced_then_silent(self):
        text = self.text()
        # "the stream is the witness; the sound is a one-time courtesy": one pluck, then a
        # silence tail measured in MINUTES, so the file outlives an item without making noise.
        assert "[0] * int(178.0 * rate)" in text, "the fallback body is silence, not signal"
        assert "pluck(0.2) + [0]" in text, "exactly one announced pluck in the fallback"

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
                  'quiet_wav_fallback')]
        assert order == sorted(order), "cache -> hub -> repo copy -> fallback, in that order"

    def test_the_loop_works_with_and_without_the_pw_play_flag(self):
        text = self.text()
        assert '"--loop" in' in text and "while :; do pw-play" in text

    def test_the_chime_asset_announces_then_runs_silent(self):
        asset = Path(__file__).resolve().parents[1] / "assets" / "probe-chime.mp3"
        assert asset.exists() and asset.stat().st_size > 500_000, (
            "the asset includes its silence tail (the stream must outlive the item quietly) "
            "and seeds the hub's /resources copy")
