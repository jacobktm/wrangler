"""Pins on the collector scripts themselves, because the errors that cost time were in the hand-written shell.

Nothing here runs the scripts (that would mean driving a lab box); these read them and pin the rules that keep a
result honest.  The alternative is the failure they describe, which happened several times across 2026-12-26 and
2026-12-27 and produced plausible numbers either way.

Two files, two jobs: `scripts/lab-run.sh` prepares a box and starts a run, `scripts/watch_run.sh` waits for that run's
report and prints its verdict.  The split exists because a suite can outlive the thing that launched it.
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DRIVER = REPO / "scripts" / "lab-run.sh"
WATCHER = REPO / "scripts" / "watch_run.sh"


def _text(*paths: Path) -> str:
    return "\n".join(path.read_text() for path in paths)


def _code_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if not line.strip().startswith("#")]


class TestTheCollectorNeverBundlesSomeoneElsesResult:
    def test_it_reads_the_pointer_rather_than_the_newest_directory(self):
        text = _text(DRIVER, WATCHER)
        assert "gui-testing/last-run" in text, (
            "the bundle has to come from the pointer the run wrote, not from a directory listing")
        offenders = [line for line in _code_lines(text) if "ls -1dt" in line]
        assert not offenders, (
            "`ls -1dt | head -1` resolves a run that produced nothing to the previous run's bundle, and the "
            f"numbers that came out of that looked normal; used outside a comment at: {offenders}")

    def test_it_requires_the_pointer_to_have_moved(self):
        text = WATCHER.read_text()
        assert 'CAND" != "$BEFORE' in text, (
            "a pointer still naming the previous bundle means this run never created one")

    def test_it_requires_the_report_to_exist_before_calling_a_bundle_a_result(self):
        text = WATCHER.read_text()
        assert "test_report.txt" in text, (
            "a bundle directory appears the moment a run starts; only its report makes it a verdict")

    def test_no_result_is_reported_as_unknown_and_not_as_a_number(self):
        text = WATCHER.read_text()
        assert "VERDICT: UNKNOWN" in text, (
            "the absence of a result has to be stated in a form that cannot be misread as a pass or a fail")
        tail = text.split("VERDICT: UNKNOWN")[1].split("fi", 1)[0]
        assert "test_report.txt" not in tail, (
            "the unknown path must not go on to print some other bundle's report")

    def test_a_run_still_going_is_named_as_a_state_not_as_a_failure(self):
        """24.04's whole collection runs longer than an hour; 'not finished yet' and 'nothing to find' differ."""
        text = WATCHER.read_text()
        assert "in flight" in text
        assert "bin/pytest" in text, (
            "the watcher has to distinguish a long run from a run whose process disappeared - without that check a "
            "silent death and a slow suite print the same line")

    def test_a_boot_in_progress_is_not_read_as_a_run_that_died(self):
        """A reboot suite has no pytest process between boots, by design: 13 boots on the 26.04 graphics run."""
        text = WATCHER.read_text()
        assert "reboot-marker" in text and "run-active" in text, (
            "the markers that say 'this run intends to come back' have to be checked before 'no pytest process' "
            "is allowed to mean 'it did not finish', or every multi-boot run is reported as dead in the gap "
            "between its boots")
        death = text.split("the run's process is gone")[0].rsplit("if ", 1)[-1]
        assert "WAITING" in death, (
            f"the break must require both no process and nothing awaiting a boot: {death.strip()[:160]}")

    def test_a_reboot_cutting_the_ssh_is_not_treated_as_a_failed_run(self):
        """The suite's last act is a reboot, so the watching ssh dies with rc=255 on a *successful* run."""
        text = _text(DRIVER, WATCHER)
        assert "255" in text, (
            "the scripts have to say out loud that ssh rc=255 here is the run's own cleanup reboot, or the next "
            "reader takes it for the run's status")


class TestTheDriverDoesNotDecideHowLongARunMayTake:
    def test_the_suite_is_started_detached_rather_than_held_in_a_foreground_ssh(self):
        """Measured 2026-12-27: `timeout 3600 ssh ... 'bash -s'` fired at an hour on the 24.04 collection (`rc=124`)
        while pytest on the box ran on to the end.  The cap was the collector's, and it read as a run outcome."""
        text = DRIVER.read_text()
        assert "nohup" in text and "setsid" in text, (
            "the suite has to outlive the ssh that started it")
        launch = [line for line in _code_lines(text) if "pytest.sh" in line]
        assert launch and all("timeout" not in line for line in launch), (
            f"a timeout wrapped around the suite's own launch is the shape that truncated the 24.04 run: {launch}")

    def test_the_launch_is_followed_by_polling_not_by_waiting_on_a_pipe(self):
        text = DRIVER.read_text()
        assert "watch_run.sh" in text, (
            "the driver hands the watching to a script that can also join a run it did not start")

    def test_the_driver_survives_being_edited_while_it_runs(self):
        """bash reads a script lazily, by byte offset: committing over a running copy corrupts it mid-execution."""
        text = DRIVER.read_text()
        assert "LAB_RUN_STABLE" in text and "exec bash" in text, (
            "on 2026-12-27 a commit landed under a running lab-run.sh and the shell resumed at an offset into the "
            "new file: 'syntax error near unexpected token )' after it had launched a suite on a box")

    def test_the_passphrase_goes_on_stdin_not_through_a_tty(self):
        text = DRIVER.read_text()
        assert "ssh -t" not in text, (
            "`-t` allocates a tty and the arm prompt then goes to the terminal instead of the pipe")
        assert "printf '%s\\n' system76 |" in text, (
            "arm_gui_session.sh reads the sudo passphrase from stdin; without the pipe it fails and takes the "
            "whole run down with it")

    def test_one_box_per_invocation(self):
        for path in (DRIVER, WATCHER):
            text = path.read_text()
            assert text.count("HOST=\"$1\"") + text.count('HOST="${1') <= 1, (
                f"one desktop, one driver: {path.name} takes one host per invocation, and a script that drove two "
                "boxes at once would be the thing that races them")
            assert "for host in" not in text, path.name


class TestAnEmptySelectionIsNamed:
    def test_the_collector_greps_for_a_run_that_matched_nothing(self):
        text = _text(DRIVER, WATCHER)
        assert "collected 0 items" in text, (
            "a zero-item run still arms autologin, protects idle and reboots the box, so its log looks healthy "
            "unless the collector says what it saw")

    def test_the_selection_is_resolvable_before_the_box_is_armed(self):
        """`pytest.sh --print-selection` exists because a bad node id was found only after a full setup."""
        text = DRIVER.read_text()
        assert (REPO / "pytest.sh").read_text().count("--print-selection") >= 2, (
            "the flag, its handler and its usage line: a node id that resolves to nothing costs a box arming and "
            "a reboot to discover")
