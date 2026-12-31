"""Pins for the Wi-Fi card's row menu: where a click may go, and when it must not.

Everything numeric here is measured on 10.17.91.235 (26.04, COSMIC) on 2026-12-29, in this order:

* the connected row's name arrives from tesseract in lower case - `testnet` - at `[3307, 400]`, and is marked
  `Connected` at `[3757, 400, 69, 11]`;
* a click at `[3852, 405]` - 26 px right of that word, at its height - opened the row's menu;
* the menu read `Disconnect` `[3736,438,71,11]`, `Settings` `[3735,468,51,14]`, `Share network` `[3735,496]`,
  `Forget this network` `[3736,526,40,14]`;
* clicking `Settings` at its box centre changed 379,179 px and opened the connection's edit page, which is the control
  experiment proving a menu-item click on this card works;
* a click on a network's **name** changed 124 px, i.e. nothing: on this card only the controls answer.

So the rules under test are: identify a row by its name, aim at its control column, refuse on any ambiguity, and never
click a name.
"""
from __future__ import annotations

from types import SimpleNamespace

from workflows.cosmic_settings import network_page

#: the card as it was measured: the connected `TestNet` row, and six visible networks below it.  The row's name is in
#: lower case because that is how tesseract returned it, which is one of the things the matching rules have to survive.
#: The near-name neighbour (`TestNet Other`) is spelled here the way this card returned it - as one word,
#: `TestNetOther`, one box 81 px wide.  That is what makes it a separate row rather than a second reading of the wanted
#: name: with a space in it, `TestNet` would be a whole token of that row and the token rule would hand back two rows
#: for a search of `TestNet`, and a `Connect` aimed at the lab's network would be a coin toss.
CARD = [
    ("&", [3284, 396, 12, 14]),
    ("testnet", [3307, 400, 62, 14]),
    ("Connected", [3757, 400, 69, 11]),
    ("<Hidden", [3307, 522, 54, 11]),
    ("Network>", [3367, 522, 62, 11]),
    ("Connect", [3797, 522, 52, 10]),
    ("TestNetFront", [3307, 572, 117, 13]),
    ("Connect", [3797, 572, 52, 10]),
    ("TestNetOther", [3307, 812, 81, 13]),
    ("Connect", [3797, 812, 52, 10]),
]
#: `CARD` with the connected row's name split by OCR: `testnet` `Front` `Connected`.  This is what a neighbour's row
#: looks like when tesseract puts a space inside its name, and it is the shape the token-boundary rule cannot see -
#: the wanted name is a whole word there - so only the box's scan can say the next word belongs to it.
#: Measured consequence: a `Connect` aimed at `TestNet` joined `TestNetFront` on 2026-12-30.
SPLIT_NAME_CARD = ([pair for pair in CARD if pair[1][1] != 400]
                   + [("&", [3284, 396, 12, 14]), ("testnet", [3307, 400, 62, 14]),
                      ("Front", [3400, 400, 70, 13]), ("Connected", [3757, 400, 69, 11])])
MENU = [
    ("testnet", [3307, 400, 62, 14]),
    ("Connected", [3757, 400, 69, 11]),
    ("Disconnect", [3736, 438, 71, 11]),
    ("Settings", [3735, 468, 51, 14]),
    ("Share", [3735, 496, 37, 11]),
    ("network", [3777, 496, 52, 11]),
    ("Forget", [3736, 526, 40, 14]),
    ("this", [3780, 526, 23, 11]),
    ("network", [3808, 526, 52, 11]),
]
WINDOW = [2889, 130, 1093, 792]
#: the card once the menu is gone: the same rows, no control items
MENU_CARD = CARD


def entries(pairs: list[tuple[str, list[int]]]) -> list[SimpleNamespace]:
    return [SimpleNamespace(word=word, box=box) for word, box in pairs]


class Card:
    """A workflow whose screen is a scripted list of frames, so the pins judge decisions, not pixels."""

    def __init__(self, frames: list[list[tuple[str, list[int]]]]):
        self.frames = frames
        self.calls = 0
        self.clicks: list[tuple[int, int, str]] = []
        self.window = WINDOW
        self.artifacts = None

    def _shoot(self, item_id, phase, step, *, item_id_alt=None, evidence=False):
        frame = self.frames[min(self.calls, len(self.frames) - 1)]
        self.calls += 1
        return object(), None

    def _click_frame(self, x, y, *, note="", item_id=None, **kwargs):
        self.clicks.append((int(x), int(y), note))
        return {"commands": [f"mouseto {x} {y}", "click left"], "at": [int(x), int(y)], "output": "eDP-1",
                "reachable": True}


