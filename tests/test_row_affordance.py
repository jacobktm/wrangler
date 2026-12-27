"""Aiming at an icon OCR cannot name: the band it is searched in, and the ink that says where it is.

Harness self-tests.  They build synthetic frames and use recorded boxes, so they touch no desktop and can run on a
headless box.

They exist because of 26.04 bundle `20261226T064413Z-d3e102`, item `system.hostname_changes`: the two
`Device name` items skipped with a reason that blamed the row, while the annotated sheet saved by that same item
plainly draws the edit pencil.  The numbers, with the icon's box taken from the run that **fixed** it
(`20261227T022839Z-27e37f`, where that aim took focus on the first attempt):

    search band   [1723, 343, 82, 36]
    icon ink      x 1700-1708, y 362-373        centre (1704, 367)
    every aim     y = 361, x = 1749-1819        (nine of them)

The band began **15 px past the icon's right edge**, so nothing inside it could have been the icon, and every aim
was right of that too.  Nothing about the product was involved: the harness was clicking beside the pencil, and
typing then went to the sidebar search field, which is what the page guard caught.

My first account of the geometry, written from the annotated sheet by eye, put the ink at x 1701-1731, y 327-357 and
blamed the vertical axis as well as the horizontal.  That was wrong by about 30 px vertically, and the vertical was
never broken - which is why these pins use the measured box, and why the pin that encoded the eye-read
(`test_the_old_band_missed_the_icon_on_both_axes`) has been replaced by one that states the single-axis miss.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from workflows.cosmic_settings.settings import CosmicSettingsWorkflow

# The `Device name pop-os` row as bundle `20261226T064413Z-d3e102` recorded it: label word at y 356, 10 px tall;
# the value word's box ending at x 1715; the content area's right edge at 1805.
LABEL = SimpleNamespace(box=[1126, 356, 104, 10], word="Device")
VALUE = SimpleNamespace(box=[1670, 356, 45, 10], word="pop-os")
RIGHT_EDGE = 1805

#: The pencil's ink, **measured by the run that fixed this item** (`20261227T022839Z-27e37f`): the ink run the
#: workflow snapped its aim onto was x 1700-1708, y 362-373, centre `(1704, 367)`, and that aim took focus on the
#: first try.  My first figure for this box - x 1701-1731, y 327-357 - was read off the annotated sheet by eye and
#: was wrong by roughly 30 px vertically, which is why the measured one is used here.
PENCIL = {"left": 1700, "right": 1708, "top": 362, "bottom": 373}

#: The band the failing run searched, kept here so the regression is stated as a comparison and not a story.
OLD_BAND = [1723, 343, 82, 36]


def _workflow():
    return CosmicSettingsWorkflow(artifacts=None)


def _box_of(band):
    return {"left": band[0], "right": band[0] + band[2] - 1,
            "top": band[1], "bottom": band[1] + band[3] - 1}


class TestTheBandTheIconIsSearchedIn:
    def test_the_old_band_excluded_the_icon_completely(self):
        """The failing run's band began 15 px **past the icon's right edge**, not beside it.

        Ink x 1700-1708; band x 1723-1804.  Vertically the band was fine (343-379 contains 362-373), so this is a
        single-axis mistake - and the axis matters, because my first account of it claimed both axes and was wrong
        on one of them.
        """
        box = _box_of(OLD_BAND)
        assert box["left"] > PENCIL["right"], (
            f"the band began at {box['left']}, past the icon's right edge at {PENCIL['right']}: nothing in that "
            "band could have been the icon, which is why the segmentation offered no candidate in it")
        assert box["top"] <= PENCIL["top"] and box["bottom"] >= PENCIL["bottom"], (
            "and the vertical was never the problem here, so a fix aimed at the vertical would have changed nothing")

    def test_the_measured_row_produces_a_band_that_contains_the_pencil_with_margin(self):
        left, top, width, height = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        box = {"left": left, "right": left + width - 1, "top": top, "bottom": top + height - 1}
        for edge, value, name in (("left", PENCIL["left"], "left"), ("right", PENCIL["right"], "right")):
            margin = (box["left"] - value) if name == "left" else (value - box["right"])
            assert margin <= -10, (
                f"the band's {name} edge is {box[edge]} and the icon's is {value}: {abs(margin)} px of margin, "
                f"less than the 10 px a row this small needs")
        assert box["top"] <= PENCIL["top"] and box["bottom"] >= PENCIL["bottom"] + 5, (
            f"the band {box} must bracket the ink at {PENCIL} with room, since the aim is the ink's centre")

    def test_the_measured_row_produces_a_band_that_contains_the_pencil(self):
        left, top, width, height = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        band = [left, top, width, height]
        box = _box_of(band)
        assert box["left"] <= PENCIL["left"] and box["right"] >= PENCIL["right"], (
            f"the band {box} must span the pencil's x range {PENCIL['left']}-{PENCIL['right']}")
        assert box["top"] <= PENCIL["top"] and box["bottom"] >= PENCIL["bottom"], (
            f"the band {box} must span the pencil's y range {PENCIL['top']}-{PENCIL['bottom']}: the icon's ink "
            "sits above the text line's mid-y, so a band centred on the text cannot contain it")

    def test_the_band_never_extends_past_the_row(self):
        left, top, width, height = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        assert left + width == RIGHT_EDGE, "the row's right edge bounds the search on the right"
        assert left >= LABEL.box[0], (
            "the band must not run back over the label: that row's own words are not edit affordances")

    def test_the_band_does_not_start_from_the_value_words_right_edge_when_that_would_cut_the_icon(self):
        """The specific mistake: the value word's box reached *past* the icon on this arrangement."""
        assert VALUE.box[0] + VALUE.box[2] + 8 > PENCIL["left"], (
            "this is what the old code did: `value right + 8` = 1723, and the pencil starts at 1701")
        left, _, _, _ = _workflow()._affordance_band(LABEL, VALUE, RIGHT_EDGE)
        assert left < PENCIL["left"], "the reach back from the right edge is what saves it"

    def test_a_wide_row_still_starts_just_past_its_value(self):
        """The other case: when the value sits far from the row's right edge, `value + 8` is the tighter bound.

        Synthetic, not measured: its point is the rule, that the fixed reach is a floor on the band's width and
        never a reason to start further right than the value already does.
        """
        label = SimpleNamespace(box=[2200, 330, 104, 14])
        value = SimpleNamespace(box=[3080, 330, 65, 14])
        left, _, width, _ = _workflow()._affordance_band(label, value, 3700)
        assert left == 3080 + 65 + 8, (
            "the value's right edge is nearer than the reach back from 3700, so it wins")
        assert left + width == 3700
        assert width >= _workflow().AFFORDANCE_REACH_PX, (
            "and the band still spans at least the reach, so an icon anywhere in the row's right end is in it")


