#!/usr/bin/env python3
"""Read the Applications page, and locate the key its default-terminal control writes.

Checklist item 29 ("changing the default terminal affects Super-T", `docs/cosmic-settings-checklist.md`,
Applications) is marked **automatable** and is wired to nothing, because the first half of its witness -
"`xdg-settings` / **the config key**, then press Super-T and witness a terminal window appearing" - has two
unknowns: which key the page's control writes, and whether that key is what `xdg-settings` and Super-T
actually consult.  Writing the test without measuring is how invented ids get into the join table, and this
repository has already been audited for exactly that (2026-12-29: checkbox 30 credited `applications.default_terminal`,
an id that appears nowhere in `tests/`).  So this probe does the prescribed act-then-diff:

    1. the **desktop-side witnesses, before**: `xdg-settings get default-terminal-emulator` and the list of
       terminal `.desktop` names the system offers - so "the key moved" can be read beside "what xdg thinks
       the default is", not instead of it;
    2. the **navigation and its answer**: `go_to_page("Applications")`, and the `active_page` key the page
        reports, which no measurement in this tree records;
    3. the page's **words in reading order** - the option list a test would aim at, copied from the frame;
    4. `--act LABEL` (repeatable, labels only from a prior survey): the workflow's `act()` clicks it and this
       probe prints the `config_diff` under both config roots, key by key, old value -> new;
    5. the **cross-check after each act**: `xdg-settings get default-terminal-emulator` re-asked.  If the key
       moved but xdg did not change, Super-T will not follow the control, and item 29's real finding is that
       seam - a fact this probe exists to distinguish from "the test failed".

Both config trees are snapshotted byte-level and restored in `finally`, and the run re-diffs to prove it left
nothing behind.

| verdict | meaning |
| --- | --- |
| `wrote N key(s)` + xdg changed | the settings half of item 29 has a key to assert and a real effect |
| `wrote N key(s)` + xdg unchanged | the page writes something xdg does not consult - the seam is the finding |
| `wrote no key under either root` | the control's store is elsewhere (or nowhere) - item 29 stays unwired |

Run: ``.venv/bin/python probes/applications_page.py`` (read-only), then
``.venv/bin/python probes/applications_page.py --act "<label the survey printed>"``.
"""
from __future__ import annotations

import argparse  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic.rows import content_box  # noqa: E402
from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, active_page, diff_config, read_config_value,
                                  run_witness, restore_config_contents, snapshot_config,
                                  snapshot_config_contents)  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.applications_page"
PAGE = "applications"  # the measured key; run 20261229T081505Z showed the same label-as-key error here
SUBPAGE = "Default Applications"
#: the one key the Terminal picker is measured to write (act-diff, 2026-12-29) - the walk's witness
SHORTCUTS_KEY = "com.system76.CosmicSettings.Shortcuts/v1/system_actions"
WITNESSES = (
    "xdg-settings get default-terminal-emulator 2>&1",
    "ls /usr/share/applications 2>/dev/null | grep -iE 'terminal' | head -8",
)
NAVIGATION_KEYS = ("com.system76.CosmicSettings/v1/active_page",)
PICKER_MARK = "preferences"   # measured 2026-12-29: `Terminal Preferences` is stable in both picker readings


def _brief(answer: dict) -> str:
    return answer["answer"] or answer["stderr"] or "(no output)"


