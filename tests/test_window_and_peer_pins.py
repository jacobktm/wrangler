"""Pins for the shared-settings-window decision (2026-12-28).

The person watching the box: "cosmic-settings keeps getting closed and reopened, and that really
doesn't need to happen."  It happened once per test - 35 launch dances per collection.  The fix
is one window for the session, respawned only when it dies; these pins keep the per-test close
cycle from creeping back, and keep the respawn guard honest (the close3 state `alive=True,
boxes=3` - process alive, no usable window - must respawn, not be treated as a live window).
"""
from __future__ import annotations

from pathlib import Path

CONFTEST = Path(__file__).resolve().parents[1] / "tests" / "cosmic-settings" / "conftest.py"
BT = Path(__file__).resolve().parents[1] / "tests" / "cosmic-settings" / "test_bluetooth_pair.py"


class TestOneWindowPerSession:
    def text(self):
        return CONFTEST.read_text()

    def test_the_per_test_fixture_never_closes_the_window(self):
        text = self.text()
        fixture = text[text.index("def settings("):]
        assert "close_settings" not in fixture, (
            "closing per test is the churn that was reported; only the session closer may close")

    def test_a_session_fixture_closes_it_once(self):
        text = self.text()
        start = text.index("def one_window_per_session(")
        nxt = text.index("def ", start + 10)          # the next definition ends this fixture's body
        closer = text[start:nxt]
        assert "close_settings" in closer

    def test_reuse_requires_process_alive_AND_an_adopted_window(self):
        assert "settings_running() and wf.window" in self.text(), (
            "close3 measured alive=True,boxes=3: process alive without a usable window must "
            "fall through to open_settings, not be reused")

    def test_a_failed_open_does_not_poison_the_shared_slot(self):
        text = self.text()
        pop = text.index('_shared_window.pop("wf", None)    # a failed open')
        skip = text.index("COSMIC Settings did not open")
        assert pop < skip, "reset before the skip so the next test can open fresh"

    def test_the_union_rule_is_left_where_the_measurement_is(self):
        # open_settings closes a running instance before launching (changed-region union rule);
        # the fixture must not duplicate or bypass that.
        workflow = Path(__file__).resolve().parents[1] / "workflows" / "cosmic_settings" / "settings.py"
        text = workflow.read_text()
        open_body = text[text.index("def open_settings("):][:2000]
        assert "settings_running()" in open_body and "self.close_window()" in open_body


class TestBluetoothPeerGrammar:
    def text(self):
        return BT.read_text()

    def test_the_peer_is_config_never_a_hardcoded_host(self):
        assert 'config_section("bt_peer")' in self.text()
        assert "10.17." not in self.text().split('"""')[-1], (
            "lab IPs live in config.json, not in test code")

    def test_nothing_answered_is_a_skip_never_a_product_claim(self):
        text = self.text()
        assert "nobody answered, which is UNKNOWN" in text

    def test_the_bond_claim_needs_both_witnesses(self):
        text = self.text()
        assert 'assert _yes(box_props, "paired")' in text
        assert "assert peer_after.get(\"paired\")" in text, (
            "the page disappeared-a-row is not the claim; box AND peer agree, or it is a finding")

    def test_forget_is_witnessed_as_local_at_the_radio_level(self):
        # cleanup clears BOTH sides explicitly because forget is local; a one-sided cleanup
        # would leave a stale bond that poisons the next run's precondition.
        assert '"remove-bond"' in self.text()
        assert "bluetoothctl remove" in self.text()
