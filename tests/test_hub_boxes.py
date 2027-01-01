"""Adding a box: one form, a password used once, and a named state whatever happens.

Section 5.1 of the redesign, and acceptance criterion 2: "Adding a box is one form (IP, username, password) and ends
with the box listed by model in a named state, including on failure."

The box is a fake.  Every ssh and deploy call goes through the injected `run`, which answers like a process does - a
return code and text - and records what it was asked, which is how these pins check the things no live box could be
trusted to demonstrate: that the password never reached a command line, that it never reached the store, and that a
failure left a row with a name on it rather than no row at all.
"""
from __future__ import annotations

import json
import pathlib
import tempfile

from hub import boxes, render, vocabulary as words
from hub.store import Store

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
HOST = "10.17.91.235"
USER = "system76"
PASSWORD = "not-a-real-passphrase-00000000"

#: What a box answers to the machine question, in the shape `hub.store.parse_machine_facts` reads.
MODEL_ANSWER = ("model=oryp14\nproduct=Darter Pro\nvendor=System76\nhostname=lab-box\n"
                "os=Pop!_OS 26.04 noble\n")


class Recorder:
    """A box, as scripted answers, plus what the hub actually asked.

    Answers are matched by a substring of the command line, and each match is consumed in order: the key probe, the
    key install and the probe-after-install all look alike, and what separates them is *when* they were asked.  The
    last answer for a mark repeats, so a script need not spell out every later call.
    """

    def __init__(self, answers: dict[str, dict | list[dict]]):
        self.answers = {mark: (value if isinstance(value, list) else [value]) for mark, value in answers.items()}
        self.calls: list[dict] = []

    def __call__(self, argv: list[str], **kwargs) -> dict:
        joined = " ".join(str(part) for part in argv)
        argv_out = [str(part) for part in argv]
        self.calls.append({"argv": argv_out, "kwargs": kwargs})
        for mark, scripted in self.answers.items():
            if mark in joined:
                answer = scripted.pop(0) if len(scripted) > 1 else scripted[0]
                return {"argv": argv_out, "rc": answer.get("rc", 0), "output": answer.get("output", "")}
        return {"argv": argv_out, "rc": 0, "output": ""}

    def env_for(self, mark: str) -> dict:
        """The environment of the first call whose command line contains `mark`."""
        for call in self.calls:
            if mark in " ".join(call["argv"]):
                return call["kwargs"].get("env") or {}
        return {}

    def used_password_session(self) -> bool:
        return any(boxes.PASSWORD_ENV in (call["kwargs"].get("env") or {}) for call in self.calls)


def fresh() -> tuple[Store, str]:
    """An empty store and a hub public key file, in one temporary directory.

    The key is a file because that is where the hub really reads it from: the hub's keyring, not a form field.  A pin
    that handed the key text to the record layer would be testing a path that does not exist in the product.
    """
    root = pathlib.Path(tempfile.mkdtemp(prefix="hub-boxes-"))
    key = root / "hub.pub"
    key.write_text("ssh-ed25519 AAAAC3NzaTestKeyForPinsOnly hub@lab\n", encoding="utf-8")
    return Store(root / "store"), str(key)


def happy_box() -> Recorder:
    """A fresh box: the hub's key is not on it yet, so the password session is used, and then everything works."""
    return Recorder({"true": [{"rc": 255, "output": "Permission denied (publickey)."}, {"rc": 0}],
                     "authorized_keys": {"rc": 0, "output": "the hub key was added to this box"},
                     "product_version": {"rc": 0, "output": MODEL_ANSWER},
                     "deploy.sh": {"rc": 0, "output": "harness deployed"}})


def trusted_box() -> Recorder:
    """A box that already trusts the hub: no password session is needed or wanted."""
    return Recorder({"true": {"rc": 0},
                     "product_version": {"rc": 0, "output": MODEL_ANSWER},
                     "deploy.sh": {"rc": 0, "output": "harness deployed"}})


