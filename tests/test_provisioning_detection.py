"""A box's provisioning state is asked, not assumed - and a reprovision plan refuses before it damages a lab.

These run offline: every fixture below is **verbatim output from `system76@10.17.90.120` on 2026-12-29**, captured
with `cat -A` so the indentation is the box's and not mine.  They are the guard for the two failure modes this
feature can produce:

* **guessing what a box is.**  The lab boxes run an `immutable` BTRFS overlay install; a random CI box does not.
  A hub that assumed the first would offer an action that cannot work, and worse, would report its failure as a
  box fault.
* **guessing what a box's tool accepts.**  The installed CLI is 0.1.0 and takes `create NAME [FROM]` positionally;
  the lab's reference man page is 0.5.0 and documents `create NAME --from SOURCE`.  A driver written from the
  documentation would have failed on the box it drives, mid-plan, with the box half-provisioned.

The dangerous state - freshening the overlay the box is standing in - is refused in the plan, before anything runs.
"""
from __future__ import annotations

from harness.provision import (build_command, classify, collect, name_is_safe, parse_cli_verbs, parse_usage,
                               plan, source_is_safe)

# ---------------------------------------------------------------------------------
# verbatim answers from 10.17.90.120, 2026-12-29
# ---------------------------------------------------------------------------------

ROOT_MOUNT = ("/dev/nvme0n1p2[/@overlay-test] btrfs  /      rw,noatime,compress=zstd:1,ssd,"
              "discard=async,space_cache=v2,subvolid=264,subvol=/@overlay-test")
CMDLINE = "root=UUID=cd5ac515-2826-4492-8f8e-a717efcf44e2\nrootflags=subvol=@overlay-test"
STATUS = ("Pool:        /pool\n"
          "Running:     @overlay-test\n"
          "Boot default:unset\n"
          "\n"
          "Overlays:\n"
          "error: btrfs subvolume list failed: ERROR: can't perform the search: Operation not permitted\n")
LIST_NAMES_DENIED = ("error: btrfs subvolume list failed: ERROR: can't perform the search: "
                     "Operation not permitted\n")
CLI_HELP = """Immutable Pop!_OS management

Usage: immutable <COMMAND>

Commands:
  list              List all overlays with sizes
  list-names        Print overlay names, one per line
  status            Show system status and boot config
  create            Create a new overlay from a source
  delete            Delete an overlay (if you are running in it, nothing is destroyed now: the delete runs at the next boot from a safe vantage, before any login session, and the machine comes back up in another overlay)
  reset             Reset an overlay from its source
  switch            Set the boot overlay
  rollback-kernel   Roll back an overlay to its previous kernel
  update-tools      Update the CLI, hooks, units and man page in place
  kernels           Inspect and manage the shared @kernels registry
  task              Manage deferred tasks (pending reboots)
  lock              Make @base read-only
  unlock            Make @base writable
  reset-recovery    Recreate recovery overlay from @base
  update-base       Update @base transactionally
  restore-base      Restore the previous base
  clean-boot        Reconcile boot entries/slots and reclaim unused kernel slots
  update-initramfs  Regenerate initramfs and refresh the kernel slot
  shell             Interactive shell in an overlay
  run               Run a command in an overlay
  ensure            Ensure all immutable system files are installed and up to date
  help              Print this message or the help of the given subcommand(s)

Options:
  -h, --help  Print help
"""
CREATE_HELP = """Create a new overlay from a source

Usage: immutable create <NAME> [FROM]

Arguments:
  <NAME>  
  [FROM]  

Options:
  -h, --help  Print help
"""
RESET_HELP = """Reset an overlay from its source

Usage: immutable reset [OPTIONS] <NAME>

Arguments:
  <NAME>  

Options:
      --from <FROM>  Source overlay (default: recovery for init, running overlay otherwise)
  -h, --help         Print help
"""
SWITCH_HELP = """Set the boot overlay

Usage: immutable switch [OPTIONS] <NAME>

Arguments:
  <NAME>  

Options:
      --once  Boot it exactly once via systemd-boot oneshot (default unchanged)
  -h, --help  Print help
"""

