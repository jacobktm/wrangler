"""Pins for aiming at a switch by its measured shape, offline.

`harness.cosmic.rows.switch_shapes`/`switch_aim_for` exist because of what the clock applet's settings page
drew on 2026-12-29 (`probes/time_applet_settings.py`, bundle `time-applet-runs`): every toggle there is a
picture that OCR spells `Ol` - `[3302, 364, 36, 22]` and `[3302, 413, 36, 22]` - while the words on the same
rows are 7-14 px tall.  A rule keyed to the spelling would break the day OCR spells the same picture `0|` or
`Cl`; a rule keyed to **height and x** is a statement about the drawing.  The numbers below are the measured
ones, and the negative cases are the point: a row with no tall shape beside it must come back with a reason,
because "this row is a dropdown, not a switch" is a fact a probe can print and a test must not guess past.
"""
from __future__ import annotations

import pathlib
import sys
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.cosmic.rows import switch_aim_for, switch_shapes  # noqa: E402

#: the page's content region: its right edge (3362) is the band right edge measured in this window's rows
BOX = [2702, 250, 660, 800]

#: the applet page as measured - label words 7-14 px tall, switch shapes 22 px tall
MEASURED = [
    {"word": "Date", "box": [2726, 351, 29, 10]},
    {"word": "of", "box": [3090, 369, 12, 10]},
    {"word": "week", "box": [3107, 370, 33, 10]},
    {"word": "Ol", "box": [3302, 364, 36, 22]},
    {"word": "Ol", "box": [3302, 413, 36, 22]},
    {"word": "Seconds", "box": [3062, 419, 53, 10]},
    {"word": "First", "box": [2726, 615, 26, 10]},
    {"word": "day", "box": [2757, 615, 22, 14]},
]


class TestSwitchShapesComeFromGeometry:
    def test_the_two_measured_toggles_are_the_only_shapes(self):
        shapes = switch_shapes(BOX, MEASURED)
        assert [row["aim"] for row in shapes] == [[3320, 375], [3320, 424]], \
            "the aim is the centre of the shape OCR boxed, not a point guessed from the row's words"

    def test_no_label_word_ever_counts_as_a_switch(self):
        words = [word for word in MEASURED if word["word"] != "Ol"]
        assert switch_shapes(BOX, words) == [], \
            "a 10 px word is text: if it counted, an aim would be taken from a label"

    def test_a_word_far_from_the_right_edge_is_not_a_switch_even_when_tall(self):
        """A tall glyph in the text column is an OCR artefact, not a control."""
        assert switch_shapes(BOX, [{"word": "Ol", "box": [2740, 400, 36, 22]}]) == []

    def test_objects_and_dicts_are_the_same_word(self):
        """OCR hands back objects; the pins and the hub's records use dicts.  Both must work."""
        as_objects = [SimpleNamespace(word=word["word"], box=word["box"]) for word in MEASURED]
        assert switch_shapes(BOX, as_objects) == switch_shapes(BOX, MEASURED)


class TestTheAimComesWithItsReason:
    def test_the_seconds_row_gets_its_switch(self):
        aim, why = switch_aim_for(BOX, MEASURED, "Seconds")
        assert aim == [3320, 424], f"the switch on the `Seconds` band; got {aim} ({why})"
        assert "Ol" in why and "3302" in why, \
            f"the report names the shape it chose and where it is, so a wrong aim is auditable: {why}"

    def test_a_dropdown_row_says_it_is_not_a_switch(self):
        """`First day of week` draws no toggle - and the probe must say so rather than click something."""
        aim, why = switch_aim_for(BOX, MEASURED, "First")
        assert aim is None, "there is no switch shape on that band; clicking anyway is a guess"
        assert "dropdown" in why or "button" in why, f"the reason names what the row might be: {why}"

    def test_a_word_that_is_not_there_says_so(self):
        aim, why = switch_aim_for(BOX, MEASURED, "Fahrenheit")
        assert aim is None and "no word matching" in why, \
            "an unknown aim is never clicked, and the caller prints why"

    def test_an_empty_page_is_not_a_switch_either(self):
        assert switch_shapes(BOX, []) == [] and switch_shapes([], MEASURED) == []


class TestTheRowPitchCap:
    """A label may lean to its toggle, but not as far as its neighbour's.

    The measured applet page has a 49 px row pitch - toggle shapes at y 364 and y 413, and section rows whose
    label words sit above their own toggle: `Date` was read at y 321, 43 px above the shape at 364, while
    nothing on the page is 100 px from a toggle that belongs to it.  So the pairing cap is one row pitch
    (50 px), and these pins are the difference between "this row's switch, a little high" and "the row below's
    switch", which is the mistake that turns a toggle test into a toggle of the wrong setting.
    """

    def test_a_label_one_pitch_above_its_toggle_still_gets_that_toggle(self):
        """The `Date` word's measured y (321) with the `Seconds` label, so the pairing distance is measured."""
        words = [{"word": "Seconds", "box": [3062, 321, 53, 10]}] + [m for m in MEASURED if m["word"] == "Ol"]
        aim, why = switch_aim_for(BOX, words, "Seconds")
        assert aim == [3320, 375], f"one measured pitch up, still its own toggle: {aim} ({why})"
        assert "49 px away" in why, f"the lean is printed with the aim, so a pairing is auditable: {why}"

    def test_a_label_two_pitches_away_is_refused_rather_than_borrowed(self):
        """A word 99 px from the nearest toggle belongs to no measured row - refusing is the only safe act."""
        words = [{"word": "Seconds", "box": [3062, 518, 53, 10]}] + [m for m in MEASURED if m["word"] == "Ol"]
        aim, why = switch_aim_for(BOX, words, "Seconds")
        assert aim is None, f"99 px is not this row's switch; got {aim}"
        assert "99 px away" in why, f"the refusal says how far the nearest shape really was: {why}"
