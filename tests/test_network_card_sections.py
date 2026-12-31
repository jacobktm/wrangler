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

from harness.workflows.base import WorkflowResult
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


class TestOpeningTheCardNeverPressesTheSwitch:
    """Opening the card is a click on the parent page's row, and an open card has no such row.

    The card page draws a row labelled `Wi-Fi` of its own - the radio switch, read at y 332 in bundle
    `20261230T201421Z-2cc0cf` - so `open_subpage("Wi-Fi")` run against an **already open** card aims at the toggle
    and turns the radio off while opening the page.  On a Wi-Fi-only box that is the uplink.  What says the card is
    open is the state file, one read, so the click that has no safe target is not sent.
    """

    class _CardWalk:
        """A workflow whose only live behaviour is the state file, because the question is which clicks happen."""

        artifacts = None

        def __init__(self, page_id: str, click_reaches: bool = False):
            self.page_id = page_id
            self.click_reaches = click_reaches
            self.clicks: list[str] = []

        def dismiss_blocking_dialogs(self, *, item_id):
            return {"keys": []}

        def go_to_page(self, page, *, item_id=None):
            self.clicks.append(f"sidebar:{page}")
            return WorkflowResult(True, item_id or "", f"stubbed: {page}")

        def open_subpage(self, label, *, item_id, attempts: int = 2):
            self.clicks.append(f"content:{label}")
            if self.click_reaches:
                self.page_id = network_page.WIFI_PAGE_ID
            return WorkflowResult(self.click_reaches, item_id or "", f"stubbed row {label!r}",
                                  {"effect": {"changed_pixels": 9_000 if self.click_reaches else 0}})

        def _keyring_watch(self, item_id):
            return {"checked": False, "note": "stubbed: no dialog in this walk"}

    def test_a_card_that_is_already_open_gets_no_click(self, monkeypatch):
        walk = self._CardWalk(network_page.WIFI_PAGE_ID)
        monkeypatch.setattr(network_page, "active_page", lambda: walk.page_id)
        out = network_page.open_wifi_page(walk, item_id="network.item1")

        assert out.success, out.summary
        assert walk.clicks == ["sidebar:network"], (
            f"the card was open, so the only click allowed is the sidebar's: {walk.clicks}")
        assert "no click" in out.data["how"], out.data["how"]
        assert "switch" in out.data["card_data"]["note"], (
            "the record has to say which click was refused and why, or a later reader cannot tell "
            "a refused click from a missing one")

    def test_the_card_row_is_clicked_when_the_page_below_is_not_the_card(self, monkeypatch):
        walk = self._CardWalk("network-and-wireless", click_reaches=True)
        monkeypatch.setattr(network_page, "active_page", lambda: walk.page_id)
        out = network_page.open_wifi_page(walk, item_id="network.item1")

        assert walk.clicks == ["sidebar:network", "content:Wi-Fi"], walk.clicks
        assert out.success and out.data["how"] == "opened by this click", out.data["how"]

    def test_a_card_that_stays_shut_is_not_reported_as_open(self, monkeypatch):
        walk = self._CardWalk("network-and-wireless", click_reaches=False)
        monkeypatch.setattr(network_page, "active_page", lambda: walk.page_id)
        out = network_page.open_wifi_page(walk, item_id="network.item1")

        assert not out.success, "a click that did not reach the card cannot satisfy a card page"
        assert out.data["how"] == "not open", out.data["how"]


