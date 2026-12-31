"""Pins on the witnesses that decide whether a join can be claimed at all.

Written after the run of 2026-12-30 16:04 on 10.17.90.120, which reported **PASSED** for both halves of checklist item
1 and should not have.  Its own bundle shows why:

* the page's `Connect` was aimed at the row OCR read as `7a TestNet Connect` at `[3290, 776]`, and the network the box
  joined was `TestNetFront-2.4G` - the record says `on_expected: false` in three places, and a profile for that
  network appeared on a box that had never had one;
* the harness then ran its own command-line ladder (`nmcli --ask device wifi connect TestNet`, as root) and the test's
  last assertion - "is a profile saved for {ssid}" - was asked **after** that repair, so `nmcli` satisfied a checklist
  line about the settings page;
* and no witness in that run ever showed the network being *absent*, so "the link came back" was never tested against
  "the link went down": the first sample after the click was already `connecting`.

These pins hold the three things that make that impossible to repeat: the network has to be witnessed not held before
a join is credited; the saved-profile guarantee has to be read before anything is repaired; and the journal has to be
asked what it recorded, with an unreadable journal reported as no evidence rather than as nothing happening.

All of them are offline: the box's answers are scripted here, and nothing in this file runs a command.
"""
from __future__ import annotations

import ast
import pathlib
import re

from harness.cosmic import network

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIVE_TEST = ROOT / "tests" / "cosmic-settings" / "test_network_disconnect_rejoin.py"


class _Restore:
    """Swap module attributes for scripted answers, and put them back - a leaked stub is a suite that lies later."""

    def __init__(self):
        self.saved: list[tuple[object, str, object]] = []

    def set(self, owner, name: str, value):
        self.saved.append((owner, name, getattr(owner, name, None)))
        setattr(owner, name, value)
        return value

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        for owner, name, value in reversed(self.saved):
            if value is None and not hasattr(owner, name):
                delattr(owner, name)
            else:
                setattr(owner, name, value)
        return False


def devices(*rows: tuple[str, str, str, str]) -> list[dict]:
    """`nmcli device` shaped rows: (device, type, state, connection)."""
    return [{"device": device, "type": kind, "state": state, "connection": connection}
            for device, kind, state, connection in rows]


class TestAskingWhetherTheNetworkIsHeld:
    """The join half of item 1 is only worth anything after the network was witnessed **not** being held."""

    def test_an_idle_radio_is_down(self):
        with _Restore() as patch:
            patch.set(network, "device_states", lambda **kwargs: devices(("wlp131s0f0", "wifi", "disconnected", "")))
            patch.set(network, "current_active_ssids", lambda **kwargs: [])
            patch.set(network.time, "sleep", lambda seconds: None)
            seen = network.wait_until_disconnected(device="wlp131s0f0", ssid="TestNet", timeout=5.0)
        assert seen["disconnected"] is True, seen
        assert seen["holding"] == [] and seen["holding_expected"] is False, seen

    def test_a_radio_holding_the_named_network_is_not_down_and_says_what_that_means(self):
        with _Restore() as patch:
            patch.set(network, "device_states", lambda **kwargs: devices(("wlp131s0f0", "wifi", "connected", "TestNet")))
            patch.set(network, "current_active_ssids", lambda **kwargs: ["TestNet"])
            patch.set(network.time, "sleep", lambda seconds: None)
            seen = network.wait_until_disconnected(device="wlp131s0f0", ssid="TestNet", timeout=1.0)
        assert seen["disconnected"] is False, seen
        assert seen["holding_expected"] is True, seen
        assert "nothing can be joined" in seen["note"], seen["note"]

    def test_a_radio_on_another_network_is_off_the_named_one_and_that_is_recorded_not_hidden(self):
        """The state a wrong join leaves behind: a link, on a network nobody named.

        Calling that "still connected" would be wrong twice over - it would stop the join half from running, and it
        would hide the finding that the box is on `TestNetFront-2.4G`.
        """
        with _Restore() as patch:
            patch.set(network, "device_states",
                      lambda **kwargs: devices(("wlp131s0f0", "wifi", "connected", "TestNetFront-2.4G")))
            patch.set(network, "current_active_ssids", lambda **kwargs: ["TestNetFront-2.4G"])
            patch.set(network.time, "sleep", lambda seconds: None)
            seen = network.wait_until_disconnected(device="wlp131s0f0", ssid="TestNet", timeout=1.0)
        assert seen["disconnected"] is True, seen
        assert seen["holding_others"] == ["TestNetFront-2.4G"], seen
        #: The note has to name both networks and say which relation holds: this is the sentence a reader of the
        #: bundle acts on, and "the radio holds X" on its own reads as "still up".
        note = seen.get("note", "")
        assert "TestNetFront-2.4G" in note and "TestNet" in note and "not being held" in note, note

    def test_waiting_for_it_to_come_down_spends_the_budget_and_stops(self):
        """A network that never comes down is a finding, not a hang: the budget ends and the sentence is kept."""
        slept: list[float] = []
        steps = {"t": 0.0}

        def clock():
            return steps["t"]

        def sleep(seconds):
            slept.append(seconds)
            steps["t"] += seconds

        with _Restore() as patch:
            patch.set(network, "device_states", lambda **kwargs: devices(("wlp131s0f0", "wifi", "connected", "TestNet")))
            patch.set(network, "current_active_ssids", lambda **kwargs: ["TestNet"])
            patch.set(network.time, "sleep", sleep)
            seen = network.wait_until_disconnected(device="wlp131s0f0", ssid="TestNet", timeout=6.0, clock=clock)
        assert seen["disconnected"] is False and slept, seen
        assert sum(slept) >= 6.0, f"the wait gave up before its budget: {slept}"
        assert sum(slept) < 9.0, f"the wait ran past its budget: {slept}"
        assert len(seen["states_seen"]) == len(slept) + 1, "the record must show the same reads it made"

    def test_the_state_that_ends_the_wait_ends_it_at_the_first_reading(self):
        slept: list[float] = []
        with _Restore() as patch:
            patch.set(network, "device_states", lambda **kwargs: devices(("wlp131s0f0", "wifi", "disconnected", "")))
            patch.set(network, "current_active_ssids", lambda **kwargs: [])
            patch.set(network.time, "sleep", lambda seconds: slept.append(seconds))
            seen = network.wait_until_disconnected(device="wlp131s0f0", ssid="TestNet", timeout=60.0)
        assert seen["disconnected"] and slept == [], f"a down radio was waited on anyway: {slept}"


