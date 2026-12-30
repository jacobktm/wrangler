"""Pins for reading NetworkManager's journal about a disconnect: request versus effect.

The journal text in these pins is the real thing, taken from 10.17.91.235 (26.04) on 2026-12-29 at 15:06, the window
opened by clicking the Wi-Fi card's `Disconnect`:

    2026-12-29T15:06:19-07:00 pop-os NetworkManager[1267]: <info>  [1798581979.9280] audit:
        op="connection-deactivate" uuid="bb40a6c3-..." name="System76" pid=4282 uid=1000

twice, and nothing else in the fifteen seconds around it: no `deactivating device`, no state transition.  Meanwhile
`nmcli device` reported `wlp192s0 connected System76` and a default route at every sample for over six seconds.  What
that means for the checklist item depends on the control (the same deactivate issued to an actor NetworkManager
authorises), and both halves have to stay readable in the record, so the split is pinned here.

The control answered, and it rewrote the finding.  The same click, three minutes later, from a window the person had
opened themselves, was granted, and the device came down:

    15:40:59  audit: op="connection-deactivate" … pid=6586 uid=1000 result="success"
    15:40:59  device (wlp192s0): state change: activated -> deactivating (reason 'user-requested', sys_ifindex 3)
    15:40:59  device (wlp192s0): state change: deactivating -> disconnected (reason 'user-requested')

while the harness's own attempts carried NetworkManager's refusal, which the first version of this parser threw away:

    15:39:01  audit: op="connection-deactivate" … pid=6048 uid=1000 result="fail"
              reason="Not authorized to deactivate connections"

So the disconnect that "did nothing" was a request NetworkManager had refused, and the refusal was about **how the test
started the app**: a window launched from an ssh command lives in that ssh session's cgroup, where polkit answers
`auth`, and one launched from the desktop lives in the user's own tree, where it answers `yes` (`nmcli general
permissions` said exactly that, both times, for the same uid).  The product was fine; the harness was testing a less
privileged app than a person clicks.  These pins keep the refusal in the record so that cannot happen quietly again.
"""
from __future__ import annotations

from harness.cosmic import network

REQUEST = ('2026-12-29T15:06:19-07:00 pop-os NetworkManager[1267]: <info>  [1798581979.9280] audit: '
           'op="connection-deactivate" uuid="bb40a6c3-9edf-494c-b194-27fff9ce64a0" name="System76" pid=4282 uid=1000')
#: the real state-change lines, from the previous boot of 10.17.91.235 at 15:08:51 - the only deactivate in that
#: boot that took the link down
DEVICE_DOWN = ("2026-12-29T15:08:51-07:00 pop-os NetworkManager[1267]: <info>  [1798582131.2338] device "
               "(wlp192s0): state change: activated -> deactivating (reason 'user-requested', sys_ifindex 3)")
DEVICE_OFF = ("2026-12-29T15:08:51-07:00 pop-os NetworkManager[1267]: <info>  [1798582131.3158] device "
              "(wlp192s0): state change: deactivating -> disconnected (reason 'user-requested')")
BOOT_UP = ("2026-12-29T14:58:28-07:00 pop-os NetworkManager[1267]: <info>  [1798581508.7742] device (wlp192s0): "
           "Activation: starting connection 'System76'")
#: verbatim, the harness's own `Disconnect` click at 15:39:01: NetworkManager recorded the request and refused it
REFUSED = ('2026-12-29T15:39:01-07:00 pop-os NetworkManager[1257]: <info>  [1798583941.5858] audit: '
           'op="connection-deactivate" uuid="bb40a6c3-9edf-494c-b194-27fff9ce64a0" name="System76" pid=6048 '
           'uid=1000 result="fail" reason="Not authorized to deactivate connections"')
#: verbatim, the person's own click at 15:40:59, which NetworkManager granted
GRANTED = ('2026-12-29T15:40:59-07:00 pop-os NetworkManager[1257]: <info>  [1798584059.2210] audit: '
           'op="connection-deactivate" uuid="bb40a6c3-9edf-494c-b194-27fff9ce64a0" name="System76" pid=6586 '
           'uid=1000 result="success"')


class TestTheSplit:
    def test_a_request_is_not_an_effect(self):
        parsed = network.parse_journal_deactivations("\n".join([REQUEST, REQUEST, BOOT_UP]))
        assert len(parsed["requested"]) == 2, parsed
        assert parsed["device"] == [], ("no device deactivation in this window: reading the audit line as the event "
                                        "would turn \"COSMIC asked\" into \"the link went down\"")

    def test_the_asking_process_is_kept_because_it_says_who_acted(self):
        parsed = network.parse_journal_deactivations(REQUEST)
        found = parsed["requested"][0]
        assert found.get("name") == "System76" and found.get("pid") == "4282" and found.get("uid") == "1000", found
        assert found.get("uid") == "1000", ("uid 1000 is the desktop session's COSMIC Settings: this proves the "
                                            "request came from the GUI, not from the harness's own commands")

    def test_a_real_device_deactivation_is_recognised_as_one(self):
        """The wording matters: this NetworkManager writes `state change: ... -> deactivating`, not
        `deactivating device`, and a parser that guesses the phrase reports a real disconnect as nothing."""
        parsed = network.parse_journal_deactivations("\n".join([REQUEST, DEVICE_DOWN, DEVICE_OFF]))
        assert len(parsed["requested"]) == 1 and len(parsed["device"]) == 2, parsed

    def test_unrelated_lines_are_not_counted(self):
        assert network.parse_journal_deactivations(BOOT_UP) == {"requested": [], "device": [], "refused": []}


