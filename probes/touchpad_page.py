#!/usr/bin/env python3
"""Read the Touchpad page and find the config keys its controls actually write.

Checklist items 27 and 28 (`docs/cosmic-settings-checklist.md`, Input Devices - Touchpad) say the witness is
"the config key each control writes (**not yet located**; found by act-then-diff of `~/.config/cosmic`)".
The keys have stayed unlocated, and a settings-half test cannot be written without them: inventing key names
is exactly the mistake the checklist-join audit caught on 2026-12-29, where two checkboxes were credited with
`input.touchpad_*` ids that never existed in this tree.  This probe is the act-then-diff the checklist itself
prescribes:

    1. the **device witnesses** first.  The item is about a touchpad, and on a box with no touchpad every
       control on this page is about a device that is not there; the checklist's own line records the device
       on 10.17.90.120 as `i2c_designware.3-event-mouse`, so that name (or any designware/touchpad entry in
       `/proc/bus/input/devices`) is what a present device looks like here.  No device is a lab gap, not a
       product fault, and it is printed as one.  (Spelling matters here, and today's audio gate learned it
       the hard way: this box's `wpctl` 1.6.8 prints device classes as `[alsa]`, **not** `alsa_card`, and a
       grep for `alsa_card` refused a run on a box whose two cards were both listed on the very lines it
       grepped.  Read the captured output, then choose the pattern - not the other way round.);
    2. the **navigation**, and the answer: `go_to_page` is answered by
       `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page`, and no measurement in this tree
       records what the input pages are keyed as.  The sidebar word is measured (`Input devices`, from the
       issue-2006 probe line), the sub-page row word is measured (`Touchpad`, from the issue-1573 probe line,
       which measured two radio bands with one filled disc each at `[2720,612]` and `[2720,909]`), but the
       page **keys** are what this run records, because a test that waits on `active_page` needs them;
    3. the page's **words**, so the radio option labels ("Click Behavior" / "Scrolling" and their options) are
       copied from the frame and not from the upstream issue text;
    4. `--act WORD` on any label the page printed: the workflow's own `act()` clicked it, and this probe prints
       the `config_diff` that `act()` returns - the **appeared/changed key names under both config roots**, in
       old->new form.  A control that moves no key under either root is printed as such, because "the key is
       elsewhere or absent" is a finding with a future test hanging off it, and a silent probe is how the
       key stays unlocated for another month;
    5. a **byte-level restore** of both config trees in `finally`, and a re-diff proving the run left nothing
       behind - so a probe that clicks radio buttons on the lab box does not hand its residue to the next run.

| verdict | meaning |
| --- | --- |
| `touchpad present: <names>` | the device half of items 27/28 has a subject on this box |
| `no touchpad device` | items 27/28 cannot be judged here at all - a lab gap to state, never a product red |
| `page keys:` | the two `active_page` answers, the strings a settings-half test will wait on |
| `wrote N key(s)` | these are the keys the test asserts on, copied verbatim from this line |
| `wrote no key under either root` | the control's effect is stored somewhere else (or nowhere) - the diff's |
| | skip-list is the place to look next, and the item stays unwired until it is found |
| `read-only run disturbed nothing` | the snapshot/restore worked; the box is as it was found |

Run on the box: ``.venv/bin/python probes/touchpad_page.py`` (read-only survey), then with one click per
option, e.g. ``.venv/bin/python probes/touchpad_page.py --act "Left-Button" --act "ClickAreas"`` -
using only labels the survey printed.
"""
from __future__ import annotations

import argparse  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, active_page, diff_config, run_witness,
                                  restore_config_contents, snapshot_config, snapshot_config_contents)  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.touchpad_page"
#: the sidebar word, measured in this tree's issue-2006 probe line (`Input devices` -> `Keyboard`).
SIDEBAR = "input"  # the measured key: SIDEBAR_LABELS -> `Input devices`, PAGE_IDS -> `input-devices`
#: the row inside it, measured in the issue-1573 probe line (`Input devices` -> `Touchpad`).
SUBPAGE = "Touchpad"
#: what a touchpad looks like on this lab's hardware.  Both witnesses are read-only and both are kept:
#: `/proc/bus/input/devices` names the sensor (`i2c_designware...`, per the checklist's device line), and
#: the sysfs names list catches a device that enumerates under a different vendor string.
DEVICE_WITNESSES = (
    "grep -i -B1 -A5 'designware\\|touchpad\\|synaptics' /proc/bus/input/devices 2>/dev/null | head -40",
    "for n in /sys/class/input/*/device/name; do printf '%s\\n' \"$n: $(cat \"$n\" 2>/dev/null)\"; done "
    "2>/dev/null | grep -i -E 'mouse|touch|trackpoint'",
)
#: written by navigation itself, so it must not be reported as a change this probe caused
NAVIGATION_KEYS = ("com.system76.CosmicSettings/v1/active_page",)


def _brief(answer: dict) -> str:
    return answer["answer"] or answer["stderr"] or "(no output)"


