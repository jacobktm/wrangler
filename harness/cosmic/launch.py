"""How a COSMIC app is started, and which session that puts it in.

Why this module exists at all, measured on 10.17.91.235 (26.04) on 2026-12-29: a trial script started the
Settings window with `setsid nohup cosmic-settings &` from an ssh command, clicked the Wi-Fi row's
`Disconnect`, and the box kept its connection.  NetworkManager's own audit line said why:

    audit: op="connection-deactivate" uuid="bb40..." name="System76" pid=6048 uid=1000 result="fail"
           reason="Not authorized to deactivate connections"

The same click by a window the person opened themselves, three minutes later, was granted:

    audit: op="connection-deactivate" ... pid=6586 uid=1000 result="success"
    device (wlp192s0): state change: activated -> deactivating (reason 'user-requested', ...)

Same user, same machine, same binary, same second-scale timing.  The difference is which **login session** the
process runs in, because polkit decides `allow_active` from that and NetworkManager asks polkit.  `nmcli general
permissions` says the same thing in one place, for the two contexts:

    from a process in the ssh session's cgroup (…/user-1000.slice/session-43.scope):
        org.freedesktop.NetworkManager.network-control:auth
        org.freedesktop.NetworkManager.settings.modify.system:auth
        org.freedesktop.NetworkManager.wifi.scan:auth
    from the same user's process in the user manager's own tree (started with `systemd-run --user`):
        org.freedesktop.NetworkManager.network-control:yes
        org.freedesktop.NetworkManager.settings.modify.system:yes
        org.freedesktop.NetworkManager.wifi.scan:yes

So a harness that launches the app from its ssh session silently tests a *less privileged* app than the one a
person clicks.  Every polkit-gated control - disconnect, forget a network, change the hostname - would have been
recorded as broken when what was broken was how we started the program.  Starting through the user manager (or
through the desktop's own launcher, whose process is also in that tree) is what makes the app the person's equal.

Nothing here guesses at that from the command used: `process_scope` reads `/proc/<pid>/cgroup` afterwards, and the
witnesses report what they read.
"""
from __future__ import annotations

import subprocess
import time
from typing import Any

#: Environment a COSMIC app needs that the user manager does not already have.  `DBUS_SESSION_BUS_ADDRESS` and
#: `XDG_RUNTIME_DIR` come from the manager itself; the display and desktop name come from the graphical session.
PASSTHROUGH_ENV = ("WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SEAT", "DISPLAY")

#: Prefix that puts a command in the **user manager's** tree instead of the caller's login session.  Measured:
#: `systemd-run --user` then `nmcli general permissions` answers `yes` where the same user's ssh session answers
#: `auth`.  `--collect` frees the transient unit when the app exits, so a run does not accumulate one unit per
#: launch.
USER_MANAGER_PREFIX = ("systemd-run", "--user", "--quiet", "--collect")

#: Transient units started here are named this so a leftover one can be found and stopped without killing
#: anything else the user owns.
UNIT_BASE = "gui-testing-cosmic-settings"


