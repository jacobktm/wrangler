"""Pins for the Wi-Fi item: the settings that name a network, the refusal, and the way back in.

The checklist's first line - ``Able to disconnect from and connect to a network.`` - is the only item in this
project that can leave the lab unreachable, so these pins are mostly about what happens **before** a click:

* the hub refuses a half-configured network: a name without a key is a one-way door, measured, because forgetting a
  network deletes the profile that held its key;
* the guard refuses when there is no proven way back in, and refuses a read of the situation never;
* the harness's own `nmcli` is not privileged (measured: `settings.modify.system auth`), so the rejoin ladder ends
  in the run's root grant, and the key goes to it on stdin - never into a command line, which this project records
  verbatim;
* the scan parsers are pinned against the strings the lab actually produced, including the lines that cannot be
  named, and `same_name` refuses to call `System76` the same network as `TestNetFront`.

Nothing here touches a box: every `nmcli` answer is the text measured from one, replayed through `run_witness`.
"""
from __future__ import annotations

import ast

from pathlib import Path

from harness.cosmic import network as net
from harness.reboot import helper
from harness.setup_requirements import network_setup, verify
from hub import config as hubconfig

REPO = Path(__file__).resolve().parent.parent

#: Everything below is text measured on 10.17.91.235 on 2026-12-29, kept verbatim including the lines that cannot
#: be named: a parser pinned against a tidy fixture proves nothing about the lab's real scan.
SCAN = """System76:81:*:WPA2
TestNetFront:100: :WPA3
TestNetFront-2.4G:100: :WPA2 WPA3
TP-Link_IoT_CC56:100: :WPA2
:100: :WPA2
TestNet Rma 2.4:90: :WPA2
HotspotJtAQ:24: :WPA1 WPA2
too:many:colons:here:WPA2
"""
DEVICES = """wlp192s0:wifi:connected:System76
lo:loopback:connected (externally):lo
p2p-dev-wlp192s0:wifi-p2p:disconnected:
enp193s0:ethernet:unavailable:
"""
DEVICES_TWO_RADIOS = """wlp192s0:wifi:connected:System76
wlan0:wifi:disconnected:
enp193s0:ethernet:unavailable:
"""
ACTIVE = """System76:802-11-wireless:wlp192s0
lo:loopback:lo
"""
ROUTE = "default via 10.17.88.1 dev wlp192s0 proto dhcp src 10.17.91.235 metric 600"
ROUTES_TWO = ROUTE + "\ndefault via 10.17.88.1 dev enp193s0 metric 100"
PROFILES = """System76:802-11-wireless
lo:loopback
Wired connection 1:802-3-ethernet
"""
#: NetworkManager's own answer about the ssh caller, reproduced exactly - `auth`, not `yes`, which is the whole
#: reason the rejoin ladder needs the run's root grant.
PERMISSIONS = """PERMISSION                                                        VALUE 
org.freedesktop.NetworkManager.enable-disable-wifi                no    
org.freedesktop.NetworkManager.network-control                    auth  
org.freedesktop.NetworkManager.settings.modify.system             auth  
org.freedesktop.NetworkManager.settings.modify.own                auth  
org.freedesktop.NetworkManager.wifi.scan                          auth  
"""


#: What else could carry the session, scripted for `harness.cosmic.reach.reachability`.  The default says a wired
#: port is up and routed, because most of these pins are about other preconditions; the wlan-only case is its own pin
#: below, and REACH_WLAN_ONLY is what the incident box actually answered: nothing.
REACH_CABLED = {"others": ["enp193s0"], "routes": ["wlp192s0", "enp193s0"], "wlan_only": False,
                "devices": [], "carriers": {}, "addresses": {}}
REACH_WLAN_ONLY = {"others": [], "routes": ["wlp192s0"], "wlan_only": True, "devices": [], "carriers": {},
                   "addresses": {}}


