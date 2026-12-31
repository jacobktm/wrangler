"""Privileged primitives for reboot-aware runs.

``pytest.sh`` installs a deliberately narrow sudoers rule that whitelists
exactly one command: the root-owned wrapper script at :data:`HELPER_PATH`.  That
wrapper ``cd``s to a root-owned snapshot of this package and execs the package's
reboot CLI, so the passwordless-sudo grant can never be steered toward
user-writable code.

Why not grant ``python3 -m harness.reboot <subcmd>`` directly?  ``sudo`` keeps
the caller's working directory and ``python3 -m`` puts that directory on
``sys.path``, so ``cd /tmp/evil && sudo -n python3 -m harness.reboot status``
would execute attacker-controlled Python as root.  Likewise, granting ``tee``,
``cat`` or ``rm`` gives root-level writes/deletes to whichever paths appear in
the rule.  Both shapes are replaced here by one fixed command whose behaviour is
decided by root-owned code.

Two roles:

* client side, running as the test user: :func:`priv_read`, :func:`priv_write`,
  :func:`priv_remove`, :func:`priv_sysrq`, :func:`priv_reboot`,
  :func:`priv_reboot_graceful`, :func:`priv_boot_log`, :func:`priv_cleanup`,
  :func:`priv_network_check`, :func:`priv_network_rejoin`, :func:`priv_network_backup`,
  :func:`priv_network_restore`, :func:`priv_network_backups`
* server side, running as root when the wrapper executes the CLI:
  :func:`dispatch` and its :func:`cmd_*` handlers

Every target path is hard-coded or allowlisted here, on purpose: the caller must
not be able to choose an arbitrary file.  The sudoers file itself is only ever
*removed* (see :func:`cmd_cleanup`), never written, so a compromised run cannot
widen its own grant.  The journal reads offered by :func:`cmd_boot_log` are the
same shape on purpose: a name picks one of a few fixed command lines, and no
caller-supplied text ever reaches argv.

Standard library only: the wrapper runs the system interpreter, not the project
virtualenv.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "COSMIC_GREETER_CONFIG",
    "DM_UNITS",
    "GDM_CONFIGS",
    "GREETD_CONFIG",
    "HELPER_PATH",
    "KEEP_SETUP_FLAG",
    "KERNEL_GUARD_STATE",
    "KERNEL_GUARD_SYSCTLS",
    "LIGHTDM_CONFIG",
    "LINGER_MARKER_DIR",
    "SDDM_CONFIG",
    "SERVER_ACTIONS",
    "SNAPSHOT_DIR",
    "STATE_DIR",
    "SUDOERS_FILE",
    "UNIT_FILE_NAME",
    "dispatch",
    "helper_available",
    "linger_enabled",
    "linger_status",
    "priv_cleanup_sudoers",
    "priv_cleanup_unit",
    "priv_boot_log",
    "priv_dm",
    "priv_kernel_guard",
    "PROFILE_BACKUP_DIR",
    "priv_network_backups",
    "priv_network_backup",
    "priv_network_check",
    "priv_network_rejoin",
    "priv_network_delete",
    "priv_network_restore",
    "priv_read",
    "priv_reboot",
    "priv_reboot_graceful",
    "priv_remove",
    "priv_sysrq",
    "priv_write",
]

# Root-owned wrapper whitelisted in sudoers.  Overridable for unusual installs
# and for tests; ``pytest.sh`` exports this to the whole run.
HELPER_PATH = Path(
    os.environ.get("GUI_TESTING_PRIVILEGED_HELPER", "/usr/local/libexec/gui-testing-privileged")
)

# Root-owned copy of this package that the wrapper executes.
SNAPSHOT_DIR = Path(
    os.environ.get("GUI_TESTING_PRIVILEGED_SNAPSHOT", "/usr/local/libexec/gui-testing")
)

# Harness state directory (snapshots of display-manager configuration).
STATE_DIR = Path("/var/lib/gui-testing")

#: Where a connection profile is copied before a destructive network test.  **Root-only on purpose**: a NetworkManager
#: system profile in keyfile form contains the WPA passphrase in the clear, so this directory holds exactly the secret
#: that forgetting a network destroys.  0700, files 0600, never copied into a bundle, never printed.
PROFILE_BACKUP_DIR = Path("/var/lib/gui-testing/profile-backups")

#: NetworkManager's own profile directory, the one fixed place a backup may be read from.
NM_SYSTEM_CONNECTIONS = Path("/etc/NetworkManager/system-connections")

# The sudoers rule the harness installs.  Removable by ``cleanup`` only.
SUDOERS_FILE = Path("/etc/sudoers.d/gui-testing")

# Display-manager configurations the harness is allowed to edit.
COSMIC_GREETER_CONFIG = Path("/etc/greetd/cosmic-greeter.toml")
GREETD_CONFIG = Path("/etc/greetd/config.toml")
GDM_CONFIGS = (Path("/etc/gdm3/custom.conf"), Path("/etc/gdm/custom.conf"))
LIGHTDM_CONFIG = Path("/etc/lightdm/lightdm.conf")
SDDM_CONFIG = Path("/etc/sddm.conf.d/zz-gui-testing-autologin.conf")

# Name of the systemd user unit that resumes a run after a reboot.
UNIT_FILE_NAME = "gui-testing-resume.service"

# Exact paths that may be read, written or removed.  SUDOERS_FILE is excluded on
# purpose: the helper only ever deletes it.
EDITABLE_EXACT = (
    COSMIC_GREETER_CONFIG,
    GREETD_CONFIG,
    LIGHTDM_CONFIG,
    SDDM_CONFIG,
    *GDM_CONFIGS,
)

# SysRq entry points, keyed by the single character the harness writes.
SYSRQ_TARGETS = {
    "1": Path("/proc/sys/kernel/sysrq"),
    "b": Path("/proc/sysrq-trigger"),
}

# Subcommands handled here rather than by :mod:`harness.reboot.__main__`.
SERVER_ACTIONS = (
    "read", "write", "remove", "sysrq", "reboot", "reboot-graceful",
    "cleanup-unit", "dm", "kernel-guard", "linger", "keep-setup", "boot-log",
    "network",
)

#: A Wi-Fi network name and key, re-checked **here** as well as on the hub.  The helper runs as root and the
#: caller is a test user, so the helper's own rule holds: it accepts only a narrow shape, and the values reach
#: ``nmcli`` as argv of a direct exec - never through a shell, never as part of a command line a person reads
#: back.
#:
#: The name's regex is ``hub/config.py``'s verbatim, metacharacters and all, and the two are pinned against each
#: other in ``tests/test_network_item.py``.  Two reasons it is the *same* rule rather than a looser one: a hub
#: that accepts what the helper refuses is a settings page that promises a rejoin the box cannot perform, and the
#: same name is used to build witness commands that **do** go through a shell on the box - so a name the helper
#: happened to exec safely would still be a name the suite injects elsewhere.
#:
#: The key stays looser than the name on purpose: a WPA passphrase may legitimately hold ``;`` or ``$``, and it
#: only ever travels as one stdin line, never as an argument or a shell word.
SSID_RE = re.compile(r"^(?!.*[" + r";|&`$*<>\\\"'" + r"])[!-~ ]{1,32}$")
PSK_RE = re.compile(r"^[\x21-\x7e ]{8,63}$")

#: Which helper verbs carry a payload on stdin.  Everything else must not read stdin at all, and that is a measured
#: rule, not a style preference: reading it for a verb that needs nothing waits for a keypress on a terminal, and
#: under pytest it dies outright - `tests/test_reboot_ladder.py::TestBootLog::test_the_helper_cli_admits_boot_log`
#: failed on 10.17.90.120 on 2026-12-30 with `OSError: pytest: reading from stdin while output is captured!`, which
#: put a failing line in the offline self-test of every box run for a reason that had nothing to do with boot logs.
PAYLOAD_ACTIONS = ("write", "network")


def read_payload() -> str:
    """Read a payload verb's stdin, or return "" when there is nothing to read.

    The pair of failures this closes: the entry point used to drop stdin entirely (so `network rejoin` arrived empty
    and refused a request that had named both its ssid and its key), and it then read stdin unconditionally (so every
    other verb either blocked or raised).  An unreadable stdin is no payload, and the verb's own argument check says
    whether that is a refusal.
    """
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
        return sys.stdin.read()
    except (OSError, ValueError):
        return ""
#: An interface name: ``wlp192s0``, ``wlan0``.  Nothing else, because this one arrives as an argument and is
#: passed to ``nmcli ifname``.
DEVICE_RE = re.compile(r"^[A-Za-z0-9]{2,16}$")

#: A NetworkManager connection **id**, for the backup and restore verbs.  Deliberately stricter than an SSID: it is
#: used to build a filename, so `/`, `..`, spaces and every shell metacharacter are out, and the resulting path is
#: always `PROFILE_BACKUP_DIR/<this shape>.keyfile` - the caller never chooses a path.
PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

#: Display-manager service units, in the order the harness tries them.
DM_UNITS = ("gdm3", "gdm", "cosmic-greeter", "lightdm", "sddm")

#: Safety net for a driver Oops during a run.  An Oops on the GPU path leaves
#: the machine alive but frozen with interrupts disabled - nothing resumes, the
#: console is dead, and the run sits there until someone presses the power
#: button (seen on Pop!_OS 22.04, nvidia-open 595).  Panicking instead turns it
#: into a reboot the resume unit picks up in seconds.
#:
#: `softlockup_panic` only covers a loop that still takes the scheduler tick; a
#: machine stuck with interrupts off - which is what the paragraph above
#: describes, and what a hang inside the reboot path looks like - never ticks, so
#: only the hard lockup detector (NMI based) fires for it.  Measured on the
#: Pop!_OS 24.04/COSMIC box on 2026-12-14, after it failed to come back from a
#: transition reboot for 3984 minutes with an empty `/sys/fs/pstore`:
#: `kernel.hardlockup_panic = 0` and `kernel.nmi_watchdog = 0`, i.e. that detector
#: was off, so a stuck CPU stayed silent forever.
#:
#: Only armed while a run is live; :func:`cmd_kernel_guard` restores whatever
#: was in effect beforehand, and the boot-time recovery unit disarms it if the
#: run died without cleaning up.
KERNEL_GUARD_SYSCTLS = {
    "kernel.panic": "30",
    "kernel.panic_on_oops": "1",
    "kernel.softlockup_panic": "1",
    "kernel.hardlockup_panic": "1",
}

#: Tried but not required: some CPUs cannot turn the NMI watchdog on at runtime,
#: and losing hard-lockup detection is not a reason to refuse the rest of the
#: guard.  What happened is reported so a run log says which detectors were live.
KERNEL_GUARD_OPTIONAL_SYSCTLS = {
    "kernel.nmi_watchdog": "1",
}

#: Written by the reboot verbs themselves, seconds before the machine is asked to
#: restart, and never left behind - the box is going down either way, so unlike
#: :data:`KERNEL_GUARD_SYSCTLS` these need no snapshot and no disarm.
#:
#: Why they are worth writing at all: on 2026-12-11 and 2026-12-14 the COSMIC
#: machine was asked for eighteen raw ``reboot`` verbs and four of them never
#: brought the machine back - the panel stayed black for 9, 20, 103 and 3984
#: minutes until someone forced the power off.  Each of those boots ends the same
#: way in the journal: the sudo line naming this verb, and then nothing at all,
#: not one service-stop or kernel shutdown record.  Whatever stalled inside the
#: kernel's device shutdown, the machine's defaults made it invisible and
#: permanent - it boots ``quiet splash loglevel=0 systemd.show_status=false``, so
#: the panel shows nothing; ``kernel.hung_task_panic=0`` means a task wedged in
#: the shutdown path only prints a warning nobody is watching; and with
#: ``kernel.panic=0`` even a panic would sit there forever.  Arming these turns
#: the same stall into a panic that leaves an EFI pstore record and, when the run
#: also armed :data:`KERNEL_GUARD_SYSCTLS`, restarts by itself in 30 s.
REBOOT_STALL_SYSCTLS = {
    "kernel.hung_task_panic": "1",
    "kernel.printk": "7 4 1 7",
}

#: Fallback for boxes that ship the blocked-task detector switched off: a timeout
#: of 0 disables it, which would leave nothing to panic.
REBOOT_STALL_TASK_TIMEOUT = "120"

#: Seconds to sit at a panic screen before restarting, for the case where the run
#: never armed :data:`KERNEL_GUARD_SYSCTLS`.  Written only when the machine's own
#: value is the distro default of 0, which means "sit here forever".
REBOOT_STALL_PANIC_REBOOT = "30"

#: Saved pre-run sysctl values, so ``kernel-guard off`` puts them back.
KERNEL_GUARD_STATE = STATE_DIR / "kernel-guard.json"

#: Saved pre-run linger state per user, so ``linger off`` puts it back.
LINGER_STATE = STATE_DIR / "linger.json"


# ---------------------------------------------------------------------------
# Server side (runs as root)
# ---------------------------------------------------------------------------


class HelperPathError(ValueError):
    """Raised when a requested path is not on the helper's allowlist."""


