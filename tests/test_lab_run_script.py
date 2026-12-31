"""Pins on the collector scripts themselves, because the errors that cost time were in the hand-written shell.

Nothing here runs the scripts (that would mean driving a lab box); these read them and pin the rules that keep a
result honest.  The alternative is the failure they describe, which happened several times across 2026-12-26 and
2026-12-27 and produced plausible numbers either way.

Two files, two jobs: `scripts/lab-run.sh` prepares a box and starts a run, `scripts/watch_run.sh` waits for that run's
report and prints its verdict.  The split exists because a suite can outlive the thing that launched it.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DRIVER = REPO / "scripts" / "lab-run.sh"
WATCHER = REPO / "scripts" / "watch_run.sh"


def _text(*paths: Path) -> str:
    return "\n".join(path.read_text() for path in paths)


def _code_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if not line.strip().startswith("#")]


def test_the_run_and_arm_logs_have_a_directory_to_be_written_into():
    """Measured on 2026-12-30: on a freshly reprovisioned box the driver printed `started` and no run happened.

    The overlay's home directory has no `~/logs`, so the redirects to `~/logs/arm.log` and `~/logs/<run>.log` both
    died with "No such file or directory": `arm rc=1`, and the suite never started.  The driver still said
    `started`, because ssh did launch the command - it was the redirect inside it that failed, and the watcher then
    went looking for a bundle that was never written.  A box that has just been reprovisioned is exactly the box a
    run gets submitted for, so the driver makes the directory at the point it needs it.
    """
    lines = _code_lines(_text(DRIVER))
    for marker in ("~/logs/arm.log", "~/logs/$LOG"):
        line = next(row for row in lines if marker in row)
        assert "mkdir -p ~/logs" in line, (marker, line)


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

    def test_a_launch_attempt_that_never_reached_the_box_is_retried(self):
        """The arm phase reboots the box; the launch ssh can land on a half-started sshd.

        Measured 2026-12-27 (`gui-2604-calib`): launch hit `kex_exchange_identification: read: Connection reset
        by peer` right after the arm reboot, treated a transient boot as a finished launch attempt, and the run
        ended in an honest-but-useless UNKNOWN (no bundle, no log).  A box that is booting is not a failure to
        launch: the driver must wait for ssh and retry while nothing has reached the box.
        """
        text = DRIVER.read_text()
        assert "launch attempt" in text, "each launch try must say what happened"
        loop = text.split("echo \"### $HOST: starting")[-1].split("# A selection that matches nothing")[0]
        assert "for try in" in loop, "the launch retries inside a loop"
        assert "true 2>/dev/null" in loop, "ssh must be probed before the launch command is attempted"

    def test_a_launch_never_joins_a_pytest_already_running_on_the_box(self):
        """Two suites share one desktop and destroy each other.

        Measured 2026-12-28 (bundles `9eb06e`/`9dfefd`): a resume-chain re-run started at 01:58:55 while
        deploy's **marker-file** busy check said idle; the fresh launch joined it at 02:10:27.  The logs
        interleaved, each suite closed the other's settings window ("largest changed region is 18x6: that
        is not a window"), 26 items skipped, and when the older run finished, its normal cleanup reboot
        killed the younger run mid-collection - no report, an honest-but-worthless UNKNOWN.  The gate at
        the launch moment asks the box for its process count, not for a file a cut run leaves stale, and
        it asks **before** the self-test and arm stages too, because arm reboots the box.
        """
        text = DRIVER.read_text()
        assert "live_pytest_count()" in text and "refuse_if_busy" in text, (
            "the busy check counts live pytest processes and refuses, rather than asking a marker file")
        assert text.count("refuse_if_busy \"") >= 2, (
            "the gate runs before the self-tests/arm stage and again at the launch - a resume re-run "
            "can appear between them")
        assert "pgrep -fc '[b]in/pytest'" in text, (
            "bracketed pattern: the checking ssh must not count itself, and the printed value is what "
            "is judged")
        assert "--allow-busy" in text, "the override exists but is opt-in"
        busy_gate = text.index("refuse_if_busy \"before self-tests")
        stage = text.index('echo "### $HOST: offline self-tests')
        assert busy_gate < stage, (
            "the first gate precedes every stage that touches the box: even arm reboots it.  Anchored "
            "on the stage's own echo, NOT the bare phrase - the header comment mentions offline "
            "self-tests two lines from the top, and first-occurrence searches found it there first "
            "(measured: this pin went red on 26.04, 2026-12-28, for that reason alone, while the "
            "gate was where it has always been)")

    def test_the_launch_waits_for_the_desktop_not_only_for_ssh(self):
        """ssh answering is not the same as a desktop existing.

        Measured 2026-12-28 (`cosmic-2404-final2`): a late cleanup reboot from the previous run's resume chain
        raced the arm, its cleanup restored (disarmed) autologin while the arm assumed it stayed armed, and the
        box booted to a plain greeter.  ssh answered, the launch fired immediately, and the preflight refused:
        no session environment, no wayland socket.  The watcher called the run UNKNOWN honestly and the log
        tail named the cause, but the loop should have waited.  The gate is the preflight's own criterion -
        a wayland-N socket under /run/user/1000.
        """
        text = DRIVER.read_text()
        loop = text.split("echo \"### $HOST: starting")[-1].split("# A selection that matches nothing")[0]
        assert "/run/user/1000" in loop and "wayland" in loop, (
            "the loop must probe for the desktop session's wayland socket before launching")
        assert "no desktop session yet" in loop, "waiting for the session must be announced, not silent"
        assert "continue" in loop, "an unready session must skip the launch for this try, not attempt it"

    def test_a_doubtful_launch_rc_is_resolved_by_the_box_not_by_reraising(self):
        """A nonzero ssh rc is a rumor about the link; a running pytest on the box is the fact.

        Measured 2026-12-28 (`9eb06e`/`9dfefd`): the first launch's remote `nohup setsid ./pytest.sh`
        landed at 01:58:55, but the ssh link died before reporting and the retry loop launched again at
        02:10:27.  Two suites closed each other's windows on one desktop, and the older run's normal
        cleanup reboot killed the younger one mid-collection - no report, no verdict.  After a doubtful
        rc the loop must ask the box whether the attempt already landed before it dares to launch twice.
        """
        text = DRIVER.read_text()
        loop = text.split("echo \"### $HOST: starting")[-1].split("# A selection that matches nothing")[0]
        assert "live_pytest_count" in loop, (
            "after a doubtful rc the loop counts the box's live pytest processes before retrying")
        assert "LANDED" in loop, "adopting a launch that actually landed must be announced"
        assert 'last-run' in loop and 'ptr" != "$BEFORE' in loop, (
            "a run that landed AND FINISHED between attempts counts zero - the pointer, not just the"
            " process count, carries the launch's identity (measured on final7: a second attempt"
            " launched into the finished bundle's resume ledger)")

    def test_a_session_whose_compositor_cannot_paint_windows_is_not_driven(self):
        """A blind compositor turns every visual check into a lie about the product.

        Measured 2026-12-28 (final5, `a17d03`, and the two runs before it): the journal of the boot the
        run lived on carried 24 `Failed to render texture ... import for wrong devices` lines - on this
        hybrid-GPU box the compositor failed to import the clients' nvidia-modified buffers, so windows
        **existed but painted nothing**: launches changed only 18x6 px, sidebars OCRed to punctuation,
        and a slider crop was read as "abstract lines and dots".  Red verdicts from that session would
        have accused the product of the harness's GPU state.  The driver asks the journal, reboots once
        (the known lever; earlier boots of the same day painted fine), re-asks, and refuses if still blind.
        """
        text = DRIVER.read_text()
        assert "Failed to render texture" in text, (
            "the render-health probe greps the journal for the exact compositor failure")
        assert "REFUSING to launch: this session's compositor" in text, (
            "a session still blind after one reboot ends the attempt with the reason named")
        gate = text.split("render_failures()")[1].split("BEFORE=")[0]
        assert gate.count("render_failures") >= 2, (
            "the check re-asks after the reboot - one sighting triggers the lever, two end the attempt")

    def test_a_remote_substitution_carries_exactly_one_backslash(self):
        """`\\\\$` inside a double-quoted ssh string expands at the DRIVER, not on the box.

        Measured on final6 (2026-12-28): the busy-count helper was written `\"c=\\\\$(pgrep ...)\"`; the
        driver ran pgrep **on the workstation** (rule one: nothing of a run executes here), died under
        `set -u` with `line 45: c: unbound variable` when `\\\\$c` expanded locally too, and shipped a
        mangled command to the box.  The "did this attempt land?" check then read garbage and attempts 5
        and 6 each launched a suite.  The escape form that reaches the box verbatim - echo-tested on the
        box on 2026-12-27 - carries one backslash.
        """
        for script in (DRIVER, WATCHER):
            text = script.read_text()
            bad = [line for line in text.splitlines() if "\\\\$" in line and not line.strip().startswith("#")]
            assert not bad, (
                f"{script.name}: `\\\\$` in a double-quoted string frees the substitution at the driver - "
                f"remote expansions carry one backslash: {bad}")

    def test_the_watch_budget_outlives_the_slowest_healthy_collection(self):
        """A too-short budget turns a live run into a needless UNKNOWN.

        Measured 2026-12-28 (`b50259`): the 24.04 cosmic collection was still running, healthy and
        single-driver, when the 120-poll watcher gave up - its own comment admitted the collection
        needs >1 h while the default was exactly 1 h.  The default now covers two hours.
        """
        text = WATCHER.read_text()
        assert "WAIT_ITERS:-240" in text, (
            "the default watch budget must outlive the slowest measured healthy run")

    def test_the_driver_hands_the_watcher_a_baseline_captured_before_the_launch(self):
        """'Has the pointer moved?' only means something if 'moved from what' predates the run.

        Joining a run that already wrote its bundle is the other case: then the pointer is unchanged for the whole
        watch, and a watcher that treats that as failure reports UNKNOWN over a run that finished cleanly.
        """
        driver = DRIVER.read_text()
        capture = driver.split("nohup setsid")[0]
        assert "last-run" in capture, (
            "the pointer has to be read before the suite is launched, or the comparison the watcher makes has no "
            "starting point that predates the run")
        assert 'watch_run.sh "$HOST" "$LOG" "$BEFORE"' in driver, (
            "and that value has to reach the watcher rather than be re-read inside it, after the launch")

    def test_a_run_that_wrote_no_bundle_is_named_separately_from_one_that_never_finished(self):
        """Both end with no report of this run's, and they mean different things about the box."""
        text = WATCHER.read_text()
        assert "WROTE NO BUNDLE" in text, (
            "a box that is idle on a pointer naming an older bundle is a different claim from a run that died "
            "mid-flight, and reporting the older bundle's numbers without that label passes them off as this run's")
        assert "VERDICT: UNKNOWN" in text, "the unfinished case still has its own answer"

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
        assert "[b]in/pytest" in text, (
            "the watcher has to distinguish a long run from a run whose process disappeared - without that check a "
            "silent death and a slow suite print the same line")

    def test_the_process_check_cannot_match_its_own_command_line(self):
        """`pgrep -f` matches whole command lines, so the check must not contain what it looks for.

        Measured on both boxes on 2026-12-27: on an idle machine `pgrep -fc 'bin/pytest'` answered **2**, because
        the remote `bash -c` line quoting that pattern is itself a match.  That number is what `lab-run.sh` uses to
        decide a run started - it said 'started, 2' for a launch that produced nothing - and it is what the watcher
        uses to decide a run died, so an inflated count there means a dead run is waited on forever.
        """
        import re

        real = "/home/system76/gui-testing/.venv/bin/python /home/system76/gui-testing/.venv/bin/pytest system76-power"
        found = 0
        for script in (WATCHER, DRIVER):
            for line in script.read_text().splitlines():
                # The scripts *describe* the old pattern in comments, and a comment's pattern would fail the
                # assertion it is meant to satisfy.  Only the patterns actually invoked count.
                if line.lstrip().startswith("#") or "pgrep -fc" not in line:
                    continue
                for quoted in re.findall(r"pgrep -fc '([^']+)'", line):
                    found += 1
                    checker = f"bash -c pgrep -fc '{quoted}' 2>/dev/null || echo 0"
                    assert re.search(quoted, real), f"{quoted!r} stopped matching a pytest process"
                    assert not re.search(quoted, checker), (
                        f"{quoted!r} matches the command line that runs the check: {checker!r}")
        assert found >= 2, f"neither script invokes a bracketed process check any more ({found} found)"

    def test_the_driver_waits_for_a_box_that_is_finishing_a_run(self):
        """Markers alone cannot see cleanup: measured, a box with no markers still had `pytest.sh` alive and rebooting.

        On 2026-12-27 I launched a profile run on 24.04 while the COSMIC run's cleanup was in flight - pytest had
        exited, `finish_reboot` had cleared every marker, so `suite_is_running()` said idle - and the outgoing run's
        final reboot killed mine mid-preflight.  The driver now asks the process question, bracketed, **before** it
        deploys anything, and aborts rather than starting onto a busy desktop.
        """
        text = DRIVER.read_text()
        code = _code_lines(text)

        wrapper_checks = [i for i, line in enumerate(code) if 'pgrep -fc "[p]ytest' in line]
        pytest_checks = [i for i, line in enumerate(code) if 'pgrep -fc "[b]in/pytest' in line]
        assert wrapper_checks, (
            "the bash wrapper `bash ./pytest.sh ...` is the process alive during cleanup; the driver must count it, "
            "bracketed so the check cannot match its own command line")
        assert pytest_checks, "and the python process itself"

        deploy_at = next(i for i, line in enumerate(code) if line.startswith("bash scripts/deploy.sh"))
        assert max(wrapper_checks + pytest_checks) < deploy_at, (
            "the quiet gate has to come before the deploy - deploying onto a run in cleanup is how the 2026-12-27 "
            "collision happened")
        abort = [line for line in code if "ABORT" in line]
        assert abort, "a box that stays busy has to end the driver, not be talked around"
        assert 'pgrep -fc "[b]in/pytest" 2>/dev/null || echo 0)' not in text, (
            "`pgrep -c` prints 0 AND exits 1 with no match, so `$(pgrep -c X || echo 0)` yields two lines and the "
            "comparison `\"0\\n0\" = \"0\"` fails - the first version of this gate aborted an idle box")

    def test_the_process_probe_judges_the_value_not_pgrep_exit_code(self):
        """`pgrep -c` prints 0 and exits 1 with no match; exit-code logic calls an idle live box unreachable.

        Measured on 2026-12-27 (bundle 1e9bf4 watch): 46 consecutive polls of `(unreachable no inactive)` on a box
        that answered every other probe - because the procs probe failed on pgrep's exit code alone.  With it,
        `stopped_for_good()` (which requires a numeric count) can never hold on a live box, and a run that writes
        no report burns the whole watch budget instead of breaking early with an honest UNKNOWN.
        """
        text = WATCHER.read_text()
        # Split at the line-initial `}`, not the first `}`: the body contains `"${QUIET[@]}"`, and a naive
        # split ended the window before the very command this pin is about (measured on 26.04's self-test:
        # the needle assert failed on text that stopped at `${QUIET[@]`).
        probe = text.split("in_flight() {")[1].split("\n}")[0]

        for needle in ("pgrep -fc '[b]in/pytest'", "[ -n", "|| c=0"):
            assert needle in probe, f"the count must be captured and defaulted remotely; missing {needle!r}"
        procs_rule = [line for line in probe.splitlines() if "procs=" in line and "unreachable" in line]
        assert procs_rule, "there must be a procs unreachability rule to judge"
        for line in procs_rule:
            assert "$rc" not in line, f"procs must be judged by its value, not by rc: {line.strip()}"

    def test_a_boot_in_progress_is_not_read_as_a_run_that_died(self):
        """A reboot suite has no pytest process between boots, by design: 13 boots on the 26.04 graphics run."""
        text = WATCHER.read_text()
        assert "reboot-marker" in text and "run-active" in text, (
            "the markers that say 'this run intends to come back' have to be checked before 'no pytest process' "
            "is allowed to mean 'it did not finish', or every multi-boot run is reported as dead in the gap "
            "between its boots")
        assert "gui-testing-resume.service" in text, (
            "the unit that continues a run after a boot is the strongest sign the run is still alive, and on "
            "2026-12-27 `activating` was the only such sign on either box")
        death = text.split("it did not finish")[0].rsplit("if ", 1)[-1]
        assert "stopped_for_good" in death, (
            f"the break must go through the one place that knows what a real answer looks like: {death.strip()[:200]}")

    def test_a_box_that_is_not_answering_gives_no_verdict_about_the_run(self):
        """Measured on 2026-12-27: the 24.04 run's first poll landed inside a reboot.

        Every probe failed, the values came back empty, and the watcher printed "the run's process is gone, nothing
        awaits a boot" for a run whose resume unit was `activating`.  A failed probe is not a negative answer, so each
        one now yields either a value or the word `unreachable`, and a break requires numbers and words.
        """
        text = WATCHER.read_text()
        guard = text.split("stopped_for_good()")[1].split("}\n")[0]
        assert "unreachable" in guard, (
            "the function that decides 'this run is over without a report' has to reject a probe that never answered")
        assert "^[0-9]+$" in guard, (
            "and it has to reject a process count that is not a number rather than compare it arithmetically")
        branch = text.split("the box is not answering")[1].split("\n  fi")[0]
        assert "break" not in branch, (
            f"an unreachable box ends the poll, not the watch: {branch.strip()[:160]}")
        assert "continue" in branch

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
        launch = [line for line in _code_lines(text) if "pytest.sh" in line and "nohup" in line]
        assert launch, (
            "the launch itself has to be visible in the script - a detached start is what the rest of these "
            "assertions are about")
        foreground = [line for line in _code_lines(text)
                      if "pytest.sh" in line and "timeout" in line and "nohup" not in line]
        assert not foreground, (
            f"a timeout wrapped around a *foreground* suite is the shape that truncated the 24.04 run: {foreground}")
        import re

        for line in launch:
            cap = re.search(r"timeout (\d+)", line)
            # Allowed, because the ssh returns in seconds: the process is detached inside the remote shell, so the cap
            # bounds the handshake and cannot truncate the suite.  What is forbidden is a cap long enough to be a run
            # limit - `timeout 3600 ssh ... ./pytest.sh` is the one that fired at an hour on a healthy run.
            assert not cap or int(cap.group(1)) <= 300, (
                f"the only timeout on a detached launch has to be too short to be mistaken for a run cap: "
                f"{cap.group(0)} on {line[:90]}")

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
        assert "printf '%s\\n' \"$SSH_PASSWORD\" |" in text, (
            "arm_gui_session.sh reads the sudo passphrase from stdin; without the pipe it fails and takes the "
            "whole run down with it")
        assert "printf '%s\\n' system76 |" not in text, (
            "the passphrase is the hub job's submitted secret, fed in through GUI_TESTING_SSH_PASSWORD; a "
            "literal in the script would put the lab password on every remote command line, where the box's "
            "own process list shows it")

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


