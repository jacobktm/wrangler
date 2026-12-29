#!/usr/bin/env python3
"""Regenerate `checklists/<suite>.json` from the project's own documents.

The checklist's *words* stay in `docs/cosmic-settings-checklist.md` and `docs/checklist-coverage.md`; this script
turns them into the machine view the hub renders, and merges in the mode decisions that belong to a person rather
than to a parser (kept in `checklists/decisions.json`, which says *why* an item is manual and when that was
decided).  Running it and committing the result is how a checklist update propagates: the diff shows which
checkbox appeared, disappeared, or changed wording, and a decision that no longer matches a checkbox shows up as
an `unknown` mode rather than being dropped.

Usage:  python3 scripts/checklist_map.py            # rewrite both manifests
        python3 scripts/checklist_map.py --check    # fail if the committed manifests are stale
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hub.checklist import parse_coverage_tables, parse_item_map  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
DOCS = REPO / "docs"

#: Which bundle item id covers which numbered COSMIC Settings checkbox.  Hand-checked, because the coverage
#: document names ids (`time.seconds_in_preview_and_panel`) while the checklist numbers checkboxes ("32"), and the
#: two vocabularies only join through a human who has read both.  An item absent from this table is rendered as
#: "no test covers this item", which is the honest default: nothing is inferred into coverage.
COSMIC_IDS: dict[int, list[str]] = {
    4: ["appearance.color_mode_applies_per_app_type"],
    7: ["desktop.panel_autohide_immediate"],
    8: ["desktop.panel_autohide_immediate"],
    11: ["desktop.dock_autohide_immediate"],
    12: ["desktop.dock_autohide_immediate"],
    15: ["displays.rearrange_by_dragging"],
    16: ["displays.rearrange_by_dragging"],
    # The item map states these joins in prose ("**automated** as `added.sound_output_volume`, …", 2026-12-25 runs)
    # and the join table had nothing for either checkbox, so the coverage page called items 19 and 21 uncovered while
    # their tests sat green in `tests/cosmic-settings/`.  `join_gaps` now catches that direction too.
    19: ["added.sound_output_volume", "added.sound_input_volume", "added.sound_volumes_independent"],
    20: ["added.sound_balance_works", "added.sound_balance_after_volume"],
    21: ["added.sound_amplification_switch", "added.sound_amplification_ceiling"],
    23: ["added.sound_apps_streams_visible"],
    24: ["added.sound_app_volume_only_selected"],
    25: ["added.sound_apps_stream_removal"],
    26: ["power.mode_applies_and_shows_in_applet"],
    27: ["touchpad.settings_click_behaviour", "touchpad.settings_tap_to_click"],
    28: ["touchpad.settings_two_finger_scroll"],
    29: ["applications.default_terminal_writes_shortcuts", "applications.default_terminal_super_t"],
    30: ["shortcuts.global_x11"],
    32: ["time.twenty_four_hour_everywhere"],
    #: the seconds halves belong to 33, not 32 - measured against the test file's own words
    #: (`test_seconds_appear_in_the_settings_preview`: "First half of item 33"), and worth stating because
    #: the old join over-credited 32 and left 33 rendering as "no test covers this item" **in the same run**
    #: whose bundle recorded `time.seconds_in_preview_and_panel.panel-on` and `.preview-on` as passed.
    33: ["time.seconds_in_preview_and_panel"],
    36: ["system.hostname_changes"],
}

#: Which test file carries each of those ids, so the coverage page links a checkbox to a file a person can read.
COSMIC_TESTS: dict[int, str] = {
    4: "tests/cosmic-settings/test_appearance_mode.py",
    7: "tests/cosmic-settings/test_panel_autohide.py",
    8: "tests/cosmic-settings/test_panel_autohide.py",
    11: "tests/cosmic-settings/test_dock_autohide.py",
    12: "tests/cosmic-settings/test_dock_autohide.py",
    15: "tests/cosmic-settings/test_display_rearrange.py",
    16: "tests/cosmic-settings/test_display_rearrange.py",
    19: "tests/cosmic-settings/test_sound_volume.py",
    20: "tests/cosmic-settings/test_sound_balance.py",
    21: "tests/cosmic-settings/test_sound_amplification.py",
    23: "tests/cosmic-settings/test_sound_applications.py",
    24: "tests/cosmic-settings/test_sound_applications.py",
    25: "tests/cosmic-settings/test_sound_applications.py",
    26: "tests/cosmic-settings/test_power_mode.py",
    27: "tests/cosmic-settings/test_touchpad_settings.py",
    28: "tests/cosmic-settings/test_touchpad_settings.py",
    29: "tests/cosmic-settings/test_default_terminal.py",
    30: "tests/cosmic-settings/test_global_shortcuts_x11.py",
    32: "tests/cosmic-settings/test_time_format.py",
    33: "tests/cosmic-settings/test_time_format.py",
    36: "tests/cosmic-settings/test_system_hostname.py",
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:60]


def join_gaps(entries: list[dict[str, str]], ids_by_number: dict[int, list[str]],
              tests_by_number: dict[int, str], *, repo: Path = REPO) -> list[str]:
    """Where a hand-kept checkbox-to-item-id join contradicts the documents or the test tree.

    Which id covers which numbered checkbox joins only through a human who has read both vocabularies, and a
    hand-kept table drifts in two directions that both put a wrong number on `/coverage`:

    * the item map says **wired** as an id and the join table has no row for that checkbox - the checkbox renders
      "no test covers this item", under-claiming work that exists (measured 2026-12-29 on checkboxes 23, 24 and
      25, all three real tests in `tests/cosmic-settings/test_sound_applications.py`, all three shown `unknown`);
    * the join table names an id that is not a string in the file it names, or names a file that is not in the
      tree - the checkbox is counted as covered by something that does not exist (measured the same day:
      checkboxes 27 and 28 joined to `input.touchpad_*` in a `test_touchpad_settings.py` that has never been in
      this repository, and 30 joined to `applications.default_terminal`, which appears nowhere in `tests/`).

    Its own function so both directions can be pinned against a temporary tree, rather than only by editing the
    project's real join table and seeing what the gate says.
    """
    gaps: list[str] = []
    for entry in entries:
        number = entry["n"]
        ids = ids_by_number.get(number, [])
        verdict = entry.get("doc_verdict", "")
        named = re.findall(r"`([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)`", verdict)
        # A file named in the verdict (`test_sound_volume.py`) is not a bundle id, and treating it as one would make
        # this gate cry wolf on every row that cites its test file.  A `setup.*` id names the harness's own
        # preparation, not the product claim - measured 2026-12-29, item 20's row cites `setup.sound_page` because a
        # setup failure cascade-failed the balance items - and joining it would credit the checkbox with coverage it
        # does not have.
        named = [name for name in named
                 if not re.search(r"\.(py|md|json|txt|deb|ini|log)$", name) and not name.startswith("setup.")]
        if "**wired**" in verdict.lower() and not ids and not named:
            gaps.append(f"#{number}: the document says **wired** and names no id, and the join table has nothing")
        # The other phrasing the documents use for the same claim - "**automated** as `added.sound_output_volume`" -
        # was invisible to this gate, and measured 2026-12-29 it had left checkboxes 19 and 21 rendered as
        # "no test covers this item" while both tests existed and had passed runs recorded in the coverage document.
        for name in named:
            if name not in ids:
                gaps.append(f"#{number}: the document names {name} for this checkbox and the join table does not "
                            "carry it, so the coverage page cannot join the verdict to the checkbox")
        for id_ in ids:
            test = tests_by_number.get(number, "")
            if not test or not (repo / test).is_file():
                gaps.append(f"#{number}: {id_} is joined to {test or 'no test file'}")
            elif id_ not in (repo / test).read_text(encoding="utf-8"):
                gaps.append(f"#{number}: {id_} is not a string in {test}")
    return gaps


def manual_join_gaps(items: list[dict]) -> list[str]:
    """Manual-mode checkboxes that have no join key, so a human verdict could not attach to them.

    The mirror of `join_gaps`, and found by the same kind of audit on the same day.  A manual verdict is joined
    to its checkbox by a name the person types into the manual form; if the manifest carries no such name for a
    manual item, the verdict lands in the store, renders on the entry page, and **silently joins to nothing on
    `/coverage`** - the manual half of the dashboard not working for exactly the items it exists for.  The keys
    come from `checklists/decisions.json` (`manual_ids`), the same hand-kept, human-read source as every other
    join, which is why the gate refuses to let a manual checkbox exist without one.
    """
    gaps = []
    for item in items:
        if item.get("mode") == "manual" and not item.get("manual_ids"):
            gaps.append(f"#{item.get('n')}: mode `manual` with no `manual_ids` join key - a recorded human "
                        "verdict would join to nothing")
    return gaps


def plain(text: str) -> str:
    """Checkbox wording with code formatting removed, which is how a decision entry is keyed.

    The generator keys a system76-power decision by the checkbox's *wording*, and the wording in the document wraps
    words like `switchable` in backticks.  Treating the raw cell as the key made a decision entry that a person
    copied straight out of the manifest - where backticks are already stripped - fail to match, silently dropping
    that entry's mode and prose.  Backticks are formatting, not wording, so both sides are normalised here.
    """
    return re.sub(r"`", "", str(text or "")).strip()


def unused_decision_gaps(entries: list[dict], consumed: set[str], *, key: str) -> list[str]:
    """A reviewed decision in `decisions.json` that matched no checkbox, so its prose was dropped in silence.

    Found the same way the other join gaps were: an entry keyed by an item number that no longer exists, or by
    checklist wording whose text drifted (the generator matches wording exactly).  Nothing else notices - the
    manifest is still valid JSON, the item still renders, and the mode, the `needs` reason and the friendly line
    that a person wrote simply do not appear.  A reviewed sentence that lands nowhere is worse than a typo, because
    a typo is at least visible.
    """
    gaps = []
    for entry in entries:
        raw = entry.get(key, "")
        value = plain(raw) if key == "checklist" else str(raw).strip()
        label = f"{key}={value}" if value else "decision entry with no " + repr(key) + " key: " + json.dumps(entry)[:120]
        if not value:
            gaps.append(label + " - nothing to match it against, so this decision is ignored")
        elif value not in consumed:
            gaps.append(f"{label} matches no checkbox - its mode, reason and friendly line are dropped "
                        "(the wording or the numbering moved)")
    return gaps


def cosmic(decisions: dict[str, list[dict[str, str]]]) -> dict:
    """The 36 upstream COSMIC checkboxes, in the order the item map lists them."""
    items = []
    entries = parse_item_map(DOCS / "cosmic-settings-checklist.md")
    by_number = {decision["n"]: decision for decision in decisions.get("cosmic-settings", [])}
    for entry in entries:
        number = entry["n"]
        decision = by_number.get(number, {})
        ids = COSMIC_IDS.get(number, [])
        if decision.get("mode"):
            mode = decision["mode"]
        elif ids:
            mode = "automated"
        elif entry["map_mode"] in ("automated",):
            mode = "automated"
        else:
            mode = entry["map_mode"] if entry["map_mode"] in ("not-automated", "manual") else "unknown"
        items.append({
            "n": number, "section": entry["section"], "checkbox": entry["checkbox"],
            # The plain-language line the hub's primary view is built from.  It lives in `decisions.json` with the
            # mode argument because the manifests are generated: prose written only into a manifest is lost the next
            # time anyone runs this script, and a checklist row nobody can read is a row nobody reviews.
            "friendly": decision.get("friendly", ""), "coverage_friendly": decision.get("coverage_friendly", ""),
            "mode": mode,
            "items": ids, "test": COSMIC_TESTS.get(number, ""),
            "manual_ids": list(decision.get("manual_ids") or []),
            "decision": decision.get("why", ""), "decided": decision.get("decided", ""),
            "needs": decision.get("needs", entry.get("doc_verdict", "")[:200]),
        })
    joins = ([f"cosmic-settings {gap}" for gap in join_gaps(entries, COSMIC_IDS, COSMIC_TESTS)]
             + [f"cosmic-settings {gap}" for gap in manual_join_gaps(items)]
             + [f"cosmic-settings {gap}" for gap in unused_decision_gaps(
                   decisions.get("cosmic-settings", []), {str(entry["n"]) for entry in entries}, key="n")])
    return {"suite": "cosmic-settings",
            "source": "https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md",
            "parsed_from": "docs/cosmic-settings-checklist.md (## Item map)",
            "join_gaps": joins, "items": items}


def power(decisions: dict[str, list[dict[str, str]]]) -> dict:
    """The system76-power checklist, from the coverage document's own item -> test -> id tables."""
    by_text = {plain(decision["checklist"]): decision for decision in decisions.get("system76-power", [])}
    items, seen, consumed = [], set(), set()
    rows = parse_coverage_tables(DOCS / "checklist-coverage.md",
                                 sections=("CLI checklist", "GNOME Shell checklist"))
    for number, row in enumerate(rows, start=1):
        text = re.sub(r"`", "", row["checklist"]).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        consumed.add(plain(row["checklist"]))
        # The cell holds prose as well as ids: "`cli.graphics_power` (guarded item - see …)".  Backticks go first,
        # because an id wrapped in them is still an id, and anything that is not an id is dropped rather than
        # carried into a coverage row that would then claim a verdict for a name the bundle never records.
        cell = row["item_id"].replace("`", "")
        ids = []
        for part in re.split(r"[,;]", cell):
            token = part.strip().split(" ")[0].strip()
            if re.match(r"^[a-z][a-z0-9_.]*$", token):
                ids.append(token)
        test = row["test"].strip().strip("`")
        decision = by_text.get(plain(row["checklist"]), {})
        items.append({
            "n": number, "section": row.get("section", ""), "checkbox": text,
            # Reviewed in `checklists/decisions.json`, keyed by the checkbox's own wording, because these manifests
            # are generated and the hub's primary view is built from this line.
            "friendly": decision.get("friendly", ""), "coverage_friendly": decision.get("coverage_friendly", ""),
            "mode": decision.get("mode") or ("automated" if ids else "not-automated"),
            "items": ids, "test": test, "manual_ids": list(decision.get("manual_ids") or []),
            "decision": decision.get("why", ""),
            "decided": decision.get("decided", ""), "needs": decision.get("needs", ""),
        })
    return {"suite": "system76-power",
            "source": "https://github.com/pop-os/system76-power/blob/master/TESTING.md",
            "parsed_from": "docs/checklist-coverage.md (the item -> test -> id tables)",
            "join_gaps": ([f"system76-power {gap}" for gap in manual_join_gaps(items)]
                          + [f"system76-power {gap}" for gap in unused_decision_gaps(
                                decisions.get("system76-power", []), consumed, key="checklist")]),
            "items": items}


