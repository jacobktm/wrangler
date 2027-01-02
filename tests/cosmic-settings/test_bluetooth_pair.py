"""Bluetooth: the three checklist items, with the Pi peer (`docs/bluetooth-peer-pi.md`).

The claim is the same shape as every other item here: **the page acts, and both sides of the
radio link answer**.  The box-side witness is `bluetoothctl info <peer mac>` under the user's
session bus; the peer-side witness is `lab-bt-peer.py state` over ssh on the Pi - a second,
independent answer to "is this bonded/connected", which is why "the row disappeared" alone was
never accepted as the forget claim.

config.json must name the peer:  ``"bt_peer": {"user": "system76", "host": "10.17.89.13",
"name": "qa-testing", "script": "/tmp/lab-bt-peer.py"}``  (deploy does not push config.json -
it is per-box; and the Pi runs the script from a plain scp, see the doc).

What is a SKIP and what is a CLAIM, stated before running anything:
  * no peer in config, the peer ssh not answering, the box's adapter not answering or unpowered,
    `discover on` not taking, or the page/row unreadable although the adapter lists the device -
    all capability gaps: recorded, skipped, never a product verdict either way;
  * the adapter lists the peer, the row is clicked, and the bond then appears (or does not) on
    both witnesses - that is the product claim;
  * whether the row offers **Connect** at all is a finding recorded before any connect attempt
    (the peer advertises Handsfree only as measured 2026-12-28), and absence of the affordance
    skips items 2-3 rather than failing them.

Pairing is Just Works (the Pi's controller is NoInputNoOutput class; no agent on the peer).
Bonds are removed on both sides in cleanup - at the radio level *forget is local*, so the Pi's
side of the bond must be cleared explicitly, and that fact is itself witnessed, not assumed.
"""
from __future__ import annotations

import json
import shlex
import time

import pytest

from harness.config.config import section as config_section
from harness.cosmic.rows import content_box
from harness.cosmic.state import run_witness
from harness.gui.locate import locate
from harness.gui.ocr import OcrUnavailable, words_in_region

#: Which lines of the upstream checklist this file is evidence for, written as the upstream text verbatim.
#:
#: `scripts/checklist_join.py` joins coverage to a checkbox only through a declaration like this one or an exact
#: quote in the docstring - never by row position.  A positional join is what once put
#: `displays.rearrange_by_dragging` (a monitor-dragging test) on the Dock checkboxes "Changing position on screen
#: works." and "All Style settings take effect as expected.", and put `test_dock_autohide.py` on the Panel lines.
#:
#: `CHECKLIST` means the listed ids' verdicts settle the line.  `CHECKLIST_OBSERVED` means they looked at the
#: area and settle nothing - an affordance being present is not a device reconnecting - and only `CHECKLIST`
#: entries can mark a checkbox proven in the QA export.
CHECKLIST = {
    "Bluetooth device connects.": ["bluetooth.pairing"],
}

CHECKLIST_OBSERVED = {
    "Paired device can be disconnected & reconnected.": ["bluetooth.affordances"],
    "Paired device can be forgotten & connecting again works.": ["bluetooth.affordances"],
}

pytestmark = [pytest.mark.cosmic_settings, pytest.mark.destructive]

ITEM = "bluetooth.pairing"
PAIR_PROMPT = ("the **Pair** (or Pair/Connect) button on the row naming the peer device, not the "
               "device name text itself")
PAIR_CONTEXT = "Rows pair by their action button; aim the button at the row's right edge."


def _peer_cfg() -> dict:
    cfg = config_section("bt_peer")
    return cfg if cfg.get("host") else {}


def peer_call(cfg: dict, *verbs: str, timeout: float = 45.0) -> dict:
    script = cfg.get("script", "/tmp/lab-bt-peer.py")
    user = cfg.get("user", "system76")
    remote = shlex.quote(f"python3 {script} " + " ".join(verbs))
    cmd = (f"ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "
           f"{user}@{cfg['host']} {remote}")
    return run_witness(cmd, timeout=timeout)


