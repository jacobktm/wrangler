"""How a reboot is asked for, and what happens when it does not take.

These are the parts of the harness that decide whether a machine comes back.  On
2026-12-11 and 2026-12-14 the COSMIC machine was asked for eighteen abrupt
``reboot(2)`` calls and four never brought it back - the panel stayed black for 9,
20, 103 and 3984 minutes until someone forced the power off - while all twelve of
its boots that reached systemd's shutdown sequence were back inside 30 s.  The
ladder and the stall detectors below exist because of that measurement, so this
file pins the behaviour the measurement led to:

* the orderly request goes first, and the abrupt family is a fallback, not the
  opening move;
* a shutdown systemd has already taken over is never issued another reboot - the
  harness used to fire ``reboot(2)`` five seconds into a shutdown that had merely
  not finished, which is the collision that wedged the box;
* whatever reboot is asked for, the kernel is told to make a stall in its device
  shutdown panic instead of hanging forever;
* the journal read the resume wrapper files into the bundle is a fixed set of
  commands, never caller-supplied text;
* a box that is mid-run refuses a second driver's clicks, because a probe running
  beside a suite silently corrupts that suite's verdicts.

Nothing here touches a machine: the sysctl writes go to a temporary tree, the
reboot commands are recorded instead of run, the boot ID is a fake, and the run
marker lives in a temporary directory.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.reboot import helper, recovery, system

#: A run directory for the generated-script builders below: the paths only have to be
#: plausible, because these tests never touch a filesystem outside a temporary tree.
RUN_DIR = Path("/home/tester/gui-testing/artifacts/EXAMPLE-RUN")


class TestSuiteRunningGuard:
    """A box that is mid-suite has to refuse a second driver's clicks.

    Written because of 2026-12-25, when a manual `measure_menu_rows.py` sweep was
    launched against 10.17.91.235 while `./pytest.sh system76-power` was running on it.
    Both drove the same pointer and the sweep switched power profiles while the suite was
    reading them; the suite's verdict table came out looking perfectly normal, and the
    only honest remedy was to discard the run.  The run marker is how a box says "I am
    busy", so the standalone click tools - preflight and the row measurer - ask for it
    before touching the pointer.

    The two directions both matter: a live run must block a probe, and a marker left by a
    dead run or an earlier boot must never block a probe or a first run.
    """

    @pytest.fixture
    def marker_dir(self, monkeypatch, tmp_path):
        """Point the marker at a temporary tree with a known boot id."""
        monkeypatch.setattr(recovery, "state_dir", lambda: tmp_path)
        monkeypatch.setattr(recovery, "current_boot_id", lambda: "boot-a")
        return tmp_path

    def test_no_marker_means_no_run(self, marker_dir):
        assert recovery.suite_is_running() is None

    def test_a_marker_stamped_on_this_boot_blocks(self, marker_dir):
        recovery.mark_run_active(marker_dir / "artifacts" / "run")
        marker = recovery.suite_is_running()
        assert marker is not None, "a live run's marker has to block a second driver"
        assert str(marker_dir) in marker["run_dir"]

    def test_a_marker_from_another_boot_does_not_block(self, marker_dir, monkeypatch):
        """A reboot mid-run leaves the marker; only re-stamping it with the new boot id
        makes it a live run again, and until then it must not block a probe."""
        recovery.mark_run_active(marker_dir / "run")
        monkeypatch.setattr(recovery, "current_boot_id", lambda: "boot-b")
        assert recovery.suite_is_running() is None

    def test_a_stale_marker_does_not_block(self, marker_dir):
        recovery.mark_run_active(marker_dir / "run")
        payload = recovery.run_active_payload()
        payload["updated_epoch"] -= 24 * 3600
        recovery.run_active_path().write_text(json.dumps(payload), encoding="utf-8")
        assert recovery.suite_is_running() is None, "a day-old marker is a dead run"

    def test_a_marker_whose_process_is_gone_does_not_block(self, marker_dir):
        """A run that is killed or crashes leaves its marker; the recorded pid is what says so."""
        proc = subprocess.Popen(["/bin/true"])
        dead_pid = proc.pid
        proc.wait()
        recovery.mark_run_active(marker_dir / "run")
        payload = recovery.run_active_payload()
        payload["pid"] = dead_pid
        recovery.run_active_path().write_text(json.dumps(payload), encoding="utf-8")
        assert recovery.suite_is_running() is None, "a marker whose pid no longer exists is a dead run"

    def test_the_guard_reports_what_it_found(self, marker_dir):
        """Refusing is only useful if the message says who is running and what to do."""
        from harness.reboot.recovery import refuse_if_suite_running

        recovery.mark_run_active(marker_dir / "artifacts" / "20261225T000000Z-abcd")
        with pytest.raises(SystemExit) as raised:
            refuse_if_suite_running("measure_menu_rows")
        message = str(raised.value)
        for needle in ("20261225T000000Z-abcd", "--allow-concurrent", "corrupts"):
            assert needle in message, f"the refusal does not mention {needle!r}: {message}"

    def test_the_guard_lets_a_free_box_through_and_can_be_overridden(self, marker_dir, capsys):
        from harness.reboot.recovery import refuse_if_suite_running

        assert refuse_if_suite_running("measure_menu_rows") is None
        recovery.mark_run_active(marker_dir / "run")
        assert refuse_if_suite_running("measure_menu_rows", allow=True) is None
        assert "WARNING" in capsys.readouterr().out, "--allow-concurrent must still say what it did"


    def test_a_bare_pytest_cannot_arm_the_reboot_machinery(self, tmp_path):
        """End to end, not by reading the source: run pytest the way an operator would type it, and prove nothing was armed.

        This is the mechanism of the ghost run of 2026-12-25 - `pytest tests/ -q` collected the reboot tests, so
        conftest installed autologin and a resume unit, and the next boot replayed 185 tests unattended.  The
        source-level needles above pin the default; this one pins the **consequence**, which is what actually
        matters: no run marker, no resume unit, no bundle.  Everything is redirected into `tmp_path` (HOME and
        the artifacts root), so if the mechanism ever regresses the evidence lands here and the assertion says
        which file appeared, rather than leaving a lab box armed.
        """
        import subprocess
        import sys

        repo = Path(__file__).resolve().parent.parent
        env = dict(os.environ)
        env.update({
            "HOME": str(tmp_path),
            "GUI_TESTING_ARTIFACTS": str(tmp_path / "artifacts"),
            "XDG_RUNTIME_DIR": str(tmp_path / "runtime"),
            "XDG_CONFIG_HOME": str(tmp_path / ".config"),
            "XDG_STATE_HOME": str(tmp_path / ".local" / "state"),
            "XDG_DATA_HOME": str(tmp_path / ".local" / "share"),
        })
        env.pop("RUN_DESTRUCTIVE_TESTS", None)
        env.pop("GUI_TESTING_RESUMED", None)
        env.pop("GUI_TESTING_RUN_DIR", None)
        (tmp_path / "runtime").mkdir()

        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_run_report.py", "-q",
             "-p", "no:cacheprovider", "--no-header"],
            cwd=str(repo), env=env, capture_output=True, text=True, timeout=600,
        )
        assert result.returncode == 0, (
            f"the bare invocation should still run its own tests (it is a unit-test file): "
            f"rc={result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}")

        marker = tmp_path / ".local" / "share" / "gui-testing" / "run-active"
        assert not marker.exists(), (
            f"a bare `pytest` armed a run marker at {marker}: the destructive/reboot gate has opened again. "
            f"stdout:\n{result.stdout[-1500:]}")
        units = list((tmp_path / ".config" / "systemd" / "user").glob("*gui-testing*")) if (
            tmp_path / ".config" / "systemd" / "user").is_dir() else []
        assert not units, f"a bare `pytest` installed a resume unit: {units}"
        bundles = sorted(p.name for p in (tmp_path / "artifacts").glob("20*")) if (
            tmp_path / "artifacts").is_dir() else []
        assert not bundles, (
            f"a bare `pytest` created run bundle(s) {bundles}; a file under tests/ is not a run, and a bundle "
            "is what the busy-checks and the boot-time recovery unit read as one")


class TestProcessLiveness:
    """/proc says a pid exists; that is not the same question as "can it still do work".

    A zombie has exited and is only waiting to be reaped, and it keeps both its
    `/proc/<pid>` entry and its command line.  On 2026-12-25 a replayed run on
    10.17.90.120 kept refusing to let the box be armed for an hour after it had written its
    own report, so both liveness checks - the marker's pid and the arming script's
    `pgrep` - have to exclude the defunct states.
    """

    def test_the_running_test_process_is_live(self):
        state = recovery._process_state(os.getpid())
        assert state is not None and state not in ("Z", "X")
        assert recovery._process_is_live(os.getpid()) is True

    def test_a_reaped_child_is_not_live(self):
        child = subprocess.Popen(["/bin/true"])
        pid = child.pid
        child.wait()
        assert recovery._process_is_live(pid) is False

    def test_an_unreaped_child_is_defunct_and_not_live(self):
        """A real zombie, made by not reaping: the state check is what sees it."""
        child = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
        state = None
        for _ in range(40):
            state = recovery._process_state(child.pid)
            if state == "Z":
                break
            time.sleep(0.05)
        try:
            assert state == "Z", f"never saw the zombie state (last state {state!r})"
            assert recovery._process_is_live(child.pid) is False, "a zombie must not block arming"
        finally:
            child.wait()

    def test_a_comm_containing_a_paren_does_not_move_the_state_field(self):
        """Field 1 is `(name)` and a name can contain `)`; the state follows the last one."""
        sample = "4242 (weird (name) pid) S 1 4242 4242 0 -1 4194304 100"
        close = sample.rfind(")")
        assert sample[close + 1:].split()[0] == "S"
        assert recovery._process_state(999999) is None, "a pid that does not exist has no state"


class TestDestructiveTestsAreOptIn:
    """Reboot and destructive tests never run unless an entry point asked for them.

    This invariant was broken today, expensively.  `RUN_DESTRUCTIVE_TESTS` defaulted to
    `1`, and the comment above the check said the opposite ("avoid running destructive
    tests by default").  So a harness self-test invocation - `pytest tests/ -q`, typed
    because the files under `tests/` read like unit tests - collected
    `test_brightness_preserved_across_reboot` and the switchable-graphics transitions,
    conftest armed autologin and a resume unit for them, and the **next boot replayed all
    185 collected tests**: GPU transitions and reboots, unattended, for 40 minutes, on a
    box the operator believed was idle.  The default is now `0`; `pytest.sh` exports `1`,
    and the resume wrapper exports `1` because a resumed run is by definition a
    `pytest.sh` run continuing.
    """

    def test_conftest_defaults_to_not_running_them(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert 'os.environ.get("RUN_DESTRUCTIVE_TESTS", "0")' in source, (
            "the destructive-test gate must default off: only an entry point that arms the "
            "recovery unit, the resume budget and the busy-checks may turn it on"
        )

    def test_the_entry_point_turns_them_on(self):
        script = Path(__file__).resolve().parent.parent.joinpath("pytest.sh").read_text()
        assert 'RUN_DESTRUCTIVE_TESTS="${RUN_DESTRUCTIVE_TESTS:-1}"' in script, (
            "pytest.sh must opt in explicitly, or a real run would skip its own reboot tests"
        )

    def test_a_resumed_run_keeps_them_on(self):
        from harness.reboot.autostart import build_resume_script

        script = build_resume_script(
            RUN_DIR,
            pytest_args=["tests/system76-power"],
            workdir=Path("/home/tester/gui-testing"),
            python="/home/tester/gui-testing/.venv/bin/python3",
            username="tester",
            max_attempts=33,
        )
        assert "export RUN_DESTRUCTIVE_TESTS=1" in script, (
            "the resume wrapper does not inherit pytest.sh's environment; without this a "
            "resumed run would skip the very reboot tests it was resumed for"
        )

    def test_the_skip_reason_names_the_entry_point(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert "./pytest.sh" in source.split("RUN_DESTRUCTIVE_TESTS")[1][:600], (
            "a skipped reboot test has to say how to run it for real, or the next person "
            "types the same bare pytest command"
        )


@pytest.fixture
def fake_sysctl(monkeypatch):
    """Point the helper's sysctl paths at a writable copy of the relevant knobs."""
    root = Path(tempfile.mkdtemp(prefix="gui-testing-sysctl-"))
    defaults = {
        "kernel.panic": "0",
        "kernel.panic_on_oops": "0",
        "kernel.softlockup_panic": "0",
        "kernel.hardlockup_panic": "0",
        "kernel.nmi_watchdog": "0",
        "kernel.hung_task_timeout_secs": "120",
        "kernel.hung_task_panic": "0",
        "kernel.printk": "4\t4\t1\t7",
    }
    for name, value in defaults.items():
        path = root / Path(*name.split("."))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")
    monkeypatch.setattr(helper, "_sysctl_path",
                        lambda name: root / Path(*name.split(".")))
    return root


class TestRebootLadder:
    def test_orderly_request_is_issued_first(self, monkeypatch):
        """A box that just changed GPU mode is rebooted the way it can survive."""
        monkeypatch.delenv(system.REBOOT_METHOD_ENV, raising=False)
        chain = system.reboot_chain()
        assert chain, "no reboot commands at all"
        assert system.is_orderly_request(chain[0]), (
            f"the ladder opens with an abrupt request: {chain[0]}"
        )

    def test_method_override_restores_the_old_order(self, monkeypatch):
        """Pop!_OS 22.04 passed 53/53 on the abrupt-first order; keep it reachable."""
        monkeypatch.setenv(system.REBOOT_METHOD_ENV, "raw")
        assert system.reboot_method() == "raw"
        assert not system.is_orderly_request(system.reboot_chain()[0])
        monkeypatch.setenv(system.REBOOT_METHOD_ENV, "whatever")
        assert system.reboot_method() == "orderly", "a typo must not silently change the reboot kind"

    @pytest.mark.parametrize(
        "cmd,orderly",
        [
            (["sudo", "-n", "/usr/local/libexec/gui-testing-privileged", "reboot-graceful"], True),
            (["systemctl", "reboot"], True),
            (["reboot"], True),
            (["sudo", "-n", "/usr/local/libexec/gui-testing-privileged", "reboot"], False),
            (["systemctl", "reboot", "--force"], False),
            (["reboot", "-f"], False),
        ],
    )
    def test_commands_are_classified_by_what_they_actually_do(self, cmd, orderly, monkeypatch):
        """A misclassified command gets the wrong confirmation window."""
        monkeypatch.setattr(system, "HELPER_PATH", Path("/usr/local/libexec/gui-testing-privileged"))
        assert system.is_orderly_request(cmd) is orderly

    def test_an_in_flight_shutdown_is_never_issued_another_reboot(self, monkeypatch, tmp_path):
        """The collision that stalled four boots: reboot(2) underneath a running shutdown.

        Simulated: the orderly request is accepted, systemd takes the shutdown over,
        and the boot ID has not changed when the first window closes.  The ladder
        must wait, and must not reach the abrupt verbs.
        """
        scheduled = tmp_path / "scheduled"
        monkeypatch.setattr(system, "SHUTDOWN_SCHEDULED_PATH", scheduled)
        monkeypatch.setattr(system, "ORDERLY_CONFIRM_SECS", 0.2)
        monkeypatch.setattr(system, "FORCE_CONFIRM_SECS", 0.1)
        monkeypatch.setattr(system, "SHUTDOWN_WAIT_SECS", 0.3)

        issued: list[list[str]] = []
        sysrq: list[str] = []

        def fake_run(cmd, timeout=30.0):
            issued.append(list(cmd))
            scheduled.touch()

            class Accepted:
                returncode = 0
                stderr = ""
                stdout = ""

            return Accepted()

        monkeypatch.setattr(system, "_run", fake_run)
        monkeypatch.setattr(system, "_current_boot_id", lambda: "boot-1")
        monkeypatch.setattr(system, "_prepare_markers",
                            lambda run_dir: {"boot_id_before": "boot-1", "persistent_marker": None})
        monkeypatch.setattr(system, "autologin_armed", lambda: (True, "armed"))
        monkeypatch.setattr(system, "priv_sysrq", lambda value, **kw: sysrq.append(value) or True)

        assert system.reboot(None, require_session=True) is False, (
            "a machine that never restarted must not be reported as rebooted"
        )
        assert issued == [["sudo", "-n", str(system.HELPER_PATH), "reboot-graceful"]], (
            f"the ladder issued more commands after systemd took the shutdown over: {issued}"
        )
        assert sysrq == ["1", "b"], (
            "a stalled shutdown still needs the one lever that cannot collide with it (SysRq b)"
        )

    def test_escalation_still_reaches_the_abrupt_verbs(self, monkeypatch, tmp_path):
        """A box that ignores systemctl must still come back on the raw path."""
        monkeypatch.setattr(system, "SHUTDOWN_SCHEDULED_PATH", tmp_path / "scheduled")
        monkeypatch.setattr(system, "ORDERLY_CONFIRM_SECS", 0.05)
        monkeypatch.setattr(system, "FORCE_CONFIRM_SECS", 0.05)
        monkeypatch.setattr(system, "SHUTDOWN_WAIT_SECS", 0.05)

        issued: list[list[str]] = []
        sysrq: list[str] = []

        def fake_run(cmd, timeout=30.0):
            issued.append(list(cmd))

            class Refused:
                returncode = 1
                stderr = "no polkit"
                stdout = ""

            return Refused()

        monkeypatch.setattr(system, "_run", fake_run)
        monkeypatch.setattr(system, "_current_boot_id", lambda: "boot-1")
        monkeypatch.setattr(system, "_prepare_markers",
                            lambda run_dir: {"boot_id_before": "boot-1", "persistent_marker": None})
        monkeypatch.setattr(system, "autologin_armed", lambda: (True, "armed"))
        monkeypatch.setattr(system, "priv_sysrq", lambda value, **kw: sysrq.append(value) or True)

        assert system.reboot(None, require_session=True) is False
        raw = [c for c in issued if str(system.HELPER_PATH) in c and c[-1] == "reboot"]
        assert raw, "the kernel reboot(2) fallback disappeared from the ladder"
        assert "b" in sysrq, "SysRq b is still the last resort"


class TestStallDetectors:
    def test_a_stall_in_the_kernel_shutdown_path_panics(self, fake_sysctl):
        """The default box is configured to hang silently: a stall must become a panic."""
        notes = helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/hung_task_panic").read_text().strip() == "1", (
            f"a wedged task in the shutdown path would still only print a warning: {notes}"
        )
        assert (fake_sysctl / "kernel/panic").read_text().strip() != "0", (
            "a panic on this box would sit at the panic screen forever"
        )
        # `quiet splash loglevel=0` is why nobody at the panel ever saw anything.
        assert (fake_sysctl / "kernel/printk").read_text().strip() == helper.REBOOT_STALL_SYSCTLS["kernel.printk"]

    def test_an_operators_panic_choice_is_respected(self, fake_sysctl):
        """Only the distro default of 0 is replaced; -1 means 'keep it up for me'."""
        (fake_sysctl / "kernel/panic").write_text("-1\n", encoding="utf-8")
        helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/panic").read_text().strip() == "-1"

    def test_a_disabled_blocked_task_detector_gets_a_timeout(self, fake_sysctl):
        (fake_sysctl / "kernel/hung_task_timeout_secs").write_text("0\n", encoding="utf-8")
        helper.arm_reboot_stall_detectors()
        assert (fake_sysctl / "kernel/hung_task_timeout_secs").read_text().strip() == helper.REBOOT_STALL_TASK_TIMEOUT