OVERLAY_ANSWERS = {
    "root_mount": ROOT_MOUNT,
    "kernel_cmdline": CMDLINE,
    "cli_path": "/usr/local/bin/immutable",
    "cli_version": "immutable 0.1.0",
    "cli_help": CLI_HELP,
    "status": STATUS,
    "list_names": LIST_NAMES_DENIED,
    "privilege": "sudo: a password is required\nUNPRIVILEGED",
}


class TestWhatABoxIs:
    """The scheme comes from the mount, which needs no privilege; the rest is recorded as known or unknown."""

    def test_the_measured_box_reads_as_an_immutable_overlay_install(self):
        record = classify(OVERLAY_ANSWERS)
        assert record["scheme"] == "immutable-overlay"
        assert record["overlay"] == "test", "the running overlay's own name, from the CLI's answer"

    def test_the_root_subvolume_and_its_id_are_kept(self):
        record = classify(OVERLAY_ANSWERS)
        assert record["root"]["subvol"] == "/@overlay-test"
        assert record["root"]["subvolid"] == "264", ("a freshened overlay is a NEW subvolume: the id is what "
                                                     "proves the box changed underneath a campaign")
        assert record["cmdline"]["rootflags"] == "subvol=@overlay-test"

    def test_the_three_status_answers_survive_the_unprivileged_run(self):
        status = classify(OVERLAY_ANSWERS)["status"]
        assert status["pool"] == "/pool" and status["running"] == "@overlay-test"
        assert status["boot_default"] == "unset", "an unset default is a fact, not a blank"

    def test_an_unreadable_inventory_is_never_reported_as_no_overlays(self):
        record = classify(OVERLAY_ANSWERS)
        assert record["overlays"] is None, "`[]` would claim the box has no overlays"
        assert "Operation not permitted" in record["overlays_note"], "the CLI's own reason travels with the gap"

    def test_a_readable_inventory_is_kept_as_a_list(self):
        answers = dict(OVERLAY_ANSWERS, list_names="base\ninit\nrecovery\ntest\n",
                       status=STATUS.replace("error: btrfs subvolume list failed: ERROR: can't perform the "
                                             "search: Operation not permitted", "init  4.2G  mounted"))
        record = classify(answers)
        assert record["overlays"] == ["base", "init", "recovery", "test"]
        assert record["overlays_note"] == ""

    def test_a_plain_install_reads_as_plain(self):
        answers = dict(OVERLAY_ANSWERS, root_mount="/dev/sda2 ext4 / rw,relatime", kernel_cmdline="root=/dev/sda2",
                       cli_path="NONE", cli_help="", status="", list_names="")
        record = classify(answers)
        assert record["scheme"] == "plain"
        assert record["reprovision"]["possible"] is False
        joined = " ".join(record["reprovision"]["reasons"])
        assert "plain" in joined and "immutable" in joined, "the refusal names both reasons it cannot do this here"

    def test_a_box_whose_verbs_need_a_passphrase_still_offers_the_action_and_says_why(self):
        """Root is not a gate on *offering*: a hub job carries a passphrase and feeds it to `sudo -S` on stdin."""
        record = classify(OVERLAY_ANSWERS)
        assert record["privileged"] is False
        assert record["root_access"]["mode"] == "passphrase-required"
        assert "stdin" in record["root_access"]["note"]
        assert record["reprovision"]["possible"] is True, record["reprovision"]["reasons"]

    def test_a_box_that_runs_the_verb_passwordlessly_is_recorded_as_doing_that(self):
        answers = dict(OVERLAY_ANSWERS, privilege="PRIVILEGED",
                       privilege_verb="Pool:        /pool\nRunning:     @overlay-test")
        record = classify(answers)
        assert record["privileged"] is True
        assert record["root_access"]["mode"] == "passwordless"

    def test_a_grant_that_covers_other_commands_but_not_the_verb_is_named_as_such(self):
        """The armed lab box grants the harness's own helpers without granting `immutable`: one `sudo -n true`
        probe would have called that box unprivileged and hidden the action."""
        answers = dict(OVERLAY_ANSWERS, privilege="PRIVILEGED",
                       privilege_verb="sudo: a password is required")
        record = classify(answers)
        assert record["privileged"] is False
        assert record["root_access"]["mode"] == "passwordless-for-other-commands"
        assert "command-specific" in record["root_access"]["note"]

    def test_a_box_without_the_cli_is_refused_by_name(self):
        answers = dict(OVERLAY_ANSWERS, cli_path="NONE", cli_help="")
        record = classify(answers)
        assert any("no `immutable` command" in reason for reason in record["reprovision"]["reasons"])

    def test_a_box_with_the_tool_but_no_known_verb_is_not_offered_the_action(self):
        answers = dict(OVERLAY_ANSWERS, privilege="PRIVILEGED",
                       cli_help="Immutable Pop!_OS management\n\nUsage: immutable <COMMAND>\n\nOptions:\n  -h, "
                                "--help  Print help\n")
        record = classify(answers)
        assert record["reprovision"]["possible"] is False
        assert any("verbs this hub knows how to plan" in reason for reason in record["reprovision"]["reasons"])

    def test_the_installed_verb_list_is_read_from_the_box_not_from_a_man_page(self):
        verbs = parse_cli_verbs(CLI_HELP)
        assert {"create", "switch", "reset", "delete", "status"} <= set(verbs)
        assert "list-names" in verbs, "a hyphenated verb is still a verb"
        assert "Options:" not in verbs and "-h" not in verbs, "the block ends at the next section heading"

    def test_collect_keeps_the_questions_it_asked_and_their_exit_statuses(self):
        seen: list[str] = []
        markers = {"findmnt": "root_mount", "/proc/cmdline": "kernel_cmdline", "command -v": "cli_path",
                   "--version": "cli_version", "immutable status": "status", "list-names": "list_names",
                   "sudo -n": "privilege", "immutable --help": "cli_help"}

        def run(command: str) -> tuple[int, str]:
            seen.append(command)
            for marker, key in markers.items():
                if marker in command:
                    answer = OVERLAY_ANSWERS.get(key, "")
                    return (1, answer) if key == "list_names" else (0, answer)
            return 127, ""

        record = collect(run)
        assert record["scheme"] == "immutable-overlay"
        assert all(step["command"] for step in record["steps"])
        assert any(step["rc"] == 1 for step in record["steps"]), "the denied inventory stays a failed step"
        assert len(seen) == len(record["steps"]), "every question asked is a question recorded"


