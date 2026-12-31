"""Pins for the precondition that was missing when a lab box went dark.

Measured on 10.17.91.235 (26.04) on 2026-12-29, in this order:

    $ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev
    lo:loopback:unavailable:
    enp193s0:ethernet:unavailable:
    wlp192s0:wifi:connected:TestNet

one connected device, and it is the radio.  The forget half of checklist item 1 succeeded on that box, the join half
did not, and afterwards the hub could not reach the box, the box could not reach its own rejoin ladder, and a sweep
of every lab subnet from the hub never saw its MAC on the wired side.  The precondition that existed asked whether the
*process* would survive losing Wi-Fi; the driver was detached with `nohup setsid`, so it passed.  A detached process
on a machine nobody can reach is exactly as stuck as one holding a tty, so the question had to change to: what else
could carry this session?
"""
from __future__ import annotations

import json
import os
import subprocess

from harness.cosmic import network, reach

#: A fixture password, and the only kind of password this file may hold: one that says it is not real.  The real one
#: lives on the hub's settings page and nowhere else; `scripts/check_staged_secrets.py` compares staged content
#: against the value the hub actually holds, fetched there at check time, so no list of secrets is kept here.
SETTINGS_KEY = "not-a-real-key"

#: exactly what that box answered, including the wired port that has no cable in it
MEASURED_DEVICES = [
    {"device": "lo", "type": "loopback", "state": "unavailable", "connection": ""},
    {"device": "enp193s0", "type": "ethernet", "state": "unavailable", "connection": ""},
    {"device": "wlp192s0", "type": "wifi", "state": "connected", "connection": "TestNet"},
]
MEASURED_CARRIERS = [
    {"device": "lo", "state": "unknown", "mac": "00:00:00:00:00:00"},
    {"device": "enp193s0", "state": "down", "mac": "20:bd:1d:75:4e:d7"},
    {"device": "wlp192s0", "state": "up", "mac": "20:bd:1d:75:4e:d8"},
]
MEASURED_ROUTES = ["wlp192s0"]
#: `ip -br addr` on the same box: the wired port has no lease, which is what "no second route" means in practice
MEASURED_ADDRESSES = [
    {"device": "lo", "state": "unknown", "address": "127.0.0.1/8"},
    {"device": "enp193s0", "state": "down", "address": ""},
    {"device": "wlp192s0", "state": "up", "address": "10.17.91.235/22"},
]


class TestWhatCouldCarryTheSession:
    def test_the_box_that_went_dark_has_no_second_route(self):
        others = reach.other_uplinks(MEASURED_DEVICES, MEASURED_ROUTES, MEASURED_CARRIERS, MEASURED_ADDRESSES)
        assert others == [], ("a wired port with no carrier is not a route, and counting it is what would have let "
                              "this box be broken")

    def test_an_unavailable_wired_port_is_not_counted_as_a_way_back(self):
        """The distinction the incident turns on: a socket is not a cable."""
        with_cable = [dict(row) for row in MEASURED_DEVICES]
        with_cable[1].update({"state": "connected", "connection": "Wired connection 1"})
        carriers = [dict(row) for row in MEASURED_CARRIERS]
        carriers[1]["state"] = "up"
        addresses = [dict(row) for row in MEASURED_ADDRESSES]
        addresses[1].update({"state": "up", "address": "10.17.90.120/22"})
        others = reach.other_uplinks(with_cable, ["wlp192s0", "enp193s0"], carriers, addresses)
        assert others == ["enp193s0"], others

    def test_a_radio_is_never_its_own_way_back(self):
        others = reach.other_uplinks(MEASURED_DEVICES, ["wlp192s0"], [{"device": "wlp192s0", "state": "up",
                                                                      "mac": ""}], MEASURED_ADDRESSES)
        assert others == []

    def test_nm_saying_connected_without_an_address_is_not_a_way_back(self):
        """The contradiction that matters: NetworkManager believes in the port, and nothing can reach it.

        Measured shape of the incident box: `enp193s0` present, carrier down, no lease.  A rule keyed on NM's state
        word alone calls that a second route and lets the only working route be cut.
        """
        believed = [dict(row) for row in MEASURED_DEVICES]
        believed[1]["state"] = "connected"
        others = reach.other_uplinks(believed, ["wlp192s0"], MEASURED_CARRIERS, MEASURED_ADDRESSES)
        assert others == [], others

    def test_a_vpn_counts_only_when_it_has_a_default_route(self):
        """A tunnel rides on the network it would be rescued by, so a link alone is not a way back."""
        devices = MEASURED_DEVICES + [{"device": "tailscale0", "type": "unknown",
                                      "state": "connected", "connection": ""}]
        addresses = MEASURED_ADDRESSES + [{"device": "tailscale0", "state": "unknown",
                                          "address": "100.119.134.41/32"}]
        assert reach.other_uplinks(devices, ["wlp192s0"], MEASURED_CARRIERS, addresses) == []
        assert reach.other_uplinks(devices, ["wlp192s0", "tailscale0"], MEASURED_CARRIERS,
                                   addresses) == ["tailscale0"]