class TestTheOptInsItForwards:
    """The driver's job is to carry an opt-in to the box **under the name the harness reads**.

    Found on 2026-12-30, before the run it would have broken: `scripts/lab-run.sh` exported
    `GUI_TESTING_ALLOW_WLAN_ONLY=1` while `harness/cosmic/reach.py` read `GUI_TESTING_ALLOW_WLAN_ONLY_FORGET`.  The
    driver printed " forwarding the opt-in you set", the guard saw an empty environment and refused the destructive
    half, and the item would have been reported as skipped for a reason the caller had already answered.  A name that
    appears in two languages has to be pinned to one, because the failure is silent in both.
    """

    #: Every environment name the driver is allowed to push into the box's run.
    FORWARDED = ("RUN_DESTRUCTIVE_TESTS",)

    def _exports(self) -> list[str]:
        """Names in the `export NAME=1;` fragments the driver builds, comments excluded."""
        return sorted({match.group(1) for match in
                       re.finditer(r"export ([A-Z][A-Z0-9_]+)=1", "\n".join(_code_lines(DRIVER.read_text())))})

    def test_the_names_it_pushes_are_the_names_the_harness_reads(self):
        from harness.cosmic import reach

        exports = self._exports()
        assert reach.ALLOW_WLAN_ONLY in exports, (
            f"the driver exports {exports}, none of which is the name the guard reads ({reach.ALLOW_WLAN_ONLY})")
        assert reach.PROVE_KEY in exports, (
            f"the driver exports {exports}, none of which is the name the guard reads ({reach.PROVE_KEY})")
        assert set(exports) == set(self.FORWARDED) | {reach.ALLOW_WLAN_ONLY, reach.PROVE_KEY}, exports

    def test_an_opt_in_is_forwarded_only_when_the_caller_set_it(self):
        """Forwarding an opt-in the caller did not set would arm a destructive item nobody asked for."""
        from harness.cosmic import reach

        text = "\n".join(_code_lines(DRIVER.read_text()))
        for name in (reach.ALLOW_WLAN_ONLY, reach.PROVE_KEY):
            guard = f'if [[ "${{{name}:-0}}" == "1" ]]'
            assert guard in text, (f"{name} is exported without asking whether the caller set it: expected {guard}")
            assert f'export {name}=1;' in text, name

    def test_its_refusal_names_the_way_the_caller_can_accept_the_risk(self):
        """An opt-in is worth nothing if the message that refuses does not name it."""
        from harness.cosmic import reach

        lines = _code_lines(DRIVER.read_text())
        refusals = [line for line in lines if "re-run with" in line]
        assert refusals and any(reach.ALLOW_WLAN_ONLY in line for line in refusals), refusals