def on_screen(monkeypatch, frames: list[list[tuple[str, list[int]]]], *,
              neighbours: list[str] | list[list[str]] | None = None) -> Card:
    """Put the scripted words where `read_rows` will pick them up, and script what the box's scan says.

    `neighbours` is scripted rather than asked because a pin must not read a radio: `scan_neighbours()` runs `nmcli`,
    so a pin that let it through would judge this workstation's Wi-Fi and report it as a fact about the product.
    Given a **list of lists**, each page read gets the next one, which is how a pin can show that the second read
    really did ask again.  Given nothing, the scan answers empty - "the box would not say" - and the neighbour rule
    says nothing, which is the honest default: a pin about coordinates is not a pin about names.
    """
    card = Card(frames)

    def fake_words(frame, region):
        index = min(card.calls - 1, len(frames) - 1)
        return entries(frames[max(0, index)])

    scans = neighbours if isinstance(neighbours, list) and neighbours and isinstance(neighbours[0], list) else None
    asks = {"n": 0}
    constant = list(neighbours or [])

    def fake_scan(**kwargs):
        asks["n"] += 1
        if scans is None:
            return list(constant)
        return list(scans[min(asks["n"] - 1, len(scans) - 1)])

    monkeypatch.setattr(network_page, "words_in_region", fake_words)
    monkeypatch.setattr(network_page, "scan_neighbours", fake_scan)
    monkeypatch.setattr(network_page.time, "sleep", lambda seconds: None)
    card.scan_asks = asks
    return card


class TestWhereTheKebabIs:
    def test_the_connected_row_owns_the_measured_column(self):
        rows = network_page._group(entries(CARD))
        x, how = network_page.kebab_column(rows, WINDOW)
        assert x == 3757 + 69 + 26 == 3852, ("the click that opened this menu was measured at x=3852; a pin on the "
                                             "number is a pin on the measurement, not on the arithmetic")
        assert "Connected" in how, how

    def test_a_row_with_no_status_word_is_placed_from_the_window_edge(self):
        down = [pair for pair in CARD if pair[0] != "Connected"]
        rows = network_page._group(entries(down))
        x, how = network_page.kebab_column(rows, WINDOW)
        assert x == WINDOW[0] + WINDOW[2] - network_page.KEBAB_FROM_CONTENT_RIGHT_PX, x
        assert "right edge" in how, how

    def test_no_status_word_and_no_window_refuses_rather_than_guessing(self):
        down = [pair for pair in CARD if pair[0] != "Connected"]
        rows = network_page._group(entries(down))
        x, how = network_page.kebab_column(rows, None)
        assert x is None, x
        assert "cannot be placed" in how, how


class TestOpeningTheMenu:
    def test_the_kebab_is_aimed_at_the_measured_point_on_the_named_row(self, monkeypatch):
        card = on_screen(monkeypatch, [CARD, MENU])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert result.success, result.summary
        assert card.clicks[0][:2] == (3852, 405), card.clicks
        assert "testnet" in result.data["row"].lower() and "Front" not in result.data["row"], result.data["row"]

    def test_an_ambiguous_name_clicks_nothing(self, monkeypatch):
        """`TestNet` is also a prefix of the visible `TestNetFront`: a row match must be at word boundaries."""
        card = on_screen(monkeypatch, [CARD])
        result = network_page.open_row_menu(card, "TestNetFront Extra", item_id="network.one")
        assert not result.success and card.clicks == [], (result.summary, card.clicks)

    def test_a_row_whose_name_is_split_by_ocr_into_a_neighbour_opens_nothing(self, monkeypatch):
        """A row that completes another scanned name is that network's row, and its kebab is not clicked.

        The token-boundary rule cannot catch this one: the wanted name is a whole token, so the row matches perfectly.
        What catches it is this box's own scan naming `TestNetFront`, which the row's leftovers complete.
        """
        card = on_screen(monkeypatch, [SPLIT_NAME_CARD], neighbours=["TestNet", "TestNetFront"])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert not result.success and card.clicks == [], (result.summary, card.clicks)
        attempts = result.data["attempts"]
        assert any(entry.get("spilled") for entry in attempts), (
            f"the refusal does not say which rows it declined and why: {attempts}")
        assert any("TestNetFront" in (entry.get("note") or "") for entry in attempts), attempts

    def test_without_a_scan_the_same_row_would_have_been_clicked(self, monkeypatch):
        """What the check costs, stated as a difference: the same words, no scan, and the kebab gets clicked.

        This is not an endorsement of the empty scan - it is the record that the neighbour rule is what stands between
        this card and a click on the wrong network, so a box whose scan cannot be read is a box where the item is
        riskier, not a box where it is safe.
        """
        card = on_screen(monkeypatch, [SPLIT_NAME_CARD, MENU])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert result.success and card.clicks, (result.summary, card.clicks)

    def test_a_menu_that_is_already_readable_is_not_clicked_twice(self, monkeypatch):
        card = on_screen(monkeypatch, [CARD, MENU, MENU])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert result.success and len(card.clicks) == 1, (result.summary, card.clicks)
        assert {"disconnect", "settings", "share", "forget"} == set(result.data["items"]), result.data["items"]

    def test_a_menu_never_read_clicks_twice_at_most_and_then_refuses(self, monkeypatch):
        card = on_screen(monkeypatch, [CARD, CARD, CARD, CARD, CARD, CARD])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert not result.success
        assert len(card.clicks) <= network_page.MENU_CLICKS, card.clicks
        assert "could not be read" in result.summary, result.summary