def _judge(may: bool, why: str, others: list[str], expect_may: bool) -> None:
    assert may is expect_may, (may, why, others)
    if not may:
        assert "only route" in why and reach.ALLOW_WLAN_ONLY in why, why
    elif others:
        assert "enp193s0" in why, why
    else:
        assert reach.ALLOW_WLAN_ONLY in why, why


class TestTheRefusalThatWasMissing:
    #: Written as a loop, not `parametrize`: the parametrized rows are invisible to the offline pin runner, and a
    #: refusal this important should be checkable without a lab box.
    CASES = [
        ([], False, False),        # the incident: only route, nobody said otherwise
        ([], True, True),          # said otherwise, out loud
        (["enp193s0"], False, True),
    ]

    def test_the_decision_table(self):
        for others, allowed, expect_may in self.CASES:
            may, why = reach.may_cut_the_only_uplink(["TestNet"], others, destructive=True, allowed=allowed)
            _judge(may, why, others, expect_may)


    def test_a_disconnected_target_needs_no_second_route(self):
        """Nothing is being cut, so this must not refuse: the box is already off that network."""
        may, why = reach.may_cut_the_only_uplink([], [], destructive=True, allowed=False)
        assert may is True, why

    def test_a_non_destructive_run_is_not_gated_by_it(self):
        may, _ = reach.may_cut_the_only_uplink(["TestNet"], [], destructive=False, allowed=False)
        assert may is True