class TestWhatTheJournalSaysAboutBringingANetworkUp:
    """The join's other half: what NetworkManager recorded, kept in its own words.

    `nmcli device` cannot tell a page join from a command-line one - a box that is connected is connected - so the
    daemon's own lines, plus the fact that the harness ran no ladder in the window, are what a claim rests on.
    """

    ACTIVATE_REFUSED = ('2026-12-30T09:06:33-07:00 pop-os NetworkManager[1104]: <info>  [1767110793.1234] audit: '
                        'op="connection-activate" name="TestNetFront-2.4G" uuid="46e9fb2f" result="fail" '
                        'reason="Secrets were required"')
    NEED_SECRETS = ('2026-12-30T09:06:31-07:00 pop-os NetworkManager[1104]: <info>  device (wlp131s0f0): state '
                    'change: config -> need_secrets (reason \'new-connection\')')
    REACHED_ACTIVATED = ('2026-12-30T09:06:36-07:00 pop-os NetworkManager[1104]: <info>  device (wlp131s0f0): state '
                         'change: ip6-check -> activated (reason \'user-requested\')')

    def test_a_refused_activation_is_kept_as_the_daemon_wrote_it(self):
        parsed = network.parse_journal_activations("\n".join([self.ACTIVATE_REFUSED, self.NEED_SECRETS]))
        assert parsed["asked"] == [self.ACTIVATE_REFUSED], parsed
        assert parsed["secret_trouble"] == [self.ACTIVATE_REFUSED, self.NEED_SECRETS], parsed
        assert parsed["reached_activated"] == [], parsed

    def test_an_activation_that_reached_the_radio_is_told_apart_from_one_that_was_refused(self):
        parsed = network.parse_journal_activations("\n".join([self.ACTIVATE_REFUSED, self.REACHED_ACTIVATED]))
        assert parsed["reached_activated"] == [self.REACHED_ACTIVATED], parsed

    def test_an_unreadable_journal_is_no_evidence_and_says_so(self):
        """Not "nothing happened": the reader has to be able to tell a silent daemon from a blind harness.

        `stderr` is left empty on purpose: the words `permission denied` are one way to notice the journal was
        blocked, and a return code with no output is the other.  Both are pinned because either one alone leaves the
        other path unpinned, and a blocked journal read as "answered, with nothing to report" is how a missing join
        witness turns into a claim that no join happened.
        """
        with _Restore() as patch:
            patch.set(network, "run_witness", lambda command, **kwargs: {
                "command": command, "returncode": 1, "stdout": "", "stderr": ""})
            events = network.activation_events("TestNet", since="09:06:00")
        assert events["readable"] is False, events
        assert "says nothing about" in events["note"], events["note"]
        assert events["asked"] == [] and events["secret_trouble"] == [], events

    def test_the_words_that_say_the_journal_is_blocked_are_read_as_well_as_the_return_code(self):
        """`journalctl` can exit 0 and still not have given us the journal."""
        with _Restore() as patch:
            patch.set(network, "run_witness", lambda command, **kwargs: {
                "command": command, "returncode": 0, "stdout": "",
                "stderr": "Hint: you are not a member of the adm group. journalctl: Permission denied"})
            events = network.activation_events("TestNet", since="09:06:00")
        assert events["readable"] is False, events
        assert events["note"], "a blocked journal has to arrive with a sentence about being blocked"

    def test_a_journal_that_answered_and_had_nothing_to_say_is_readable(self):
        """The mistake this pins out: an empty answer from a working journalctl is not a blocked one."""
        with _Restore() as patch:
            patch.set(network, "run_witness", lambda command, **kwargs: {
                "command": command, "returncode": 0, "stdout": "", "stderr": ""})
            events = network.activation_events("TestNet", since="09:06:00")
        assert events["readable"] is True and events["asked"] == [], events

    def test_the_lines_kept_for_a_network_are_filtered_by_name_not_by_luck(self):
        body = "\n".join([self.ACTIVATE_REFUSED,
                          '2026-12-30T09:06:30-07:00 pop-os NetworkManager[1104]: <info>  dhcp4 (wlp131s0f0): start'])
        with _Restore() as patch:
            patch.set(network, "run_witness", lambda command, **kwargs: {
                "command": command, "returncode": 0, "stdout": body, "stderr": ""})
            events = network.activation_events("TestNetFront-2.4G", since="09:06:00")
        assert events["asked"] == [self.ACTIVATE_REFUSED], events
        assert body.splitlines()[1] not in events["asked"], "an unrelated line was kept as an activation"


