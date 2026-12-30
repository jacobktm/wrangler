r"""Append-only guard: a settings document that lands on a box must land private, and the hub must say so.

Two measurements, both from 2026-12-30:

1. 10.17.90.120's `gui-testing/config.json` was **0664** after a push whose own hub record claimed
   "0600 on the box".  `umask 077` only decides the mode of a file that gets *created*; `cat >` leaves an existing
   file's mode alone, and that file had been created by `setup.sh`.  It holds this lab's Wi-Fi passphrase and the
   login password, so a record quoting an intention instead of measuring the result is how a suite starts lying about
   secrecy.
2. The same box had no `network` section at all, because the settings push belongs to a **hub-submitted** run and
   `scripts/lab-run.sh` never performs it.  Checklist item 1 then skipped with a reason blaming a hub that had named
   the network two days earlier.  `harness.config.config.settings_provenance()` is what turns "the section is empty"
   into an answer about which of the two happened.

Written to be runnable by the offline pin shim: no fixtures, `sys`/`json`/`pathlib`/`subprocess` imported at module
level.
"""

import json
import pathlib
import subprocess
import sys

repo = pathlib.Path(__file__).resolve().parents[1]
for name in ("hub", "harness"):
    if str(repo / name) not in sys.path:
        sys.path.insert(0, str(repo))

from hub import config as hubconfig          # noqa: E402
from hub import worker as hubworker          # noqa: E402