def _resolved(path_text: str) -> Path:
    """Absolute, symlink-resolved path, rejecting anything indirection-prone."""
    candidate = Path(path_text)
    if not candidate.is_absolute():
        raise HelperPathError(f"refusing relative path: {path_text!r}")
    resolved = Path(os.path.realpath(str(candidate)))
    if resolved != Path(os.path.normpath(str(candidate))):
        raise HelperPathError(f"refusing path that resolves elsewhere: {path_text!r} -> {resolved}")
    return resolved


def _is_unit_file(path: Path) -> bool:
    parts = path.parts
    if path.name != UNIT_FILE_NAME:
        return False
    if parts[0] != "/" or len(parts) < 2 or parts[1] not in ("home", "root"):
        return False
    return ".config" in parts and "systemd" in parts and "user" in parts


def guard(path_text: str, *, remove: bool = False) -> Path:
    """Return the allowlisted absolute path for ``path_text``.

    Raises :class:`HelperPathError` for anything the helper is not permitted to
    touch.  ``remove`` additionally accepts resume-unit unit files and symlinks
    under a user's ``.config/systemd/user`` tree.
    """
    resolved = _resolved(path_text)
    if resolved in EDITABLE_EXACT:
        return resolved
    if resolved.parent == STATE_DIR and resolved.name not in ("", "."):
        return resolved
    if remove and _is_unit_file(resolved):
        return resolved
    raise HelperPathError(f"path is not on the helper allowlist: {resolved}")


def cmd_read(path_text: str) -> tuple[int, str]:
    try:
        return 0, guard(path_text).read_text(encoding="utf-8")
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    except OSError:
        # Missing or unreadable: the caller treats empty output as "absent".
        return 1, ""


def cmd_write(path_text: str, text: str) -> tuple[int, str]:
    try:
        destination = guard(path_text)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Write-and-rename so a reboot landing mid-write cannot truncate state.
        tmp = destination.parent / f".{destination.name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.sync()
        tmp.replace(destination)
        os.sync()
        return 0, ""
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    except OSError as exc:
        return 1, f"write failed: {exc}\n"


def cmd_remove(path_text: str) -> tuple[int, str]:
    try:
        target = guard(path_text, remove=True)
    except HelperPathError as exc:
        return 2, f"{exc}\n"
    try:
        target.unlink()
        return 0, ""
    except FileNotFoundError:
        return 0, ""
    except OSError as exc:
        return 1, f"remove failed: {exc}\n"


def cmd_cleanup_unit(path_text: str) -> tuple[int, str]:
    """Remove a resume unit *and* its ``.wants`` symlink in one allowlisted call."""
    rc, message = cmd_remove(path_text)
    unit = Path(path_text)
    if unit.parent.name == "user":
        wants = unit.parent / "graphical-session.target.wants" / unit.name
        try:
            wants.unlink()
        except (FileNotFoundError, OSError):
            pass
    return rc, message


def cmd_sysrq(value: str) -> tuple[int, str]:
    target = SYSRQ_TARGETS.get(value)
    if target is None:
        return 2, f"sysrq value must be one of {sorted(SYSRQ_TARGETS)}\n"
    try:
        target.write_text(value, encoding="utf-8")
        return 0, ""
    except OSError as exc:
        return 1, f"sysrq write to {target} failed: {exc}\n"


def _systemctl(args: Sequence[str], *, timeout: float = 30.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["systemctl", *args], capture_output=True, text=True, timeout=timeout, check=False,
    )


def _running_dm_unit() -> str | None:
    """Name of the display-manager service that is running, or ``None``."""
    try:
        result = _systemctl(
            ["list-units", "--type=service", "--state=running", "--plain", "--no-legend"],
        )
    except (OSError, subprocess.SubprocessError):
        return None
    known = set(DM_UNITS)
    for line in result.stdout.splitlines():
        unit = (line.split(None, 1) or [""])[0].strip()
        stem = unit[: -len(".service")] if unit.endswith(".service") else unit
        if stem in known:
            return unit
    return None


def _installed_dm_unit() -> str | None:
    """First display-manager unit installed on this system, running or not."""
    for candidate in DM_UNITS:
        try:
            result = _systemctl(["list-unit-files", f"{candidate}.service", "--plain", "--no-legend"])
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode == 0 and candidate in result.stdout:
            return f"{candidate}.service"
    return None


#: How long the display manager may stay stopped before the helper puts it back
#: by itself.  A run always brings the session back when its own work is done;
#: this covers the case where the run is killed while the session is down, which
#: otherwise leaves the machine with no GUI session and no process left that
#: intends to restore one.
DM_RESTORE_GUARD_SEC = 900

DM_RESTORE_GUARD_UNIT = "gui-testing-dm-restore"