class TestTheGuardAsksIt:
    """`guard()` must refuse the destructive half on a Wi-Fi-only box before the first click.

    Nothing here uses a pytest fixture and nothing uses monkeypatch, so these run under the offline pin runner: a
    guard written in words but pinned only behind a fixture is a guard nobody can check without a lab box, and this
    is the guard that would have kept the box reachable.
    """

    ANSWERS = {
        "configured_network": lambda: {"ssid": "TestNet", "psk": SETTINGS_KEY,
                                       "interface": "wlp192s0"},
        "wifi_devices": lambda: ["wlp192s0"],
        "visible": lambda device="": {"networks": [{"ssid": "TestNet", "signal": 70}], "unnameable": [],
                                     "in_use": ["TestNet"]},
        "rejoin_paths": lambda: {"ok": True, "note": "", "paths": []},
        "detached": lambda: {"detached": True},
        "active_now": lambda ssid="": ["TestNet"],
        #: What the box's own saved profile says it holds, as the root helper reports it.  Unreadable by
        #: default, so pins that are not about credentials never enter the credential rule; the pins that
        #: are pass `stored=` below.
        "credential_answer": lambda profile, psk, **kwargs: dict(TestTheGuardAsksIt.UNREADABLE),
    }
    WLAN_ONLY = {"others": [], "routes": ["wlp192s0"], "wlan_only": True, "devices": [], "addresses": {},
                 "carriers": {}}
    WITH_CABLE = {"others": ["enp193s0"], "routes": ["wlp192s0", "enp193s0"], "wlan_only": False, "devices": [],
                  "addresses": {}, "carriers": {}}

    NO_BACKUP = ("1", "no backups in /var/lib/gui-testing/profile-backups")
    BACKED_UP = ("0", "TestNet.keyfile 412 bytes mode=0600 mtime=2026-12-30T04:00:00")

    #: The three answers `credential_answer()` can give, scripted.  Written here rather than pasted as digests: the
    #: comparison runs inside the root helper (see `tests/test_reboot_ladder.py`), and what reaches the guard is a
    #: verdict plus a sentence about lengths.
    SAME_KEY = {"matches": True, "readable": True, "answer": "the caller's password and the one 'TestNet' already "
              "uses are the same characters (both 10 long)", "note": ""}
    DIFFERENT_KEY = {"matches": False, "readable": True,
                     "answer": "'TestNet' holds a 8-character password and the caller offered a 10-character one",
                     "note": ""}
    UNREADABLE = {"matches": False, "readable": False, "answer": "",
                  "note": "network compare-key unknown: no readable password for that profile"}
    HIDDEN_ANSWER = ("0", "network inspect: profile=TestNet\n  802-11-wireless-security.psk: not readable by "
                          "this caller\n")

    def guard_with(self, reach_answer: dict[str, object], allow: bool | None = None,
                   backups: tuple[str, str] | None = None, stored: dict[str, object] | None = None):
        """Call the real `guard()` over scripted measurements, restoring every one of them afterwards."""
        saved = {name: getattr(network, name) for name in self.ANSWERS}
        saved["reach_state"] = network.reach_state
        saved_backups = network.priv_network_backups
        saved_answer = network.credential_answer
        saved_env = os.environ.get(reach.ALLOW_WLAN_ONLY)
        try:
            for name, value in self.ANSWERS.items():
                setattr(network, name, value)
            network.reach_state = lambda **kwargs: dict(reach_answer)
            code, text = backups if backups is not None else self.BACKED_UP
            network.priv_network_backups = lambda **kwargs: (int(code), text)
            network.credential_answer = lambda profile, psk, **kwargs: dict(
                stored if stored is not None else self.UNREADABLE)
            if allow is None:
                os.environ.pop(reach.ALLOW_WLAN_ONLY, None)
            else:
                os.environ[reach.ALLOW_WLAN_ONLY] = "1" if allow else "0"
            return network.guard(destructive=True)
        finally:
            for name, value in saved.items():
                if name != "reach_state":
                    setattr(network, name, value)
            network.reach_state = saved["reach_state"]
            network.priv_network_backups = saved_backups
            network.credential_answer = saved_answer
            if saved_env is None:
                os.environ.pop(reach.ALLOW_WLAN_ONLY, None)
            else:
                os.environ[reach.ALLOW_WLAN_ONLY] = saved_env

    def test_a_wlan_only_box_is_refused_forget_permission(self):
        result = self.guard_with(self.WLAN_ONLY, backups=self.NO_BACKUP)
        joined = " ".join(result["reasons"])
        assert not result["ok"], result["reasons"]
        assert "only route" in joined, joined
        assert reach.ALLOW_WLAN_ONLY in joined, "the refusal has to name the way to accept the risk"
        assert result["reach"]["wlan_only"] is True, "the refusal still has to say what it measured"

    def test_the_same_box_is_allowed_when_someone_said_so(self):
        result = self.guard_with(self.WLAN_ONLY, allow=True)
        assert result["ok"], result["reasons"]
        assert result["reach"]["wlan_only"] is True, "the bundle still has to record the single route"

    def test_a_box_with_a_cable_is_never_refused_by_this_rule(self):
        result = self.guard_with(self.WITH_CABLE)
        assert result["ok"], result["reasons"]
        assert "only route" not in " ".join(result["reasons"])