class TestTheCardHasToStopMovingBeforeAPointIsAimedAtIt:
    """A row's coordinates are only good while the card is not rescanning, and that is checkable.

    Measured on 10.17.90.120 on 2026-12-30, bundle `20261230T205852Z-39b4e8`, frames
    `items/network.forget_and_join_again/debug/009-…` and `010-…` about a second apart.  In the first, the row drawn at
    y 425 was one network and the wanted one sat at y 425 too; in the second, **the same slot held a different
    network** and the wanted row had moved 147 px.  The harness re-read and re-based its aim by 294 px, clicked, and
    joined a neighbour that takes the same passphrase.  Re-reading does not remove this race - the list moves again
    inside the second a re-read takes - so the card is asked whether it has stopped, and a card that has not gets no
    click.  The names below are this repository's synthetic fixtures; the **distances** are the box's.
    """

    #: Two reads of the same card, a second apart, in the shape of the measured pair: same slot, different network.
    READ_ONE = [row("7 TestNet Connect", 425), row("7a TestNetFront-2.4G Connect", 302),
                row("7a TestNetT20 Connect", 327)]
    READ_TWO = [row("7 TestNet Connect", 278), row("7a TestNetFront-2.4G Connect", 425),
                row("7a TestNetT20 Connect", 351)]

    def test_a_row_that_changed_place_changes_the_signature(self):
        assert network_page.list_signature(self.READ_ONE) != network_page.list_signature(self.READ_TWO)

    def test_the_measured_pair_is_not_a_settled_pair(self):
        shift, same = network_page.row_shift(self.READ_ONE, self.READ_TWO)
        assert shift >= 147, f"the wanted row moved 147 px between these reads; this says {shift}"
        assert shift > network_page.SETTLE_TOLERANCE_PX

    def test_ocr_jitter_on_an_unchanged_card_is_not_a_moved_row(self):
        """Two reads 1-2 px apart are the same card, or no aim would ever be allowed."""
        jitter = [row(text, y + 2) for text, y in ((r["text"], r["y"]) for r in self.READ_ONE)]
        shift, same = network_page.row_shift(self.READ_ONE, jitter)
        assert same and shift <= network_page.SETTLE_TOLERANCE_PX, (shift, same)

    def test_a_network_that_appeared_or_vanished_means_the_scan_changed(self):
        """The survivors can sit perfectly still while the scan is still arriving."""
        gone = self.READ_ONE[:2]
        shift, same = network_page.row_shift(self.READ_ONE, gone)
        assert same is False, (shift, same)

    def test_the_tolerance_sits_between_ocr_jitter_and_one_row_of_pitch(self):
        """Rows on this card are ~24 px apart, so anything near a pitch is a row that changed place."""
        assert network_page.SETTLE_TOLERANCE_PX <= 8, network_page.SETTLE_TOLERANCE_PX
        assert network_page.SETTLE_TOLERANCE_PX >= 2, "measured box jitter between reads is 1-2 px"

    def test_no_point_is_aimed_until_the_card_has_settled(self):
        """Ordering inside `reconnect_row`: settling first, then the coordinates, then the click."""
        import inspect

        body = inspect.getsource(network_page.reconnect_row)
        settle_at = body.index("wait_for_settled_list(workflow, item_id=item_id)")
        click_at = body.index("workflow._click_frame(")
        assert settle_at < click_at, "the click is aimed before the card is asked whether it has stopped moving"
        assert 'if not settled["settled"]:' in body, (
            "a card that never settles has to produce a refusal, not a click on the best guess available")
        refusal = body.split('if not settled["settled"]:', 1)[1].split("\n", 6)
        assert '"clicked": False' in "".join(refusal), refusal

    def test_the_read_that_proved_the_card_settled_is_the_one_the_click_uses(self):
        """Reading again after settling only makes the coordinates older before the click."""
        import inspect

        body = inspect.getsource(network_page.reconnect_row)
        assert 'settled.get("read") or read_rows(' in body, (
            "the settle check's second read is the freshest read there is; throwing it away re-stales the aim")

    def test_a_card_that_keeps_moving_reports_the_wait_and_sends_nothing(self, monkeypatch):
        reads = {"n": 0}

        def alternating(*_args, **_kwargs):
            reads["n"] += 1
            return {"rows": list(self.READ_ONE if reads["n"] % 2 else self.READ_TWO), "readable": True}

        monkeypatch.setattr(network_page, "read_rows", alternating)
        out = network_page.wait_for_settled_list(object(), item_id="x", wait_s=0.0, budget_s=0.05)
        assert out["settled"] is False, out
        assert out["reads"] >= 2, out
        assert out["max_shift_px"] >= 147, out
        assert out["note"].startswith("the card was still reordering"), out["note"]

    def test_a_card_that_agrees_twice_is_reported_settled_with_that_read(self, monkeypatch):
        """The settled read comes back, because it is the freshest coordinates there are."""
        reads = {"n": 0}

        def steady(*_args, **_kwargs):
            reads["n"] += 1
            return {"rows": list(self.READ_TWO), "readable": True}

        monkeypatch.setattr(network_page, "read_rows", steady)
        out = network_page.wait_for_settled_list(object(), item_id="x", wait_s=0.0, budget_s=1.0)
        assert out["settled"] is True, out
        assert out["max_shift_px"] == 0 and out["reads"] == 2, out
        assert out["read"]["rows"] == self.READ_TWO, "the caller must be able to aim with this read"
