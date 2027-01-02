"""Which installed packages have to restart before they are the code a suite measures - and what proves it.

Asked on 2026-12-29: *"the program needs to be aware of what programs need a reboot after install to be available and
which don't."*  The hub used to reboot after every build switch, which was safe, slow, and silent about why; the
honest answer differs per package, and the difference has to name its source.

Everything classified here was read off the lab boxes on 2026-12-29, and the witness primitives are measured too:

* `dpkg -L system76-power` ships `/usr/lib/systemd/system/com.system76.PowerDaemon.service`, and that package's
  postinst calls `deb-systemd-invoke` on it - so the upgrade restarts the daemon, but the daemon's start time is the
  proof, not the maintainer script's intent;
* `dpkg -L cosmic-settings` ships **no** unit, and the harness opens the window itself, so the next launch is the new
  binary; `cosmic-settings-daemon` ships only `/usr/bin/cosmic-settings-daemon`, so it belongs to the session;
* `needrestart`, Ubuntu's own answer to this question, is **not installed** on either lab box;
* `stat -c %Y /proc/<pid>` gives a process's start as an epoch without root (measured: pid 1245, 1798494288), while
  `systemctl show -p ExecMainStartTimestamp` prints `Mon 2026-12-28 14:44:48 MST`, which `date -d` refuses to parse
  because of the bare timezone - so the witness uses /proc and keeps systemd's string only as a label;
* a file's mtime is not an install witness: `/usr/bin/cosmic-settings` carried a December 23 mtime for a package built
  later, because dpkg preserves the tarball's timestamps.
"""
from __future__ import annotations

import pathlib

from hub import restarts

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: Captured from `scripts/restart_effect.sh witness system76-power cosmic-settings` on 10.17.91.235, 2026-12-29.
MEASURED_WITNESS = """WITNESS pkg=system76-power version=1.2.8~1797592678~26.04~03dd74e
  UNIT pkg=system76-power unit=com.system76.PowerDaemon.service pid=1245 started=1798494288 systemd-said=Mon 2026-12-28 14:44:48 MST
WITNESS pkg=cosmic-settings version=1.12.0~1798041764~26.04~93fdf5e
  NO-INSTANCE pkg=cosmic-settings: nothing of this package is running on this box
WITNESS-OK the box's own answer agrees with what was installed
"""

STALE_WITNESS = """WITNESS pkg=system76-power version=1.2.8~1797592678~26.04~040a5b1
  UNIT pkg=system76-power unit=com.system76.PowerDaemon.service pid=1245 started=1798494288 systemd-said=Mon 2026-12-28 14:44:48 MST
  STALE pkg=system76-power unit=com.system76.PowerDaemon.service started=1798494288 before install-at=1798500000
NOT-IN-EFFECT an older instance is still running; a suite launched now measures the previous build
"""


class TestTheClassesOfThePackagesThisLabTests:
    def test_the_app_the_harness_launches_needs_nothing_to_restart(self):
        entry = restarts.class_for("cosmic-settings")
        assert entry["class"] == "launch"
        assert entry["source"] == "measured by this project"
        assert "no systemd unit" in entry["because"]

    def test_the_power_daemon_is_a_service_and_names_its_unit(self):
        entry = restarts.class_for("system76-power")
        assert entry["class"] == "service"
        assert entry["unit"] == "com.system76.PowerDaemon.service"
        assert entry["self_restart"] is True, "its postinst restarts it - which is still not the proof"

    def test_the_session_daemon_needs_a_session_not_a_unit(self):
        assert restarts.class_for("cosmic-settings-daemon")["class"] == "session"

    def test_kernels_and_drivers_are_reboot_only_by_family(self):
        for package in ("linux-image-6.14.0-generic", "linux-modules-nvidia-550", "nvidia-driver-550",
                        "firmware-misc-nonfree"):
            entry = restarts.class_for(package)
            assert entry["class"] == "reboot", package
            assert "pattern" in entry["source"], package

    def test_an_unknown_package_is_a_reboot_and_says_it_was_not_measured(self):
        """The safe direction, on purpose: assuming no restart is what measures the old binary under a new name."""
        entry = restarts.class_for("some-widget-we-have-never-seen")
        assert entry["class"] == "reboot"
        assert entry["measured"] is False
        assert "assuming no restart" in entry["because"]


class TestThePlanIsTheMaximumOverTheSet:
    def test_one_reboot_only_package_reboots_the_machine_for_all_of_them(self):
        plan = restarts.plan(("cosmic-settings", "system76-power", "linux-image-6.14.0-generic"))
        assert plan["restart"] == "reboot" and plan["reboot_required"] is True
        assert plan["restart_because"], "the page has to say which rule it followed"

    def test_a_set_of_launch_only_packages_restarts_nothing_and_says_why(self):
        plan = restarts.plan(("cosmic-settings", "cosmic-settings-defaults"))
        assert plan["restart"] in ("launch", "none")
        assert plan["reboot_required"] is False and plan["services"] == []

    def test_the_services_a_restart_needs_are_named_not_implied(self):
        plan = restarts.plan(("system76-power", "cosmic-settings"))
        assert plan["restart"] == "service" and plan["services"] == ["com.system76.PowerDaemon.service"]

    def test_unmeasured_packages_are_listed_so_a_page_can_flag_the_assumption(self):
        plan = restarts.plan(("cosmic-settings", "mystery-widget"))
        assert plan["unknown"] == ["mystery-widget"] and plan["restart"] == "reboot"