class TestOneFormToEnd:
    def test_the_form_asks_only_for_address_username_and_password(self):
        """Criterion 2's first half, read off the page: three fields, and the password's fate stated."""
        store, _key = fresh()
        html = render.boxes(store, checklists=CHECKLISTS)
        for field in ("name=host", "name=user", "name=password"):
            assert field in html, f"{field} missing from the add-a-box form"
        assert 'type=password' in html, "a password field that shows the password is not a password field"
        assert "used once" in html and "discarded" in html, \
            "the page has to say what happens to the password it is asking for"
        assert "authorized_keys" in html, "and where the hub's key ends up"

    def test_a_box_the_hub_can_reach_ends_up_ready_and_listed_by_model(self):
        store, key = fresh()
        record = boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=happy_box(),
                               pubkey_file=key)
        assert record["state"] == words.BOX_READY, record.get("failure")
        assert record["failure"] is None
        page = render.boxes(store, checklists=CHECKLISTS)
        assert "oryp14" in page, "the row is named by the model the box reported"
        assert words.BOX_READY in page
        assert HOST in page, "the address is still on the page, as provenance"

    def test_the_hub_asks_the_box_what_it_is_with_the_same_question_every_page_uses(self):
        """One rule for "which machine is this", from the first contact onwards."""
        store, key = fresh()
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=happy_box(), pubkey_file=key)
        machine = store.machine(HOST)
        assert machine["model"] == "oryp14", machine
        assert machine["collected"], "an undated machine fact is a claim"

    def test_the_hub_refuses_to_add_a_box_when_it_has_no_key_of_its_own(self):
        """A hub with no keyring cannot give a box a way in, and saying so beats writing an empty key."""
        store, _key = fresh()
        record = boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=happy_box(),
                               pubkey_file=str(pathlib.Path(store.root) / "absent.pub"))
        assert record["state"] == words.BOX_ERROR, record
        assert record["failure"]["kind"] == "key not accepted"
        assert "no public key" in record["failure"]["detail"], record["failure"]["detail"]

    def test_a_ready_box_shows_what_it_can_run_and_when_it_last_reported(self):
        """Section 5.1.4: a ready box answers two questions without opening another page."""
        store, key = fresh()
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=happy_box(), pubkey_file=key)
        html = render.boxes(store, checklists=CHECKLISTS)
        assert "cosmic-settings" in html, "the suites this hub can measure are what the box can run"
        assert "never reported" in html, "ready and silent is a state, not an absent box"


class TestThePassword:
    """The password's whole life, pinned, because the flow is only safe if it has no afterlife."""

    def test_the_password_is_handed_to_one_session_through_its_environment(self):
        store, key = fresh()
        box = happy_box()
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=box, pubkey_file=key)
        env = box.env_for("authorized_keys")
        assert env.get(boxes.PASSWORD_ENV) == PASSWORD, "the session that installs the key gets the password"
        assert env.get("SSH_ASKPASS", "").endswith("box_askpass.sh"), "ssh asks the helper rather than a terminal"
        assert env.get("SSH_ASKPASS_REQUIRE") == "force", "ssh uses the helper even with a terminal nearby"
        assert all(boxes.PASSWORD_ENV not in (call["kwargs"].get("env") or {})
                   for call in box.calls if "authorized_keys" not in " ".join(call["argv"])), \
            "no other session is given the password"

    def test_the_askpass_helper_exists_and_carries_no_secret(self):
        assert boxes.ASKPASS.is_file() and boxes.ASKPASS.stat().st_mode & 0o111, \
            "ssh runs it, so it has to be there and executable"
        text = boxes.ASKPASS.read_text(encoding="utf-8")
        assert PASSWORD not in text and boxes.PASSWORD_ENV in text, \
            "it prints what it was given; it does not know any password of its own"

    def test_the_password_never_appears_in_a_command_line(self):
        """`ps` on the box sees every argv.  A password in one would be readable by anything on that machine."""
        store, key = fresh()
        box = happy_box()
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=box, pubkey_file=key)
        assert box.calls, "the hub did dial the box"
        for call in box.calls:
            assert PASSWORD not in " ".join(call["argv"]), call["argv"]

    def test_the_store_holds_no_copy_of_the_password_anywhere(self):
        """Not in the box record, not in the setup log, not in a failure detail: the whole tree, byte for byte."""
        store, key = fresh()
        box = Recorder({"true": [{"rc": 255, "output": "Permission denied (publickey)."}, {"rc": 0}],
                        "authorized_keys": {"rc": 0, "output": f"echo back: {PASSWORD}"},
                        "product_version": {"rc": 0, "output": MODEL_ANSWER},
                        "deploy.sh": {"rc": 1, "output": f"install failed, command was {PASSWORD}"}})
        record = boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=box, pubkey_file=key)
        assert record["failure"]["step"] == "framework", "the box failed, so there is a log to check"
        written = "".join(path.read_text(encoding="utf-8", errors="replace")
                          for path in store.root.rglob("*") if path.is_file())
        assert PASSWORD not in written, "a box that echoed the password must not put it in the store"
        assert "[the password is not recorded here]" in record["setup_log"], \
            "the log is kept, with the secret replaced - losing the log would lose the diagnosis"

    def test_the_page_never_shows_the_password(self):
        store, key = fresh()
        box = Recorder({"true": [{"rc": 255, "output": "Permission denied (publickey)."}, {"rc": 0}],
                        "authorized_keys": {"rc": 0, "output": PASSWORD},
                        "product_version": {"rc": 0, "output": MODEL_ANSWER}, "deploy.sh": {"rc": 0}})
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=box, pubkey_file=key)
        assert PASSWORD not in render.boxes(store, checklists=CHECKLISTS)