class TestTheSavedProfileRung:
    """On a single-route box the opt-in is only honest with a saved profile behind it.

    Every way back that exists today - ssh, the helper's `network rejoin`, this harness - needs the network that a
    forget just broke, and a rejoin needs the hub to hold a key this access point accepts, which nothing earlier
    proves.  A saved copy answers both: it holds the network's own passphrase, and the restore puts the profile back and
    reconnects with a key the harness never held.
    """

    def test_a_single_route_box_with_a_backup_may_be_asked(self):
        needed, why = reach.single_route_needs_backup(allowed=True, wlan_only=True, has_backup=True)
        assert needed is True and "requires - and has" in why, why

    def test_a_single_route_box_without_one_is_refused_even_with_the_opt_in(self):
        needed, why = reach.single_route_needs_backup(allowed=True, wlan_only=True, has_backup=False)
        assert needed is False, why
        assert "back the profile up first" in why, why
        assert "network backup" in why, "the refusal has to name the verb that fixes it"

    def test_a_box_with_a_cable_is_not_pushed_into_it(self):
        """The backup is a condition of the risky case, not a tax on every run."""
        for allowed in (True, False):
            needed, why = reach.single_route_needs_backup(allowed=allowed, wlan_only=False, has_backup=False)
            assert needed is False and why == "", (allowed, needed, why)

    def test_the_guard_refuses_a_single_route_box_whose_profile_is_not_saved(self):
        result = TestTheGuardAsksIt().guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True,
                                                 backups=TestTheGuardAsksIt.NO_BACKUP)
        joined = " ".join(result["reasons"])
        assert not result["ok"], "WLAN_ONLY carries no backup listing, so the item must be refused"
        assert "back the profile up first" in joined, joined
        assert result["backup"]["has"] is False, result["backup"]

    def test_the_guard_lets_the_same_box_through_with_a_saved_profile(self):
        holder = TestTheGuardAsksIt()
        holder.ANSWERS = dict(TestTheGuardAsksIt.ANSWERS,
                             priv_network_backups=lambda **k: (0, "TestNet.keyfile 412 bytes mode=0600"))
        result = holder.guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True)
        assert result["ok"], result["reasons"]
        assert result["backup"]["has"] is True, result["backup"]