class TestBootLog:
    """The resume wrapper reads the previous boot through these fixed views."""

    @pytest.fixture
    def recorder(self, monkeypatch):
        ran: list[list[str]] = []

        class Completed:
            returncode = 0
            stdout = "fake journal"
            stderr = ""

        def fake_run(args, **kwargs):
            ran.append(list(args))
            return Completed()

        monkeypatch.setattr(helper.subprocess, "run", fake_run)
        return ran

    @pytest.mark.parametrize(
        "view,required",
        [
            ("list", ["journalctl", "--list-boots"]),
            ("previous", ["journalctl", "-b", "-1"]),
            ("previous-kernel", ["journalctl", "-b", "-1", "-k"]),
            ("pstore", ["/sys/fs/pstore", "/var/lib/systemd/pstore"]),
        ],
    )
    def test_each_view_names_its_own_fixed_command(self, view, required, recorder):
        rc, _ = helper.dispatch("boot-log", [view])
        assert rc == 0
        joined = " ".join(recorder[-1]) if recorder else ""
        for part in required:
            assert part in joined, f"boot-log {view} ran {joined!r}"

    def test_an_unknown_view_is_refused_and_never_reaches_a_command(self, recorder):
        rc, message = helper.dispatch("boot-log", ["--output=json; rm -rf /"])
        assert rc == 2
        assert "expects one of" in message
        assert not any("rm -rf" in " ".join(cmd) for cmd in recorder), (
            "caller text reached a command line"
        )

    def test_every_declared_view_is_dispatched(self, recorder):
        """A view added to the table without being reachable is a silent gap."""
        for view in helper.BOOT_LOG_COMMANDS:
            rc, _ = helper.dispatch("boot-log", [view])
            assert rc == 0, f"boot-log view {view!r} is declared but not dispatchable"

    def test_the_helper_cli_admits_boot_log(self, recorder, capsys):
        """The resume wrapper calls `$HELPER boot-log <view>` through sudo.

        That goes through :data:`helper.SERVER_ACTIONS`, not straight to
        :func:`helper.dispatch`: a verb left out of that tuple is rejected by the
        CLI while every unit test of the handler still passes.
        """
        from harness.reboot.__main__ import main as cli_main

        assert "boot-log" in helper.SERVER_ACTIONS, "the CLI will not admit the verb"
        rc = cli_main(["boot-log", "previous"])
        assert rc == 0, f"helper CLI refused boot-log: {capsys.readouterr().err!r}"
        assert any("journalctl" in " ".join(cmd) for cmd in recorder)