def answers(monkeypatch, devices: str = DEVICES, routes: str = ROUTE, permissions: str = PERMISSIONS,
            reach: dict | None = None):
    """Replay the lab's read-only answers through `run_witness`, so the parsers get the real strings."""
    table = [("dev wifi list", SCAN), ("-f DEVICE,TYPE,STATE,CONNECTION dev", devices),
             ("connection show --active", ACTIVE), ("ip route show default", routes),
             ("general permissions", permissions), ("-f NAME,TYPE connection show", PROFILES),
             ]

    def fake(command: str, *, timeout: float = 60.0) -> dict:
        for needle, stdout in table:
            if needle in command:
                return {"command": command, "returncode": 0, "stdout": stdout, "stderr": "", "answer": stdout[:200]}
        raise AssertionError(f"the guard asked a question nothing was measured for: {command!r}")

    monkeypatch.setattr(net, "run_witness", fake)
    #: `reach.reachability` asks `ip -br link`/`ip -br addr` itself rather than through `run_witness`, so replaying
    #: the nmcli answers does not script it - and an unscripted answer would make these pins read this machine's own
    #: cables.
    monkeypatch.setattr(net, "reach_state", lambda **kwargs: dict(reach if reach is not None else REACH_CABLED))
    #: `backup_state` asks the privileged helper what it has saved.  Scripted here so the pins above stay about the
    #: precondition they name; the backup requirement has its own pins in tests/test_reachability.py.
    monkeypatch.setattr(net, "priv_network_backups",
                        lambda **k: (0, "System76.keyfile 412 bytes mode=0600 mtime=2026-12-30T04:00:00"))