class TestItSaysWhatTheBoxWasToldAboutTheNetwork:
    """Before a hand-driven item-1 run, the driver reports the **settings** that box is holding.

    Measured on 2026-12-30, twice: checklist item 1 skipped with `this hub has not named a network for the item` on a
    hub whose settings page had named `TestNet` and held its key two days earlier.  The push that carries those values
    belongs to a hub-**submitted** job (`hub/worker.py:push_dut_config`); `scripts/lab-run.sh` deploys code, arms the
    box and starts the suite, and never delivers settings, so the box ran under a `config.json` `setup.sh` had written
    the day before.  The skip was true about the box and misleading about the hub, and the caller had no way to tell
    that from the driver's output.
    """

    PUSH_SCRIPT = REPO / "scripts" / "hub_push_settings.sh"

    def test_it_reads_the_box_s_own_sections_before_the_run(self):
        """Names and booleans only: the same file that answers also holds the passphrase."""
        lines = _code_lines(_text(DRIVER))
        assert any('sections="$(' in line and '"$HOST"' in line for line in lines), (
            "the driver must ask the box itself, over the ssh channel it already has, what that box's settings hold")
        probe = [line for line in lines if "ssid_named" in line or "network_keys" in line or "NO-SETTINGS-FILE" in line]
        assert probe, "the driver never asks whether a network is named in the box's settings"
        assert any("gui-testing/config.json" in line for line in lines), (
            "the driver should read the file the harness actually reads, not a guess at a path")

    def test_its_message_names_the_script_that_delivers_the_settings(self):
        """A skip reason the caller cannot act on is a dead end at 2am."""
        lines = _code_lines(_text(DRIVER))
        assert any("hub_push_settings.sh" in line for line in lines), (
            "the driver says a network is missing but not how to deliver one")
        assert self.PUSH_SCRIPT.is_file(), "the script it points at does not exist"

    def test_it_never_prints_a_value_it_read(self):
        """The answer is `psk_named=True`, never the characters themselves: this output is pasted into run logs."""
        text = _text(DRIVER, self.PUSH_SCRIPT)
        assert "psk_named" in text, "the boolean form is what should be printed"
        safe = ("psk_named", "psk length", "network.psk", "network_keys")
        for line in _code_lines(text):
            if "psk" in line and ("echo" in line or "print" in line):
                assert any(form in line for form in safe), (
                    f"a printed line mentions psk without a length or boolean form: {line}")

    def test_a_world_readable_settings_file_on_the_box_is_called_out(self):
        """The push says it made the file 0600; the driver asks the box whether it did.

        Pinned on the `case` **selector**, not merely on the words: a warning whose selector can never match is the
        same silence wearing a message.
        """
        #: The terminator is `\n\s*esac`, not `\nesac`: every `esac` in this driver is indented two spaces, and with the
        #: strict form the pattern found no case block at all - a pin that reads nothing passes at nothing.
        blocks = re.findall(r'case "\$sections" in\n(.*?)\n\s*esac', DRIVER.read_text(), re.S)
        mode_block = [block for block in blocks if "world-readable" in block]
        assert mode_block, "nothing over the box's answer warns about the file's mode"
        selector = mode_block[0].splitlines()[0].strip()
        #: The selector as the shell writes it is `*"mode=0o66"*|*"mode=0o64"*)`, with the pattern quoted inside the
        #: case arm, so the regex has to allow that quoting: without it this pin could never have matched, which is how
        #: it stayed green while the block regex above read nothing.
        assert re.search(r'\*"?mode=0o6[46]', selector), (
            f"the warning exists but its selector never tests the mode: {selector!r}")

    def test_the_push_script_takes_its_store_root_from_the_service(self):
        """Guessing the store root is how you get a second empty hub: measured while writing the script.

        `Store()` falls back to `~/hub/store` and **creates** the directories, so a script that guesses produces an
        empty store and then reports "no settings saved" about a hub that has settings.
        """
        text = self.PUSH_SCRIPT.read_text()
        assert "systemctl show" in text and "GUI_TESTING_HUB_ROOT" in text, (
            "the script must read the root and app path off the running unit")
        assert "refusing" in text.lower(), "a script that cannot tell which store to push from must say so"


def test_the_driver_says_what_state_the_box_landed_in():
    """A finished run leaves the box **unarmed**, and a log that stops at the verdict hides that.

    Measured 2026-12-30 on both lab boxes after the item-1 runs: the teardown restored autologin and removed the
    sudoers grant, so ssh answered, no desktop existed, and the driver's last line was a verdict.  Nothing said the
    box had to be armed again, which is the shape a forgotten re-arm takes later: a session-wait failure in a run
    whose product is fine.  Pinned as text rules - the reminder comes after the watcher, names the arm script and
    the state it fixes, and never carries the passphrase.
    """
    text = DRIVER.read_text()
    after = text[text.index("bash scripts/watch_run.sh"):]
    assert "arm_gui_session.sh" in after, "the way back has to be spelled out beside the verdict, not remembered"
    assert "greeter" in after and "sudoers" in after, "the reminder names the state, not only the command"
    assert "$PASSPHRASE" in after, "the command is written with a variable, so it can be copied"
    assert "system76" not in after, "the reminder may name the secret's variable, never its value"
    assert 'exit "$watch_rc"' in after, "a printed reminder must not replace the watcher's exit status"
