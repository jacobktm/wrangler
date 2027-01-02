"""The branch flow asks the box before it changes the box.

`hub/worker.py:enable_branch` is the live path for a side declared by **branch**: it adds a Pop staging branch's
archive with `apt-manage`, reads apt's lists, reads the box's own `apt-cache policy` answer, and installs that exact
version.  Its first rung is `apt_branch.sh full-upgrade`, which **reboots the box**.

What it did not do was ask the box anything.  `worker.branch_probe` - which runs `apt_branch.sh probe`, read-only and
without root, and whose parser, key list and protocol gate all already exist - had no caller anywhere (issue #11).  So
the two situations that make a branch run impossible were discovered after the machine had already been changed:

* a box with no `apt-manage` at all, found two rungs deep when `apt-manage add` was finally reached;
* a staging branch that publishes no archive for this box's release, found as an apt error after an upgrade and a
  reboot.

Both are facts about the lab, and the box can say them in one read-only call.  These pins drive that call through a
stubbed `run_command` - no ssh, no box - and hold three things: the probe is the **first** thing asked, a refusal that
comes from it changes nothing on the box, and the refusal quotes the box's answer rather than the hub's guess.

The fixture probe answers are built from `hub/store.parse_branch_probe`'s documented keys, and they say they are
fixtures.  What the lab's boxes actually answer is a separate measurement, and these pins do not claim it.
"""
from __future__ import annotations

import pytest

from hub import worker
from hub.store import Store

SUITE = "cosmic-settings"
SUBJECT = "cosmic-settings"
HOST = "10.0.0.9"
BRANCH = "not-a-real-branch-pr2378"


def branch_store(tmp_path) -> Store:
    """A hub that declares a branch on the candidate side, which is the only shape this path serves."""
    store = Store(str(tmp_path / "store"))
    store.save_config({"defaults": {"targets": {SUITE: {"candidate": {"branch": BRANCH}}}}})
    return store


class ScriptedSsh:
    """`worker.run_command` replaced by a scripted answer table, recording every command it was given.

    Keyed on a substring of the remote command, because that is how the flow is read on a page: which rung ran.  The
    probe answer is the interesting one, and it is written in the protocol's own `KEY value` lines so the parser under
    test is the real one.
    """

    def __init__(self, answers: dict[str, dict]) -> None:
        self.answers = answers
        self.seen: list[str] = []

    def __call__(self, argv: list[str], **_kwargs) -> dict:
        command = " ".join(str(part) for part in argv)
        self.seen.append(command)
        for needle, answer in self.answers.items():
            if needle in command:
                return {"rc": answer.get("rc", 0), "output": answer.get("output", "")}
        return {"rc": 0, "output": ""}

    def ran(self, needle: str) -> bool:
        return any(needle in command for command in self.seen)


PROBE_CAPABLE = "\n".join([
    "CODENAME noble",
    "APT-MANAGE /usr/bin/apt-manage",
    "VERSION 2.2.0",
    "VERBS add remove list",
    "ADD-TERSE yes",
    "POPDEV-SHORTCUT popdev:",
    "SOURCE none",
    "PIN none",
    "INSTALLED cosmic-settings 1.12.0~1797612346~24.04~966416c",
    "CANDIDATE cosmic-settings 1.12.0~1797612346~24.04~966416c",
    f"BRANCH {BRANCH} http=200",
])

PROBE_NO_TOOL = "\n".join(["CODENAME noble", "APT-MANAGE missing", "SOURCE none", "PIN none"])

PROBE_WRONG_RELEASE = "\n".join([
    "CODENAME resolute", "APT-MANAGE /usr/bin/apt-manage", "VERSION 2.2.0", "VERBS add remove list",
    "ADD-TERSE yes", "POPDEV-SHORTCUT popdev:", "SOURCE none", "PIN none",
    f"BRANCH-ABSENT {BRANCH}",
])


def job(store: Store) -> dict:
    record = {"id": "job-branch-flow-1", "host": HOST, "suite": SUITE, "build": "candidate"}
    store.create_job(record)
    return store.job(record["id"])


def run(tmp_path, answers: dict[str, dict]) -> tuple[dict, ScriptedSsh, Store]:
    """`enable_branch` against a scripted box, with the module's ssh seam put back afterwards.

    The `full-upgrade` rung is scripted to refuse (rc 19) unless a caller overrides it.  That is not decoration: the
    rung after a successful upgrade is `reboot_box` followed by `wait_for_ssh` and `wait_for_session`, which on a real
    box is a half-hour of waiting, and an offline pin must never start it.  Refusing the rung stops the flow at a
    recorded place while still proving the rung was reached.
    """
    store = branch_store(tmp_path)
    ssh = ScriptedSsh({"apt_branch.sh upgrade": {"rc": 19}, **answers})
    original = worker.run_command
    worker.run_command = ssh
    try:
        outcome = worker.enable_branch(store, job(store), host=HOST, user="tester", suite=SUITE, side="candidate",
                                       env={"GUI_TESTING_SSH_PASSWORD": "not-a-real-password"})
    finally:
        worker.run_command = original
    return outcome, ssh, store


