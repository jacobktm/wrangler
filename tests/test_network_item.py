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
  named, and `same_name` refuses to call `TestNet` the same network as `TestNetFront`.

Nothing here touches a box: every `nmcli` answer is the text measured from one, replayed through `run_witness`.
"""
# Every quoted `psk` here is a placeholder that says so in its own value (`a-test-key-8`, `not-a-real-key`,
# `fake-key\nline-two`), which is what `scripts/check_staged_secrets.py` asks a fixture to do.  They are compared for
# *handling* - whether a key reaches argv, stdin or a report - never for their characters, and the real key lives only
# in the hub's settings, which that script compares the repository against.  Nothing here needs an allow line.
from __future__ import annotations

import ast
import json

from pathlib import Path
from types import SimpleNamespace

from harness.cosmic import network as net
from harness.reboot import helper
from harness.setup_requirements import network_setup, verify
from hub import config as hubconfig

REPO = Path(__file__).resolve().parent.parent


def _accepted_network_keys() -> list[str]:
    """The keys `harness/config/config.py:network_config()` will accept, read out of its own source.

    This is the only way to compare the reader to the settings page without importing a box config: the membership
    test inside that function is the list, and a key missing from it is a key the hub can set and the item never sees.
    """
    tree = ast.parse((REPO / "harness/config/config.py").read_text(), filename="config.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "network_config":
            for inner in ast.walk(node):
                if isinstance(inner, ast.Compare) and isinstance(inner.ops[0], ast.In) \
                        and isinstance(inner.comparators[0], (ast.Tuple, ast.List)):
                    return [part.value for part in inner.comparators[0].elts if isinstance(part, ast.Constant)]
    raise AssertionError("network_config() no longer holds a membership test over its keys")


#: Shapes, signal levels and security strings are measured on 10.17.91.235 on 2026-12-29, including the lines that
#: cannot be named; **the network names are synthetic** - this repository keeps no network names at all.  A parser
#: pinned against a tidy fixture proves nothing about the shapes a real scan arrives with, so the oddities are kept:
#: a name at two signal levels, a name with a space in it, an empty field, extra colons, and a neighbour that starts
#: with the name being aimed at.
SCAN = """TestNet:81:*:WPA2
TestNetFront:100: :WPA3
TestNetFront-2.4G:100: :WPA2 WPA3
Printer_IoT_AP:100: :WPA2
:100: :WPA2
TestNet Rma 2.4:90: :WPA2
Hotspot:24: :WPA1 WPA2
too:many:colons:here:WPA2
"""
DEVICES = """wlp192s0:wifi:connected:TestNet
lo:loopback:connected (externally):lo
p2p-dev-wlp192s0:wifi-p2p:disconnected:
enp193s0:ethernet:unavailable:
"""
DEVICES_TWO_RADIOS = """wlp192s0:wifi:connected:TestNet
wlan0:wifi:disconnected:
enp193s0:ethernet:unavailable:
"""
ACTIVE = """TestNet:802-11-wireless:wlp192s0
lo:loopback:lo
"""
ROUTE = "default via 10.17.88.1 dev wlp192s0 proto dhcp src 10.17.91.235 metric 600"
ROUTES_TWO = ROUTE + "\ndefault via 10.17.88.1 dev enp193s0 metric 100"
PROFILES = """TestNet:802-11-wireless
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
                        lambda **k: (0, "TestNet.keyfile 412 bytes mode=0600 mtime=2026-12-30T04:00:00"))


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
        _, errors = hubconfig.validate({"network.ssid": "TestNetFront", "network.psk": "fake-key\nline-two"})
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
        #: Derived from the page's own field list, so a field added there cannot be quietly unread here.  The set is
        #: not hand-listed: it is the hub's field list, which is why adding `network.other_ssid` to the page has to be
        #: followed by teaching the reader about it - and a key the reader accepts that no page writes is drift too.
        keys = [field["path"].split(".", 1)[1] for field in hubconfig.FIELDS
                if field["path"].startswith("network.")]
        assert keys, "the settings page has no network fields, so this pin is reading nothing"
        accepted = _accepted_network_keys()
        missing = sorted(set(keys) - set(accepted))
        assert not missing, f"the settings page writes {missing} and the reader never asks for them"
        extra = sorted(set(accepted) - set(keys))
        assert not extra, f"the reader asks for {extra}, which no settings page field can supply"
        for key in keys:
            assert f'"{key}"' in reader or f"'{key}'" in reader, \
                f"the settings page writes network.{key} and the reader never asks for it"
        assert "network_config" in (REPO / "harness/cosmic/network.py").read_text()

    def test_the_helper_and_the_hub_agree_on_what_a_name_may_be(self):
        """Two validators for one field drift, and the second is the one a mistake reaches."""
        for ssid in ("TestNet", "TestNet Rma 2.4", "TestNetFront-2.4G"):
            assert helper.SSID_RE.match(ssid) and hubconfig._SSID_RE.match(ssid), ssid
        for bad in ("x" * 33, "bad;quote", "tab\there"):
            assert not helper.SSID_RE.match(bad) and not hubconfig._SSID_RE.match(bad), bad
        # 63 is the longest a WPA passphrase may be, so the boundary is worth naming in the pin: 64 is refused
        # by both, and a hub that accepted one the helper refuses would store a key that cannot be used.
        #
        # The values are shaped for length, not for secrecy, and one of them used to be a 48-character hex blob.
        # Sitting next to a variable named `psk`, that is exactly what a secret scanner is built to notice: it
        # reported this pin as a leaked `generic-api-key`, and the argument that it was only a fixture had to be made
        # by a human reading the line.  A value that reads as a placeholder on its face is the cheaper answer - the
        # pin tests the same boundaries either way, and this file is now worse at holding a real key than it was.
        for psk in ("a-test-key-8", ("a-lab-passphrase-placeholder-" * 2)[:48], "0" * 63):
            assert helper.PSK_RE.match(psk) and hubconfig._PSK_RE.match(psk), psk

    def test_the_hub_and_the_helper_agree_on_a_saved_connection_name(self):
        """One name, two validators: the page accepts it, the root-owned helper builds a filename from it.

        Stricter than an SSID on purpose - `TestNet/RMA` is a legal network name and an illegal filename - and the
        helper's rule is the one that runs as root, so the page must refuse anything it would reject.
        """
        for good in ("TestNet", "Wired-connection-1", "90-NM-bb40a6c3"):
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
        self._settings(monkeypatch, {"ssid": "TestNet", "psk": "a-test-key-8"})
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
        self._settings(monkeypatch, {"ssid": "TestNet", "psk": "a-test-key-8"})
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
        assert net.split_scan_line("TestNet:81:*:WPA2") == {"ssid": "TestNet", "signal": "81", "in_use": True,
                                                             "security": "WPA2"}
        assert not net.split_scan_line("TestNetFront:100: :WPA3")["in_use"]

    def test_lines_that_cannot_be_named_are_reported_not_dropped(self):
        assert net.split_scan_line(":100: :WPA2") is None, "a hidden network has no name to aim at"
        assert net.split_scan_line("too:many:colons:here:WPA2") is None, "an SSID with a colon breaks -t"

    def test_a_prefix_is_not_the_same_network(self):
        """The lab's scan holds `TestNet` and `TestNetFront` in one list: calling them equal aims wrong."""
        assert not net.same_name("TestNet", "TestNetFront")
        assert net.same_name("TestNetFront-2.4G", "TestNetFront-2 4G"), "OCR splits the separators"
        assert not net.same_name("", "")

    def test_a_row_matches_only_at_its_own_word_boundaries(self):
        """The Wi-Fi card's rows, matched the way the page is actually read.

        This pin used to assert the opposite: `row_reads_as("TestNetFront 100 Connected", "TestNet")` was
        "deliberate containment".  Measured on the card of 10.17.91.235 on 2026-12-29, that rule made one network
        read as six rows - `& testnet Connected .`, `7a TestNetFront Connect`,
        `TestNetFront-2.4G Connect`, `7a NeighbourT20 Connect`, `7a TestNetOther Connect`,
        `7a TestNetRma 2.4 Connect` - and a caller with six rows back refuses to click.  So the old pin did not
        describe a safety property, it described the reason the item could not be run.  Each of these rows spells its
        name as OCR gave it back - one word, or the name's first word fused with what follows it - which is what the
        token rule needs in order to keep them apart.
        """
        assert net.row_match_kind("TestNet ▂▄▆█ Connected", "TestNet") == "word"
        assert net.row_match_kind("& testnet Connected .", "TestNet") == "word", \
            "the signal bars OCR reads as `&` and `.` do not break the match"
        for neighbour in ("7a TestNetFront Connect", "TestNetFront-2.4G Connect", "7a NeighbourT20 Connect",
                          "7a TestNetOther Connect", "7a TestNetRma 2.4 Connect"):
            assert net.row_match_kind(neighbour, "TestNet") == "", \
                f"{neighbour!r} is a different network; a prefix inside a longer name is not a match"
        assert net.row_reads_as("& testnet Connected .", "TestNet")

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
                        {"ssid": "TestNet", "psk": "short"},
                        {"ssid": "TestNet", "psk": "fake\nbreak-here"},
                        {"ssid": "TestNet", "psk": "a-test-key-8", "device": "wlp192s0; rm -rf /"}):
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
        monkeypatch.setattr(net, "configured_network", lambda: {"ssid": "TestNet", "psk": "a-test-key-8",
                                                               "interface": "wlp192s0", "profile": "TestNet"})

    def test_a_saved_profile_is_loaded_back_when_the_connects_fail(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "priv_network_backups", lambda **k: (0, "TestNet.keyfile 412 bytes mode=0600"))
        seen = {}

        def fake_restore(profile, **kwargs):
            seen["profile"] = profile
            return 0, "$ nmcli connection load ... -> rc=0"

        monkeypatch.setattr(net, "priv_network_restore", fake_restore)
        report = net.rejoin()
        assert seen == {"profile": "TestNet"}, seen
        assert report["attempts"][-1]["how"] == "load the saved profile back", report["attempts"]
        assert report["attempts"][-1]["ok"] is True, report["attempts"]

    def test_the_hub_names_the_profile_when_it_is_not_the_network_name(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "configured_network", lambda: {"ssid": "TestNet", "psk": "a-test-key-8",
                                                               "profile": "TestNet-Rma"})
        monkeypatch.setattr(net, "priv_network_backups", lambda **k: (0, "TestNet-Rma.keyfile 412 bytes"))
        seen = {}
        monkeypatch.setattr(net, "priv_network_restore",
                            lambda profile, **k: seen.update(profile=profile) or (0, "loaded"))
        net.rejoin()
        assert seen == {"profile": "TestNet-Rma"}, seen

    def test_no_backup_means_no_rung_and_a_sentence_saying_so(self, monkeypatch):
        self._no_connect_anyway(monkeypatch)
        monkeypatch.setattr(net, "priv_network_backups",
                            lambda **k: (0, "no backups in /var/lib/gui-testing/profile-backups"))
        monkeypatch.setattr(net, "priv_network_restore",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("restored without a backup")))
        report = net.rejoin()
        last = report["attempts"][-1]
        assert last["ok"] is False and "no backup of 'TestNet' was taken" in last["answer"], last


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


