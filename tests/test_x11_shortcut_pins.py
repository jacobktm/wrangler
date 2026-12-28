"""Offline pins: the X11 global-shortcut item (checklist 30) and its probe.

Three traps earned these, all of them able to fake a product verdict:

* X11 grabs match modifiers exactly except lock bits - a grab without the Lock/Mod2 variants
  passes on one keyboard state and "fails" on the other, reading like an X11 bug;
* wlroots-family compositors bind Ctrl+Alt+F1..F12 to VT switching before XWayland sees the
  key, so that chord family measures the console, not global shortcuts;
* the checklist's own warning: a substitute for Discord must be RECORDED, so nobody reads a
  synthetic grabber's pass as "Discord works".
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "probes" / "x11_grab_witness.py"
TEST = ROOT / "tests" / "cosmic-settings" / "test_global_shortcuts_x11.py"


class TestGrabProbe:
    def text(self):
        return PROBE.read_text()

    def test_every_lock_variant_of_the_chord_is_grabbed(self):
        text = self.text()
        assert "LOCK_VARIANTS" in text and "18" in text, (
            "NumLock or CapsLock alone would make a single-mask grab miss the press")
        assert "mods | extra" in text, "the grab masks must be the chord mask UNION the lock bits"

    def test_stale_grabs_are_cleared_before_grabbing(self):
        text = self.text()
        assert text.index("ungrab_key") < text.index("grab_key("), (
            "a dead run's grab would make the next run's BadAccess read as 'chord busy' forever")

    def test_the_witness_lines_are_the_contract(self):
        text = self.text()
        assert 'GRABBED {keycode}' in text and 'GOT KeyPress' in text


class TestGlobalShortcutItem:
    def text(self):
        return TEST.read_text()

    def test_the_chord_avoids_the_vt_switch_family(self):
        text = self.text()
        block = text[text.index("CHORD_KEYS = ["):]
        block = block[:block.index("]")]
        assert '"key f10"' in block
        assert "leftmeta" in block, (
            "without Super, a Ctrl+Alt+F<digit> chord is VT switching on wlroots-family "
            "compositors - it measures the console, not global shortcuts")

    def test_granted_grab_plus_injected_chord_plus_silence_is_a_failure_not_a_skip(self):
        text = self.text()
        assert 'assert "GOT" in arrived' in text
        skip_after_grab = text.index("GRABBED not in grabbed")
        assert text.index("precondition not establishable") == skip_after_grab, (
            "only the precondition states skip; the measured claim itself must fail or pass")

    def test_the_substitute_is_named_in_the_record(self):
        assert "substitute for Discord, recorded here" in self.text(), (
            "the checklist: the substitute must be recorded so a pass never reads as Discord")

    def test_no_xwayland_is_a_finding_not_a_failure(self):
        assert "no XWayland socket" in self.text()
