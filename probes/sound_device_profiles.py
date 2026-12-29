#!/usr/bin/env python3
"""Measure the Sound page's profile control, and capture what the sound server says about profiles.

Checklist item 22 says *device profiles change and reflect on the main Sound page*.  Until 2026-12-29 this
harness had no idea what that control is: the slider machinery answered the Sound page and reported

    'Profile': band=[2726, 832, 636, 25] row='Device profiles'  handle None  ("no saturated colour")

so the control is **a row with a right-pointing arrow**, not a slider - the vision model's own reading of that
crop was "a menu item labeled 'Device profiles' with a right-pointing arrow icon on the far right".  An item
that changes a profile has to (a) open that row, (b) choose one of what appears, and (c) prove the change on
the **sound server**, not on the picture.  This probe measures (a) and (b)'s geography and captures (c)'s
witness format:

1. the raw `pactl list cards` text, printed and archived - until a capture like this exists, any profile
   parser in the harness would be written against an imagined format, and a parser pinned to an imagined
   format is worse than none;
2. whether the box even has a card right now: on this 24.04 box the ALSA cards leave PipeWire as the boot
   ages (`/proc/asound/cards` still lists both, `aplay -l` finds none, `wpctl status` Devices is empty), and
   a profile claim measured against `Dummy Output` would be a claim about nothing;
3. the Sound page's rows with an opening marker, so the profile row is found where the screen puts it;
4. what opening it draws - its rows and their aims - and, with `--choose NAME`, what that choice does to the
   server's `Active Profile` line, plus the restore.

A probe, not a test: what it cannot find it prints as not found.

    ./probes/sound_device_profiles.py                  # read-only: card capture + row geography
    ./probes/sound_device_profiles.py --choose "Analog Stereo Duplex"   # choose, witness, restore
"""
from __future__ import annotations

import argparse  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import run_witness  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "probe.sound_device_profiles"
PAGE = "sound"  # measured key, not the drawn label (`Sound`)
PROFILE_ROW = "Device profiles"  # the words the row draws, measured 2026-12-29
OPEN_MARKS = (">", "›", "v")


def card_capture() -> str:
    """The server's own description of its cards and profiles, verbatim."""
    return run_witness("pactl list cards 2>/dev/null")["stdout"]


def active_profile_lines(text: str) -> list[str]:
    """The `Active Profile` lines, with the card name above each - a line-level reading, no parser."""
    lines, card = [], "?"
    for raw in text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("Name: alsa_card") or stripped.startswith("Name: "):
            card = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Active Profile:"):
            lines.append(f"{card}: {stripped.split(':', 1)[1].strip()}")
    return lines


def card_present() -> tuple[bool, str]:
    """Whether PipeWire currently has a real card, in its own words."""
    status = run_witness("wpctl status 2>/dev/null")["stdout"]
    audio = status.split("Audio", 1)[1].split("Video", 1)[0] if "Audio" in status else ""
    devices = []
    in_devices = False
    for line in audio.splitlines():
        if "Devices:" in line:
            in_devices = True
            continue
        if in_devices:
            if "Sinks:" in line:
                break
            body = line.split("─")[-1].strip()
            if body:
                devices.append(body)
    return bool(devices), f"wpctl Devices: {devices or 'empty'}"


