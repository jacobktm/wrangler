"""The box-side build switch, pinned by its contract rather than by running package surgery.

`scripts/switch_build.sh` cannot be exercised in a unit test without installing packages on a machine, and this
project does not do machine-state work in a test.  What can be pinned - and what broke once in review - is the
contract the hub depends on: the exit codes it reads, the fact that the box's own version answer (not the
installer's exit code) is the proof, that the held-file form refuses a file whose Version field disagrees with the
declaration, and that the script never reboots.
"""
from __future__ import annotations

import pathlib

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "switch_build.sh"
TEXT = SCRIPT.read_text(encoding="utf-8")


class TestTheSwitchContract:
    def test_each_exit_code_means_one_thing(self):
        for code in ("exit 2", "exit 12", "exit 13", "exit 14"):
            assert code in TEXT, f"{code} is documented in the header and must exist in the script"

    def test_the_box_is_asked_for_the_version_after_the_install(self):
        assert "SWITCH-OK pkg=$pkg now=$now" in TEXT and "NOT-THERE pkg=$pkg" in TEXT, \
            "the installer's exit code is not the evidence: the box re-reading its own version is"

    def test_it_refuses_to_run_on_the_dev_workstation(self):
        assert "192\\.168\\." in TEXT and "ALLOW_DEV" in TEXT, \
            "the same guard reboot_box.sh carries: a script that installs packages is machine-state work"

    def test_a_held_file_is_not_trusted_on_its_name(self):
        assert "dpkg-deb -f" in TEXT and "carries version" in TEXT, \
            "the file's own Package and Version fields decide, so an adjacent build cannot be labelled the baseline"

    def test_a_held_file_is_actually_installed(self):
        """The bug this pin caught: `--deb` was parsed and then ignored.

        A script that takes the flag, copies the file to the box, and then installs from the archive would leave a
        job record claiming a held build the machine never had.  So the install line itself is pinned.
        """
        assert 'dpkg -i "$DEB"' in TEXT
        assert TEXT.index('if [[ -n "$DEB" ]]; then') < TEXT.index('dpkg -i "$DEB"'), \
            "the held-file branch decides both the check and the install, not one of them"

    def test_it_installs_only_the_named_version(self):
        assert "--allow-downgrades" in TEXT and "$spec" in TEXT, \
            "the version is always part of the install target: a bare package name would install what is current"

    def test_it_does_not_reboot_or_launch_anything(self):
        for forbidden in ("systemctl reboot", "reboot -f", "lab-run.sh"):
            assert forbidden not in TEXT, \
                f"{forbidden} belongs to another script: the hub has to see the reboot's own exit code"

    def test_the_sudo_password_is_read_and_never_put_in_the_command_line(self):
        assert "read -r PW" in TEXT and "sudo -S" in TEXT
        assert "sudo -S -p ''" in TEXT or "SUDO=(sudo -S -p '')" in TEXT, \
            "the password arrives on stdin; on the command line it would sit in the process list for the whole install"

    def test_the_session_is_still_the_old_one_after_a_successful_switch(self):
        assert "the session is still running the old binaries" in TEXT, \
            "the script has to say that a reboot is owed, or a suite would run against the replaced binaries"