class TestTheSettingsNameANetworkAndAWayBackIn:
    def test_a_network_name_may_contain_a_space(self):
        """`TestNet Rma 2.4` is in the lab's scan, so a space in an SSID is normal, not a mistake."""
        document, errors = hubconfig.validate({"network.ssid": "TestNet Rma 2.4",
                                              "network.psk": "a-test-key-8"})
        assert errors == [], errors
        assert document["network"]["ssid"] == "TestNet Rma 2.4"

    def test_a_shell_metacharacter_in_a_name_is_refused(self):
        """Every witness for this item runs through a shell, so a name is validated, not quoted-and-hoped-for."""
        _, errors = hubconfig.validate({"network.ssid": "lab; rm -rf /", "network.psk": "a-test-key-8"})
        assert errors and "shell" in errors[0], errors

    def test_a_name_longer_than_80211_allows_is_refused(self):
        _, errors = hubconfig.validate({"network.ssid": "x" * 33, "network.psk": "a-test-key-8"})
        assert errors and "802.11" in errors[0], errors

    def test_a_password_is_checked_without_being_echoed(self):
        """A validation message is shown on a page and written to logs; echoing a key would leak it twice."""
        _, errors = hubconfig.validate({"network.ssid": "TestNetFront", "network.psk": "short"})
        assert errors, "a 5-character WPA key should not be accepted"
        assert not any("short" in error for error in errors), errors

    def test_a_key_with_a_newline_inside_is_refused(self):
        """The rejoin feeds the key as one stdin line to `nmcli --ask`; a newline there is two answers."""
        _, errors = hubconfig.validate({"network.ssid": "TestNetFront", "network.psk": "line1\nline2345"})
        assert errors and "newline" in errors[0], errors

    def test_a_name_without_its_key_is_refused_as_a_one_way_door(self):
        _, errors = hubconfig.validate({"network.ssid": "TestNetFront"})
        assert errors and "way back in" in " ".join(errors), errors

    def test_a_key_without_a_name_is_refused(self):
        _, errors = hubconfig.validate({"network.psk": "a-test-key-8"})
        assert errors and "no network name" in " ".join(errors), errors

    def test_the_pair_is_delivered_and_the_key_is_redacted(self):
        document = {"network": {"ssid": "TestNetFront", "psk": "a-test-key-8", "interface": "wlp192s0"}}
        assert hubconfig.dig(hubconfig.for_box(document), "network.ssid") == "TestNetFront", \
            "the item's own half reads the box's config.json, so the name has to arrive"
        assert "network.psk" in hubconfig.SECRET_PATHS, "redaction is driven by that list"
        assert "a-test-key-8" not in hubconfig.dumps_redacted(document)

    def test_the_box_reader_asks_for_every_network_setting_the_page_writes(self):
        reader = (REPO / "harness/config/config.py").read_text()
        #: Derived from the page's own field list, so a field added there cannot be quietly unread here.
        keys = [field["path"].split(".", 1)[1] for field in hubconfig.FIELDS
                if field["path"].startswith("network.")]
        assert set(keys) == {"ssid", "psk", "interface", "profile"}, keys
        for key in keys:
            assert f'"{key}"' in reader or f"'{key}'" in reader, \
                f"the settings page writes network.{key} and the reader never asks for it"
        assert "network_config" in (REPO / "harness/cosmic/network.py").read_text()

    def test_the_helper_and_the_hub_agree_on_what_a_name_may_be(self):
        """Two validators for one field drift, and the second is the one a mistake reaches."""
        for ssid in ("System76", "TestNet Rma 2.4", "TestNetFront-2.4G"):
            assert helper.SSID_RE.match(ssid) and hubconfig._SSID_RE.match(ssid), ssid
        for bad in ("x" * 33, "bad;quote", "tab\there"):
            assert not helper.SSID_RE.match(bad) and not hubconfig._SSID_RE.match(bad), bad
        # 63 is the longest a WPA passphrase may be, so the boundary is worth naming in the pin: 64 is refused
        # by both, and a hub that accepted one the helper refuses would store a key that cannot be used.
        for psk in ("a-test-key-8", "a-lab-passphrase-placeholder-" * 2, "0" * 63):
            assert helper.PSK_RE.match(psk) and hubconfig._PSK_RE.match(psk), psk

    def test_the_hub_and_the_helper_agree_on_a_saved_connection_name(self):
        """One name, two validators: the page accepts it, the root-owned helper builds a filename from it.

        Stricter than an SSID on purpose - `System76/RMA` is a legal network name and an illegal filename - and the
        helper's rule is the one that runs as root, so the page must refuse anything it would reject.
        """
        for good in ("System76", "Wired-connection-1", "90-NM-bb40a6c3"):
            assert helper.PROFILE_ID_RE.match(good) and hubconfig._PROFILE_ID_RE.match(good), good
        for bad in ("../../etc/shadow", "a/b", "", " sys", "../x", "x" * 81, "sys tem", "a b", "$HOME"):
            assert not helper.PROFILE_ID_RE.match(bad) and not hubconfig._PROFILE_ID_RE.match(bad), bad
        for too_long in ("0" * 64,):
            assert not helper.PSK_RE.match(too_long) and not hubconfig._PSK_RE.match(too_long), too_long


