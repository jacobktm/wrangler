"""A side declared by Pop staging branch: the version comes from the box, and nothing else fills that slot.

Asked on 2026-12-29: *"as far as testing different versions we need to be able to specify the branch to test and it
can check versions from that. Before running tests it should full-upgrade and reboot the target system then it can
sudo apt-manage add -y popdev:<branch> to add the version to test to repos then apt policy can show both the release
version and the version to test."*  And the correction that made the sequence work: *"after apt-manage it needs to
apt update to pull the new packages."*

Everything measured here was read from the lab box or from the tool installed on it:

* repolib 2.2.2 (`/usr/bin/apt-manage`) resolves `popdev:<branch>` to `http://apt.pop-os.org/staging/<branch>`,
  Suites = the box's codename, Components = main, and writes a pin of **1002** for `o=pop-os-staging-<branch>`;
* the release archive's own entry sits at **1001** (a pin, not apt's default), which is why the branch build wins the
  candidate slot only once that pin file exists - and why adding the source without `apt-get update` leaves
  `apt-cache policy` looking unchanged;
* the two-origin table in `tests/fixtures/apt_policy_two_origins.txt` was captured from apt itself, with
  `Dir::State::lists` and `Dir::Etc::sourcelist` pointed at a scratch directory, so nothing on the box changed and no
  root was used.
"""
from __future__ import annotations

import os
import pathlib
import subprocess

from hub import builds, config, store

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "apt_policy_two_origins.txt"

#: Captured verbatim from 10.17.91.235 (26.04, `resolute`) on 2026-12-29, from
#: `bash ~/gui-testing/scripts/apt_branch.sh probe testing-cosmic-settings-pr2378 --packages cosmic-settings`.
MEASURED_PROBE = """CODENAME resolute
APT-MANAGE /usr/bin/apt-manage
VERSION apt-manage version: 2.2.2
VERBS add key list modify remove 
ADD-TERSE yes (-y is accepted by add here)
POPDEV-SHORTCUT /usr/lib/python3/dist-packages/repolib/shortcuts/popdev.py
-- configured popdev sources
SOURCE none
-- apt pins for staging branches (a popdev add writes one at priority 1002, above the archive's 1001)
PIN none
INSTALLED cosmic-settings 1.12.0~1798041764~26.04~93fdf5e
CANDIDATE cosmic-settings 1.12.0~1798041764~26.04~93fdf5e
BRANCH testing-cosmic-settings-pr2378 published-for-resolute http=200
"""

BRANCH = "testing-cosmic-settings-pr2378"
RELEASE_BUILD = "1.12.0~1798041764~26.04~93fdf5e"
BRANCH_BUILD = "1.12.0~1798469446~26.04~081599f"


def parsed():
    return store.parse_apt_policy(FIXTURE.read_text(encoding="utf-8"))


class TestTheVersionTable:
    def test_one_package_can_carry_two_builds_from_two_archives(self):
        block = parsed()["cosmic-settings"]
        assert [entry["version"] for entry in block["versions"]] == [BRANCH_BUILD, RELEASE_BUILD]
        assert block["versions"][1]["installed"] is True, "the `***` row is the installed one"
        assert block["versions"][0]["priority"] == 500 and block["versions"][1]["priority"] == 1001

    def test_each_version_keeps_the_archive_it_came_from(self):
        branch_row, release_row = parsed()["cosmic-settings"]["versions"]
        assert branch_row["origins"][0]["uri"].endswith(f"/staging/{BRANCH}")
        assert branch_row["origins"][0]["suite"] == "resolute/main"
        assert branch_row["origins"][0]["arch"] == "amd64"
        assert release_row["origins"][0]["uri"].endswith("/release")
        assert any(origin["uri"] == "/var/lib/dpkg/status" for origin in release_row["origins"]), \
            "the status file is an origin, and reading it as one keeps `not installed` separate from `not offered`"

    def test_a_table_that_does_not_match_leaves_the_list_empty_rather_than_guessed(self):
        """An unreadable shape is a refusal the caller can see, not a silent absence."""
        assert store.parse_apt_policy("cosmic-settings:\n  Installed: 1.0\n  garbled\n")["cosmic-settings"]["versions"] == []


