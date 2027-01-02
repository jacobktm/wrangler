"""What a failed sidebar read is allowed to claim about the page.

Measured 2027-01-02, run `20270102T003052Z-27c654` on the 24.04 lab box (the campaign's candidate build).  Two
`Power & battery` items failed like this:

    sidebar label 'Power & battery' not readable
    data={'page': 'power', 'label': 'Power & battery', 'located': False,
          'words_in_sidebar': ['Pa', '—', 'VE', '.', '.', '.'],
          'note': 'the sidebar label was not readable; nothing was clicked'}

Six fragments, none longer than two characters, is not a sidebar whose label this project failed to match: it is a
region containing no words at all.  An icon-rail sidebar (the pane narrowed, so COSMIC Settings shows icons without
labels) and a crop that landed beside the labels both look exactly like that.  Either is a locator condition with its
own next step - widen the window, or find the sidebar's real geometry - and "the label was not readable" reads to a
person scanning the run record as a claim about the page.

So the reading is now classified before anything is concluded, and the failure names which of the three situations it
was.  The classifier decides nothing about whether the control exists.

What these pins cannot prove: which of the two situations the box was actually in.  The confidences below are a
fixture, because the run record stored only the words; telling icon-rail from mis-crop needs the same run re-read on a
desktop, which is the lab half of this.
"""
from __future__ import annotations

import types

from workflows.cosmic_settings import settings as settings_module


def words(*pairs):
    """Fake OCR entries: `(text, confidence)` pairs shaped like what `words_in_region` returns."""
    return [types.SimpleNamespace(word=text, conf=conf, box=[0, 0, 10, 10]) for text, conf in pairs]


#: The fragments from the run, with confidences supplied as a fixture (the record kept the words, not the numbers).
THE_MEASURED_FRAGMENTS = words(("Pa", 0.41), ("—", 0.28), ("VE", 0.33), (".", 0.22), (".", 0.19), (".", 0.24))


class TestWhatTheSidebarRegionHeld:
    def test_the_measured_fragments_are_no_legible_words_rather_than_a_missing_label(self):
        reading = settings_module.sidebar_reading(THE_MEASURED_FRAGMENTS)
        assert reading["kind"] == "no-legible-words", reading
        assert "not evidence that the label is absent" in reading["note"], reading["note"]
        assert reading["words"] == 6 and reading["longest_word"] == 2, reading

    def test_a_region_with_nothing_in_it_is_a_different_kind_and_a_different_next_step(self):
        reading = settings_module.sidebar_reading([])
        assert reading["kind"] == "empty", reading
        assert "nothing at all was readable" in reading["note"], reading["note"]

    def test_readable_text_that_is_not_the_label_points_at_the_matcher_not_the_geometry(self):
        """This is the case a fix must not swallow: the labels are there, the phrase match failed."""
        reading = settings_module.sidebar_reading(words(("Sound", 0.94), ("Network", 0.91), ("Power", 0.88)))
        assert reading["kind"] == "legible-but-unmatched", reading

    def test_one_confident_word_is_not_treated_as_an_icon_rail(self):
        """The floors are both required: a single real word means text is being read in that region."""
        reading = settings_module.sidebar_reading(words(("bluetooth", 0.83)))
        assert reading["kind"] == "legible-but-unmatched", reading

    def test_a_long_fragmentary_read_is_not_called_legible_by_length_alone(self):
        """Length alone would clear a confident-looking garble; the confidence floor is what keeps them apart."""
        reading = settings_module.sidebar_reading(words(("Pa—VE", 0.31)))
        assert reading["kind"] == "no-legible-words", reading

    def test_a_short_but_confident_token_is_still_not_a_label(self):
        """The two conditions are joined by "and", and this is the half that keeps a 2-char read from counting."""
        reading = settings_module.sidebar_reading(words(("Pa", 0.95), ("VE", 0.9)))
        assert reading["kind"] == "no-legible-words", reading
        assert "longest 2 char(s)" in reading["note"], reading["note"]

    def test_the_sample_is_short_and_the_numbers_are_what_a_page_would_print(self):
        reading = settings_module.sidebar_reading(words(*[(f"w{i}", 0.9) for i in range(30)]))
        assert len(reading["sample"]) == 12 and reading["words"] == 30, reading
        assert reading["best_confidence"] == 0.9, reading


class TestTheFailedNavigationSaysWhichSituationItIs:
    """The same facts, as the item's own summary and detection record."""

    def drive(self, monkeypatch, entries):
        workflow = settings_module.CosmicSettingsWorkflow(artifacts=None)
        workflow.window = [100, 100, 1600, 1000]
        workflow._shoot = lambda *_a, **_k: (object(), None)
        monkeypatch.setattr(settings_module, "words_in_region", lambda frame, region: list(entries))
        monkeypatch.setattr(settings_module, "find_phrase", lambda found, label, region=None: [])
        monkeypatch.setattr(settings_module, "active_page", lambda: None)
        return workflow.go_to_page("power", item_id="power.mode_applies_and_shows_in_applet")

    def test_the_summary_names_the_kind(self, monkeypatch):
        result = self.drive(monkeypatch, THE_MEASURED_FRAGMENTS)
        assert result.success is False
        assert "(no-legible-words)" in result.summary, result.summary

    def test_the_record_carries_the_crop_that_was_read(self, monkeypatch):
        """Without the box, a reader cannot tell a wrong crop from a correct one that found nothing."""
        result = self.drive(monkeypatch, THE_MEASURED_FRAGMENTS)
        report = result.data
        assert report["sidebar_region"] == [100, 100, 384, 1000], report["sidebar_region"]
        assert report["sidebar_reading"]["kind"] == "no-legible-words", report["sidebar_reading"]
        assert report["note"].endswith(report["sidebar_reading"]["note"]), report["note"]

    def test_an_empty_region_is_reported_as_the_crop_being_the_thing_to_check(self, monkeypatch):
        result = self.drive(monkeypatch, [])
        assert "(empty)" in result.summary, result.summary
        assert "window geometry" in result.data["note"], result.data["note"]
