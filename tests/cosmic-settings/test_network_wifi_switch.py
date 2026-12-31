"""The Wi-Fi radio switch: turning the wireless off and on from the page, and what the box says each time.

This answers a question the upstream checklist does not ask, so it answers its **own** line in
`docs/additions/cosmic-settings.md` - joined by the `CHECKLIST` declaration below, like every other claim:
item 1's line is about disconnecting from and connecting to a *network*, and a radio switch is a different control
with a different blast radius - it takes every network on that radio down at once.
On these boxes that also means taking the box off its only route, which is why this test is `destructive` and why it
refuses before pressing rather than after.

Where the control is, measured on 10.17.90.120 (24.04) on 2026-12-30, bundle `20261230T201421Z-2cc0cf`: the Wi-Fi
card draws a row of its own for it, the label read at `[2725, 327, 31, 10]`, and the control is a pill at
`[3280, 315, 42, 24]`.  **tesseract reads no word there at all** - which is why the word-based rule
(`harness/cosmic/rows.switch_shapes`) reported "no switch shape on the page at all" about a page that visibly has one,
and why this test aims with the pixel rule (`toggle_aim_for`) instead.

What the two states look like, from the frames archived around a real press in bundle `20261230T201506Z-9db575`: on is
that pill filled with the theme's accent colour (652 pixels), off is the same place drawn in neutral grey (640 pixels
of (141, 141, 141), 0 accent) with the box itself moved 7 px as the knob slid.  So the state is read from the frame and
the radio is read from NetworkManager, and **both** are required for a pass: a press that changed one and not the other
is a finding about the page or the daemon, not a pass for the other half.

Why the CLI is not enough here, measured the same day: `nmcli radio wifi off` from an ssh session answers
`Not authorized`, while NetworkManager grants `enable-disable-wifi` to the tree a launched app starts in - the switch
exists for the GUI, so the GUI is what gets tested.  And why the box's permission is asked first: pressing a switch
the daemon would refuse measures polkit, not the control.

What is deliberately **not** asserted: what the card draws for its lists while the radio is off.  Measured on this box
the `Visible networks` heading is absent in both readings - before and after the cycle - because every name in its scan
already has a saved profile here, and the known row stayed listed with the radio off.  A single box's air cannot
establish what that section means, so the reading is recorded and the verdict rests on the two witnesses above.
"""
from __future__ import annotations

import os
import time

import pytest

from harness.cosmic import network
from harness.cosmic.network import radio_state, wait_for_radio
from harness.cosmic.reach import ALLOW_WLAN_ONLY, may_cut_the_only_uplink, reachability
from harness.cosmic.rows import content_box, toggle_aim_for, toggle_state_at
from harness.gui.ocr import OcrUnavailable, words_in_region
from workflows.cosmic_settings import network_page

#: Which upstream checkbox this is evidence about: none, which is why the id below is declared in
#: `checklists/beyond-checklist.json`.  The join is a quotation, never a row position (`scripts/checklist_join.py`).
CHECKLIST = {"Able to turn the Wi-Fi radio off and back on.": ["added.network_wifi_switch"]}
CHECKLIST_OBSERVED = {}

ADDED_SWITCH = "added.network_wifi_switch"

pytestmark = [pytest.mark.cosmic_settings, pytest.mark.destructive]

ITEM = "network.wifi_switch"

#: How long the page is given to repaint the switch after a press.  Not a budget invented for luck: the frames show the
#: repaint had happened by the first read after the click's own settle, and the click's settle is already seconds.  The
#: reads are spaced because the question is when the drawing changed, not whether it eventually did.
REPAINT_BUDGET_S = 8.0
REPAINT_READ_S = 1.0

#: How long the box is given to be connected again afterwards.  The radio coming back is not the same as the uplink
#: coming back: association and DHCP settle in seconds on this access point (measured), and the harness's own ladder
#: budget is `network.REJOIN_BUDGET_S`.
BACK_BUDGET_S = 90.0


def _switch_aim(settings, item_id: str, *, step: str) -> dict:
    """The radio switch's aim and drawn state, read from the frame - or the reason there is neither.

    The pixel rule is used and the word rule is reported alongside it, because the disagreement between the two *is*
    the measurement that made this test possible: on this page tesseract emits no word where the toggle is.
    """
    frame, _ = settings._shoot(item_id, "detect", step)
    if frame is None or not getattr(settings, "window", None):
        return {"found": False, "note": "no frame or no window: the page was not looked at"}
    box = content_box(settings.window)
    try:
        words = words_in_region(frame, box)
    except OcrUnavailable as error:
        return {"found": False, "note": f"the page could not be read: {error}"}
    aim, pairing = toggle_aim_for(frame, words, network_page.WIFI_CARD_LABEL, box=box)
    if aim is None:
        return {"found": False, "note": pairing, "words": len(words)}
    return {"found": True, "aim": aim, "pairing": pairing, "words": len(words)}