class TestAskingTheBoxWhetherItsOwnProfileAgrees:
    """The settings' password can be checked against this box before anything is deleted.

    The comparison is digests, through the root helper, because a system profile's secret is only readable there - and
    because getting this wrong twice is what produced two false notes about the lab's network key on 2026-12-30.  The
    real measurement, from `/etc/netplan/90-NM-83344eb9-….yaml` on 10.17.90.120 as root: a 10-character password with
    sha256 `<digest not recorded here>`, the same as the hub's `defaults.network.psk`.
    """

    def _ask(self, rc: int, says: str) -> dict[str, object]:
        """Ask the live question with a scripted root helper, restored afterwards.

        No fixture, so these pins run offline: the rule they hold - three answers, never collapsed - decides whether a
        destructive item runs, and it should be checkable without a lab box.
        """
        real = network.priv_network_compare_key
        network.priv_network_compare_key = lambda profile, psk, **kwargs: (rc, says)
        try:
            return network.credential_answer("TestNet", "a-test-key-8")
        finally:
            network.priv_network_compare_key = real

    def test_matching_characters_are_reported_as_matching(self):
        answer = self._ask(0, "the caller's password and the one 'TestNet' already uses are the same characters "
                              "(both 10 long)")
        assert answer["matches"] is True and answer["readable"] is True, answer

    def test_a_difference_calls_the_profile_stale_and_never_the_settings_wrong(self):
        """A saved profile can be out of date; only a connect says whether a key works."""
        answer = self._ask(3, "'TestNet' holds a 8-character password and the caller offered a 10-character one")
        assert answer["matches"] is False and answer["readable"] is True, answer

    def test_an_unreadable_profile_is_unknown_and_never_a_mismatch(self):
        """rc=1 means "the box could not say", a different claim from "the passwords differ"."""
        answer = self._ask(1, "network compare-key unknown: no readable password for that profile")
        assert answer["matches"] is False and answer["readable"] is False, answer
        assert answer["note"], "a box that could not answer has to say why, or the next reader invents a reason"

    def test_a_helper_that_says_nothing_still_leaves_a_reader_a_way_to_tell(self):
        answer = self._ask(7, "")
        assert answer["matches"] is False and answer["readable"] is False, answer
        assert "rc=7" in answer["note"], answer

    def test_a_profile_name_this_harness_would_not_ask_about_is_refused_before_the_call(self):
        """The profile id reaches root code that builds a filename, so it is validated on this side too.

        The helper is patched with something that **refuses to run**: a name that got through would otherwise be a
        call, and a pin that only checks the returned text cannot tell a refusal from a call that happened to fail.
        """
        real = network.priv_network_compare_key
        network.priv_network_compare_key = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("asked the root helper about a name that was never validated"))
        try:
            for bad in ("", "../etc/x", "a b", "TestNet; rm -rf /", "x" * 200):
                answer = network.credential_answer(bad, "a-test-key-8")
                assert answer["readable"] is False and "not a profile name" in answer["note"], (bad, answer)
        finally:
            network.priv_network_compare_key = real

    def test_a_proven_key_is_accepted_even_though_the_saved_profile_differs(self):
        """The 10.17.90.120 case: the settings' password activated that interface, and its profile could disagree.

        Measured 2026-12-30: `nmcli --ask device wifi connect TestNet` with the settings' password answered
        `Device 'wlp131s0f0' successfully activated with '83344eb9-…'`, route unchanged.  A rule that refused on a
        difference would have refused a box that was fine, and would have said the password a person entered was
        wrong.
        """
        answer = self._ask(3, "'TestNet' holds a 8-character password and the caller offered a 10-character one")
        assert answer["matches"] is False, answer
        level, why = reach.credential_verdict(answer["matches"], readable=answer["readable"], proven=True,
                                             has_backup=False)
        assert level == "ok" and "witnessed" in why, why

    def test_matching_is_enough_on_its_own(self):
        level, why = reach.credential_verdict(True, readable=True, proven=None, has_backup=False)
        assert level == "ok" and "already uses" in why, why

    def test_a_difference_with_a_saved_copy_is_a_note_about_the_copy_not_a_diagnosis(self):
        """The refusal has to be about reachability, not about a profile that may merely be stale."""
        level, why = reach.credential_verdict(False, readable=True, proven=None, has_backup=True)
        assert level == "note" and "brought back, not stranded" in why, why
        assert "not evidence" in why, why

    def test_a_box_that_cannot_answer_is_unknown(self):
        level, why = reach.credential_verdict(False, readable=False, proven=None, has_backup=True)
        assert level == "note" and "unknown, not wrong" in why, why

    def test_the_same_unknown_without_a_saved_copy_names_the_copy_as_the_safety(self):
        level, why = reach.credential_verdict(False, readable=False, proven=None, has_backup=False)
        assert level == "note" and "what makes that survivable" in why, why

    def test_a_disagreeing_profile_refuses_only_when_nothing_was_copied_aside(self):
        """The copy taken before the forget is the safety; without it a failed join is a dark box."""
        holder = TestTheGuardAsksIt()
        refused = holder.guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True,
                                    backups=TestTheGuardAsksIt.NO_BACKUP, stored=TestTheGuardAsksIt.DIFFERENT_KEY)
        joined = " ".join(refused["reasons"])
        assert not refused["ok"], refused["reasons"]
        assert "cannot be relied on" in joined and "no copy of that profile" in joined, joined

        allowed = holder.guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True,
                                    backups=TestTheGuardAsksIt.BACKED_UP, stored=TestTheGuardAsksIt.DIFFERENT_KEY)
        assert allowed["ok"], allowed["reasons"]
        assert allowed["credentials"]["verdict"] == "note", allowed["credentials"]
        assert any("brought back, not stranded" in note for note in allowed["notes"]), allowed["notes"]

    def test_proving_the_password_in_the_guard_lets_the_same_box_through(self):
        """`GUI_TESTING_PROVE_NETWORK_KEY=1` tries the key first, on a box that cannot be stranded by the attempt."""
        holder = TestTheGuardAsksIt()
        proof = {"proven": True, "attempted": True, "rc": 0, "answer": "successfully activated",
                 "was_connected": True, "connected_after": True, "note": "the access point took the settings' password"}
        saved_prove = network.prove_credentials
        saved_env = os.environ.get(reach.PROVE_KEY)
        try:
            network.prove_credentials = lambda *a, **k: dict(proof)
            os.environ[reach.PROVE_KEY] = "1"
            result = holder.guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True,
                                       backups=TestTheGuardAsksIt.BACKED_UP, stored=TestTheGuardAsksIt.DIFFERENT_KEY)
        finally:
            network.prove_credentials = saved_prove
            if saved_env is None:
                os.environ.pop(reach.PROVE_KEY, None)
            else:
                os.environ[reach.PROVE_KEY] = saved_env
        assert result["ok"], result["reasons"]
        assert result["credentials"]["proven"] is True, result["credentials"]

