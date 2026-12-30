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

from harness.cosmic.rows import (  # noqa: E402
    switch_aim_for,
    switch_shapes,
    toggle_aim_for,
    toggle_pills,
    toggle_state_at,
)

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


def frame_with(boxes, *, size=(3500, 1300), background=(30, 31, 39), colour=(98, 201, 215)):
    """A stand-in page: a background and the rectangles to look for.

    The default rectangle is the measured **on** colour (98, 201, 215); `colour=(141, 141, 141)` draws the measured
    **off** track.  Those two colours are the rule's whole difference between an on switch and an off one, so both are
    drawn here rather than asserted from a description.
    """
    from PIL import Image, ImageDraw

    image = Image.new("RGB", size, background)
    drawer = ImageDraw.Draw(image)
    for box in boxes:
        drawer.rectangle([box[0], box[1], box[0] + box[2] - 1, box[1] + box[3] - 1], fill=colour)
    return image


class TestThePixelRuleFindsWhatOcrDidNot:
    """The card's toggle is a picture OCR reads as **nothing**, so the geometry rule needs the frame.

    Measured 2026-12-30 on 10.17.90.120, bundle `20261230T200704Z-9a5ab9`: the Wi-Fi card's radio toggle is
    `[3280, 315, 48, 24]` of accent pixels, and tesseract emitted **no word** there - while on the applet page above it
    emitted `Ol`.  So the word rule reported "no switch shape on the page at all" about a page that visibly has one, and
    a toggle test written against that report would have skipped a control that exists.  These pins are the frame rule,
    with the numbers from that frame.
    """

    CARD_BOX = [2660, 200, 760, 1000]
    #: the toggle as measured, and the two `Wi-Fi` words on the same card: the title and the row's label
    PILL = [3280, 315, 48, 24]
    TITLE = {"word": "Wi-Fi", "box": [2701, 257, 57, 18]}
    ROW_LABEL = {"word": "Wi-Fi", "box": [2700, 326, 44, 14]}

    def test_the_measured_toggle_is_found_in_the_frame(self):
        pills = toggle_pills(frame_with([self.PILL]), self.CARD_BOX)
        assert len(pills) == 1, f"one toggle on that card: {pills}"
        box, aim = pills[0]["box"], pills[0]["aim"]
        assert abs(box[0] - 3280) <= 3 and abs(box[1] - 315) <= 3, f"the pill is where the frame says: {box}"
        assert aim == [3304, 327], f"the aim is the pill's centre: {aim}"

    def test_the_aim_pairs_with_the_row_label_and_not_the_card_title(self):
        """Two words read `Wi-Fi` on this card; only one of them has the toggle on its row.

        The distances are measured: the pill's centre (y 326) is 6 px from the row label and 59 px from the title, so a
        pairing without a cap would press whatever sorted first.
        """
        aim, why = toggle_aim_for(frame_with([self.PILL]), [self.TITLE, self.ROW_LABEL], "Wi-Fi", box=self.CARD_BOX)
        assert aim == [3304, 327], f"the row label's toggle: {aim} ({why})"
        assert "6 px away" in why, f"the pairing distance is printed with the aim: {why}"

    def test_the_window_accent_border_is_not_a_toggle(self):
        """This window draws its own accent line a few pixels right of the card.

        It is 2 px wide and the height of the window, and a rule that called it a toggle would aim at the frame - which
        is why width is a constraint and not a hint.
        """
        pills = toggle_pills(frame_with([[3385, 210, 3, 980]]), self.CARD_BOX)
        assert pills == [], f"a 3x980 accent line is the window, not a control: {pills}"

    def test_a_wide_accent_bar_is_not_a_toggle(self):
        pills = toggle_pills(frame_with([[3100, 315, 240, 24]]), self.CARD_BOX)
        assert pills == [], f"240 px wide is a bar, not a switch: {pills}"

    def test_a_label_with_no_toggle_on_its_row_is_refused(self):
        """`Known networks` has a network row, not a switch, and saying so is the whole job."""
        words = [self.TITLE, self.ROW_LABEL, {"word": "Known", "box": [2699, 392, 55, 13]}]
        aim, why = toggle_aim_for(frame_with([self.PILL]), words, "Known", box=self.CARD_BOX)
        assert aim is None, f"the network row has no toggle; got {aim}"
        assert "beyond one row pitch" in why, f"the refusal names the distance rule it applied: {why}"

    def test_no_pill_says_the_page_did_not_show_an_on_switch_never_that_it_is_off(self):
        """An unfilled rule and an off switch are different claims, and the sentence has to keep them apart.

        The off state's pixels have not been measured yet, so the rule cannot recognise them - and a report that said
        "off" from an absence would be inventing a state it never saw.
        """
        aim, why = toggle_aim_for(frame_with([]), [self.ROW_LABEL], "Wi-Fi", box=self.CARD_BOX)
        assert aim is None, aim
        assert "not the same claim as the switch being off" in why, why

    def test_a_toggle_far_outside_the_geometry_bounds_is_not_reported(self):
        """A 10x10 accent dot and a 200x200 block are both not toggles."""
        pills = toggle_pills(frame_with([[3280, 320, 10, 10], [3000, 600, 200, 200]]), self.CARD_BOX)
        assert pills == [], pills


