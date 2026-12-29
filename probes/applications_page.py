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
from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, active_page, diff_config, run_witness,
                                  restore_config_contents, snapshot_config, snapshot_config_contents)  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow  # noqa: E402

ITEM = "added.applications_page"
PAGE = "applications"  # the measured key; run 20261229T081505Z showed the same label-as-key error here
SUBPAGE = "Default Applications"
WITNESSES = (
    "xdg-settings get default-terminal-emulator 2>&1",
    "ls /usr/share/applications 2>/dev/null | grep -iE 'terminal' | head -8",
)
NAVIGATION_KEYS = ("com.system76.CosmicSettings/v1/active_page",)


def _brief(answer: dict) -> str:
    return answer["answer"] or answer["stderr"] or "(no output)"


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