class TestTheGrammarComesFromTheBox:
    """`create` takes the source positionally on 0.1.0; `reset` takes it as `--from`.  Parsed, not remembered."""

    def test_create_grammar_on_this_box(self):
        usage = parse_usage(CREATE_HELP)
        assert usage["usage"] == "Usage: immutable create <NAME> [FROM]"
        assert usage["has_from_flag"] is False
        assert usage["positionals"] == ["<NAME>", "[FROM]"]

    def test_reset_grammar_on_this_box(self):
        usage = parse_usage(RESET_HELP)
        assert usage["has_from_flag"] is True
        assert usage["positionals"] == ["<NAME>"], "[OPTIONS] is not a positional"

    def test_a_source_on_create_is_positional_here_and_a_flag_on_reset(self):
        """The order comes from this box's usage line, which puts `[FROM]` **after** `<NAME>`.

        Rewritten 2026-12-29 after running a plan on `10.17.90.120`: the first planner built `create @base
        campaign-a`, i.e. an overlay *named* `@base` snapshotted from a source that does not exist yet, because it
        remembered the man page's order instead of filling this CLI's slots.  The box's answer is the fixture
        above; this line is what that answer means.
        """
        create, why = build_command("create", "campaign-a", source="@base", usage=parse_usage(CREATE_HELP))
        assert create == ["immutable", "create", "campaign-a", "@base"], why
        reset, why = build_command("reset", "campaign-a", source="@base", usage=parse_usage(RESET_HELP))
        assert reset == ["immutable", "reset", "--from", "@base", "campaign-a"], why

    def test_a_newer_cli_that_wants_from_gets_from(self):
        newer = {"usage": "Usage: immutable create <NAME> [--from <SOURCE>]", "options": ["--from"],
                 "positionals": ["<NAME>"], "has_from_flag": True}
        argv, why = build_command("create", "campaign-a", source="@base", usage=newer)
        assert argv == ["immutable", "create", "--from", "@base", "campaign-a"], why

    def test_guessing_the_grammar_is_said_out_loud_rather_than_guessed(self):
        argv, why = build_command("create", "campaign-a", source="@base", usage=None)
        assert argv == [], "an unread grammar is not built"
        assert any("not read" in reason for reason in why)

    def test_switch_once_is_refused_when_this_cli_does_not_offer_it(self):
        _, why = build_command("switch", "campaign-a", once=True, usage={"usage": "Usage: immutable switch <NAME>",
                                                                        "options": [], "positionals": ["<NAME>"],
                                                                        "has_from_flag": False})
        assert any("--once" in reason for reason in why)
        assert build_command("switch", "campaign-a", once=True, usage=parse_usage(SWITCH_HELP))[0] == \
            ["immutable", "switch", "--once", "campaign-a"]

    def test_a_usage_line_with_a_slot_this_hub_cannot_fill_is_refused(self):
        """An argument the usage line asks for and the planner has no value for is a refusal, not a guess."""
        usage = {"usage": "Usage: immutable create <NAME> [FROM] [PARTITION]", "options": [],
                 "positionals": ["<NAME>", "[FROM]", "[PARTITION]"], "has_from_flag": False}
        argv, why = build_command("create", "campaign-a", source="@base", usage=usage)
        assert argv == [] and any("PARTITION" in reason for reason in why)

    def test_a_required_positional_source_that_was_not_named_is_refused(self):
        usage = {"usage": "Usage: immutable create <NAME> <FROM>", "options": [],
                 "positionals": ["<NAME>", "<FROM>"], "has_from_flag": False}
        argv, why = build_command("create", "campaign-a", source="", usage=usage)
        assert argv == [] and any("requires a source" in reason for reason in why)

    def test_switch_puts_the_name_in_the_slot_and_the_flag_before_it(self):
        argv, why = build_command("switch", "campaign-a", usage=parse_usage(SWITCH_HELP))
        assert argv == ["immutable", "switch", "campaign-a"], why
        argv, why = build_command("switch", "campaign-a", once=True, usage=parse_usage(SWITCH_HELP))
        assert argv == ["immutable", "switch", "--once", "campaign-a"], why

    def test_the_name_length_limit_is_the_tools_own(self):
        assert name_is_safe("campaign-a") and name_is_safe("x" * 64), "64 characters is inside the limit"
        assert not name_is_safe("x" * 65), "and the limit is a limit, not decoration"

    def test_a_name_that_could_smuggle_an_argument_is_refused(self):
        for bad in ("test; reboot", "--reboot", "", "a b", "$(id)", "x" * 65):
            assert not name_is_safe(bad), bad
            argv, why = build_command("switch", bad, usage=parse_usage(SWITCH_HELP))
            assert argv == [], f"{bad!r} must never reach a remote shell"
            assert any("overlay name" in reason for reason in why)

    def test_a_source_that_is_not_one_of_the_tools_three_forms_is_refused(self):
        for bad in ("@base/../init", "base old", "$(id)", ""):
            assert not source_is_safe(bad), bad
        for good in ("@base", "@overlay-recovery", "recovery", "init", "campaign-a"):
            assert source_is_safe(good), good