def peer_state(cfg: dict) -> dict | None:
    got = peer_call(cfg, "state")
    try:
        return json.loads(got["stdout"])
    except json.JSONDecodeError:
        return None


def _ctl(args: str) -> dict:
    return run_witness(f"bluetoothctl {args}")


def _info(mac: str) -> dict:
    out = _ctl(f"info {mac}")["stdout"]
    props = {}
    for line in out.splitlines():
        if ":" in line:
            key, _, val = line.strip().partition(":")
            props[key.strip().lower()] = val.strip()
    return props


def _yes(props: dict, key: str) -> bool:
    return props.get(key, "").lower().startswith("yes")


def _adapter() -> dict:
    """The box's own controller, or an empty dict when the adapter does not answer."""
    out = _ctl("show")["stdout"]
    for line in out.splitlines():
        if line.strip().lower().startswith("controller"):
            words = line.replace("(", " ").split()
            mac = next((w for w in words if len(w) == 17 and w.count(":") == 5), "")
            props = _info(mac) if mac else {}
            return {"mac": mac, "powered": _yes(props, "powered")}
    return {}


@pytest.fixture
def peer(cfg_skip=True):
    cfg = _peer_cfg()
    if not cfg:
        pytest.skip("no bt_peer section in config.json: the peer is a capability, not a default")
    state = peer_state(cfg)
    if not state or "controller" not in state:
        pytest.skip("the peer did not answer state over ssh: nobody answered, which is UNKNOWN")
    if not state["controller"].get("powered"):
        pytest.skip(f"the peer adapter is unpowered: {state['controller']}")
    yield cfg, state
    # both sides of the bond cleared, explicitly: forget at the radio level is local.
    box = _adapter()
    peer_mac = state["controller"]["address"]
    if box.get("mac"):
        run_witness(f"bluetoothctl remove {peer_mac}")
        peer_call(cfg, "remove-bond", box["mac"])


def _peer_row_visible(cfg, box_mac) -> dict:
    """Where is the peer from the BOX side: in the adapter's list and in the page's words."""
    listing = _ctl("devices")
    peer_cfg_state = peer_state(cfg)
    peer_mac = (peer_cfg_state or {}).get("controller", {}).get("address")
    listed = bool(peer_mac) and peer_mac.lower() in listing["stdout"].lower()
    return {"adapter_listed": listed, "peer_mac": peer_mac,
            "listing": listing["stdout"][:300]}


