#!/usr/bin/env python3
"""Does a click at a measured row band actually change the profile - and what does the screen look like when it happens?

Why this exists, measured: bundles `bb13a5` and `9dcd08` (26.04) and `201312` (24.04) show the measured setter's
clicks missing ~5 of 6 times even though the archived click fractions are arithmetically inside the measured row
(`menu_box [2200,48,360,578] band [141,171] click [0.9297, 0.1417]` -> lands at pixel (2380, 204), inside the
battery row).  The old setter's click did work, and the difference between the two flows is *time*: the old one
slept 5 s after opening and clicked twice within ~2 s; the new one runs `read_marked_row` (OCR of every row,
tens of seconds) between the capture and the click.  Either the menu auto-closes in that window, or the single
click does not register, or the click lands somewhere the frame never showed.

This probe separates those.  For each target: verify-open the menu, measure the rows, click the band center,
**capture the frame right after the click** (did the menu close, i.e. did something register?), and read the
CLI (did the profile change).  Then repeat with the menu freshly opened and a second click, and with a click
after a deliberate long OCR-length pause, so each hypothesis gets its own measurement.

    export XDG_RUNTIME_DIR=/run/user/1000
    export WAYLAND_DISPLAY=$(ls /run/user/1000 | grep -o 'wayland-[0-9]*' | head -1)
    .venv/bin/python probes/set_row_click.py
"""
import sys
import time


def main() -> int:
    from handlers.system76_power import System76Power
    from harness.platform import get_flavor_for_os_id
    from harness.platform import detect_platform
    from workflows.system76_power import System76PowerGUIWorkflow

    os_id = detect_platform().os_id
    flavor = get_flavor_for_os_id(os_id)
    wf = System76PowerGUIWorkflow(artifacts=None)
    handler = System76Power(artifacts=None)
    import tempfile
    from pathlib import Path

    scratch = Path(tempfile.mkdtemp(prefix="probe-set-"))

    def attempt(target: str, pause_before_click: float, tag: str):
        import cv2

        outcome = {"note": None}
        opened, shot, menu_box = wf._open_verified_menu(flavor, scratch, outcome)
        if menu_box is None:
            print(f"[{tag}] target={target}: open failed: {outcome['note']}")
            return
        from harness.gui.menu_read import read_marked_row

        t0 = time.time()
        measured = read_marked_row(
            opened, menu_box,
            label_reader=lambda f, rb: wf._read_entry_label(f, rb, flavor),
            known_labels=sorted(flavor.get_profile_expected()),
        )
        ocr_secs = time.time() - t0
        row = next((e for e in measured["entries"]
                    if flavor.normalize_profile(str(e.get("label") or "").lower()) == target), None)
        if row is None:
            print(f"[{tag}] target={target}: row not read (ocr {ocr_secs:.1f}s); rows={[e['label'] for e in measured['entries']]}")
            wf.pre_open_clear()
            return
        fh, fw = opened.shape[:2]
        bx, by, bw, _bh = menu_box
        y0, y1 = row["band"]
        click = ((bx + bw * 0.5) / fw, (by + (y0 + y1) / 2) / fh)
        if pause_before_click:
            time.sleep(pause_before_click)
        before = handler.get_perf_profile()
        wf.driver.click_at(click)
        time.sleep(1.2)
        after_frame, after_shot = wf._menu_shoot(scratch, f"after-{tag}")
        cv2.imwrite(f"/tmp/opencode/probe-{tag}-after.png", after_frame) if after_frame is not None else None
        changed_state = handler.get_perf_profile()
        # Is the menu still on screen?  Compare against the pre-click capture by simple diff area.
        from harness.gui.framediff import changed

        px, boxes = changed(opened, after_frame) if after_frame is not None else (0, [])
        print(f"[{tag}] target={target} ocr={ocr_secs:.1f}s click={tuple(round(c, 4) for c in click)} "
              f"cli {before}->{changed_state}; frame-after-click diff={px}px boxes={boxes[:1]}")

    try:
        # 1. Click immediately after measurement: does the single measured click register at all?
        attempt("performance", 0.0, "immediate")
        # 2. Fresh open, same click after an OCR-length pause: does the menu close on its own?
        attempt("battery", 20.0, "pause20")
        # 3. Fresh open, click twice within a second: does the single click just not register?
        wf.pre_open_clear()
        outcome = {"note": None}
        opened, shot, menu_box = wf._open_verified_menu(flavor, scratch, outcome)
        if menu_box is not None:
            from harness.gui.menu_read import read_marked_row

            measured = read_marked_row(
                opened, menu_box,
                label_reader=lambda f, rb: wf._read_entry_label(f, rb, flavor),
                known_labels=sorted(flavor.get_profile_expected()),
            )
            row = next((e for e in measured["entries"]
                        if flavor.normalize_profile(str(e.get("label") or "").lower()) == "balanced"), None)
            if row is not None:
                fh, fw = opened.shape[:2]
                bx, by, bw, _bh = menu_box
                y0, y1 = row["band"]
                click = ((bx + bw * 0.5) / fw, (by + (y0 + y1) / 2) / fh)
                before = handler.get_perf_profile()
                wf.driver.click_at(click)
                time.sleep(0.7)
                wf.driver.click_at(click)
                time.sleep(1.2)
                print(f"[double] target=balanced click={tuple(round(c, 4) for c in click)} "
                      f"cli {before}->{handler.get_perf_profile()}")
        return 0
    finally:
        wf.pre_open_clear()


if __name__ == "__main__":
    sys.exit(main())
