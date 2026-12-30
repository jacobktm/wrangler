"""Pins for how a COSMIC app gets started, and for reading which session it landed in.

All offline: nothing here runs systemd or logind.  What is pinned is the shape of the start command, the reading of
`/proc/<pid>/cgroup`, and the refusal to report an unreadable thing as an absent one.

The reason it is pinned at all is measured (module docstring of `harness.cosmic.launch`, 10.17.91.235 on 2026-12-29):
an app started from the harness's ssh command ran in that ssh session's cgroup, NetworkManager refused its
`connection-deactivate` with `reason="Not authorized to deactivate connections"`, and `nmcli general permissions`
answered `network-control:auth` there but `network-control:yes` for the same user's process started through
`systemd-run --user`.  A test that starts the app one way and reports the outcome as the product's behaviour is
reporting its own launch context.
"""
from __future__ import annotations

from harness.cosmic import launch

GRAPHICAL = "0::/user.slice/user-1000.slice/session-2.scope"
SSH = "0::/user.slice/user-1000.slice/session-43.scope"

#: verbatim columns from `loginctl list-sessions --no-legend` on 10.17.91.235: the graphical session has seat0 and a
#: tty, the ssh session has neither
SESSIONS = (" 1 1000 system76 -     1610 manager -    no -\n"
            " 2 1000 system76 seat0 1707 user    tty1 no -\n"
            "43 1000 system76 -     7340 user    -    no -")


def fake_run(responses):
    """A `subprocess.run` stand-in: keyed by the first argument of each call, returning the queued answer."""

    def runner(command, capture_output=True, text=True, timeout=None):
        class Done:
            returncode = responses.get(tuple(command[:1]), (0, "", ""))[0]
            stdout = responses.get(tuple(command[:1]), (0, "", ""))[1]
            stderr = responses.get(tuple(command[:1]), (0, "", ""))[2]

        return Done()

    return runner


class TestReadingWhereAProcessLives:
    def test_the_cgroup_v2_line_is_the_scope(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("cat",): (0, f"{GRAPHICAL}\n", "")}))
        assert launch.process_scope(6048) == "/user.slice/user-1000.slice/session-2.scope"

    def test_a_process_that_cannot_be_read_is_a_gap_not_an_absent_session(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("cat",): (1, "", "No such file or directory")}))
        assert launch.process_scope(6048) is None, ("`None` means the scope is unknown; reporting `''` would read as "
                                                    "\"the process is in no session\", which is a claim we cannot make")

    def test_a_hanging_reader_is_a_gap_too(self, monkeypatch):
        def boom(command, **kwargs):
            raise OSError("input/output error")

        monkeypatch.setattr(launch.subprocess, "run", boom)
        assert launch.process_scope(6048) is None


class TestTheSessionsLogindKnows:
    def test_the_graphical_session_is_the_one_with_a_seat(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("loginctl",): (0, SESSIONS, "")}))
        answer = launch.session_scopes()
        assert answer["graphical"] == "2", answer
        assert [session["id"] for session in answer["sessions"] if not session["seat"]] == ["1", "43"], answer

    def test_logind_not_answering_is_reported_as_unknown(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run",
                            fake_run({("loginctl",): (1, "", "Failed to list sessions")}))
        answer = launch.session_scopes()
        assert answer["unreadable"] is True and answer["graphical"] is None, answer
        assert answer["sessions"] == [], answer
        assert "rc=1" in answer["note"] and "Failed to list sessions" in answer["note"], answer

    def test_logind_being_unrunnable_is_a_gap_too(self, monkeypatch):
        def boom(command, **kwargs):
            raise OSError("loginctl: not found")

        monkeypatch.setattr(launch.subprocess, "run", boom)
        answer = launch.session_scopes()
        assert answer["unreadable"] is True and "unknown, not absent" in answer["note"], answer

    def test_no_seated_session_is_said_out_loud(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run",
                            fake_run({("loginctl",): (0, "43 1000 system76 -     7340 user    -    no -", "")}))
        answer = launch.session_scopes()
        assert answer["graphical"] is None and "no session has a seat" in answer["note"], answer