def process_scope(pid: int, *, timeout: float = 5.0) -> str | None:
    """Which cgroup a process is in, read from the kernel - the thing polkit's answer depends on.

    `None` means it could not be read (the pid is gone, or the file is not readable), which is reported as a gap
    rather than as "in no session".
    """
    try:
        completed = subprocess.run(["cat", f"/proc/{int(pid)}/cgroup"], capture_output=True, text=True,
                                   timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if completed.returncode != 0:
        return None
    for line in completed.stdout.splitlines():
        # cgroup v2 line: `0::/user.slice/user-1000.slice/session-43.scope`
        if line.startswith("0::"):
            return line[3:].strip() or None
    return None


def unit_state(unit: str, *, timeout: float = 10.0) -> str:
    """What systemd says the transient unit is doing - the difference between "still starting" and "already exited".

    A launch that produced no MainPID used to be recorded as one sentence, and the two cases in it mean opposite
    things: an app that is slow to appear is fine, an app that crashed on the way up (a missing Wayland socket,
    measured on this box) will never appear at all.
    """
    try:
        completed = subprocess.run(
            ["systemctl", "--user", "show", unit, "--property=ActiveState,SubState,Result", "--value"],
            capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return f"unreadable: {type(error).__name__}"
    values = [value.strip() for value in (completed.stdout or "").splitlines()]
    if completed.returncode != 0 or not any(values):
        return "unreadable: " + (completed.stderr or completed.stdout or "").strip()[:120]
    return "/".join(value for value in values if value)


def main_pid(unit: str, *, timeout: float = 10.0) -> int | None:
    """The pid systemd-run reports for a transient unit, or None if it has none."""
    try:
        completed = subprocess.run(["systemctl", "--user", "show", unit, "--property=MainPID", "--value"],
                                   capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        pid = int(completed.stdout.strip())
    except ValueError:
        return None
    return pid or None


def start_app(command: list[str], *, unit: str, env: dict[str, str] | None = None,
              wait_s: float = 1.5, timeout: float = 20.0) -> dict[str, Any]:
    """Start a desktop app inside the user's own manager, and say where it actually landed.

    The record is the point: `scope` is read back after the start, so a run can show the context the app's
    clicks were made from instead of leaving a reader to trust the command line.  `launched_via_manager` is
    whether the start command began with `USER_MANAGER_PREFIX` - a start that did not go through the manager is
    not automatically wrong (the desktop's launcher is fine too), it is simply not covered by the measurement
    above, and the record says so.
    """
    full = list(USER_MANAGER_PREFIX) + ["--unit", unit]
    for key, value in sorted((env or {}).items()):
        if value:
            full += ["--setenv", f"{key}={value}"]
    full += list(command)
    try:
        started = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return {"ok": False, "unit": unit, "command": full, "note": f"{type(error).__name__}: {error}"}
    if started.returncode != 0:
        return {"ok": False, "unit": unit, "command": full,
                "note": (started.stderr or started.stdout or "").strip()[:200]}
    #: `systemd-run` answers as soon as the manager has **accepted** the unit, not when the process exists, so a
    #: single MainPID read races it.  Measured on 10.17.91.235 on 2026-12-29 (run `20261230T005922Z-c9e4da`): of
    #: three launches in one session, one read its MainPID too early, was recorded as "reports no MainPID yet", and
    #: the caller fell back to launcher keystrokes - a start in a context this item has not measured, which is the
    #: one thing the launch half exists to prevent.  So the same wait is spent reading more than once.
    deadline = time.monotonic() + max(0.5, wait_s)
    pid = None
    while True:
        pid = main_pid(unit)
        if pid or time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    scope = process_scope(pid) if pid else None
    note = "" if pid else ("systemd-run accepted the unit but it has no MainPID after "
                           f"{wait_s:.1f}s; unit state: {unit_state(unit)}")
    return {"ok": bool(pid), "unit": unit, "command": full, "pid": pid, "scope": scope,
            "launched_via_manager": True, "note": note}


def stop_app(*, unit: str, timeout: float = 15.0) -> dict[str, Any]:
    """Stop a transient unit started by :func:`start_app` (cleanup, not the app's own close)."""
    try:
        stopped = subprocess.run(["systemctl", "--user", "stop", unit], capture_output=True, text=True,
                                 timeout=timeout)
    except (OSError, subprocess.SubprocessError) as error:
        return {"stopped": False, "unit": unit, "note": f"{type(error).__name__}: {error}"}
    return {"stopped": stopped.returncode == 0, "unit": unit,
            "note": (stopped.stderr or stopped.stdout or "").strip()[:160]}


def session_scopes(*, timeout: float = 10.0) -> dict[str, Any]:
    """What logind says about the sessions this user has, including which one has a seat.

    Read rather than assumed: the graphical session is the one with a seat, and it is the one polkit counts as
    an active local session for `allow_active` rules.  An ssh session has none, which is what made the audit
    refusal above.  `unreadable` says so when logind does not answer, instead of reporting no sessions.
    """
    try:
        listed = subprocess.run(["loginctl", "list-sessions", "--no-legend"], capture_output=True, text=True,
                                timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return {"sessions": [], "graphical": None, "unreadable": True,
                "note": "loginctl did not answer: the sessions are unknown, not absent"}
    if listed.returncode != 0:
        #: A failed command is a gap, not a fact.  Answering "no session has a seat" here would have been a claim
        #: about the desktop made by a command that never answered - and a pin found it.
        return {"sessions": [], "graphical": None, "unreadable": True,
                "note": f"loginctl said (rc={listed.returncode}): {(listed.stderr or '').strip()[:140] or 'nothing'}"}
    sessions: list[dict[str, str]] = []
    for line in listed.stdout.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        # `Id  User  Uid  Seat  ...` with `-` where there is no seat
        sessions.append({"id": fields[0], "user": fields[1], "uid": fields[2],
                         "seat": fields[3] if fields[3] != "-" else ""})
    seated = [session for session in sessions if session["seat"]]
    return {"sessions": sessions, "graphical": seated[0]["id"] if seated else None,
            "unreadable": False, "note": "" if seated else "no session has a seat: nothing here is a graphical session"}