class TestDismissingTheMenu:
    """Escape and moving the pointer do not close this menu; a click on an empty part of the card does."""

    def test_no_menu_means_no_click(self, monkeypatch):
        card = on_screen(monkeypatch, [CARD])
        result = network_page.dismiss_row_menu(card, item_id="network.one")
        assert result.success and card.clicks == [], (result.summary, card.clicks)
        assert "nothing to dismiss" in result.summary, result.summary

    def test_the_dismissal_click_lands_clear_of_every_word_and_clears_the_menu(self, monkeypatch):
        card = on_screen(monkeypatch, [MENU, MENU_CARD])
        result = network_page.dismiss_row_menu(card, item_id="network.one")
        assert result.success, result.summary
        point = result.data["point"]
        assert result.data["markers_before"] == ["disconnect", "forget", "share"], result.data
        assert result.data["markers_after"] == [], result.data
        words = [box for _word, box in MENU]
        clearance = min(abs(box[0] + box[2] // 2 - point[0]) + abs(box[1] + box[3] // 2 - point[1]) for box in words)
        assert clearance >= network_page.EMPTY_RADIUS_PX, (point, clearance, "a dismissal click must not be on a word")
        assert list(card.clicks[-1][:2]) == point, card.clicks

    def test_a_card_with_no_empty_spot_refuses_rather_than_clicking_somewhere_plausible(self, monkeypatch):
        packed = [("w", [x, y, 16, 10]) for y in range(150, 900, 20) for x in range(2900, 3970, 20)]
        #: the packed card *is* the frame with the menu on it: markers and no empty spot, in one read
        card = on_screen(monkeypatch, [packed + [("Disconnect", [2900, 150, 16, 10]),
                                                ("Forget", [2920, 170, 16, 10]),
                                                ("Share", [2940, 190, 16, 10])]])
        result = network_page.dismiss_row_menu(card, item_id="network.one")
        assert not result.success and card.clicks == [], (result.summary, card.clicks)
        assert "clear of every word" in result.data["note"], result.data

    def test_a_menu_that_stays_open_is_reported_as_still_open(self, monkeypatch):
        card = on_screen(monkeypatch, [MENU, MENU])
        result = network_page.dismiss_row_menu(card, item_id="network.one")
        assert not result.success and len(card.clicks) == 1, (result.summary, card.clicks)
        assert result.data["markers_after"] == ["disconnect", "forget", "share"], result.data


class TestPressingAnItem:
    def test_an_item_is_clicked_at_its_own_word_box(self, monkeypatch):
        card = on_screen(monkeypatch, [MENU])
        result = network_page.press_row_item(card, "Disconnect", item_id="network.one")
        assert result.success, result.summary
        assert card.clicks[-1][:2] == (3771, 443), card.clicks
        assert result.data["box"] == [3736, 438, 71, 11], result.data

    def test_a_two_word_item_matches_on_its_first_word(self, monkeypatch):
        card = on_screen(monkeypatch, [MENU])
        result = network_page.press_row_item(card, "Forget this network", item_id="network.one")
        assert result.success and card.clicks[-1][:2] == (3756, 533), (result.summary, card.clicks)

    def test_a_doubled_item_word_refuses(self, monkeypatch):
        doubled = MENU + [("Settings", [3300, 640, 51, 14])]
        card = on_screen(monkeypatch, [doubled])
        result = network_page.press_row_item(card, "Settings", item_id="network.one")
        assert not result.success and card.clicks == [], (result.summary, card.clicks)
        assert "2 words" in result.summary, result.summary

    def test_an_absent_item_refuses_without_pressing_anything(self, monkeypatch):
        card = on_screen(monkeypatch, [CARD, CARD, CARD, CARD])
        result = network_page.press_row_item(card, "Disconnect", item_id="network.one")
        assert not result.success and card.clicks == [], (result.summary, card.clicks)

    def test_only_the_measured_items_are_pressable(self, monkeypatch):
        card = on_screen(monkeypatch, [MENU])
        result = network_page.press_row_item(card, "Power", item_id="network.one")
        assert not result.success and card.clicks == []
        assert {"disconnect", "settings", "share", "forget"} == {entry.split()[0].lower()
                                                                 for entry in network_page.ROW_MENU_ITEMS}

    def test_the_row_name_is_never_the_click_target(self, monkeypatch):
        """The user's rule, and the 124 px measurement behind it: a name identifies, a control acts.

        Every control on this card is in its right-hand column - `Connected` ends at x=3826, the kebab is at 3852, the
        `Connect` links run 3797-3849 and the menu items start at 3735 - while names start at x=3307.  So a click is
        only ever aimed at x >= 3700, and a click anywhere in the name column is a failure of this code, whatever it
        happens to hit.
        """
        card = on_screen(monkeypatch, [CARD, MENU])
        network_page.open_row_menu(card, "TestNet", item_id="network.one")
        name_box = [box for word, box in CARD if word == "testnet"][0]
        assert card.clicks, "the menu open is what is being examined here"
        for x, y, note in card.clicks:
            assert x >= 3700, (x, y, note, "aimed outside the card's control column")
            assert not (name_box[0] - 4 <= x <= name_box[0] + name_box[2] + 4), (x, y, "a click in the name's box")


#: the same card with the network already disconnected: its row now carries `Connect` where `Connected` was
JOIN_CARD = [("&", [3284, 396, 12, 14]), ("testnet", [3307, 400, 62, 14]),
             ("Connect", [3797, 400, 52, 10])] + CARD[3:]


class TestRejoiningANetworkFromItsRow:
    """The second half of item 1: the click that joins again, and the refusals around it.

    Every visible row on the lab's card carries its own `Connect` link at x=3797, measured on 2026-12-29, so
    "click the Connect near the name" is not a rule that survives contact with this card: the link must be shown to
    share the named row's band, and one link exactly.
    """

    def _typing(self, monkeypatch) -> list[str]:
        typed: list[str] = []
        monkeypatch.setattr(network_page, "type_text", lambda text, **kwargs: typed.append(text))
        monkeypatch.setattr(network_page, "key", lambda name, **kwargs: None)
        # the scripted card has no real pixels, so the pixel witness the typing keeps is stubbed: these pins
        # judge which control was aimed at and what was typed, not what the screen looked like afterwards
        monkeypatch.setattr(network_page, "effect_summary", lambda before, after, origin: {"changed_pixels": 4096})
        return typed

    def test_the_link_on_the_named_rows_own_row_is_the_one_clicked(self, monkeypatch):
        typed = self._typing(monkeypatch)
        card = on_screen(monkeypatch, [JOIN_CARD])
        report = network_page.reconnect_row(card, "TestNet", "not-a-real-key", item_id="network.one")
        assert report["clicked"], report
        assert report["aim"] == [3823, 405], report
        assert typed == ["not-a-real-key"], typed

    def test_a_network_whose_name_holds_another_gets_its_own_row(self, monkeypatch):
        """`TestNet Other` is a different network on this card; the token-boundary match decides which row.

        Asked by its scanned name, it is found on the row that spells that name as one word: flattening makes
        `TestNetOther` and `TestNet Other` the same network, while the token rule keeps that row out of a search for
        `TestNet`.  The aim is the same measured control column, one row down.
        """
        typed = self._typing(monkeypatch)
        card = on_screen(monkeypatch, [JOIN_CARD])
        report = network_page.reconnect_row(card, "TestNet Other", "not-a-real-key", item_id="network.one")
        assert report["clicked"] and report["aim"] == [3823, 817], report

    def test_a_link_that_is_not_in_that_rows_band_is_not_clicked(self, monkeypatch):
        self._typing(monkeypatch)
        orphan = [row for row in JOIN_CARD if not (row[0] == "Connect" and row[1][1] == 400)]
        card = on_screen(monkeypatch, [orphan])
        report = network_page.reconnect_row(card, "TestNet", "not-a-real-key", item_id="network.one")
        assert not report["clicked"] and "0 `Connect` links" in report["note"], report
        assert card.clicks == [], card.clicks

    def test_two_links_in_one_row_refuse_because_choosing_would_be_a_guess(self, monkeypatch):
        self._typing(monkeypatch)
        doubled = JOIN_CARD + [("Connect", [3737, 400, 52, 10])]
        card = on_screen(monkeypatch, [doubled])
        report = network_page.reconnect_row(card, "TestNet", "not-a-real-key", item_id="network.one")
        assert not report["clicked"] and len(report["candidates"]) == 2, report
        assert card.clicks == [], card.clicks

    def test_no_key_held_means_the_join_is_not_attempted(self, monkeypatch):
        typed = self._typing(monkeypatch)
        card = on_screen(monkeypatch, [JOIN_CARD])
        report = network_page.reconnect_row(card, "TestNet", "", item_id="network.one")
        assert typed == [], "a network with no stored key must not be joined: forgetting it deletes the secret"
        assert "no key is held" in report["note"], report

    def test_a_link_that_belongs_to_the_row_below_is_not_taken_for_this_rows(self, monkeypatch):
        """The band rule's own case: OCR grouped the next row's link into this row's words.

        Rows on this card sit 49-50 px apart (`Connected` at y=400, the next row's `Connect` at y=572 in the
        measured card), and a group is formed from words that land near each other, so a link can end up filed with
        the row above it.  Without a band rule that link becomes the single candidate and gets clicked - which is
        joining a network nobody named.  This card is built so the only difference between obeying the rule and
        ignoring it is whether a click happens at all.
        """
        self._typing(monkeypatch)
        merged = [("&", [3284, 396, 12, 14]), ("testnet", [3307, 400, 62, 14]),
                  ("Connect", [3797, 444, 52, 10])]
        card = on_screen(monkeypatch, [merged])
        report = network_page.reconnect_row(card, "TestNet", "not-a-real-key", item_id="network.one")
        assert not report["clicked"], report
        assert card.clicks == [], ("a link 44 px below the row's centre line belongs to the row below: clicking it "
                                   "would join a different network", card.clicks)

    def test_the_name_column_never_gets_the_click(self, monkeypatch):
        """The name identifies the row; only its control is ever clicked (measured: a name click changed 124 px)."""
        self._typing(monkeypatch)
        card = on_screen(monkeypatch, [JOIN_CARD])
        report = network_page.reconnect_row(card, "TestNet", "not-a-real-key", item_id="network.one")
        aimed = [tuple(point[:2]) for point in card.clicks]
        assert aimed == [(3823, 405)], card.clicks
        assert (3338, 407) not in aimed, "that is the centre of the name: identifying the row is not clicking it"
        assert report["aim"][0] > 3797, ("the aim must be in the control column, not the name column", report)


#: The same card read at a later moment, exactly as `network_page._group` returned it from
#: `items/network.forget_and_join_again.hunt/debug/001-failed-call_skipped-scratch.png` in run
#: `20261230T005922Z-c9e4da` on 10.17.91.235.  The connected row's name came out as `sTestNet`: the signal bars in
#: front of it fused into the word.  Every other row is a different network that is really there, and each of those
#: names is one OCR word on this card - including the near-name neighbour, read here as `TestNetOther`.
MEASURED_PAGE = [
    "Wi-Fi Add network a",
    "Wi-Fi | ©",
    "Known networks",
    "& sTestNet Connected e e",
    "Visible networks",
    "v <Hidden Network> Connect",
    "7a TestNetFront Connect",
    "7 TestNetFront-2.4G Connect",
    "7a NeighbourT20 Connect",
    "7a Printer_IoT_AP Connect",
    "7a TestNetOther Connect",
    "7a TestNetFront-MLO Connect",
]


class TestReadingTheRowName:
    """How a row's name is matched, including what OCR does to it.

    The token-boundary rule (`harness.cosmic.network.row_match_kind`) is what keeps `TestNet` from reading as
    `TestNetFront`, and it was too tight: measured on the frame above, the connected network's own row named
    itself `sTestNet`, the matcher found nothing, and the connect half of checklist item 1 skipped with "0 rows
    read as 'TestNet'".  These pins are the line between tolerating a fused icon and inventing a network.
    """

    def test_the_measured_page_yields_exactly_one_row_for_the_lab_network(self):
        from harness.cosmic import network

        hits = [(row, network.row_match_kind(row, "TestNet")) for row in MEASURED_PAGE
                if network.row_match_kind(row, "TestNet")]
        assert [row for row, _ in hits] == ["& sTestNet Connected e e"], hits
        assert hits[0][1] == "fused", hits

    def test_the_other_rows_on_that_card_never_read_as_the_named_network(self):
        """The page really does carry these, and a click on any of them is a different network.

        A looser rule - "the token starts with the name", or "drop any number of characters" - passes the pin above
        and fails this one, which is the point: this is the failure that would disconnect the wrong network.
        """
        from harness.cosmic import network

        for row in MEASURED_PAGE:
            if row == "& sTestNet Connected e e":
                continue
            assert network.row_match_kind(row, "TestNet") == "", row
        for near in ("ssTestNet Connected", "TestNetFront Connect", "TestNetOther Connect",
                     "TestNetx y Connected", "TestNets Connected"):
            assert network.row_match_kind(near, "TestNet") == "", near

    def test_a_extra_character_after_the_name_is_not_tolerated(self):
        """The fusion is tolerated only in front, because that is where the measured icon was.

        A name with one character welded on the end is not hypothetical on this card: `TestNetFront`,
        `TestNetOther` and `TestNetFront-2.4G` are all networks in the same scan, and any of them read short would
        land one character from the wanted name.  Tolerating a suffix would trade a measured artifact for a wrong
        click, so the tolerance is measured in one direction only.
        """
        from harness.cosmic import network

        assert network.row_match_kind("& TestNets Connected", "TestNet") == ""

    def test_a_row_that_could_be_two_networks_is_a_refusal_not_a_choice(self):
        """`TestNet Front Connect` reads as `TestNet` (a token equals the name) and as `TestNetFront` (a token run does).

        Both readings are honest, so the answer is to refuse: `open_row_menu` and `aim_row` stop when more than one
        row matches, which is why loosening the token rule never becomes "guess the nearest one".
        """
        from harness.cosmic import network

        row = "7a TestNet Front Connect"
        assert network.row_match_kind(row, "TestNet") == "word", row
        assert network.row_match_kind(row, "TestNetFront") == "tokens", row
        rows = [{"text": "& TestNet Connected", "box": [0, 0, 1, 1]}, {"text": row, "box": [0, 60, 1, 1]}]
        assert len(network_page._matching(rows, "TestNet")) == 2

    def test_the_rule_that_matched_is_written_into_the_row(self):
        """A bundle has to say whether the name was read cleanly or repaired, because that is what a wrong click means."""
        rows = [{"text": text, "box": [0, 0, 1, 1]} for text in MEASURED_PAGE]
        hits = network_page._matching(rows, "TestNet")
        assert len(hits) == 1, [row["text"] for row in hits]
        assert hits[0]["match"] == "fused", hits[0]
        assert network_page._matching([{"text": "& TestNet Connected", "box": [0, 0, 1, 1]}],
                                      "TestNet")[0]["match"] == "word"

    def test_a_page_that_really_does_offer_the_name_twice_is_still_refused(self):
        """What the loosened rule costs, on purpose: two genuine rows are two matches, and the caller refuses."""
        rows = [{"text": "& TestNet Connected", "box": [0, 0, 1, 1]},
                {"text": "& sTestNet Connected", "box": [0, 60, 1, 1]}]
        assert len(network_page._matching(rows, "TestNet")) == 2


#: The dialog `Forget this network` raises, measured on 10.17.91.235 on 2026-12-29 and archived as
#: `/tmp/confirm-dialog.png` (4267x1440).  Page-sized OCR reads the title's `network?` at [3439,454,111,18] and the
#: negative as `cance` at [3539,574,42,11], and does not read the positive at all.  The button row cropped and read
#: at scale 4 or 6, both polarities, returns these three - two of them the dialog's, one of them belonging to the
#: network list drawn behind it.
CONFIRM_DIALOG_BUTTONS = [
    {"word": "Cancel", "box": [3536, 570, 42, 11]},
    {"word": "Forget", "box": [3620, 569, 40, 14]},
    {"word": "Connect", "box": [3796, 568, 51, 9]},
]

NEGATIVE = CONFIRM_DIALOG_BUTTONS[0]


class TestTheForgetConfirmation:
    """`Forget this network` is only half an action: a dialog follows, and its buttons are a second control.

    Measured 2026-12-29 while driving the box by hand.  Pressing the menu item leaves the profile, the link and
    NetworkManager's journal unchanged - the first attempt at checklist item 1 stopped exactly there and reported a
    working control as a broken one.  The dialog reads `Forget this Wi-Fi network?` / `You'll need to enter a password
    again to use this Wi-Fi network in the future.` and answers with `Cancel` or `Forget`; pressing Enter does nothing
    (measured: no audit line, profile still present).
    """

    def test_the_measured_positive_is_the_button_chosen(self):
        from workflows.cosmic_settings.network_page import choose_dialog_button

        button, why = choose_dialog_button(CONFIRM_DIALOG_BUTTONS, NEGATIVE, "forget")
        assert button == {"word": "Forget", "box": [3620, 569, 40, 14]}, (button, why)
        assert why == "", why

    def test_a_control_on_the_page_behind_the_dialog_is_never_its_button(self):
        """`Connect` [3796,568] is on the same row height and inside the same crop, and is not part of the dialog.

        It is 260 px from the negative while the dialog's own positive is 84 px away, which is the difference this
        pins.  Without it, answering a hypothetical `connect` confirmation would click a network row's control.
        """
        from workflows.cosmic_settings.network_page import choose_dialog_button

        button, why = choose_dialog_button(CONFIRM_DIALOG_BUTTONS, NEGATIVE, "connect")
        assert button is None, button
        assert "no 'connect' button" in why, why

    def test_a_matching_word_somewhere_else_on_the_screen_is_not_the_button(self):
        """The menu's own `Forget` word, 200 px above, is closed over by the dialog: pressing it presses nothing."""
        from workflows.cosmic_settings.network_page import choose_dialog_button

        elsewhere = CONFIRM_DIALOG_BUTTONS + [{"word": "Forget", "box": [3620, 369, 40, 14]}]
        button, why = choose_dialog_button(elsewhere, NEGATIVE, "forget")
        assert button["box"] == [3620, 569, 40, 14], button

    def test_two_matching_buttons_on_the_row_refuse_rather_than_choose(self):
        from workflows.cosmic_settings.network_page import choose_dialog_button

        doubled = CONFIRM_DIALOG_BUTTONS + [{"word": "Forget", "box": [3700, 570, 40, 14]}]
        button, why = choose_dialog_button(doubled, NEGATIVE, "forget")
        assert button is None and "2 buttons read as 'forget'" in why, why

    def test_a_dialog_whose_positive_cannot_be_read_is_left_alone(self):
        from workflows.cosmic_settings.network_page import choose_dialog_button

        partial = [{"word": "Cancel", "box": [3536, 570, 42, 11]}]
        button, why = choose_dialog_button(partial, NEGATIVE, "forget")
        assert button is None and "no 'forget' button" in why, why

    def test_an_unmeasured_verb_never_gets_its_dialog_answered(self):
        """`Disconnect` has no confirmation on this card, and looking for one would be pressing a blind button."""
        class NoScreen:
            window = [2886, 126, 1058, 797]
            artifacts = None

            def _shoot(self, *args, **kwargs):
                raise AssertionError("the screen must not be read for a verb with no measured confirmation")

        record = network_page.confirm_dialog(NoScreen(), item="Disconnect", item_id="x")
        assert record["clicked"] is False and "no measured confirmation" in record["note"], record


#: The card with its list not yet drawn, as seen repeatedly on the lab boxes: the headings are there, no network rows
#: are, and the radio is still connected.  `Visible networks` is read here as `Visible` + `networks` because that is
#: how tesseract gave it back on this page.
BLANK_CARD = [
    ("Wi-Fi", [3155, 210, 44, 14]),
    ("Visible", [3155, 300, 55, 12]),
    ("networks", [3215, 300, 70, 12]),
    ("<Hidden", [3155, 700, 54, 11]),
    ("Network>", [3215, 700, 62, 11]),
]


class TestWaitingOutABlankList:
    """`Visible networks` is often empty for a while and fills in by itself: that state is not "no networks".

    Reported by the people driving the boxes and visible in the bundles.  The only safe response is to read again,
    because the kebab column of a row that is not drawn is a guess, and clicking into a half-drawn card is how the
    wrong network gets disconnected.  Nothing here invents a rescan trigger: none has been measured.
    """

    def test_a_card_with_headings_and_no_rows_is_the_blank_state(self):
        rows = network_page._group(entries(BLANK_CARD))
        blank, why = network_page.list_is_blank(rows)
        assert blank is True, why
        assert "no network rows" in why, why

    def test_a_card_that_is_scanned_is_not_blank(self):
        rows = network_page._group(entries(CARD))
        blank, why = network_page.list_is_blank(rows)
        assert blank is False and "network rows" in why, why

    def test_a_page_with_no_headings_is_not_called_blank(self):
        """`cannot read the card` and `the card is blank` are different claims and must not be merged."""
        rows = network_page._group(entries([("Display", [3160, 220, 60, 13]), ("Brightness", [3160, 260, 80, 12])]))
        blank, why = network_page.list_is_blank(rows)
        assert blank is False and "no " in why and "heading" in why, why

    def test_a_name_that_is_not_on_the_card_yet_is_waited_for_before_any_kebab_click(self, monkeypatch):
        """The row's absence is waited out - 5 s between reads, at least 12 reads - with nothing clicked.

        The kebab column of a row that is not drawn is a guess, and on this card a guess at a control is how the wrong
        network gets disconnected, so the only thing done while waiting is reading.
        """
        card = on_screen(monkeypatch, [MENU_CARD])
        #: Set **after** `on_screen`, which stubs the sleep itself: a spy installed first is quietly replaced, and a
        #: spy that records nothing reads as "it did not wait" - the opposite of what this pin is for.
        slept: list[float] = []
        monkeypatch.setattr(network_page.time, "sleep", lambda seconds: slept.append(seconds))
        result = network_page.open_row_menu(card, "NowhereNet", item_id="network.one")
        assert not result.success, result.summary
        assert card.clicks == [], f"the wait clicked a kebab: {card.clicks}"
        hunts = [entry for entry in result.data["attempts"] if entry.get("hunt")]
        assert hunts, result.data["attempts"]
        assert hunts[-1]["reads"] >= network_page.NOT_FOUND_READS, hunts[-1]
        assert set(slept) == {network_page.NOT_FOUND_WAIT_S}, slept

    def test_the_menu_opens_on_the_read_that_finally_shows_the_row(self, monkeypatch):
        """Waiting is not a restart: when the row appears, the kebab is clicked once, at the measured point."""
        monkeypatch.setattr(network_page.time, "sleep", lambda seconds: None)
        card = Card([CARD, MENU])

        def fake_words(frame, region):
            #: The card fills in after five reads; once the kebab has been clicked the menu is what reads back.  Keyed
            #: on the click rather than on a read count, because the point is that the wait did not click twice.
            if card.clicks:
                return entries(MENU)
            fake_words.n += 1
            return entries(BLANK_CARD if fake_words.n <= 5 else CARD)
        fake_words.n = 0
        monkeypatch.setattr(network_page, "words_in_region", fake_words)
        monkeypatch.setattr(network_page, "scan_neighbours", lambda **kwargs: ["TestNet", "TestNetFront"])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert result.success, result.summary
        kebab_clicks = [click for click in card.clicks if click[0] == 3852]
        assert len(kebab_clicks) == 1, f"waiting should not multiply kebab clicks: {card.clicks}"

    def test_a_blank_card_is_not_clicked_into(self, monkeypatch):
        card = on_screen(monkeypatch, [BLANK_CARD])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert not result.success, result.summary
        assert card.clicks == [], card.clicks
        blank_notes = [entry for entry in result.data["attempts"] if entry.get("blank_list")]
        assert blank_notes, result.data["attempts"]
        assert result.data["blank_waits"], "the refusal must show the reads it spent waiting, not claim the network absent"

    def test_the_menu_opens_on_the_frame_that_filled_in(self, monkeypatch):
        card = on_screen(monkeypatch, [BLANK_CARD, CARD, MENU])
        result = network_page.open_row_menu(card, "TestNet", item_id="network.one")
        assert result.success, result.summary
        #: the same measured kebab point `TestWhereTheKebabIs` pins, worked out from the card that filled in
        want, _ = network_page.kebab_column(network_page._group(entries(CARD)), WINDOW)
        row_y = next(row["y"] for row in network_page._group(entries(CARD)) if "testnet" in row["text"])
        assert card.clicks[0][:2] == (want, row_y + 1), card.clicks
        assert "testnet" in result.data["row"].lower() and "Front" not in result.data["row"], result.data["row"]

    def test_the_wait_only_sleeps_between_reads(self, monkeypatch):
        """Reads are separated by waits, and there is no wait after the last one."""
        slept: list[float] = []
        monkeypatch.setattr(network_page.time, "sleep", lambda seconds: slept.append(seconds))
        card = Card([BLANK_CARD])

        def fake_words(frame, region):
            return entries(BLANK_CARD)

        monkeypatch.setattr(network_page, "words_in_region", fake_words)
        seen = network_page.wait_for_network_list(card, item_id="network.one", tries=4, wait_s=2.5, budget_s=7.5)
        assert seen["filled"] is False and seen["blank_reads"] == 4, seen
        assert slept == [2.5, 2.5, 2.5], slept
        assert seen["waited_s"] == 7.5, seen

    def test_a_blank_card_stops_the_join_from_claiming_the_network_is_gone(self, monkeypatch):
        card = on_screen(monkeypatch, [BLANK_CARD])
        record = network_page.reconnect_row(card, "TestNet", "whatever", item_id="network.one")
        assert record["clicked"] is False and record["blank_list"] is True, record
        assert "the card is blank" in record["note"] or "scan list is blank" in record["note"], record["note"]