class TestFailureIsAStateNotADisappearance:
    """Section 5.1.3: every failure names what to do next, and the box is still a row."""

    def seed(self, answers: dict) -> tuple[Store, dict]:
        store, key = fresh()
        record = boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO,
                               run=Recorder(answers), pubkey_file=key)
        return store, record

    def test_a_box_that_does_not_answer_is_unreachable_and_stays_on_the_page(self):
        store, record = self.seed({"true": {"rc": 255, "output": "ssh: connect to host: No route to host"}})
        assert record["state"] == words.BOX_UNREACHABLE, record
        assert record["failure"]["kind"] == "unreachable"
        assert "switched on" in record["failure"]["next"], "the next action is named"
        html = render.boxes(store, checklists=CHECKLISTS)
        assert words.BOX_UNREACHABLE in html and HOST in html, "the failed box is listed, not dropped"
        assert "No route to host" in html, "and its log is attached"

    def test_a_refused_login_says_which_of_the_two_it_was(self):
        _store, record = self.seed({"true": {"rc": 255, "output": "Permission denied (publickey)."},
                                    "authorized_keys": {"rc": 255,
                                                        "output": "Permission denied (publickey,password)."}})
        assert record["failure"]["kind"] == "auth failed", record
        assert "username" in record["failure"]["next"]

    def test_a_box_that_answers_but_will_not_say_what_it_is_says_that(self):
        """The model is how the hub names boxes, so a box that will not report one is a defect, not a blank cell."""
        _store, record = self.seed({"true": {"rc": 0}, "product_version": {"rc": 0, "output": "model=\n"}})
        assert record["state"] == words.BOX_ERROR and record["failure"]["step"] == "identity", record
        assert record["failure"]["kind"] == "model unreadable"

    def test_a_harness_that_will_not_install_fails_at_that_step_with_the_log(self):
        store, record = self.seed({"true": {"rc": 0}, "product_version": {"rc": 0, "output": MODEL_ANSWER},
                                   "deploy.sh": {"rc": 1, "output": "wrangler is not on this release"}})
        assert record["state"] == words.BOX_ERROR and record["failure"]["step"] == "framework", record
        assert "wrangler is not on this release" in record["setup_log"]
        assert "retry setup" in render.boxes(store, checklists=CHECKLISTS), "the row offers the next attempt"

    def test_the_key_is_written_but_still_not_trusted_says_so(self):
        """The permissions case: password accepted, key appended, key auth still refused."""
        _store, record = self.seed({"true": {"rc": 255, "output": "Permission denied (publickey)."},
                                    "authorized_keys": {"rc": 0, "output": "the hub key was added"}})
        assert record["failure"]["kind"] == "key not accepted", record
        assert "permissions" in record["failure"]["next"]

    def test_a_changed_host_key_is_not_an_authentication_failure(self):
        """Two failures that look alike and mean opposite things; one of them is a security question."""
        _store, record = self.seed({"true": {"rc": 255, "output": "HOST KEY VERIFICATION FAILED"}})
        assert record["failure"]["kind"] == "host key changed", record
        assert "reinstalled" in record["failure"]["next"]

    def test_a_box_with_the_hub_key_already_on_it_needs_no_password_to_retry(self):
        """The retry after an outage: nothing but the address, because the key is already trusted."""
        store, key = fresh()
        first = Recorder({"true": {"rc": 255, "output": "No route to host"}})
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=first, pubkey_file=key)
        assert store.box(HOST)["state"] == words.BOX_UNREACHABLE
        second = trusted_box()
        record = boxes.retry_box(store, HOST, repo=REPO, run=second)
        assert record["state"] == words.BOX_READY, record
        assert not second.used_password_session(), "no session used a password, because none was needed"

    def test_the_row_says_provisioning_while_the_hub_is_still_working(self):
        """A person looking mid-flow has to be able to tell "working" from "went quiet"."""
        store, key = fresh()
        seen: list[str] = []

        def watch(argv: list[str], **kwargs) -> dict:
            seen.append(str(store.box(HOST).get("state")))
            return happy_box()(argv, **kwargs)

        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=watch, pubkey_file=key)
        assert seen and seen[0] == words.BOX_PROVISIONING, seen


