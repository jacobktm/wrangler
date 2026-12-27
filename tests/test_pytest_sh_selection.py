"""`pytest.sh` has to resolve a **node id**, not only a path - and say so before the box is touched.

Harness self-tests, and they are offline by construction: `--print-selection` resolves the shorthand and exits, so
no pytest runs, no artifacts are written, no sudo, no autologin, no reboot.  They skip where there is no venv, which
means they run on the lab boxes (where `pytest.sh` is actually used) and not on a machine with no checkout set up.

The case they pin is measured, from 24.04 log `cosmic-2404-focus5`: I invoked

    ./pytest.sh cosmic-settings/test_time_format.py::test_seconds_appear_in_the_settings_preview ...

and the shorthand resolver tested `-e "cosmic-settings/test_time_format.py::test_seconds..."`, which is not a path,
and then `-e "tests/cosmic-settings/test_time_format.py::test_seconds..."`, which is not a path either.  So the
argument went through **un-prefixed**, pytest resolved nothing, and the log says `collected 0 items` - after a full
setup that armed autologin, changed the idle settings, and ended by rebooting the box.  The run looked like a run.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "pytest.sh"


def _selection(*args: str) -> list[str]:
    """What `pytest.sh` would pass to pytest, without running it."""
    if not SCRIPT.exists() or not (REPO / ".venv").exists():
        pytest.skip("pytest.sh needs the checkout's venv; this machine has no runnable copy")
    proc = subprocess.run(["bash", str(SCRIPT), "--print-selection", *args],
                          cwd=REPO, capture_output=True, text=True, timeout=120,
                          env={**os.environ, "PATH": f"{REPO / '.venv/bin'}:{os.environ['PATH']}",
                               "GUI_TESTING_SKIP_PREFLIGHT": "1"})
    assert proc.returncode == 0, f"--print-selection should not fail: rc={proc.returncode} {proc.stderr[:400]}"
    return [line.split(" ", 1)[1] for line in proc.stdout.splitlines() if line.startswith("SELECTION ")]


class TestANodeIdIsResolvedLikeItsPath:
    def test_a_shorthand_path_with_a_test_name_gets_the_tests_prefix(self):
        got = _selection("cosmic-settings/test_time_format.py::test_seconds_appear_in_the_settings_preview")
        assert got == ["tests/cosmic-settings/test_time_format.py::test_seconds_appear_in_the_settings_preview"], (
            f"the resolver looked at the whole argument as a path, found `::` in it, and passed it through raw; "
            f"that is how a full setup ended in `collected 0 items`.  Got {got}")

    def test_the_directory_shorthand_still_works(self):
        assert _selection("cosmic-settings") == ["tests/cosmic-settings"]

    def test_an_already_prefixed_path_is_left_alone(self):
        assert _selection("tests/cosmic-settings/test_sound_balance.py") == [
            "tests/cosmic-settings/test_sound_balance.py"]

    def test_a_prefixed_node_id_is_left_alone(self):
        got = _selection("tests/cosmic-settings/test_sound_balance.py::test_dragging_balance_moves_the_channels")
        assert got == ["tests/cosmic-settings/test_sound_balance.py::test_dragging_balance_moves_the_channels"]

    def test_a_path_that_exists_nowhere_is_passed_through_for_pytest_to_complain_about(self):
        """Guessing a prefix for something absent would hide a typo in a name that does not exist at all."""
        got = _selection("cosmic-settings/test_does_not_exist.py")
        assert got == ["cosmic-settings/test_does_not_exist.py"]

    def test_several_arguments_are_all_resolved(self):
        got = _selection("cosmic-settings/test_time_format.py::test_the_panel_shows_the_time_in_the_chosen_format",
                         "cosmic-settings/test_sound_balance.py")
        assert got == ["tests/cosmic-settings/test_time_format.py::"
                       "test_the_panel_shows_the_time_in_the_chosen_format",
                       "tests/cosmic-settings/test_sound_balance.py"]


class TestAnEmptyRunIsNotSilent:
    def test_the_script_names_its_exit_code_for_a_run_that_collected_nothing(self):
        """pytest exits 4 or 5 when a selection matches nothing; that has to be said, not just exited."""
        text = SCRIPT.read_text()
        assert "NO TESTS RAN" in text, (
            "a run that collected nothing still armed autologin and rebooted the box, so its log looks healthy "
            "unless the script says `collected 0 items` in terms a reader cannot miss")
        for code in ("3", "4", "5"):
            assert code in text.split("NO TESTS RAN")[0].split("case")[-1], (
                f"pytest exit {code} (internal error / usage error / no tests collected) must be named")

    def test_the_selection_is_printable_without_touching_the_machine(self):
        """The way to check a selection before arming a box; the log from 24.04 shows what checking after costs."""
        text = SCRIPT.read_text()
        assert "--print-selection" in text
        guard = text.index("if $PRINT_SELECTION; then")
        # Everything that acts on the machine has to come after the exit.
        for marker in ("gui_preflight.py", "setup_reboot", "install_privileged", "disable_idle"):
            after = [i for i in range(len(text)) if text.startswith(marker, i)]
            if after:
                assert min(after) > guard, f"`{marker}` runs before --print-selection exits"

    def test_the_flag_is_in_the_usage_block(self):
        text = SCRIPT.read_text()
        header = text.split("set -")[0]
        assert "--print-selection" in header, f"undocumented flag: {header[:300]}"


class TestTheSelfTestItselfIsHonest:
    def test_it_skips_rather_than_passing_when_the_script_cannot_run(self):
        """A self-test that silently does nothing is the failure mode this harness keeps hitting."""
        if not (REPO / ".venv").exists():
            pytest.skip("skipping is loud here, which is the point: on a machine without the venv these "
                        "tests must not read as a pass")
        assert shutil.which("bash")
