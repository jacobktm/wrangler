"""Pins for reading the Wi-Fi card's **two** lists, offline.

The card draws one list per kind of network, and the two are not interchangeable: a row under `Known networks` is a
profile this box already has, and a row under `Visible networks` is a network it is seeing now.  The measurement that
made this a rule is bundle `20261230T201421Z-2cc0cf` on the lab's 24.04 box: the card read a `Wi-Fi Add network A`
title row at y 267, the radio switch's own row at y 332, the heading `Known networks` at y 398 and one connected
network at y 441 - and **no `Visible networks` heading at all**, which the same box's witness explained: every name in
its scan already had a saved profile here.

An earlier version of the probe counted "any network row" and reported "list filled in 1.1s" about a card whose only
row was that saved profile, which had never left.  These pins are the difference: **absent**, `blank` and `filled` are
three different readings of the card, and the tests that wait for a scan must be waiting for the right list.

The network names below are this repository's synthetic fixtures, not the lab's air.
"""
from __future__ import annotations

from workflows.cosmic_settings import network_page


def row(text: str, y: int) -> dict:
    """A card row in the shape `_group` produces, from the measured page."""
    return {"text": text, "y": y, "box": [2699, y, 320, 14], "words": []}


#: The idle card, as read: title row (OCR merges the `Add network` button into it), the switch row, the known
#: heading and one connected profile.
IDLE = [row("~", 236), row("Wi-Fi Add network A", 267), row("Wi-Fi", 332), row("Known networks", 398),
        row("7 TestNetKnown Connected e e", 441)]

#: The same card after that profile was forgotten: the name is still on the air, the box no longer has a profile for
#: it, and the card draws the other list.
FORGOTTEN = [row("~", 236), row("Wi-Fi Add network A", 267), row("Wi-Fi", 332),
             row("Visible networks", 398), row("TestNetKnown Connect", 441)]

#: The mid-scan card: the heading is drawn and its rows are not, which the people driving these boxes describe as the
#: list coming back a few seconds later.
MID_SCAN = [row("Wi-Fi Add network A", 267), row("Wi-Fi", 332), row("Visible networks", 398)]


class TestHeadingKinds:
    """Which rows are the card's headings, including the OCR merge that would fool a word match."""

    def test_the_known_heading_is_recognised(self):
        assert network_page.heading_kind(row("Known networks", 398)) == "known"

    def test_the_visible_heading_is_recognised(self):
        assert network_page.heading_kind(row("Visible networks", 398)) == "visible"

    def test_the_title_row_that_ocr_merged_with_a_button_is_not_a_heading(self):
        """`Wi-Fi Add network A` contains `network`, and calling it a heading files everything above under it.

        Measured on the real page: that row sits at y 267, 131 px above the real heading at y 398, with the switch row
        between them.  A heading rule keyed to the word `networks` matched it and put the card's title in charge of the
        switch row.
        """
        assert network_page.heading_kind(row("Wi-Fi Add network A", 267)) == ""

    def test_a_network_row_that_happens_to_spell_networks_is_not_a_heading(self):
        """An OCR'd row can carry the word; only the phrase is a heading."""
        assert network_page.heading_kind(row("TestNetKnown Connected networks e", 441)) == ""
        assert network_page.heading_kind(row("TestNetKnown Connected e e", 441)) == ""


class TestRowsBelongToTheHeadingAboveThem:
    """The grouping is geometric, because that is how the card is drawn."""

    def test_the_idle_card_has_one_known_row_and_no_visible_section(self):
        read = network_page.sections(IDLE)
        assert [heading["kind"] for heading in read["headings"]] == ["known"], read["headings"]
        assert len(read["lists"].get("known", [])) == 1, read
        assert "visible" not in read["lists"], "absent is not the same as empty"
        assert read["missing"] == ["visible"], read["missing"]

    def test_the_switch_row_is_not_in_any_list(self):
        """`Wi-Fi` at y 332 is above every heading, so it is unsectioned - and it is not a network.

        This is the row the radio switch lives on.  A count of "rows on the card" that includes it counts a control as
        a network, which is how a card with one network starts reporting two.
        """
        read = network_page.sections(IDLE)
        texts = [entry["text"] for entry in read["unsectioned"]]
        assert "Wi-Fi" in texts, read["unsectioned"]
        for entries in read["lists"].values():
            assert all(entry["text"] != "Wi-Fi" for entry in entries), entries

    def test_a_row_between_two_headings_belongs_to_the_one_above_it(self):
        both = [row("Known networks", 398), row("TestNetKnown Connected e e", 441),
                row("Visible networks", 500), row("TestNetFront-2.4G Connect", 545)]
        read = network_page.sections(both)
        assert [entry["text"] for entry in read["lists"]["known"]] == ["TestNetKnown Connected e e"], read
        assert [entry["text"] for entry in read["lists"]["visible"]] == ["TestNetFront-2.4G Connect"], read

    def test_the_note_reports_both_counts(self):
        both = [row("Known networks", 398), row("TestNetKnown Connected e e", 441),
                row("Visible networks", 500)]
        assert network_page.sections(both)["note"] == "known: 1 row(s); visible: 0 row(s)"


class TestAbsentBlankAndFilledAreThreeAnswers:
    """`list_state` exists so a caller cannot say "no networks" about a page that never drew the list."""

    def test_a_heading_that_is_not_drawn_reads_absent_and_says_what_was_read(self):
        state, note = network_page.list_state(IDLE, "visible")
        assert state == "absent", note
        assert "Known networks" in note, f"the note names what the page did draw: {note}"

    def test_a_heading_with_nothing_under_it_reads_blank(self):
        """The mid-scan card, which is the state the drivers report and the bundles show."""
        state, note = network_page.list_state(MID_SCAN, "visible")
        assert state == "blank", note
        assert "no network rows under it" in note, note

    def test_a_heading_with_a_row_under_it_reads_filled(self):
        state, note = network_page.list_state(FORGOTTEN, "visible")
        assert state == "filled", note
        assert "1 network row" in note, note

    def test_a_saved_profile_does_not_count_as_a_visible_network(self):
        """The exact mistake this file was written for.

        Waiting for "a network row" is satisfied in 1.1 s by the profile that was there before the radio was touched,
        and the measurement then claims the scan list filled instantly.  The idle card has a connected row and its
        visible list is still not drawn.
        """
        state, note = network_page.list_state(IDLE, "visible")
        assert state == "absent", f"a known profile is not a scanned network: {note}"

    def test_a_row_outside_the_section_does_not_make_it_filled(self):
        """A network row above the heading is not part of that list, even when it carries a control word."""
        rows = [row("TestNetKnown Connected e e", 300), row("Visible networks", 398)]
        state, note = network_page.list_state(rows, "visible")
        assert state == "blank", note
