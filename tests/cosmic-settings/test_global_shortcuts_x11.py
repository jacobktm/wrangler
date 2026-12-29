"""Item 30: global shortcuts reach X11 applications - the property, witnessed at the X level.

The checklist asks for "global shortcuts in X11 applications (e.g. Discord)" and warns that a
**substitute must be recorded so nobody reads it as Discord**.  This item's substitute is stated
in its own record: a synthetic X11 client that does exactly what Discord does - `XGrabKey` on the
root window through XWayland - driven by `probes/x11_grab_witness.py`.  The application-shaped
form (obs-studio start/stop recording, the method the box's owner uses by hand) is the companion
item, added only once its config format and first-run behavior are *measured* on a lab box.

Claim structure:
  * no XWayland socket -> nothing to test on this box: skip with that as the finding;
  * the X server refuses the grab (something else holds the chord) -> precondition not
    establishable: skip, never a product claim;
  * the grab is taken, the chord is injected through dotool (the same kernel-level injection
    every other item here proves lands), and the grabber answers -> **pass**;
  * grabbed + injected + no answer -> **fail**: the shortcut did not reach the X11 client, which
    is exactly the thing item 30 exists to find.

The chord is Super+Ctrl+Alt+F10, chosen on purpose: wlroots-family compositors bind
Ctrl+Alt+F1..F12 to VT switching before XWayland ever sees the key, so the naive chord measures
the console, not the shortcut.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from harness.cosmic.state import run_witness
from harness.dotool import send_keys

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
    "Global Shortcuts in X11 Applications work (in e.g. Discord).": ["shortcuts.global_x11"],
}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic_settings]

ITEM = "shortcuts.global_x11"
WITNESS = "/tmp/x11-grab-witness.txt"
CHORD_KEYS = ["keydown leftmeta", "keydown leftcontrol", "keydown leftalt", "key f10",
              "keyup leftalt", "keyup leftcontrol", "keyup leftmeta"]


def _x11_display() -> str:
    """The XWayland display this session exposes, or skip - no X11 means no item to test."""
    got = run_witness("ls /tmp/.X11-unix 2>/dev/null")
    for name in got["stdout"].split():
        if name.startswith("X"):
            return f":{name[1:]}"
    pytest.skip("no XWayland socket on this box: item 30 has nothing to drive here, "
                "which is a finding about the session, not about this run")


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def test_a_global_shortcut_grabbed_by_an_x11_client_fires(artifacts):
    """(substitute: synthetic Xlib grabber, not Discord - stated in the record itself)."""
    display = _x11_display()
    Path(WITNESS).unlink(missing_ok=True)
    Path("/tmp/x11-grab-stderr.txt").unlink(missing_ok=True)

    run_witness("pkill -f x11_grab_witness || true")     # one grabber at a time
    launch = run_witness(
        f"DISPLAY={display} nohup python3 probes/x11_grab_witness.py F10 ctrl|alt|super "
        f"{WITNESS} 25 > /tmp/x11-grab-stderr.txt 2>&1 & echo launched=$!")
    assert "launched=" in launch["stdout"], f"could not start the grabber: {launch}"

    grabbed = ""
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and "GRABBED" not in (grabbed := _read(WITNESS)):
        time.sleep(0.3)
    if "GRABBED" not in grabbed:
        stderr = _read("/tmp/x11-grab-stderr.txt")
        run_witness("pkill -f x11_grab_witness || true")
        pytest.skip(f"the X server never confirmed the grab (precondition not establishable; "
                    f"a chord held by something else is not a product fault): {stderr[:200]}")

    try:
        send_keys(CHORD_KEYS)
        arrived = ""
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and "GOT" not in (arrived := _read(WITNESS)):
            time.sleep(0.3)
    finally:
        run_witness("pkill -f x11_grab_witness || true")

    artifacts.record_item(
        ITEM, status="passed" if "GOT" in arrived else "failed",
        summary=f"X11 client (synthetic Xlib grabber - substitute for Discord, recorded here) "
                f"grabbed Super+Ctrl+Alt+F10 on {display}; chord injected through dotool; "
                f"grabber answered: {grabbed.strip()!r} -> {arrived.strip()!r}")
    assert "GOT" in arrived, (
        f"the X server granted the grab, the chord was injected through the same kernel input "
        f"every other item here proves lands, and it never reached the X11 client - that is "
        f"item 30's defect, not a reading problem: grabbed={grabbed!r} stderr="
        f"{_read('/tmp/x11-grab-stderr.txt')[:200]!r}")