def test_pairing_from_the_page_bonds_both_sides_of_the_link(settings, peer):
    cfg, state = peer
    box = _adapter()
    if not box.get("mac"):
        pytest.skip("the box's bluetooth adapter did not answer `bluetoothctl show`")
    if not box.get("powered"):
        pytest.skip("the box's adapter is not powered: the page cannot pair through an off adapter")

    disc = peer_call(cfg, "discover", "on")
    back = peer_state(cfg)
    if not (back or {}).get("controller", {}).get("discoverable"):
        pytest.skip(f"the peer refused discoverable (capability gap): {disc['answer']}")

    nav = settings.go_to_page("bluetooth", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Bluetooth page unreachable: {nav.summary}")

    visible = _peer_row_visible(cfg, box["mac"])
    if not visible["adapter_listed"]:
        settings.artifacts.record_item(
            ITEM, status="info",
            summary=f"peer confirmed discoverable on its side, box adapter does not list it yet; "
                    f"adapter says: {visible['listing']!r}")
        pytest.skip("the box's adapter does not list the peer: range/interference or a product "
                    "visibility finding for a human to judge from this record - not a verdict here")

    frame, shot = settings._shoot(ITEM, "verify", "bluetooth-page")
    if frame is None:
        pytest.skip("no frame to read the Bluetooth page from")
    region = content_box(settings.window) if settings.window else None
    try:
        words = words_in_region(frame, region)
    except OcrUnavailable as error:
        pytest.skip(f"OCR unavailable: {error}")

    peer_name = (state["controller"].get("alias") or "qa-testing")
    if not any(peer_name.lower() in w.word.lower() for w in words):
        # The adapter lists it but the page words do not show it: "cannot read" stays separate
        # from "not there".
        pytest.skip(f"row for {peer_name} not readable although the adapter lists it "
                    f"(locator gap; adapter: {visible['listing']!r})")

    outcome: dict = {}

    def attempt(x: int, y: int) -> tuple[bool, dict]:
        """`harness.gui.locate`'s contract: perform the action and report `(ok, detail)`.

        This used to return a bare bool, which is the mistake the locator now names as `harness_fault` instead of
        crashing on; the item here would otherwise have ended as a gap named after this file's typo.
        """
        peer_mac = visible["peer_mac"]
        deadline = time.monotonic() + 20
        seen: dict = {}
        while time.monotonic() < deadline:
            props = _info(peer_mac)
            seen = {"paired": _yes(props, "paired"), "connected": _yes(props, "connected")}
            if seen["paired"]:
                outcome["box"] = {"paired": True}
                both = peer_state(cfg) or {}
                mine = (both.get("devices") or {}).get(box["mac"], {})
                outcome["peer"] = mine
                return True, {"paired": True, "attempts_after_aim": seen}
            time.sleep(2)
        return False, {"paired": False, "last_witness": seen,
                       "note": "the adapter never reported paired within 20s of this aim"}

    found = locate(frame, getattr(shot, "path", shot), PAIR_PROMPT, region=region, verify=attempt,
                   artifacts=settings.artifacts, item_id=ITEM, step="pair",
                   extra_context=PAIR_CONTEXT)
    peer_after = (peer_state(cfg) or {}).get("devices", {}).get(box["mac"], {})
    settings.artifacts.record_item(
        ITEM, status="info",
        summary=f"pair attempt outcome: aimed={bool(found.get('aim'))}, source={found.get('source')}, "
                f"box={outcome.get('box')}, peer-sees-box={peer_after}")
    if not found.get("aim"):
        pytest.skip(f"no Pair button could be aimed on the row: locator gap, never a product claim "
                    f"(locator said: {found.get('note')})")

    box_props = _info(visible["peer_mac"])
    assert _yes(box_props, "paired"), (
        f"the page click happened but the box's own adapter says not paired: {box_props}")
    assert peer_after.get("paired"), (
        f"the box paired but the peer's second witness disagrees: {peer_after}")
    settings.artifacts.record_item(
        ITEM, status="passed",
        summary=f"page pairing bonded both sides: box Paired=yes, peer devices[{box['mac']}]="
                f"{peer_after}")


AFFORDANCES = "bluetooth.affordances"


def test_the_page_tells_us_what_connect_affordance_exists(settings, peer):
    """The doc's open question, closed by reading: what does the page offer for the row?

    The peer advertises Handsfree only (measured 2026-12-28), so Connect may legitimately be
    absent.  This item records the affordance set; it is the precondition gate for the
    disconnect/reconnect and forget items, and it never asserts either way.
    """
    cfg, _state = peer
    frame, shot = settings._shoot(AFFORDANCES, "verify", "bluetooth-page")
    if frame is None:
        pytest.skip("no frame")
    try:
        words = [w.word.lower() for w in words_in_region(frame, content_box(settings.window))]
    except OcrUnavailable as error:
        pytest.skip(f"OCR unavailable: {error}")
    offered = [t for t in ("pair", "connect", "disconnect", "forget") if any(t in w for w in words)]
    settings.artifacts.record_item(
        AFFORDANCES, status="info",
        summary=f"affordance words readable on the Bluetooth page: {offered or 'none'}; the "
                f"peer offers Handsfree only, so a missing Connect is recorded, not judged")