class TestReadingABranchOffTheBox:
    def test_the_branchs_version_is_found_by_branch_not_by_position_in_the_table(self):
        assert store.branch_versions(parsed(), "cosmic-settings", BRANCH)[0]["version"] == BRANCH_BUILD

    def test_a_different_branch_names_nothing_instead_of_borrowing_the_closest_build(self):
        assert store.branch_versions(parsed(), "cosmic-settings", "some-other-branch") == []

    def test_the_reading_reports_which_archives_the_box_did_list(self):
        """So 'the branch offers nothing' and 'the branch was never added' stay two different facts."""
        reading = store.branch_reading(parsed(), "system76-power", BRANCH)
        assert reading["found"] is False
        assert reading["versions"] == []
        assert any(uri.endswith("/release") for uri in reading["origins"]), reading


class TestABranchDeclaredSideIsComparedAgainstTheBox:
    def test_a_branch_side_without_a_typed_version_takes_the_version_from_the_answer(self):
        result = builds.compare({"branch": BRANCH}, parsed(), subject="cosmic-settings")
        assert result["expected"]["version"] == BRANCH_BUILD, result
        assert "this box's own policy answer" in result["expected"]["version_source"]

    def test_the_box_running_the_release_build_is_a_mismatch_not_an_absence(self):
        result = builds.compare({"branch": BRANCH}, parsed(), subject="cosmic-settings")
        assert result["verdict"] == "mismatched"
        assert RELEASE_BUILD in result["detail"][0] and BRANCH_BUILD in result["detail"][0]

    def test_the_branch_build_installed_is_matched(self):
        collected = parsed()
        collected["cosmic-settings"]["installed"] = BRANCH_BUILD
        result = builds.compare({"branch": BRANCH}, collected, subject="cosmic-settings")
        assert result["verdict"] == "matched", result["detail"]

    def test_a_branch_the_box_has_never_read_is_unverifiable_and_says_what_it_sees(self):
        """The failure mode the user's correction is about: add without update looks exactly like this."""
        result = builds.compare({"branch": BRANCH}, parsed(), subject="system76-power")
        assert result["verdict"] == "unverifiable"
        joined = " ".join(result["detail"])
        assert "no row from it" in joined, joined
        assert "archives it does list" in joined and "/release" in joined, joined

    def test_a_declared_version_still_wins_over_a_branch_on_the_same_side(self):
        """A version is a claim about one build; a branch is a moving thing.  The stricter one is checked."""
        result = builds.compare({"branch": BRANCH, "version": RELEASE_BUILD}, parsed(), subject="cosmic-settings")
        assert result["verdict"] == "matched"
        assert "version_source" not in result["expected"]


class TestTheBranchNameIsCheckedBeforeItNamesSomeoneElsesArchive:
    def errors_for(self, value: str) -> list[str]:
        existing = {"defaults": {"targets": {"cosmic-settings": {"candidate": {}}}}}
        _saved, errors = config.validate({"targets.cosmic-settings.candidate.branch": value}, existing=existing)
        return errors

    def test_a_measured_branch_name_is_accepted(self):
        assert self.errors_for(BRANCH) == []

    def test_the_popdev_prefix_is_refused_because_the_hub_adds_it(self):
        """Storing `popdev:foo` would ask for /staging/popdev:foo, which is not an archive."""
        errors = self.errors_for(f"popdev:{BRANCH}")
        assert errors and "the hub adds the popdev: prefix" in errors[0], errors

    def test_a_slash_is_refused_the_way_repolib_refuses_it(self):
        """repolib's own validator rejects a `/` in a popdev shortcut; so does this field."""
        assert self.errors_for("two/segments")

    def test_the_published_alphabet_is_letters_digits_dot_and_dash(self):
        """Measured against all 278 branch names in the published index: nothing else appears in them."""
        for name in ("4gb-esp", "HEDT-model-update", "addp6", "cosmic-idle-debian", "sound"):
            assert self.errors_for(name) == [], name

    def test_the_declared_branch_reaches_the_declaration_the_worker_reads(self):
        document = {"defaults": {"targets": {"cosmic-settings": {"candidate": {}}}}}
        saved, errors = config.validate({"targets.cosmic-settings.candidate.branch": BRANCH}, existing=document)
        assert errors == []
        assert builds.declared(saved, "cosmic-settings", "candidate")["branch"] == BRANCH