class TestStartingTheAppInTheUsersOwnTree:
    def test_the_start_goes_through_the_user_manager(self, monkeypatch):
        asked = []

        def runner(command, capture_output=True, text=True, timeout=None):
            asked.append(list(command))

            class Done:
                returncode, stdout, stderr = 0, "", ""

            return Done()

        monkeypatch.setattr(launch.subprocess, "run", runner)
        monkeypatch.setattr(launch, "main_pid", lambda unit, **kwargs: 4321)
        monkeypatch.setattr(launch, "process_scope", lambda pid, **kwargs: GRAPHICAL)
        answer = launch.start_app(["cosmic-settings"], unit="gui-testing-cosmic-settings-1",
                                  env={"WAYLAND_DISPLAY": "wayland-1", "XDG_CURRENT_DESKTOP": "COSMIC",
                                       "XDG_SEAT": ""})
        assert asked[0][:len(launch.USER_MANAGER_PREFIX)] == list(launch.USER_MANAGER_PREFIX), asked
        assert "--setenv WAYLAND_DISPLAY=wayland-1" in " ".join(asked[0]), asked
        assert "XDG_SEAT" not in " ".join(asked[0]), "an empty value would put a blank variable in the app's env"
        assert answer["ok"] and answer["scope"] == GRAPHICAL, answer

    def test_the_scope_is_read_back_afterwards_because_the_command_line_proves_nothing(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("systemd-run",): (0, "", "")}))
        monkeypatch.setattr(launch, "main_pid", lambda unit, **kwargs: 4321)
        monkeypatch.setattr(launch, "process_scope", lambda pid, **kwargs: SSH)
        answer = launch.start_app(["cosmic-settings"], unit="gui-testing-cosmic-settings-2")
        assert answer["scope"] == SSH, ("recorded, so a run can be seen to have started its app in an ssh session - "
                                        "the exact situation that made NetworkManager refuse the harness's click")

    def test_a_rejected_unit_is_a_failure_with_the_tools_words(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run",
                            fake_run({("systemd-run",): (1, "", "Failed to create slice: Access denied")}))
        answer = launch.start_app(["cosmic-settings"], unit="gui-testing-cosmic-settings-3")
        assert answer["ok"] is False and "Access denied" in answer["note"], answer

    def test_a_unit_with_no_main_pid_is_not_reported_as_started(self, monkeypatch):
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("systemd-run",): (0, "", "")}))
        monkeypatch.setattr(launch, "main_pid", lambda unit, **kwargs: None)
        answer = launch.start_app(["cosmic-settings"], unit="gui-testing-cosmic-settings-4")
        assert answer["ok"] is False and "no MainPID" in answer["note"], answer


class TestWaitingForTheManagerToFinishStartingIt:
    """`systemd-run` returns when the unit is accepted, so one MainPID read races the fork.

    Measured on 10.17.91.235 on 2026-12-29 (run `20261230T005922Z-c9e4da`): three launches in one session, and the
    middle one was recorded as `systemd-run accepted the unit but reports no MainPID yet` with
    `"fallback": "launcher keystrokes"`.  The keystroke fallback starts the app in a context nobody has measured -
    the exact condition checklist item 1 refuses to test under - so a race in this file can silently void the item.
    """

    def test_the_pid_is_read_again_until_the_wait_runs_out(self, monkeypatch):
        reads = []

        def slow_main_pid(unit, *, timeout=10.0):
            reads.append(unit)
            return None if len(reads) < 3 else 4242

        monkeypatch.setattr(launch, "main_pid", slow_main_pid)
        monkeypatch.setattr(launch.subprocess, "run", fake_run({("systemd-run",): (0, "", "")}))

        record = launch.start_app(["cosmic-settings"], unit="late-start", env={}, wait_s=1.0)
        assert record["ok"] is True and record["pid"] == 4242, record
        assert len(reads) >= 3, f"MainPID was read {len(reads)} time(s); a single read loses a slow start"

    def test_a_start_that_never_produces_a_process_says_what_the_unit_did(self, monkeypatch):
        """`no MainPID` covers "still starting" and "already crashed", and those are different sentences.

        Measured on this box on 2026-12-29: an app started without a Wayland socket in the unit's environment died
        immediately - `Main process exited, code=dumped, status=6/ABRT` - while a window that merely starts slowly
        stays `active`.  The record has to tell them apart, or a broken environment reads as a slow box.
        """
        monkeypatch.setattr(launch, "main_pid", lambda unit, *, timeout=10.0: None)
        monkeypatch.setattr(launch.subprocess, "run", fake_run({
            ("systemd-run",): (0, "", ""),
            ("systemctl",): (0, "failed\nfailed\ncore-dump\n", ""),
        }))

        record = launch.start_app(["cosmic-settings"], unit="crashed-start", env={}, wait_s=0.5)
        assert record["ok"] is False, record
        assert "core-dump" in record["note"], record["note"]

    def test_the_unit_state_reads_three_properties_in_one_call(self, monkeypatch):
        calls = []

        def runner(command, capture_output=True, text=True, timeout=None):
            calls.append(command)

            class Done:
                returncode, stdout, stderr = 0, "activating\nstart-pre\nsuccess\n", ""

            return Done()

        monkeypatch.setattr(launch.subprocess, "run", runner)
        assert launch.unit_state("still-starting") == "activating/start-pre/success"
        assert len(calls) == 1, calls
        assert "ActiveState,SubState,Result" in " ".join(calls[0]), calls[0]

    def test_a_manager_that_refuses_to_answer_is_not_reported_as_inactive(self, monkeypatch):
        def runner(command, capture_output=True, text=True, timeout=None):
            class Done:
                returncode, stdout, stderr = 1, "", "Failed to connect to bus: No such file or directory\n"

            return Done()

        monkeypatch.setattr(launch.subprocess, "run", runner)
        state = launch.unit_state("unreachable")
        assert state.startswith("unreadable"), state
        assert "Failed to connect to bus" in state, state
