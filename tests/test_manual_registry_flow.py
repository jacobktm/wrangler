"""The manual registry walked end-to-end: form fields -> store -> entry page -> coverage row.

Written 2026-12-29 while wiring the first real manual session, which exposed that the pieces had never met:

* `create_manual` (what registration stores) keeps items as **names** with verdict/note maps beside them, and
  both manual pages called `item.get(...)` on those names - the entry page for a **real registration** would
  not open at all.  The existing pins only ever fed the pages dict-shaped items;
* the record form posts `verdict:<item>` names and the handler read flat `verdict`/`item` names, so saving a
  verdict from the real form stored nothing and redirected as if it had.  The page pinned the field names,
  the store pinned the maps, and **no test pinned the two meeting**;
* an empty verdict defaulted to `"cannot tell"` - a finding no person made;
* `start_manual_evidence` collects the version block and witness answers from the box, and no page showed
  any of it.

Each gap is the same shape as the join-table audit: component-level pins, no crossing pin.  A registry
whose halves are each tested and never connected stores observations in a place nobody can see - which is
functionally identical to not recording them, with more confidence.
"""
from __future__ import annotations

from pathlib import Path

from hub.checklist import rows
from hub.render import coverage, entry_items, manual_entry, manual_list
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]

#: exactly what `_manual_register` builds today - names, not dicts
def registered(store: Store, entry_id: str = "man-20261229T060000Z") -> dict:
    entry = {"id": entry_id, "box": "10.17.91.235", "user": "system76", "operator": "jacob",
             "items": ["touchpad.click_behaviour", "touchpad.two_finger_scroll"],
             "started": "2026-12-29T06:00:00+0000", "ended": None, "state": "open",
             "verdicts": {}, "notes": {}}
    store.create_manual(entry)
    return entry


class TestTheRegistrationShapeRenders:
    def test_the_entry_page_for_a_real_registration_opens(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        html = manual_entry(store, "man-20261229T060000Z")
        assert "touchpad.click_behaviour" in html and "touchpad.two_finger_scroll" in html
        assert "not run" in html, ("a registration DECLARES its items, so the table lists them with an "
                                   "explicit not-run verdict; the empty-table note belongs to an entry with "
                                   "no items at all - the old pin claimed that note here and the pin, not "
                                   "the page, was wrong")

    def test_the_list_page_opens_on_the_same_shape(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        html = manual_list(store)
        assert "man-20261229T060000Z" in html

    def test_evidence_collected_at_registration_is_shown_or_its_absence_is(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        html = manual_entry(store, "man-20261229T060000Z")
        assert "No machine evidence recorded yet" in html, ("while an entry is open, a missing block is a "
                                                            "collection gap in words")
        store.update_manual("man-20261229T060000Z",
                            versions={"cosmic-settings": {"installed": "1.12.0~1798041764~24.04~93fdf5e",
                                                          "candidate": "1.12.0~1798041764~24.04~93fdf5e",
                                                          "commit": "93fdf5e"}},
                            versions_raw="cosmic-settings:\n  Installed: 1.12.0~1798041764~24.04~93fdf5e",
                            versions_command="apt-cache policy cosmic-settings",
                            witnesses={"kernel": "6.17.0-1", "compositor_running": "1"})
        html = manual_entry(store, "man-20261229T060000Z")
        assert "93fdf5e" in html, "the version string embeds the commit; the page has to show it"
        assert "apt-cache policy cosmic-settings" in html and "verbatim output" in html


class TestTheFormMeetsTheHandler:
    def test_saving_from_the_rendered_field_names_lands_in_the_store(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        fields = {"verdict:touchpad.click_behaviour": "passed",
                  "note:touchpad.click_behaviour": "left/middle/right all registered, no ghost clicks",
                  "evidence:touchpad.click_behaviour": "manual-man-20261229T060000Z/clicks.txt",
                  "verdict:touchpad.two_finger_scroll": "",
                  "note:touchpad.two_finger_scroll": "tried once, will re-check tomorrow"}
        report = store.record_manual("man-20261229T060000Z", fields)
        entry = store.manual("man-20261229T060000Z")
        assert entry["verdicts"]["touchpad.click_behaviour"] == "passed"
        assert entry["verdicts"]["touchpad.two_finger_scroll"] == "not_run", (
            "an empty verdict is `not_run`, the form's own neutral word - never \"cannot tell\", which is a "
            "finding nobody made")
        assert entry["notes"]["touchpad.click_behaviour"].startswith("left/middle")
        assert "passed" in report["notice"] and report["touched"] == ["touchpad.click_behaviour",
                                                                      "touchpad.two_finger_scroll"]
        html = manual_entry(store, "man-20261229T060000Z")
        assert "left/middle/right all registered" in html, "the receipt and the note are on the page"

    def test_a_submission_with_no_item_rows_records_nothing_and_says_so(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        report = store.record_manual("man-20261229T060000Z", {"operator": "jacob", "stray": "x"})
        assert report["touched"] == [] and "nothing was recorded" in report["notice"]
        assert store.manual("man-20261229T060000Z")["verdicts"] == {}, "silence is not a receipt"

    def test_a_recorded_verdict_reaches_the_coverage_row_it_was_recorded_for(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        store.record_manual("man-20261229T060000Z",
                            {"verdict:touchpad.two_finger_scroll": "passed",
                             "note:touchpad.two_finger_scroll": "smooth both directions"})
        joined = rows({"items": [{"n": 28, "mode": "manual", "items": [],
                                  "manual_ids": ["touchpad.two_finger_scroll"],
                                  "checkbox": "all scrolling settings work as expected"}]},
                      {}, store.manuals())
        assert joined[0]["manual"][0]["verdict"] == "passed"
        html = coverage(store, checklists=REPO / "checklists")
        assert "man-20261229T060000Z" in html, ("against the real committed manifests, the entry shows on "
                                                "the coverage page")


class TestEntryItemsNormalization:
    def test_a_verdict_under_an_undeclared_name_is_its_own_row_not_a_crash_nor_a_guess(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        store.update_manual("man-20261229T060000Z", verdicts={"touchpad.scrolling": "passed"},
                            notes={"touchpad.scrolling": "typo of the join key"})
        items = entry_items(store.manual("man-20261229T060000Z"))
        names = [item["item"] for item in items]
        assert "touchpad.scrolling" in names, "the store holds it; the page shows it as itself"
        rows_28 = rows({"items": [{"n": 28, "mode": "manual", "items": [],
                                   "manual_ids": ["touchpad.two_finger_scroll"],
                                   "checkbox": "scrolling"}]}, {}, store.manuals())
        joined = rows_28[0]["manual"]
        assert all(record.get("verdict") != "passed" for record in joined), (
            "the typo'd `passed` must not reach the checkbox it was not keyed for.  A record with verdict "
            "None for the DECLARED key may join - the entry declared that item and no verdict is filed for "
            "it - which is what the first version of this pin got backwards: it asserted no record joins "
            "at all, and the honest page failed the pin, not the other way round")