class TestTheRegistryAndTheRuns:
    """`store.boxes()` is the union, and the page says which kind of row each one is."""

    def test_a_configured_box_that_has_never_reported_is_still_a_row(self):
        """Section 5.1.4: no "boxes reporting" subset that hides configured machines."""
        store, _key = fresh()
        store.save_box({"host": HOST, "user": USER, "state": words.BOX_READY, "added": "2026-12-31T09:00:00+0000"})
        row = next(row for row in store.boxes() if row["host"] == HOST)
        assert row["runs"] == 0 and row["configured"] and row["state"] == words.BOX_READY
        html = render.boxes(store, checklists=CHECKLISTS)
        assert "boxes configured" in html and "boxes that have reported" in html, \
            "the two counts are both on the page, or a broken box disappears into the difference"

    def test_a_box_that_has_reported_but_was_never_added_is_not_invented_a_state(self):
        """A run collected by hand is evidence, and the box that made it is real; `ready` would be a claim."""
        store, _key = fresh()
        store.save_run("10.17.90.120", "20261231T090000Z-hand", {"host": "10.17.90.120",
                                                                 "run_id": "20261231T090000Z-hand",
                                                                 "started": "2026-12-31T09:00:00+0000"})
        row = next(row for row in store.boxes() if row["host"] == "10.17.90.120")
        assert row["configured"] is False and row["state"] == ""
        assert "not added to this hub" in render.boxes(store, checklists=CHECKLISTS)

    def test_rows_are_ordered_by_the_model_they_report(self):
        """Boxes are named by machine, so they are found by machine - two addresses in a row is how they read before."""
        store, _key = fresh()
        for host, model in (("10.17.90.120", "bonw16"), ("10.17.91.235", "oryp14")):
            store.save_machine(host, {"host": host, "model": model, "collected": "2026-12-31T09:00:00+0000"})
            store.save_run(host, f"20261231T090000Z-{model}", {"host": host, "run_id": f"20261231T090000Z-{model}",
                                                              "started": "2026-12-31T09:00:00+0000"})
        assert [row["model"] for row in store.boxes()] == ["bonw16", "oryp14"]

    def test_the_state_a_box_reached_survives_a_reload(self):
        """The registry is on disk, not in memory: the hub restarts, the box's state does not move."""
        store, key = fresh()
        boxes.add_box(store, host=HOST, user=USER, password=PASSWORD, repo=REPO, run=happy_box(), pubkey_file=key)
        again = Store(store.root)
        assert again.box(HOST)["state"] == words.BOX_READY


    def test_the_box_page_says_what_its_empty_request_list_does_not_mean(self):
        """A suite somebody launches on the box itself is invisible to the hub, and the page has to say so.

        This sentence came off `/running` when that page was retired; the assumption it corrects did not go with it.  A
        reader shown "The hub has never been asked to do anything on this box" can still conclude nothing is running on
        the machine, which is a different fact and one the hub cannot speak to.
        """
        store, _key = fresh()
        store.save_box({"host": HOST, "user": USER, "state": words.BOX_READY, "added": "2026-12-31T09:00:00+0000"})
        html = render.box(store, HOST)
        assert "The hub has never been asked to do anything on this box" in html
        assert "Only work this hub was asked for appears here" in html and "not that nothing is running" in html, \
            "the limit of the list is stated next to the list, not left for a reader to guess"


