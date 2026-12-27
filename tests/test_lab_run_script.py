"""Pins on the collector script itself, because the errors that cost time today were in the hand-written shell.

Nothing here runs the script (that would mean driving a lab box); these read it and pin the rules that keep a
result honest.  The alternative is the failure they describe, which happened twice on 2026-12-26 and produced
plausible numbers either way.
"""
from __future__ import annotations

from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "lab-run.sh"


def _text() -> str:
    return SCRIPT.read_text()


class TestTheCollectorNeverBundlesSomeoneElsesResult:
    def test_it_reads_the_pointer_rather_than_the_newest_directory(self):
        text = _text()
        assert "gui-testing/last-run" in text, (
            "the bundle has to come from the pointer the run wrote, not from a directory listing")
        offenders = [line.strip() for line in text.splitlines()
                     if "ls -1dt" in line and not line.strip().startswith("#")]
        assert not offenders, (
            "`ls -1dt | head -1` resolves a run that produced nothing to the previous run's bundle, and the "
            f"numbers that came out of that looked normal; used outside a comment at: {offenders}")

    def test_it_requires_the_pointer_to_have_moved(self):
        text = _text()
        assert 'CAND" != "$BEFORE' in text, (
            "a pointer still naming the previous bundle means this run never created one")

    def test_it_requires_the_report_to_exist_before_calling_a_bundle_a_result(self):
        text = _text()
        assert "test_report.txt" in text, (
            "a bundle directory appears the moment a run starts; only its report makes it a verdict")

    def test_no_result_is_reported_as_unknown_and_not_as_a_number(self):
        text = _text()
        assert "VERDICT: UNKNOWN" in text, (
            "the absence of a result has to be stated in a form that cannot be misread as a pass or a fail")
        tail = text.split("VERDICT: UNKNOWN")[1].split("fi")[0]
        assert "test_report.txt" not in tail, (
            "the unknown path must not go on to print some other bundle's report")

    def test_a_reboot_cutting_the_ssh_is_not_treated_as_a_failed_run(self):
        """The suite's last act is a reboot, so the watching ssh dies with rc=255 on a *successful* run."""
        text = _text()
        assert "255" in text, (
            "the script has to say out loud that ssh rc=255 here is the run's own cleanup reboot, or the next "
            "reader takes it for the run's status")

    def test_one_box_per_invocation(self):
        text = _text()
        assert text.count('HOST="$1"') == 1, (
            "one desktop, one driver: the busy-checks refuse to race a live suite, and a script that drove two "
            "boxes at once would be the thing that races them")