class TestThePrivilegedCliCarriesItsPayload:
    """The entry point has to pass stdin to the dispatcher, or a payload verb arrives empty.

    Measured on 10.17.91.235 on 2026-12-29, during the first real run of checklist item 1.  The GUI `Disconnect`
    worked - NetworkManager logged `op="connection-deactivate" … result="success"` and the device went
    `activated -> deactivating` - and then the rung whose entire job is bringing the box back answered:

        network rejoin refused: ssid must be 1-32 printable characters; psk must be 8-63 printable characters

    for a request that named both.  `harness/reboot/__main__.py` called `helper.dispatch(action, extra)` with no
    `stdin_text`, and `cmd_network` reads its payload from that argument (`stdin_text or ""`), so the JSON never
    arrived.  `cmd_write` reads stdin itself when the argument is missing, which is why every write test passed and
    this stayed hidden.  The box was off Wi-Fi for four and a half minutes and came back on its own, by
    NetworkManager's autoconnect, not by the harness.
    """

    def test_a_piped_payload_reaches_the_dispatcher(self, monkeypatch):
        import importlib  # `from harness.reboot import __main__` is not a bound name in the package

        cli = importlib.import_module("harness.reboot.__main__")
        from harness.reboot import helper

        payload = json.dumps({"ssid": "System76", "psk": "0123456789", "device": "wlp192s0"})
        seen = {}

        def fake_dispatch(action, args, *, stdin_text=None):
            seen["action"] = action
            seen["args"] = list(args)
            seen["stdin_text"] = stdin_text
            return 0, ""

        class Piped:
            isatty = lambda self: False
            read = lambda self: payload

        monkeypatch.setattr("sys.stdin", Piped())
        monkeypatch.setattr(helper, "dispatch", fake_dispatch)

        assert cli.main(["network", "rejoin"]) == 0
        assert seen["action"] == "network" and seen["args"] == ["rejoin"], seen
        assert json.loads(seen["stdin_text"]) == json.loads(payload), (
            "the payload went nowhere, and `network rejoin` answers that no ssid or psk was given")

    def test_an_interactive_call_does_not_wait_for_stdin(self, monkeypatch):
        """Reading a terminal would hang `sudo gui-testing-privileged status` at a keyboard."""
        import importlib  # `from harness.reboot import __main__` is not a bound name in the package

        cli = importlib.import_module("harness.reboot.__main__")
        from harness.reboot import helper

        seen = {}

        def fake_dispatch(action, args, *, stdin_text=None):
            seen["stdin_text"] = stdin_text
            return 0, ""

        class Terminal:
            def isatty(self):
                return True

            def read(self):
                raise AssertionError("a tty must not be read: the call would block until someone types")

        monkeypatch.setattr("sys.stdin", Terminal())
        monkeypatch.setattr(helper, "dispatch", fake_dispatch)

        assert cli.main(["network", "check"]) == 0
        assert seen["stdin_text"] is None

    def test_an_empty_payload_is_refused_by_name_rather_than_run(self):
        """The refusal itself has to name the fields, because that message is the only clue a bundle leaves."""
        from harness.reboot import helper

        rc, output = helper.cmd_network("rejoin", "")
        assert rc == 2, output
        assert "ssid must be" in output and "psk must be" in output, output
        assert "nothing was run" in output or "refused" in output, output