def main(argv: list[str]) -> int:
    checking = "--check" in argv
    decisions_path = CHECKLISTS / "decisions.json"
    decisions = json.loads(decisions_path.read_text(encoding="utf-8")) if decisions_path.is_file() else {}
    CHECKLISTS.mkdir(exist_ok=True)
    stale: list[str] = []
    for suite, manifest in (("cosmic-settings", cosmic(decisions)), ("system76-power", power(decisions))):
        path = CHECKLISTS / f"{suite}.json"
        rendered = json.dumps(manifest, indent=2) + "\n"
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if checking and current != rendered:
            stale.append(str(path))
        if not checking:
            path.write_text(rendered, encoding="utf-8")
        modes: dict[str, int] = {}
        for item in manifest["items"]:
            modes[item["mode"]] = modes.get(item["mode"], 0) + 1
        print(f"{suite}: {len(manifest['items'])} items, modes {modes}")
        # A coverage table that under-claims is a wrong number on the page a person uses to choose what to write
        # next, so a broken hand-join fails the gate rather than printing a tally that looks plausible.
        gaps = manifest.get("join_gaps") or []
        for gap in gaps:
            print(f"  JOIN GAP {gap}")
        if checking and gaps:
            stale.append(f"{suite} join table")
    if stale:
        print("stale: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
