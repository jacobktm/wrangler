"""The box-side build switch: its contract, and its install ladder run against recorder stubs.

The contract half is textual - the exit codes the hub reads, the fact that the box's own version answer (not the
installer's exit code) is the proof, that the held-file form refuses a file whose Version field disagrees with the
declaration, and that the script never reboots.  That is what broke once in review.

The ladder half is executed.  `apt-cache`, `apt-get` and `sudo` are replaced by recorder stubs on `PATH`, and the
`apt-cache` stub answers from a state file the `apt-get` stub updates, so the script's re-read of the box is a real
second question rather than a replay.  Nothing is installed and no machine state changes; what is under test is the
script's reasoning about commands, and that reasoning sat behind two live failures on 2027-01-02 - a build the
campaign read out of the vendor's archive index that the box's own archives did not carry, and a passphrase handed
over on stdin that never reached `sudo`.
"""
from __future__ import annotations

import os
import pathlib
import subprocess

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


class TestTheInstallLadderRuns:
    """The rung that puts a build on the box, driven with recorder stubs instead of apt.

    Two things about this path were measured on the live lab on 2027-01-02, and neither is visible from the textual
    pins above.  A version the campaign read out of the vendor's archive index is not necessarily obtainable on a
    given box: the 24.04 box answered `NOT-AVAILABLE` with the one build its own archives carried, rc 12, nothing
    installed.  And the password ladder tested the length of the `sudo` array against three, when `SUDO=(sudo -S -p
    '')` is **four** elements, so a passphrase handed over on stdin was never read and `sudo -S` got an empty line.

    `apt-cache`, `apt-get` and `sudo` are replaced by stubs on `PATH` that report their own argv into a state file.
    The `apt-get` stub writes the version it was asked for into the installed-state file that `apt-cache policy`
    answers from, which is what makes "the hub asks the box again" a pinned behaviour rather than a replay.  Nothing
    is installed and no machine state changes.
    """

    WANTED = "1.12.0~1798480931~24.04~1a796a7"
    INSTALLED = "1.12.0~1798041764~24.04~93fdf5e"

    APT_CACHE = """#!/usr/bin/env bash
if [[ "$1" == "policy" ]]; then
  printf '  Installed: %s\\n' "$(cat "$__STATE_INSTALLED")"
elif [[ "$1" == "madison" ]]; then
  while read -r v; do printf '%s | %s | %s\\n' "$2" "$v" "stub-archive"; done < "$__STATE_AVAILABLE"
fi
exit 0
"""

    APT_GET = """#!/usr/bin/env bash
echo "apt-get $*" >> "$__STATE_CALLS"
for a in "$@"; do
  case "$a" in
    *=*) printf '%s\\n' "${a#*=}" > "$__STATE_INSTALLED" ;;
  esac
done
echo "Simulated: 0 upgraded, 1 newly installed, 0 to remove"
exit 0
"""

    # A box whose armed sudoers rule covers only the privileged helper, which is what both lab boxes are: `sudo -n
    # true` fails, the passphrase is the only way through, and this stub records what it was handed.
    SUDO = """#!/usr/bin/env bash
if [[ "$1" == "-n" && "$2" == "true" ]]; then exit 1; fi
if [[ "$1" == "-S" ]]; then
  read -r GOT
  printf '%s\\n' "$GOT" >> "$__STATE_PASSPHRASE"
  args=("$@")
  if [[ "${args[1]}" == "-p" ]]; then args=("${args[@]:3}"); else args=("${args[@]:1}"); fi
  exec "${args[@]}"
fi
exit 9
"""

    @staticmethod
    def stubs(root: pathlib.Path) -> dict:
        bin_dir = root / "stub-bin"
        bin_dir.mkdir()
        state = {"bin": bin_dir, "calls": root / "calls.txt", "installed": root / "installed-version.txt",
                 "available": root / "available-versions.txt", "passphrase": root / "passphrase.txt"}
        state["installed"].write_text(TestTheInstallLadderRuns.INSTALLED + "\n", encoding="utf-8")
        state["available"].write_text(f"{TestTheInstallLadderRuns.INSTALLED}\n"
                                      f"{TestTheInstallLadderRuns.WANTED}\n", encoding="utf-8")
        for name, body in (("apt-cache", TestTheInstallLadderRuns.APT_CACHE),
                           ("apt-get", TestTheInstallLadderRuns.APT_GET),
                           ("sudo", TestTheInstallLadderRuns.SUDO)):
            script = bin_dir / name
            script.write_text(body, encoding="utf-8")
            script.chmod(0o755)
        return state

    @classmethod
    def drive(cls, state: dict, *args: str, passphrase: str = "") -> subprocess.CompletedProcess:
        env = dict(os.environ, PATH=os.pathsep.join([str(state["bin"]), os.environ["PATH"]]), ALLOW_DEV="1",
                   __STATE_CALLS=str(state["calls"]), __STATE_INSTALLED=str(state["installed"]),
                   __STATE_AVAILABLE=str(state["available"]), __STATE_PASSPHRASE=str(state["passphrase"]),
                   GUI_TESTING_SSH_PASSWORD="")
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, input=passphrase, capture_output=True,
                              text=True, timeout=180)

    def test_the_passphrase_on_stdin_is_the_one_that_authenticates_the_install(self, tmp_path):
        state = self.stubs(pathlib.Path(tmp_path))
        done = self.drive(state, f"cosmic-settings={self.WANTED}", passphrase="not-a-real-lab-passphrase\n")
        assert done.returncode == 0, done.stdout[-400:] + done.stderr[-400:]
        recorded = state["calls"].read_text(encoding="utf-8") if state["calls"].exists() else ""
        assert ("apt-get install -y --allow-downgrades --allow-change-held-packages cosmic-settings="
                + self.WANTED) in recorded, recorded
        used = state["passphrase"].read_text(encoding="utf-8").splitlines() if state["passphrase"].exists() else []
        assert used and set(used) == {"not-a-real-lab-passphrase"}, \
            f"apt was called without the passphrase the caller handed over: {used}"

    def test_the_box_is_asked_again_after_the_install_and_that_answer_is_the_proof(self, tmp_path):
        state = self.stubs(pathlib.Path(tmp_path))
        done = self.drive(state, f"cosmic-settings={self.WANTED}", passphrase="not-a-real-lab-passphrase\n")
        assert f"SWITCH pkg=cosmic-settings want={self.WANTED} installed={self.INSTALLED}" in done.stdout, \
            "the before answer is recorded, so a reader can see what changed"
        assert f"SWITCH-OK pkg=cosmic-settings now={self.WANTED}" in done.stdout, done.stdout[-500:]

    def test_a_build_this_box_cannot_obtain_is_refused_before_anything_changes(self, tmp_path):
        state = self.stubs(pathlib.Path(tmp_path))
        state["available"].write_text(self.INSTALLED + "\n", encoding="utf-8")
        done = self.drive(state, f"cosmic-settings={self.WANTED}", passphrase="not-a-real-lab-passphrase\n")
        assert done.returncode == 12, done.stdout[-300:] + done.stderr[-300:]
        assert "NOT-AVAILABLE" in done.stderr and "Nothing was installed" in done.stderr, done.stderr[-400:]
        assert self.WANTED in done.stderr and self.INSTALLED in done.stderr, \
            "the refusal names the build wanted and the builds this box actually carries"
        assert not state["calls"].exists(), "apt was asked to change something on a refused switch"

    def test_no_passphrase_and_no_passwordless_sudo_stops_with_that_sentence(self, tmp_path):
        state = self.stubs(pathlib.Path(tmp_path))
        done = self.drive(state, f"cosmic-settings={self.WANTED}", passphrase="")
        assert done.returncode == 13, done.stdout[-300:] + done.stderr[-300:]
        assert "NO-PASSWORD" in done.stderr, done.stderr[-300:]
        assert not state["calls"].exists(), "an unauthenticated install reached apt instead of stopping"