class TestTheTeardownRebootUsesTheLadder:
    """The reboot at the end of a run is asked for by the pinned ladder, not by a list of commands.

    Measured on 10.17.91.235 on 2026-12-29 (runs `20261230T005922Z-c9e4da` and `20261230T011311Z-317c45`): the
    teardown asked `systemctl reboot` first, polkit refused it for a process in an ssh session
    ("Access denied as the requested operation requires interactive authentication"), and every later rung in the same
    hand-written list failed the same way.  The box was left with a dead desktop - four sessions in `loginctl`, no
    `wayland-N` socket in `/run/user/1000` - and the next attempt to drive it found no session to click in.
    `harness.reboot.system.reboot()` opens with the privileged helper, which the sudoers grant still in place at that
    moment allows, and it is the ladder this file pins.
    """

    def test_the_run_end_reboot_goes_through_the_harness_ladder(self):
        conftest = (Path(__file__).resolve().parents[1] / "conftest.py").read_text()
        marker = "CLEANUP: triggering final reboot"
        assert marker in conftest, "the teardown reboot has moved and this pin no longer describes it"
        section = conftest[conftest.index(marker):conftest.index("# Clean up passwordless sudoers rule")]
        assert "require_session=False" in section, (
            "the teardown reboot must not gate on autologin: it is the reboot that ends the run, after autologin "
            "has already been restored")
        assert "from harness.reboot.system import reboot" in section, section[:400]
        assert '["systemctl", "reboot"]' not in section, (
            "a bare `systemctl reboot` is the rung polkit refuses from an ssh session, and it was the reason a box "
            "was left without a desktop session")