def _terminal_lines(workflow) -> list[tuple[int, list[dict]]]:
    """Every word line carrying 'Terminal', grouped by y, with boxes - the picker walk's candidates."""
    reading = workflow.positioned_words(item_id=f"{ITEM}.picker-read")
    lines: dict[int, list[dict]] = {}
    for word in reading.get("words", []):
        if word["word"].lower().startswith("terminal"):
            lines.setdefault(word["box"][1] // 12, []).append(word)
    return [(band, sorted(words, key=lambda w: w["box"][0])) for band, words in sorted(lines.items())]


def _open_picker(workflow, log: list) -> bool:
    """Open the Terminal picker and believe it only by its stable word.

    Measured: the row's drawn value reads `COSMIC Terminal` in one run and `Terminal ४७` in the next
    (the icon fuses into the word), so no single phrase is safe; `Terminal Preferences` was stable in
    both readings, and only that decides whether the popup is open.
    """
    for label, below in (("COSMIC Terminal", None), ("Terminal", "Thunderbird")):
        result = workflow.act(label, item_id=f"{ITEM}.picker", below=below, config_roots=())
        reading = workflow.positioned_words(item_id=f"{ITEM}.picker")
        seen = any(w["word"].lower() == PICKER_MARK for w in reading.get("words", []))
        log.append({"aim": label, "below": below, "act": result.summary, "picker_seen": seen})
        if seen:
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Read the Applications page; optionally click a label and "
                                                 "print which config keys it writes, with xdg re-asked.")
    parser.add_argument("--act", metavar="LABEL", action="append", default=[],
                        help="a control label printed by a prior survey; repeatable. Every tree is restored "
                             "at the end either way.")
    parser.add_argument("--below", metavar="LABEL", action="append", default=[],
                        help="per-act disambiguator, aligned by position with --act ('' to skip).  Measured "
                             "2026-12-29: the terminal picker's second item reads `{$_] Terminal` to OCR - "
                             "the label a person sees is not a phrase the matcher can demand, and the honest "
                             "aim is 'the Terminal row BELOW COSMIC Terminal', which is what a person says.")
    parser.add_argument("--picker", action="store_true",
                        help="walk the Terminal picker with measured geometry: open it, print every "
                             "Terminal-bearing word line with its box, and click each candidate's center in "
                             "turn, printing the key diff after each.  Written after run "
                             "20261229T093223Z-f07966: the phrase anchor aimed at a line that dismissed the "
                             "popup, and only per-candidate key witnesses can say which line is the real item.")
    args = parser.parse_args()

    artifacts = RunArtifacts.create("/tmp/opencode/applications-page-runs",
                                    metadata={"probe": "applications_page", "acts": args.act})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)
    workflow.close_settings(item_id=ITEM)

    print("=== 1. what the desktop thinks before anything opens ===", flush=True)
    for command in WITNESSES:
        answer = run_witness(command)
        print(f"  $ {command}\n    rc={answer['returncode']} {_brief(answer)[:200]}", flush=True)

    contents_before = {root: snapshot_config_contents(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    hashes_before = {root: snapshot_config(root) for root in (CONFIG_ROOT, STATE_ROOT)}
    try:
        nav = workflow.go_to_page(PAGE, item_id=ITEM)
        print(f"\n=== 2. page {PAGE!r}: {nav.summary} | active_page={active_page()!r} ===", flush=True)
        # Measured 2026-12-29: the top-level Applications page lists rows only - "Default Applications",
        # "Startup applications", "X11 applications compatibility" - and the default-terminal control lives
        # one level down, so the survey has to open that row to read the option list a test would aim at.
        sub = workflow.open_subpage(SUBPAGE, item_id=f"{ITEM}.subpage")
        print(f"    sub-page {SUBPAGE!r}: {sub.summary} | active_page={active_page()!r}", flush=True)
        frame, _ = workflow._shoot(ITEM, "detect", "applications-default-page")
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
        lines: dict[int, list] = {}
        for word in words:
            lines.setdefault(word.box[1] // 12, []).append(word)
        for key in sorted(lines):
            row = sorted(lines[key], key=lambda word: word.box[0])
            print(f"  y {row[0].box[1]:5}  {' '.join(word.word for word in row)}", flush=True)

        if args.picker:
            print("\n=== 3b. the Terminal picker, walked by measured geometry ===", flush=True)
            attempts: list[dict] = []
            if not _open_picker(workflow, attempts):
                for record in attempts:
                    print(f"  open attempt {record}", flush=True)
                print("VERDICT: the picker never opened under either measured aim", flush=True)
            else:
                for record in attempts:
                    print(f"  open: {record['act']} -> picker seen={record['picker_seen']}", flush=True)
                candidates = _terminal_lines(workflow)
                print(f"  Terminal-bearing lines while the picker is open ({len(candidates)}):", flush=True)
                for band, words in candidates:
                    boxes = " ".join(f"{w['word']}@{w['box']}" for w in words)
                    print(f"    y {band * 12:5}  {boxes}", flush=True)
                for band, words in candidates:
                    box = words[0]["box"]
                    point = (box[0] + box[2] // 2, box[1] + box[3] // 2)
                    before_contents = {root: snapshot_config_contents(root)
                                       for root in (CONFIG_ROOT, STATE_ROOT)}
                    click = workflow.click_at(point, item_id=f"{ITEM}.picker-click",
                                              note=f"terminal-line-y{band * 12}")
                    stored = read_config_value(CONFIG_ROOT, SHORTCUTS_KEY)
                    changed = any((snapshot_config_contents(root) != before_contents[root])
                                  for root in (CONFIG_ROOT, STATE_ROOT))
                    print(f"\n  click at {point} (line y {band * 12}, first word {words[0]['word']!r}): "
                          f"{click.summary} | keys changed={changed} | "
                          f"{SHORTCUTS_KEY}={stored!r}", flush=True)
                    if changed or (stored and "gnome" in stored):
                        print("  -> this line is a real item; re-opening for the next candidate is "
                              "pointless, stop the walk", flush=True)
                        break
                    if not _open_picker(workflow, []):
                        print("  picker did not re-open; walk ends here", flush=True)
                        break
                print("VERDICT: the walk above names, by key witness, which measured line the picker's "
                      "real item is - the boxes are the geometry a test may use", flush=True)
            workflow.close_settings(item_id=ITEM)
            return 0

        if args.act:
            print("\n=== 4/5. act, diff, and re-ask xdg ===", flush=True)
            for index, label in enumerate(args.act):
                below = (args.below[index] or None) if index < len(args.below) else None
                result = workflow.act(label, item_id=f"{ITEM}.act", below=below,
                                      config_roots=(CONFIG_ROOT, STATE_ROOT))
                report = result.data or {}
                print(f"\n  {label!r}: {result.summary}", flush=True)
                if not report.get("located"):
                    print(f"    NOT LOCATED - candidates were "
                          f"{[c.get('line') for c in report.get('candidates', [])][:4]}; nothing was clicked",
                          flush=True)
                    continue
                moved = 0
                after_contents = {root: snapshot_config_contents(root) for root in (CONFIG_ROOT, STATE_ROOT)}
                for root_name, diff in (report.get("config_diff") or {}).items():
                    for key in diff.get("appeared", []):
                        blob = (after_contents.get(Path(root_name)) or {}).get(key) or b""
                        print(f"    [{root_name}] wrote {key} -> {snapshot_config(root_name).get(key)!r} "
                              f"content={blob[:400]!r}", flush=True)
                        moved += 1
                    for key in diff.get("changed", []):
                        pair = diff.get("values", {}).get(key) or {}
                        blob = (after_contents.get(Path(root_name)) or {}).get(key) or b""
                        print(f"    [{root_name}] changed {key}: {pair.get('before')!r} -> "
                              f"{pair.get('after')!r} content={blob[:400]!r}", flush=True)
                        moved += 1
                after_xdg = run_witness(WITNESSES[0])
                print(f"    xdg now: rc={after_xdg['returncode']} {_brief(after_xdg)[:120]} | "
                      f"keys moved: {moved}", flush=True)
                # Re-read the page after the click: on THIS page the controls are pickers (measured 2026-12-29:
                # `Terminal  COSMIC Terminal` is a row whose value opens a list), so the honest next label for
                # `--act` is whatever the click opened.  An act that opens a picker writes no key - the probe
                # says so in words and shows the list rather than leaving the next click to imagination.
                frame_after, _ = workflow._shoot(f"{ITEM}.after", "detect", f"after-{label[:24]}")
                if frame_after is not None and workflow.window:
                    try:
                        words_after = words_in_region(frame_after, content_box(workflow.window)) or []
                    except OcrUnavailable as error:
                        print(f"    (page after the click unreadable: {error})", flush=True)
                        words_after = []
                    lines_after: dict[int, list] = {}
                    for word in words_after:
                        lines_after.setdefault(word.box[1] // 12, []).append(word)
                    print(f"    page after clicking {label!r} ({len(words_after)} words):", flush=True)
                    for key in sorted(lines_after):
                        row = sorted(lines_after[key], key=lambda word: word.box[0])
                        print(f"      y {row[0].box[1]:5}  {' '.join(word.word for word in row)}", flush=True)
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
        print("VERDICT: " + ("run left nothing behind outside navigation keys"
                             if not any(disturbed.values())
                             else f"RESIDUE left behind: {disturbed}"), flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
