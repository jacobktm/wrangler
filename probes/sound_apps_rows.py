#!/usr/bin/env python3
"""Measure the Sound page's Applications sub-page: what a stream row shows, and what it shows when opened.

Written after the owner described the page on 2026-12-28:

    "each of the streams under the application audio expands and you can also adjust other things like
     right left balance"

That is a page structure this harness had not seen: a stream row that **expands**, and inside the expansion
more than a volume slider - balance among them.  The items in
`tests/cosmic-settings/test_sound_applications.py` were written against the collapsed row (a name and one
slider), so before any item aims at an expanded row this probe answers, on the box, in the open:

1. the sub-page's words and rows, with every row's y band and the words in it - the page as drawn, per stream;
2. which rows carry an **opening marker** (`probes/sound_rows.py`'s OPEN_MARKS: `>`, `›`, `v`) - the drawing
   convention for "this row opens", and the thing that confirms the owner's description without clicking;
3. what changes when a row is opened: the words that appear (a `Balance` row? a mute control? a device
   chooser?), and whether the **other** stream's row stayed as it was - which is what "each of the streams
   expands" claims, and what an item that acts on one stream depends on;
4. for a control that appeared, the slider machinery's own answer (band, fill, groove, handle) - because an
   item that presses a balance row needs a measured track, and a row that prints no number can only be aimed
   at a fraction of pixels this harness measured.

This is a **probe, not a test**: it prints measurements and archives them.  A control it cannot find is
reported as not found, which is a fact about the page, not a verdict about the product.  The verdict comes
from the item written against what this saw - and the item should cite the run it measured, the way the
balance item cites `~/logs/sound-bal1.log`.

    ./probes/sound_apps_rows.py            # streams up, sub-page read, rows and markers printed
    ./probes/sound_apps_rows.py --open     # also try opening a row and re-read, per stream
    ./probes/sound_apps_rows.py --open --balance   # and measure any Balance row that appears
    ./probes/sound_apps_rows.py --mute     # aim at each row's icons; PipeWire's `Mute:` line says which hit
    ./probes/sound_apps_rows.py --set 35   # put both streams at a readable level first (never 100%)
"""
from __future__ import annotations

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.audio import (STREAM_APPS, device_state, probe_streams, set_stream_volume,  # noqa: E402
                                  start_streams, stop_streams, wait_for_streams)
from harness.cosmic.rows import content_box  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "probe.sound_apps_rows"
PAGE = "sound"  # the measured key: SIDEBAR_LABELS -> `Sound`, PAGE_IDS -> `sound` (the drawn label is not a key)
SUBPAGE = "Applications"
OPEN_MARKS = (">", "›", "v")
BALANCE_WORDS = ("Balance", "balance", "Left", "Right")
STREAM_NAMES = tuple(app for app, _ in STREAM_APPS)


