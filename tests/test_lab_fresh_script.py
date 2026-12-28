"""Pins for `lab-fresh.sh` - freshening a lab box through its own immutable-overlay verbs.

The mechanism belongs to the box (`immutable` Pop!_OS installs, 2026-12-28); what is pinned here is
the DRIVER's discipline around it: never touch overlays while a suite runs, never reset the overlay
you are running in (switch to init and verify the vantage first), never target the pristine sources,
reset from the read-only recovery (the man page's default source is the RUNNING overlay - without
--from it freshens onto itself), and re-provision after the fresh boot because the privileged helper
lived inside the old overlay.
"""
from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "lab-fresh.sh"


class TestFreshenDiscipline:
    def text(self):
        return SCRIPT.read_text()

    def test_nothing_reboots_while_a_suite_runs(self):
        text = self.text()
        gate = text.index("REFUSING to freshen")
        first_reboot = text.index("sudo -S reboot")
        assert gate < first_reboot, "the busy gate precedes every reboot path"

    def test_the_reset_never_runs_inside_the_overlay_it_rewrites(self):
        text = self.text()
        switch_init = text.index('"switch init"')
        vantage = text.index("not overlay-init")
        reset = text.index("reset $NAME --from recovery")
        assert switch_init < vantage < reset, (
            "switch to init, reboot, VERIFY the running vantage, only then reset - the man page's "
            "delete semantics: run from outside, immediate")

    def test_the_pristine_sources_are_never_the_target(self):
        text = self.text()
        guard = text.index('"overlay-base"')
        assert guard < text.index("step 1"), "the refusal precedes any mutation"

    def test_reset_comes_from_the_read_only_recovery_overlay(self):
        assert "--from recovery" in self.text(), (
            "the man page's default source is the CURRENT BOOT OVERLAY - omitting --from would "
            "freshen an overlay onto itself")

    def test_a_fresh_box_is_reprovisioned_not_assumed(self):
        text = self.text()
        for step in ("deploy.sh", "--setup-only", "grant_screenshot_permission.sh",
                     "arm_gui_session.sh"):
            assert step in text, f"{step} missing - the privileged helper lived in the old overlay"

    def test_the_sudo_password_never_travels_in_argv(self):
        text = self.text()
        assert "echo system76 | sudo -S" in text, "piped to sudo -S on the remote side"
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            before, _, after = stripped.partition("sudo -S")
            if after and "system76" in after[:20] and not before.rstrip().endswith("|"):
                raise AssertionError(f"password without a pipe in: {line!r}")
