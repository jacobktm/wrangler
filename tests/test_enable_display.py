"""The harness can enable a disabled display - the compositor's verb, witnessed by re-reading.

Measured 2026-12-28 on 10.17.91.235: an external monitor sat **connected but disabled in settings**,
the Displays page showed a full arrangement UI with a greyed tile and an `Enable display` toggle, and
`cosmic-randr enable HDMI-A-1` moved the output to `(enabled)` - the same state the toggle drives.
That makes a second display a precondition the harness can **establish**, not inherit.  These pins run
offline with a fake `cosmic-randr`: what is fixed is the *shape* - re-read after every call, never
raise, remember `was` for the restore, and never claim the page's toggle works (the witnesses here say
the compositor changed state; the toggle is separate product surface).

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_enable_display.py -q
"""
from __future__ import annotations

from pathlib import Path

from harness.cosmic import displays

REPO = Path(__file__).resolve().parents[1]


class FakeOutput:
    def __init__(self, name: str, enabled: bool):
        self.name = name
        self.enabled = enabled
        self.position = (0, 0)
        self.logical = (1920, 1080)


def _box(monkeypatch, outputs, *, flips: bool = True, returncode: int = 0):
    """A fake compositor: `cosmic-randr enable|disable` edits the fake state, list reads it."""
    calls: list[list[str]] = []

    def fake_run(argv, capture_output, text, timeout):
        calls.append(list(argv))
        if flips and argv[1] in ("enable", "disable"):
            for o in outputs:
                if o.name == argv[2]:
                    o.enabled = argv[1] == "enable"
        return FakeRun(returncode)

    monkeypatch.setattr(displays, "cosmic_randr", lambda: list(outputs))
    monkeypatch.setattr(displays.subprocess, "run", fake_run)
    return calls


class FakeRun:
    def __init__(self, returncode: int):
        self.returncode = returncode
        self.stdout = ""
        self.stderr = ""


class TestSetEnabled:
    def test_enable_flips_a_detected_output_and_the_reread_says_so(self, monkeypatch):
        box = [FakeOutput("eDP-1", True), FakeOutput("HDMI-A-1", False)]
        calls = _box(monkeypatch, box)
        result = displays.set_enabled("HDMI-A-1", True, settle=0)
        assert result["was"] is False, ("the state before is recorded - a cleanup needs it to put "
                                        "the box back as found")
        assert result["done"] is True
        assert result["got"] == {"eDP-1": True, "HDMI-A-1": True}
        assert calls[0][:2] == ["cosmic-randr", "enable"], "the compositor's own verb, not the page"

    def test_a_disabled_output_is_a_verb_and_a_reread_too(self, monkeypatch):
        box = [FakeOutput("eDP-1", True), FakeOutput("HDMI-A-1", True)]
        calls = _box(monkeypatch, box)
        result = displays.set_enabled("HDMI-A-1", False, settle=0)
        assert result["done"] is True
        assert calls[0][:2] == ["cosmic-randr", "disable"]

    def test_an_output_that_is_not_detected_fails_without_touching_anything(self, monkeypatch):
        box = [FakeOutput("eDP-1", True)]
        calls = _box(monkeypatch, box)
        result = displays.set_enabled("DP-3", True, settle=0)
        assert result["done"] is False and result["was"] is None
        assert not calls, "no verb is fired at a name the compositor does not know"

    def test_a_verb_that_never_lands_reports_done_false_after_the_attempts(self, monkeypatch):
        box = [FakeOutput("eDP-1", True), FakeOutput("HDMI-A-1", False)]
        calls = _box(monkeypatch, box, flips=False)
        result = displays.set_enabled("HDMI-A-1", True, settle=0, attempts=2)
        assert result["done"] is False, ("the answer comes from re-reading, not from the exit code - "
                                         "rc=0 without a state change is a failure")
        assert [c["attempt"] for c in result["calls"]] == [0, 1]

    def test_a_broken_compositor_returns_a_dict_naming_the_failure(self, monkeypatch):
        def explode(*a, **k):
            raise RuntimeError("compositor gone")

        monkeypatch.setattr(displays, "cosmic_randr", explode)
        result = displays.set_enabled("HDMI-A-1", True, settle=0)
        assert result["done"] is False and result["was"] is None
        assert "compositor gone" in result["calls"][0]["error"], ("the dict names what happened - "
                                                                  "the caller's env problem, not a crash")

    def test_a_verb_that_raises_is_recorded_not_raised(self, monkeypatch):
        box = [FakeOutput("eDP-1", True), FakeOutput("HDMI-A-1", False)]
        _box(monkeypatch, box)

        def explode(argv, **k):
            raise RuntimeError("TimeoutExpired")

        monkeypatch.setattr(displays.subprocess, "run", explode)
        result = displays.set_enabled("HDMI-A-1", True, settle=0, attempts=1)
        assert result["done"] is False
        assert "TimeoutExpired" in result["calls"][0]["error"]


class TestTheWorkflowAndTheFixture:
    def test_the_workflow_wraps_it_with_a_cleanup_and_a_claim_that_stays_in_its_lane(self):
        text = (REPO / "workflows" / "cosmic_settings" / "settings.py").read_text()
        body = text.split("def enable_display")[1].split("def disabled_outputs")[0]
        assert "set_enabled(name, True)" in body
        assert "register_cleanup(restore_state)" in body, ("a capability that changes the desktop "
                                                          "carries the residue duty")
        assert "could not enable" in body and "could not be" in body, ("both failures are named: "
                                                                       "enabling, and restoring")
        assert "compositor" in body, ("the docstring keeps the claim on the compositor - the page's "
                                      "toggle stays product surface")

    def test_the_display_fixture_establishes_the_precondition_before_skipping(self):
        text = (REPO / "tests" / "cosmic-settings" / "test_display_rearrange.py").read_text()
        assert "settings.disabled_outputs()" in text and "settings.enable_display(" in text, (
            "a disabled second output is enabled before the skip is even considered")
        assert "enabling them did not take" in text, ("the skip still exists, and says the enable "
                                                      "was tried and failed - not that nothing was")
