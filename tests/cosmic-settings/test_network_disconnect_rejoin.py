"""Checklist item 1: "Able to disconnect from and connect to a network."

    Able to disconnect from and connect to a network.

This line carried the note "the Wi-Fi connect/disconnect item would take the hub's own network away mid-run: no
runner that survives its own network being switched off" for a year, and two things had to be measured before the
checkbox could be honest:

* **the runner does survive it.**  `scripts/lab-run.sh` starts the driver with `nohup setsid` and every witness runs
  on the box, so a lost uplink costs the hub's watcher, not the run.  `network.detached()` asks that rather than
  assuming it, and `network.guard()` refuses the item if the answer is no.
* **the way back exists before the button is pressed.**  Measured on 10.17.91.235 (26.04) on 2026-12-29: a
  user-requested deactivate is sticky (zero reconnection attempts until a reboot after one that worked), and
  forgetting a network deletes the profile that held its key.  So `guard()` demands a named network **and** its
  password, plus a proven rejoin path, and the ladder in `rejoin()` runs in every `finally:`.

What settles the verdict is the box's own record, never a screenshot:

* `network.deactivation_events()` - NetworkManager's audit of the request (`result=`), whether it **refused** that
  caller (`reason="Not authorized to deactivate connections"`), and the device lines that show the connection
  actually came down (`state change: activated -> deactivating`);
* `nmcli connection show` - the saved profiles, which is how "forgotten" is witnessed;
* `network.wait_until_connected()` - the radio's answer, device state plus a default route.

The launch context is part of this item, not an implementation detail.  Measured the same day on this same card:
three GUI `Disconnect` clicks logged `result="fail"` with no state change, while the same click in a window the
person had opened themselves logged `result="success"` and took the link down.  The app started from an ssh command
ran in that ssh session's cgroup, where polkit answers `auth`; the same user's app started through the user manager
is granted (`harness/cosmic/launch.py`).  So both tests ask NetworkManager what the launched app may do, and skip -
they do not report a product fault for a rig condition.

The connect half is deliberately driven through the **forget** path, because that is the only moment at which the
interface is *known* to offer `Connect` and to need the key.  What a GUI `Disconnect` alone is worth was measured on
10.17.91.235 on 2026-12-29 (run `20261230T004238Z-f6e5bf`): the click produced
`audit: op="connection-deactivate" name="TestNet" pid=4644 uid=1000 result="success"` and
`device (wlp192s0): state change: activated -> deactivating (reason 'user-requested')`, the device was still
`disconnected` with no default route 90.7 s later, and the box was answering `connected TestNet` again 4 min 44 s
after the click while every join rung the harness had was refused or empty - so NetworkManager put it back, and that
delay is an upper bound, not a measured reconnect timer.  Waiting on a daemon that may or may not rejoin a saved
profile would make the daemon, not the interface, the thing being tested.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic import network
from harness.cosmic.keyring import locked as keyring_locked
from workflows.cosmic_settings import network_page

#: Which upstream checkbox these tests are evidence for, written as the upstream text verbatim.  The join is a
#: quotation, never a row position (`scripts/checklist_join.py`).
CHECKLIST = {
    "Able to disconnect from and connect to a network.": ["network.disconnect_is_witnessed",
                                                          "network.forget_and_join_again"],
}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic_settings, pytest.mark.destructive]

#: How long a rejoin gets.  Measured: association plus DHCP on the lab's access point settles in a few seconds;
#: the 90 s in `network.REJOIN_BUDGET_S` is the harness's own ladder budget.
RECONNECT_BUDGET_S = 90.0

#: The row menu item that removes the profile.  Measured on 2026-12-29: the menu reads `Disconnect`, `Settings`,
#: `Share network`, `Forget this network`, and only a click on an empty part of the card closes it.
FORGET_ITEM = "Forget this network"


def _ready(settings, artifacts, item_id: str) -> tuple[str, str, str]:
    """Everything that must be true before a click, and a skip that names whatever was missing.

    Returns `(ssid, psk, device)`.  Nothing here asserts about the product: a missing setting, an unreadable
    service or a caller NetworkManager will not obey are all harness conditions, and each is a skip whose text
    could be re-checked by the person reading the run.
    """
    #: The `settings` fixture owns the session's one window and already opened it, so this does not open a second:
    #: one window per session is this suite's rule (`tests/cosmic-settings/conftest.py`).
    if not getattr(settings, "window", None):
        pytest.skip("the session has no COSMIC Settings window to click in")

    #: Which session the app landed in, because that is what polkit judged.  Read back from /proc, not inferred.
    launches = list(getattr(settings, "launches", []) or [])
    permission = network.caller_permissions()
    artifacts.save_detection(item_id, "detect", {"launches": launches, "permissions": permission},
                             step="launch-context")
    if not permission["readable"]:
        pytest.skip(f"NetworkManager would not say what a launched app may do: {permission['note']}")
    if not permission["allowed"]:
        pytest.skip(f"NetworkManager answers {permission['deactivate']!r} for {network.DEACTIVATE_PERMISSION} in "
                    f"the tree an app is started in, so a `Disconnect` here would measure our launch context and "
                    f"not the control (app scopes this run started: {[entry.get('scope') for entry in launches]})")

    key = keyring_locked()
    artifacts.save_detection(item_id, "detect", key, step="keyring-locked")
    if key["locked"] is None:
        pytest.skip(f"the secrets service would not say whether the login keyring is locked: {key['note']}")

    #: The profile copy, taken **before** the guard is asked.  `guard()` refuses a box whose radio is its only route
    #: unless a saved keyfile already exists, and a profile can only be copied while it still exists, so asking the
    #: guard first is a deadlock: measured on 10.17.90.120 on 2026-12-30, both these tests skipped with the opt-in set
    #: and the reason named a backup the run had never been allowed to take.
    settings_document = network.configured_network()
    profile = network.backup_profile_name(settings_document.get("ssid", ""))
    saved = network.back_up(profile) if profile else {
        "requested": False, "has": False,
        "note": "no network is named in this box's settings, so there is no profile to copy aside"}
    artifacts.save_detection(item_id, "detect", saved, step="profile-backup")

    allow = network.guard(destructive=True)
    artifacts.save_detection(item_id, "detect", allow, step="guard")
    if not allow["ok"]:
        pytest.skip("this box may not be disconnected from anything: " + "; ".join(allow["reasons"]))

    on_card = network_page.open_wifi_page(settings, item_id=item_id)
    if not on_card.success:
        pytest.skip(f"the Wi-Fi card is not showing: {on_card.summary}")

    connected = network.wait_until_connected(device=allow["device"], timeout=10.0)
    if not connected["connected"]:
        pytest.skip(f"the box is not connected to anything to disconnect from: {connected['devices']}")
    #: And which network that is.  Measured on 10.17.91.235 (26.04) on 2026-12-30, a `Connect` aimed at one row landed
    #: on another after the list reordered, and the box sat on a different SSID - several networks in this lab take the
    #: same passphrase, so it looked connected.  Clicking `Disconnect` on the network the settings name, when the box is
    #: somewhere else, would measure a row that is not this box's uplink, so the run says which network it is on and
    #: stops.  A box that cannot say is not "somewhere else": that reading is kept and the item goes ahead.
    where = network.current_network(allow["ssid"], device=allow["device"])
    artifacts.save_detection(item_id, "detect", where, step="on-network")
    if where["on_expected"] is False:
        pytest.skip(f"this box is on {where['connection']!r} ({', '.join(where['active_ssids']) or 'no SSID answer'}), "
                    f"not the {allow['ssid']!r} the settings name: a `Disconnect` here would not be cutting this "
                    "box's uplink, and a run that joins something else afterwards proves nothing about that name")
    #: One read of the settings for the whole ladder: the profile copied above, the name clicked, and the password used
    #: to come back must be the same three values, so a second read here would be a second chance to disagree.
    return allow["ssid"], settings_document.get("psk", ""), allow["device"]


def _leave_connected(artifacts, item_id: str, ssid: str, psk: str, device: str) -> dict[str, Any]:
    """The part of this item that protects the box: it is never left off the network, and never left on the wrong one.

    Two different failures live here.  The box can be **down** - the reason `guard()` demanded a way back before any
    click - and it can be **up on another network**, which is quieter and was measured on 10.17.91.235 on 2026-12-30
    when the visible list reordered before a click landed and the box joined a different SSID (several networks in this
    lab take the same passphrase).  Both are repaired through the same ladder, both are recorded, and the caller
    asserts on the report rather than on a device state that cannot tell the two apart.
    """
    if not network.wait_until_connected(device=device, timeout=5.0)["connected"]:
        ladder = network.rejoin(ssid=ssid, psk=psk, device=device)
        artifacts.save_detection(item_id, "cleanup", ladder, step="rejoin-ladder")
    final = network.wait_until_connected(device=device, timeout=RECONNECT_BUDGET_S)
    artifacts.save_detection(item_id, "cleanup", final, step="final-state")
    left = network.ensure_expected_network(ssid, psk, device=device)
    artifacts.save_detection(item_id, "cleanup", left, step="expected-network")
    #: A box left down is this harness failing to have a way back; a box left on the wrong network is the same class of
    #: failure, and both need the console rather than a green row.
    if not final["connected"]:
        raise AssertionError(f"the box is left UNCONNECTED ({final['devices']}): this item's guard required a proven "
                             "way back before anything was clicked, so a run that ends down is a harness failure and "
                             "this box needs the console")
    if not left["fixed"]:
        raise AssertionError(f"the box is left off {ssid!r}: {left['note']}")
    return left


def test_disconnect_is_witnessed_by_networkmanager(settings, artifacts):
    """COSMIC's own `Disconnect`, judged by NetworkManager's record of the request and of what it did."""
    ssid, psk, device = _ready(settings, artifacts, "network.disconnect_is_witnessed")
    started = time.strftime("%H:%M:%S")
    try:
        menu = network_page.open_row_menu(settings, ssid, item_id="network.disconnect_is_witnessed")
        if not menu.success:
            pytest.skip(f"the row menu for {ssid!r} did not open: {menu.summary}")
        pressed = network_page.press_row_item(settings, "Disconnect", item_id="network.disconnect_is_witnessed")
        assert pressed.success, pressed.summary

        events = network.deactivation_events(since=started)
        #: Sampling is recorded here and asserted on nothing.  Measured on 2026-12-29: nine `nmcli device` samples
        #: across six seconds showed `connected` throughout a deactivate that NetworkManager undid by itself, so a
        #: sample can miss the event entirely - the journal is the witness, and the samples are context.
        samples = network.device_states()
        artifacts.save_detection("network.disconnect_is_witnessed", "verify",
                                 {"events": events, "device_samples": samples}, step="disconnect-witness")

        assert events["readable"], (f"NetworkManager's journal was unreadable, so nothing about this click can be "
                                    f"concluded: {events['note']}")
        assert events["requested"], (f"NetworkManager recorded no deactivation request for a `Disconnect` on "
                                     f"{ssid!r} since {started}")
        if events["refused"]:
            pytest.skip(f"NetworkManager refused our request ({events['refused'][0].get('reason', 'no reason')}): "
                        "the app was not running where that operation is granted, so this run says nothing about "
                        "the control")
        took_effect = any("activated -> deactivating" in entry["line"] for entry in events["device"])
        assert took_effect, (f"NetworkManager accepted the request and its own record shows no device state change: "
                             f"requests={[entry.get('result') for entry in events['requested']]}, "
                             f"device lines={[entry['line'] for entry in events['device']][:4]}")
    finally:
        _leave_connected(artifacts, "network.disconnect_is_witnessed", ssid, psk, device)


def test_forgetting_a_network_and_joining_again(settings, artifacts):
    """`Forget this network` deletes the profile, and the GUI's own `Connect` brings it back with the held key.

    This is the half that makes the checkbox mean what it says, and it is three controls, not one: the row's kebab,
    its `Forget this network`, and the `Forget` button of the dialog that follows.  After a GUI `Disconnect` the saved profile is still
    there, and NetworkManager put this box back on its own (measured: still `disconnected` at 90.7 s, connected
    again by 4 min 44 s, with every harness join rung refused or empty), so waiting for a `Connect` row would test
    the daemon rather than the interface.  Forgetting removes the profile, which is the state in which the row has
    to offer `Connect` and ask for the key.  It is also the item's one-way door: the profile is what held the key,
    which is why `guard()` refuses this item without `network.psk`.
    """
    ssid, psk, device = _ready(settings, artifacts, "network.forget_and_join_again")
    item_id = "network.forget_and_join_again"

    #: **Before the first click**: a profile can only be copied while it still exists, and the copy is the one way
    #: home that survives both a lost passphrase and a hub holding a key this access point will not take.  `guard()`
    #: already refuses a single-route box with no copy; on any box the copy is taken anyway, because this item is the
    #: one that deletes the original.  Measured on 10.17.90.120 the same day: that box keeps no profile file to copy
    #: (its profile is `/etc/netplan/90-NM-83344eb9-….yaml`), so the helper writes the copy from NetworkManager's own
    #: settings, and its NetworkManager refuses `connection load` - the copy is put back by rebuilding the profile.
    profile = network.backup_profile_name(ssid)
    saved = network.back_up(profile)
    artifacts.save_detection(item_id, "detect", {"profile": profile, **saved}, step="profile-backup")
    if not saved["has"] and network.reach_state()["wlan_only"]:
        pytest.skip(f"{ssid!r}'s profile could not be copied aside and this box's only route is that network: "
                    f"{saved['copy_answer']}")

    before = network.saved_profiles()
    if ssid not in before:
        pytest.skip(f"{ssid!r} has no saved profile (profiles: {before}), so there is nothing to forget and the "
                    "join would not be evidence of a GUI connect")
    started = time.strftime("%H:%M:%S")
    try:
        menu = network_page.open_row_menu(settings, ssid, item_id=item_id)
        if not menu.success:
            pytest.skip(f"the row menu for {ssid!r} did not open: {menu.summary}")
        pressed = network_page.press_row_item(settings, FORGET_ITEM, item_id=item_id)
        assert pressed.success, pressed.summary

        #: The menu item is half the action.  Measured on 10.17.91.235 on 2026-12-29, driving the box by hand:
        #: `Forget this network` raises `Forget this Wi-Fi network?` ("You'll need to enter a password again to use
        #: this Wi-Fi network in the future."), and until its own `Forget` button is pressed NetworkManager logs no
        #: `settings-delete`, the profile is still listed and the link stays up.  Pressing Enter does nothing either.
        #: The first attempt at this item stopped at the menu item and read the profile still being there as a broken
        #: control; it was the tool stopping halfway.
        confirm = network_page.confirm_dialog(settings, item=FORGET_ITEM, item_id=item_id)
        assert confirm["clicked"], (f"nothing answered the confirmation `{FORGET_ITEM}` raised: {confirm['note']}; "
                                    "with the dialog unanswered nothing is deleted, so the profile checks below "
                                    "would witness nothing")

        gone = network.saved_profiles()
        assert ssid not in gone, f"NetworkManager still lists a profile for {ssid!r} after `Forget`: {gone}"

        #: **Down, and witnessed down, before anything is joined.**  Deleting a profile does not necessarily drop the
        #: live connection that was using it, and in the run of 2026-12-30 16:04 on 10.17.90.120 the very first sample
        #: after the join attempt already showed a link - so the harness had never seen the network be absent, and
        #: "the link is back" proved nothing about the click.  If the card is still holding the network after the
        #: forget, the page's own `Disconnect` is what takes it down: the same control the first half of this item
        #: judges.  If it cannot be gotten down, the join is not attempted and the item says why, because a join that
        #: was not needed cannot be credited to a button.
        down = network.wait_until_disconnected(device=device, ssid=ssid, timeout=network.DISCONNECT_BUDGET_S)
        artifacts.save_detection(item_id, "verify", down, step="forget-left-link")
        if not down["disconnected"]:
            menu = network_page.open_row_menu(settings, ssid, item_id=item_id)
            if menu.success:
                network_page.press_row_item(settings, "Disconnect", item_id=item_id)
                down = network.wait_until_disconnected(device=device, ssid=ssid, timeout=network.DISCONNECT_BUDGET_S)
                artifacts.save_detection(item_id, "verify", down, step="down-before-join")
            if not down["disconnected"]:
                raise AssertionError(
                    f"{ssid!r} is still being held after `Forget` and after `Disconnect` ({down.get('note')}): with the "
                    "network never gone, a later `Connect` cannot be told apart from the state that was already there, "
                    "so this run does not attempt the join rather than report one it did not witness")

        joined = network_page.reconnect_row(settings, ssid, psk, item_id=item_id)
        assert joined["clicked"], f"no `Connect` could be aimed at {ssid!r}'s own row: {joined.get('note')}"
        back = network.wait_until_connected(device=device, timeout=RECONNECT_BUDGET_S)
        where = network.current_network(ssid, device=device)
        events = network.deactivation_events(since=started)
        #: Read here, **before anything is repaired**.  Measured on 10.17.90.120 the same day, in the run this pin
        #: exists to stop: the page's `Connect` joined `TestNetFront-2.4G`, the harness then ran its own command-line
        #: ladder, which created a profile for `TestNet` - and the old version of this test asked "is a profile saved"
        #: after that repair, so the checklist line was satisfied by `nmcli`, not by the page.  A saved profile is a
        #: guarantee this item must leave intact, so it is checked against the state the GUI join produced, and only
        #: afterwards is the box put right.
        profiles_after_join = network.saved_profiles()
        artifacts.save_detection(item_id, "verify", {"profiles_before": before, "profiles_after_forget": gone,
                                                     "back": back, "on_network": where, "journal": events,
                                                     "profiles_after_join": profiles_after_join,
                                                     "join": {key: joined.get(key) for key in
                                                              ("aim", "row", "list_moved_before_click",
                                                               "scan_neighbours", "spilled_rows", "unverified_join")}},
                                 step="forget-and-join")
        assert back["connected"], (f"the GUI `Connect` did not bring a link back at all: {back['devices']}, "
                                   f"holding {back.get('connection')!r}")
        #: **What the connect half has to witness.**  Checklist item 1 says "able to disconnect from and connect to a
        #: network", so the claim being judged is that the page can bring a network up.  The witness for that is the
        #: system's own: the link went down and came back, NetworkManager names the connection it holds, and a saved
        #: profile exists for it, which is what makes it a network rather than a momentary association.  **Which**
        #: network that is matters enormously - to the box, and to the aim rule - but a join the page performed on a
        #: neighbour is still a join the page performed, so a wrong target is recorded as a finding about this
        #: harness's aim and cleaned up afterwards, not reported as the settings failing to connect.
        #:
        #: What is *not* accepted, and stays fatal: a link that was never down (the join above refuses to run in that
        #: case), a rejoin the harness performed itself with `nmcli`, and a join whose network the box cannot name.
        if where["on_expected"] is None:
            artifacts.save_detection(item_id, "verify", where, step="which-network-is-unknown")
            pytest.skip(f"the box came back on a link but could not say which network it is on "
                        f"({where['note']}): a join whose network cannot be named cannot be reported as a join at all")
        landed_on = str(where["profile_ssid"] or where["connection"] or "")
        assert landed_on in profiles_after_join, (
            f"the box came back on {landed_on!r} with no saved profile for it: the page's `Connect` produced a link "
            f"that would not survive a reboot, which is not what 'able to connect to a network' claims "
            f"(profiles at that moment: {profiles_after_join})")
        if where["on_expected"] is False:
            #: The finding in full, because it is the harness's aim failing on a list that reorders, and the item's own
            #: claim is unaffected by it.  Measured on 10.17.90.120 on 2026-12-30: the row OCR read as
            #: `7a TestNet Connect`, the network joined was a neighbour whose name OCR had clipped, and several
            #: networks on this lab's air take the same passphrase, so the join *worked*.
            artifacts.save_detection(item_id, "verify", where, step="joined-another-network")
            #: **Back on the named network first, neighbour deleted second, in that order, and the reason is the
            #: route.**  On both lab boxes Wi-Fi is the only uplink, and `nmcli connection delete` also deactivates the
            #: connection it removes: deleting this neighbour's profile while the box is standing on it cuts the only
            #: path back to this run's own ssh.  `ensure_expected_network` is repair, not proof - the verdict above was
            #: already read from the state the GUI join produced - so taking the box home before the deletion is not
            #: trading the witness for safety.
            home = network.ensure_expected_network(ssid, psk, device=device)
            artifacts.save_detection(item_id, "cleanup", home, step="home-before-stray-delete")
            #: The neighbour's profile goes whether or not it pre-dates this test: the 21:13 run joined a neighbour
            #: that the 13:59 run of the same day had already left behind, because an earlier version refused to delete
            #: anything that was in the pre-run profile list - which protected exactly the stray it should have removed.
            #: What stays protected is the network the hub named: deleting that one is never cleanup.
            stray = network.delete_profile(str(where["connection"]), protected=(ssid,))
            artifacts.save_detection(item_id, "cleanup", stray, step="stray-profile")
            assert stray["deleted"], (
                f"the join left a profile for {stray['requested']!r} that could not be removed, so the box would "
                f"reconnect to a network nobody named: {stray['note']}")

        #: Repair, then finish.  Everything above was judged on the state the GUI join produced; from here the harness
        #: only makes sure the box is left where it was found, and if this step reports `needed: true` that is itself
        #: the record that the GUI join did not put the box on the named network.
        left = _leave_connected(artifacts, item_id, ssid, psk, device)
        assert left["fixed"], f"the box was not left on {ssid!r}: {left['note']}"
    finally:
        _leave_connected(artifacts, item_id, ssid, psk, device)