def main() -> int:
    parser = argparse.ArgumentParser(description="Read the Touchpad page; optionally click labels and print "
                                                 "which config keys the clicks write.")
    parser.add_argument("--act", metavar="LABEL", action="append", default=[],
                        help="a control label printed by a prior survey; repeatable. Each click is followed "
                             "by the config diff, and every tree is restored at the end.")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/touchpad-page-runs",
                                    metadata={"probe": "touchpad_page", "acts": args.act})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)

    print("=== 1. the device the item is about, before any window opens ===", flush=True)
    device_seen = False
    for command in DEVICE_WITNESSES:
        answer = run_witness(command)
        print(f"  $ {command.splitlines()[0][:90]} ...\n    rc={answer['returncode']} {_brief(answer)[:300]}",
              flush=True)
        if answer["returncode"] == 0 and _brief(answer) != "(no output)":
            device_seen = True
    print(f"VERDICT: {'touchpad present - the controls have a subject on this box' if device_seen else 'no touchpad device on this box: items 27/28 are a lab gap here, not a product red'}",
          flush=True)

    contents_before = {root: snapshot_config_contents(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    hashes_before = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    try:
        nav = workflow.go_to_page(SIDEBAR, item_id=ITEM)
        print(f"\n=== 2. page {SIDEBAR!r}: {nav.summary} | active_page={active_page()!r} ===", flush=True)
        sub = workflow.open_subpage(SUBPAGE, item_id=f"{ITEM}.subpage")
        print(f"    sub-page {SUBPAGE!r}: {sub.summary} | active_page={active_page()!r}", flush=True)
        print(f"page keys: sidebar_answer={active_page()!r} (after sub-page)", flush=True)

        frame, _ = workflow._shoot(ITEM, "detect", "touchpad-page")
        if frame is None or not workflow.window:
            print("VERDICT: no frame - the page could not be read; nothing was clicked", flush=True)
            return 0
        box = content_box(workflow.window)
        try:
            words = words_in_region(frame, box) or []
        except OcrUnavailable as error:
            print(f"VERDICT: no witness - OCR unavailable: {error}", flush=True)
            return 0
        print(f"\n=== 3. words on the page ({len(words)}) ===", flush=True)
        for word in words:
            print(f"  {word.word!r:30} x {word.box[0]:5} y {word.box[1]:5} conf {word.conf:.1f}", flush=True)
        lines: dict[int, list] = {}
        for word in words:
            lines.setdefault(word.box[1] // 12, []).append(word)
        print("\nrows (reading order):", flush=True)
        for key in sorted(lines):
            row = sorted(lines[key], key=lambda word: word.box[0])
            print(f"  y {row[0].box[1]:5}  {' '.join(word.word for word in row)}", flush=True)

        if args.act:
            print("\n=== 4. act-then-diff: what each click writes ===", flush=True)
            for label in args.act:
                result = workflow.act(label, item_id=f"{ITEM}.act",
                                      config_roots=(CONFIG_ROOT, STATE_ROOT))
                report = result.data or {}
                print(f"\n  {label!r}: {result.summary}", flush=True)
                if not report.get("located"):
                    print(f"    NOT LOCATED - candidates were "
                          f"{[c.get('line') for c in report.get('candidates', [])][:4]}; nothing was clicked",
                          flush=True)
                    continue
                moved = 0
                # A hash proves a key moved; only the bytes show the schema the test must assert.  Measured
                # 2026-12-29: the click-behaviour radio wrote `com.system76.CosmicComp/v1/input_touchpad`
                # (358 bytes at the time) - a name alone cannot tell a test which field is `click_method`.
                after_contents = {root: snapshot_config_contents(root) for root in (CONFIG_ROOT, STATE_ROOT)}
                for root_name, diff in (report.get("config_diff") or {}).items():
                    for key in diff.get("appeared", []):
                        blob = (after_contents.get(Path(root_name)) or {}).get(key) or b""
                        print(f"    [{root_name}] wrote {key} -> "
                              f"{snapshot_config(root_name).get(key)!r} content={blob[:400]!r}", flush=True)
                        moved += 1
                    for key in diff.get("changed", []):
                        pair = diff.get("values", {}).get(key) or {}
                        blob = (after_contents.get(Path(root_name)) or {}).get(key) or b""
                        print(f"    [{root_name}] changed {key}: {pair.get('before')!r} -> "
                              f"{pair.get('after')!r} content={blob[:400]!r}", flush=True)
                        moved += 1
                    for key in diff.get("gone", []):
                        print(f"    [{root_name}] removed {key}", flush=True)
                        moved += 1
                if not moved:
                    print("    wrote no key under either root - effect at aim: "
                          f"{(report.get('effect') or {}).get('changed_at_aim')}, note: "
                          f"{(report.get('note') or '')[:120]}", flush=True)
        return 0
    finally:
        workflow.close_settings(item_id=ITEM)
        for root in (CONFIG_ROOT, STATE_ROOT):
            report = restore_config_contents(root, contents_before[root])
            print(f"\nrestore {root}: rewrote {len(report['rewrote'])}, removed {len(report['removed'])}, "
                  f"failed {len(report['failed'])}, matches_snapshot={report['matches_snapshot']}"
                  + (f", note: {report['note']}" if report["note"] else ""), flush=True)
        disturbed = {}
        for root in (CONFIG_ROOT, STATE_ROOT):
            diff = diff_config(hashes_before[root], snapshot_config(root))
            disturbed[str(root)] = [key for key in diff["appeared"] + diff["changed"] + diff["gone"]
                                    if not any(skip in key for skip in NAVIGATION_KEYS)]
        print("VERDICT: " + ("read-only run disturbed nothing outside navigation keys"
                             if not any(disturbed.values())
                             else f"RESIDUE left behind: {disturbed}"), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