class TestTheGuardRefusesBeforeAnythingIsCut:
    def _settings(self, monkeypatch, values: dict):
        monkeypatch.setattr(net, "configured_network", lambda: dict(values))

    def test_no_network_named_names_the_setting_that_is_empty(self, monkeypatch):
        answers(monkeypatch)
        self._settings(monkeypatch, {})
        report = net.guard()
        assert not report["ok"] and "network.ssid" in report["reasons"][0], report

    def test_a_name_with_no_key_is_refused_as_a_one_way_door(self, monkeypatch):
        answers(monkeypatch)
        self._settings(monkeypatch, {"ssid": "TestNetFront"})
        report = net.guard()
        assert not report["ok"] and "network.psk" in " ".join(report["reasons"]), report

    def test_two_radios_and_no_interface_named_is_refused(self, monkeypatch):
        answers(monkeypatch, devices=DEVICES_TWO_RADIOS)
        self._settings(monkeypatch, {"ssid": "TestNetFront", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (0, "grant works"))
        monkeypatch.setattr(net, "detached", lambda: {"detached": True, "controlling_terminal": False,
                                                      "session_leader": True, "how": "measured"})
        report = net.guard()
        assert not report["ok"] and "2 Wi-Fi device" in " ".join(report["reasons"]), report

    def test_a_network_not_in_this_scan_is_refused_with_what_the_scan_sees(self, monkeypatch):
        answers(monkeypatch)
        self._settings(monkeypatch, {"ssid": "NowhereNet", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (0, "grant works"))
        report = net.guard()
        reasons = " ".join(report["reasons"])
        assert not report["ok"] and "not in this box's scan" in reasons and "TestNetFront" in reasons, report

    def test_no_way_back_in_refuses_the_destructive_half(self, monkeypatch):
        """The one that matters: no sudoers grant plus no nmcli authority means the box would stay offline."""
        answers(monkeypatch)
        self._settings(monkeypatch, {"ssid": "TestNetFront", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (1, "sudo: interactive authentication required"))
        assert not net.guard()["ok"], "a run that is not armed must not be allowed to disconnect anything"
        assert "no way back in" in " ".join(net.guard()["reasons"])
        assert net.guard(destructive=False)["ok"], \
            "reading the page and the scan is always allowed: the refusal is about the destructive half"

    def test_the_uplink_refuses_only_when_this_process_could_be_killed(self, monkeypatch):
        answers(monkeypatch)
        self._settings(monkeypatch, {"ssid": "System76", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (0, "grant works"))
        monkeypatch.setattr(net, "detached", lambda: {"detached": False, "controlling_terminal": True,
                                                      "session_leader": False, "how": "a tty answers"})
        report = net.guard()
        assert not report["ok"] and "controlling terminal" in " ".join(report["reasons"]), report
        monkeypatch.setattr(net, "detached", lambda: {"detached": True, "controlling_terminal": False,
                                                      "session_leader": True, "how": "no tty"})
        assert net.guard()["ok"], "`nohup setsid` is why this item is automatable at all"

    def test_a_box_whose_only_route_is_the_target_is_refused_even_when_armed(self, monkeypatch):
        """The 2026-12-29 incident, pinned: armed, detached, in scan, named, keyed - and still a one-way door.

        Measured on 10.17.91.235: the forget succeeded, the join did not, and with `wlp192s0` the only connected
        device the box became unreachable to the hub *and* to its own rejoin ladder.  `detached()` was true, which is
        why the older precondition let it through: it asked about the process, not about the machine.
        """
        answers(monkeypatch, reach=REACH_WLAN_ONLY)
        self._settings(monkeypatch, {"ssid": "System76", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (0, "grant works"))
        monkeypatch.setattr(net, "detached", lambda: {"detached": True, "controlling_terminal": False,
                                                      "session_leader": True, "how": "nohup setsid"})
        report = net.guard()
        assert not report["ok"], report
        assert "only route" in " ".join(report["reasons"]), report["reasons"]
        assert report["reach"]["wlan_only"] is True, "the bundle has to record that the route was single"
        assert net.guard(destructive=False)["ok"], "reading is still fine: the refusal is about cutting the link"

    def test_a_second_default_route_is_recorded_as_a_second_path(self, monkeypatch):
        answers(monkeypatch, routes=ROUTES_TWO)
        assert net.uplink()["interfaces"] == ["wlp192s0", "enp193s0"]

    def test_everything_measured_being_right_lets_the_item_run(self, monkeypatch):
        answers(monkeypatch)
        self._settings(monkeypatch, {"ssid": "TestNetFront", "psk": "a-test-key-8"})
        monkeypatch.setattr(net, "priv_network_check", lambda **k: (0, "network check: uid=0 nmcli=/usr/bin/nmcli"))
        monkeypatch.setattr(net, "detached", lambda: {"detached": True, "controlling_terminal": False,
                                                      "session_leader": True, "how": "measured"})
        report = net.guard()
        assert report["ok"], report
        assert report["device"] == "wlp192s0", "one radio on the box, so the device is named for the caller"
        assert report["rejoin_paths"]["ok"] and not report["rejoin_paths"]["paths"][0]["ok"], \
            "nmcli says no, the helper says yes - that is the ladder this box is in"


class TestTheRejoinLadder:
    def test_the_key_never_reaches_a_command_line(self, monkeypatch):
        """`run_witness` records command text verbatim into the bundle, so a key in a command is a key in a bundle."""
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            seen["input"] = kwargs.get("input")

            class Done:
                returncode = 0
                stdout = "Device 'wlp192s0' successfully activated with 'x'."
                stderr = ""
            return Done()

        monkeypatch.setattr(net.subprocess, "run", fake_run)
        monkeypatch.setattr(net, "unprivileged_write", lambda: (True, "settings.modify.system=yes"))
        monkeypatch.setattr(net, "wait_until_connected", lambda **k: {"connected": True, "elapsed_s": 3.1})
        result = net.rejoin(ssid="TestNetFront", psk="a-test-key-8", device="wlp192s0")
        assert result["connected"], result
        assert "a-test-key-8" not in " ".join(seen["command"]), seen
        assert seen["command"][:2] == ["nmcli", "--ask"], seen
        assert seen["input"] == "a-test-key-8\n"

    def test_when_nmcli_may_not_write_the_helper_is_asked(self, monkeypatch):
        calls = {}

        def fake_rejoin(ssid, psk, *, device="", timeout=95.0):
            calls.update({"ssid": ssid, "psk": psk, "device": device})
            return 0, "$ nmcli --ask device wifi connect TestNetFront   (the key went on stdin)"

        monkeypatch.setattr(net, "unprivileged_write", lambda: (False, "settings.modify.system=auth"))
        monkeypatch.setattr(net, "priv_network_rejoin", fake_rejoin)
        monkeypatch.setattr(net, "wait_until_connected", lambda **k: {"connected": True, "elapsed_s": 6.0})
        result = net.rejoin(ssid="TestNetFront", psk="a-test-key-8", device="wlp192s0")
        assert calls == {"ssid": "TestNetFront", "psk": "a-test-key-8", "device": "wlp192s0"}
        assert result["attempts"][0]["ok"] is False and "not attempted" in result["attempts"][0]["answer"], \
            "the unprivileged path is reported as skipped, not as a failure of NetworkManager"
        assert result["attempts"][1]["how"] == "harness helper" and result["connected"], result

    def test_a_rejoin_that_does_not_bring_the_box_back_says_so(self, monkeypatch):
        monkeypatch.setattr(net, "unprivileged_write", lambda: (False, "settings.modify.system=auth"))
        monkeypatch.setattr(net, "priv_network_rejoin", lambda *a, **k: (1, "nmcli: not authorized"))
        monkeypatch.setattr(net, "wait_until_connected",
                            lambda **k: {"connected": False, "final": {"devices": {"wlp192s0": "unavailable"}}})
        result = net.rejoin(ssid="TestNetFront", psk="a-test-key-8")
        assert not result["connected"] and "not connected after" in result["note"], result

    def test_no_key_means_nothing_was_tried(self, monkeypatch):
        monkeypatch.setattr(net, "configured_network", lambda: {})
        result = net.rejoin()
        assert result["attempts"] == [] and "nothing was tried" in result["note"], result


class TestTheScanAndNameParsers:
    def test_an_in_use_mark_is_read_as_the_uplink(self):
        assert net.split_scan_line("System76:81:*:WPA2") == {"ssid": "System76", "signal": "81", "in_use": True,
                                                             "security": "WPA2"}
        assert not net.split_scan_line("TestNetFront:100: :WPA3")["in_use"]

    def test_lines_that_cannot_be_named_are_reported_not_dropped(self):
        assert net.split_scan_line(":100: :WPA2") is None, "a hidden network has no name to aim at"
        assert net.split_scan_line("too:many:colons:here:WPA2") is None, "an SSID with a colon breaks -t"

    def test_a_prefix_is_not_the_same_network(self):
        """The lab's scan holds `System76` and `TestNetFront` in one list: calling them equal aims wrong."""
        assert not net.same_name("System76", "TestNetFront")
        assert net.same_name("TestNetFront-2.4G", "TestNetFront-2 4G"), "OCR splits the separators"
        assert not net.same_name("", "")

    def test_a_row_matches_only_at_its_own_word_boundaries(self):
        """The Wi-Fi card's rows, matched the way the page is actually read.

        This pin used to assert the opposite: `row_reads_as("TestNetFront 100 Connected", "System76")` was
        "deliberate containment".  Measured on the card of 10.17.91.235 on 2026-12-29, that rule made the lab's
        own network read as six rows - `& system76 Connected .`, `7a TestNetFront Connect`,
        `TestNetFront-2.4G Connect`, `7a NeighbourT20 Connect`, `7a TestNet Connect`,
        `7a TestNet Rma 2.4 Connect` - and a caller with six rows back refuses to click.  So the old pin did not
        describe a safety property, it described the reason the item could not be run.
        """
        assert net.row_match_kind("System76 ▂▄▆█ Connected", "System76") == "word"
        assert net.row_match_kind("& system76 Connected .", "System76") == "word", \
            "the signal bars OCR reads as `&` and `.` do not break the match"
        for neighbour in ("7a TestNetFront Connect", "TestNetFront-2.4G Connect", "7a NeighbourT20 Connect",
                          "7a TestNet Connect", "7a TestNet Rma 2.4 Connect"):
            assert net.row_match_kind(neighbour, "System76") == "", \
                f"{neighbour!r} is a different network; a prefix inside a longer name is not a match"
        assert net.row_reads_as("& system76 Connected .", "System76")

    def test_a_name_ocr_broke_across_words_still_matches(self):
        """`TestNetFront-2.4G` arrives as two words, so token equality alone would lose it."""
        assert net.row_match_kind("7a TestNetFront-2 . 4G Connect", "TestNetFront-2.4G") == "tokens"
        assert net.row_match_kind("7a TestNetFront-2 . 4G Connect", "TestNetFront") == "", \
            "and a span that stops inside the name is still not the name"


class TestTheRootGrantStaysNarrow:
    def test_the_check_action_changes_nothing_and_names_the_command(self, monkeypatch):
        monkeypatch.setattr(helper.shutil, "which", lambda name: "/usr/bin/nmcli")
        rc, out = helper.dispatch("network", ["check"], stdin_text="")
        assert rc == 0 and "--ask" in out and "stdin" in out, out
        assert "uid=" in out, "the answer proves which identity the grant reached, which is the whole question"

    def test_a_box_without_nmcli_says_no_rejoin_is_possible(self, monkeypatch):
        monkeypatch.setattr(helper.shutil, "which", lambda name: None)
        rc, out = helper.dispatch("network", ["check"], stdin_text="")
        assert rc == 1 and "no nmcli" in out, out

    def test_the_helper_refuses_a_name_or_key_outside_its_shape(self, monkeypatch):
        import json as _json

        def explode(*args, **kwargs):
            raise AssertionError(f"the helper ran a command for a payload it should have refused: {args}")

        monkeypatch.setattr(helper.subprocess, "run", explode)
        for payload in ({"ssid": "", "psk": "a-test-key-8"},
                        {"ssid": "x" * 33, "psk": "a-test-key-8"},
                        {"ssid": "System76", "psk": "short"},
                        {"ssid": "System76", "psk": "line\nbreak-here"},
                        {"ssid": "System76", "psk": "a-test-key-8", "device": "wlp192s0; rm -rf /"}):
            rc, out = helper.dispatch("network", ["rejoin"], stdin_text=_json.dumps(payload))
            assert rc == 2 and "refused" in out, (payload, out)
        rc, out = helper.dispatch("network", ["rejoin"], stdin_text="not json")
        assert rc == 2 and "nothing was run" in out, out

    def test_the_helper_gives_the_key_on_stdin_and_never_echoes_it(self, monkeypatch):
        seen = {}

        def fake_run(command, **kwargs):
            seen["command"] = command
            seen["input"] = kwargs.get("input")

            class Done:
                returncode = 0
                stdout = "success"
                stderr = ""
            return Done()

        monkeypatch.setattr(helper.subprocess, "run", fake_run)
        import json as _json
        rc, out = helper.dispatch("network", ["rejoin"],
                                  stdin_text=_json.dumps({"ssid": "TestNetFront", "psk": "a-test-key-8",
                                                          "device": "wlp192s0"}))
        assert rc == 0, out
        assert seen["command"] == ["nmcli", "--ask", "device", "wifi", "connect", "TestNetFront",
                                   "ifname", "wlp192s0"], seen
        assert seen["input"] == "a-test-key-8\n"
        assert "a-test-key-8" not in out, "the helper's answer goes into a log; the key must not"

    def test_the_sudoers_grant_names_one_command_and_not_nmcli(self):
        """Root is for putting networking back, and the grant must not become a general `nmcli` grant."""
        script = (REPO / "pytest.sh").read_text()
        block = script.split('cat > "$sudoers_tmp" <<SUDOERS', 1)[1].split("\nSUDOERS", 1)[0]
        assert "$PRIV_BIN" in block, "the rule that lets the harness reach root at all"
        assert "nmcli" not in block, (
            "a direct nmcli grant would let the test user do the destructive half as root as well, and the "
            "checkbox would stop being a claim about the GUI")

    def test_the_item_refuses_itself_without_stopping_the_suite(self, tmp_path, monkeypatch):
        """`kind: config` missing entries block a whole run in pytest.sh; a missing network must not."""
        (tmp_path / "config.json").write_text('{"llm": {"provider": "ollama"}}', encoding="utf-8")
        report = network_setup(tmp_path)
        assert not report["configured"] and "one-way door" in report["reason"], report
        assert not any(entry.get("kind") == "config" and "network" in entry["name"]
                       for entry in verify((), root=tmp_path)["missing"]), \
            "no test network means one checklist line has nothing to connect to, not a box that cannot run"

    def test_a_configured_network_is_reported_by_name_without_its_key(self, tmp_path):
        (tmp_path / "config.json").write_text('{"network": {"ssid": "TestNetFront", "psk": "a-test-key-8"}}',
                                              encoding="utf-8")
        report = network_setup(tmp_path)
        assert report["configured"] and report["ssid"] == "TestNetFront" and report["password_set"]
        assert "a-test-key-8" not in str(report), "a preflight report is printed and logged"


class TestTheSavedProfileIsTheLastWayHome:
    """The rejoin ladder's last rung is the profile copy - and only if one was taken.

    Both other rungs need the hub to hold a key this access point accepts, and nothing earlier proves it does.  A
    saved copy carries the network's own secret, so it works when the hub's is wrong, and it needs nobody at a screen.
    It is tried last, and never claimed when absent.
    """

    def _no_connect_anyway(self, monkeypatch):
        monkeypatch.setattr(net, "unprivileged_write", lambda: (False, "NetworkManager refuses this caller"))
        monkeypatch.setattr(net, "priv_network_rejoin", lambda *a, **k: (1, "connection failed: secrets invalid"))
        monkeypatch.setattr(net, "wait_until_connected",
                            lambda device="", timeout=1.0: {"connected": False, "devices": [],
                                                            "default_route_interfaces": []})
        monkeypatch.setattr(net, "configured_network", lambda: {"ssid": "System76", "psk": "a-test-key-8",
                                                               "interface": "wlp192s0", "profile": "System76"})

    def test_a_saved_profile_is_loaded_back_when_the_connects_fail(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "priv_network_backups", lambda **k: (0, "System76.keyfile 412 bytes mode=0600"))
        seen = {}

        def fake_restore(profile, **kwargs):
            seen["profile"] = profile
            return 0, "$ nmcli connection load ... -> rc=0"

        monkeypatch.setattr(net, "priv_network_restore", fake_restore)
        report = net.rejoin()
        assert seen == {"profile": "System76"}, seen
        assert report["attempts"][-1]["how"] == "load the saved profile back", report["attempts"]
        assert report["attempts"][-1]["ok"] is True, report["attempts"]

    def test_the_hub_names_the_profile_when_it_is_not_the_network_name(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "configured_network", lambda: {"ssid": "System76", "psk": "a-test-key-8",
                                                               "profile": "System76-RMA"})
        monkeypatch.setattr(net, "priv_network_backups", lambda **k: (0, "System76-RMA.keyfile 412 bytes"))
        seen = {}
        monkeypatch.setattr(net, "priv_network_restore",
                            lambda profile, **k: seen.update(profile=profile) or (0, "loaded"))
        net.rejoin()
        assert seen == {"profile": "System76-RMA"}, seen

    def test_no_backup_means_no_rung_and_a_sentence_saying_so(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "priv_network_backups",
                            lambda **k: (0, "no backups in /var/lib/gui-testing/profile-backups"))
        monkeypatch.setattr(net, "priv_network_restore",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("restored without a backup")))
        report = net.rejoin()
        last = report["attempts"][-1]
        assert last["ok"] is False and "no backup of 'System76' was taken" in last["answer"], last


class TestTheCopyIsTakenBeforeTheClickThatNeedsIt:
    """A profile can only be copied while it still exists, so the copy has to be the first thing the run does.

    The 2026-12-29 incident was survivable only because someone could walk to the box.  The rung that does not need
    that - a copy of the profile, put back and brought up again - exists for one moment before a forget, and a test
    that clicks `Forget` first has already thrown the way away.  Taking the copy was measured on 10.17.90.120 on
    2026-12-30: that box has no profile **file** to copy (`/etc/NetworkManager/system-connections` is empty; the
    profile lives in `/etc/netplan/90-NM-83344eb9-….yaml`), so the helper asks NetworkManager for its own settings and
    writes them in keyfile form - 299 bytes at mode 0600, holding the network's 10-character passphrase.

    These pins are about ordering in the item's own source, because the step itself needs a desktop and a live
    NetworkManager, and an ordering rule that nothing checks is a rule that quietly stops holding.
    """

    def test_the_forget_test_copies_the_profile_before_it_opens_anything(self):
        """Scoped to the one test that deletes anything: an ordering check across the whole file proves nothing.

        The first draft of this pin searched the module for `open_row_menu(` and found the *other* test's call, so it
        compared a position in one test against a position in another and passed whatever the code did.
        """
        module = ast.parse((REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text())
        body = next(node for node in module.body
                    if isinstance(node, ast.FunctionDef) and node.name == "test_forgetting_a_network_and_joining_again")
        calls = [(node.lineno, ast.unparse(node.func)) for node in ast.walk(body) if isinstance(node, ast.Call)]
        copy_line = [line for line, func in calls if func.endswith("network.back_up")]
        assert copy_line, "the test that forgets a network never copies its profile"
        first_click = min(line for line, func in calls
                          if func.endswith(("open_row_menu", "press_row_item", "confirm_dialog")))
        assert max(copy_line) < first_click, (f"the profile is copied on line {max(copy_line)}, after the first "
                                              "click on an already-deletable profile")

    def test_a_box_on_one_route_is_refused_when_the_copy_did_not_happen(self):
        source = (REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text()
        assert "wlan_only" in source and 'not saved["has"]' in source, \
            "the copy's absence is assumed to be noticed, but nothing in the test looks at it"

    def test_the_copy_is_recorded_where_a_person_can_see_it(self):
        source = (REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text()
        assert 'step="profile-backup"' in source, "a copy nobody recorded is a copy that did not happen"

    def test_the_helper_writes_keyfile_text_rather_than_copying_whatever_it_finds(self):
        """The profile's bytes are not portable: on Ubuntu the profile is a netplan file, not a keyfile."""
        assert "_keyfile_text" in (REPO / "harness/reboot/helper.py").read_text()
        assert "system-connections" in (REPO / "harness/reboot/helper.py").read_text(), \
            "the keyfile directory is still tried first, which is where the other case lives"
