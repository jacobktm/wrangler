"""The hub asks a box how it is provisioned, and only acts on what the box said.

These pins never touch a box.  They pin the three properties that make the feature safe to have:

* **the answer is the box's, and it is kept dated.**  A machine fact with no timestamp is a claim: an overlay can
  be replaced underneath the hub, and that is exactly what a reprovision does.
* **the control appears only when the box offered it.**  A form on a plain install, or on a box the hub has never
  asked, would be the hub assuming a lab owner's image design - the thing this project's portability rule exists
  to prevent.
* **a reprovision refuses before it opens a connection.**  The gates are checked *before* any ssh, and the pins
  prove it by making every command path explode.
* **the control belongs to the machine, not to a run.**  Section 8 retired the dashboard and `/jobs`, so the pages
  these pins read are the box page, the campaigns home and History: the reprovision action lives on the box, and the
  run-level and campaign-level pages must not offer it.

The record fixtures are the shape `harness.provision.classify` returns for the answers measured on
`10.17.90.120` on 2026-12-29; `tests/test_provisioning_detection.py` pins that classifier against the box's
verbatim output, so these fixtures are not invented either.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from harness.provision import PLAN_KINDS
from hub import campaigns, worker
from hub.render import (PROVISION_PLAN_KINDS, box, boxes, campaign_page, campaigns_home, history,
                        run)
from hub.store import Store

#: The hub's own checklists.  The campaigns home reads them to work out what it is able to test, so a pin that left
#: them out would be rendering a hub with no checklist installed.
CHECKLISTS = pathlib.Path(__file__).resolve().parents[1] / "checklists"

OVERLAY = {
    "scheme": "immutable-overlay", "overlay": "test",
    "root": {"raw": "/dev/nvme0n1p2[/@overlay-test] btrfs / rw", "subvol": "/@overlay-test", "subvolid": "264",
             "fstype": "btrfs", "source": "/dev/nvme0n1p2[/@overlay-test]", "read_only": False},
    "cmdline": {"root": "UUID=cd5ac515", "rootflags": "subvol=@overlay-test"},
    "status": {"pool": "/pool", "running": "@overlay-test", "boot_default": "unset", "overlays": None,
               "overlays_note": "error: btrfs subvolume list failed: ERROR: can't perform the search: "
                                "Operation not permitted", "raw": ""},
    "overlays": None,
    "overlays_note": "error: btrfs subvolume list failed: ERROR: can't perform the search: Operation not permitted",
    "cli": {"path": "/usr/local/bin/immutable", "version": "immutable 0.1.0",
            "verbs": ["list", "list-names", "status", "create", "delete", "reset", "switch"]},
    "privileged": True, "reprovision": {"possible": True, "reasons": []},
}
PLAIN = {"scheme": "plain", "overlay": "", "root": {"subvol": "", "subvolid": "", "read_only": False},
         "cmdline": {}, "status": {}, "overlays": None, "overlays_note": "", "cli": {"verbs": []},
         "privileged": False,
         "reprovision": {"possible": False, "reasons": ["the box reports a plain root, so there is no overlay for "
                                                        "this hub to freshen",
                                                        "no `immutable` command on this box, so its overlay verbs "
                                                        "cannot be asked of it"]}}


def marked(*records: dict) -> str:
    """What the box prints: the record block, and the answers around it that contain braces."""
    parts = ["$ findmnt / -no SOURCE,FSTYPE,TARGET,OPTIONS",
             "  /dev/nvme0n1p2[/@overlay-test] btrfs / rw,compress=zstd:1,subvolid=264,subvol=/@overlay-test"]
    parts.append("##PROVISIONING-JSON-BEGIN")
    parts.append(json.dumps(records[0]))
    parts.append("##PROVISIONING-JSON-END")
    if len(records) > 1:
        parts.append("##PROVISIONING-PLAN-BEGIN")
        parts.append(json.dumps(records[1]))
        parts.append("##PROVISIONING-PLAN-END")
    return "\n".join(parts)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


class TestTheHubAsksItsBoxes:
    def test_the_marker_blocks_are_read_out_of_a_stream_full_of_braces(self):
        blocks = worker.parse_marked_json(marked(OVERLAY, {"kind": "reset", "refused": []}))
        assert blocks["PROVISIONING-JSON"]["overlay"] == "test"
        assert blocks["PROVISIONING-PLAN"]["kind"] == "reset"

    def test_a_block_that_is_not_json_is_reported_as_unreadable_not_missing(self):
        blocks = worker.parse_marked_json("##PROVISIONING-JSON-BEGIN\nPermission denied (publickey,password).\n"
                                          "##PROVISIONING-JSON-END\n")
        assert "_unreadable" in blocks["PROVISIONING-JSON"], "a silently absent record is the failure mode here"

    def test_a_box_the_hub_cannot_reach_gets_a_labeled_gap(self, store, monkeypatch):
        monkeypatch.setattr(worker, "remote_value", lambda *a, **k: {"value": "", "rc": 255,
                                                                    "error": "ssh: connect to host timed out"})
        record = worker.provisioning_record(store, "10.17.90.120")
        assert "_unreadable" in record and record["collected"], "the gap is dated too"
        assert "timed out" in store.provisioning("10.17.90.120")["_unreadable"], "the gap is kept, not dropped"

    def test_the_record_is_stored_dated_and_shows_on_the_box_page(self, store, monkeypatch):
        monkeypatch.setattr(worker, "remote_value", lambda *a, **k: {"value": marked(OVERLAY), "rc": 0,
                                                                    "error": ""})
        worker.provisioning_record(store, "10.17.90.120")
        stored = store.provisioning("10.17.90.120")
        assert stored["collected"], "an undated machine fact is a claim"
        assert stored["root"]["subvolid"] == "264"
        html = box(store, "10.17.90.120")
        assert "immutable-overlay" in html
        assert "Operation not permitted" in html, "the unreadable inventory is shown as unreadable"
        assert "not the same as having none" in html

    def test_the_form_appears_only_when_the_box_offered_the_action(self, store):
        store.save_provisioning("10.17.90.120", dict(OVERLAY, collected="2026-12-29T09:00:00+0000"))
        html = box(store, "10.17.90.120")
        assert 'action="/box/10.17.90.120/reprovision"' in html
        assert "name=confirm" in html, "a destructive action asks the name back"
        assert 'name=password type=password' in html, \
            "a box that asks for a passphrase has to be able to be given one, and not in a visible field"
        assert "never put in a command line" in html, "the page says where the passphrase goes"

    def test_the_page_says_how_this_box_grants_root(self, store):
        record = dict(OVERLAY, collected="2026-12-29T09:00:00+0000", privileged=False,
                      root_access={"mode": "passphrase-required",
                                   "note": "the box asks for a passphrase; the job supplies it on stdin"})
        store.save_provisioning("10.17.90.120", record)
        html = box(store, "10.17.90.120")
        assert "passphrase-required" in html and "supplies it on stdin" in html
        assert "yes" not in html.split("root for its overlay verbs")[1][:80], \
            "the page must not answer this with a bare yes/no that hides which route applies"


class TestHowTheJobAsksForRoot:
    """The box decides the route, because the box decides what `sudo` means.

    Measured here: an armed lab box grants the harness's helpers without granting `immutable`, so a blanket
    `sudo -n true` answer would have said "privileged" while the verb still needed a passphrase - and the other
    way round, a blanket "no" would have hidden an action the box actually performs passwordlessly.
    """

    def test_a_box_that_runs_the_verb_passwordlessly_gets_sudo_n(self):
        command, stdin = worker._privileged_command(["immutable", "switch", "@campaign"],
                                                    {"privileged": True}, {})
        assert command == "sudo -n immutable switch @campaign" and stdin == ""

    def test_a_box_that_asks_for_a_passphrase_gets_it_on_stdin_not_in_the_command(self):
        command, stdin = worker._privileged_command(["immutable", "create", "@base", "@campaign"],
                                                    {"privileged": False, "root_access": {"mode": "x"}},
                                                    {"GUI_TESTING_SSH_PASSWORD": "not-a-real-key"})
        assert command.startswith("sudo -S -p '' ") and "not-a-real-key" not in command, \
            "a passphrase in a command line sits in the box's process list for the whole plan"
        assert stdin == "not-a-real-key\n"

    def test_a_box_that_needs_a_passphrase_the_job_does_not_have_refuses(self):
        command, reason = worker._privileged_command(["immutable", "create", "@base", "@campaign"],
                                                     {"privileged": False,
                                                      "root_access": {"mode": "passphrase-required",
                                                                      "note": "the box asks"}}, {})
        assert command is None and "passphrase" in reason

    def test_quoting_is_the_box_argv_not_a_shell_string(self):
        """A name with a shell metacharacter in it stays an argument."""
        command, _ = worker._privileged_command(["immutable", "delete", "campaign; rm -rf /"],
                                                {"privileged": True}, {})
        assert command == "sudo -n immutable delete 'campaign; rm -rf /'"

    def test_a_refused_root_route_is_recorded_on_the_job(self, store, monkeypatch):
        record = dict(OVERLAY, privileged=False, root_access={"mode": "passphrase-required",
                                                              "note": "the box asks"})
        plan = {"kind": "fresh-overlay", "refused": [], "expected": {"overlay": "campaign-a"},
                "steps": [{"argv": ["immutable", "create", "campaign-a", "@base"], "purpose": "snapshot",
                        "runnable": True}]}
        answers = [marked(record), marked(record, plan)]
        calls = []

        def fake(*a, **k):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a verb ran without the passphrase the box asked for")))
        monkeypatch.setattr(worker, "reboot_box", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a reboot happened with no verb run")))
        outcome = worker.reprovision_box(
            store, {"id": "job-7", "kind": "reprovision", "host": "10.17.90.120", "plan": "fresh-overlay",
                    "overlay": "campaign-a", "source": "@base", "confirm": "campaign-a"}, env={})
        assert not outcome["ok"] and "carries none" in outcome["error"]
        assert store.job("job-7")["state"] == "failed"

    def test_a_plain_box_is_told_why_nothing_is_offered(self, store):
        store.save_provisioning("10.17.90.235", dict(PLAIN, collected="2026-12-29T09:00:00+0000"))
        html = box(store, "10.17.90.235")
        assert "Not offered for this box" in html and "plain root" in html
        assert "reprovision" not in html.split("Not offered")[1], "no form, not a greyed-out form"

    def test_a_box_the_hub_has_never_asked_is_offered_nothing(self, store):
        html = box(store, "10.17.90.235")
        assert "Not asked yet" in html and "reprovision" not in html.split("Not asked yet")[1].split("</p>")[0]

    def test_the_boxes_table_names_the_overlay_each_box_was_last_seen_in(self, store):
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "started": "2026-12-29T09:00:00+0000"})
        store.save_provisioning("10.17.90.120", dict(OVERLAY, collected="2026-12-29T09:30:00+0000"))
        html = boxes(store)
        assert "overlay it was last seen in" in html and ">test<" in html

    def test_the_plans_the_hub_offers_are_the_planner_plans(self):
        """A hub form offering a plan the planner does not know would be a 500 waiting to happen."""
        assert PROVISION_PLAN_KINDS == PLAN_KINDS, (f"hub offers {PROVISION_PLAN_KINDS}, the planner knows "
                                                    f"{PLAN_KINDS}")


class TestAReprovisionRefusesBeforeItTouchesAnything:
    """The gates run before any ssh.  Every command path in these pins explodes on purpose."""

    @pytest.fixture
    def no_commands(self, monkeypatch):
        def boom(*args, **kwargs):
            raise AssertionError("a reprovision reached a command: the gate let something through")

        monkeypatch.setattr(worker, "run_command", boom)
        monkeypatch.setattr(worker, "remote_value", boom)
        monkeypatch.setattr(worker, "reboot_box", boom)
        monkeypatch.setattr(worker, "wait_for_ssh", boom)
        monkeypatch.setattr(worker, "wait_for_session", boom)

    def job(self, **changes):
        base = {"id": "job-1", "state": "queued", "kind": "reprovision", "host": "10.17.90.120",
                "plan": "fresh-overlay", "overlay": "campaign-a", "source": "@base", "confirm": "campaign-a"}
        base.update(changes)
        return base

    def test_a_name_not_typed_back_stops_the_job_without_an_ssh_call(self, store, no_commands):
        outcome = worker.reprovision_box(store, self.job(confirm="campgn-a"))
        assert not outcome["ok"] and "not typed back" in outcome["error"]
        assert store.job("job-1")["state"] == "failed"

    def test_a_box_that_did_not_offer_the_action_stops_it(self, store, monkeypatch, no_commands):
        monkeypatch.setattr(worker, "remote_value", lambda *a, **k: {"value": marked(PLAIN), "rc": 0,
                                                                    "error": ""}, raising=True)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("overlay verbs ran on a plain install")), raising=True)
        outcome = worker.reprovision_box(store, self.job())
        assert not outcome["ok"] and "did not offer a reprovision" in outcome["error"]
        assert "plain root" in outcome["error"], "the box's own reasons are the job's reason"

    def test_a_plan_the_box_refuses_stops_it(self, store, monkeypatch):
        refused = {"kind": "reset", "name": "test", "refused": ["the box is running in 'test'"], "steps": [],
                   "expected": {"overlay": "test"}}
        answers = [marked(OVERLAY), marked(OVERLAY, refused)]
        calls = []

        def fake(*args, **kwargs):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a refused plan still ran a verb")))
        outcome = worker.reprovision_box(store, self.job(plan="reset", overlay="test", source="@base",
                                                        confirm="test"))
        assert not outcome["ok"] and "refused before anything ran" in outcome["error"]

    def test_a_successful_job_reports_the_subvolume_the_box_came_back_with(self, store, monkeypatch):
        after = json.loads(json.dumps(OVERLAY))
        after["overlay"] = "campaign-a"
        after["status"]["running"] = "@overlay-campaign-a"
        after["root"] = dict(after["root"], subvol="/@overlay-campaign-a", subvolid="291")
        answers = [marked(OVERLAY), marked(OVERLAY, {"kind": "fresh-overlay", "refused": [], "expected":
                                                     {"overlay": "campaign-a"},
                                                     "steps": [{"argv": ["immutable", "create", "campaign-a",
                                                                        "@base"], "purpose": "snapshot",
                                                               "runnable": True},
                                                               {"argv": ["immutable", "switch", "campaign-a"],
                                                                "purpose": "point the boot at it",
                                                                "runnable": True}]}),
                   marked(after)]
        calls = []

        def fake(*args, **kwargs):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: {"rc": 0, "output": "overlay created"})
        monkeypatch.setattr(worker, "reboot_box", lambda *a, **k: {"rc": 255, "tail": "", "note": "connection died"})
        monkeypatch.setattr(worker, "wait_for_ssh", lambda *a, **k: {"ok": True, "tries": 3, "note": "back"})
        monkeypatch.setattr(worker, "wait_for_session", lambda *a, **k: {"ok": True, "rc": 0, "tail": "session"})

        outcome = worker.reprovision_box(store, self.job())
        assert outcome["ok"], outcome
        job = store.job("job-1")
        assert job["state"] == "done"
        assert job["provisioning_changed"] == {"before_subvolid": "264", "after_subvolid": "291",
                                              "changed": True}, "the box's answer, not the exit code, is the result"
        assert "campaign-a" in job["note"]
        runs = [step for step in job["provisioning_steps"] if step["step"] == "run"]
        assert len(runs) == 2 and runs[0]["command"].startswith("sudo -n immutable create")

    def test_a_box_that_does_not_come_back_is_a_failure_a_person_can_act_on(self, store, monkeypatch):
        plan_doc = {"kind": "switch", "refused": [], "expected": {"overlay": "recovery"},
                    "steps": [{"argv": ["immutable", "switch", "recovery"], "purpose": "point the boot at it",
                               "runnable": True}]}
        answers = [marked(OVERLAY), marked(OVERLAY, plan_doc)]
        calls = []

        def fake(*args, **kwargs):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: {"rc": 0, "output": "default set"})
        monkeypatch.setattr(worker, "reboot_box", lambda *a, **k: {"rc": 255, "tail": "", "note": "connection died"})
        monkeypatch.setattr(worker, "wait_for_ssh", lambda *a, **k: {"ok": False, "tries": 9,
                                                                     "note": "ssh did not come back within 600s"})
        outcome = worker.reprovision_box(store, self.job(plan="switch", overlay="recovery", source="",
                                                        confirm="recovery"))
        assert not outcome["ok"] and "did not come back" in outcome["error"]
        assert "needs a person" in store.job("job-1")["note"]

    def test_a_step_the_box_did_not_mark_runnable_is_never_run(self, store, monkeypatch):
        """`runnable` is the box's judgement, and the hub reads it instead of re-deriving its own.

        The refused-plan bug measured on the box (`runnable: true` on a step the planner had refused) shows what
        two definitions of one rule do; this pins the consumer side, so a step that carries argv but was not
        offered is not executed, and neither is a `<placeholder>` the hub performs itself.
        """
        plan_doc = {"kind": "switch", "refused": [], "expected": {"overlay": "test"},
                    "steps": [{"argv": ["immutable", "delete", "recovery"], "purpose": "not offered",
                               "runnable": False},
                              {"argv": ["<reboot>"], "purpose": "the hub does this", "runnable": False}]}
        answers = [marked(OVERLAY), marked(OVERLAY, plan_doc)]
        calls = []

        def fake(*a, **k):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("a step the box did not offer was executed")))
        monkeypatch.setattr(worker, "reboot_box", lambda *a, **k: {"rc": 255, "tail": "", "note": "died"})
        monkeypatch.setattr(worker, "wait_for_ssh", lambda *a, **k: {"ok": True, "tries": 1, "note": "back"})
        monkeypatch.setattr(worker, "wait_for_session", lambda *a, **k: {"ok": True, "rc": 0, "tail": "session"})
        outcome = worker.reprovision_box(store, self.job(plan="switch", overlay="test", source="",
                                                        confirm="test"))
        assert outcome["ok"], outcome["error"]
        assert not [step for step in store.job("job-1")["provisioning_steps"] if step["step"] == "run"]


    def test_a_job_that_landed_on_the_wrong_overlay_fails_rather_than_passing(self, store, monkeypatch):
        after = json.loads(json.dumps(OVERLAY))
        after["overlay"] = "test"
        answers = [marked(OVERLAY), marked(OVERLAY, {"kind": "switch", "refused": [], "expected":
                                                     {"overlay": "recovery"},
                                                     "steps": [{"argv": ["immutable", "switch", "recovery"],
                                                                "purpose": "point the boot at it",
                                                                "runnable": True}]}),
                   marked(after)]
        calls = []

        def fake(*args, **kwargs):
            answer = answers[min(len(calls), len(answers) - 1)]
            calls.append(1)
            return {"value": answer, "rc": 0, "error": ""}

        monkeypatch.setattr(worker, "remote_value", fake)
        monkeypatch.setattr(worker, "run_command", lambda *a, **k: {"rc": 0, "output": "default set"})
        monkeypatch.setattr(worker, "reboot_box", lambda *a, **k: {"rc": 255, "tail": "", "note": "died"})
        monkeypatch.setattr(worker, "wait_for_ssh", lambda *a, **k: {"ok": True, "tries": 2, "note": "back"})
        monkeypatch.setattr(worker, "wait_for_session", lambda *a, **k: {"ok": True, "rc": 0, "tail": "session"})
        outcome = worker.reprovision_box(store, self.job(plan="switch", overlay="recovery", source="",
                                                        confirm="recovery"))
        assert not outcome["ok"] and "not the 'recovery' the plan asked for" in outcome["error"], \
            "`switch` exits 0 whether or not the next boot obeys it"


class TestRunsAndMachineChangesNameTheBox:
    def test_a_run_page_names_the_overlay_its_bundle_came_from(self, store):
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "started": "2026-12-29T09:00:00+0000",
                                              "provisioning": {"scheme": "immutable-overlay", "overlay": "test",
                                                               "subvol": "/@overlay-test", "subvolid": "264",
                                                               "tool": "immutable 0.1.0",
                                                               "collected": "2026-12-29T09:30:00+0000"}})
        html = run(store, "10.17.90.120", "r1")
        assert "machine it ran on" in html and "immutable-overlay / test" in html
        assert "Same machine as the previous run" in html or "first" in html

    def test_the_same_overlay_name_on_a_new_subvolume_is_called_out(self, store):
        for run_id, subvolid in (("r1", "264"), ("r2", "291")):
            store.save_run("10.17.90.120", run_id, {
                "host": "10.17.90.120", "run_id": run_id, "suite": "cosmic-settings", "run_status": "passed",
                "started": f"2026-12-29T0{int(run_id[1])}:00:00+0000",
                "provisioning": {"scheme": "immutable-overlay", "overlay": "test", "subvol": "/@overlay-test",
                                 "subvolid": subvolid, "tool": "immutable 0.1.0"}})
        html = run(store, "10.17.90.120", "r2")
        assert "Same overlay name, different subvolume" in html, "a freshened box is a different machine state"
        assert "freshened" in html

    def test_a_run_with_no_machine_record_says_that_instead_of_guessing(self, store):
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "started": "2026-12-29T09:00:00+0000"})
        html = run(store, "10.17.90.120", "r1")
        assert "not recorded: this run predates the hub asking" in html
        assert "no machine record" in html, "and the comparison note says the same"

    def test_a_reprovision_job_row_says_what_it_changed(self, store):
        """A machine change is reported where the machine is described.

        Section 8 retired `/jobs`: a job is either a campaign's activity or a box's request, and a reprovision
        changes a box, so its row now lives under "Requests for this box" on the box page - the same rows the
        campaign page prints, and the page about the machine whose subvolume moved.
        """
        store.create_job({"id": "job-9", "state": "done", "kind": "reprovision", "host": "10.17.90.120",
                          "plan": "fresh-overlay", "overlay": "campaign-a", "source": "@base",
                          "created": "2026-12-29T09:00:00+0000",
                          "provisioning_changed": {"before_subvolid": "264", "after_subvolid": "291",
                                                   "changed": True},
                          "note": "reprovisioned"})
        html = box(store, "10.17.90.120")
        assert "Requests for this box" in html
        assert "reprovision fresh-overlay" in html and "campaign-a" in html
        assert "264 → 291" in html, "the two subvolume ids the box reported, never the word 'succeeded'"
        assert "not a build claim" in html, "an overlay change is not a statement about a package build"
        ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                       suite="cosmic-settings")["id"]
        store.update_job("job-9", campaign=ident)
        claimed = campaign_page(store, ident, checklists=CHECKLISTS)
        assert "264 → 291" in claimed and "not a build claim" in claimed, \
            "the campaign that asked for the machine change reports it in the same words"

    def test_no_run_or_campaign_page_offers_reprovision(self, store):
        """The action belongs to a machine, so it lives on the machine's page - not on a list of runs.

        The dashboard this pin read is retired (section 8: the front door is the campaigns home), its run table lives
        on History, and a campaign page now prints job rows - so all three are checked.  A page whose rows are runs or
        jobs has heard no statement about the machine underneath them, and a reprovision reboots that machine.  The box
        page is checked in the same breath: a negative never paired with the page that does offer the control passes
        just as happily when the control goes missing altogether.
        """
        store.save_provisioning("10.17.90.120", dict(OVERLAY, collected="2026-12-29T09:00:00+0000"))
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "started": "2026-12-29T09:00:00+0000"})
        store.create_job({"id": "job-9", "state": "done", "kind": "reprovision", "host": "10.17.90.120",
                          "plan": "fresh-overlay", "overlay": "campaign-a", "source": "@base",
                          "created": "2026-12-29T09:00:00+0000"})
        ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                       suite="cosmic-settings")["id"]
        store.update_job("job-9", campaign=ident)
        for page in (campaigns_home(store, checklists=CHECKLISTS), history(store),
                     campaign_page(store, ident, checklists=CHECKLISTS)):
            assert "/reprovision" not in page
        assert 'action="/box/10.17.90.120/reprovision"' in box(store, "10.17.90.120"), \
            "the box that said it offers the verb is the page that offers the action"