class TestTheJobIdNamesTheBranchNotAnInventedVersion:
    def test_a_branch_side_gets_the_branch_in_its_identifier(self):
        document = {"defaults": {"targets": {"cosmic-settings": {"candidate": {"branch": BRANCH}}}}}
        slug = builds.job_slug(document, {"suite": "cosmic-settings", "build": "candidate",
                                          "host": "10.17.91.235"})
        assert slug == f"cosmic-settings-candidate-branch-{BRANCH}", slug
        assert RELEASE_BUILD not in slug, "the version is the box's to report, not the hub's to guess"


class TestTheSequenceIsWrittenDownInTheOrderThatWorks:
    def test_upgrade_comes_before_the_branch_is_added(self):
        """A branch is pinned above the release archive, so upgrading afterwards changes the wrong things."""
        lines = builds.branch_hint("cosmic-settings", BRANCH)
        assert "full-upgrade" in lines[0]
        assert any("apt-manage add -y popdev:" in line for line in lines[1:])
        upgrade = next(index for index, line in enumerate(lines) if "full-upgrade" in line)
        added = next(index for index, line in enumerate(lines) if "apt-manage add" in line)
        assert upgrade < added

    def test_the_update_that_reads_the_new_lists_comes_right_after_the_add(self):
        """The user's correction, pinned: `apt-manage add` writes files; `apt-get update` is what gives them versions."""
        lines = builds.branch_hint("cosmic-settings", BRANCH)
        added = next(index for index, line in enumerate(lines) if "apt-manage add" in line)
        updated = next(index for index, line in enumerate(lines[added + 1:], added + 1)
                       if line.strip().startswith("sudo apt-get update"))
        assert updated == added + 1, lines
        assert "no versions to show" in lines[updated]

    def test_the_version_installed_is_the_one_the_answer_shows_not_one_typed(self):
        lines = builds.branch_hint("cosmic-settings", BRANCH)
        install = next(line for line in lines if "apt-get install -y" in line)
        assert f"cosmic-settings=<the version that answer says comes from {BRANCH}>" in install


class TestTheProbeRecordKeepsAbsencesApartFromGaps:
    def test_a_measured_probe_answer_parses_into_facts(self):
        record = store.parse_branch_probe(MEASURED_PROBE)
        assert record["codename"] == "resolute"
        assert record["apt_manage"] == "/usr/bin/apt-manage"
        assert record["apt_manage_version"] == "apt-manage version: 2.2.2"
        assert record["verbs"] == ["add", "key", "list", "modify", "remove"]
        assert record["add_terse"] is True, "this apt-manage's add accepts -y: the non-interactive call is available"
        assert record["sources"] == [] and record["pins"] == [], "no branch configured, and no leftover pin"
        assert record["branch"] == BRANCH and record["branch_published"] is True
        assert record["branch_http"] == "200"

    def test_a_box_that_said_nothing_gives_no_invented_answers(self):
        record = store.parse_branch_probe("")
        assert "apt_manage" not in record, "absence of an answer is not an answer that the tool is missing"
        assert record["sources"] == [] and record["pins"] == []

    def test_a_box_without_apt_manage_says_so_and_the_record_keeps_it(self):
        record = store.parse_branch_probe("CODENAME jammy\nAPT-MANAGE missing\nSOURCE none\nPIN none\n")
        assert record["apt_manage"] is None