class _Patch:
    """Set module attributes and put them back.

    Not pytest's `monkeypatch`: these pins hold the rule that decides whether a destructive item runs, so they have to
    be checkable without a lab box, and the offline runner skips pins that ask for a fixture.
    """

    def __init__(self):
        self.saved: list[tuple[object, str, object]] = []

    def __enter__(self):
        return self

    def set(self, owner, name: str, value) -> None:
        self.saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)

    def __exit__(self, *exc):
        for owner, name, value in reversed(self.saved):
            setattr(owner, name, value)
        self.saved.clear()
        return False


class TestTheBoxIsLeftOnTheNetworkItWasToldToUse:
    """`connected` is not the same claim as `connected to the network we named`.

    Measured on 10.17.91.235 (26.04) on 2026-12-30: the visible list reordered between the read that aimed a `Connect`
    and the click, the click landed on another network's row, and the box joined **that** one.  Several networks in this
    lab take the same passphrase, so the join succeeded and every witness that only asks "is there a link" said yes.
    Joining a network through the interface is still evidence that connecting works, so the run keeps that evidence;
    what it must not do is report the named network as back, or leave the box somewhere else.

    The box below answers the two questions `current_network()` asks - which profile holds the radio, and which access
    point is active - and moves when a join succeeds, so a repair is measured by what the box says afterwards.
    """

    #: The named network, and the neighbour that took its place.  Same password, different network: that is what made
    #: the wrong join look like success.
    NAMED = "TestNet"
    OTHER = "System76-Guest"

    class Box:
        """A scripted box: a state, the answers that follow from it, and a ladder that may or may not work."""

        def __init__(self, *, on: str = "other", lands: bool = True, says_ssid: bool = True,
                     active_answer: str | None = None):
            self.on = on  #: "named" or "other": which network the radio is really on
            self.lands = lands
            self.says_ssid = says_ssid  #: whether the holding profile will answer its own SSID
            self._active_answer = active_answer
            self.joined: list[str] = []
            self.witnesses: list[str] = []

        @property
        def connection(self) -> str:
            return TestTheBoxIsLeftOnTheNetworkItWasToldToUse.NAMED if self.on == "named" \
                else TestTheBoxIsLeftOnTheNetworkItWasToldToUse.OTHER

        @property
        def active(self) -> str:
            if self._active_answer is not None:
                return self._active_answer
            return f"yes:{self.connection}"

        def __enter__(self):
            patch = _Patch()
            patch.set(net, "device_states", lambda **kwargs: [{"device": "wlp131s0f0", "type": "wifi",
                                                               "state": "connected", "connection": self.connection}])
            patch.set(net, "run_witness", self._witness)
            patch.set(net, "rejoin", self._rejoin)
            self.patch = patch
            return self

        def __exit__(self, *exc):
            return self.patch.__exit__(*exc)

        def _witness(self, command, **kwargs):
            self.witnesses.append(command)
            if "802-11-wireless.ssid connection show" in command:
                if not self.says_ssid:
                    return {"command": command, "returncode": 1, "stdout": "", "stderr": "no such profile",
                            "answer": "no such profile"}
                return {"command": command, "returncode": 0, "stdout": f"802-11-wireless.ssid:{self.connection}",
                        "stderr": "", "answer": self.connection}
            if "active,ssid dev wifi" in command:
                return {"command": command, "returncode": 0, "stdout": self.active, "stderr": "", "answer": self.active}
            raise AssertionError(f"unexpected witness in this pin: {command}")

        def _rejoin(self, ssid="", psk="", device="", **kwargs):
            self.joined.append(ssid)
            if self.lands:
                self.on = "named"
            return {"connected": True, "attempts": [{"how": "ladder", "ok": self.lands}], "witness": {}}

    def test_a_profile_saved_under_its_own_name_is_not_the_wrong_network(self):
        """A connection id and an SSID are different things; comparing them as if they were is how a good box reads as a bad one."""
        box = self.Box(on="named")

        def named_profile(command, **kwargs):
            if "802-11-wireless.ssid connection show" in command:
                return {"command": command, "returncode": 0, "stdout": "802-11-wireless.ssid:TestNet",
                        "stderr": "", "answer": "TestNet"}
            return box._witness(command, **kwargs)

        with box:
            net.run_witness = named_profile
            net.device_states = lambda **kwargs: [{"device": "wlp131s0f0", "type": "wifi", "state": "connected",
                                                   "connection": "lab-office-2"}]
            where = net.current_network("TestNet", device="wlp131s0f0")
        assert where["on_expected"] is True, where
        assert where["connection"] == "lab-office-2", where
        assert box.joined == [], "reading which network this is must not join anything"

    def test_a_different_ssid_is_named_as_different(self):
        with self.Box(on="other") as box:
            where = net.current_network(self.NAMED, device="wlp131s0f0")
        assert where["on_expected"] is False, where
        assert self.OTHER in where["note"] and self.NAMED in where["note"], where["note"]

    def test_a_box_that_cannot_say_which_network_it_is_on_is_unknown_not_wrong(self):
        with self.Box(on="named", says_ssid=False, active_answer="no:TestNet\nno:System76-Guest") as box:
            where = net.current_network(self.NAMED, device="wlp131s0f0")
        assert where["on_expected"] is None, where
        assert "unknown" in where["note"], where["note"]

    def test_a_box_on_the_right_network_is_not_touched(self):
        """The repair is a network action, so it does not run when nothing is wrong."""
        with self.Box(on="named") as box:
            left = net.ensure_expected_network(self.NAMED, "a-test-key-8", device="wlp131s0f0")
        assert left["needed"] is False and left["fixed"] is True, left
        assert box.joined == [], f"a box already on the named network had its connection reloaded: {box.joined}"

    def test_a_wrong_join_is_recorded_and_the_box_is_brought_back(self):
        with self.Box(on="other") as box:
            left = net.ensure_expected_network(self.NAMED, "a-test-key-8", device="wlp131s0f0")
        assert box.joined == [self.NAMED], f"the box sat on another network and nothing was joined back: {box.joined}"
        assert left["needed"] is True and left["fixed"] is True, left
        assert "the wrong network was joined" in left["note"], left["note"]
        assert left["before"]["on_expected"] is False and left["after"]["on_expected"] is True, left

    def test_a_ladder_that_does_not_land_it_reports_the_box_as_needing_a_console(self):
        with self.Box(on="other", lands=False) as box:
            left = net.ensure_expected_network(self.NAMED, "a-test-key-8", device="wlp131s0f0")
        assert left["fixed"] is False, left
        assert "needs its console" in left["note"], left["note"]
        assert box.joined == [self.NAMED], left

    def test_an_unknown_network_is_not_repaired_by_guessing(self):
        """Switching networks because nothing could be read would be an action with no witness behind it."""
        with self.Box(on="named", says_ssid=False, active_answer="no:TestNet") as box:
            left = net.ensure_expected_network(self.NAMED, "a-test-key-8", device="wlp131s0f0")
        assert left["needed"] is False and box.joined == [], left

    def test_the_waiting_record_says_which_profile_holds_the_radio(self):
        """A `wait_until_connected` that cannot name the network it came back on is what hid this finding."""
        source = (REPO / "harness/cosmic/network.py").read_text()
        start = source.index("def wait_until_connected(")
        block = source[start:start + source[start:].index("\n\n#: NetworkManager's two different words")]
        assert '"connection":' in block, block[-700:]

    def test_the_item_records_the_wrong_join_and_still_leaves_the_box_on_the_named_network(self):
        source = (REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text()
        assert 'step="joined-another-network"' in source, "a join of the wrong SSID is assumed to be noticed"
        assert 'step="on-network"' in source, "the item never records which network the box started on"
        assert "ensure_expected_network" in source, "nothing puts the box back on the named network"
        assert "left = _leave_connected" in source and 'left["fixed"]' in source, \
            "the repair's outcome is recorded but never judged"

    def test_the_connect_click_is_aimed_from_a_fresh_read_not_a_remembered_one(self):
        """The list moved between the read and the click; the fix is to read again, and to refuse if it moved."""
        source = (REPO / "workflows/cosmic_settings/network_page.py").read_text()
        block = source[source.index("def reconnect_row("):source.index("def type_secret(")]
        click = block.index("_click_frame(")
        assert block.count("read_rows(") >= 2, "the row coordinates come from one read, taken seconds earlier"
        assert block.rindex("read_rows(", 0, click) < click, "the coordinates clicked were never re-read"
        assert "list_moved_before_click" in block, "a list that moved under the click is not recorded"

    def test_a_wrong_join_aimed_at_a_moving_card_waits_for_the_card_to_settle(self):
        """Three rules in one click: settle first, aim from the settling read, refuse if it never settles."""
        source = (REPO / "workflows/cosmic_settings/network_page.py").read_text()
        block = source[source.index("def reconnect_row("):source.index("def type_secret(")]
        assert "wait_for_settled_list(" in block, "no read of whether the card has stopped moving"
        assert block.index("wait_for_settled_list(") < block.index("_click_frame("), \
            "the point is chosen before the card is asked whether it has stopped"
        assert 'settled.get("read") or read_rows(' in block, \
            "the read that proved the card settled is discarded and a staler one taken"


class TestAJoinOfAnotherNetworkIsAcceptedAndCleanedUp:
    """The item's claim is "able to connect to a network"; the aim's miss is a finding, not that claim failing.

    Ruled on 2026-12-30 after the run of 21:13 on 10.17.90.120 (bundle `20261230T211317Z-75325e`): the page's
    `Connect` joined a neighbour that takes the same passphrase, the link came up, a saved profile exists for what
    was joined, and the old test reported that as a failure of the checklist item.  It is not: the interface
    connected to a network.  What the run owes afterwards is the truth of it in the record, the box back on the
    network the hub named, and the neighbour's profile removed - a box left reconnecting by itself to a network
    nobody chose is a change the run made and kept.

    What stays fatal, and is pinned here: a join that produced **no saved profile** (a momentary association is not
    "connected to a network"), and a deletion that would drop the very connection the box is standing on - on both
    lab boxes Wi-Fi is the only route, and `nmcli connection delete` deactivates what it removes.
    """

    NAMED = "TestNet"
    OTHER = "TestNetFront-2.4G"

    class Box:
        """A box with a profile list, an active connection, and a `nmcli` that answers only these three questions."""

        def __init__(self, *, profiles: list[str], active: list[str], refuses: bool = False,
                     helper_lands: bool = True):
            self.profiles = list(profiles)
            self.active = list(active)
            self.refuses = refuses
            self.helper_lands = helper_lands
            self.commands: list[str] = []

        def __enter__(self):
            self.patch = _Patch()
            self.patch.set(net, "run_witness", self._witness)
            self.patch.set(net, "priv_network_delete", self._helper)
            return self

        def __exit__(self, *exc):
            return self.patch.__exit__(*exc)

        def _helper(self, name, *, timeout: float = 30.0):
            self.commands.append(f"helper network delete {name}")
            if self.helper_lands and name in self.profiles and name not in self.active:
                self.profiles.remove(name)
                return 0, f"$ nmcli connection delete {name}\n'{name}' deleted"
            return 1, f"$ nmcli connection delete {name}\nError: refused"

        def _witness(self, command, **kwargs):
            self.commands.append(command)
            if "connection delete" in command:
                name = command.split()[-1].strip("'")
                if not self.refuses and name in self.profiles:
                    self.profiles.remove(name)
                    return {"command": command, "returncode": 0, "stdout": f"'{name}' deleted", "stderr": "",
                            "answer": "deleted"}
                return {"command": command, "returncode": 10, "stdout": "", "stderr": "no such setting", "answer": "fail"}
            if "--active" in command:
                out = "\n".join(f"{name}:activated" for name in self.active)
                return {"command": command, "returncode": 0, "stdout": out, "stderr": "", "answer": out}
            if "NAME,TYPE connection show" in command:
                out = "\n".join(f"{name}:Wireless" for name in self.profiles)
                return {"command": command, "returncode": 0, "stdout": out, "stderr": "", "answer": out}
            raise AssertionError(f"unexpected witness in this pin: {command}")

    def test_the_stray_profile_is_deleted_and_the_deletion_is_witnessed(self):
        with self.Box(profiles=[self.NAMED, self.OTHER], active=[self.NAMED]) as box:
            out = net.delete_profile(self.OTHER, protected=(self.NAMED,))
        assert out["deleted"] is True, out
        assert self.OTHER not in out["after"] and self.NAMED in out["after"], out
        assert any("connection delete" in c for c in box.commands), box.commands

    def test_the_network_the_hub_named_is_never_the_stray(self):
        with self.Box(profiles=[self.NAMED], active=[self.NAMED]) as box:
            out = net.delete_profile(self.NAMED, protected=(self.NAMED,))
        assert out["deleted"] is False and out.get("protected") is True, out
        assert not any("connection delete" in c for c in box.commands), \
            f"a protected profile was handed to nmcli anyway: {box.commands}"

    def test_the_connection_the_box_is_standing_on_is_not_deleted(self):
        """Wi-Fi is the only route on these boxes: deleting the live profile would drop the run's own ssh."""
        with self.Box(profiles=[self.NAMED, self.OTHER], active=[self.OTHER]) as box:
            out = net.delete_profile(self.OTHER, protected=(self.NAMED,))
        assert out["deleted"] is False and out.get("active") is True, out
        assert "active connection" in out["note"], out["note"]
        assert not any("connection delete" in c for c in box.commands), \
            f"the delete was sent anyway, taking the link under the run: {box.commands}"

    def test_a_name_that_is_not_saved_deletes_nothing_and_an_empty_name_deletes_nothing(self):
        with self.Box(profiles=[self.NAMED], active=[self.NAMED]) as box:
            missing = net.delete_profile("Never-Joined", protected=())
            empty = net.delete_profile("", protected=())
        assert missing["deleted"] is False and "not saved" in missing["note"], missing
        assert empty["deleted"] is False, empty
        assert not any("connection delete" in c for c in box.commands), box.commands

    def test_a_refused_unprivileged_delete_escalates_to_the_helper(self):
        """Measured on 10.17.90.120 on 2026-12-30: as the test user this answers `Insufficient privileges`."""
        with self.Box(profiles=[self.NAMED, self.OTHER], active=[self.NAMED], refuses=True) as box:
            out = net.delete_profile(self.OTHER, protected=(self.NAMED,))
        assert out["deleted"] is True, out
        how = [a["how"] for a in out["attempts"]]
        assert how == ["nmcli", "harness helper"], out["attempts"]
        assert any("helper network delete" in c for c in box.commands), box.commands

    def test_a_deletion_refused_on_every_path_says_so_with_both_answers(self):
        with self.Box(profiles=[self.NAMED, self.OTHER], active=[self.NAMED], refuses=True,
                      helper_lands=False) as box:
            out = net.delete_profile(self.OTHER, protected=(self.NAMED,))
        assert out["deleted"] is False, out
        assert self.OTHER in out["after"], "the witness list is what proves the profile is still there"
        assert "refused on every path" in out["note"], out["note"]
        assert len(out["attempts"]) == 2, out["attempts"]


class TestTheHelpersDeleteVerb:
    """The root side of the deletion: two refusals before any write, and argv built only from a validated name.

    `cmd_network` grew a `delete` action because the GUI join's stray profile must be removable by the run that
    created it, and as the test user that deletion answers `Insufficient privileges`.  A root verb that deletes
    anything it is told would be a new way to break a box from the harness side, so the refusals are pinned against
    a scripted `nmcli` - the fake records every argv and the pins assert on what never ran.
    """

    NAME = "TestNetFront-2.4G"

    class Runs:
        """A `subprocess.run` that answers only the three questions this verb asks."""

        def __init__(self, *, active: list[str], saved: list[str], delete_rc: int = 0):
            self.active, self.saved, self.delete_rc = active, saved, delete_rc
            self.argv: list[list[str]] = []

        def __call__(self, argv, **kwargs):
            argv = [str(part) for part in argv]
            self.argv.append(argv)
            joined = " ".join(argv)
            if "--active" in joined:
                return SimpleNamespace(returncode=0,
                                       stdout="\n".join(f"{name}:activated" for name in self.active), stderr="")
            if joined.endswith("connection show"):
                return SimpleNamespace(returncode=0, stdout="\n".join(self.saved), stderr="")
            if "connection delete" in joined:
                name = argv[-1]
                if self.delete_rc == 0:
                    return SimpleNamespace(returncode=0, stdout=f"'{name}' deleted", stderr="")
                return SimpleNamespace(returncode=self.delete_rc, stdout="", stderr="Connection deletion failed")
            raise AssertionError(f"unexpected argv in this pin: {argv}")

        def deletes(self) -> list[list[str]]:
            return [argv for argv in self.argv if "connection delete" in " ".join(argv)]

    def _ask(self, runs: Runs, payload: str) -> tuple[int, str]:
        with _Patch() as patch:
            patch.set(helper.subprocess, "run", runs)
            patch.set(helper.shutil, "which", lambda name: "/usr/bin/nmcli")
            return helper.cmd_network_delete(payload)

    def test_a_name_that_is_not_a_profile_id_never_reaches_nmcli(self):
        runs = self.Runs(active=[], saved=[])
        rc, answer = self._ask(runs, json.dumps({"name": "bad/name; rm"}))
        assert rc == 2 and "profile id" in answer, (rc, answer)
        assert runs.argv == [], f"nmcli was asked something anyway: {runs.argv}"

    def test_a_payload_that_is_not_json_or_not_an_object_runs_nothing(self):
        runs = self.Runs(active=[], saved=[])
        rc_bad, _ = self._ask(runs, "not json")
        rc_list, _ = self._ask(runs, "[]")
        assert (rc_bad, rc_list) == (2, 2), (rc_bad, rc_list)
        assert runs.argv == [], runs.argv

    def test_the_active_connection_is_refused_before_any_write(self):
        runs = self.Runs(active=[self.NAME], saved=[self.NAME])
        rc, answer = self._ask(runs, json.dumps({"name": self.NAME}))
        assert rc == 2 and "active connection" in answer, (rc, answer)
        assert runs.deletes() == [], f"the route-dropping delete ran anyway: {runs.deletes()}"

    def test_a_name_that_is_not_saved_reports_instead_of_deleting(self):
        runs = self.Runs(active=[], saved=["Something-Else"])
        rc, answer = self._ask(runs, json.dumps({"name": self.NAME}))
        assert rc == 1 and "no saved profile" in answer, (rc, answer)
        assert runs.deletes() == [], runs.deletes()

    def test_a_saved_inactive_profile_is_deleted_by_one_fixed_argv(self):
        runs = self.Runs(active=["TestNet"], saved=["TestNet", self.NAME])
        rc, answer = self._ask(runs, json.dumps({"name": self.NAME}))
        assert rc == 0, (rc, answer)
        deletes = runs.deletes()
        assert len(deletes) == 1, deletes
        argv = deletes[0]
        assert argv[0].endswith("nmcli") and argv[1:] == ["connection", "delete", self.NAME], argv

    def test_dispatch_routes_delete_to_the_delete_verb_not_the_usage_line(self):
        """`network delete` must reach `cmd_network_delete`, not fall through to the rejoin branch's refusal."""
        with _Patch() as patch:
            patch.set(helper.shutil, "which", lambda name: "/usr/bin/nmcli")
            rc, answer = helper.dispatch("network", ["delete"], stdin_text=json.dumps({"name": "bad name!"}))
        assert rc == 2 and "profile id" in answer, (rc, answer)
        assert "network expects" not in answer, "the verb is unregistered: dispatch answered with the usage line"

    def test_the_item_accepts_the_join_repairs_home_then_removes_the_stray(self):
        """Order in the live test: finding recorded, box back on the named network, neighbour deleted, then judged."""
        source = (REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text()
        body = source[source.index("def test_forgetting_a_network_and_joining_again"):]
        wrong = body.index('if where["on_expected"] is False:')
        home = body.index("ensure_expected_network(ssid, psk, device=device)", wrong)
        stray = body.index("network.delete_profile(", wrong)
        assert 'step="joined-another-network"' in body[wrong:home], "the wrong join is not recorded as a finding"
        assert home < stray, "the neighbour's profile is deleted while the box may still be standing on it"
        assert 'step="stray-profile"' in body[stray:stray + 400], "the deletion is not witnessed in the bundle"
        assert 'assert where["on_expected"]' not in body, \
            "a join of another network is failing the item again, which the ruling of 2026-12-30 says it must not"

    def test_a_join_that_leaves_no_saved_profile_is_still_a_failure(self):
        """Accepting the wrong network does not soften the item: no profile means no connection to a network."""
        source = (REPO / "tests/cosmic-settings/test_network_disconnect_rejoin.py").read_text()
        body = source[source.index("def test_forgetting_a_network_and_joining_again"):]
        assert "assert landed_on in profiles_after_join" in body, (
            "a link with no saved profile behind it would pass the connect half, and it is not what the line claims")
        join_read = body.index("profiles_after_join = network.saved_profiles()")
        repair = body.index("ensure_expected_network(ssid, psk, device=device)",
                            body.index('if where["on_expected"] is False:'))
        assert join_read < repair, "the profile list is read after the repair, so `nmcli` could have created it"


class TestARowThatNamesANeighbourIsNotTheNetwork:
    """`TestNet Front Connect` is a neighbour with a space inside its name, not the lab's network.

    Measured on this lab's air on 2026-12-30.  The scan on 10.17.90.120 answers, by signal:

        TestNet:100:WPA2   TestNetFront:100:WPA3   TestNet:87:WPA2   TestNet Rma 2.4:82:WPA2   TestNet:70:WPA2

    and the person at the box reported that a `Connect` aimed at `TestNet` joined **`TestNetFront`** (names here
    are synthetic; the join, the signal levels and the shared passphrase were not).  The token
    rule already refuses the fused name, so the only way that click is reachable is OCR splitting the name - after
    which the wanted name is one whole token and the row matches perfectly.  What separates a decoration (`Connected`,
    `Connect`, the bars read as `7a`) from the second half of a name is the box's own scan, which is why the rule asks
    the box and not the page.
    """

    #: The names measured in that scan, plus the hidden one's absence.
    #: Names measured on this lab's air on 2026-12-30 (`nmcli -t -f SSID,SIGNAL dev wifi list` on 10.17.90.120, plus
    #: the same reading on the workstation): the neighbours that make a row's leftovers mean something.
    AIR = ["TestNet", "TestNetFront", "TestNetFront-2.4G", "TestNet Rma 2.4", "TestNet Rma", "NeighbourT20",
           "TestNet Other", "Verizon_6KJ3NJ", "CBCI-FC98-2.4"]

    def test_a_neighbour_name_read_whole_never_reads_as_the_wanted_one(self):
        """The shape the token rule already refuses: the neighbour read as one word, hyphen and all."""
        from harness.cosmic.network import row_reads_as

        assert row_reads_as("TestNetFront Connect", "TestNet") is False
        assert row_reads_as("TestNetFront Connected", "TestNet") is False

    def test_a_split_neighbour_name_is_reported_as_that_neighbour(self):
        from harness.cosmic.network import name_spill, row_match_kind

        #: Read as the scan spells it there is nothing to refuse: the row is that network, matched whole.  Read with
        #: the space OCR puts at the hyphen, the wanted name becomes a perfect single-token match, and only the scan
        #: can say the next word belongs to a neighbour.
        assert row_match_kind("TestNetFront Connect", "TestNet") == "", "read whole, the token rule already refuses"
        row = "TestNet Front Connect"
        assert row_match_kind(row, "TestNet") == "word", "the row must match perfectly, or this pins nothing"
        assert name_spill(row, "TestNet", self.AIR) == "TestNetFront"

    def test_the_usual_leftover_words_are_not_a_spill(self):
        """Otherwise every row on the card becomes a refusal, which is its own kind of unwinnable item."""
        from harness.cosmic.network import name_spill

        for row in ("TestNet Connect", "TestNet Connected", "& TestNet Connected .",
                    "TestNet 7a Connect", "TestNet Connect WPA2"):
            assert name_spill(row, "TestNet", self.AIR) == "", row

    def test_a_two_character_leftover_is_the_signal_bars_not_a_name(self):
        """Measured OCR artifacts of this card are `7a` and `.`; matching those against names is pure noise."""
        from harness.cosmic.network import name_spill

        assert name_spill("7a TestNet . Connect", "TestNet", self.AIR) == ""

    def test_no_scan_means_no_saying_not_all_clear(self):
        from harness.cosmic.network import name_spill

        assert name_spill("TestNet Front Connect", "TestNet", []) == ""

    def test_a_longer_token_is_not_the_other_name_s_tail(self):
        """The rule is an exact completion, not a substring: `Front-24GX` does not spell `TestNetFront-2.4G`.

        The scanned neighbour here is `TestNetFront-2.4G`, whose tail past the wanted name is `front24g`.  A leftover
        word that *contains* that tail is not the tail: it is a different word, and refusing on it would decline rows
        for a name this box's scan never reported.
        """
        from harness.cosmic.network import name_spill

        assert name_spill("TestNet Front-24GX Connect", "TestNet", self.AIR) == ""
        assert name_spill("TestNet Front-2 4G Connect", "TestNet", self.AIR) == "TestNetFront-2.4G", \
            "read the way OCR reads it - the tail split across two words - the completion is still exact"

    def test_a_join_with_no_scan_says_the_neighbour_check_was_blind(self):
        """An empty scan is not "no neighbours"; a click that went ahead on it must record that."""
        from workflows.cosmic_settings import network_page

        class _JoinCard(TestTheConnectClickIsAimedAtWhatThePageSaysNow.Page):
            def _click_frame(self, x, y, *, note="", item_id=""):
                self.clicks.append((x, y))
                return {"commands": [f"click {x},{y}"]}

        #: The save comes **before** the patch, not after it: `_page_with_scan` writes straight onto the module
        #: (`read_rows`, `control_aim`, `scan_neighbours`, `type_secret`), so a snapshot taken after that call holds the
        #: stubs, and the `finally` would put the stubs back and call it restored.  Measured on 2026-12-30 by running
        #: the pin modules in one process: this pin leaked its page into every module after it, and
        #: `tests/test_network_page_aiming.py` and `tests/test_network_row_menu.py` lost 22 pins to a page read that
        #: was still the scripted one from here.
        saved = {name: getattr(network_page, name) for name in ("read_rows", "control_aim", "scan_neighbours",
                                                                "type_secret", "time")}
        try:
            page = self._page_with_scan([])
            report = network_page.reconnect_row(page, "TestNet", "not-a-real-key",
                                                item_id="network.forget_and_join_again")
        finally:
            for name, value in saved.items():
                setattr(network_page, name, value)
        assert report["clicked"], report
        assert report["scan_neighbours"] == 0, report
        assert "no row could be checked" in report.get("unverified_join", ""), (
            f"the record says nothing about the neighbour check having no names to work with: {report}")

    def _page_with_scan(self, neighbours):
        """A page whose only row is a clean `TestNet Connect`, with the scan scripted."""
        from workflows.cosmic_settings import network_page

        row = self._clean_row()
        page = TestTheConnectClickIsAimedAtWhatThePageSaysNow.Page([[row]],
                                                                  aim=lambda box: (box[0] + box[2] // 2,
                                                                                   box[1] + box[3] // 2))
        network_page.read_rows = lambda workflow, **kwargs: {"rows": [row],
                                                             "text": row["text"]}
        network_page.control_aim = page.aim
        network_page.scan_neighbours = lambda **kwargs: list(neighbours)
        network_page.type_secret = lambda *a, **k: SimpleNamespace(data={"typed": True}, summary="typed")
        return page

    @staticmethod
    def _clean_row():
        box = [3790, 200, 60, 20]
        return {"y": 210, "text": "TestNet Connect",
                "words": [SimpleNamespace(word="TestNet", box=[10, 200, 80, 20]),
                          SimpleNamespace(word="Connect", box=list(box))],
                "first": SimpleNamespace(word="TestNet", box=[10, 200, 80, 20])}

    def test_the_row_rule_drops_the_spilled_row_and_keeps_the_real_one(self):
        from workflows.cosmic_settings import network_page

        rows = [{"text": "TestNet Front Connect", "y": 300,
                 "words": [SimpleNamespace(word="TestNet", box=[10, 300, 80, 20]),
                           SimpleNamespace(word="Front", box=[100, 300, 70, 20]),
                           SimpleNamespace(word="Connect", box=[3790, 300, 60, 20])], "first": None},
                {"text": "TestNet Connect", "y": 400,
                 "words": [SimpleNamespace(word="TestNet", box=[10, 400, 80, 20]),
                           SimpleNamespace(word="Connect", box=[3790, 400, 60, 20])], "first": None}]
        kept = network_page.find_rows(rows, "TestNet", neighbours=self.AIR)
        assert [row["text"] for row in kept] == ["TestNet Connect"], kept
        assert rows[0].get("spills") == "TestNetFront", "the refused row must carry why it was refused"

    def test_without_a_scan_the_page_alone_would_have_clicked_it(self):
        """What the missing check costs: same rows, no scan, and the wrong row is a candidate."""
        from workflows.cosmic_settings import network_page

        rows = [{"text": "TestNet Front Connect", "y": 300,
                 "words": [SimpleNamespace(word="TestNet", box=[10, 300, 80, 20]),
                           SimpleNamespace(word="Front", box=[100, 300, 70, 20]),
                           SimpleNamespace(word="Connect", box=[3790, 300, 60, 20])], "first": None}]
        assert [row["text"] for row in network_page.find_rows(rows, "TestNet")] == [row["text"] for row in rows]

    def test_the_connect_click_refuses_a_row_that_names_a_neighbour(self):
        """End to end: nothing is clicked, and the note names the network that row really is."""
        class _Aim(TestTheConnectClickIsAimedAtWhatThePageSaysNow):
            pass

        report, page, _ = TestTheConnectClickIsAimedAtWhatThePageSaysNow()._run(
            [self._split_row()], [self._split_row()], neighbours=self.AIR)
        assert page.clicks == [] and report["clicked"] is False, report
        assert "TestNetFront" in report["note"], report["note"]
        assert report["spilled_rows"], "the refused row has to be in the record, not only in the sentence"

    @staticmethod
    def _split_row():
        box = (3790, 300, 60, 20)
        return {"y": 310, "text": "TestNet Front Connect",
                "words": [SimpleNamespace(word="TestNet", box=[10, 300, 80, 20]),
                          SimpleNamespace(word="Front", box=[100, 300, 70, 20]),
                          SimpleNamespace(word="Connect", box=list(box))],
                "first": SimpleNamespace(word="TestNet", box=[10, 300, 80, 20])}


class TestTheConnectClickIsAimedAtWhatThePageSaysNow:
    """A row that moved between the read and the click is a different network's `Connect`.

    Measured on 10.17.91.235 (26.04) on 2026-12-30: the visible list reordered before a click landed, the remembered
    coordinates fell on another row, and the box joined that network - several in this lab take the same passphrase, so
    the join succeeded.  The page function reads the list again immediately before it clicks and uses the fresh
    coordinates; when the fresh read no longer shows exactly one `Connect` in the named network's row, it clicks
    nothing.  These pins script the reads, so the rule is checkable without a lab screen.
    """

    class Page:
        """A page whose rows are scripted per read, and whose clicks are recorded rather than sent."""

        def __init__(self, reads, *, aim=lambda box: (box[0] + box[2] // 2, box[1] + box[3] // 2)):
            self.reads = list(reads)
            self.aim = aim
            self.clicks: list[tuple[int, int]] = []
            self.notes: list[str] = []
            self.artifacts = None
            self.window = object()

        def _click_frame(self, x, y, *, note="", item_id=""):
            self.clicks.append((x, y))
            self.notes.append(note)
            return {"commands": [f"click {x},{y}"]}

    @staticmethod
    def _row(text: str, link_box: tuple[int, int, int, int]):
        """A row of words at `link_box`.  A row without a `Connect` (the card's own heading) is a row too."""
        words = [SimpleNamespace(word=word, box=(link_box[0] + 10 * index, link_box[1], 40, link_box[3]))
                 for index, word in enumerate(text.split())]
        for entry in words:
            if entry.word.lower() == "connect":
                entry.box = link_box
        return {"y": link_box[1] + link_box[3] // 2, "text": text, "words": words, "first": words[0]}

    def _run(self, *reads, neighbours: list[str] | None = None):
        """Call the real `reconnect_row` over scripted reads, restoring the module afterwards.

        `neighbours` scripts what the box's own scan says is on its air.  Scripted rather than asked, because these
        pins run on the workstation: a pin must not read a radio, and an empty list here would mean "the box would not
        say", which is a different situation from the one being pinned.
        """
        from workflows.cosmic_settings import network_page

        page = self.Page(reads)
        saved = {name: getattr(network_page, name)
                 for name in ("read_rows", "control_aim", "scan_neighbours")}
        calls = {"n": 0}

        def scripted_read(workflow, **kwargs):
            #: The heading row is there so `list_is_blank` says "not blank": these pins are about coordinates moving,
            #: not about the card refusing to fill in (that state has its own pins).
            index = min(calls["n"], len(reads) - 1)
            calls["n"] += 1
            rows = [self._row("Visible networks", (20, 40, 60, 20))]
            rows.extend(reads[index])
            return {"rows": rows, "text": " ".join(row["text"] for row in rows)}

        network_page.read_rows = scripted_read
        network_page.control_aim = page.aim
        network_page.scan_neighbours = lambda **kwargs: list(neighbours or [])
        try:
            report = network_page.reconnect_row(page, "TestNet", "", item_id="network.forget_and_join_again")
        finally:
            for name, value in saved.items():
                setattr(network_page, name, value)
        return report, page, calls["n"]

    def test_a_moved_row_is_clicked_where_it_is_now_not_where_it_was(self):
        report, page, reads = self._run([self._row("TestNet Connect", (3790, 200, 60, 20))],
                                        [self._row("TestNet Connect", (3790, 900, 60, 20))])
        assert page.clicks == [(3790 + 30, 900 + 10)], (
            f"the click went to {page.clicks}: the coordinates came from a read taken before the list moved")
        assert report["list_moved_before_click"] is True, report
        assert report["re_aim"], report
        assert reads >= 2, "the list was never read again before the click"

    def test_a_row_that_has_gone_is_not_clicked_at_all(self):
        """The first read had the network; the fresh one shows a neighbour where it was.  Clicking would join that."""
        report, page, _ = self._run([self._row("TestNet Connect", (3790, 200, 60, 20))],
                                    [self._row("System76-Guest Connect", (3790, 200, 60, 20))])
        assert page.clicks == [] and report["clicked"] is False, report
        assert "not one" in report["note"], report["note"]

    def test_the_fresh_read_is_checked_against_a_fresh_scan_too(self):
        """The row moved onto a neighbour's split name, and the second read must not trust the first scan.

        Same rule on both reads, asked twice: a neighbour that appears between the reads (a scan refilling, an access
        point coming up) has to be able to stop the click.
        """
        clean = self._row("TestNet Connect", (3790, 200, 60, 20))
        split = self._row("TestNet Front Connect", (3790, 200, 60, 20))
        report, page, _ = self._run([clean], [split], neighbours=TestARowThatNamesANeighbourIsNotTheNetwork.AIR)
        assert page.clicks == [] and report["clicked"] is False, report
        assert "not one" in report["note"], report["note"]
        assert report["spilled_rows"], "the row that was refused has to be in the record"

    def test_a_moved_row_with_no_connect_link_at_all_refuses_the_click(self):
        """Zero links is as ambiguous as two: the row the first read found is not the thing to click now.

        This is the case a `len(...) > 1` guard would wave through - it has nothing to click in the named row, so the
        remembered coordinates would land on whatever neighbour moved into that space.
        """
        report, page, _ = self._run(
            [self._row("TestNet Connect", (3790, 200, 60, 20))],
            [self._row("TestNet Connected", (3790, 700, 60, 20))],
        )
        assert page.clicks == [] and report["clicked"] is False, report
        assert "0 `Connect`" in report["note"], report["note"]

    def test_two_connect_links_in_the_row_after_the_move_refuse_the_click(self):
        report, page, _ = self._run(
            [self._row("TestNet Connect", (3790, 200, 60, 20))],
            [self._row("TestNet Connect", (3790, 300, 60, 20)), self._row("TestNet Connect", (3790, 305, 60, 20))],
        )
        assert page.clicks == [] and report["clicked"] is False, report
        assert "not one" in report["note"], report["note"]
