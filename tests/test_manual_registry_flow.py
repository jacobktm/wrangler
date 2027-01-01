"""The manual record walked end-to-end: form fields -> store -> entry page -> the checklist line it belongs to.

Written 2026-12-29 while wiring the first real manual session, which exposed that the pieces had never met:

* `create_manual` (what registration stores) keeps items as **names** with verdict/note maps beside them, and both
  manual pages called `item.get(...)` on those names - the entry page for a **real registration** would not have
  opened at all.  The pins then in place only ever fed the pages dict-shaped items;
* the record form posted `verdict:<item>` names and the handler read flat `verdict`/`item` names, so saving a verdict
  from the real form stored nothing and redirected as if it had.  The page pinned the field names, the store pinned
  the maps, and **no test pinned the two meeting**;
* an empty verdict defaulted to `"cannot tell"` - a finding no person made;
* `start_manual_evidence` collects the version block and witness answers from the box, and no page showed any of it.

Section 8 of issue #1 retired the free-standing entry as an **input** surface: `POST /manual/register`,
`/manual/<id>/record` and `/manual/<id>/close` answer 410, and recording what a person saw moved to a manual session
attached to a campaign side, where the side's run supplies the box, package version and checklist revision the entry
could not carry.  The entries themselves stay readable - one section on `/history`, one page per entry under
`/history/manual/<id>` - so these pins moved with the surface rather than shrinking:

* the shape registration wrote still renders, because a store full of those entries still has to be readable;
* the crossing pin - rendered field names into the handler that reads them - is now on the session page, the only
  place left with a verdict form, and the pin that a legacy entry page offers **no** form is pinned alongside it;
* a hand verdict still reaches the checklist line it was recorded for, checked against the committed manifests.

Each of those is the same shape as the join-table audit: component-level pins, no crossing pin.  A registry whose
halves are each tested and never connected stores observations in a place nobody can see - functionally identical to
not recording them, with more confidence.
"""
from __future__ import annotations

import re
from pathlib import Path

from hub import manual, vocabulary as words
from hub.checklist import rows
from hub.render import (checklist_item, checklist_page, entry_items, history, manual_entry, session_page)
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]

#: exactly what `_manual_register` built: names, not dicts
def registered(store: Store, entry_id: str = "man-20261229T060000Z") -> dict:
    entry = {"id": entry_id, "box": "10.17.91.235", "user": "system76", "operator": "jacob",
             "items": ["touchpad.click_behaviour", "touchpad.two_finger_scroll"],
             "started": "2026-12-29T06:00:00+0000", "ended": None, "state": "open",
             "verdicts": {}, "notes": {}}
    store.create_manual(entry)
    return entry


def session(store: Store, session_id: str = "sess-20261229T060000Z") -> dict:
    """An open manual session on a candidate-side run, as the store keeps it.

    Sessions hang off a run (`hub.store.session_dir`), so the run record is written first.  The session is written
    directly rather than through `hub.manual.start`, because this module's pins are about what a submitted form does to
    a session that exists: `start` also dials a box to open the log captures, and the pins that hold what it dials and
    refuse to dial are in `tests/test_hub_manual_sessions.py`.  What is written here is the shape `start` writes - the
    lines fixed at opening, the state, the side, the run it belongs to - because a pin about a form's field names is
    only worth having if the form it reads is the real one.
    """
    store.save_run("10.17.91.235", "run-20261229T050000Z",
                   {"host": "10.17.91.235", "run_id": "run-20261229T050000Z", "suite": "cosmic-settings",
                    "campaign": "pop-os-cosmic-settings-pr-2378", "started": "2026-12-29T05:00:00+0000",
                    "finished": "2026-12-29T05:31:00+0000", "run_status": "passed"})
    record = {"id": session_id, "campaign": "pop-os-cosmic-settings-pr-2378", "side": "candidate",
              "state": words.SESSION_OPEN, "runner": "jacob", "started": "2026-12-29T06:00:00+0000",
              "ended": None, "host": "10.17.91.235", "run_id": "run-20261229T050000Z",
              "suite": "cosmic-settings", "checklist_sha256": "1234abcd56",
              "lines": [{"id": "touchpad.two_finger_scroll", "n": 28, "slug": "all-scrolling-settings-work-as-expected",
                         "checkbox": "- [ ] all scrolling settings work as expected"}],
              "records": [], "captures": [], "events": []}
    store.save_session(record)
    return record