def read_page(workflow, item_id: str) -> dict:
    """The sub-page as drawn: words grouped into y-banded rows, plus which rows carry an opening marker."""
    frame, _ = workflow._shoot(item_id, "detect", "apps-page")
    if frame is None or not workflow.window:
        return {"frame": None, "rows": [], "words": [], "word_count": 0, "text": ""}
    box = content_box(workflow.window)
    try:
        words = words_in_region(frame, box) or []
    except OcrUnavailable as error:
        print(f"VERDICT: no witness - OCR unavailable: {error}", flush=True)
        # `frame` is a numpy array: `.size` is the PIXEL COUNT and `.shape` is (height, width).  Asking for
        # `list(frame.size)` raised `TypeError: 'int' object is not iterable` in the field on 2026-12-29,
        # after the page and the sub-page had both opened correctly - a probe dying on its own bookkeeping
        # wastes a box window, which is the scarcest thing here.
        return {"frame": list(frame.shape[:2]), "rows": [], "words": [], "word_count": 0, "text": "",
                "note": f"OCR unavailable: {error}"}
    lines: dict[int, list] = {}
    for word in words:
        lines.setdefault(word.box[1] // 12, []).append(word)
    rows = []
    for key in sorted(lines):
        row = sorted(lines[key], key=lambda word: word.box[0])
        rows.append({
            "y": row[0].box[1],
            "text": " ".join(word.word for word in row),
            "opens": any(word.word.strip() in OPEN_MARKS for word in row),
            "boxes": [[word.word, word.box[0], word.box[1], word.box[2], word.box[3]] for word in row],
        })
    return {"frame": list(frame.shape[:2]), "box": list(box), "word_count": len(words),
            "text": " ".join(word.word for word in words),
            "rows": rows, "words": [[w.word, w.box[0], w.box[1]] for w in words]}


def print_page(report: dict, heading: str) -> None:
    print(f"\n=== {heading}: {report.get('word_count')} words ===", flush=True)
    for row in report.get("rows") or []:
        print(f"  y={row['y']:>5} {'[opens]' if row['opens'] else '       '} {row['text']}", flush=True)


def row_bands(workflow, names: list[str], item_id: str) -> dict:
    """Where the slider machinery thinks each stream's row band is - the same call an item would make."""
    out = {}
    for name in names:
        row = workflow.slider_row(name, item_id=f"{item_id}.{name}")
        out[name] = {"found": row.get("found"), "band": list(row.get("band") or []),
                     "note": row.get("note"), "band_note": row.get("band_note"),
                     "value": row.get("value"), "by": row.get("by"),
                     "words": (row.get("row_words") or row.get("words") or [])[:10]}
        print(f"  {name!r}: found={row.get('found')} band={out[name]['band']} {row.get('note') or ''}",
              flush=True)
    return out


def try_open(workflow, name: str, band: list[int], before: dict, item_id: str) -> list[dict]:
    """Click each plausible affordance on a row, re-read, and report what appeared.

    Tried in order, each one stopped by success (new words), because the first affordance that opens the row is
    the one an item should click.  The candidates: the **opening marker** on the row if one was read (the
    page's own invitation), the row's **right edge**, its **centre**, and its **name** at the left.
    """
    results = []
    marker = next((box for row in before.get("rows") or []
                   if row["y"] // 12 * 12 == band[1] // 12 * 12 and row["opens"]
                   for box in row["boxes"] if box[0].strip() in OPEN_MARKS), None)
    candidates = []
    if marker:
        candidates.append(("marker", marker[1], marker[2]))
    candidates += [("right-edge", band[0] + band[2] - 8, band[1] + band[3] // 2),
                   ("centre", band[0] + band[2] // 2, band[1] + band[3] // 2),
                   ("name", band[0] + 8, band[1] + band[3] // 2)]
    for where, x, y in candidates:
        clicked = workflow._click_frame(int(x), int(y), note=f"opening {name!r} at the {where}",
                                        item_id=f"{item_id}.{where}")
        after = read_page(workflow, f"{item_id}.after.{where}")
        appeared = sorted({box[0] for row in after.get("rows") or [] for box in row["boxes"]}
                          - {box[0] for row in before.get("rows") or [] for box in row["boxes"]})
        balance_rows = [row["text"] for row in after.get("rows") or []
                        if any(word in row["text"] for word in BALANCE_WORDS)]
        print(f"  {name!r} at the {where} {[x, y]} (reachable={clicked.get('reachable')}): words "
              f"{before.get('word_count')} -> {after.get('word_count')}; appeared {appeared[:14]}; "
              f"balance rows {balance_rows}", flush=True)
        results.append({"affordance": where, "aim": [int(x), int(y)],
                        "reachable": clicked.get("reachable"),
                        "word_count": [before.get("word_count"), after.get("word_count")],
                        "appeared_words": appeared, "balance_rows": balance_rows,
                        "page_after": after})
        if appeared or balance_rows:
            break
    return results


def mute_survey(workflow, names: list[str], bands: dict, collapsed: dict, item_id: str) -> list[dict]:
    """Does a stream row carry a mute control, and which aim is it?  The server's `Mute:` line decides.

    The row draws no `Mute` word (measured 2026-12-29: `© probe-stream-a @) 35`), so every candidate here is
    an aim at a picture - the kind of aim this harness has been taught not to trust.  Which is why the verdict
    is never the picture or the click's own report: it is `probe_streams()[name]["muted"]`, PipeWire's line
    for that input, read before and after each click.  A mute that flips is put back with the server's own
    verb (`pactl set-sink-input-mute <index> 0`), so the probe leaves the box as it found it.
    """
    from harness.cosmic.state import run_witness  # local: the probe does not otherwise touch the shell

    results = []
    for name in names:
        band = (bands.get(name) or {}).get("band") or []
        if not band:
            results.append({"stream": name, "note": "no row band, nothing to aim at"})
            continue
        left, top, width, height = band
        centre_y = top + height // 2
        row_words = next((row.get("boxes") or [] for row in collapsed.get("rows") or []
                          if name in row.get("text", "")), [])
        candidates = [("icon left of the name", [left - 22, centre_y])]
        if row_words:
            # Measured 2026-12-29, on the aim this line used to build: `[1369, 169]`, a point two monitors to
            # the left of the row it came from.  `read_page` hands boxes as `(text, x, y, w, h)`, and the
            # arithmetic here read it as `(text, x1, y1, x2, y2)`, so `x + (w - x)/2` walked off the page.
            # The fix is the convention plus a check: an aim outside the row's own band is reported and
            # dropped, because an aim this harness cannot place is an aim it must not click.
            first = min((entry for entry in row_words if len(entry) >= 5), key=lambda entry: entry[1],
                        default=None)
            if first:
                word_aim = [first[1] + first[3] // 2, first[2] + first[4] // 2]
                if left <= word_aim[0] <= left + width and top <= word_aim[1] <= top + height:
                    candidates.append((f"leftmost word on the row ({first[0]!r})", word_aim))
                else:
                    print(f"  {name!r}: the word aim {word_aim} for {first[0]!r} is outside the row band "
                          f"{[left, top, width, height]} - not clicked", flush=True)
        candidates.append(("right edge of the row", [left + width - 14, centre_y]))
        for note, aim in candidates:
            before = probe_streams().get(name) or {}
            click = workflow.click_at(aim, item_id=f"{item_id}.mute.{name}", note=note)
            time.sleep(1.0)
            after = probe_streams().get(name) or {}
            flipped = (after.get("muted") is True) != (before.get("muted") is True)
            print(f"  {name!r} {note} @ {aim}: {click.summary}; muted "
                  f"{before.get('muted')} -> {after.get('muted')}{'  <-- THE CONTROL' if flipped else ''}",
                  flush=True)
            entry = {"stream": name, "aim": aim, "aim_kind": note, "before": before.get("muted"),
                     "after": after.get("muted"), "flipped": flipped, "click": click.summary}
            if flipped and after.get("index") and before.get("muted") is not None:
                #: Put the input back the way the box had it, with the server's own verb - including the case
                #: where it started muted and the click unmuted it, which a `0` would leave wrong.
                want = 1 if before.get("muted") else 0
                run_witness(f"pactl set-sink-input-mute {after['index']} {want} 2>&1")
                back = (probe_streams().get(name) or {}).get("muted")
                entry["restored_to"] = before.get("muted")
                entry["restored"] = back
                print(f"    restored with the server's own verb ({want}): muted is now {back}", flush=True)
            results.append(entry)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", help="try opening each stream row and re-read")
    parser.add_argument("--mute", action="store_true",
                        help="try the icon aims on each row and let PipeWire's `Mute:` line say whether one "
                             "of them is the mute control (each flip is put back with `pactl "
                             "set-sink-input-mute`)")
    parser.add_argument("--balance", action="store_true",
                        help="with --open, measure any Balance row that appeared (no clicking)")
    parser.add_argument("--set", type=int, default=None, metavar="PCT",
                        help="set both streams to PCT%% first (server-side), to make the rows' state readable")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/sound-apps-runs",
                                    metadata={"probe": "sound_apps_rows", "open": args.open,
                                              "balance": args.balance})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)

    streams = start_streams(2)
    print(f"\n=== streams started: {streams} ===", flush=True)
    try:
        # The players launch before the server has the inputs: measured 2026-12-29, the same box answered
        # `{}` to an immediate read and named both streams two seconds later.  Asking once would have
        # reported "no named streams on this box" about a box that was fine.
        settled = wait_for_streams(STREAM_NAMES)
        inputs = settled["inputs"]
        print(f"server sink inputs (waited {settled['wait']}s): {json.dumps(inputs)}", flush=True)
        if inputs.get("_note"):
            print(f"NOTE: {inputs['_note']} - rows the harness cannot name apart are rows it cannot aim at",
                  flush=True)
        names = [name for name in STREAM_NAMES if name in inputs]
        if not names:
            print(f"VERDICT: no named streams after {settled['wait']}s "
                  f"(missing {settled['missing']}); the sub-page has nothing this probe can follow",
                  flush=True)
            return 0
        if args.set is not None:
            for name in names:
                print(f"  set {name!r} -> {args.set}%: {set_stream_volume(name, args.set)['note']}", flush=True)

        nav = workflow.go_to_page(PAGE, item_id=ITEM)
        print(f"\n=== page {PAGE!r}: {nav.summary} ===", flush=True)
        opened = workflow.open_subpage(SUBPAGE, item_id=ITEM)
        print(f"=== sub-page {SUBPAGE!r}: {opened.success} {opened.summary} ===", flush=True)
        collapsed = read_page(workflow, f"{ITEM}.collapsed")
        print_page(collapsed, "collapsed sub-page")
        opening_rows = [row["text"] for row in collapsed.get("rows") or [] if row["opens"]]
        print(f"\nrows that open something (marker among {OPEN_MARKS}): {opening_rows}", flush=True)

        print("\n=== row bands, as an item would find them ===", flush=True)
        bands = row_bands(workflow, names, ITEM)

        # `streams["procs"]` holds the two `Popen` objects this probe started, and a manifest is JSON walked by
        # `dataclasses.asdict` - which deepcopies whatever it finds.  Measured 2026-12-29: the probe recorded
        # the whole `streams` dict and the run died with `TypeError: cannot pickle '_thread.lock' object`
        # inside the standard library, with the bundle already poisoned.  The pids are the part worth keeping.
        report = {"streams": {"apps": streams.get("apps"), "pids": streams.get("pids"),
                              "volume_cap": streams.get("volume_cap"), "note": streams.get("note")},
                  "inputs": inputs, "collapsed": collapsed,
                  "opening_rows": opening_rows, "bands": bands, "opened": {}, "tracks": {}}
        if args.open:
            for name in names:
                band = (bands.get(name) or {}).get("band") or []
                if not band:
                    print(f"\n=== opening {name!r}: no band, nothing to click ===", flush=True)
                    report["opened"][name] = {"note": "no row band found for this stream"}
                    continue
                print(f"\n=== opening {name!r} ===", flush=True)
                report["opened"][name] = try_open(workflow, name, band, collapsed, f"{ITEM}.open.{name}")
                if args.balance:
                    balance = workflow.slider_read("Balance", item_id=f"{ITEM}.balance.{name}")
                    report["tracks"][name] = {"found": balance.get("found"), "fill": balance.get("fill"),
                                              "groove": balance.get("groove"), "handle": balance.get("handle"),
                                              "ratio": balance.get("ratio"), "track": balance.get("track"),
                                              "note": balance.get("note")}
                    print(f"  Balance row pixels for {name!r}: {report['tracks'][name]}", flush=True)

        if args.mute:
            print("\n=== the mute question: which aim, if any, is the control ===", flush=True)
            report["mute"] = mute_survey(workflow, names, bands, collapsed, f"{ITEM}.mute")

        artifacts.record_item(ITEM, metadata=report,
                              summary=f"collapsed words={collapsed.get('word_count')}, rows carrying an "
                                      f"opening marker: {opening_rows}; opened: "
                                      f"{list(report['opened'])}")
        print(f"\n[probe] server state afterwards: { {k: v.get('volume_pct') for k, v in probe_streams().items()} }",
              flush=True)
        print(f"[probe] written to {artifacts.run_dir}", flush=True)
    finally:
        stop_streams(streams)
        print(f"[probe] sink after streams stopped: {device_state('sink').get('percent')}", flush=True)
        workflow.close_settings(item_id=ITEM)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
