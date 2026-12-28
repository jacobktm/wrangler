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
from workflows.system76_power.cli import System76PowerCLIWorkflow

REPO = Path(__file__).resolve().parent.parent

# Measured in that bundle's archived frame: the menu opened by the battery-applet click occupies x 2160-2560, and the
# tall regions in its label column are these eight (header, the three profile entries, two slider rows, the discrete
# GPU notice, the settings row).
MENU_BOX = [2160, 40, 400, 580]
REGIONS = [(70, 97), (141, 171), (192, 225), (248, 279), (299, 341), (358, 377), (393, 483), (497, 551)]
PROFILE_ROWS = {1: "battery", 2: "balanced", 3: "performance"}

# Measured ink in the mark column x 2496-2560 that is **not** a check mark: `10%`, `0%`, the notice's expander (two
# bands), and a settings affordance.  The check mark itself, measured at 258-265, is drawn by `marks_on` below.
NON_CHECK_INK = [(319, 330), (361, 372), (423, 431), (434, 440), (521, 526)]


def _frame(marks_on=(3,), size=(1440, 2560)) -> np.ndarray:
    """The measured menu: eight tall regions, with ink in the mark column at each measured non-check run.

    `marks_on` names region indices that carry a check-style mark; the other ink runs are always drawn, because they
    are what a positional read mistakes for marks.
    """
    frame = np.full((size[0], size[1], 3), 28, dtype=np.uint8)
    for start, end in REGIONS:
        frame[start:end + 1, 2170:2420] = 235
    for start, end in NON_CHECK_INK:
        frame[start:end + 1, 2500:2540] = 235
    for index in marks_on:
        start, end = REGIONS[index]
        frame[start + 10:start + 18, 2505:2535] = 235
    return frame


def _label_reader(known=PROFILE_ROWS):
    """A stand-in for OCR: names the region a crop falls in, exactly as a label read would."""
    def read(_frame, crop):
        top = int(crop[1])
        for index, (start, end) in enumerate(REGIONS):
            if start - 8 <= top <= end + 8:
                return known.get(index, "")
        return ""
    return read


class TestTheMarkIsMeasuredNotRead:
    def test_the_check_mark_on_the_high_performance_row_is_the_answer(self):
        result = read_marked_row(_frame(marks_on=(3,)), MENU_BOX,
                                 label_reader=_label_reader(),
                                 known_labels=["battery", "balanced", "performance"])

        assert result["marked"] == 3, (
            f"region 3 is the measured High Performance row (ink 248-279, mark ink 258-265): {result['note']}")
        assert result["note"] is None

    def test_a_positional_read_of_the_same_pixels_refuses_to_choose(self):
        """Without labels the read cannot tell a check mark from `10%`, and it must say so rather than pick one.

        This is the flaw the box caught: on the real menu, five regions carry mark ink, so "exactly one region owns
        mark ink" is not a criterion that survives contact with the applet.
        """
        result = read_marked_row(_frame(marks_on=(3,)), MENU_BOX)

        assert result["marked"] is None
        assert "carry mark ink" in (result["note"] or ""), (
            f"the refusal has to name what it counted: {result['note']!r}")

    def test_the_value_text_and_expander_never_win_once_labels_are_read(self):
        """The same ink, labelled: the non-profile regions are not selection rows at all."""
        result = read_marked_row(_frame(marks_on=()), MENU_BOX,
                                 label_reader=_label_reader(),
                                 known_labels=["battery", "balanced", "performance"])

        assert result["marked"] is None, f"no profile row is marked here: {result}"
        assert "none of the 3 selection rows" in (result["note"] or ""), (
            f"three labelled rows were found and none carries a mark: {result['note']!r}")

    def test_an_unreadable_label_is_reported_as_unreadable_not_as_unmarked(self):
        """`cannot read it` and `it is not there` stay separate claims."""
        result = read_marked_row(_frame(marks_on=(3,)), MENU_BOX,
                                 label_reader=_label_reader(known={}),
                                 known_labels=["battery", "balanced", "performance"])

        assert result["marked"] is None
        assert "no entry read as one of the expected labels" in (result["note"] or "")

    def test_a_label_and_its_description_are_one_entry(self):
        """Measured: 7-9 px within an entry, 23 px between entries."""
        bands = [(141, 153), (160, 171), (194, 204), (214, 225), (248, 261), (268, 279)]

        assert group_rows(bands) == [[141, 171], [194, 225], [248, 279]], (
            "six ink bands, three entries: an entry is a row, a description is not a second row")

    def test_a_region_shorter_than_an_entry_is_not_an_entry(self):
        """Measured: profile entries ink 31-32 px; a lone value row is 12 px."""
        assert group_rows([(141, 153), (160, 171), (300, 311)], min_height=20) == [[141, 171]], (
            "the 12 px row is the applet's value text, not a menu entry")

    def test_ink_bands_report_frame_coordinates_not_slice_offsets(self):
        bands = ink_bands(_frame(), 2160, 2440, 40, 620)

        assert bands and bands[0][0] >= 70, f"bands must be in frame y: {bands[:3]}"

    def test_a_menu_box_that_is_not_a_region_says_so(self):
        result = read_marked_row(_frame(), [2160, 40, 0, 580])

        assert result["marked"] is None and "not a region" in (result["note"] or "")