def _arm_dm_restore_guard() -> str:
    """Arm a one-shot that starts the display manager if nothing else does.

    A transient *system* unit, so it belongs neither to the user manager nor to
    the session being taken down, and it is gone once it has fired.  The point is
    that a display manager stopped for a discrete-GPU power toggle must come back
    even if the process that stopped it does not.
    """
    command = [
        "systemd-run",
        f"--on-active={DM_RESTORE_GUARD_SEC}s",
        f"--unit={DM_RESTORE_GUARD_UNIT}",
        "--property=Type=oneshot",
        str(HELPER_PATH), "dm", "start",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"WARNING: display manager restore guard failed to arm: {exc}"
    detail = (result.stderr or result.stdout or "").strip()
    if result.returncode != 0 and "already exists" not in detail:
        return f"WARNING: display manager restore guard failed to arm: {detail}"
    return (
        f"display manager restore guard armed: {DM_RESTORE_GUARD_UNIT} will start "
        f"it in {DM_RESTORE_GUARD_SEC}s if it is still down"
    )


def cmd_dm(action: str) -> tuple[int, str]:
    """Stop or start the display manager.

    This exists for one reason: powering the discrete GPU off while the display
    server still holds it oopses the driver and freezes the machine with
    interrupts disabled (nvidia-open 595 on Pop!_OS 22.04: ``nv_drm_dev_unload``
    -> ``RevokeSubOwnership`` NULL deref, "Xorg exited with irqs disabled").  A
    graphics-power test has to take the session down first, and bring it back
    afterwards.  The unit is detected, never supplied by the caller.
    """
    if action not in ("stop", "start", "restart"):
        return 2, "dm expects stop|start|restart\n"
    unit = _running_dm_unit()
    if unit is None:
        if action == "stop":
            return 0, "no display manager running\n"
        unit = _installed_dm_unit()
    if unit is None:
        return 1, "no known display manager unit on this system\n"
    try:
        result = _systemctl([action, unit], timeout=120.0)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"systemctl {action} {unit} failed: {exc}\n"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return 1, f"systemctl {action} {unit}: {detail}\n"
    if action == "stop":
        # Armed after the stop, never before: the guard is only meaningful for a
        # display manager that is actually down, and arming it against a stop
        # that failed would start a session nobody asked for.
        return 0, f"display manager {unit} stopped\n{_arm_dm_restore_guard()}\n"
    return 0, f"display manager {unit} {action}ed\n"


def _sysctl_path(name: str) -> Path:
    return Path("/proc/sys") / Path(*name.split("."))


def _lingerable_user(candidate: str | None) -> str | None:
    """Validate *candidate* as a local non-root account we may enable linger for.

    ``loginctl enable-linger`` is only ever wanted for the desktop user that owns
    the run, so anything else (root, a name that is not in the passwd database, a
    system account) is rejected here rather than passed on to loginctl.
    """
    if not candidate:
        return None
    try:
        entry = pwd.getpwnam(candidate)
    except (KeyError, ValueError):
        return None
    if entry.pw_uid < 1000:
        return None
    return entry.pw_name


def _loginctl(verb: str, user: str, *args: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    command = ["loginctl", verb, user, *args]
    try:
        return subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        # A synthetic result keeps callers free of exception handling.
        return subprocess.CompletedProcess(command, 1, "", str(exc))


#: Where logind records linger, one empty file per user.  This is what logind
#: itself reads, so it is the fallback probe when the query verbs disagree.
LINGER_MARKER_DIR = Path("/var/lib/systemd/linger")


def _linger_marker(user: str) -> bool | None:
    """Linger from logind's own marker file, or None if it cannot be read."""
    if not user or "/" in user or user in (".", ".."):
        return None
    try:
        return (LINGER_MARKER_DIR / user).exists()
    except OSError:
        return None


def linger_enabled(user: str) -> bool:
    """Whether loginctl keeps *user*'s manager alive with no session.

    ``loginctl show-linger`` is not available everywhere: it is a newer verb,
    and Pop!_OS 22.04 (systemd 249) answers "Unknown command verb" with no
    output.  A probe that trusts it therefore reports linger off on a machine
    where the run armed it, which made a dGPU power toggle refuse to stop the
    display manager it needed to stop.  ``show-user -p Linger`` answers on old
    and new systemd alike; the marker file is the fallback, since it is the
    thing logind acts on.
    """
    enabled, _ = linger_status(user)
    return enabled


def linger_status(user: str) -> tuple[bool, str]:
    """Linger for *user* plus how it was determined, for the ``status`` action."""
    result = _loginctl("show-user", user, "-p", "Linger")
    detail = (result.stdout or "").strip()
    if result.returncode == 0 and "=" in detail:
        value = detail.split("=", 1)[1].strip()
        return value == "yes", f"{detail} (loginctl show-user)"
    marker = _linger_marker(user)
    if marker is not None:
        return marker, f"{LINGER_MARKER_DIR / user}: {'present' if marker else 'absent'}"
    problem = (result.stderr or result.stdout or "").strip() or "no way to query linger"
    return False, problem


def _linger_enabled(user: str) -> bool:
    """Back-compatible alias for :func:`linger_enabled`."""
    return linger_enabled(user)


def _read_linger_state() -> dict[str, bool]:
    """Per-user record of whether linger was already on before the run."""
    try:
        data = json.loads(LINGER_STATE.read_text(encoding="utf-8"))
        return {str(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_linger_state(state: dict[str, bool]) -> None:
    try:
        LINGER_STATE.parent.mkdir(parents=True, exist_ok=True)
        LINGER_STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def cmd_linger(action: str, username: str | None = None) -> tuple[int, str]:
    """Keep ``user@<uid>.service`` alive with or without a graphical session.

    A reboot-aware run lives in the test user's systemd *user* manager, which
    logind stops when that user's last session ends.  Stopping the display
    manager - which a discrete-GPU power toggle requires - would therefore kill
    the run along with it.  Linger keeps the user manager up for the duration of
    the run; ``off`` puts linger back the way it was rather than simply clearing
    it, so a machine that already had linger is left alone.
    """
    if action not in ("on", "off", "status"):
        return 2, "linger expects on|off|status\n"
    user = _lingerable_user(username)
    if user is None:
        return 2, "linger needs --user naming a local (uid >= 1000) account\n"

    if action == "status":
        enabled, detail = linger_status(user)
        return (0 if enabled else 1), detail + "\n"

    state = _read_linger_state()
    if action == "on":
        if user not in state:
            state[user] = _linger_enabled(user)
            _write_linger_state(state)
        result = _loginctl("enable-linger", user)
    else:
        was_on = state.pop(user, False)
        _write_linger_state(state)
        if was_on:
            # Linger predates the run: leave it alone and report what is there.
            # (This used to re-query with show-linger, a verb old systemd does
            # not have, so undoing a run reported a failure instead of a no-op.)
            enabled, detail = linger_status(user)
            return (0 if enabled else 1), f"linger left on for {user}: {detail}\n"
        result = _loginctl("disable-linger", user)

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return 1, f"linger {action} for {user} failed: {detail}\n"
    return 0, f"linger {action} for {user}\n"


def cmd_kernel_guard(action: str) -> tuple[int, str]:
    """Arm or disarm :data:`KERNEL_GUARD_SYSCTLS` for the duration of a run.

    Previous values are kept in :data:`KERNEL_GUARD_STATE` so disarming puts
    the machine back exactly as it was.  Idempotent in both directions: arming
    twice does not overwrite the saved snapshot, and disarming an unarmed
    machine succeeds.
    """
    if action not in ("on", "off", "status"):
        return 2, "kernel-guard expects on|off|status\n"

    def current() -> dict[str, str]:
        values: dict[str, str] = {}
        for name in list(KERNEL_GUARD_SYSCTLS) + list(KERNEL_GUARD_OPTIONAL_SYSCTLS):
            try:
                values[name] = _sysctl_path(name).read_text(encoding="utf-8").strip()
            except OSError:
                values[name] = "unreadable"
        return values

    if action == "status":
        armed = KERNEL_GUARD_STATE.is_file()
        lines = [f"armed: {armed}"]
        lines += [f"  {name} = {value}" for name, value in current().items()]
        return 0, "\n".join(lines) + "\n"

    if action == "on":
        # A state file does not mean the machine is armed.  The saved values live in
        # /var/lib/gui-testing and survive a reboot; the sysctls they describe do
        # not.  Reaching `on` with a stale file - a previous run that never got to
        # `off`, then a boot - used to print "kernel guard already armed" and change
        # nothing, and `--setup-only` reported "Armed panic-on-Oops for this run" on
        # a machine reading kernel.panic=0: the guard existed on paper only.  So
        # verify the values, and re-arm whatever fell back to the default.
        re_armed = KERNEL_GUARD_STATE.is_file()
        saved: dict[str, str] = {}
        if re_armed:
            try:
                loaded = json.loads(KERNEL_GUARD_STATE.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    saved = {str(k): str(v) for k, v in loaded.items()}
            except (OSError, ValueError):
                saved = {}
        restored: list[str] = []
        for name, value in KERNEL_GUARD_SYSCTLS.items():
            path = _sysctl_path(name)
            try:
                previous = path.read_text(encoding="utf-8").strip()
                if previous != value:
                    saved.setdefault(name, previous)
                    path.write_text(value, encoding="utf-8")
                    restored.append(name)
            except OSError as exc:
                # Put back what we already changed; a partial arm is worse than none.
                for done_name in restored:
                    try:
                        _sysctl_path(done_name).write_text(saved.get(done_name, ""), encoding="utf-8")
                    except OSError:
                        pass
                return 1, f"could not arm {name}: {exc}\n"
        notes: list[str] = []
        for name, value in KERNEL_GUARD_OPTIONAL_SYSCTLS.items():
            path = _sysctl_path(name)
            try:
                previous = path.read_text(encoding="utf-8").strip()
                if previous != value:
                    saved.setdefault(name, previous)
                    path.write_text(value, encoding="utf-8")
                    notes.append(f"{name} -> {value}")
                else:
                    notes.append(f"{name} already {value}")
            except OSError as exc:
                # Nothing changed, so nothing of it goes in `saved`: `off` must not
                # write back a value this run never read.
                notes.append(f"{name} left at its current value ({exc})")
        try:
            KERNEL_GUARD_STATE.parent.mkdir(parents=True, exist_ok=True)
            KERNEL_GUARD_STATE.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            return 1, f"armed but could not save the previous values: {exc}\n"
        hard = current().get("kernel.hardlockup_panic", "?")
        nmi = current().get("kernel.nmi_watchdog", "?")
        detail = (
            "hard lockup detection: panic switch %s, NMI watchdog %s" % (hard, nmi)
            + ("" if nmi == "1" else " - a CPU stuck with interrupts off will not panic on this machine")
        )
        head = ("kernel guard re-armed (%s had fallen back to their default)"
                % ", ".join(restored)) if (re_armed and restored) else (
            "kernel guard already armed, values confirmed" if re_armed
            else "kernel guard armed (an Oops now reboots into the resume path)")
        return 0, (head + "; " + detail + "; " + "; ".join(notes) + "\n")

    # action == "off"
    if not KERNEL_GUARD_STATE.is_file():
        return 0, "kernel guard not armed\n"
    try:
        saved = json.loads(KERNEL_GUARD_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return 1, f"state file unreadable, sysctls left as they are: {exc}\n"
    problems: list[str] = []
    for name, value in saved.items():
        if value == "unreadable":
            continue
        try:
            _sysctl_path(name).write_text(value, encoding="utf-8")
        except OSError as exc:
            problems.append(f"{name}: {exc}")
    if not problems:
        try:
            KERNEL_GUARD_STATE.unlink()
        except OSError:
            pass
        return 0, "kernel guard disarmed\n"
    return 1, "kernel guard partially restored: " + "; ".join(problems) + "\n"


#: Where the boot-time recovery script looks for the "leave my setup alone" flag.
#: Must match :data:`harness.reboot.recovery.KEEP_SETUP_FLAG`; the check in
#: :func:`cmd_keep_setup` compares the two instead of trusting this copy, because
#: the recovery script is generated as POSIX shell and cannot import either one.
KEEP_SETUP_FLAG = "/var/lib/gui-testing/keep-setup"


def cmd_keep_setup(action: str) -> tuple[int, str]:
    """Ask the boot-time recovery unit to leave this machine's setup alone.

    The recovery unit restores the display manager, revokes the sudoers rule and
    deletes resume units whenever it finds no live run at boot.  That is right when
    a run died, and wrong when a *person* is driving the reboot - which is what
    happens while debugging a machine, and what happened on 2026-12-11: a manual
    reboot of the COSMIC box during a graphics transition tore down the arming, and
    the run ended on "no sudo access" even though its bundle and ledger were fine.

    Set as a file rather than a unit so it survives a reboot and cannot be confused
    with something a run owns.  It is deliberately unlimited and deliberately not
    set by a run: a run needs the recovery back as its backstop, so starting a run
    clears it and only ``--setup-only`` (a box left armed between runs) and explicit
    debugging turn it on.
    """
    if action not in ("on", "off", "status"):
        return 2, "keep-setup expects on|off|status\n"

    flag = Path(KEEP_SETUP_FLAG)
    try:  # the real definition, if the package is importable from here
        from .recovery import KEEP_SETUP_FLAG as authoritative

        if str(authoritative) != str(flag):
            return 1, (
                "keep-setup disagrees with harness.reboot.recovery: this module has "
                f"{KEEP_SETUP_FLAG!r}, recovery has {str(authoritative)!r}; the "
                "generated recovery script reads only one path, so refusing rather "
                "than setting a flag nothing reads\n"
            )
        flag = Path(authoritative)
    except ImportError:
        pass

    if action == "on":
        try:
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text(
                f"set by the test harness at {time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
                "the boot-time recovery leaves the sudoers rule, display-manager\n"
                "configuration and resume units alone while this file exists\n",
                encoding="utf-8",
            )
        except OSError as exc:
            return 1, f"could not set keep-setup: {exc}\n"
        return 0, f"keep-setup: ON ({flag})\n"
    if action == "off":
        try:
            flag.unlink()
        except FileNotFoundError:
            return 0, "keep-setup: already off\n"
        except OSError as exc:
            return 1, f"could not clear keep-setup: {exc}\n"
        return 0, f"keep-setup: OFF, {flag} removed\n"
    return 0, f"keep-setup: {'ON' if flag.exists() else 'OFF'} ({flag})\n"


def _journal_note(message: str) -> None:
    """Put *message* in the journal as root, best effort.

    The reboot verbs cannot report anything to their caller when they succeed -
    the kernel kills the process on the way down - so the only account of what
    they actually did is the journal of the boot that asked for it.  That is what
    a later reader needs: on 2026-12-11 the gap in the middle of a run was
    reconstructible only as "sudo ran the helper", with no way to tell from the
    records whether the kernel had begun restarting at all.
    """
    try:
        subprocess.run(
            ["logger", "-t", "gui-testing-reboot", message],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def arm_reboot_stall_detectors() -> list[str]:
    """Make a stall in the kernel's device shutdown loud and fatal.

    Returns what changed, for :func:`_journal_note`.  Everything here is best
    effort: a box that refuses ``kernel.hung_task_panic`` still gets the rest, and
    nothing is required because the machine is about to restart regardless.
    """
    notes: list[str] = []
    timeout_path = _sysctl_path("kernel.hung_task_timeout_secs")
    try:
        if timeout_path.read_text(encoding="utf-8").strip() in ("0", ""):
            timeout_path.write_text(REBOOT_STALL_TASK_TIMEOUT, encoding="utf-8")
            notes.append(f"kernel.hung_task_timeout_secs -> {REBOOT_STALL_TASK_TIMEOUT}")
    except OSError as exc:
        notes.append(f"kernel.hung_task_timeout_secs unchanged ({exc})")
    # `kernel.panic=0` is the distro default and means "hang at the panic screen".
    # Only that value is touched: an operator who set a nonzero timeout, or -1 to
    # keep the box up for a debugger, gets their choice honoured.
    panic_path = _sysctl_path("kernel.panic")
    try:
        if panic_path.read_text(encoding="utf-8").strip() == "0":
            panic_path.write_text(REBOOT_STALL_PANIC_REBOOT, encoding="utf-8")
            notes.append(f"kernel.panic -> {REBOOT_STALL_PANIC_REBOOT}")
    except OSError as exc:
        notes.append(f"kernel.panic unchanged ({exc})")
    for name, value in REBOOT_STALL_SYSCTLS.items():
        path = _sysctl_path(name)
        try:
            path.write_text(value, encoding="utf-8")
            notes.append(f"{name} -> {value}")
        except OSError as exc:
            notes.append(f"{name} unchanged ({exc})")
    return notes


def cmd_reboot() -> tuple[int, str]:
    """Force a reboot through the kernel reboot(2) syscall.

    This skips systemd entirely: no service-stop timeouts, no display server
    releasing the GPU, no initrd shutdown phase - the kernel goes straight to its
    device shutdown, which is exactly where the COSMIC machine stalled four times.
    It stays available because some setups need it and because it is the fastest
    way for a wedged box to come back, but it is no longer what a run asks for
    first (see :mod:`harness.reboot.system`), and it now arms the blocked-task
    detector so that a stall ends as a panic instead of an unbounded outage.
    """
    notes = arm_reboot_stall_detectors()
    _journal_note(
        "requesting reboot(2) directly (no systemd shutdown sequence); "
        + "; ".join(notes)
    )
    os.sync()
    sys.stdout.flush()
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        rc = libc.reboot(ctypes.c_uint(0x01234567))  # RB_AUTOBOOT
    except OSError as exc:
        return 1, f"reboot syscall unavailable: {exc}\n"
    if rc != 0:
        errno = ctypes.get_errno()
        return 1, f"reboot syscall failed: errno={errno} ({os.strerror(errno)})\n"
    # Success means the kernel is already tearing down; this process dies here.
    return 0, ""


def cmd_reboot_graceful() -> tuple[int, str]:
    """Ask systemd for an orderly reboot (services get to save state).

    The preferred way to reboot a machine whose tests just changed which GPU is
    driving the display: systemd stops the display manager and the power daemon
    first, so the kernel's device shutdown is not run underneath a compositor
    still holding the card.  The same stall detectors are armed here because the
    last step of an orderly shutdown is the same reboot(2) - and unlike the raw
    verb, an orderly shutdown *does* leave records behind, so a stall shows up as
    the last service named in a "Stopping" line instead of as silence.
    """
    notes = arm_reboot_stall_detectors()
    _journal_note("requesting an orderly reboot from systemd; " + "; ".join(notes))
    try:
        result = subprocess.run(
            ["systemctl", "reboot"], capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"systemctl reboot failed: {exc}\n"
    return (0, "") if result.returncode == 0 else (1, (result.stderr or "").strip() + "\n")


#: Fixed, argument-free journal reads, so the resume wrapper can put the boot that
#: just ended into the run bundle as evidence.  Only these command lines are
#: reachable: the value selects an entry, it is never appended to a command.
BOOT_LOG_COMMANDS = {
    "list": ["journalctl", "--list-boots", "--no-pager", "-n", "12"],
    "previous": [
        "journalctl", "-b", "-1", "--no-pager", "-o", "short-precise", "-n", "120",
    ],
    "previous-kernel": [
        "journalctl", "-b", "-1", "--no-pager", "-k", "-o", "short-precise", "-n", "60",
    ],
    "pstore": ["sh", "-c", "ls -la /sys/fs/pstore /var/lib/systemd/pstore 2>&1"],
}


def cmd_boot_log(which: str) -> tuple[int, str]:
    """Read back the previous boot's records (this box's journal needs root).

    Used by the resume wrapper: when a run comes back after the machine was
    silent, the useful question is what the machine said before it went quiet.
    Answering it by hand cost most of an hour on 2026-12-14; recorded in the
    bundle next to ``resume/outage.txt`` it answers itself.
    """
    command = BOOT_LOG_COMMANDS.get(which)
    if command is None:
        return 2, f"boot-log expects one of: {', '.join(sorted(BOOT_LOG_COMMANDS))}\n"
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=60, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{which}: {exc}\n"
    body = result.stdout or result.stderr or ""
    header = f"$ {' '.join(command)}\n"
    return (0, header + body) if result.returncode == 0 else (1, header + body)


def cmd_network(action: str, payload_text: str = "") -> tuple[int, str]:
    """Rejoin a Wi-Fi network as root, from one fixed ``nmcli`` command line.

    Why this verb exists, and why it has to be root - all measured on 10.17.91.235 on 2026-12-29:

    * NetworkManager answers *this* caller's writes at admin level: ``nmcli general permissions`` reported
      ``settings.modify.system auth`` and ``enable-disable-wifi no`` both in a plain ssh session and in the same
      session with the desktop's bus in its environment, and ``pkaction`` gives
      ``settings.modify.system`` ``auth_admin_keep`` at every implicit level.  The desktop is never prompted
      because it is the active local seat; the harness is an ssh session and is.
    * A rejoin cannot read the key back off the box: **forgetting a network deletes the profile that held it**
      (while the lab's own profile existed it read ``802-11-wireless-security.psk-flags: 0 (none)``, meaning the
      secret lived in that file and nowhere else).  So the suite has to be handed the key, and handing it over
      means not writing it into a command line anybody can read afterwards.

    Two actions, and the order between them is the safety rule:

    * ``check`` proves the grant works and prints what ``rejoin`` would run.  It changes nothing, so a suite can
      ask **before** it disconnects anything: a destructive network test with no proven way back is a box left
      unreachable, not a failed test.
    * ``rejoin`` reads ``{"ssid": ..., "psk": ..., "device": ...}`` on stdin and runs
      ``nmcli --ask device wifi connect <ssid> [ifname <device>]`` with the key on that process's stdin.

    ``--ask`` is what keeps the key out of argv, out of ``ps`` and out of every witness this project records
    verbatim.  The values are re-checked here rather than trusted from the caller, and the key is never echoed.
    """
    if action == "check":
        nmcli = shutil.which("nmcli")
        if not nmcli:
            return 1, "network check: this box has no nmcli, so no rejoin is possible\n"
        return 0, (f"network check: uid={os.getuid()} nmcli={nmcli}\n"
                   "would run: nmcli --ask device wifi connect <ssid> [ifname <device>], key on stdin\n")
    if action == "inspect":
        return cmd_network_inspect(payload_text)
    if action == "compare-key":
        return cmd_network_compare_key(payload_text)
    if action == "delete":
        return cmd_network_delete(payload_text)
    if action != "rejoin":
        return 2, "network expects check|rejoin|inspect|compare-key|delete\n"
    try:
        payload = json.loads(payload_text or "{}")
    except ValueError:
        return 2, "network rejoin: stdin is not JSON, nothing was run\n"
    if not isinstance(payload, dict):
        return 2, "network rejoin: stdin is not an object, nothing was run\n"
    ssid = str(payload.get("ssid") or "")
    psk = str(payload.get("psk") or "")
    device = str(payload.get("device") or "")
    problems = []
    if not SSID_RE.match(ssid):
        problems.append("ssid must be 1-32 printable characters")
    if not PSK_RE.match(psk):
        problems.append("psk must be 8-63 printable characters with no newline")
    if device and not DEVICE_RE.match(device):
        problems.append("device must be an interface name like wlp192s0")
    if problems:
        return 2, "network rejoin refused: " + "; ".join(problems) + "\n"
    command = ["nmcli", "--ask", "device", "wifi", "connect", ssid]
    if device:
        command += ["ifname", device]
    try:
        result = subprocess.run(command, input=psk + "\n", capture_output=True, text=True,
                                timeout=90.0, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, f"network rejoin: {error}\n"
    body = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
    header = f"$ {' '.join(command)}   (the key went on stdin)\n"
    return (0, header + body + "\n") if result.returncode == 0 else (1, header + body + "\n")


def cmd_network_delete(payload_text: str = "") -> tuple[int, str]:
    """Delete one saved connection profile as root, and refuse to delete the one in use.

    Why root: a GUI `Connect` aimed at a card that reorders can join a neighbour, and that join writes a profile for
    a network nobody named - the box reconnects to it on its own after a reboot, so the run that made it has to
    remove it.  Measured on 10.17.90.120 on 2026-12-30: as the test user that deletion answers
    `Error: Connection deletion failed: Insufficient privileges` - the same polkit wall as `radio wifi off`, and the
    same reason the rejoin rungs run here.

    Two refusals run before any ``nmcli`` write:

    * the name must be a profile id this helper accepts (``PROFILE_ID_RE``) - it arrives from another program's
      output, and argv is built from it directly;
    * a profile that is the **active connection** is not deleted: ``nmcli connection delete`` also deactivates what
      it removes, and on these lab boxes that connection is the only route the asking run is reaching the box over.
      The caller puts the box home first (``ensure_expected_network``); this refusal is the guarantee, not a nudge.
    """
    try:
        payload = json.loads(payload_text or "{}")
    except ValueError:
        return 2, "network delete: stdin is not JSON, nothing was run\n"
    if not isinstance(payload, dict):
        return 2, "network delete: stdin is not an object, nothing was run\n"
    name = str(payload.get("name") or "")
    if not PROFILE_ID_RE.match(name):
        return 2, "network delete refused: name is not a profile id this helper accepts\n"
    nmcli = shutil.which("nmcli")
    if not nmcli:
        return 1, "network delete: this box has no nmcli\n"
    try:
        active = subprocess.run([nmcli, "-t", "-f", "NAME", "connection", "show", "--active"],
                                capture_output=True, text=True, timeout=30.0, check=False)
        listed = subprocess.run([nmcli, "-t", "-f", "NAME", "connection", "show"],
                                capture_output=True, text=True, timeout=30.0, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, f"network delete: {error}\n"
    held = [line.split(":", 1)[0].strip() for line in (active.stdout or "").splitlines()
            if line.split(":", 1)[0].strip()]
    if name in held:
        return 2, ("network delete refused: this profile holds the active connection, and deleting it also "
                   "disconnects it; bring the box back onto the network it belongs on first\n")
    saved = [line.split(":", 1)[0].strip() for line in (listed.stdout or "").splitlines()
             if line.split(":", 1)[0].strip()]
    if name not in saved:
        return 1, "network delete: no saved profile of that name - nothing to delete\n"
    try:
        result = subprocess.run([nmcli, "connection", "delete", name],
                                capture_output=True, text=True, timeout=30.0, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 1, f"network delete: {error}\n"
    body = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
    return (0, f"$ nmcli connection delete {name}\n{body}\n" if result.returncode == 0
            else (1, f"$ nmcli connection delete {name}\n{body}\n"))


#: The settings this helper is willing to carry into a backup, and the order it writes them in.  Everything else
#: NetworkManager reports is either runtime state (`connection.timestamp`, `802-11-wireless.seen-bssids`) or a
#: default the daemon fills in again on its own, so copying it would only add ways to be subtly wrong.
BACKUP_SETTINGS = (
    "connection.id", "connection.uuid", "connection.type", "connection.interface-name", "connection.autoconnect",
    "802-11-wireless.ssid", "802-11-wireless.mode",
    "802-11-wireless-security.key-mgmt", "802-11-wireless-security.auth-alg", "802-11-wireless-security.psk",
    "ipv4.method", "ipv6.method",
)

#: Fields whose value is a secret: their value is never written to an answer, only a length and a digest.  The
#: digest is what lets the harness notice that the password in its settings is not the one this box already uses.
SECRET_SETTINGS = ("802-11-wireless-security.psk", "802-11-wireless-security.leap-password",
                   "802-1x.password", "802-1x.private-key-password")

#: What NetworkManager prints instead of a secret this caller may not read.  `<hidden>` is eight characters, and
#: measuring that string as a passphrase on 2026-12-30 produced a false "the box keeps a different key" note.
HIDDEN_VALUES = ("<hidden>", "--", "")


def _profile_fields(name: str) -> tuple[dict[str, str], str]:
    """Ask NetworkManager, as root, for this profile's settings - and report a placeholder as unreadable.

    `nmcli -t` answers `field:value`, and the field name is not part of the value: both of the false measurements
    about this lab's network keys came from getting that split wrong (once counting the 28-character field name into
    the length, once measuring `<hidden>` as if it were a passphrase).  So the split happens here, once, and a
    placeholder is reported as "cannot read" rather than as a value.

    The values stay in this process: nothing that calls this prints them, and a secret is described by its length and
    digest instead.
    """
    if not PROFILE_ID_RE.match(name):
        return {}, f"{name!r} is not a profile id this helper will accept"
    nmcli = shutil.which("nmcli")
    if not nmcli:
        return {}, "this box has no nmcli"
    wanted = ",".join(BACKUP_SETTINGS)
    try:
        result = subprocess.run([nmcli, "--show-secrets", "-t", "-f", wanted, "connection", "show", name],
                                capture_output=True, text=True, timeout=30.0, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return {}, f"nmcli connection show raised {type(error).__name__}: {error}"
    if result.returncode != 0:
        said = " ".join(((result.stderr or "") + " " + (result.stdout or "")).split())[:180]
        return {}, f"nmcli connection show {name} rc={result.returncode}: {said or 'it said nothing'}"
    fields: dict[str, str] = {}
    for line in (result.stdout or "").splitlines():
        field, found, value = line.partition(":")
        if found:
            fields[field.strip()] = value.strip()
    if not fields:
        return {}, f"nmcli printed no settings for {name!r}"
    return fields, ""


def _keyfile_text(name: str) -> tuple[str, str]:
    """This profile's settings as keyfile text, which `nmcli connection load` reads back.

    Why not copy the profile's file: on both lab boxes the profile **is not a file in
    /etc/NetworkManager/system-connections** at all - that directory is empty and the profile lives in
    `/etc/netplan/90-NM-<uuid>.yaml`, because Ubuntu's NetworkManager stores its settings in netplan.  Measured on
    10.17.90.120 on 2026-12-30, where the file scan came back empty on a box with a healthy connection, and
    `nmcli connection show --format KEYFILE` on that box's nmcli 1.46 answers "no such connection profile".  Asking
    NetworkManager for its own settings and writing them in keyfile form works whichever backend the box uses, and
    the text it writes is the documented nm-settings-keyfile(5) shape that `nmcli connection load` accepts.
    """
    fields, why = _profile_fields(name)
    if not fields:
        return "", why
    if not fields.get("connection.id"):
        return "", f"nmcli gave settings for {name!r} with no connection.id, so no keyfile was written"
    sections: dict[str, list[str]] = {}
    for setting in BACKUP_SETTINGS:
        value = fields.get(setting, "")
        if value in HIDDEN_VALUES:
            continue
        if value in ("yes", "no"):
            #: `nmcli -t` prints booleans as yes/no; a keyfile wants true/false, and NM reads only the second.
            value = "true" if value == "yes" else "false"
        section, key = ("connection", setting.split(".", 1)[1]) if setting.startswith("connection.") \
            else setting.split(".", 1)
        sections.setdefault(section, []).append(f"{key}={value}")
    body = "".join(f"[{section}]\n" + "\n".join(lines) + "\n\n" for section, lines in sections.items())
    if "psk=" not in body:
        return "", (f"wrote no keyfile for {name!r}: NetworkManager gave no readable psk, so the copy would hold "
                    "nothing worth loading back")
    return body, ""


def _secret_digest(value: str) -> str:
    """How a secret is described: enough to compare, not enough to use."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def cmd_network_compare_key(payload_text: str = "") -> tuple[int, str]:
    """Is the password this caller holds the one this box's own saved profile already uses?

    Asked here rather than out there, for two reasons measured on 2026-12-30.  A system profile's secret is readable
    only to root - as the test user, nmcli answers the literal `<hidden>`, and a script that measured that string as a
    passphrase reported a false "8-character key" on a box whose stored password is the same 10-character one the hub
    holds.  And a digest of a short password is not a safe thing to ship either: this lab's passphrase is ten
    characters long, which is short enough that any digest of it can be searched back.  So the values never leave this
    process in either direction: the caller's password
    arrives on stdin, the box's is read here, and the answer is a sentence about lengths.

    A refusal to answer is reported as unknown, which is not the same as a mismatch.
    """
    try:
        payload = json.loads(payload_text or "{}")
    except ValueError:
        return 2, "network compare-key: stdin is not JSON, nothing was compared\n"
    if not isinstance(payload, dict):
        return 2, "network compare-key: stdin is not an object, nothing was compared\n"
    name = str(payload.get("profile") or "")
    held = str(payload.get("psk") or "")
    fields, why = _profile_fields(name)
    if not fields:
        return 1, f"network compare-key unknown: {why}\n"
    stored = fields.get("802-11-wireless-security.psk", "")
    if stored in HIDDEN_VALUES:
        return 1, (f"network compare-key unknown: {name!r} answers {stored!r} where a password should be "
                   f"(psk-flags {fields.get('802-11-wireless-security.psk-flags', '?')}), so whether the caller's "
                   "password matches is unknown, not mismatched\n")
    if not held:
        return 1, "network compare-key unknown: the caller offered no password to compare\n"
    if held == stored:
        return 0, (f"network compare-key: the caller's password and the one {name!r} already uses are the same "
                   f"characters (both {len(stored)} long)\n")
    return 3, (f"network compare-key: they differ - {name!r} holds a {len(stored)}-character password and the caller "
               f"offered a {len(held)}-character one.  That says the saved profile may be stale or for a different "
               "access point: only a connect attempt shows whether the caller's password works\n")


def cmd_network_inspect(payload_text: str = "") -> tuple[int, str]:
    """What this box's own saved profile says about the network in the settings - secrets described, never shown.

    This is the question the lab got wrong twice on 2026-12-30 by reading `nmcli` output by hand, and it is the
    question worth asking **before** a profile is deleted: is the password in the hub's settings the one this access
    point already uses here?  The helper answers with lengths and digests only, so a comparison can be made without
    the secret travelling to a hub, a bundle, or a log.
    """
    try:
        payload = json.loads(payload_text or "{}")
    except ValueError:
        return 2, "network inspect: stdin is not JSON, nothing was read\n"
    name = str((payload or {}).get("profile") or "") if isinstance(payload, dict) else ""
    fields, why = _profile_fields(name)
    if not fields:
        return 1, f"network inspect: {why}\n"
    lines = [f"network inspect: profile={name} (secrets shown as length and digest only)"]
    for setting in BACKUP_SETTINGS:
        value = fields.get(setting, "")
        if setting in SECRET_SETTINGS:
            if value in HIDDEN_VALUES:
                lines.append(f"  {setting}: not readable by this caller")
            else:
                lines.append(f"  {setting}: length={len(value)} sha256={_secret_digest(value)}")
        elif value not in HIDDEN_VALUES:
            lines.append(f"  {setting}={value}")
    return 0, "\n".join(lines) + "\n"


def _profile_source(name: str) -> tuple[Path | None, str]:
    """The on-disk file holding the profile called `name`, or why there is none.

    A profile's file is named after its **uuid**, not its id (`/etc/NetworkManager/system-connections/
    90-NM-bb40a6c3-….connection`), so the id has to be read out of the files rather than used as a filename.  That is
    also what keeps this safe: the caller names a profile, never a path.
    """
    if not PROFILE_ID_RE.match(name):
        return None, (f"{name!r} is not a profile id this helper will accept (letters, digits, '.', '_', '-', "
                      "1-80 characters, no path separators)")
    if not NM_SYSTEM_CONNECTIONS.is_dir():
        return None, f"{NM_SYSTEM_CONNECTIONS} does not exist on this box"
    for candidate in sorted(NM_SYSTEM_CONNECTIONS.iterdir()):
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        ident = next((line.split("=", 1)[1].strip() for line in text.splitlines()
                      if line.strip().startswith("id=")), "")
        if ident == name:
            return candidate, ""
    return None, (f"no profile named {name!r} in {NM_SYSTEM_CONNECTIONS} (files there: "
                  f"{', '.join(entry.name for entry in sorted(NM_SYSTEM_CONNECTIONS.iterdir())) or 'none'})")


def cmd_network_profile(action: str, payload_text: str = "") -> tuple[int, str]:
    """Back a connection profile up, and load it back - the rung that survives a lost passphrase.

    Why this exists at all, measured 2026-12-29 on 10.17.91.235: **forgetting a network deletes the profile that holds
    its passphrase**, and on a box whose only route is that network a failed join leaves the machine unreachable to the
    hub *and* to this helper - every existing way back needs ssh.  A rejoin also needs the suite to have been handed
    the right key, which is a second thing that can be wrong.  A saved copy answers both: it carries the network's own
    passphrase, and the restore puts the profile back and brings it up with a key the harness never had to hold.

    Both halves were measured on 10.17.90.120 on 2026-12-30, and one assumption did not survive: that box keeps no
    keyfile on disk (profiles live in ``/etc/netplan/90-NM-<uuid>.yaml``), so ``backup`` asks NetworkManager for the
    profile's settings and writes them itself; and ``nmcli connection load`` on that text is refused with
    ``settings: load: no settings plugin could load "…"`` - while nmcli itself answers rc=0 - so ``restore`` rebuilds the
    profile with ``connection add`` and activates it with ``connection up … passwd-file``.

    Actions, all named by profile id, never by path:

    * ``backup <id>`` copies the profile file to ``PROFILE_BACKUP_DIR`` at 0600.  It says where and how big; it never
      prints the contents, because they are the passphrase.
    * ``restore <id>`` runs ``nmcli connection load <saved>`` and then ``nmcli connection up <id>``, reconnecting
      without needing the key from the caller.
    * ``show`` lists what is saved, with sizes and times, and no contents.

    Not yet measured end to end: the restore has never been run on a box that needed it, and this helper must not
    claim a rescue it has not performed.  The verbs report their own ``nmcli`` return codes and stop there.
    """
    if action == "show":
        if not PROFILE_BACKUP_DIR.is_dir():
            return 0, f"no backups: {PROFILE_BACKUP_DIR} does not exist\n"
        saved = sorted(PROFILE_BACKUP_DIR.iterdir())
        if not saved:
            return 0, f"no backups in {PROFILE_BACKUP_DIR}\n"
        rows = []
        for entry in saved:
            try:
                stat = entry.stat()
            except OSError as error:
                rows.append(f"{entry.name}: cannot stat ({error})")
                continue
            rows.append(f"{entry.name} {stat.st_size} bytes mode={stat.st_mode & 0o777:04o} "
                        f"mtime={time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(stat.st_mtime))}")
        return 0, "\n".join(rows) + "\n"
    if action not in ("backup", "restore"):
        return 2, "network profile expects backup <id> | restore <id> | show\n"
    try:
        payload = json.loads(payload_text or "{}")
    except ValueError:
        return 2, "network profile: stdin is not JSON, nothing was run\n"
    name = str(payload.get("profile") or "") if isinstance(payload, dict) else ""
    source, why = _profile_source(name)
    if action == "backup":
        body, why_export = ("", "")
        if source is not None:
            try:
                body = source.read_text(encoding="utf-8", errors="replace")
            except OSError as error:
                source, body, why_export = None, "", f"cannot read {source}: {error}"
        if source is None:
            #: Not a missing profile: a profile this box does not keep as a file.  Ubuntu stores NetworkManager's
            #: settings in netplan, so the directory scan above can come back empty on a box with a healthy
            #: connection - measured on 10.17.90.120 on 2026-12-30.  Ask the service instead.
            body, why_export = _keyfile_text(name)
            if not body:
                return 1, f"network backup refused: {why}; and asking NetworkManager for it: {why_export}\n"
            from_where = f"nmcli settings for {name}"
        else:
            from_where = str(source)
        try:
            PROFILE_BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(PROFILE_BACKUP_DIR, 0o700)
            saved = PROFILE_BACKUP_DIR / f"{name}.keyfile"
            os.umask(0o177)
            saved.write_text(body, encoding="utf-8")
            os.chmod(saved, 0o600)
        except OSError as error:
            return 1, f"network backup failed: {error}\n"
        written = saved.stat().st_size if saved.is_file() else -1
        return 0, (f"network backup: from {from_where} -> {saved} ({written} bytes, mode 0600)\n"
                   "(contents not shown: a keyfile holds the passphrase in the clear)\n")
    saved = PROFILE_BACKUP_DIR / f"{name}.keyfile"
    if not saved.is_file():
        return 1, (f"network restore refused: no backup of {name!r} at {saved}; back it up **before** the profile is "
                   "deleted, which is the only moment it exists\n")
    steps = []

    def nmcli(*args: str, stdin_text: str | None = None) -> subprocess.CompletedProcess:
        command = ["nmcli", *args]
        try:
            result = subprocess.run(command, input=stdin_text, capture_output=True, text=True, timeout=90.0,
                                    check=False)
        except (OSError, subprocess.SubprocessError) as error:
            return subprocess.CompletedProcess(command, 1, stdout="", stderr=f"{type(error).__name__}: {error}")
        said = ((result.stdout or "") + " " + (result.stderr or "")).strip()
        steps.append(f"$ {' '.join(command)} -> rc={result.returncode} {said[:200]}")
        return result

    def profile_listed() -> bool:
        rc_out = nmcli("-t", "-f", "NAME", "connection", "show")
        return any(line.strip() == name for line in (rc_out.stdout or "").splitlines())

    if profile_listed():
        #: Nothing was lost: the profile is still there, so this is a reconnect and its own secret is on the box.
        result = nmcli("connection", "up", name)
        return (0 if result.returncode == 0 else 1), "\n".join(steps) + "\n"

    #: The profile is gone, which is the state a forget leaves behind.  First try loading the copy: on a box whose
    #: NetworkManager uses the keyfile plugin that puts the profile back exactly as it was.  Measured on
    #: 10.17.90.120 on 2026-12-30 that this **fails** on Ubuntu, which stores profiles through netplan and logs
    #: `settings: load: no settings plugin could load "…"`.  Recorded, not treated as fatal.
    nmcli("connection", "load", str(saved))
    if profile_listed():
        result = nmcli("connection", "up", name)
        return (0 if result.returncode == 0 else 1), "\n".join(steps) + "\n"

    #: So rebuild it from the copy's own settings - the way a person would, with NetworkManager deciding where the
    #: profile lives on its own backend.  Measured end to end on that box with a throwaway profile: the interface
    #: activated, the passphrase landed in the rebuilt profile, and a second `connection up` needed no file.
    #:
    #: The passphrase is deliberately not in argv: `nmcli --ask connection modify <id> 802-11-wireless-security.psk`
    #: does not read a value from stdin on this nmcli (measured: `Error: value for … is missing`), so the value goes
    #: into a 0600 file and NetworkManager reads it with `passwd-file`, which its own error message names.
    settings = {}
    for line in saved.read_text(encoding="utf-8", errors="replace").splitlines():
        key, sep, value = line.partition("=")
        if sep:
            settings[key.strip()] = value.strip()
    ssid = settings.get("ssid", "")
    psk = settings.get("psk", "")
    device = settings.get("interface-name", "")
    key_mgmt = settings.get("key-mgmt", "wpa-psk")
    if not ssid or not psk:
        return 1, ("\n".join(steps) + f"\nnetwork restore failed: the copy of {name!r} holds no ssid or no "
                                      "password, so there is nothing to rebuild\n")
    command = ["connection", "add", "type", "wifi", "con-name", name, "ssid", ssid,
               "802-11-wireless-security.key-mgmt", key_mgmt, "802-11-wireless-security.psk", ""]
    if device and DEVICE_RE.match(device):
        command[4:4] = ["ifname", device]
    result = nmcli(*command)
    if result.returncode != 0:
        return 1, "\n".join(steps) + "\nnetwork restore failed: NetworkManager would not create the profile\n"
    holder = PROFILE_BACKUP_DIR / f".{name}.passwd"
    try:
        os.chmod(PROFILE_BACKUP_DIR, 0o700)
        os.umask(0o177)
        holder.write_text(f"802-11-wireless-security.psk={psk}\n", encoding="utf-8")
        os.chmod(holder, 0o600)
        result = nmcli("connection", "up", name, "passwd-file", str(holder))
    except OSError as error:
        return 1, f"\n".join(steps) + f"\nnetwork restore failed writing the secret file: {error}\n"
    finally:
        holder.unlink(missing_ok=True)
    return (0 if result.returncode == 0 else 1), ("\n".join(steps)
                                                 + "\nnetwork restore: the profile was rebuilt from the copy and "
                                                   "activated with its own passphrase (`connection load` is refused "
                                                   "on this box's NetworkManager)\n")


def dispatch(action: str, args: Sequence[str], *, stdin_text: str | None = None) -> tuple[int, str]:
    """Perform one privileged primitive.  Returns ``(returncode, stdout)``."""
    if action == "read":
        return cmd_read(args[0])
    if action == "write":
        # Payload always travels on stdin, never in argv: nothing sensitive or
        # arbitrarily large ends up in the process list.
        return cmd_write(args[0], stdin_text if stdin_text is not None else read_payload())
    if action == "remove":
        return cmd_remove(args[0])
    if action == "cleanup-unit":
        return cmd_cleanup_unit(args[0])
    if action == "sysrq":
        return cmd_sysrq(args[0])
    if action == "dm":
        return cmd_dm(args[0]) if args else (2, "dm expects stop|start|restart\n")
    if action == "kernel-guard":
        return cmd_kernel_guard(args[0] if args else "status")
    if action == "linger":
        if not args:
            return 2, "linger expects on|off|status [user]\n"
        return cmd_linger(args[0], args[1] if len(args) > 1 else None)
    if action == "keep-setup":
        return cmd_keep_setup(args[0] if args else "status")
    if action == "boot-log":
        return cmd_boot_log(args[0] if args else "previous")
    if action == "network":
        # `or ""` and not the inherited stdin: `check` reads nothing, and a sudo subprocess whose stdin is the
        # caller's terminal would sit there waiting for a keypress on the branch that touches nothing.
        verb = args[0] if args else "check"
        if verb in ("backup", "restore", "show"):
            # `network show` needs no payload; `backup`/`restore` take {"profile": ...} on stdin, for the same reason
            # the rejoin key does: nothing sensitive or caller-shaped belongs in argv.
            return cmd_network_profile(verb, stdin_text or "")
        return cmd_network(verb, stdin_text or "")
    if action == "reboot":
        return cmd_reboot()
    if action == "reboot-graceful":
        return cmd_reboot_graceful()
    return 2, f"unknown helper action: {action!r}\n"


# ---------------------------------------------------------------------------
# Client side (runs as the test user)
# ---------------------------------------------------------------------------


def helper_available() -> bool:
    return HELPER_PATH.is_file() and os.access(HELPER_PATH, os.X_OK)


def _invoke(args: Sequence[str], *, stdin_text: str | None = None, timeout: float, password: bool) -> str | None:
    """Run the wrapper through sudo (or directly when we are already root).

    Returns the helper's stdout on success, ``None`` on any failure.
    """
    if os.geteuid() == 0:
        rc, output = dispatch(args[0], args[1:], stdin_text=stdin_text)
        return output if rc == 0 else None
    cmd = (["sudo"] if password else ["sudo", "-n"]) + [str(HELPER_PATH)] + list(args)
    try:
        completed = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode == 0:
        return completed.stdout
    return None


def _invoke_status(args: Sequence[str], *, stdin_text: str | None = None,
                   timeout: float = 30.0) -> tuple[int, str]:
    """Run the wrapper and **keep the answer**, including the answer that explains a refusal.

    The ``priv_*`` helpers above return ``None`` on failure, because their callers only need to know whether the
    write happened.  A network caller needs the reason: "sudo has no grant here" (the run is not armed), "this
    box's helper does not know the verb" (an old snapshot, i.e. code that has not been deployed) and "nmcli
    refused" are three different sentences on a checklist, and reporting the third for the first two would blame
    NetworkManager for the harness's own state - the mistake this project keeps having to correct.
    """
    if os.geteuid() == 0:
        return dispatch(args[0], args[1:], stdin_text=stdin_text)
    command = ["sudo", "-n", str(HELPER_PATH)] + list(args)
    try:
        completed = subprocess.run(command, input=stdin_text, capture_output=True, text=True,
                                   timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return 125, f"{type(error).__name__}: {error}"
    return completed.returncode, ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()


def priv_network_check(*, timeout: float = 20.0) -> tuple[int, str]:
    """Ask the helper whether a rejoin is available, and change nothing.

    This is the question a network test must be able to answer **before** it disconnects the box: a destructive
    network test with no proven way back is a box nobody can reach, not a failed test.
    """
    return _invoke_status(["network", "check"], stdin_text="", timeout=timeout)


def priv_network_rejoin(ssid: str, psk: str, *, device: str = "",
                        timeout: float = 95.0) -> tuple[int, str]:
    """Rejoin a network through the helper, with the key on stdin and never in an argument."""
    payload = json.dumps({"ssid": ssid, "psk": psk, "device": device})
    return _invoke_status(["network", "rejoin"], stdin_text=payload, timeout=timeout)


def priv_network_delete(name: str, *, timeout: float = 30.0) -> tuple[int, str]:
    """Delete one saved profile through the helper.

    The helper itself refuses two things - a name that is not a profile id, and the profile holding the active
    connection - so a caller cannot reach the route-dropping deletion by accident.  The name is not a secret; it is
    a profile id, and it travels on stdin only to keep argv fixed, as everywhere else in this verb.
    """
    payload = json.dumps({"name": name})
    return _invoke_status(["network", "delete"], stdin_text=payload, timeout=timeout)


def priv_network_compare_key(profile: str, psk: str, *, timeout: float = 30.0) -> tuple[int, str]:
    """Ask the box whether its own saved profile uses this password.  rc 0 same, 3 different, 1 cannot tell.

    The password travels to the helper on stdin, as it does for `rejoin`, and nothing comes back but a sentence about
    lengths: neither box's secret, and no digest of one.
    """
    payload = json.dumps({"profile": profile, "psk": psk})
    return _invoke_status(["network", "compare-key"], stdin_text=payload, timeout=timeout)


def priv_network_inspect(profile: str, *, timeout: float = 30.0) -> tuple[int, str]:
    """Ask the helper what this box's own saved profile holds - lengths and digests, never the secret.

    Only root can read a system profile's secret: as the test user nmcli answers `<hidden>`, which is eight
    characters and was once measured as a passphrase.  So this comparison runs where the secret is readable and comes
    back described, not carried.
    """
    payload = json.dumps({"profile": profile})
    return _invoke_status(["network", "inspect"], stdin_text=payload, timeout=timeout)


def priv_network_backup(profile: str, *, timeout: float = 30.0) -> tuple[int, str]:
    """Copy a connection profile to the root-only backup directory, before anything deletes it.

    The one moment a profile can be backed up is the moment it still exists, so a destructive network item calls this
    *first*.  The output is the destination and size, never the contents.
    """
    payload = json.dumps({"profile": profile})
    return _invoke_status(["network", "backup"], stdin_text=payload, timeout=timeout)


def priv_network_restore(profile: str, *, timeout: float = 120.0) -> tuple[int, str]:
    """Load a backed-up profile back and bring it up: the way home that needs no passphrase from the caller."""
    payload = json.dumps({"profile": profile})
    return _invoke_status(["network", "restore"], stdin_text=payload, timeout=timeout)


def priv_network_backups(*, timeout: float = 20.0) -> tuple[int, str]:
    """What profiles this box has safely saved, with sizes and times, and no contents."""
    return _invoke_status(["network", "show"], stdin_text="", timeout=timeout)


def priv_read(path: Path | str, *, timeout: float = 20.0) -> str | None:
    result = _invoke(["read", str(path)], timeout=timeout, password=False)
    if result is None:
        # Passwordless sudo is unavailable (initial run before setup, or the
        # rule is gone): fall back to asking, which is what setup does anyway.
        result = _invoke(["read", str(path)], timeout=120.0, password=True)
    return result


def priv_write(path: Path | str, text: str, *, timeout: float = 20.0) -> bool:
    if _invoke(["write", str(path)], stdin_text=text, timeout=timeout, password=False) is None:
        return _invoke(["write", str(path)], stdin_text=text, timeout=120.0, password=True) is not None
    return True


def priv_remove(path: Path | str, *, timeout: float = 30.0) -> bool:
    if _invoke(["remove", str(path)], timeout=timeout, password=False) is None:
        return _invoke(["remove", str(path)], timeout=120.0, password=True) is not None
    return True


def priv_cleanup_unit(path: Path | str, *, timeout: float = 20.0) -> bool:
    if _invoke(["cleanup-unit", str(path)], timeout=timeout, password=False) is None:
        return _invoke(["cleanup-unit", str(path)], timeout=120.0, password=True) is not None
    return True


def priv_sysrq(value: str, *, timeout: float = 10.0) -> bool:
    return _invoke(["sysrq", value], timeout=timeout, password=False) is not None


def priv_dm(action: str, *, timeout: float = 120.0) -> bool:
    """Stop/start/restart the display manager through the helper."""
    return _invoke(["dm", action], timeout=timeout, password=False) is not None


def priv_kernel_guard(action: str, *, timeout: float = 30.0) -> bool:
    """Arm (``on``) or disarm (``off``) the panic-on-Oops safety net."""
    return _invoke(["kernel-guard", action], timeout=timeout, password=False) is not None


def priv_linger(action: str, user: str, *, timeout: float = 30.0) -> bool:
    """Arm (``on``) or disarm (``off``) linger for the desktop user.

    Needed because stopping the display manager would otherwise take the test
    user's systemd manager - and with it the running pytest - down with it.
    """
    return _invoke(["linger", action, user], timeout=timeout, password=False) is not None


def priv_reboot(*, timeout: float = 60.0) -> bool:
    return _invoke(["reboot"], timeout=timeout, password=False) is not None


def priv_reboot_graceful(*, timeout: float = 60.0) -> bool:
    return _invoke(["reboot-graceful"], timeout=timeout, password=False) is not None


def priv_boot_log(which: str = "previous", *, timeout: float = 60.0) -> str | None:
    """Read one of the fixed journal views back as root.

    ``None`` means it could not be read - no helper, or no passwordless sudo -
    which is a gap in the evidence, never a reason to fail a test.
    """
    return _invoke(["boot-log", which], timeout=timeout, password=False)


def priv_cleanup_sudoers(*, timeout: float = 20.0) -> bool:
    """Remove the passwordless sudoers rule via the (root-owned) helper."""
    if os.geteuid() == 0:
        try:
            SUDOERS_FILE.unlink()
            return True
        except OSError:
            return False
    if not helper_available():
        return False
    # ``cleanup`` lives in the CLI so the rule removal stays next to the state
    # it belongs to; the wrapper runs as root, so it can unlink the file itself.
    try:
        completed = subprocess.run(
            ["sudo", "-n", str(HELPER_PATH), "cleanup"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0