class TestTheRegistrationShapeRenders:
    """The entries a live store already holds are still readable, on the page that replaced the manual list."""

    def test_the_entry_page_for_a_real_registration_opens(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        html = manual_entry(store, "man-20261229T060000Z")
        assert "touchpad.click_behaviour" in html and "touchpad.two_finger_scroll" in html
        assert "not run" in html, ("a registration DECLARES its items, so the table lists them with an "
                                   "explicit not-run verdict; the empty-table note belongs to an entry with "
                                   "no items at all - the old pin claimed that note here and the pin, not "
                                   "the page, was wrong")

    def test_the_history_page_lists_the_entry_on_the_same_shape(self, tmp_path):
        """/manual is gone; the entries it left are a section of /history, and the section reads the same shape.

        The column that matters is the last one: an entry that records no versions is evidence for the observation
        only, and the page says which of the two it is rather than leaving a blank.
        """
        store = Store(tmp_path / "store")
        registered(store)
        html = history(store)
        assert "man-20261229T060000Z" in html
        assert "Manual entries recorded outside a campaign" in html
        assert "it records no versions at all" in html, \
            "the row says what the entry can be evidence for, which is less than a session's verdict can be"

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

    def test_a_legacy_entry_page_offers_no_form_and_says_what_replaced_it(self, tmp_path):
        """The entry page is history now, and says so in the sentence a reader needs.

        Section 8 kept the entries and retired the write routes; a "Save verdicts" button on this page would invite
        new observations that carry no build attribution into a store that must not read them as verdicts about a
        build.  So this pin is the absence of a control, and the sentence that points a person at the surface that
        does record - a session opened from the campaign page.
        """
        store = Store(tmp_path / "store")
        registered(store)
        html = manual_entry(store, "man-20261229T060000Z")
        assert 'name="verdict:' not in html, "a verdict field here would reopen a route that answers 410"
        assert "<form" not in html, "and no form at all on a page that is a record"
        assert "no specific build" in html and "never counts toward proven on any comparison" in html
        assert "manual session" in html, "the page names where a verdict is recorded now"


class TestTheFormMeetsTheHandler:
    """The field names a page posts, and the function that files them, pinned meeting each other."""

    def test_saving_from_the_legacy_field_names_lands_in_the_store(self, tmp_path):
        """The rule that fixed the original bug, kept because the data it wrote is still read.

        The route that posted these names is gone, but every entry in the deployed store was written through it, and
        `entry_items` and the two pages still read those maps.  A pin here is a pin about readable history.
        """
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
            "an empty verdict is `not_run`, the old form's own neutral word - never \"cannot tell\", which is a "
            "finding nobody made")
        assert entry["notes"]["touchpad.click_behaviour"].startswith("left/middle")
        assert "passed" in report["notice"] and report["touched"] == ["touchpad.click_behaviour",
                                                                      "touchpad.two_finger_scroll"]
        html = manual_entry(store, "man-20261229T060000Z")
        assert "left/middle/right all registered" in html, "the note is on the page, not only in the store"

    def test_a_submission_with_no_item_rows_records_nothing_and_says_so(self, tmp_path):
        store = Store(tmp_path / "store")
        registered(store)
        report = store.record_manual("man-20261229T060000Z", {"operator": "jacob", "stray": "x"})
        assert report["touched"] == [] and "nothing was recorded" in report["notice"]
        assert store.manual("man-20261229T060000Z")["verdicts"] == {}, "silence is not a receipt"

    def test_the_sessions_verdict_form_feeds_the_handler_that_reads_it(self, tmp_path):
        """The crossing the original module was written for, on the surface that still has a form.

        Rendered field names are read out of the session page and submitted through `hub.manual.record` - no HTTP
        server, same names.  It fails if the page renames a field, if the handler stops honouring the prefix, or if
        the two drift into different conventions, which is exactly how the first bug survived every pin it had.
        """
        store = Store(tmp_path / "store")
        session(store)
        html = session_page(store, "sess-20261229T060000Z", checklists=REPO / "checklists")
        posted = sorted(set(re.findall(r'name="((?:verdict|note):[^"]+)"', html)))
        assert posted == ["note:touchpad.two_finger_scroll", "verdict:touchpad.two_finger_scroll"], \
            "the form's own field names, read off the page rather than retyped into the pin"
        assert 'action="/sessions/sess-20261229T060000Z/record"' in html, "and the route that takes them"

        report = manual.record(store, "sess-20261229T060000Z",
                               {"verdict:touchpad.two_finger_scroll": "passed",
                                "note:touchpad.two_finger_scroll": "smooth both directions",
                                "verdict:touchpad.click_behaviour": "passed"})
        assert report["ok"] and report["saved"] == ["`touchpad.two_finger_scroll` -> passed"]
        assert any("not opened for that line" in line for line in report["refused"]), \
            "a verdict for a line the session was not opened for is named and refused, not filed somewhere"
        stored = store.find_session("sess-20261229T060000Z")["records"]
        assert stored[0]["verdict"] == "passed" and stored[0]["note"] == "smooth both directions"
        again = session_page(store, "sess-20261229T060000Z", checklists=REPO / "checklists")
        assert "smooth both directions" in again, "the receipt comes back on the page it was submitted from"

    def test_a_verdict_word_a_person_cannot_record_is_refused_by_name(self, tmp_path):
        """The old default - an empty verdict filed as `cannot tell` - is refused, and the refusal is quoted back.

        The form only offers `passed` and `failed`; this pin drives the handler past the form, because a submitted
        word is what the handler has to judge and a folded word would be a finding nobody made.
        """
        store = Store(tmp_path / "store")
        session(store)
        report = manual.record(store, "sess-20261229T060000Z", {"verdict:touchpad.two_finger_scroll": "mostly fine"})
        assert not report["ok"] and report["saved"] == []
        assert any("not a verdict a person can record" in line for line in report["refused"]), report["notice"]
        assert store.find_session("sess-20261229T060000Z")["records"] == []

    def test_an_open_session_records_nothing_after_it_is_sealed(self, tmp_path):
        """A sealed session is the side's answer; a later submission must not quietly edit an answer in use."""
        store = Store(tmp_path / "store")
        record = session(store)
        record["state"] = words.SESSION_SEALED
        store.save_session(record)
        report = manual.record(store, "sess-20261229T060000Z", {"verdict:touchpad.two_finger_scroll": "passed"})
        assert not report["ok"] and "records nothing further" in report["notice"]

    def test_a_recorded_verdict_reaches_the_checklist_line_it_was_recorded_for(self, tmp_path):
        """Join, then page: the hand verdict has to reach the line that declares the key, and show on that page.

        Measured against the committed manifests, not a fixture: `checklists/cosmic-settings.json` settles item 28 by
        the manual key `touchpad.two_finger_scroll`, which is the key this entry records.  The suite page shows the
        line as a person's record, and the item page names the entry it came from.
        """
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

        suite = checklist_page(store, checklists=REPO / "checklists", suite="cosmic-settings")
        assert "by hand: passed" in suite, \
            "the line reads as a person's verdict, not as no verdict and not as a harness pass"
        item = checklist_item(store, "cosmic-settings", "28", checklists=REPO / "checklists")
        assert "man-20261229T060000Z" in item, "the line names the entry its verdict came from"
        assert "a person recorded this; the harness cannot observe it" in item


class TestEntryItemsNormalization:
    """`entry_items` is the one shape both pages read, and it never guesses a join."""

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

    def test_the_undeclared_name_is_on_the_page_rather_than_dropped_on_the_way_to_it(self, tmp_path):
        """The row is only honest if the page that uses `entry_items` still carries it."""
        store = Store(tmp_path / "store")
        registered(store)
        store.update_manual("man-20261229T060000Z", verdicts={"touchpad.scrolling": "passed"},
                            notes={"touchpad.scrolling": "typo of the join key"})
        html = manual_entry(store, "man-20261229T060000Z")
        assert "touchpad.scrolling" in html and "typo of the join key" in html, \
            "dropping it would hide the fact that someone recorded something the registry cannot place"
