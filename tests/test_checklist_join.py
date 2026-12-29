"""The hand-kept join between a checklist number and an item id, and what makes it wrong.

Which bundle item id settles which numbered upstream checkbox joins only through a person who has read both
documents, so the join is a table in `scripts/checklist_map.py` rather than something derived.  A table like that
goes wrong in two directions and both put a wrong number on `/coverage`, so both are refused at generation time.

Measured on 2026-12-29, in this repository, by writing the check:

* **under-claiming** - checkboxes 23, 24 and 25 of the COSMIC checklist were wired for days
  (`tests/cosmic-settings/test_sound_applications.py`, ids `added.sound_apps_*`) while the coverage page counted
  them as `unknown` and "no test covers this item", because the join table never gained their rows;
* **inventing** - checkboxes 27 and 28 were joined to `input.touchpad_click_settings_write` and
  `input.touchpad_scroll_settings_write` in `tests/cosmic-settings/test_touchpad_settings.py`, and checkbox 30 to
  `applications.default_terminal`: **neither file has ever existed here, and neither id appears anywhere in
  `tests/`**.  The coverage page was claiming three checkboxes were settled by tests that do not exist, and a
  decision entry built on top of it said "the settings half stays automated" in the same invented voice.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("checklist_map", REPO / "scripts" / "checklist_map.py")
checklist_map = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(checklist_map)


def entry(number: int, verdict: str) -> dict[str, str]:
    return {"n": number, "checkbox": f"checkbox {number}", "section": "s", "action": "a", "witness": "w",
            "doc_verdict": verdict, "map_mode": "unknown"}


class TestTheJoinGate:
    def test_a_wired_claim_the_join_table_has_not_kept_up_with_is_a_gap(self, tmp_path):
        """The document says a test exists; the join table has nothing, so the page says none does."""
        gaps = checklist_map.join_gaps([entry(23, "**wired** as `added.sound_apps_streams_visible`")], {}, {})
        assert len(gaps) == 1 and "#23" in gaps[0], gaps
        assert "added.sound_apps_streams_visible" in gaps[0], ("the message has to name the id the document "
                                                              "already names, or nobody can fix the row")

    def test_a_join_naming_a_test_file_that_is_not_in_the_tree_is_a_gap(self, tmp_path):
        gaps = checklist_map.join_gaps([entry(27, "the effect needs finger events")],
                                       {27: ["input.touchpad_click_settings_write"]},
                                       {27: "tests/cosmic-settings/test_touchpad_settings.py"}, repo=tmp_path)
        assert len(gaps) == 1 and "is joined to" in gaps[0], gaps

    def test_a_join_naming_an_id_that_is_not_in_the_test_it_names_is_a_gap(self, tmp_path):
        """The file exists; the thing it is credited with recording does not live in it."""
        test = tmp_path / "tests" / "t.py"
        test.parent.mkdir(parents=True)
        test.write_text('ITEM = "input.touchpad_scroll_settings_write"\n', encoding="utf-8")
        gaps = checklist_map.join_gaps([entry(28, "settings write and read-back")],
                                       {28: ["input.touchpad_click_settings_write"]},
                                       {28: "tests/t.py"}, repo=tmp_path)
        assert len(gaps) == 1 and "is not a string in" in gaps[0], gaps

    def test_a_join_that_matches_the_tree_is_not_reported(self, tmp_path):
        test = tmp_path / "tests" / "t.py"
        test.parent.mkdir(parents=True)
        test.write_text('ITEM = "input.touchpad_scroll_settings_write"\n', encoding="utf-8")
        assert checklist_map.join_gaps([entry(28, "settings write and read-back")],
                                       {28: ["input.touchpad_scroll_settings_write"]},
                                       {28: "tests/t.py"}, repo=tmp_path) == []


class TestThisRepositoryPassesItsOwnGate:
    def test_the_real_join_table_has_no_gaps(self):
        """Not a fixture: the actual tables, against the actual test files, right now.

        This is the line that would have failed for weeks had it existed, on both counts at once - three real
        tests missing from the table and three table rows pointing at files that were never written.
        """
        entries = checklist_map.parse_item_map(checklist_map.DOCS / "cosmic-settings-checklist.md")
        gaps = checklist_map.join_gaps(entries, checklist_map.COSMIC_IDS, checklist_map.COSMIC_TESTS)
        assert not gaps, "\n".join(gaps)

    def test_no_committed_manifest_carries_a_join_gap(self):
        for name in ("cosmic-settings", "system76-power"):
            manifest = json.loads((REPO / "checklists" / f"{name}.json").read_text(encoding="utf-8"))
            assert not manifest.get("join_gaps"), f"{name}: {manifest.get('join_gaps')}"

    def test_every_join_rows_test_file_exists_and_carries_its_id(self):
        """The same rule from the other side, without the document in the way.

        `join_gaps` only inspects checkboxes that appear in the item map; the tables themselves are checked here
        so a row can be added for a number that no document lists and still be caught.
        """
        for number, ids in checklist_map.COSMIC_IDS.items():
            test = checklist_map.COSMIC_TESTS.get(number, "")
            assert test, f"checkbox {number} is joined to ids but to no test file"
            path = REPO / test
            assert path.is_file(), f"checkbox {number}: {test} is not in the tree"
            body = path.read_text(encoding="utf-8")
            for id_ in ids:
                leaf = id_.rsplit(".", 1)[-1]
                assert id_ in body or leaf in body, (
                    f"checkbox {number}: {id_} is credited to {test}, which contains neither the id nor its "
                    f"last component - an id built from a constant reads as coverage while recording nothing")


class TestTheManualJoin:
    """A human verdict reaches its checkbox through `manual_ids` - or it lands nowhere.

    Found 2026-12-29 while wiring the manual registry end-to-end: `hub.checklist.rows()` joined manual
    records by **bundle item id only**, and a manual-mode checkbox has `items: []`.  An operator recording
    `touchpad.two_finger_scroll` produced an entry that rendered fine on `/manual/<id>` and joined to
    **nothing** on `/coverage` - the manual half of the dashboard silently not working for exactly the
    items it exists for.  Nothing about the entry page could reveal that, which is the same lesson as the
    join table above: the join is only as honest as a check that reads both sides.
    """

    def test_a_manual_checkbox_without_a_join_key_is_a_gap(self):
        items = [{"n": 28, "mode": "manual", "manual_ids": []},
                 {"n": 27, "mode": "manual", "manual_ids": ["touchpad.click_behaviour"]},
                 {"n": 20, "mode": "automated", "manual_ids": []}]
        gaps = checklist_map.manual_join_gaps(items)
        assert len(gaps) == 1 and "#28" in gaps[0], gaps

    def test_the_committed_manifests_join_their_manual_items(self):
        for name in ("cosmic-settings", "system76-power"):
            manifest = json.loads((REPO / "checklists" / f"{name}.json").read_text(encoding="utf-8"))
            assert not checklist_map.manual_join_gaps(manifest["items"]), (name,
                                                                           checklist_map.manual_join_gaps(
                                                                               manifest["items"]))

    def test_a_recorded_verdict_reaches_its_manual_checkbox(self):
        from hub.checklist import rows

        manifest = {"items": [{"n": 28, "mode": "manual", "items": [],
                               "manual_ids": ["touchpad.two_finger_scroll"],
                               "checkbox": "scrolling works as expected"}]}
        manuals = [{"id": "man-x", "operator": "jacob", "started": "2026-12-29T05:00:00+0000",
                    "items": ["touchpad.two_finger_scroll"],
                    "verdicts": {"touchpad.two_finger_scroll": "passed"},
                    "notes": {"touchpad.two_finger_scroll": "two fingers, both directions"}}]
        joined = rows(manifest, {}, manuals)
        assert len(joined) == 1 and joined[0]["manual"], joined[0]
        assert joined[0]["manual"][0]["verdict"] == "passed"
        assert joined[0]["manual_ids"] == ["touchpad.two_finger_scroll"]

    def test_a_name_no_checkbox_declares_does_not_fuzzy_join(self):
        """Near-miss names stay unjoined: a checkbox gains a human verdict only by declared key."""
        from hub.checklist import rows

        manifest = {"items": [{"n": 28, "mode": "manual", "items": [],
                               "manual_ids": ["touchpad.two_finger_scroll"],
                               "checkbox": "scrolling works as expected"}]}
        manuals = [{"id": "man-y", "items": ["touchpad.scrolling"],
                    "verdicts": {"touchpad.scrolling": "passed"}, "notes": {}}]
        joined = rows(manifest, {}, manuals)
        assert not joined[0]["manual"], "a near-miss name must not be guessed onto a checkbox"