class TestNoWitnessIsNotAFailure:
    """The aggregate must not report a tooling gap as a product fault.

    Measured on 26.04, bundle `20261227T131607Z-bd7500`: both `*_to_performance` items came back inconclusive (the
    mark could not be measured), and `test_cli_profile_reflected_in_extension` **failed** with "missing: performance" -
    a sentence about COSMIC that was really a sentence about the harness.
    """

    class _FakeCLI:
        """Only `load_persisted_state` is needed by the aggregate, so that is the whole fake."""

        verify_all_cli_profiles_reflected_in_extension = (
            System76PowerCLIWorkflow.verify_all_cli_profiles_reflected_in_extension)

        def __init__(self, states):
            self._states = states

        def load_persisted_state(self, item_id, phase="state"):
            return self._states.get(item_id)

    def _states(self, performance):
        from workflows.system76_power.transitions import PERF_PROFILE_CIRCUIT

        states = {}
        for source, target in PERF_PROFILE_CIRCUIT:
            value = performance if target == "performance" else True
            states[f"cli.profile_reflected.{source}_to_{target}"] = {
                "kind": "profile_reflected", "target": target, "verified": value}
        return states

    def test_a_profile_with_no_witness_skips_instead_of_failing(self):
        workflow = self._FakeCLI(self._states(performance=None))
        res = workflow.verify_all_cli_profiles_reflected_in_extension()

        assert res.success is True, f"nothing was seen to go wrong: {res.summary}"
        assert res.data["skipped"] is True and res.data["unseen"] == ["performance"], res.data
        assert "no witness: performance" in res.summary, res.summary

    def test_a_profile_that_was_seen_not_reflecting_the_cli_fails(self):
        workflow = self._FakeCLI(self._states(performance=False))
        res = workflow.verify_all_cli_profiles_reflected_in_extension()

        assert res.success is False, f"seen and wrong is a product finding: {res.summary}"
        assert res.data["contradicted"] == ["performance"] and res.data["skipped"] is False, res.data
        assert "not reflected: performance" in res.summary, res.summary


