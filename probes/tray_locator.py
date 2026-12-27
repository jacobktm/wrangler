#!/usr/bin/env python3
"""Which point on the top panel opens *which* applet - measured, on the current session and arrangement.

Why this exists, measured: on 24.04 (bundle `20261227T181402Z-1bb284`) the profile-menu read opened **the
notifications panel** - `menu_box [1560, 44, 360, 150]`, its single entry OCR'ing to `no notifications` - although
the same calibrated open click had opened the power menu in a run nine hours earlier (bundle
`20261227T104030Z-796326`, whose applet items passed).  Nothing in the run's geometry warning fired; the click was
resolved against measured source and destination.  So the click space, or the icon order, or the tray's output,
moved between sessions - the same disease as COSMIC's window-placement drift, this time in the panel.

A calibrated fraction is a memory, not a measurement.  This probe re-measures: sweep candidate points along the
panel bar, click each, capture, measure the diff box the click produces, and **classify the box by what it says**
(the read that already refuses to confuse a notification popup with a power menu).  Each row is one candidate; the
answer to "where is the power indicator today" is the row that says `power-menu`.

Nothing is left open: every candidate is followed by the workflow's own dismissal.  No settings window, no writes.

    export XDG_RUNTIME_DIR=/run/user/1000
    export WAYLAND_DISPLAY=$(ls /run/user/1000 | grep -o 'wayland-[0-9]*' | head -1)
    .venv/bin/python probes/tray_locator.py
"""
import sys
import time

MIN_BOX_AREA = 3_000  # the notification popup measured 360x150 = 54k; anything under this is a tooltip or noise


def main() -> int:
    from harness.gui.framediff import changed
    from harness.gui.ocr import read_words
    from harness.screenshots import capture
    from workflows.system76_power import System76PowerGUIWorkflow

    wf = System76PowerGUIWorkflow()

    def shoot(tag: str):
        shot = capture(f"/tmp/opencode/tray-{tag}-{int(time.time() * 1000)}.png")
        import cv2

        frame = cv2.imread(str(shot.path))
        return frame

    profile_words = {"battery", "balanced", "performance", "power", "saver", "profile"}
    print("x_frac y_frac  changed_px  box[x,y,w,h]            says")
    for x in (0.90, 0.92, 0.94, 0.95, 0.96, 0.9627, 0.97, 0.98, 0.99):
        wf.pre_open_clear()
        try:
            bare = shoot("bare")
            wf.driver.click_at((x, 0.0097))
            time.sleep(1.4)
            after = shoot("open")
        except Exception as error:
            print(f"{x:7.4f}   capture/click failed: {type(error).__name__}: {error}", flush=True)
            continue
        pixels, boxes = changed(bare, after)
        box = next((b for b in boxes if b[2] * b[3] >= MIN_BOX_AREA), None)
        says = "-"
        if box is not None:
            bx, by, bw, bh = box
            strip = after[max(0, by):by + min(bh, 120), bx:bx + bw]
            try:
                words = read_words(strip)
            except Exception as error:
                words = []
                says = f"ocr failed: {type(error).__name__}"
            text = " ".join(w.word.lower() for w in words[:12])
            if any(word in text for word in profile_words):
                says = f"POWER-MENU: {text[:60]!r}"
            elif "notification" in text:
                says = f"notifications: {text[:40]!r}"
            else:
                says = f"other: {text[:40]!r}"
        print(f"{x:7.4f}  {pixels:9d}  {str(box):24s}  {says}", flush=True)
    wf.pre_open_clear()
    print("(panels dismissed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