def rows_of(frame, box) -> tuple[list[dict], list]:
    """The page as drawn: words banded into rows, each with its boxes and whether it carries a marker."""
    try:
        words = words_in_region(frame, box) or []
    except OcrUnavailable as error:
        print(f"VERDICT: no witness - OCR unavailable: {error}", flush=True)
        return [], []
    bands: dict[int, list] = {}
    for word in words:
        bands.setdefault(word.box[1] // 12, []).append(word)
    rows = []
    for key in sorted(bands):
        row = sorted(bands[key], key=lambda word: word.box[0])
        rows.append({"y": row[0].box[1],
                     "text": " ".join(word.word for word in row),
                     "opens": any(word.word.strip() in OPEN_MARKS for word in row),
                     "aim_row": [row[len(row) // 2].box[0], row[0].box[1] + row[0].box[3] // 2]})
    return rows, words


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--choose", metavar="NAME", default="",
                        help="after opening the profile row, click the row whose words contain NAME, print "
                             "what the server's Active Profile line says before and after, and put it back")
    parser.add_argument("--card", metavar="WORDS", default="",
                        help="when the sub-page lists more than one card row, walk the one whose words contain "
                             "WORDS; without it the first opening row is used, which on a multi-card box may not "
                             "be the card `pactl list cards` was read for")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/sound-profile-runs",
                                    metadata={"probe": "sound_device_profiles", "choose": args.choose})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)

    live, why = card_present()
    print(f"card: {live} - {why}", flush=True)
    if not live:
        print("VERDICT: no sound card in PipeWire.  Profile items cannot be measured against Dummy Output;\n"
              "         reboot the box (a hub job arms with a reboot) and re-run this probe on the fresh "
              "boot.", flush=True)
        # The store's own vocabulary (`harness/artifacts/manifest.py`): a run is `passed`, `failed` or `unknown`.
        # "skipped" is a *pytest* word and this call would have raised an ArtifactError on exactly the path where
        # the probe is trying to report cleanly that it measured nothing - the box's audio card fades as a boot
        # ages, so that path runs often (measured 2026-12-29: `status="ok"` in this file did raise, killing a
        # probe after it had printed its measurement).  Unknown is the honest word for a declined measurement.
        artifacts.finalize(status="unknown")
        return 0

    text = card_capture()
    Path(artifacts.run_dir, "pactl-list-cards.txt").write_text(text, encoding="utf-8")
    print(f"=== `pactl list cards` ({len(text)} chars, archived) ===", flush=True)
    print("\n".join(text.splitlines()[:80]), flush=True)
    print(f"Active Profile lines: {active_profile_lines(text)}", flush=True)

    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)
    if not workflow.open_settings(item_id=ITEM).success:
        print("VERDICT: Settings did not open", flush=True)
        artifacts.finalize(status="failed")
        return 1
    nav = workflow.go_to_page(PAGE, item_id=ITEM)
    print(f"page {PAGE!r}: {nav.success} {nav.summary}", flush=True)
    if not nav.success:
        artifacts.finalize(status="failed")
        return 1

    frame, _ = workflow._shoot(f"{ITEM}.page", "detect", "sound-page")
    box = content_box(workflow.window) if workflow.window else None
    if frame is None or not box:
        print("VERDICT: no frame to read the page from", flush=True)
        artifacts.finalize(status="failed")
        return 1
    rows, _ = rows_of(frame, box)
    print(f"=== the Sound page's rows ({len(rows)}) ===", flush=True)
    for row in rows:
        print(f"  y={row['y']:>5} opens={row['opens']!s:<5} {row['text']!r}", flush=True)
    profile_rows = [row for row in rows if PROFILE_ROW.lower() in row["text"].lower()]
    if not profile_rows:
        print(f"VERDICT: no row containing {PROFILE_ROW!r} on this page - the words above are what it draws",
              flush=True)
        artifacts.finalize(status="failed")
        return 1
    target = profile_rows[0]
    print(f"profile row: {target}", flush=True)

    before_text = card_capture()
    opened = workflow.open_subpage(PROFILE_ROW, item_id=f"{ITEM}.open")
    print(f"open {PROFILE_ROW!r}: {opened.success} {opened.summary}", flush=True)
    frame, _ = workflow._shoot(f"{ITEM}.subpage", "detect", "profile-page")
    if frame is not None:
        sub_rows, _ = rows_of(frame, content_box(workflow.window))
        print(f"=== the profile sub-page ({len(sub_rows)} rows) ===", flush=True)
        for row in sub_rows:
            print(f"  y={row['y']:>5} opens={row['opens']!s:<5} aim={row['aim_row']} {row['text']!r}",
                  flush=True)
        if not args.choose:
            print("VERDICT: profile geography measured - run with --choose NAME to act on one of these rows",
                  flush=True)
            workflow.close_settings(item_id=ITEM)
            artifacts.finalize(status="passed")
            return 0

        # The measured shape of this control (2026-12-29): each card gets a row naming the profile it is in
        # **with an opening marker** - `HDA Intel PCH Duplex` at y 316 has no marker, `Analog Stereo v` at
        # [3214, 319] does.  So the profile names are not rows on this page: they are behind a chooser, and
        # `--choose` names something that cannot be clicked until the chooser is open.  Walk it: card row ->
        # choices -> choice, and print every step, because the choices are the thing that decides whether an
        # item can pick a profile at all.
        cards = [row for row in sub_rows if row["opens"]]
        if args.card:
            cards = [row for row in cards if args.card.lower() in row["text"].lower()]
        if not cards:
            print(f"VERDICT: no opening profile row"
                  f"{'' if not args.card else ' matching ' + repr(args.card)} on this sub-page - the rows above "
                  "are what it draws, and an aim that is not on the page is not clicked", flush=True)
            workflow.close_settings(item_id=ITEM)
            artifacts.finalize(status="failed")
            return 1
        card = cards[0]
        print(f"\ncard row: {card['text']!r} aim={card['aim_row']}", flush=True)
        workflow.click_at(card["aim_row"], item_id=f"{ITEM}.chooser", note="open the profile chooser")
        time.sleep(1.2)
        chooser_frame, _ = workflow._shoot(f"{ITEM}.chooser.open", "detect", "profile-chooser")
        if chooser_frame is None:
            print("VERDICT: no frame after opening the chooser - the choices are unknown", flush=True)
            workflow.close_settings(item_id=ITEM)
            artifacts.finalize(status="failed")
            return 1
        chooser_rows, _ = rows_of(chooser_frame, content_box(workflow.window))
        print(f"=== the chooser draws {len(chooser_rows)} rows ===", flush=True)
        for row in chooser_rows:
            print(f"  y={row['y']:>5} aim={row['aim_row']} {row['text']!r}", flush=True)
        want = [row for row in chooser_rows if args.choose.lower() in row["text"].lower()]
        if not want:
            names = [row["text"] for row in chooser_rows]
            print(f"VERDICT: no choice matching {args.choose!r}.  This build's chooser offers: {names}.  "
                  "Re-run --choose with one of those, and do not assume a profile name because ALSA lists it",
                  flush=True)
            workflow.close_settings(item_id=ITEM)
            artifacts.finalize(status="failed")
            return 1
        aim = want[0]["aim_row"]
        click = workflow.click_at(aim, item_id=f"{ITEM}.choose", note=f"profile {args.choose!r}")
        print(f"choose: {click.summary}", flush=True)
        time.sleep(2.0)
        after_text = card_capture()
        print(f"Active Profile before: {active_profile_lines(before_text)}", flush=True)
        print(f"Active Profile after:  {active_profile_lines(after_text)}", flush=True)
        if active_profile_lines(before_text) == active_profile_lines(after_text):
            print("VERDICT: the click wrote no change on the server - this aim did not choose a profile",
                  flush=True)
        else:
            print("VERDICT: the choice reached the sound server; now the page's own reflection", flush=True)
            frame, _ = workflow._shoot(f"{ITEM}.back", "detect", "sound-page-again")
            if frame is not None:
                again_rows, _ = rows_of(frame, content_box(workflow.window))
                for row in again_rows:
                    if "profile" in row["text"].lower() or "output" in row["text"].lower():
                        print(f"  page now draws: {row['text']!r}", flush=True)
            #: No page-side restore here on purpose: the server names a profile
            #: `output:analog-stereo+input:analog-stereo` and the page draws it in words of its own, and this
            #: probe has not yet measured which words those are.  Guessing the row to click back would be the
            #: same invented aim this harness keeps refusing.  The runner restores on the server
            #: (`pactl set-card-profile <card> <original>`) and verifies the line came back.
            print(f"restore: not attempted by the probe - the runner puts the server back with "
                  f"`pactl set-card-profile` and re-reads this line", flush=True)
    workflow.close_settings(item_id=ITEM)
    final = card_capture()
    print(f"server at exit: {active_profile_lines(final)}", flush=True)
    if active_profile_lines(final) != active_profile_lines(before_text):
        print("WARNING: this probe left the profile changed", flush=True)
    artifacts.finalize(status="passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