def _state_after_press(settings, item_id: str, aim: list[int], *, phase: str) -> dict:
    """Read the switch's drawn state until it changes or the page stops repainting.

    The region is wider than the pill on purpose: the pill's own box moves by 7 px between the states as its knob
    slides, and a rule aimed at one position would read the other state as "no switch here".
    """
    region = [int(aim[0]) - 55, int(aim[1]) - 28, 110, 56]
    started = time.monotonic()
    reads = []
    while time.monotonic() - started < REPAINT_BUDGET_S:
        frame, _ = settings._shoot(item_id, "verify", f"{phase}-{len(reads) + 1}")
        if frame is None:
            reads.append({"state": "unknown", "note": "no frame", "elapsed_s": 0.0})
            break
        state, why = toggle_state_at(frame, region)
        reads.append({"state": state, "note": why, "elapsed_s": round(time.monotonic() - started, 1)})
        if state != "unknown":
            break
        time.sleep(REPAINT_READ_S)
    return {"region": region, "reads": len(reads), "state": reads[-1]["state"], "detail": reads}


def test_the_wifi_switch_turns_the_radio_off_and_on(settings, artifacts):
    """Press the card's switch twice, and let the drawing and NetworkManager each answer once per press."""
    #: One window per session: the `settings` fixture owns it, so this does not open another.
    if not getattr(settings, "window", None):
        pytest.skip("the session has no COSMIC Settings window to click in")

    #: Would the daemon obey the app this harness launched?  Measured: an ssh-started app is refused
    #: `enable-disable-wifi`, an app started through the user manager is granted it.
    permission = network.caller_permissions()
    artifacts.save_detection(ITEM, "detect", permission, step="permissions")
    if not permission["readable"]:
        pytest.skip(f"NetworkManager would not say what a launched app may do: {permission['note']}")
    if not permission["radio_allowed"]:
        pytest.skip(f"NetworkManager answers {permission['radio']!r} for {network.RADIO_PERMISSION} in the tree the "
                    "app starts in, so pressing the switch would measure polkit and not the control")

    start = radio_state()
    artifacts.save_detection(ITEM, "detect", start, step="radio-before")
    if not start["readable"]:
        pytest.skip(f"the radio's state cannot be read, so there is no witness: {start['note']}")
    if start["hard_blocked"]:
        pytest.skip("the radio is hard blocked: no software switch can turn it on, so the cycle cannot be completed")

    #: Pressing this switch takes down every network on the radio at once.  On a box whose only route is that radio,
    #: that is the whole box, so the same allowance item 1 asks for applies - stated by the person driving the box, in
    #: this run's environment, and never assumed by the test.
    #:
    #: And the same order: the profile is copied **before** the guard is asked, because the guard requires the copy and
    #: a profile can only be copied while it exists.  A radio cycle deletes nothing, but a join that fails after the
    #: radio comes back strands the box exactly as a forget does, and this copy is the way back that needs nobody at a
    #: screen and no correct key in the hub's settings.
    document = network.configured_network()
    profile = network.backup_profile_name(document.get("ssid", ""))
    saved = network.back_up(profile) if profile else {"requested": False, "has": False,
                                                     "note": "no network is named in this box's settings, so there is "
                                                             "no profile to copy aside"}
    artifacts.save_detection(ITEM, "detect", saved, step="profile-backup")

    allowed = os.environ.get(ALLOW_WLAN_ONLY, "").strip().lower() in ("1", "true", "yes")
    guard = network.guard(destructive=True)
    uplink = may_cut_the_only_uplink(active=network.active_now(guard.get("ssid", "")),
                                     others=reachability()["others"], destructive=True, allowed=allowed)
    artifacts.save_detection(ITEM, "detect", {"guard": guard, "uplink": uplink[0], "why": uplink[1]}, step="guard")
    if not guard["ok"]:
        pytest.skip("this box may not be taken off its network: " + "; ".join(guard["reasons"]))
    if not uplink[0]:
        pytest.skip(uplink[1])
    device = guard["device"]

    card = network_page.open_wifi_page(settings, item_id=ITEM)
    if not card.success:
        pytest.skip(f"the Wi-Fi card is not showing: {card.summary}")

    located = _switch_aim(settings, ITEM, step="switch-locate")
    artifacts.save_detection(ITEM, "detect", located, step="switch-location")
    if not located["found"]:
        pytest.skip(f"the page did not show a switch this harness can aim at: {located['note']} - which is a gap in "
                    "the reading rule, not a claim that Settings has no radio switch")
    aim = located["aim"]

    before = _state_after_press(settings, ITEM, aim, phase="before")
    if before["state"] != "on":
        pytest.skip(f"the switch is not drawn as on while the radio reports on ({before['detail'][-1]['note']}): the "
                    "off-state rule was written from a measured frame, so a page that matches neither is a page this "
                    "harness has not read, and pressing it would test the rule rather than the control")

    #: The ladder: whatever the assertions below decide, the box is left on its radio.  A test that ends with the
    #: wireless off leaves nobody able to reach the box, and every later run would start from someone at a console.
    try:
        off_press = time.monotonic()
        pressed = settings.click_at(aim, item_id=f"{ITEM}.off")
        off = wait_for_radio(False, press_at=off_press)
        off_drawn = _state_after_press(settings, ITEM, aim, phase="off")
        card_off = network_page.read_rows(settings, item_id=ITEM)
        rows_off = card_off.get("rows", [])
        sections = network_page.sections(rows_off) if card_off.get("readable", True) else {}
        artifacts.save_detection(ITEM, "verify", {
            "press": {"aim": aim, "success": bool(pressed.success), "summary": pressed.summary},
            "radio": {key: off[key] for key in ("reached", "since_press_s", "elapsed_s", "reads", "note")},
            "drawn": off_drawn,
            #: The two lists' states, not their counts: `absent`, `blank` and `filled` are three different observations,
            #: and the card on this box reads `Visible networks` as **absent** in both readings because every name on
            #: its air already has a saved profile here.  Recorded, deliberately not asserted: one box's air cannot
            #: establish what an absent section means, and a pass for item 1 must not rest on it.
            "card": {"lists": {name: dict(zip(("state", "saw"), network_page.list_state(rows_off, name)))
                               for name in ("known", "visible")} if sections else "the card could not be read",
                     "sections": sections.get("note", ""), "missing": sections.get("missing", [])},
        }, step="press-off")
        assert pressed.success, f"the click was not sent: {pressed.summary}"
        assert off["reached"], f"NetworkManager never reported the radio off: {off['note']}"
        assert off_drawn["state"] == "off", (
            f"the radio is off and the switch is drawn {off_drawn['state']!r}: the page did not repaint the control "
            f"the press changed ({off_drawn['detail'][-1]['note']})")

        on_press = time.monotonic()
        pressed = settings.click_at(aim, item_id=f"{ITEM}.on")
        on = wait_for_radio(True, press_at=on_press)
        on_drawn = _state_after_press(settings, ITEM, aim, phase="on")
        artifacts.save_detection(ITEM, "verify", {
            "press": {"aim": aim, "success": bool(pressed.success), "summary": pressed.summary},
            "radio": {key: on[key] for key in ("reached", "since_press_s", "elapsed_s", "reads", "note")},
            "drawn": on_drawn,
        }, step="press-on")
        assert pressed.success, f"the second click was not sent: {pressed.summary}"
        assert on["reached"], (f"the radio never came back on after the second press ({on['note']}): the box may need "
                               "someone at its screen, and no CLI here could have proved the switch works")
        assert on_drawn["state"] == "on", (
            f"the radio is on and the switch is drawn {on_drawn['state']!r}: the two witnesses disagree about the "
            f"control's state ({on_drawn['detail'][-1]['note']})")

        #: The uplink, not just the radio: a radio that is on with no route is a box nobody can reach.
        back = network.wait_until_connected(device=device, timeout=BACK_BUDGET_S)
        artifacts.save_detection(ITEM, "cleanup", back, step="left-connected")
        assert back["connected"], (f"the radio is on but the box has no route: {back['devices']} - the join after a "
                                   "radio cycle is item 1's question, and this box was left needing it")
    finally:
        #: The radio goes back on before anything else, whoever raised the assertion.
        if not radio_state()["enabled"]:
            settings.click_at(aim, item_id=f"{ITEM}.rescue")
            network.wait_until_connected(device=device, timeout=BACK_BUDGET_S)
        artifacts.save_detection(ITEM, "cleanup", radio_state(), step="radio-final")

    print(f"[cosmic] radio switch: off {off['since_press_s']}s and on {on['since_press_s']}s after the presses; "
          f"the page drew on -> off -> on over {off_drawn['reads'] + on_drawn['reads']} read(s)", flush=True)