class TestTheGuardLadderAsksForItsOwnPreconditions:
    """`guard()` demands a saved profile copy, so the copy has to be taken **before** the guard is asked.

    This is not a style point: on 2026-12-30 both item-1 tests skipped on 10.17.90.120 with every opt-in set, and the
    reason named a backup the run had never been allowed to take.  The guard refuses a box whose radio is its only
    route unless that copy already exists, and a profile can only be copied while it still exists - so a test that
    asks the guard first can never pass on the very box the rule protects.  The deadlock is invisible to any run that
    does not reach the guard, which is every offline run, so it is held here by the order of the calls.
    """

    @staticmethod
    def _ready_body() -> ast.FunctionDef:
        for node in ast.walk(ast.parse(LIVE_TEST.read_text(), filename=str(LIVE_TEST))):
            if isinstance(node, ast.FunctionDef) and node.name == "_ready":
                return node
        raise AssertionError("_ready is gone from the live file")

    def test_the_profile_copy_is_taken_before_the_guard_is_asked(self):
        calls = TestTheJoinVerdictIsNotRepairedIntoAPass._call_names(self._ready_body())
        copies = [line for line, name in calls if name == "network.back_up"]
        asked = [line for line, name in calls if name == "network.guard"]
        assert copies and asked, f"the ladder needs both: copies={copies} guard={asked}"
        assert max(copies) < min(asked), (
            f"the profile copy (lines {copies}) has to be taken before the guard is asked (lines {asked}): the guard "
            "refuses a single-route box without a copy it cannot make for itself, so asking first is a deadlock")

    def test_the_copy_is_recorded_next_to_the_guard_verdict(self):
        """A way back that exists only in a local variable is not evidence that one was taken."""
        body = self._ready_body()
        #: `ast.unparse` re-quotes every string with single quotes, so a pin written against the file's own spelling
        #: would read an empty list and assert about a missing step that is plainly there.
        recorded = re.findall(r"""step=["']([a-z-]+)["']""", ast.unparse(body))
        assert any("backup" in step for step in recorded), (
            f"the steps _ready records are {recorded}: the bundle has to show the copy the guard relied on, not just "
            "the guard's answer")

    def test_the_switch_test_follows_the_same_order(self):
        """The radio cycle test cuts the same route, so it asks for the same precondition in the same order."""
        path = ROOT / "tests" / "cosmic-settings" / "test_network_wifi_switch.py"
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                calls = TestTheJoinVerdictIsNotRepairedIntoAPass._call_names(node)
                copies = [line for line, name in calls if name == "network.back_up"]
                asked = [line for line, name in calls if name == "network.guard"]
                assert copies and asked, f"{node.name}: copies={copies} guard={asked}"
                assert max(copies) < min(asked), (
                    f"{node.name} asks the guard (lines {asked}) before copying the profile aside (lines {copies})")


