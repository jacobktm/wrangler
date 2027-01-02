"""What has to restart before an installed package is actually the thing under test.

Why this exists
---------------
Installing a package and measuring that package are two different events.  The hub used to reboot after every
build switch, which is never wrong but is slow and, more importantly, unexplained: a page that says "rebooted"
for a GUI app invites the reader to assume the reboot was what made the run valid, when in fact nothing had to
restart because the harness launches that app itself.  Asked the other way - "which programs need a reboot after
install and which don't" - the honest answer is that it differs per package, and the difference has to be stated
with a source.

Measured on the lab boxes on 2026-12-29, from the packages and the machine rather than from intuition:

* ``cosmic-settings`` ships **no** systemd unit (``dpkg -L cosmic-settings`` finds none) and the harness starts the
  window itself, so a new binary is in effect at the next launch: class ``launch``.
* ``cosmic-settings-daemon`` ships only ``/usr/bin/cosmic-settings-daemon`` - no unit, no D-Bus activation file -
  and is started by the COSMIC session, so it is in effect when the session restarts: class ``session``.
* ``system76-power`` ships ``/usr/lib/systemd/system/com.system76.PowerDaemon.service`` and its ``postinst`` calls
  ``deb-systemd-invoke`` on it, so the package restarts its own daemon on upgrade.  The running instance is still
  the proof, not the maintainer script's intent: measured there, ``MainPID=1245`` with
  ``ExecMainStartTimestamp=Mon 2026-12-28 14:44:48 MST``.
* Kernel and driver packages (this box carries two ``linux-image*`` and two ``nvidia-driver*``) load at boot into
  the running kernel: class ``reboot``, and no service restart reaches them.
* ``needrestart``, Ubuntu's own tool for this question, is **not installed** on either lab box - so the hub asks
  the packages and the machine directly instead of outsourcing the answer to a tool that is not there.

Two rules hold this together.  **An unknown package is a reboot**, never a silent no-op: assuming "no restart
needed" is the failure mode that produces a run whose verdicts come from the old binary while the record names the
new one.  And **the class is only a plan**: what a run may claim depends on the witness - the running instance's
start time compared with the install, and the version the box reports for the package afterwards.
"""
from __future__ import annotations

import re
from typing import Any

#: What has to change for the installed files to become the running code.
CLASSES = {
    "none": "nothing: the package contributes no running process to this suite's evidence",
    "launch": "nothing before the harness launches it: the suite starts the program itself, so the next launch is "
              "the new binary",
    "service": "the systemd unit has to restart; the installed binary sits on disk while the old daemon keeps "
               "serving the D-Bus name",
    "session": "the graphical session has to restart: the program is started by the session, and no unit or command "
               "brings the running one back",
    "reboot": "the machine has to restart: the code is loaded at boot (a kernel, a module, firmware), and no "
              "service restart reaches it",
}

#: The packages this lab runs suites against, and how a new build of each takes effect.
#:
#: Each entry names what was read to reach it, because a reader deciding whether to trust a run needs to know
#: whether this line is a measurement or a guess.
MEASURED = {
    "cosmic-settings": {
        "class": "launch",
        "because": "the package ships no systemd unit (measured with `dpkg -L cosmic-settings` on 26.04) and the "
                   "harness opens the Settings window itself, so every run execs the binary that is on disk now",
        "witness": "the box's installed version, plus the fact that the driver launched the program after the install",
    },
    "cosmic-settings-daemon": {
        "class": "session",
        "because": "the package ships only /usr/bin/cosmic-settings-daemon - no unit and no D-Bus activation file - "
                   "so the running instance was started by the COSMIC session and only a session restart replaces it",
        "witness": "the running process started after the install time",
    },
    "cosmic-settings-defaults": {
        "class": "none",
        "because": "data and configuration shipped to disk; no process of its own runs the code this suite reads",
        "witness": "the box's installed version",
    },
    "system76-power": {
        "class": "service",
        "unit": "com.system76.PowerDaemon.service",
        "self_restart": True,
        "because": "the package ships com.system76.PowerDaemon.service and its postinst calls deb-systemd-invoke on "
                   "it, so the upgrade restarts the daemon itself - which the hub still has to witness, because a "
                   "maintainer script that exits 0 is not evidence that the new binary is serving D-Bus",
        "witness": "the unit's MainPID and ExecMainStartTimestamp after the install, and the box's installed version",
    },
}