class TestTheCredentialAnswerIsAskedNotGuessed:
    """What the guard is allowed to say about a password it has not proven.

    This rule used to compare text by hand, and hand-read `nmcli` output produced two false keys on 2026-12-30: a
    "37-character key" that was the 28-character field name plus the value, and an "8-character key" with digest
    `<digest of the placeholder>` that was the literal `<hidden>` NetworkManager prints to a caller it will not tell.  The box's real
    stored password, read as root from `/etc/netplan/90-NM-83344eb9-….yaml` on 10.17.90.120, is 10 characters with
    sha256 `<digest not recorded here>` - the hub's default, and the one a person typed into the settings page.  The comparison now
    runs inside the root helper, which can read a system profile's secret, and the guard receives a verdict and a
    sentence about lengths.  The helper's own behaviour is pinned in `tests/test_reboot_ladder.py`.
    """

    def test_an_unreadable_profile_is_recorded_as_unknown_and_the_item_is_still_allowed(self):
        """`cannot tell` must not become `wrong`: that is how a healthy box got refused for a made-up reason."""
        result = TestTheGuardAsksIt().guard_with(TestTheGuardAsksIt.WITH_CABLE)
        assert result["ok"], result["reasons"]
        assert result["credentials"]["readable"] is False, result["credentials"]
        assert not any("cannot be relied on" in reason for reason in result["reasons"]), result["reasons"]

    def test_the_report_says_lengths_and_never_repeats_a_password(self):
        result = TestTheGuardAsksIt().guard_with(TestTheGuardAsksIt.WITH_CABLE,
                                                 stored=TestTheGuardAsksIt.DIFFERENT_KEY)
        assert result["credentials"]["held_length"] == len(SETTINGS_KEY), result["credentials"]
        joined = " ".join(result["notes"])
        assert "8-character" in joined, joined
        dumped = json.dumps({"reasons": result["reasons"], "notes": result["notes"],
                             "credentials": result["credentials"]})
        assert SETTINGS_KEY not in dumped, "the settings' password reached the report"
        assert "abcd1234" not in dumped, "the box's password reached the report"

    def test_the_helper_sentence_about_differing_lengths_reaches_the_bundle(self):
        result = TestTheGuardAsksIt().guard_with(TestTheGuardAsksIt.WITH_CABLE,
                                                 stored=TestTheGuardAsksIt.DIFFERENT_KEY)
        assert result["ok"], result["reasons"]
        assert any("8-character" in note for note in result["notes"]), result["notes"]
