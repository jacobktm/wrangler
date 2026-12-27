"""The reboot-in-flight guard in `pytest.sh` must be shell, not an interpreter spawned during shutdown.

Measured 2026-12-27, bundle `20261227T161632Z-1e9bf4` on 26.04: the run issued its first
graceful reboot, and while systemd was stopping the session the cleanup trap asked
`if python3 -c '... reboot_requested_this_boot() ...'`.  The same guard replayed afterwards - same box, marker files
still intact with the right boot id - answers True; on 24.04 the same code cleared nine reboots the same day.  The
difference is *when* the question runs: an interpreter spawned inside a cgroup systemd is stopping can be taken by
the kill wave before it finishes, `if` sees failure, and the teardown removes the autologin and the resume unit the
next boot needs.  Measured consequence: the box came back at `cosmic-greeter` with 4 of 53 items run and no report.

    /home/system76/testing/.venv/bin/python3 -m pytest tests/test_pytest_sh_reboot_guard.py -q
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PYTEST_SH = REPO / "pytest.sh"


class TestTheRebootInFlightGuard:
    def _cleanup_body(self) -> str:
        text = PYTEST_SH.read_text()
        start = text.index("cleanup() {")
        return text[start:text.index("trap cleanup EXIT")]

    def test_the_guard_compares_in_shell(self):
        body = self._cleanup_body()
        # The comment explaining the fault says the word `python3` on purpose - strip comments and judge the code,
        # the same lesson as the pgrep pin that once matched a commented-out example.
        decision = "\n".join(line for line in body.split("Cleaning up reboot test setup")[0].splitlines()
                             if not line.strip().startswith("#"))

        assert "python3" not in decision, (
            "spawning an interpreter during session shutdown can lose to the kill wave, and `if` then reads the "
            "guard as false - that is how 1e9bf4 lost its resume unit; the comparison is bash builtins")
        assert "/proc/sys/kernel/random/boot_id" in decision, "the current boot has to come from the kernel"
        assert "/tmp/gui-testing-reboot-marker" in decision, "the ephemeral marker is one of the two files"
        assert ".local/share/gui-testing/boot-id" in decision, "and the durable one"

    def test_a_matching_marker_short_circuits_the_teardown(self):
        body = self._cleanup_body()
        decision = body.split("Cleaning up reboot test setup")[0]

        assert "return 0" in decision, "in-flight has to leave the function, not fall through"
        assert "Reboot in flight" in decision, "and say so in the log, as the python version did"

    def test_the_guard_still_exists_at_all(self):
        # The 2026-12-11 failure (teardown two seconds after the run's own reboot) and the 2026-12-27 failure
        # (teardown winning a race) are the same rule seen twice: nothing may dismantle autologin or the resume
        # unit while a reboot this boot asked for has not happened yet.
        body = self._cleanup_body()
        assert body.index("Reboot in flight") < body.index("Cleaning up reboot test setup"), (
            "the in-flight check must precede the teardown, not decorate it")