#: Patterns for whole families of packages, so a kernel or driver pulled in as a dependency is not treated like an
#: app.  Ordered: the first match wins, and a specific package name always beats a pattern.
PATTERNS = [
    (r"^linux-image", "reboot", "a kernel image is loaded by the bootloader: no restart short of a reboot replaces "
                               "the running kernel"),
    (r"^linux-modules", "reboot", "kernel modules for a kernel image, loaded at boot"),
    (r"^nvidia-driver", "reboot", "a display driver whose modules are loaded into the running kernel; the COSMIC "
                                  "session holding them is not enough to reload them"),
    (r"^nvidia-kernel", "reboot", "nvidia kernel modules, loaded at boot"),
    (r"^firmware-|^(firmware-|libnvidia-)", "reboot", "device firmware is read by the driver at load time, so a "
                                                     "reload of the driver or a reboot is the only way in"),
    (r"^cosmic-settings", "launch", "a COSMIC Settings package: the suite launches the program, so the next launch "
                                    "is the new binary"),
]

#: A person can declare a class for a package this file has not measured.  It is recorded on the page as declared,
#: never shown as measured, because an unmeasured "no reboot needed" is exactly the overclaim this module exists to
#: prevent.
OVERRIDE_NOTE = "declared on the hub's Settings page for this lab, not measured by this project"

UNKNOWN_NOTE = "no measurement for this package in this project, so the hub assumes a reboot: assuming no restart " \
               "was needed is the failure that measures the old binary and files the result under the new one"