class TestTheVerdictOnEachRequest:
    """A refused request is a different fact from a granted one, and the first parser dropped the difference."""

    def test_a_refusal_is_kept_with_the_reason_the_daemon_gave(self):
        parsed = network.parse_journal_deactivations(REFUSED)
        found = parsed["requested"][0]
        assert found.get("result") == "fail", found
        assert found.get("reason") == "Not authorized to deactivate connections", found
        assert parsed["refused"] == [found], parsed

    def test_a_granted_request_is_not_reported_as_refused(self):
        parsed = network.parse_journal_deactivations(GRANTED)
        assert parsed["requested"][0].get("result") == "success", parsed
        assert parsed["refused"] == [], parsed

    def test_a_refused_request_never_counts_as_an_effect(self):
        parsed = network.parse_journal_deactivations("\n".join([REFUSED, BOOT_UP]))
        assert parsed["device"] == [] and len(parsed["refused"]) == 1, parsed

    def test_the_state_change_line_is_not_mistaken_for_a_refusal(self):
        """The reason field uses single quotes there (`reason 'user-requested'`) and there is no `result=` at all."""
        parsed = network.parse_journal_deactivations(DEVICE_DOWN)
        assert parsed["requested"] == [] and parsed["refused"] == [] and len(parsed["device"]) == 1, parsed

    def test_a_run_whose_requests_were_refused_says_it_invalidates_the_measurement(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 0, "stdout": "\n".join([REFUSED, REFUSED]), "stderr": "",
            "answer": "…"})
        events = network.deactivation_events(since="15:38:55")
        assert events["readable"] and len(events["refused"]) == 2, events
        assert "were refused by NetworkManager" in events["note"], events["note"]
        assert "says nothing about the control" in events["note"], (
            "the record must not leave a reader to conclude the control does nothing: NetworkManager would not "
            "listen to this caller")


class TestTheWitness:
    def test_an_empty_but_readable_journal_says_so_as_an_absence(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 0, "stdout": BOOT_UP, "stderr": "", "answer": "…"})
        events = network.deactivation_events(since="15:06:17")
        assert events["readable"] and events["requested"] == [] and events["device"] == []
        assert "no deactivation request" in events["note"], events["note"]

    def test_an_unreadable_journal_is_a_gap_and_not_an_absence(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 1, "stdout": "", "stderr": "No space left on device", "answer": "…"})
        events = network.deactivation_events(since="15:06:17")
        assert events["readable"] is False and events["requested"] == []
        assert events["returncode"] == 1, events
        assert "says nothing about whether anything was disconnected" in events["note"], events["note"]

    def test_journal_text_that_happens_to_say_not_authorized_is_still_a_read_journal(self, monkeypatch):
        """Measured failure mode: NetworkManager writes `not authorized` in its own audit lines.

        The first version of this witness grepped stdout for that phrase and reported a journal that had answered
        perfectly (rc=0, 8 lines) as unreadable - which would have hidden the very evidence the disconnect item needs.
        """
        line = REQUEST + " result=not authorized"
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 0, "stdout": line, "stderr": "", "answer": "..."})
        events = network.deactivation_events(since="15:06:17")
        assert events["readable"] is True, events
        assert len(events["requested"]) == 1, events
        assert events["lines"] == 1, events

    def test_the_measured_window_parses_as_request_without_effect(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 0, "stdout": "\n".join([REQUEST, REQUEST]), "stderr": "",
            "answer": "…"})
        events = network.deactivation_events(since="15:06:17")
        assert events["readable"] and len(events["requested"]) == 2 and events["device"] == []
        assert events["requested"][0]["uid"] == "1000"


class TestAskingPermissionsOfTheContextTheAppRunsIn:
    """`nmcli general permissions` answers about the caller's login session, and the two contexts differ.

    Measured on 10.17.91.235 (26.04) on 2026-12-29, same uid both times: a process in the ssh session's cgroup was
    told `network-control:auth`, and the same user's process started through the user manager was told
    `network-control:yes`.  A GUI test that starts its app the first way is testing an app a person never has.
    """

    TEXT = ("org.freedesktop.NetworkManager.network-control:auth\n"
            "org.freedesktop.NetworkManager.settings.modify.system:auth\n"
            "org.freedesktop.NetworkManager.wifi.scan:auth")

    def test_the_permission_lines_parse_without_losing_the_answer(self):
        found = network.parse_permissions(self.TEXT)
        assert found["org.freedesktop.NetworkManager.network-control"] == "auth", found

    def test_the_question_is_asked_in_the_app_context_by_default(self, monkeypatch):
        asked = []

        def fake(command, **kwargs):
            asked.append(command)
            return {"command": command, "returncode": 0, "stdout": self.TEXT, "stderr": "", "answer": "…"}

        monkeypatch.setattr(network, "run_witness", fake)
        answer = network.caller_permissions()
        assert "systemd-run --user" in asked[0], asked
        assert answer["deactivate"] == "auth" and answer["allowed"] is False, answer

    def test_yes_is_the_only_answer_that_counts_as_allowed(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 0,
            "stdout": "org.freedesktop.NetworkManager.network-control:yes", "stderr": "", "answer": "…"})
        answer = network.caller_permissions()
        assert answer["allowed"] is True and answer["deactivate"] == "yes", answer

    def test_no_answer_is_a_gap_not_a_refusal(self, monkeypatch):
        monkeypatch.setattr(network, "run_witness", lambda command, **kwargs: {
            "command": command, "returncode": 1, "stdout": "", "stderr": "not authorized to call GetPermissions",
            "answer": "…"})
        answer = network.caller_permissions()
        assert answer["readable"] is False and answer["allowed"] is False, answer
        assert "no permissions answered" in answer["note"], answer