class TestThePrivilegedRungsActuallyRunTheirCommands:
    """The rung that had never run: `as_root` ate the first word of every command.

    Found by using it, on the 24.04 lab box, 2027-01-02, while trying to put a campaign's candidate build on the
    machine.  `apt_branch.sh add testing-cosmic-settings-pr2333 --packages cosmic-settings` answered:

        CMD apt-manage: add -y popdev:testing-cosmic-settings-pr2333
        /home/system76/gui-testing/scripts/apt_branch.sh: line 112: add: command not found
        ADD-REFUSED popdev:testing-cosmic-settings-pr2333 (rc=127). Nothing else was changed.

    `as_root` took its first argument as a label for the line it prints and ran the rest, so `as_root apt-manage add
    -y …` ran `add`, `as_root apt-get update` ran `update`, and the install and remove were broken the same way.  The
    probe subcommand never calls `as_root`, which is why every pin of this script passed: the read-only half was
    tested and the half that changes a machine was not.

    These pins run the script with `apt-manage`, `apt-get` and `sudo` replaced by recorder stubs on `PATH`, so the
    argv each real command would receive is what is asserted.  `add` and `install` cannot be driven this way - the
    script checks for `/usr/lib/python3/dist-packages/repolib/shortcuts/popdev.py`, a distro path that does not exist
    here - so they are covered by the last pin, which checks the helper's shape instead.
    """

    @staticmethod
    def bodies(sudo_asks: bool) -> dict[str, str]:
        """The recorder stubs, and a `sudo` that either grants passwordless access or demands a passphrase."""
        grant = ('if [[ "$1" == "-n" && "$2" == "true" ]]; then exit 0; fi\n'
                 'args=("$@"); [[ "${args[0]}" == "-n" ]] && args=("${args[@]:1}")\n'
                 'exec "${args[@]}"\n')
        demand = ('if [[ "$1" == "-n" && "$2" == "true" ]]; then exit 1; fi\n'
                  'if [[ "$1" == "-S" ]]; then\n'
                  '  read -r PASSPHRASE\n'
                  '  printf \'%s\\n\' "$PASSPHRASE" >> "$PASSPHRASE_FILE"\n'
                  '  args=("$@")\n'
                  '  if [[ "${args[1]}" == "-p" ]]; then args=("${args[@]:3}"); else args=("${args[@]:1}"); fi\n'
                  '  exec "${args[@]}"\n'
                  'fi\n'
                  'exit 9\n')
        return {
            "apt-manage": 'echo "apt-manage $*" >> "$GUI_TESTING_CALLS"\n'
                          'if [[ "$1" == "list" ]]; then echo popdev-testing-cosmic-settings-pr2333; fi\n'
                          'exit 0\n',
            "apt-get": 'echo "apt-get $*" >> "$GUI_TESTING_CALLS"\n'
                       'exit 0\n',
            "sudo": grant if not sudo_asks else demand,
        }

    def stubs(self, root: pathlib.Path, sudo_asks: bool = False) -> tuple[pathlib.Path, pathlib.Path]:
        bin_dir = root / "stub-bin"
        bin_dir.mkdir()
        calls = root / "calls.txt"
        for name, body in self.bodies(sudo_asks).items():
            path = bin_dir / name
            path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
            path.chmod(0o755)
        return bin_dir, calls

    def test_a_box_that_wants_a_passphrase_gets_the_one_on_stdin(self, tmp_path):
        """The other half of the same class of bug: the ladder decided it needed no password, forever.

        Measured on the 24.04 box, 2027-01-02, adding the campaign's staging branch:

            CMD: apt-manage add -y popdev:testing-cosmic-settings-pr2333
            REFUSED: sudo needs a password and none arrived on stdin
            ADD-REFUSED popdev:testing-cosmic-settings-pr2333 (rc=13). Nothing else was changed.

        The passphrase *was* on stdin.  `SUDO=(sudo -S -p \'\')` is four elements, and the guard read
        `if [[ "${#SUDO[@]}" -eq 3 ]]`, so the line was never consumed and `PW` stayed empty on every box that asks.
        """
        root = pathlib.Path(tmp_path)
        bin_dir, calls = self.stubs(root, sudo_asks=True)
        passphrase_file = root / "passphrase.txt"
        env = dict(os.environ, PATH=os.pathsep.join([str(bin_dir), os.environ["PATH"]]), ALLOW_DEV="1",
                   GUI_TESTING_CALLS=str(calls), PASSPHRASE_FILE=str(passphrase_file),
                   GUI_TESTING_SSH_PASSWORD="")
        done = subprocess.run(["bash", str(ROOT / "scripts" / "apt_branch.sh"), "remove",
                               "testing-cosmic-settings-pr2333"], env=env, input="the-lab-passphrase\n",
                              capture_output=True, text=True, timeout=180)
        assert "sudo needs a password" not in done.stderr, done.stderr[-300:]
        used = passphrase_file.read_text(encoding="utf-8").splitlines() if passphrase_file.exists() else []
        assert used and set(used) == {"the-lab-passphrase"}, \
            f"the passphrase on stdin never reached the privileged call: {used}"
        recorded = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        assert "apt-manage remove -y popdev-testing-cosmic-settings-pr2333" in recorded, recorded
        assert "the-lab-passphrase" not in done.stdout, \
            "the passphrase must not be echoed into the transcript a person reads"

    @staticmethod
    def stubborn_sudo(root: pathlib.Path) -> pathlib.Path:
        """A `sudo` that asks for a passphrase: `sudo -n true` fails, so the ladder has to use stdin."""
        bin_dir = root / "stub-bin"
        bin_dir.mkdir()
        body = ('if [[ "$1" == "-n" && "$2" == "true" ]]; then exit 1; fi\n'
                'if [[ "$1" == "-S" ]]; then read -r PASSPHRASE; printf "%s\\n" "$PASSPHRASE" >> "$PASSPHRASE_FILE";\n'
                '  args=("$@"); shift; [[ "${args[1]}" == "-p" ]] && args=("${args[@]:3}") || args=("${args[@]:1}")\n'
                '  exec "${args[@]}"\n'
                'fi\n'
                'exit 9\n')
        path = bin_dir / "sudo"
        path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return bin_dir

    def run(self, tmp_path, *args: str, sudo_asks: bool = False) -> tuple[subprocess.CompletedProcess, list[str]]:
        bin_dir, calls = self.stubs(pathlib.Path(tmp_path), sudo_asks=sudo_asks)
        env = dict(os.environ, PATH=os.pathsep.join([str(bin_dir), os.environ["PATH"]]),
                   ALLOW_DEV="1", GUI_TESTING_CALLS=str(calls))
        done = subprocess.run(["bash", str(ROOT / "scripts" / "apt_branch.sh"), *args], env=env, input="",
                              capture_output=True, text=True, timeout=180)
        lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return done, lines

    def test_removing_a_branch_removes_the_source_and_then_refreshes_the_lists(self, tmp_path):
        done, calls = self.run(tmp_path, "remove", "testing-cosmic-settings-pr2333")
        assert "command not found" not in done.stdout + done.stderr, \
            f"the first word of the command was eaten again: {done.stdout[-400:]}{done.stderr[-300:]}"
        assert "apt-manage remove -y popdev-testing-cosmic-settings-pr2333" in calls, calls
        assert "apt-get update" in calls, f"repolib took the pin file with the source; the lists still need it: {calls}"
        assert "REMOVED popdev-testing-cosmic-settings-pr2333" in done.stdout, done.stdout[-400:]
        assert "CMD: apt-manage remove -y popdev-testing-cosmic-settings-pr2333" in done.stdout, \
            "the record has to show the whole command a person would run by hand"

    def test_upgrading_refreshes_the_lists_before_the_upgrade(self, tmp_path):
        done, calls = self.run(tmp_path, "upgrade")
        assert "command not found" not in done.stdout + done.stderr, done.stderr[-300:]
        assert "apt-get update" in calls and "apt-get full-upgrade -y" in calls, calls
        assert calls.index("apt-get update") < calls.index("apt-get full-upgrade -y"), \
            f"the branch is pinned above the archive, so the order is the point: {calls}"

    def test_the_helper_no_treats_its_first_argument_as_a_label(self):
        """Covers `add` and `install`, which need a distro path this machine does not have."""
        text = (ROOT / "scripts" / "apt_branch.sh").read_text()
        body = text.split("as_root()", 1)[1].split("\n}", 1)[0]
        assert 'local label=' not in body and '"$1"; shift' not in body, \
            "as_root took its first argument as a label, which silently removed the command from every call"
        assert '"$@"' in body and '"${SUDO[@]}" "$@"' in body, body[:300]
        for call_site in ("as_root apt-manage add", "as_root apt-get update", "as_root apt-manage remove",
                          "as_root env DEBIAN_FRONTEND=noninteractive apt-get install"):
            assert call_site in text, f"{call_site!r} is how a rung states the command it runs"