class TestTheWitnessIsTheClaim:
    def test_the_measured_witness_parses_into_per_package_facts(self):
        parsed = restarts.parse_witness(MEASURED_WITNESS)
        assert parsed["ok"] is True
        assert parsed["packages"]["system76-power"]["units"][0]["pid"] == "1245"
        assert parsed["packages"]["system76-power"]["units"][0]["started"] == "1798494288"
        assert parsed["stale"] == []

    def test_a_unit_that_started_before_the_install_is_stale_and_says_so(self):
        parsed = restarts.parse_witness(STALE_WITNESS)
        assert parsed["stale"], "the box called this stale itself"
        claim = restarts.witness_ok(parsed, restart="service", installed_epoch=1798500000)
        assert claim["ok"] is False
        assert "stale" in claim["note"] or "predates the install" in claim["note"], claim

    def test_the_hub_rechecks_the_numbers_instead_of_trusting_the_exit_code(self):
        """Same timestamps read twice: a disagreement is a reason not to claim, never a reason to choose."""
        forged = restarts.parse_witness("""WITNESS pkg=system76-power version=1.2.8~1797592678~26.04~040a5b1
  UNIT pkg=system76-power unit=com.system76.PowerDaemon.service pid=1245 started=1798494288
WITNESS-OK the box's own answer agrees with what was installed
""")
        claim = restarts.witness_ok(forged, restart="service", installed_epoch=1798500000)
        assert claim["ok"] is False and "previous build" in claim["note"], claim

    def test_a_missing_start_time_cannot_support_a_claim_about_the_running_build(self):
        parsed = restarts.parse_witness("""WITNESS pkg=system76-power version=1.2.8~1~26.04~040a5b1
  UNIT pkg=system76-power unit=com.system76.PowerDaemon.service pid=none started=unknown
WITNESS-OK
""")
        claim = restarts.witness_ok(parsed, restart="service", installed_epoch=1798500000)
        assert claim["ok"] is False and "no start time" in claim["note"], claim

    def test_an_app_the_suite_launches_is_proven_by_its_installed_version(self):
        parsed = restarts.parse_witness(MEASURED_WITNESS)
        claim = restarts.witness_ok(parsed, restart="launch", wanted_package="cosmic-settings",
                                    wanted_version="1.12.0~1798041764~26.04~93fdf5e")
        assert claim["ok"] is True, claim

    def test_a_version_that_is_not_the_planned_one_refuses_the_claim(self):
        parsed = restarts.parse_witness(MEASURED_WITNESS)
        claim = restarts.witness_ok(parsed, restart="launch", wanted_package="cosmic-settings",
                                    wanted_version="1.13.0~1~26.04~deadbee")
        assert claim["ok"] is False and "reports 1.12.0" in claim["note"], claim

    def test_no_witness_is_never_a_pass(self):
        for empty in (None, {}, {"packages": {}}):
            claim = restarts.witness_ok(empty, restart="service", installed_epoch=1798500000)
            assert claim["ok"] is False, empty


class TestThePasswordLadderIsTheSameShapeInEveryBoxScript:
    """One ladder, copied into three scripts, with one arithmetic mistake in the copy.

    `apt_branch.sh`, `switch_build.sh` and `restart_effect.sh` each begin their privileged work the same way: probe
    `sudo -n true`, and if that fails, take the passphrase from stdin.  All three then asked how long the sudo array
    was, and all three compared it to three - while `SUDO=(sudo -S -p '')` is **four** elements (`sudo`, `-S`, `-p`,
    and the empty prompt).  So the branch that reads the passphrase never ran: on 2027-01-02 the 24.04 box answered
    `REFUSED: sudo needs a password and none arrived on stdin` to a command that had the passphrase on stdin, and the
    other two scripts' "needs a password" refusals were unreachable code, their privileged calls receiving an empty
    line.

    This pin does not exercise a box.  It pins the shape: the probe sets a flag, and the flag - not the length of an
    array - decides which branch runs.  It is deliberately across all three files, because the bug was in the copying.
    """

    SCRIPTS = ("apt_branch.sh", "switch_build.sh", "restart_effect.sh")

    def test_the_ladder_asks_a_question_instead_of_counting_elements(self):
        for name in self.SCRIPTS:
            text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
            assert 'if sudo -n true 2>/dev/null; then SUDO=(sudo -n); NEEDS_PASSWORD=0; fi' in text, \
                f"{name}: the probe has to record what it found, not just change an array"
            assert "NEEDS_PASSWORD" in text, f"{name}: nothing consults the probe's answer"
            assert '-eq 3' not in text.split("NEEDS_PASSWORD=1")[0], \
                f"{name}: the ladder is back to counting elements of the sudo array"

    def test_the_privileged_call_always_goes_through_sudo(self):
        """`restart_effect.sh` used to run `systemctl restart` with no sudo at all in the passwordless branch."""
        text = (ROOT / "scripts" / "restart_effect.sh").read_text(encoding="utf-8")
        assert '"${SUDO[@]}" systemctl restart "$u"; rc=$?' in text, \
            "a system unit restart as an unprivileged user is not a restart"