class TestAModelWordAloneCannotCarryAVerdict:
    """The wiring that made the first bundle's failure wrong, pinned against the source.

    Behaviour needs the desktop, so these check the shape of the reasoning: the measured mark is consulted in every
    case, a failure always rests on the mark, and no witness ends as a skip rather than a verdict.
    """

    def _body(self):
        source = (REPO / "workflows" / "system76_power" / "transitions.py").read_text()
        return source.split("def validate_profile")[1].split("\n    def ")[0]

    def test_the_pixels_are_asked_whether_or_not_the_model_agrees(self):
        """A hallucinated match is as weak a witness as a hallucinated mismatch."""
        body = self._body()

        assert "read_menu_selection" in body, (
            "the mark has to be measured for every profile item, not only when the model disagrees")
        gate = body.split("read_menu_selection")[0]
        assert "if value != target.lower():" not in gate.split("if not res.success")[1], (
            "the measurement must not sit inside a disagreement branch: the pass path needs it too")

    def test_a_failure_verdict_requires_the_mark(self):
        body = self._body()
        failure = [chunk for chunk in body.split("return WorkflowResult")[1:] if "verified\": False" in chunk]

        assert failure, "validate_profile must still be able to fail a real divergence"
        for chunk in failure:
            assert "measured check mark" in chunk, (
                "every product failure has to name the mark as its witness, not the model")

    def test_the_model_word_only_path_says_so(self):
        body = self._body()

        assert "model word only" in body, (
            "when the mark cannot be measured and the model saw the target, the pass has to state that its only "
            "witness is the model's word")

    def test_no_witness_skips_instead_of_passing(self):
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

    def test_the_measurement_is_archived_even_when_it_refuses(self):
        """An inconclusive read is the read that most needs its frame kept; the first version saved nothing there.

        Split at the refusal's `return`, not at `if measured["marked"] is None:` - that substring also occurs
        inside an `elif` earlier in the body, and a pin that cuts early only proves the text before it.
        """
        source = (REPO / "workflows" / "system76_power" / "gui.py").read_text()
        body = source.split("def read_menu_selection")[1].split("def detect_graphics_mode")[0]
        refusal = body.split('summary=f"no single marked row')[0]

        assert "save_detection" in refusal and "preserve_capture" in refusal, (
            "the evidence has to be written before the refusal returns")

    def test_the_profile_tests_ask_the_pixels_not_a_model(self):
        """The transition witness and the applet test use the measured mark, and keep the no-witness state.

        Measured reason: bundle `20261227T205649Z-58fe5e` failed `battery_to_performance` through the old
        vision `look()` over the whole desktop - its archived model answers are scattered words that
        normalized to nothing - while the identical claim read correctly from ink in `fa5199`.  A product
        test that leans on a free-text description cannot tell "we could not read it" from "it is wrong".
        """
        gui = (REPO / "workflows" / "system76_power" / "gui.py").read_text()
        body = gui.split("def transition_perf_profile")[1].split("def _record_verdict")[0]

        assert "read_menu_selection" in body and "mark_read" in body, (
            "the GUI transition's witness is the applet's measured check mark")
        assert "detect_from_ui" not in body, (
            "no GUI-transition leg may ask a model what profile the desktop shows")

        test = (REPO / "tests" / "system76-power" / "test_gui_profile.py").read_text()
        applet = test.split("def test_cli_profile_change_reflected_in_extension")[1]
        assert "read_menu_selection" in applet, "the applet test reads the panel menu, not the settings page"
        assert "pytest.skip" in applet, "an unmeasurable mark is a skip, never a product failure"
        assert "detect_power_profile(" not in applet, "the settings-page detector answers no product claim"

    def test_the_archive_contains_the_decided_value(self):
        """Bundle `f55c0f` archived `selected: None` for items the live read had just confirmed from a mark:
        the json was written before the marked row's label was folded into `selected`.  Whoever reads the
        bundle afterwards must see the value that decided the verdict, not only the read that fed it.
        """
        source = (REPO / "workflows" / "system76_power" / "gui.py").read_text()
        body = source.split("def read_menu_selection")[1].split("def detect_graphics_mode")[0]

        assert 'outcome["selected"]' in body and 'save_detection(item_id, "verify", outcome' in body
        assert body.index('outcome["selected"]') < body.index('save_detection(item_id, "verify", outcome'), (
            "the archive has to be written after the decided value exists")

    def test_the_setter_clicks_measured_geometry_not_stored_fractions(self):
        """Bundle `e81a9b` (24.04): the setter clicked a fraction `(0.955, 0.12)` remembered from an older
        arrangement onto a panel it never verified was open, the CLI stayed `balanced` through all four GUI
        transitions, and the old code still returned `success=True`.  A silent setter makes every downstream
        "the GUI changed the profile" claim green-and-false.
        """
        source = (REPO / "workflows" / "system76_power" / "gui.py").read_text()
        body = source.split("def set_power_profile_gui")[1].split("def set_graphics_mode_gui")[0]
        # The comment explaining the divisor fault names `get_display_resolution` on purpose; strip comments
        # before judging which calls the code makes (the same lesson as the guard pin's `python3`).
        code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("#"))

        assert "_open_verified_menu" in body and "read_marked_row" in body, (
            "both the panel and the row must be measured before a click happens")
        assert "get_profile_coords" not in code, (
            "a stored fraction may not click the menu: the tray drifts between sessions")
        assert 'outcome["tooling"] = True' in body, (
            "a locator gap must be marked tooling - never product success, never product refusal")
        assert "frame.shape" in code and "get_display_resolution" not in code, (
            "frame pixels divide by frame dimensions: get_display_resolution differs from the frame on"
            " scaled outputs and pushed the click past 1.0 to a clamped screen edge (bundle bb13a5)")
        assert "outcome[\"search\"]" in body and "aim_y_px" in body and "landed == target" in body, (
            "the setter searches aims with the daemon as the oracle - the pointer mapping is neither the"
            " identity nor a constant, and no geometric model of it survived contact with the boxes")
        assert "switch_perf_profile(other)" in body, (
            "the search primes a different profile first: a target already in place is not a click that worked"
            " (150b43 scored two no-op searches as passes)")
        assert "aim_x = float" in code and '"click"' in body, (
            "the aim x comes from the click that actually opened this menu - whatever space that click lives"
            " in, it hit the tray the popup hangs from (150b43: frame-derived x landed on the desktop)")
        assert "archive(" in body, "the search, pass or fail, must be archived"

        transition = source.split("def transition_perf_profile")[1].split("def _record_verdict")[0]
        assert '"tooling": True' in transition, "the tooling flag must survive the transition's wrapping"

        test = (REPO / "tests" / "system76-power" / "test_gui_profile.py").read_text()
        tbody = test.split("def test_gui_perf_profile_transition")[1].split("def test_detect_graphics_mode")[0]
        assert "pytest.skip" in tbody and "tooling" in tbody, "a tooling gap skips the transition item"

    def test_the_open_verifies_the_panel_it_opened(self):
        """Measured on 24.04: one calibrated click is a memory, not a measurement of the tray.

        `probes/tray_locator.py` mapped one session (power 0.94, notifications 0.96-0.97, control center 0.98-0.99,
        all on the HDMI edge); another session opened notifications at the eDP edge from the same click
        (bundle 1bb284).  So the candidate list is tried until the opened panel **reads** as power-related, the
        wrong popup is dismissed before the next try, and a exhausted search says `locator failed` - never
        "nothing is selected".  The search now lives in `_open_verified_menu`, shared by reading and setting.
        """
        source = (REPO / "workflows" / "system76_power" / "gui.py").read_text()
        body = source.split("def _open_verified_menu")[1].split("def read_menu_selection")[0]

        assert "panel_says_power" in body and "attempts" in body, (
            "the opened panel has to be classified by what it says, and every try recorded")
        assert body.count("self.pre_open_clear()") >= 2, (
            "a click toggles: the wrong popup must be closed before the next candidate")
        assert "locator failed" in body, (
            "an exhausted search is a tooling claim, not a product claim about the selection")
        assert "for dx in" in body, "candidates spread around the calibrated click, because the tray drifts"
