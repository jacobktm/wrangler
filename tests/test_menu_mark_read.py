"""Which row an applet menu marks, measured from ink - pinned with the geometry measured on 26.04.

Runs offline on any machine: the frames are synthetic, but every number in them is a measurement from bundle
`20261227T103944Z-b44cf9` (10.17.91.235, Pop!_OS 26.04, one output at 2560x1440).  That bundle is why this read
exists: `test_cli_profile_reflected[battery_to_performance]` **failed** there although the product was correct,
because the vision model answered `battery` for a menu whose check mark sits on High Performance - and `battery` is in
the flavor's expected set, so the first attempt was accepted as the read.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_menu_mark_read.py -q
"""
import re
from pathlib import Path

import numpy as np

from harness.gui.menu_read import (
    group_rows,
    ink_bands,
    read_marked_row,
)

REPO = Path(__file__).resolve().parent.parent

# Measured in that bundle's archived frame: the menu opened by the battery-applet click occupies x 2160-2560, and its
# three entries ink at these y ranges (label plus description merged).
MENU_BOX = [2160, 40, 400, 580]
ENTRY_ROWS = [(141, 171), (194, 225), (248, 279)]
MARK_BAND = (258, 265)
MARK_X = (2505, 2545)


def _frame(entries=ENTRY_ROWS, marks=((MARK_BAND, 2),), size=(1440, 2560)) -> np.ndarray:
    """A dark panel with entry ink and mark ink, matching the measured geometry.

    The slider row the real menu carries below the profiles is drawn too - track at x 2240-2420, value digits at x
    2470-2530, both at y 319-330 - because that row's digits reach into the mark column, and a first version of the
    read counted the row as a fourth entry and the digits as its mark.

    `marks` entries are `(band, which entry)`; the band is drawn inside that entry, as the real menu draws its
    check mark beside the selected row.
    """
    frame = np.full((size[0], size[1], 3), 28, dtype=np.uint8)
    for start, end in entries:
        frame[start:end + 1, 2170:2420] = 235
    frame[319:331, 2240:2420] = 150   # the measured slider track
    frame[319:331, 2470:2530] = 235   # the measured "10%" value text
    for (start, end), which in marks:
        if which < 0 or which >= len(entries):
            continue
        entry_start, entry_end = entries[which]
        top = max(entry_start, start)
        bottom = min(entry_end, end)
        if bottom >= top:
            frame[top:bottom + 1, MARK_X[0]:MARK_X[1]] = 235
    return frame


class TestTheMarkIsMeasuredNotRead:
    def test_the_measured_geometry_yields_the_third_row(self):
        result = read_marked_row(_frame(), MENU_BOX, expected_rows=3)

        assert result["rows"] == [list(row) for row in ENTRY_ROWS], (
            f"the entries must come out where they were measured: {result['rows']}")
        assert result["marked"] == 2, (
            f"High Performance is the third entry, and its mark ink measured y {MARK_BAND}: {result}")
        assert result["note"] is None

    def test_a_mark_on_another_row_is_read_as_that_row(self):
        """The read has to follow the ink, not a remembered answer."""
        result = read_marked_row(_frame(marks=[((145, 152), 0)]), MENU_BOX, expected_rows=3)

        assert result["marked"] == 0, f"the mark was drawn in the first entry: {result}"

    def test_a_label_and_its_description_are_one_entry(self):
        """Measured: 7-9 px within an entry, 23 px between entries."""
        bands = [(141, 153), (160, 171), (194, 204), (214, 225), (248, 261), (268, 279)]

        assert group_rows(bands) == [list(row) for row in ENTRY_ROWS], (
            "six ink bands, three entries: an entry is a row, a description is not a second row")

    def test_no_mark_ink_says_so_without_claiming_nothing_is_selected(self):
        result = read_marked_row(_frame(marks=[]), MENU_BOX, expected_rows=3)

        assert result["marked"] is None
        assert "no mark ink" in (result["note"] or ""), (
            f"an absent mark needs a stated reason: {result['note']!r}")

    def test_two_marks_are_not_resolved_into_a_winner(self):
        """A menu showing two checks is a broken read or a broken menu, and either way it is not a selection."""
        result = read_marked_row(_frame(marks=[(MARK_BAND, 2), ((145, 152), 0)]), MENU_BOX, expected_rows=3)

        assert result["marked"] is None, f"{result}"
        assert "entries carry mark ink" in (result["note"] or ""), (
            f"the reason has to name the count it measured: {result['note']!r}")

    def test_a_menu_of_the_wrong_shape_is_named_rather_than_measured(self):
        result = read_marked_row(_frame(entries=ENTRY_ROWS[:2]), MENU_BOX, expected_rows=3)

        assert "expected 3" in (result["note"] or ""), (
            f"three rows were asked for and two were found: {result['note']!r}")

    def test_the_slider_row_is_neither_an_entry_nor_a_mark(self):
        """Measured: the profile entries ink 31-32 px; the slider row is 12 px and its `10%` reaches the mark column.

        A first version of this read had no height floor, counted that row as a fourth entry, found its digits inside
        it, and reported the **value text** as the selected profile.  The pin is the failure.
        """
        result = read_marked_row(_frame(), MENU_BOX, expected_rows=3)

        assert len(result["rows"]) == 3, f"the 12 px slider row is not a menu entry: {result['rows']}"
        assert result["marked"] == 2, f"the value digits are not a mark: {result['mark_bands']}"
        assert (319, 330) in [tuple(band) for band in result["mark_bands"]], (
            "the digits do ink the mark column - what excludes them is that no entry covers that y range")

    def test_ink_bands_report_frame_coordinates_not_slice_offsets(self):
        bands = ink_bands(_frame(), 2160, 2440, 40, 620)

        assert bands and bands[0][0] >= 141, f"bands must be in frame y: {bands[:3]}"


class TestAModelWordAloneCannotFailTheProduct:
    """The wiring that made that bundle's failure wrong, pinned against the source.

    Behaviour needs the desktop, so these check the shape of the reasoning: a disagreement between the model's word
    and the target has to be put to the menu's pixels, and an unmeasurable mark has to end as "no witness" rather than
    as a product verdict.
    """

    def test_the_verification_asks_the_pixels_before_failing(self):
        source = (REPO / "workflows" / "system76_power" / "transitions.py").read_text()
        gate = source.split("if value != target.lower():")[1].split("verified = (value == target.lower())")[0]

        assert "read_menu_selection" in gate, (
            "the model's word and the CLI switch disagreed; the next witness has to be the mark in the menu")
        assert "skipped" in gate, (
            "and an unmeasurable mark has to come back as no witness, not as a failure")

    def test_the_inconclusive_case_skips_instead_of_passing(self):
        test = (REPO / "tests" / "system76-power" / "test_cli_full.py").read_text()
        body = test.split("def test_cli_profile_reflected")[1].split("def ")[0]

        assert re.search(r'if \(res\.data or \{\}\)\.get\("skipped"\):[\s\S]{0,400}?pytest\.skip', body), (
            "a profile item with no witness must be reported as skipped - passing it would count an unreadable "
            "applet as a verified reflection")

    def test_the_persisted_outcome_keeps_verified_none(self):
        """`bool(res.success)` would turn "no witness" into a verified reflection in the aggregate."""
        source = (REPO / "workflows" / "system76_power" / "cli.py").read_text()
        block = source.split("def verify_cli_profile_reflected")[1].split("def verify_all_cli_profiles")[0]

        assert '"verified": verified' in block and "bool(res.success)" not in block, (
            "the state file has to keep three states: verified, not verified, and not seen")