class TestAPlanIsADocumentSomeoneCanRefuse:
    """A plan is argv, purpose, verification and refusals - and nothing runs until the refusals are empty."""

    def test_a_fresh_overlay_plan_creates_switches_reboots_and_asks_again(self):
        made = plan("fresh-overlay", name="campaign-a", source="@base", running="@overlay-test",
                    usages={"create": parse_usage(CREATE_HELP), "switch": parse_usage(SWITCH_HELP)})
        assert made["refused"] == [], made["refused"]
        assert [step["argv"] for step in made["steps"]][:2] == [["immutable", "create", "campaign-a", "@base"],
                                                                ["immutable", "switch", "campaign-a"]]
        assert "<reboot>" in [step["argv"][0] for step in made["steps"]]
        assert "<re-collect>" in [step["argv"][0] for step in made["steps"]], \
            "the plan is not finished until the box has been asked again"
        assert made["expected"]["overlay"] == "campaign-a"

    def test_freshening_the_overlay_the_box_is_standing_in_is_refused(self):
        refused = plan("reset", name="test", source="@base", running="@overlay-test",
                       usages={"reset": parse_usage(RESET_HELP)})
        assert refused["refused"] and "running in" in " ".join(refused["refused"])
        assert all(step["argv"] == [] or step["argv"][0].startswith("<") for step in refused["steps"])

    def test_a_refused_plan_marks_no_step_runnable_and_keeps_the_withheld_argv_visible(self):
        """Measured on the box: this plan came back with `runnable: true` on a step it had refused.

        The blanking and the flag were computed in the wrong order, so a caller that trusted `runnable` (which is
        exactly what a hub job would naturally read) would have run a refused plan's command.  A refused plan now
        has no runnable step at all, and what it *would* have run is kept under `withheld` so the page can name the
        command it declined to run.
        """
        refused = plan("reset", name="test", source="@base", running="@overlay-test",
                       usages={"reset": parse_usage(RESET_HELP)})
        for step in refused["steps"]:
            assert step["runnable"] is False, f"{step['purpose']!r} would be runnable in a refused plan"
            assert step["argv"] == [], f"{step['purpose']!r} still carries argv in a refused plan"
        assert refused["steps"][0]["withheld"] == ["immutable", "reset", "--from", "@base", "test"]

    def test_an_accepted_plan_marks_real_commands_runnable_and_placeholders_not(self):
        made = plan("fresh-overlay", name="campaign-a", source="@base", running="@overlay-test",
                    usages={"create": parse_usage(CREATE_HELP), "switch": parse_usage(SWITCH_HELP)})
        assert [step["argv"] for step in made["steps"] if step["runnable"]] == \
            [["immutable", "create", "campaign-a", "@base"], ["immutable", "switch", "campaign-a"]]
        assert all(str(step["argv"][0]).startswith("<") for step in made["steps"] if not step["runnable"])

    def test_the_documented_init_case_is_allowed_and_named_as_such(self):
        made = plan("reset", name="init", source="@base", running="@overlay-init",
                    usages={"reset": parse_usage(RESET_HELP)})
        assert made["refused"] == [], made["refused"]
        assert made["steps"][0]["argv"] == ["immutable", "reset", "--from", "@base", "init"]
        assert "initrd" in made["steps"][0]["purpose"]

    def test_reset_without_a_source_is_refused_because_the_default_is_the_running_overlay(self):
        """Measured 2026-12-27: `reset` without `--from` freshens an overlay onto itself."""
        refused = plan("reset", name="campaign-a", running="@overlay-test", usages={"reset": parse_usage(RESET_HELP)})
        assert any("running" in reason and "freshens a box onto itself" in reason for reason in refused["refused"])

    def test_an_unknown_kind_is_refused_with_the_kinds_that_exist(self):
        refused = plan("nuke", name="campaign-a")
        assert refused["steps"] == []
        assert "fresh-overlay" in refused["refused"][0] and "switch" in refused["refused"][0]

    def test_a_plan_onto_a_box_whose_grammar_is_unknown_is_not_built_silently(self):
        made = plan("fresh-overlay", name="campaign-a", source="@base", running="@overlay-test", usages={})
        assert made["refused"], "no `--help` read means the source form is a guess, and a guess is a refusal"
