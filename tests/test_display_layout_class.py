"""Layout classification - the grammar for "what an arrangement IS" - pinned offline.

The overlap incident of 2026-12-28 (26.04: two enabled heads at (0,0) after a disable/enable round
trip) asked for words the harness did not have.  These fixtures encode the distinctions: a
side-by-side pair of **different-height** panels leaves an L-shaped hole in the bounding box and is
CONTIGUOUS, while rectangles that do not touch are a GAP; intersecting rectangles are OVERLAP unless
position **and** size match, which is a mirror configuration.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_display_layout_class.py -q
"""
from __future__ import annotations

from harness.cosmic import displays


class FakeOut:
    def __init__(self, name, pos, size, enabled=True):
        self.name = name
        self.position = pos
        self.logical = size
        self.enabled = enabled


def _classify(monkeypatch, outputs):
    monkeypatch.setattr(displays, "cosmic_randr", lambda: list(outputs))
    return displays.layout_report_boxes()


class TestLayoutClassification:
    def test_different_height_panels_touching_side_by_side_are_contiguous(self, monkeypatch):
        # The exact 24.04 lab layout: HDMI 1920x1200 at (0,0), eDP 960x600-logical at (1920,0).
        # Bounding-box arithmetic would call the L-shaped hole a gap; touching is the right claim.
        got = _classify(monkeypatch, [FakeOut("HDMI-A-1", (0, 0), (1920, 1200)),
                                      FakeOut("eDP-1", (1920, 0), (960, 600))])
        assert got["class"] == "CONTIGUOUS", got

    def test_disjoint_rectangles_are_a_gap(self, monkeypatch):
        got = _classify(monkeypatch, [FakeOut("A", (0, 0), (1920, 1200)),
                                      FakeOut("B", (2020, 0), (1920, 1200))])
        assert got["class"] == "GAP", got
        assert got["gap_px"] == (100, 0), got

    def test_intersecting_sizes_at_one_origin_is_the_incident_overlap(self, monkeypatch):
        # Measured 26.04: eDP 1707x1067-logical and HDMI 2560x1440 both at (0,0).
        got = _classify(monkeypatch, [FakeOut("eDP-1", (0, 0), (1707, 1067)),
                                      FakeOut("HDMI-A-1", (0, 0), (2560, 1440))])
        assert got["class"] == "OVERLAP", got
        assert got["overlap_px"] == 1707 * 1067, got
        assert sorted(got["pair"] or []) == ["HDMI-A-1", "eDP-1"], got

    def test_identical_position_and_size_is_mirror_like_not_overlap(self, monkeypatch):
        got = _classify(monkeypatch, [FakeOut("A", (0, 0), (1920, 1080)),
                                      FakeOut("B", (0, 0), (1920, 1080))])
        assert got["class"] == "MIRROR-LIKE", got

    def test_stacked_touching_is_contiguous(self, monkeypatch):
        got = _classify(monkeypatch, [FakeOut("A", (0, 0), (1920, 1080)),
                                      FakeOut("B", (0, 1080), (1920, 1080))])
        assert got["class"] == "CONTIGUOUS", got

    def test_disabled_heads_do_not_count(self, monkeypatch):
        # The disabled head holding (0,0) was part of the incident's confusion; a classifier that
        # counted it would have called the pre-incident single-panel layout an overlap.
        got = _classify(monkeypatch, [FakeOut("eDP-1", (0, 0), (1707, 1067)),
                                      FakeOut("HDMI-A-1", (0, 0), (2560, 1440), enabled=False)])
        assert got["class"] == "CONTIGUOUS", got
