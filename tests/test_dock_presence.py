"""Pins for the dock-presence precondition.

Runs `20261228T105940Z-b50259` and `20261228T121342Z-82da46` (24.04): after a night of compositor
failures the session drew **no dock at all** - the model read both outputs' bottoms as "a solid black
bar without any icons", the panel `entries` named only `Panel` - while the Dock config folder, the
settings switch, and the `autohide` key all still existed and still wrote.  Both dock auto-hide items
then "failed" measuring 0 px of an undrawn strip: reds about a switch whose subject was not on the
screen.  A dock verdict needs a dock, so the items now ask whether one is drawn (three states, model
as a gate on *whether to measure*) and abstain when it is not there or cannot be seen.
"""
from __future__ import annotations

from pathlib import Path

from harness.cosmic.rows import classify_dock_answer

REPO = Path(__file__).resolve().parents[1]
SETTINGS = REPO / "workflows" / "cosmic_settings" / "settings.py"
DOCK_TEST = REPO / "tests" / "cosmic-settings" / "test_dock_autohide.py"


class TestThePresenceAnswerIsThreeState:
    def test_a_yes_with_named_icons_is_a_seen_claim(self):
        seen, icons = classify_dock_answer("DOCK: YES firefox, files, terminal", None)
        assert seen is True and len(icons) >= 3

    def test_a_plain_no_is_a_claim_of_absence(self):
        seen, _ = classify_dock_answer("DOCK: NO none", None)
        assert seen is False

    def test_unclear_no_marker_or_contradiction_all_mean_cannot_see(self):
        assert classify_dock_answer("DOCK: UNCLEAR", None)[0] is None
        assert classify_dock_answer("there might be a bar of icons", None)[0] is None
        assert classify_dock_answer("DOCK: YES firefox\nDOCK: NO", None)[0] is None
        assert classify_dock_answer(None, None)[0] is None

    def test_a_yes_with_nothing_enumerated_is_not_a_claim(self):
        # the enumeration is the content that makes YES a claim rather than a word; without it the
        # harness abstains - "cannot read it" and "it is not there" stay separate claims.
        assert classify_dock_answer("DOCK: YES", None)[0] is None


class TestTheWorkflowAndItemsOnlyAbstainFromPresence:
    def test_the_workflow_asks_once_and_never_raises(self):
        body = SETTINGS.read_text().split("def dock_present")[1].split("def panel_band")[0]
        assert "transcribe_with_model" in body, "icons defeat OCR, so presence is a model question"
        assert "classify_dock_answer" in body, "the reply goes through the three-state classifier"
        assert "except Exception" in body, ("a perception failure comes back as seen=None, never as a "
                                            "verdict or a crash")

    def test_both_dock_items_require_a_drawn_dock_before_measuring(self):
        text = DOCK_TEST.read_text()
        assert text.count("settings.dock_present(") >= 2, ("both auto-hide items must see the dock "
                                                           "before measuring what the switch does to it")
        assert text.count('presence["seen"] is not True') >= 2, ("not-drawn and cannot-tell both skip; "
                                                                 "presence never asserts")
        assert "assert presence" not in text, ("presence colors no verdict: it gates whether to measure, "
                                               "and the verdict stays the strip diff")