class Ran:
    """A `subprocess.run` stand-in that records calls and answers from a table keyed by the remote command."""

    def __init__(self, answers):
        self.calls = []
        self.answers = answers

    def __call__(self, argv, **kwargs):
        joined = " ".join(argv)
        self.calls.append(argv)
        for needle, (stdout, rc) in self.answers.items():
            if needle in joined:
                return subprocess.CompletedProcess(argv, rc, stdout=stdout, stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


class TestThePushedFileIsPrivate:
    def test_the_command_sets_the_mode_rather_than_assuming_it(self):
        """`umask` alone does not change an existing file, and the pushed file usually already exists."""
        joined = " ".join(hubconfig.push_argv("system76@10.17.90.120", "gui-testing/config.json"))
        assert "umask 077" in joined, "a newly created file would be world-readable"
        assert "chmod 600" in joined, ("umask cannot help a file that already existed - measured as mode 0664 "
                                       "after a push the hub recorded as 0600")

    def test_the_record_carries_the_mode_measured_on_the_box(self):
        ran = Ran({"cat >": ("", 0), "stat -c %a": ("600\n", 0), "python3 -c": ('{"network": {"ssid": "x"}}', 0)})
        real = hubworker.subprocess.run
        hubworker.subprocess.run = ran
        try:
            record = hubworker.push_dut_config("system76@10.17.90.120", {"network": {"ssid": "x", "psk": "y"}})
        finally:
            hubworker.subprocess.run = real
        assert record["pushed"] is True, record
        assert record["box_mode"] == "600", record
        assert "NOT private" not in record["note"], record["note"]

    def test_a_world_readable_result_is_called_out_in_its_own_record(self):
        """The exact measured state: pushed successfully, mode 0664, holding a passphrase."""
        ran = Ran({"cat >": ("", 0), "stat -c %a": ("664\n", 0), "python3 -c": ('{"network": {"ssid": "x"}}', 0)})
        real = hubworker.subprocess.run
        hubworker.subprocess.run = ran
        try:
            record = hubworker.push_dut_config("system76@10.17.90.120", {"network": {"ssid": "x", "psk": "y"}})
        finally:
            hubworker.subprocess.run = real
        assert record["box_mode"] == "664", record
        for part in ("NOT private", "passphrase"):
            assert part in record["note"], f"{part!r} missing from {record['note']!r}"

    def test_an_unknown_mode_is_reported_as_unknown_not_as_600(self):
        ran = Ran({"cat >": ("", 0), "stat -c %a": ("unreadable\n", 0)})
        real = hubworker.subprocess.run
        hubworker.subprocess.run = ran
        try:
            record = hubworker.push_dut_config("system76@10.17.90.120", {"network": {"ssid": "x", "psk": "y"}})
        finally:
            hubworker.subprocess.run = real
        assert record["box_mode"] == "unknown", record
        assert "NOT private" in record["note"], record["note"]

    def test_the_measured_note_never_carries_a_value(self):
        """A record about a secret-bearing file must not quote the secret."""
        ran = Ran({"cat >": ("", 0), "stat -c %a": ("600\n", 0), "python3 -c": ("{}", 0)})
        real = hubworker.subprocess.run
        hubworker.subprocess.run = ran
        try:
            record = hubworker.push_dut_config("system76@10.17.90.120",
                                               {"network": {"ssid": "TestNet", "psk": "not-a-real-key-one"}})
        finally:
            hubworker.subprocess.run = real
        text = json.dumps(record, sort_keys=True)
        assert "not-a-real-key-one" not in text, "the record leaks the passphrase it was describing"


class TestAnEmptySectionSaysWhoFailed:
    def test_the_provenance_names_the_file_its_mode_and_its_sections(self):
        """Names and a mode, never values: the caller has to be able to tell 'unset' from 'never delivered'."""
        from harness.config import config as dutconfig

        written = pathlib.Path("/tmp/opencode/pinned-box-config.json")
        written.parent.mkdir(parents=True, exist_ok=True)
        written.write_text(json.dumps({"network": {"ssid": "TestNet", "psk": "not-a-real-key-two"},
                                       "llm": {"provider": "ollama"}, "empty": {}}))
        written.chmod(0o600)
        real = dutconfig._config_path
        dutconfig._config_path = lambda: written
        try:
            report = dutconfig.settings_provenance()
        finally:
            dutconfig._config_path = real
        assert report["exists"] is True
        assert "network" in report["sections"] and "llm" in report["sections"], report
        assert report["mode"] == "0o600", report
        assert "not-a-real-key-two" not in json.dumps(report), "the provenance report carries a value"

    def test_a_world_readable_settings_file_is_a_finding_on_its_own(self):
        from harness.config import config as dutconfig

        written = pathlib.Path("/tmp/opencode/pinned-box-config-0664.json")
        written.write_text(json.dumps({"network": {"ssid": "a", "psk": "b"}}))
        written.chmod(0o664)
        real = dutconfig._config_path
        dutconfig._config_path = lambda: written
        try:
            report = dutconfig.settings_provenance()
        finally:
            dutconfig._config_path = real
            written.unlink(missing_ok=True)
        assert report["mode"] == "0o664", report
        assert "passphrase" in report.get("note", ""), report

    def test_no_file_at_all_says_the_hub_could_not_have_delivered_it(self):
        from harness.config import config as dutconfig

        real = dutconfig._config_path
        dutconfig._config_path = lambda: pathlib.Path("/tmp/opencode/there-is-no-such-config.json")
        try:
            report = dutconfig.settings_provenance()
        finally:
            dutconfig._config_path = real
        assert report["exists"] is False
        assert "never" in report.get("note", "").lower(), report

    def test_the_guard_s_reason_names_the_file_it_read(self):
        """A skip that blames the hub has to say which file it consulted, or the reader chases the wrong thing.

        Every box-reading call is stubbed here: this pin runs on the workstation, and a guard asked offline must not
        go and touch a lab box to explain why it is refusing.
        """
        from harness.cosmic import network as net

        real = {name: getattr(net, name) for name in
                ("configured_network", "wifi_devices", "visible", "reach_state", "active_now",
                 "device_states", "rejoin_paths", "credential_state", "backup_state")}
        net.configured_network = lambda: {}
        net.wifi_devices = lambda: ["wlp131s0f0"]
        net.visible = lambda device="": {"networks": [], "note": ""}
        net.reach_state = lambda: {"others": [], "wlan_only": False}
        net.active_now = lambda ssid="": []
        net.device_states = lambda: []
        net.rejoin_paths = lambda: {"ok": True, "paths": []}
        net.credential_state = lambda ssid, psk: {"matches": None, "readable": False, "answer": ""}
        net.backup_state = lambda name: {"has": False, "path": "", "note": ""}
        try:
            report = net.guard(ssid="", psk="", destructive=False)
        finally:
            for name, value in real.items():
                setattr(net, name, value)
        reason = " ".join(report["reasons"])
        assert "config.json" in reason, reason
        for needle in ("hub_push_settings.sh",):
            assert needle in reason, f"{needle!r} missing: the reader is left to guess how to fix it: {reason!r}"
