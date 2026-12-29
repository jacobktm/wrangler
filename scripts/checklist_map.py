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
    26: ["power.mode_applies_and_shows_in_applet"],
    27: ["input.touchpad_click_settings_write", "input.touchpad_scroll_settings_write"],
    28: ["input.touchpad_scroll_settings_write"],
    30: ["applications.default_terminal", "applications.x11_global_shortcut"],
    32: ["time.twenty_four_hour_everywhere", "time.seconds_in_preview_and_panel"],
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
    26: "tests/cosmic-settings/test_power_mode.py",
    27: "tests/cosmic-settings/test_touchpad_settings.py",
    28: "tests/cosmic-settings/test_touchpad_settings.py",
    30: "tests/cosmic-settings/test_default_terminal.py",
    32: "tests/cosmic-settings/test_time_format.py",
    36: "tests/cosmic-settings/test_system_hostname.py",
}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:60]


def cosmic(decisions: dict[str, list[dict[str, str]]]) -> dict:
    """The 36 upstream COSMIC checkboxes, in the order the item map lists them."""
    items = []
    by_number = {decision["n"]: decision for decision in decisions.get("cosmic-settings", [])}
    for entry in parse_item_map(DOCS / "cosmic-settings-checklist.md"):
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
            "n": number, "section": entry["section"], "checkbox": entry["checkbox"], "mode": mode,
            "items": ids, "test": COSMIC_TESTS.get(number, ""),
            "decision": decision.get("why", ""), "decided": decision.get("decided", ""),
            "needs": decision.get("needs", entry.get("doc_verdict", "")[:200]),
        })
    return {"suite": "cosmic-settings",
            "source": "https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md",
            "parsed_from": "docs/cosmic-settings-checklist.md (## Item map)",
            "items": items}


def power(decisions: dict[str, list[dict[str, str]]]) -> dict:
    """The system76-power checklist, from the coverage document's own item -> test -> id tables."""
    by_text = {decision["checklist"]: decision for decision in decisions.get("system76-power", [])}
    items, seen = [], set()
    rows = parse_coverage_tables(DOCS / "checklist-coverage.md",
                                 sections=("CLI checklist", "GNOME Shell checklist"))
    for number, row in enumerate(rows, start=1):
        text = re.sub(r"`", "", row["checklist"]).strip()
        if not text or text in seen:
            continue
        seen.add(text)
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
        decision = by_text.get(row["checklist"].strip(), {})
        items.append({
            "n": number, "section": row.get("section", ""), "checkbox": text,
            "mode": decision.get("mode") or ("automated" if ids else "not-automated"),
            "items": ids, "test": test, "decision": decision.get("why", ""),
            "decided": decision.get("decided", ""), "needs": decision.get("needs", ""),
        })
    return {"suite": "system76-power",
            "source": "https://github.com/pop-os/system76-power/blob/master/TESTING.md",
            "parsed_from": "docs/checklist-coverage.md (the item -> test -> id tables)",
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
    if stale:
        print("stale: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
