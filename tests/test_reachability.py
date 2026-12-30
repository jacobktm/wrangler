"""Pins for the precondition that was missing when a lab box went dark.

Measured on 10.17.91.235 (26.04) on 2026-12-29, in this order:

    $ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev
    lo:loopback:unavailable:
    enp193s0:ethernet:unavailable:
    wlp192s0:wifi:connected:System76

one connected device, and it is the radio.  The forget half of checklist item 1 succeeded on that box, the join half
did not, and afterwards the hub could not reach the box, the box could not reach its own rejoin ladder, and a sweep
of every lab subnet from the hub never saw its MAC on the wired side.  The precondition that existed asked whether the
*process* would survive losing Wi-Fi; the driver was detached with `nohup setsid`, so it passed.  A detached process
on a machine nobody can reach is exactly as stuck as one holding a tty, so the question had to change to: what else
could carry this session?
"""
from __future__ import annotations

import os

from harness.cosmic import network, reach

#: exactly what that box answered, including the wired port that has no cable in it
MEASURED_DEVICES = [
    {"device": "lo", "type": "loopback", "state": "unavailable", "connection": ""},
    {"device": "enp193s0", "type": "ethernet", "state": "unavailable", "connection": ""},
    {"device": "wlp192s0", "type": "wifi", "state": "connected", "connection": "System76"},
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
            may, why = reach.may_cut_the_only_uplink(["System76"], others, destructive=True, allowed=allowed)
            _judge(may, why, others, expect_may)


    def test_a_disconnected_target_needs_no_second_route(self):
        """Nothing is being cut, so this must not refuse: the box is already off that network."""
        may, why = reach.may_cut_the_only_uplink([], [], destructive=True, allowed=False)
        assert may is True, why

    def test_a_non_destructive_run_is_not_gated_by_it(self):
        may, _ = reach.may_cut_the_only_uplink(["System76"], [], destructive=False, allowed=False)
        assert may is True


class TestTheGuardAsksIt:
    """`guard()` must refuse the destructive half on a Wi-Fi-only box before the first click.

    Nothing here uses a pytest fixture and nothing uses monkeypatch, so these run under the offline pin runner: a
    guard written in words but pinned only behind a fixture is a guard nobody can check without a lab box, and this
    is the guard that would have kept the box reachable.
    """

    ANSWERS = {
        "configured_network": lambda: {"ssid": "System76", "psk": "hunterhunter", "interface": "wlp192s0"},
        "wifi_devices": lambda: ["wlp192s0"],
        "visible": lambda device="": {"networks": [{"ssid": "System76", "signal": 70}], "unnameable": [],
                                     "in_use": ["System76"]},
        "rejoin_paths": lambda: {"ok": True, "note": "", "paths": []},
        "detached": lambda: {"detached": True},
        "active_now": lambda ssid="": ["System76"],
    }
    WLAN_ONLY = {"others": [], "routes": ["wlp192s0"], "wlan_only": True, "devices": [], "addresses": {},
                 "carriers": {}}
    WITH_CABLE = {"others": ["enp193s0"], "routes": ["wlp192s0", "enp193s0"], "wlan_only": False, "devices": [],
                  "addresses": {}, "carriers": {}}

    NO_BACKUP = ("1", "no backups in /var/lib/gui-testing/profile-backups")
    BACKED_UP = ("0", "System76.keyfile 412 bytes mode=0600 mtime=2026-12-30T04:00:00")

    def guard_with(self, reach_answer: dict[str, object], allow: bool | None = None,
                   backups: tuple[str, str] | None = None):
        """Call the real `guard()` over scripted measurements, restoring every one of them afterwards."""
        saved = {name: getattr(network, name) for name in self.ANSWERS}
        saved["reach_state"] = network.reach_state
        saved_backups = network.priv_network_backups
        saved_env = os.environ.get(reach.ALLOW_WLAN_ONLY)
        try:
            for name, value in self.ANSWERS.items():
                setattr(network, name, value)
            network.reach_state = lambda **kwargs: dict(reach_answer)
            code, text = backups if backups is not None else self.BACKED_UP
            network.priv_network_backups = lambda **kwargs: (int(code), text)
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
    forget just broke, and a rejoin needs the hub to hold a key this access point accepts (the lab's two boxes were
    measured holding different keys for the same SSID).  A saved keyfile answers both: `nmcli connection load` restores
    the profile with its secret inside it, and `nmcli connection up` reconnects with a key the harness never held.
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
                             priv_network_backups=lambda **k: (0, "System76.keyfile 412 bytes mode=0600"))
        result = holder.guard_with(TestTheGuardAsksIt.WLAN_ONLY, allow=True)
        assert result["ok"], result["reasons"]
        assert result["backup"]["has"] is True, result["backup"]
