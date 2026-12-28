#!/usr/bin/env python3
"""X11 global-shortcut witness: grab a chord on the root window, report if it arrives.

Item 30 ("global shortcuts in X11 applications work, e.g. Discord") needs an X11 client that
registers a global shortcut; the honest synthetic form of that property is exactly what Discord
does at the X11 level - `XGrabKey` on the root window through XWayland - with no third-party app
in the way.  The companion item drives the user's real method (obs-studio start/stop recording,
stated 2026-12-28) as the application-shaped version; both record their substitute, because the
checklist warns that a substitute must never read as Discord.

    usage: x11_grab_witness.py <keysym> <mods> <witness-file> [seconds]
       mods: |-list of ctrl|alt|shift|super

Witness lines are appended to the witness file (the harness polls it):
    GRABBED <keycode> <mask>,<mask>...   - the X server accepted the grab (nothing else holds it)
    GOT KeyPress <keycode> state=<mask>  - the chord arrived: the claim, on the record

X11 grabs match the modifier state EXACTLY apart from the lock bits, so the grab is taken for
every variant with Lock/Mod2 (NumLock) added - a grab that forgets them passes on a caps-off,
numlock-off desktop and fails on the other one, which reads as a product fault it is not.

Avoid Ctrl+Alt+F1..F12 chords: wlroots-family compositors bind those to VT switching *before*
XWayland sees the key, so a test using them measures the VT, not the shortcut.  The default here
is F10 with Super+Ctrl+Alt.

A BadAccess from the server (someone else holds the chord) reaches python-Xlib's default error
handler and lands in this process's stderr - the caller treats that as "chord busy, precondition
not establishable", never as a product claim.
"""
from __future__ import annotations

import sys
import time

LOCK_VARIANTS = (0, 2, 16, 18)          # +Lock, +Mod2(NumLock), +both


def main() -> int:
    keysym_name, mods_name, witness_path = sys.argv[1], sys.argv[2], sys.argv[3]
    timeout = float(sys.argv[4]) if len(sys.argv) > 4 else 30.0

    from Xlib import X, XK, display

    mods = 0
    names = [m for m in mods_name.split("|") if m]
    for mod in names:
        mods |= {"ctrl": X.ControlMask, "alt": X.Mod1Mask, "shift": X.ShiftMask,
                 "super": X.Mod4Mask}[mod]

    d = display.Display()
    root = d.screen().root
    keysym = XK.string_to_keysym(keysym_name)
    keycode = d.keysym_to_keycode(keysym)
    if not keycode:
        print(f"keysym {keysym_name!r} has no keycode on this display")
        return 2

    masks = sorted({mods | extra for extra in LOCK_VARIANTS})
    for mask in masks:                     # clear any stale grab of our own first
        root.ungrab_key(keycode, mask)
    d.sync()
    for mask in masks:
        root.grab_key(keycode, mask, True)
    d.sync()

    with open(witness_path, "a") as witness:
        witness.write(f"GRABBED {keycode} {','.join(map(str, masks))}\n")
        witness.flush()

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            while d.pending_events():
                ev = d.next_event()
                if ev.type == X.KeyPress and ev.detail == keycode:
                    witness.write(f"GOT KeyPress {keycode} state={ev.state}\n")
                    witness.flush()
                    return 0
            time.sleep(0.05)
    return 1                                # grabbed, never arrived: the caller's claim, not ours


if __name__ == "__main__":
    sys.exit(main())