class TestWhatABoxPageCallsANonPass:
    """The box page's "items with a non-pass here" is the same claim the checklist pages count."""

    def record(self, store, run_id: str, status: str, item_id: str = "dark.panel") -> None:
        """One collected bundle, written the way the harness writes it."""
        store.save_run(HOST, run_id, {"host": HOST, "run_id": run_id, "suite": "cosmic-settings",
                                      "started": "2026-12-31T09:00:00+0000"})
        bundle = store.run_dir(HOST, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps(
            {"run_id": run_id, "tests": [{"id": item_id, "status": status, "evidence": []}]}), encoding="utf-8")

    def test_an_item_this_box_most_recently_skipped_is_on_the_list(self):
        """The list was built from a hand-written triple while the count next to it uses `NOT_A_PASS`.

        `NOT_A_PASS` includes `skipped` deliberately - the harness recording that it declined to measure is neither a
        pass nor a failure, and a count that left it out would be a smaller claim than it looks.  The box's own list
        left it out, so a machine with a skipped item showed an empty "non-pass here" table.
        """
        store, _key = fresh()
        self.record(store, "run-skip", "skipped")
        html = render.box(store, HOST)
        assert "Items with a non-pass here" in html
        assert "dark.panel" in html, "a skipped item is a non-pass on this page too, or the page contradicts itself"
        assert 'class="badge b-notrun">not run<' in html and "the harness said" in html, \
            "and the row speaks the glossary's word while quoting the bundle's"

    def test_a_passing_item_is_not_on_the_list(self):
        """The negative, so the first pin cannot pass by the list becoming everything."""
        store, _key = fresh()
        self.record(store, "run-pass", "passed")
        html = render.box(store, HOST)
        assert "dark.panel" not in html.split("Items with a non-pass here")[1], \
            "a pass is not a non-pass, and the table has to stay a list of what to look at"


class TestTheFormIsCheckedBeforeAnythingIsDialled:
    def test_an_address_that_is_not_an_address_is_refused_without_being_dialled(self):
        assert "address" in boxes.refusal("10.17.90.120; rm -rf /", USER, PASSWORD)
        assert boxes.refusal(HOST, USER, PASSWORD) == ""

    def test_a_new_box_without_a_password_is_refused_rather_than_dialled_key_only_and_left_confused(self):
        assert "password once" in boxes.refusal(HOST, USER, "")

    def test_add_box_raises_the_same_refusal_the_form_checks(self):
        """One rule, asked twice: the page asks early so the reason appears where the person is."""
        store, key = fresh()
        box = happy_box()
        try:
            boxes.add_box(store, host="not an address", user=USER, password=PASSWORD, repo=REPO, run=box,
                          pubkey_file=key)
        except boxes.BoxRefused as error:
            assert "address" in str(error)
        else:
            raise AssertionError("add_box dialled something the form would have refused")
        assert not box.calls and not store.all_boxes()

    def test_the_form_says_what_happens_to_the_password_it_asks_for(self):
        """A password field that does not say what it is for is how someone types one they meant for a login.

        The sentence has to be on the page rather than only in `hub/boxes.py`: the person decides here, and the
        decision is that the hub gets one session and then a key.
        """
        store, _key = fresh()
        html = render.boxes(store, checklists=None)
        assert "used once" in html, "the field itself is labelled with its lifetime"
        assert "authorized_keys" in html, "where the one session ends up"
        assert "not written to the store" in html and "not put in a command line" in html, \
            "the two places a reader would worry about, answered before they have to ask"

    def test_the_form_promises_the_release_question_a_campaign_needs(self):
        """Criterion 11 reads package lists for the release a box reports, so adding a box has to collect that answer.

        This is the far end of the chain: a campaign's baseline version is chosen by the box named on its create
        form, and that field can only be answered for a box that has been asked.
        """
        store, _key = fresh()
        html = render.boxes(store, checklists=None)
        assert "asking the machine what it runs" in html
        assert "no campaign can promise a version to" in html, \
            "the consequence of a box that was never asked, said where a box is added"
        for name in ("version", "release"):
            assert f'name={name} ' not in html, f"{name}: the add form takes no version and no release to type"