class TestTheSwitchIsReadInBothStates:
    """Both states of the same control, from the frames of a real press.

    Bundle `20261230T201506Z-9db575` archived four frames of one cycle, and comparing them is the only way the off rule
    could be written from measurement instead of guesswork.  With the radio **on** the pill is `[3280, 315, 42, 24]`
    holding 652 accent pixels; with it **off** the pill is `[3287, 315, 41, 24]` holding 640 neutral-grey pixels
    (141, 141, 141), and no accent ones.  So the state is a colour difference at nearly the same place - and the 7 px
    the box moves is the knob sliding, which is why the region a state is read in has to be wider than the pill.
    """

    CARD_BOX = [2660, 200, 760, 1000]
    ON_PILL = [3280, 315, 42, 24]
    OFF_PILL = [3287, 315, 41, 24]
    #: A region that holds the pill in either position, which is what a caller keeps between presses.
    SWITCH_REGION = [3240, 300, 110, 55]
    ON_COLOUR = (98, 201, 215)
    OFF_COLOUR = (141, 141, 141)

    def test_the_off_switch_is_read_as_off_from_its_measured_pixels(self):
        pills = toggle_pills(frame_with([self.OFF_PILL], colour=self.OFF_COLOUR), self.CARD_BOX)
        assert len(pills) == 1, pills
        assert pills[0]["state"] == "off", pills[0]
        assert pills[0]["accent_px"] == 0, f"an off switch has no accent px: {pills[0]}"

    def test_the_same_region_reads_on_then_off_across_the_two_frames(self):
        """The witness a press test needs: one region, read twice, and the state changes."""
        before, before_why = toggle_state_at(frame_with([self.ON_PILL], colour=self.ON_COLOUR), self.SWITCH_REGION)
        after, after_why = toggle_state_at(frame_with([self.OFF_PILL], colour=self.OFF_COLOUR), self.SWITCH_REGION)
        assert (before, after) == ("on", "off"), f"{before_why} / {after_why}"
        assert "accent px" in before_why and "grey px" in before_why, f"the counts are printed, not assumed: {before_why}"

    def test_the_state_is_read_from_the_pill_not_from_a_colour_spot_check(self):
        """A single accent pixel at the switch's centre must not make the control read as on.

        Measured: the off frame holds 2 stray accent pixels inside that box, from anti-aliasing at the knob's edge.  A
        rule that sampled one pixel would have called this frame on, and a press test written against it would pass
        without the radio ever moving.
        """
        frame = frame_with([self.OFF_PILL], colour=self.OFF_COLOUR)
        from PIL import ImageDraw
        ImageDraw.Draw(frame).point((3295, 320), fill=self.ON_COLOUR)
        ImageDraw.Draw(frame).point((3295, 321), fill=self.ON_COLOUR)
        state, why = toggle_state_at(frame, self.SWITCH_REGION)
        assert state == "off", f"2 stray pixels do not outweigh 640 grey ones: {state} ({why})"

    def test_a_region_that_holds_two_toggles_says_unknown_rather_than_choosing(self):
        """Two switches in the read region means the region is wrong, and `unknown` says so."""
        frame = frame_with([[3240, 315, 42, 24], [3300, 315, 42, 24]], colour=self.ON_COLOUR)
        state, why = toggle_state_at(frame, self.SWITCH_REGION)
        assert state == "unknown", state
        assert "2 toggles" in why, why

    def test_a_region_with_nothing_in_it_is_not_reported_as_off(self):
        state, why = toggle_state_at(frame_with([]), self.SWITCH_REGION)
        assert state == "unknown", state
        assert "not the same claim as the switch being off" in why, why

    def test_a_grey_bar_that_is_not_pill_shaped_is_not_an_off_switch(self):
        """This theme draws dividers, sliders and text in neutral grey too.

        The measured pill is 48x24, about 2:1; a 240x24 grey bar is a progress track and a 20x20 grey square is an icon,
        and either one read as an off switch would let a page with no switch at all pass a toggle test.
        """
        frame = frame_with([[3100, 315, 240, 24], [3000, 400, 20, 20]], colour=self.OFF_COLOUR)
        pills = toggle_pills(frame, self.CARD_BOX)
        assert pills == [], f"neither shape is a toggle: {pills}"