def class_for(package: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """How a new build of `package` becomes the running code, with the reason and what proves it.

    Order: this project's measurement, then a family pattern, then a person's override, then the safe assumption.  A
    declaration is therefore consulted **only where nothing has been measured**: a package this project has read off
    the box (`MEASURED`) or matched to a family pattern keeps the measured class, and an override that contradicts a
    measurement is ignored rather than obeyed.  That ordering is deliberate - a declaration is the weaker kind of
    knowledge, and a control that could quietly downgrade "this loads at boot, reboot" to "launch" would make a run
    that measures the old binary and files it under the new one.

    There is also no supplier for `overrides` yet, in this project or in the hub: nothing on the Settings page or in
    the stored config declares a class, and `restart_after_install` calls `plan()` with none on purpose (see the note
    there).  The parameter is the seam that a labelled, job-recorded declaration would use if a lab ever needs one;
    it is not a setting anyone can reach today, and no pin should claim that declared classes are in effect.
    """
    name = str(package or "").strip()
    known = MEASURED.get(name)
    if known:
        return {"package": name, **known, "source": "measured by this project"}
    for pattern, klass, because in PATTERNS:
        if re.search(pattern, name):
            return {"package": name, "class": klass, "because": because,
                    "witness": "the box's installed version" if klass in ("none", "launch")
                               else "the running instance started after the install",
                    "source": f"family pattern {pattern!r} in hub/restarts.py"}
    override = str(((overrides or {}).get(name) or "")).strip()
    if override in CLASSES:
        return {"package": name, "class": override, "because": OVERRIDE_NOTE,
                "witness": "the box's installed version", "source": "declared", "contradicts": None}
    return {"package": name, "class": "reboot", "because": UNKNOWN_NOTE, "measured": False,
            "witness": "the box rebooted after the install", "source": "safe assumption"}


def plan(packages: list[str] | tuple[str, ...], overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the hub must do, for this set of packages, before a run measures them.

    The plan is deliberately the *maximum* over the set, and it says so: one package in the set that needs a reboot
    means the machine reboots, and the page names which one.  Reporting each package's class separately while
    rebooting anyway would leave a reader guessing which rule the hub actually followed.
    """
    entries = [class_for(name, overrides) for name in packages]
    order = ["none", "launch", "service", "session", "reboot"]
    strongest = max(entries, key=lambda entry: order.index(entry["class"])) if entries else None
    units = sorted({entry["unit"] for entry in entries if entry.get("unit")})
    return {
        "packages": entries,
        "restart": strongest["class"] if strongest else "none",
        "restart_because": strongest["because"] if strongest else "no package was installed",
        "reboot_required": (strongest or {}).get("class") == "reboot",
        "session_required": (strongest or {}).get("class") in ("session", "reboot"),
        "services": units,
        "unknown": [entry["package"] for entry in entries if entry.get("measured") is False],
    }


#: The keys `parse_witness` reads out of `scripts/restart_effect.sh`, named so
#: `scripts/check_probe_protocol.py` can hold the script to them.
RESTART_KEYS = ("PKG", "UNITS", "UNIT-STATE", "SELF-RESTART", "BOOT-LOADED", "RUNNING", "NEEDRESTART",
                "WITNESS", "UNIT", "STALE", "IN-EFFECT", "NO-INSTANCE", "WITNESS-OK", "RESTARTED",
                "REBOOT-NEEDED", "SESSION-OR-LAUNCH")


def _fields(text: str) -> dict[str, str]:
    """`pkg=foo started=1798849083 exe=/usr/bin/foo` into a mapping, with the script's trailing colons removed.

    The witness prints `pkg=cosmic-settings:` with the colon glued to the value in one place, and a name that keeps
    its colon does not match the name from the `WITNESS` line, which is the whole point of grouping by name.
    """
    return {part.split("=", 1)[0]: part.split("=", 1)[1].strip().rstrip(":")
            for part in (text or "").split() if "=" in part}


def _block(out: dict[str, Any], package: str) -> dict[str, Any]:
    """The per-package record, created on first mention, so a package named by any line can be judged."""
    return out["packages"].setdefault(
        package, {"version": None, "units": [], "instances": [], "absent": False, "answered": False})


def parse_witness(text: str) -> dict[str, Any]:
    """Read `restart_effect.sh witness` into the per-package facts the box gave.

    The script has already done the timestamp comparison and exits 21 or 23 when something is wrong; this reader
    exists so the hub can do it again from the same numbers rather than trusting an exit code alone, and so the job
    page can name the process that is stale instead of printing a blob.

    The numbers stay attached to the package they came from, and an explicit absence is recorded as its own fact:
    `NO-INSTANCE` means the box looked and found nothing of that package running, which is different from the box
    not having answered about that package at all (`answered` stays false).  Conflating the two is what made a
    freshly rebooted box fail its own re-check on 2027-01-02: the app's daemon had not started yet, the box said so,
    and the hub read that sentence as a missing measurement.
    """
    out: dict[str, Any] = {"packages": {}, "stale": [], "in_effect": [], "ok": None, "note": ""}
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        key, _, rest = stripped.partition(" ")
        if key == "WITNESS" and not stripped.startswith("WITNESS-OK"):
            fields = _fields(rest)
            package = fields.get("pkg", "")
            out["packages"][package] = {"version": fields.get("version") or None, "units": [], "instances": [],
                                        "absent": False, "answered": False}
        elif key == "UNIT":
            fields = _fields(rest)
            block = _block(out, fields.get("pkg", ""))
            block["answered"] = True
            block["units"].append({"unit": fields.get("unit"), "pid": fields.get("pid"),
                                   "started": fields.get("started")})
        elif key == "RUNNING":
            fields = _fields(rest)
            out.setdefault("running", []).append(fields)
        elif key == "STALE":
            out["stale"].append(rest.strip())
            fields = _fields(rest)
            block = _block(out, fields.get("pkg", ""))
            block["answered"] = True
            (block["units"] if fields.get("unit") else block["instances"]).append(
                {"unit": fields.get("unit"), "pid": fields.get("pid"), "started": fields.get("started"),
                 "exe": fields.get("exe")})
        elif key == "IN-EFFECT":
            out["in_effect"].append(rest.strip())
            fields = _fields(rest)
            block = _block(out, fields.get("pkg", ""))
            block["answered"] = True
            (block["units"] if fields.get("unit") else block["instances"]).append(
                {"unit": fields.get("unit"), "pid": fields.get("pid"), "started": fields.get("started"),
                 "exe": fields.get("exe")})
        elif key == "NO-INSTANCE":
            out.setdefault("no_instance", []).append(rest.strip())
            block = _block(out, _fields(rest).get("pkg", ""))
            block["absent"] = True
            block["answered"] = True
        elif key == "WITNESS-OK":
            out["ok"] = True
        elif key in ("NOT-IN-EFFECT", "CANNOT-TELL"):
            out["ok"] = False
            out["note"] = (key + " " + rest).strip()
    return out


def witness_ok(witness: dict[str, Any] | None, *, restart: str, wanted_package: str = "", wanted_version: str = "",
               installed_epoch: int | None = None) -> dict[str, Any]:
    """Does the box's own answer say the installed build is the one that is running?

    `witness` is `parse_witness`'s output.  The comparison is done here from the numbers rather than from the
    script's exit code, because the two must be able to disagree loudly: if the script's claim and the hub's reading
    of the same timestamps point different ways, the run does not get to claim the new build.

    `installed_epoch` is the comparison that matters.  An install that did not take effect is not a fact about the
    software - it is a fact about the lab - and a suite launched onto it would measure the previous build.
    """
    if not witness:
        return {"ok": False, "note": "no witness was collected from the box, so nothing here proves the installed "
                                     "build is the one that ran"}
    problems: list[str] = []
    packages = witness.get("packages") or {}
    if not packages:
        return {"ok": False, "note": "the witness named no package, so there is nothing to check the run against"}
    if wanted_package and wanted_version:
        version = str(((packages.get(wanted_package) or {}).get("version")) or "")
        if not version:
            problems.append(f"{wanted_package}: the box gave no installed version, so {wanted_version} is unverified")
        elif version != wanted_version:
            problems.append(f"{wanted_package}: the box reports {version} while the plan named {wanted_version}")
    absent: list[str] = []
    for name, block in packages.items():
        if restart not in ("service", "session", "reboot") or not installed_epoch:
            break
        # Judged by what kind of package this is, not by the plan's one verb: the plan is deliberately the maximum
        # over the set, so a set containing a session-class package is restarted with a session even though the app
        # the suite execs needs nothing to restart.  Measured on 2027-01-02: the plan said `session`, and this loop
        # then asked every package in the witness - including `cosmic-settings`, whose whole class is "the next
        # launch is the new binary" - for a running instance's start time.
        kind = class_for(name).get("class") or restart
        started = [entry.get("started") for entry in (block.get("units") or [])]
        started += [entry.get("started") for entry in (block.get("instances") or [])]
        usable = [float(value) for value in started if str(value or "").strip() not in ("", "unknown", "none")]
        if any(value < float(installed_epoch) for value in usable):
            problems.append(f"{name}: a running instance predates the install, so it is the previous build's code")
        elif usable:
            continue  # the box's own numbers put the running instance after the install
        elif kind in ("none", "launch"):
            continue  # nothing has to be running: the suite execs the file that is on disk now
        elif block.get("absent"):
            # The box looked and found nothing of this package running.  For something the session starts, that means
            # the old instance is gone and the next start is the installed build; for a service-class package it is
            # a machine fault worth naming, because a unit that should be serving is not.
            if kind == "service":
                problems.append(f"{name}: this package's unit is not running on this box, so the installed build "
                                "is not the running code yet and a service-class package that is down is a fault")
            else:
                absent.append(name)
        elif not block.get("answered"):
            problems.append(f"{name}: the witness named this package but never answered whether anything of it is "
                            "running, so the running build is unverified")
        else:
            problems.append(f"{name}: a {restart} is required, this box said something of the package is running, "
                            "and no start time came back for it")
    for entry in witness.get("stale") or []:
        problems.append(f"the box itself called this stale: {entry}")
    if witness.get("ok") is False:
        problems.append(witness.get("note") or "the box's witness script said the change is not in effect")
    if problems:
        return {"ok": False, "note": "; ".join(problem for problem in problems if problem)}
    if absent:
        # Said out loud rather than folded into "the box agrees": an accepted absence is a weaker claim than a
        # timestamp, and the run page should show which kind of proof it got.
        return {"ok": True, "note": "nothing of " + ", ".join(absent) + " was running on this box, so the next start "
                                      "of it execs the installed build; that is not a timestamp, and a run that "
                                      "starts the program is what proves it"}
    if restart in ("none", "launch"):
        return {"ok": True, "note": witness.get("note") or "nothing had to restart, and the box's installed version "
                                                          "is what was planned"}
    return {"ok": True, "note": witness.get("note") or "the box's own answer agrees: the installed build is running"}