class TestTheJoinVerdictIsNotRepairedIntoAPass:
    """Pins on the live test's own ordering, because that ordering is where the false pass came from.

    An AST pin is the only way to hold this: the property is "the claim is read off the state the GUI produced, before
    the harness fixes anything", which no scripted run can show - the scripted run has no ladder to trip over.
    """

    @staticmethod
    def _join_body() -> ast.FunctionDef:
        tree = ast.parse(LIVE_TEST.read_text(), filename=str(LIVE_TEST))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "test_forgetting_a_network_and_joining_again":
                return node
        raise AssertionError("the forget-and-join test is gone from the live file")

    @staticmethod
    def _call_names(node: ast.AST) -> list[tuple[int, str]]:
        """(line, dotted call) for every call in `node`, so ordering can be compared by line number."""
        found = []
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                if isinstance(func, ast.Attribute):
                    base = func.value.id if isinstance(func.value, ast.Name) else ""
                    found.append((child.lineno, f"{base}.{func.attr}"))
                elif isinstance(func, ast.Name):
                    found.append((child.lineno, func.id))
        return found

    def test_the_saved_profile_guarantee_is_read_before_the_box_is_repaired(self):
        body = self._join_body()
        calls = self._call_names(body)
        saved = [line for line, name in calls if name == "network.saved_profiles"]
        repairs = [line for line, name in calls if name == "_leave_connected"]
        assert saved and repairs, f"the test no longer reads both: saved={saved} repairs={repairs}"
        assert max(saved) < min(repairs), (
            f"the profile witness (lines {saved}) must be taken before the repair ladder runs (lines {repairs}): a "
            "profile that `nmcli` created cannot prove the page's `Connect` saved one")

    def test_the_verdict_on_which_network_was_joined_comes_before_the_repair(self):
        body = self._join_body()
        verdicts = [node.lineno for node in ast.walk(body)
                    if isinstance(node, (ast.Raise, ast.Expr)) and "joined" in ast.unparse(node)]
        repairs = [line for line, name in self._call_names(body) if name == "_leave_connected"]
        assert verdicts and repairs, (verdicts, repairs)
        assert max(verdicts) < min(repairs), (
            f"the join verdict (lines {verdicts}) has to be reached before the box is put right (line {min(repairs)}): "
            "repair after a verdict protects the box, repair before it hides the finding")

    def test_the_wrong_network_verdict_is_a_branch_that_can_be_taken(self):
        """A verdict that cannot be reached is not a verdict, and an ordering pin cannot see that.

        The witness this rests on is the run of 2026-12-30: `on_expected` was `false` in the bundle, three times, and
        nothing in the test failed on it.  So it is not enough that the sentence about a wrong join sits in the file -
        the branch that asks the question has to ask it of the witness.
        """
        body = self._join_body()
        checks = [node for node in ast.walk(body)
                  if isinstance(node, ast.Compare) and "on_expected" in ast.unparse(node)
                  and any(isinstance(op, ast.Is) for op in node.ops)]
        assert checks, "nothing in the join test asks the witness `on_expected` with `is`"
        live = [node for node in checks if "False" in ast.unparse(node) or "None" in ast.unparse(node)]
        assert live, f"the `on_expected` checks read {ast.unparse(checks[0])}: neither a wrong join nor an unknown one"
        taken = [node for node in ast.walk(body) if isinstance(node, ast.If)
                 and "on_expected" in ast.unparse(node.test)]
        assert len(taken) >= 2, (
            f"only {len(taken)} branch(es) ask the join witness ({[ast.unparse(n.test) for n in taken]}): a wrong join "
            "and an unknown answer each need one, and a branch over a constant asks nothing")

    def test_a_join_is_only_claimed_after_the_network_was_witnessed_down(self):
        """The other half of the same failure: in that run the link never went down before the click."""
        body = self._join_body()
        calls = self._call_names(body)
        down = [line for line, name in calls if name == "network.wait_until_disconnected"]
        aims = [line for line, name in calls if name in ("network_page.reconnect_row", "network_page.aim_row")]
        assert down, "the join test never asks whether the network is down, so its `Connect` proves nothing"
        assert aims, "the join test no longer uses the page's own `Connect`"
        assert max(down) < min(aims), (
            f"the down witness (lines {down}) has to come before the page's `Connect` (lines {aims}): a link that was "
            "never broken cannot show that a click joined a network")

    def test_the_command_line_ladder_is_used_only_to_leave_the_box_connected(self):
        """`nmcli` is the way back, never the way through the checklist."""
        text = LIVE_TEST.read_text()
        tree = ast.parse(text, filename=str(LIVE_TEST))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                ladders = [line for line, name in self._call_names(node) if name in ("network.rejoin",
                                                                                    "network.ensure_expected_network")]
                assert not ladders or node.name == "test_forgetting_a_network_and_joining_again", (
                    f"{node.name} calls the ladder directly (line {ladders}); the ladder belongs in the cleanup "
                    "helper, whose record says whether it was needed at all")
        helper = text[text.index("def _leave_connected("):text.index("def test_disconnect_is_witnessed_by")]
        assert "network.rejoin(" in helper and "step=\"rejoin-ladder\"" in helper, (
            "the cleanup helper must keep its ladder record: if a repair was needed, that record is the proof the "
            "page did not do it")