class TestTheBoxIsAskedFirst:
    def test_the_probe_is_the_first_thing_the_box_is_asked(self, tmp_path):
        _, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_CAPABLE}})
        assert ssh.seen, "nothing was asked of the box at all"
        assert "apt_branch.sh probe" in ssh.seen[0], ssh.seen[0]
        assert "full-upgrade" not in ssh.seen[0], "the upgrade reboot came first, which is what this change is about"

    def test_the_probe_answer_is_recorded_on_the_job(self, tmp_path):
        _, _, store = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_CAPABLE}})
        recorded = store.job("job-branch-flow-1").get("branch_probe") or {}
        assert recorded.get("codename") == "noble", recorded
        assert recorded.get("apt_manage") == "/usr/bin/apt-manage", recorded
        assert recorded.get("branch_published") is True, recorded
        assert recorded.get("read_only") is None, "the record is the probe's answer, not a step entry"

    def test_the_probe_is_marked_read_only_where_the_steps_are_listed(self, tmp_path):
        """A page lists these steps in order, so a reader has to be able to tell a question from a change."""
        outcome, _, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_CAPABLE}})
        probe_steps = [entry for entry in outcome["steps"] if entry["step"] == "probe"]
        assert len(probe_steps) == 1 and probe_steps[0].get("read_only") is True, outcome["steps"][:2]
        assert any(not entry.get("read_only") for entry in outcome["steps"]), \
            "the mutating rungs have to stay distinguishable from the read-only one"


class TestWhatTheProbeCanRefuse:
    def test_a_box_without_the_tool_is_refused_before_anything_is_changed(self, tmp_path):
        outcome, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_NO_TOOL}})
        assert outcome["ok"] is False and outcome["rc"] == 13, outcome
        assert "no apt-manage" in outcome["note"], outcome["note"]
        assert not ssh.ran("full-upgrade"), "the refusal has to come before the rung that reboots the box"
        assert not ssh.ran("apt-manage add"), outcome

    def test_the_refusal_says_what_the_box_would_need(self, tmp_path):
        """`builds.branch_hint` existed with no caller (issue #11): this is the moment its lines are worth."""
        outcome, _, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_NO_TOOL}})
        assert BRANCH in outcome["note"], outcome["note"]
        assert "noble" in outcome["note"], \
            f"the box's release has to be in the remedy, because the lines differ by release: {outcome['note']}"

    def test_a_branch_that_does_not_publish_this_release_is_refused_by_the_boxes_words(self, tmp_path):
        outcome, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_WRONG_RELEASE}})
        assert outcome["ok"] is False and outcome["rc"] == 12, outcome
        assert "no staging archive publishing branch" in outcome["note"], outcome["note"]
        assert "resolute" in outcome["note"], outcome["note"]
        assert not ssh.ran("full-upgrade"), outcome
        assert "Ask for this side as a version" in outcome["note"], \
            "the refusal has to name the thing that would work"

    def test_a_box_running_an_older_copy_of_the_project_is_told_to_redeploy(self, tmp_path):
        """rc 127 is the box not having `apt_branch.sh` at all, which is a deploy fact, not a lab limit."""
        outcome, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"rc": 127, "output": "bash: no such file"}})
        assert outcome["ok"] is False and outcome["rc"] == 127, outcome
        assert "redeploy" in outcome["note"], outcome["note"]
        assert not ssh.ran("full-upgrade"), outcome

    def test_a_capable_box_is_not_blocked_by_the_probe(self, tmp_path):
        """The control: without it, every refusal above could pass because the flow simply stopped working.

        The scripted box refuses the `full-upgrade` rung (rc 19), which is the first rung that would change the
        machine, so the flow stops there instead of driving the real reboot-and-wait path - which is a 30-minute ssh
        wait, not something an offline pin should ever start.  What is pinned is that the probe did not stop it: the
        mutating rung was reached.
        """
        outcome, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_CAPABLE},
                                         "apt_branch.sh upgrade": {"rc": 19}})
        assert ssh.ran("full-upgrade") or ssh.ran("apt_branch.sh upgrade"), ssh.seen
        assert outcome["steps"][0]["step"] == "probe", outcome["steps"][:2]
        assert outcome["ok"] is False and "refused the full-upgrade" in outcome["note"], outcome["note"]
        assert not ssh.ran("apt_branch.sh install"), "the refusal came before the install, as it should"


class TestWhatWasAskedIsTheAnswer:
    def test_the_probe_command_names_the_declared_branch_and_the_packages_it_asks_about(self, tmp_path):
        _, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": PROBE_CAPABLE}})
        assert f"probe {BRANCH}" in ssh.seen[0], ssh.seen[0]
        assert SUBJECT in ssh.seen[0], ssh.seen[0]

    def test_a_probe_that_answered_nothing_about_apt_manage_is_not_read_as_a_missing_tool(self, tmp_path):
        """The parser's own rule, re-pinned at the caller: a box that did not answer is not a box that answered "no"."""
        outcome, ssh, _ = run(tmp_path, {"apt_branch.sh probe": {"output": "CODENAME noble\nSOURCE none\nPIN none"},
                                         "apt_branch.sh upgrade": {"rc": 19}})
        assert "APT-MANAGE" not in ssh.answers["apt_branch.sh probe"]["output"], "the fixture must stay a fixture"
        # The key is absent, so the hub does not claim the tool is missing; it goes on, and the rung that would have
        # used it is where the honest failure appears.  (The upgrade is scripted to refuse so this pin never starts the
        # real reboot-and-wait path.)
        assert ssh.ran("apt_branch.sh upgrade"), outcome
        assert "apt-manage" not in outcome.get("note", ""), outcome