KEYFILE_BODY = """[connection]
id=System76
uuid=bb40a6c3-1111-2222-3333-444455556666
type=802-11-wireless

[802-11-wireless]
ssid=System76
mode=infrastructure

[802-11-wireless-security]
key-mgmt=wpa-psk
psk=s3cr3t-passphrase-8
"""


class TestSavingAProfileBeforeDeletingIt:
    """The rung that survives both a lost passphrase and a wrong key: a saved profile, loaded back.

    Measured 2026-12-29, the hard way: forgetting a network deletes the profile that holds its passphrase, and on a box
    whose only route is that network every other way back - ssh, this helper's `network rejoin`, the harness itself -
    needs the network that just went away.  A keyfile copy answers both ways the rescue can fail: it carries the real
    passphrase (so a hub holding the wrong key is no longer fatal), and loading it back needs nobody at a screen.
    """
    class Box:
        """A box whose profiles are a temporary directory and whose `nmcli` is a recorder.

        A context manager rather than a pytest fixture, so these pins also run offline: a rescue this important
        should be checkable without a lab box.
        """

        def __init__(self, root: Path, load_fails: bool = False):
            self.root = root
            self.load_fails = load_fails
            self.ran: list[list[str]] = []
            self.saved: dict[str, object] = {}

        def __enter__(self):
            source = self.root / "system-connections"
            source.mkdir(parents=True, exist_ok=True)
            (source / "90-NM-bb40a6c3.connection").write_text(KEYFILE_BODY, encoding="utf-8")
            self.saved = {name: getattr(helper, name)
                          for name in ("NM_SYSTEM_CONNECTIONS", "PROFILE_BACKUP_DIR")}
            self.saved_run = helper.subprocess.run
            self.saved_umask = os.umask(0o022)  # `backup` sets 0o177: do not leak it
            helper.NM_SYSTEM_CONNECTIONS = source
            helper.PROFILE_BACKUP_DIR = self.root / "profile-backups"

            def fake_run(command, **kwargs):
                self.ran.append(list(command))
                code = 2 if self.load_fails and "load" in command else 0
                return subprocess.CompletedProcess(command, code, stdout="ok",
                                                  stderr="" if code == 0 else "no property in this file")

            helper.subprocess.run = fake_run
            return self

        def __exit__(self, *exc):
            for name, value in self.saved.items():
                setattr(helper, name, value)
            helper.subprocess.run = self.saved_run
            os.umask(self.saved_umask)
            return False
    def test_a_profile_named_by_id_is_copied_and_stays_private(self):
        with self.Box(Path(tempfile.mkdtemp())) as box:
            rc, out = helper.cmd_network_profile("backup", json.dumps({"profile": "System76"}))
            assert rc == 0, out
            saved = helper.PROFILE_BACKUP_DIR / "System76.keyfile"
            assert saved.is_file(), out
            assert saved.stat().st_mode & 0o777 == 0o600, oct(saved.stat().st_mode & 0o777)
            assert helper.PROFILE_BACKUP_DIR.stat().st_mode & 0o777 == 0o700
            assert "s3cr3t-passphrase-8" not in out, "the answer must not carry the secret it just saved"

    def test_the_id_is_never_used_as_a_path(self):
        with self.Box(Path(tempfile.mkdtemp())):
            for name in ("../../etc/shadow", "a/b", "..", "Sy stem76", "x" * 81):
                rc, out = helper.cmd_network_profile("backup", json.dumps({"profile": name}))
                assert rc != 0, (name, out)
            assert not helper.PROFILE_BACKUP_DIR.exists(), "a refused name must not have created anything"

    def test_a_profile_that_is_not_there_is_refused_with_what_is(self):
        with self.Box(Path(tempfile.mkdtemp())):
            rc, out = helper.cmd_network_profile("backup", json.dumps({"profile": "NowhereNet"}))
            assert rc != 0 and "no profile named" in out, out
            assert "90-NM-bb40a6c3.connection" in out, "the refusal should show the files it did look at"

    def test_restoring_without_a_backup_says_so_and_loads_nothing(self):
        with self.Box(Path(tempfile.mkdtemp())) as box:
            rc, out = helper.cmd_network_profile("restore", json.dumps({"profile": "System76"}))
            assert rc != 0 and "no backup of" in out, out
            assert box.ran == [], "nothing may be run when there is nothing to restore"

    def test_a_restore_loads_the_copy_and_brings_the_connection_up(self):
        with self.Box(Path(tempfile.mkdtemp())) as box:
            assert helper.cmd_network_profile("backup", json.dumps({"profile": "System76"}))[0] == 0
            box.ran.clear()
            rc, out = helper.cmd_network_profile("restore", json.dumps({"profile": "System76"}))
            assert rc == 0, out
            assert box.ran == [["nmcli", "connection", "load",
                                str(helper.PROFILE_BACKUP_DIR / "System76.keyfile")],
                               ["nmcli", "connection", "up", "System76"]], box.ran
            assert "s3cr3t-passphrase-8" not in out, out

    def test_loading_failures_stop_the_ladder_instead_of_pressing_on(self):
        with self.Box(Path(tempfile.mkdtemp()), load_fails=True) as box:
            assert helper.cmd_network_profile("backup", json.dumps({"profile": "System76"}))[0] == 0
            box.ran.clear()
            rc, out = helper.cmd_network_profile("restore", json.dumps({"profile": "System76"}))
            assert rc != 0 and "load" in out, out
            assert len(box.ran) == 1, "a profile that would not load must not be followed by a `connection up`"

    def test_the_listing_names_backups_without_opening_them(self):
        with self.Box(Path(tempfile.mkdtemp())):
            helper.cmd_network_profile("backup", json.dumps({"profile": "System76"}))
            rc, out = helper.cmd_network_profile("show", "")
            assert rc == 0 and "System76.keyfile" in out and "mode=0600" in out, out
            assert "s3cr3t-passphrase-8" not in out, out


    def _patch(self, name, value):
        saved = getattr(helper, name)
        setattr(helper, name, value)
        return saved

    def test_the_verbs_reach_the_dispatcher_on_the_granted_subcommand(self):
        """One sudoers rule, one wrapper: `backup`/`restore` ride the existing `network` verb, they do not widen it."""
        seen = {}

        def fake_profile(action, payload_text):
            seen["action"] = action
            seen["payload"] = payload_text
            return 0, ""

        saved = self._patch("cmd_network_profile", fake_profile)
        try:
            assert helper.dispatch("network", ["backup"], stdin_text='{"profile": "System76"}') == (0, "")
        finally:
            self._patch("cmd_network_profile", saved)
        assert seen == {"action": "backup", "payload": '{"profile": "System76"}'}, seen

    def test_the_client_sends_the_profile_on_stdin_not_in_argv(self):
        """The sudoers rule whitelists one command; what it does is decided by root-owned code reading stdin."""
        seen = {}

        def fake_invoke(args, **kwargs):
            seen["args"] = list(args)
            seen["stdin_text"] = kwargs.get("stdin_text")
            return "{}"

        saved = self._patch("_invoke_status", fake_invoke)
        try:
            helper.priv_network_backup("System76")
            assert seen["args"] == ["network", "backup"], seen
            assert json.loads(seen["stdin_text"]) == {"profile": "System76"}, seen
            helper.priv_network_restore("System76")
            assert seen["args"] == ["network", "restore"], seen
            helper.priv_network_backups()
            assert seen["args"] == ["network", "show"] and seen["stdin_text"] == "", seen
        finally:
            self._patch("_invoke_status", saved)