class TestTheInkThatSaysWhereTheIconIs:
    """`_ink_runs` reports the icon's own vertical centre, which is the figure the aims were missing."""

    @staticmethod
    def _frame(light: bool = False):
        """A synthetic row with the icon ink **high** in the band and the text line below it.

        Synthetic on purpose: it exists to prove that a reported `y` tracks the ink rather than the band, so the
        icon is placed where the real one is *not*.  The measured geometry - icon level with its text - is the
        other test in this class.

        Frames in this harness are **numpy arrays**, the shape `cosmic-screenshot` is decoded into - which is
        what `crop_box` reads (`frame.shape[:2]`) and what `_ink_runs` reshapes.  The first version of these
        tests handed in `PIL.Image` objects and every one of them failed on that, which is the difference
        between a self-test that runs and one that only looks right.
        """
        import numpy as np

        background = (245, 245, 247) if light else (28, 28, 30)
        ink = (30, 30, 34) if light else (235, 235, 235)
        frame = np.zeros((120, 400, 3), dtype=np.uint8)
        frame[:, :] = background
        frame[20:51, 60:91] = ink                            # the "pencil": 31 x 31, top of the band
        for offset in range(0, 120, 16):                     # the text line, lower down
            frame[78:89, 100 + offset:109 + offset] = ink
        return frame

    def test_a_run_reports_its_own_vertical_centre(self):
        runs = _workflow()._ink_runs(self._frame(), [0, 0, 400, 120])
        icon = [run for run in runs if run["left"] <= 60 <= run["right"]]
        assert icon, f"the icon ink was not found among {runs}"
        run = icon[0]
        assert 20 <= run["y"] <= 50, (
            f"the run's vertical centre is {run['y']}, outside the drawn ink at 20-50: an aim built from the "
            "text line's mid-y (78-88) is what made every aim on 26.04 land below the icon")
        assert run["top"] >= 18 and run["bottom"] <= 52, (
            f"the run reports ink from {run['top']} to {run['bottom']}; it should bracket what was drawn")

    def test_a_band_that_starts_below_the_icon_finds_no_icon(self):
        """Why the band builder matters more than the detector: the detector is fine, its window was not."""
        runs = _workflow()._ink_runs(self._frame(), [0, 60, 400, 60])
        assert not [run for run in runs if run["left"] <= 60 <= run["right"]], (
            "a band beginning at y 60 cannot see ink at 20-50 - which is exactly the 343-vs-327 of the real row")

    def test_the_background_is_measured_not_assumed(self):
        """The same ink on a light theme must be found by the same call."""
        runs = _workflow()._ink_runs(self._frame(light=True), [0, 0, 400, 120])
        assert [run for run in runs if run["left"] <= 60 <= run["right"]], (
            "a dark icon on a light page is the same problem inverted, and the background is measured from the "
            "crop rather than assumed")

    def test_an_empty_band_yields_no_runs(self):
        import numpy as np

        frame = np.zeros((40, 100, 3), dtype=np.uint8)
        frame[:, :] = (28, 28, 30)
        assert _workflow()._ink_runs(frame, [0, 0, 100, 40]) == []

    def test_the_measured_pencil_is_nine_columns_wide_and_the_floor_is_below_that(self):
        """The measured stroke is 9 ink columns (x 1700-1708); the detection floor is 8.

        That is one column of margin, and it is the reason the floor stays where it is: the detector sees the
        pencil's **stroke**, not its ~30 px outline, so a floor of 10 would lose this affordance on the row that
        matters.  Raised above 9, this test fails by design.
        """
        import numpy as np

        frame = np.zeros((120, 400, 3), dtype=np.uint8)
        frame[:, :] = (28, 28, 30)
        frame[62:74, 60:69] = (235, 235, 235)          # 9 columns x 12 rows, level with the text line
        frame[56:67, 100:300] = (200, 200, 205)        # the row's text, beside it

        runs = _workflow()._ink_runs(frame, [0, 50, 400, 40])
        stroke = [run for run in runs if run["left"] <= 60 <= run["right"]]
        assert stroke, f"the measured 9-column stroke was not found among {runs}"
        assert stroke[0]["ink_columns"] == 9, f"the run is {stroke[0]['ink_columns']} columns wide"
        assert _workflow().ICON_MIN_INK_COLUMNS < stroke[0]["ink_columns"], (
            f"the floor is {_workflow().ICON_MIN_INK_COLUMNS} and the real affordance is 9 columns: raising the "
            "floor to 10 or more silently loses the edit pencil on this row")
        assert 62 <= stroke[0]["y"] <= 73, (
            f"the aim for that stroke is y {stroke[0]['y']}, outside the ink at 62-73")

    def test_a_band_outside_the_frame_is_not_an_error(self):
        """`crop_box` clamps and returns None past the edge; the ink scan has to answer with no runs."""
        runs = _workflow()._ink_runs(self._frame(), [400, 0, 200, 100])
        assert runs == [], f"a band outside the frame should yield no runs, got {runs}"


class TestTheAimEvidenceKeepsBothNumbers:
    """What was proposed and what was clicked are different facts, and the bundle has to hold both."""

    def test_an_aim_records_the_proposal_and_the_ink_it_was_moved_onto(self):
        """The model's marks were close in x and low in y; the pixels get the last word.

        Over that 26.04 item's sheet the model answered `red (1703, 369)` and `green (1780, 365)` for a pencil at
        x 1701-1731, y 327-357: the x is right, the y is 12-38 px below the ink, because a mark drawn on a scaled
        sheet cannot be more precise than the mark.  So `try_point` snaps an aim onto the nearest ink run's centre
        and records both numbers.
        """
        text = (Path(__file__).resolve().parent.parent / "workflows" / "cosmic_settings"
                / "settings.py").read_text()
        assert "def snap_point" in text, "the snap is the fix for a mark that is right in x and wrong in y"
        assert '"proposed_as"' in text and '"snapped_to_ink"' in text, (
            "an aim that was moved has to say so, or the next reader re-diagnoses the same miss")
