"""Pins for aiming at a Wi-Fi row: the rules that decide a click, without a screen.

No frame is captured here and no OCR is run - `words_in_region` is replaced by the words a page would have
produced, so what these pins hold is the decision logic: one row means click, two rows means refuse, none means
refuse and name what was seen, and the clock is reported rather than assumed.  A real page read is
``probes/network_rows.py``'s job.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

from harness.workflows.base import WorkflowResult
from workflows.cosmic_settings import network_page


@dataclass
class Word:
    """The shape `harness.gui.ocr.Word` is used with here: a word, a box, a confidence."""
    word: str
    box: list[int]
    conf: float = 95.0


class Frame:
    """A stand-in for a captured frame.

    `read_rows` refuses to guess when there is no frame - that is a real rule, pinned separately below - so the
    fake has to hand back something.  It carries no pixels, which is why `patched()` also replaces
    `effect_summary`: these pins are about which row gets aimed at and what is reported about the aim, not about
    image diffing, and a real diff here would need a real screen.
    """

    def __init__(self, step: str):
        self.step = step


class FakeWorkflow:
    """Enough of the settings workflow for the aiming rules to be exercised."""

    def __init__(self, words: list[Word], *, click_ok: bool = True):
        self.words = words
        self.click_ok = click_ok
        self.window = [0, 0, 1920, 1080]
        self.artifacts = None
        self.clicks: list[tuple[int, int]] = []
        self.shots: list[str] = []
        self.scrolled = 0

    def _shoot(self, item_id, phase, step, *, evidence=False, region=None):
        self.shots.append(step)
        return Frame(step), f"/tmp/{step}.png"

    def _click_frame(self, x, y, *, note="", item_id=None):
        self.clicks.append((x, y))
        return {"commands": [f"click {x} {y}"] if self.click_ok else None, "at": [x, y]}

    def reveal_word(self, word, *, item_id, max_scrolls=6, notches=-3):
        self.scrolled += 1
        return {"found": False, "word": word, "scrolls": max_scrolls}


def words(*rows: tuple[int, str]) -> list[Word]:
    """Rows of words at given y positions, as OCR would place them across a list."""
    found = []
    for y, text in rows:
        for index, token in enumerate(text.split()):
            found.append(Word(token, [100 + index * 90, y, 80, 14]))
    return found


LAB_LIST = words((300, "TestNet Connected"), (340, "TestNetFront 100"),
                 (380, "Printer_IoT_AP 90"), (420, "TestNet Rma 2.4 80"))


#: The names on this lab's air - **synthetic spellings of names measured** with `nmcli -t -f SSID dev wifi list`
#: on 2026-12-30, which is the same air the
#: scripted rows below were read from.  Scripted, never asked: a pin that let `scan_neighbours()` through would read
#: whatever radio the machine running the tests happens to be near, and report that as a fact about the product.
#: (Measured on 2026-12-30 that was not hypothetical: this workstation sits on this lab's Wi-Fi, and an unscripted
#: pin silently gained a real collision and lost an aim for reasons no reader could see in the file.)
LAB_SCAN = ["TestNet", "NeighbourT20", "TestNet Other", "TestNetFront", "TestNetFront-2.4G", "Printer_IoT_AP",
            "TestNetFront-MLO", "TestNet Rma 2.4", "TestNet Other-6GHz", "TestNet Rma", "CBCI-FC98-2.4",
            "TestNetFront-6G", "TestNetFront-5G", "OpenNet"]


def patched(monkeypatch, wf: FakeWorkflow, *, scan: list[str] | None = None) -> None:
    """Replace the three things that need a real box: reading words off a frame, diffing frames, and scanning.

    Saying which parts are stand-ins is the point.  These pins hold the **decision** - which row is aimed at, how
    many rows read as the name, what is reported about the timing - and a real page read with real timings is
    ``probes/network_rows.py``'s job on a box with a COSMIC session.
    """
    monkeypatch.setattr(network_page, "words_in_region", lambda frame, box, **kwargs: wf.words)
    monkeypatch.setattr(network_page, "effect_summary",
                        lambda before, after, aim, **kwargs: {"changed_pixels": 5000, "changed_at_aim": True})
    names = LAB_SCAN if scan is None else scan
    monkeypatch.setattr(network_page, "scan_neighbours", lambda **kwargs: list(names))
    #: Recorded, not performed.  A missing network is now waited for - at least 12 reads, 5 s apart, up to the
    #: caller's budget - and a pin that really slept through that would be slow **and** blind to the rule; these pins
    #: judge the decisions, and the waiting is pinned by name and count in `TestWaitingForANetworkToAppear`.
    monkeypatch.setattr(network_page.time, "sleep", lambda seconds: None)


class TestThePageIsTwoLevelsDeep:
    """Navigation to the access-point list, measured on 10.17.91.235 (26.04) on 2026-12-30.

    The first attempt at this item read the sidebar page (`active_page='network-and-wireless'`, whose rows are
    `Wi-Fi Connected >`, `Wired Cable unplugged >`, `VPN`) and matched 0 of 21 scanned SSIDs.  That is a
    harness position, not a fact about the networks, so the walk is pinned: the list is the card whose stored
    id is `wifi`, and a walk that stops short must be reported as not reached.
    """

    class Nav:
        """A workflow that can be walked, with the two levels and the keyring dialog modelled."""

        def __init__(self, *, page_id="wifi", card_opens=True, network_opens=True, dialog_keys=None,
                     keyring=None):
            self.page_id, self.card_opens, self.network_opens = page_id, card_opens, network_opens
            self.dialog_keys = list(dialog_keys or [])
            #: the keyring witness `open_wifi_page` keeps.  Opening the card is where COSMIC raises
            #: `Unlock Login Keyring` on a box that boots with autologin, so the fake has to be able to answer
            #: "did the dialog appear" - otherwise this fake models a workflow that never sees that dialog.
            self.keyring = dict(keyring or {"seen": False})
            self.window = [0, 0, 1920, 1080]
            self.artifacts = None
            self.walked: list[str] = []

        def _keyring_watch(self, item_id):
            return dict(self.keyring)

        def dismiss_blocking_dialogs(self, *, item_id):
            self.walked.append("dismiss")
            return {"dismissed": [], "keys": list(self.dialog_keys)}

        def go_to_page(self, page, *, item_id=None):
            self.walked.append(f"page:{page}")
            return WorkflowResult(self.network_opens, item_id, f"active_page={page!r}")

        def open_subpage(self, label, *, item_id, attempts=2):
            self.walked.append(f"subpage:{label}")
            return WorkflowResult(self.card_opens, item_id, f"{label!r}: 164367 px, 39 new words")

    def test_the_walk_reaches_the_card_and_witnesses_its_stored_id(self, monkeypatch):
        monkeypatch.setattr(network_page, "active_page", lambda: "wifi")
        walked = network_page.open_wifi_page(self.Nav(dialog_keys=["key esc"]), item_id="network.one")
        assert walked.success, walked.summary
        assert walked.data["keyring_dialog_dismissed"], \
            "the keyring dialog is a fact about this box's state, and the record keeps it"
        assert "wifi" in walked.summary

    def test_a_walk_that_stops_at_the_sidebar_page_is_not_reached(self, monkeypatch):
        """`network-and-wireless` is the sidebar page.  Reading it is not reading the network list."""
        monkeypatch.setattr(network_page, "active_page", lambda: "network-and-wireless")
        walked = network_page.open_wifi_page(self.Nav(), item_id="network.one")
        assert not walked.success, walked.summary
        assert walked.data["expected"] == "wifi" and walked.data["active_page"] == "network-and-wireless", \
            "the refusal names both ids, so 'not reached' says where it stopped"

    def test_a_card_that_does_not_open_is_reported_as_the_card(self, monkeypatch):
        monkeypatch.setattr(network_page, "active_page", lambda: "network-and-wireless")
        walked = network_page.open_wifi_page(self.Nav(card_opens=False), item_id="network.one")
        assert not walked.success and "Wi-Fi" in walked.summary

    def test_a_page_that_never_opened_never_clicks_the_card(self, monkeypatch):
        monkeypatch.setattr(network_page, "active_page", lambda: None)
        nav = self.Nav(network_opens=False)
        walked = network_page.open_wifi_page(nav, item_id="network.one")
        assert not walked.success and walked.data["stage"] == "network page"
        assert not [step for step in nav.walked if step.startswith("subpage:")], \
            "the card row is not clicked on a page that did not open"


class TestTheAimIsOneRowOrNoClick:
    def test_one_row_reading_the_name_is_clicked_within_the_budget(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "Printer_IoT_AP", item_id="network.one")
        assert result.success, result.summary
        assert len(wf.clicks) == 1, wf.clicks
        assert result.data["within_budget"] and result.data["aim_ms"] <= network_page.AIM_BUDGET_S * 1000, \
            result.data
        assert result.data["row_words"] == "Printer_IoT_AP 90", result.data

    def test_a_name_that_is_a_prefix_of_another_aims_at_its_own_row(self, monkeypatch):
        """`TestNet` and `TestNetFront` on one page is not an ambiguity - they are two rows.

        This pin used to demand a refusal here, because the old matcher found `TestNet` flattened inside
        `TestNetFront` and reported two hits.  Measured on the Wi-Fi card of 10.17.91.235 on 2026-12-29, that
        rule reported one network as six rows and the aim was refused for a reason that had nothing to do with
        the page.  Refusing an ambiguous aim is still the rule; the matcher now only calls a row a match when the
        name spans whole OCR words.
        """
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        assert result.success, result.summary
        assert result.data["row_words"] == "TestNet Connected", \
            "the click must land on the lab network's own row, not on the neighbour's"
        assert len(wf.clicks) == 1 and 300 <= wf.clicks[0][1] < 340, wf.clicks

    def test_a_name_ocr_broke_apart_is_still_found_and_aimed_at(self, monkeypatch):
        """`TestNetFront-2.4G` arrives as three words, so token equality alone would lose the row."""
        wf = FakeWorkflow(words((300, "TestNetFront-2 . 4G Connect"), (340, "TestNet Connected")))
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNetFront-2.4G", item_id="network.one")
        assert result.success, result.summary
        assert result.data["row_words"] == "TestNetFront-2 . 4G Connect", result.data

    def test_a_name_not_on_the_page_is_refused_with_the_rows_that_were_seen(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "NowhereNet", item_id="network.one")
        assert not result.success
        seen = result.data["attempts"][0]["rows_seen"]
        assert any("Printer_IoT_AP" in row for row in seen), \
            "a refusal has to say what the page showed, or it reads as the network being absent"

    def test_a_click_that_reached_nothing_is_retried_with_a_fresh_read(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST, click_ok=False)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNetFront", item_id="network.one")
        assert not result.success
        assert len(wf.clicks) == network_page.LOCATE_ATTEMPTS, \
            "each attempt re-reads and re-aims; a stale point is not reused"

    def test_a_row_that_is_a_different_band_s_name_is_not_aimed_at(self, monkeypatch):
        """`TestNet Rma 2.4` is its own SSID on this air, and this card row is that one, not `TestNet Rma`.

        Refusing here is not caution for its own sake: nmcli lists `TestNet Rma` and `TestNet Rma 2.4` as two names,
        so clicking the second row after being asked for the first joins a network the hub did not name.  The row
        rule can see the row; only the scan says the leftover `2.4` is the rest of a real name rather than a signal
        reading.
        """
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNet Rma", item_id="network.one")
        assert not result.success, "the 2.4 row was aimed at as if it were the plain name"
        attempts = result.data["attempts"]
        assert attempts and attempts[0].get("spilled"), result.data

    def test_the_age_of_the_frame_is_reported_beside_the_aim_time(self, monkeypatch):
        """The point of the 2 s budget is staleness, and a report that hides it would let a wrong aim look fine."""
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNetFront", item_id="network.one")
        assert result.success, result.summary
        assert "frame_age_ms" in result.data and "aim_ms" in result.data, result.data

    def test_a_page_that_cannot_be_captured_is_refused_as_unread_not_empty(self, monkeypatch):
        """"I could not read it" and "the network is not there" are different sentences, and one page must not blur them."""
        class Screenless(FakeWorkflow):
            def _shoot(self, item_id, phase, step, *, evidence=False, region=None):
                return None, None

        wf = Screenless(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNetFront", item_id="network.one")
        assert not result.success and wf.clicks == [], "an unread page never justifies a click"
        assert "no frame" in (result.data["attempts"][0]["note"] or ""), \
            "the refusal says the page was not read, which is not the same claim as the name being absent"

    def test_the_name_is_what_is_clicked_and_not_the_button_on_its_row(self, monkeypatch):
        """The connected network's row carries a Forget at its right edge; the aim is the name at its left."""
        wf = FakeWorkflow(words((300, "TestNet Rma Connected Forget"), (340, "TestNetFront 100")))
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNet Rma", item_id="network.one")
        assert result.success, result.summary
        assert wf.clicks[0][0] < 200, "the leftmost word of the row is the aim, so a right-edge button is not hit"
        assert result.data["row_carries_action"] == "forget", \
            "a row with a control on it is the connected network, and the caller should be able to see that"

    def test_the_same_name_on_two_rows_is_refused_as_ambiguous(self, monkeypatch):
        """Real ambiguity, for comparison with the false kind above: the card can draw one name twice.

        The card measured on 2026-12-29 has a `Known networks` section and a `Visible networks` section, and a
        network the box has joined can appear in both.  Two rows the harness cannot tell apart is a refusal to
        click, with both rows reported - it is the page that is ambiguous, not the matcher.
        """
        wf = FakeWorkflow(words((300, "TestNet Connected Forget"), (340, "TestNet 95 Connect")))
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        assert not result.success and wf.clicks == [], result.summary
        ambiguous = [entry for entry in result.data["attempts"] if entry.get("ambiguous")]
        assert ambiguous and len(ambiguous[0]["rows"]) == 2, result.data


class TestTheDialogAndItsWords:
    def test_a_dialog_that_names_the_network_is_caught_when_it_happens(self):
        assert network_page.dialog_names({"text": "Connect to TestNetFront Password"}, "TestNetFront")[0]
        assert not network_page.dialog_names({"text": "Password for this network"}, "TestNetFront")[0], \
            "the expected reading: the dialog says nothing, which is why two frames are archived"

    def test_a_word_that_appears_twice_is_not_clicked(self, monkeypatch):
        wf = FakeWorkflow(words((300, "Connect"), (340, "Connect")))
        patched(monkeypatch, wf)
        result = network_page.press_word(wf, "Connect", item_id="network.one")
        assert not result.success and wf.clicks == [], result.summary

    def test_a_word_that_is_not_there_is_reported_with_the_page(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.press_word(wf, "Forget", item_id="network.one")
        assert not result.success and "Forget" in result.summary
        assert "TestNetFront" in (result.data.get("words") or ""), "the refusal shows what the page reads"


class TestASecretLeavesNoTraceInTheReport:
    def test_typing_a_key_records_only_that_something_changed(self, monkeypatch):
        typed: list[str] = []
        monkeypatch.setattr(network_page, "type_text",
                            lambda text, delay=0.0: typed.append(text))
        monkeypatch.setattr(network_page, "key", lambda name: None)
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.type_secret(wf, "a-test-key-8", item_id="network.one")
        assert typed == ["a-test-key-8"]
        assert "a-test-key-8" not in str(result.data) and "a-test-key-8" not in result.summary, \
            "a bundle is pulled to the hub and browsed; a WPA key does not belong in it"
        assert result.data["typed_characters"] == 12, result.data

    def test_an_empty_secret_is_refused_before_any_keystroke(self, monkeypatch):
        def explode(*args, **kwargs):
            raise AssertionError("a keystroke was sent for an empty secret")

        monkeypatch.setattr(network_page, "type_text", explode)
        result = network_page.type_secret(FakeWorkflow([]), "", item_id="network.one")
        assert not result.success


class TestWaitingForANetworkToAppear:
    """A network that is not on the card is waited for: 5 seconds between reads, at least 12 reads, 5 minutes at most.

    The caller's decision, recorded on 2026-12-30: the automated test may spend **up to five minutes** detecting the
    network, and it must try at least twelve times with five seconds between tries.  Both halves are needed, and the
    measurements say why.  `Visible networks` is seen empty for minutes at a time while the radio stays connected, and
    it refills with no input; and the join half of checklist item 1 asks for the network this run **just forgot**, so
    its row is legitimately gone for a while.  A single read that misses the name and reports it absent is the harness
    being impatient, and that reads to a reviewer as the product not showing a network.

    The wait spends reads, never clicks: no rescan trigger has been measured on this page, and a click into a
    half-drawn card is a guess at a control - on this page, a control that can disconnect the wrong network.
    """

    #: Words for a card that shows the lab's other networks and never the one being asked for.  The near-name
    #: neighbour is spelled as one word, the way this card returns it, so it is another network's row rather than a
    #: second reading of the name the hunt is waiting for.
    ABSENT = words((300, "TestNetFront 100"), (340, "TestNetOther 90"), (380, "Printer_IoT_AP 80"))

    def _hunted(self, monkeypatch, *, after: list, appears_after: int = 10 ** 6, scan: list[str] | None = None):
        """A page whose rows change after a number of reads, with the waits recorded rather than slept.

        The scripted scan is part of this helper on purpose: these pins drive the same row verbs as the rest of the
        file, and an unscripted scan would read the radio of whatever machine runs them.
        """
        wf = FakeWorkflow([])
        reads = {"n": 0}
        slept: list[float] = []

        def fake_words(frame, box, **kwargs):
            reads["n"] += 1
            return self.ABSENT if reads["n"] <= appears_after else after

        monkeypatch.setattr(network_page, "words_in_region", fake_words)
        monkeypatch.setattr(network_page, "effect_summary",
                            lambda before, after_, aim, **kwargs: {"changed_pixels": 5000, "changed_at_aim": True})
        monkeypatch.setattr(network_page, "scan_neighbours", lambda **kwargs: list(LAB_SCAN if scan is None else scan))
        monkeypatch.setattr(network_page.time, "sleep", lambda seconds: slept.append(seconds))
        return wf, reads, slept

    def test_the_rule_itself_is_pinned_to_the_numbers_the_caller_gave(self):
        """12 reads, 5 seconds apart, 5 minutes at most - written down so changing it is a decision, not a drift."""
        assert network_page.NOT_FOUND_READS == 12, network_page.NOT_FOUND_READS
        assert network_page.NOT_FOUND_WAIT_S == 5.0, network_page.NOT_FOUND_WAIT_S
        assert network_page.DETECT_BUDGET_S == 300.0, network_page.DETECT_BUDGET_S
        #: The blank card is the same rule, because an empty list is the extreme case of the network not being there.
        assert (network_page.BLANK_REREADS, network_page.BLANK_WAIT_S) == (network_page.NOT_FOUND_READS,
                                                                          network_page.NOT_FOUND_WAIT_S)

    def test_a_name_that_never_appears_is_read_at_least_twelve_times(self, monkeypatch):
        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        assert not result.success, result.summary
        hunts = [entry for entry in result.data["attempts"] if entry.get("hunt")]
        assert hunts, result.data["attempts"]
        waited = hunts[-1]
        assert waited["reads"] >= network_page.NOT_FOUND_READS, (
            f"the hunt read the card {waited['reads']} times; the rule is at least {network_page.NOT_FOUND_READS}")
        assert slept and set(slept) == {network_page.NOT_FOUND_WAIT_S}, slept
        #: One fewer wait than read: the last read is followed by the refusal, not by another five seconds of nothing.
        assert len(slept) == waited["reads"] - 1, f"waits and reads must interleave: {slept}"
        assert reads["n"] >= waited["reads"], "the record claims reads the page never saw"

    def test_the_hunt_runs_to_the_five_minute_ceiling_and_not_past_it(self, monkeypatch):
        """The floor is 12 reads; the ceiling is the caller's budget, and with 5 s waits that is the binding limit."""
        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        hunts = [entry for entry in result.data["attempts"] if entry.get("hunt")]
        ceiling = int(network_page.DETECT_BUDGET_S // network_page.NOT_FOUND_WAIT_S) + 1
        assert hunts[-1]["reads"] == ceiling, (
            f"{hunts[-1]['reads']} hunt reads: it either stopped at the {network_page.NOT_FOUND_READS}-read floor "
            f"instead of using the budget, or ran past the budget (ceiling {ceiling})")
        assert len(slept) == ceiling - 1, slept

    def test_the_floor_still_holds_when_the_clock_runs_past_the_budget(self, monkeypatch):
        """Reads are expensive here (30 s each), so the budget is spent long before 12 reads: the floor decides.

        This is the pin that separates the two numbers.  A rule that only obeyed the budget would keep reading with no
        wait between reads once five minutes had gone - 61 reads of a card that is not filling in, which is a busy loop
        against OCR, not patience.  A rule that only obeyed the budget would also stop at 10 reads and report the
        network absent.  The floor says: twelve reads, each one still separated by the five seconds.
        """
        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        steps = {"t": 0.0}

        def clock():
            return steps["t"]

        def fake_sleep(seconds):
            slept.append(seconds)
            steps["t"] += seconds + 25.0     #: reading the card is not free: OCR is measured at seconds per read

        monkeypatch.setattr(network_page.time, "sleep", fake_sleep)
        seen = network_page.wait_for_row(wf, "TestNet", item_id="network.one", clock=clock)
        assert seen["found"] is False, seen
        assert seen["reads"] == network_page.NOT_FOUND_READS, (
            f"{seen['reads']} reads: the budget was spent, so the floor should have decided - and a count above it "
            f"means reads were being fired with no wait between them")
        assert len(slept) == seen["reads"] - 1, f"every pair of reads still needs its wait between it: {slept}"
        assert set(slept) == {network_page.NOT_FOUND_WAIT_S}, slept
        #: Waiting for the floor costs time, and this is the honest record of it: the hunt ran past the budget by the
        #: last wait, and says so rather than pretending it stopped at five minutes.
        assert seen["elapsed_s"] >= network_page.DETECT_BUDGET_S, seen
        assert seen["elapsed_s"] < network_page.DETECT_BUDGET_S + 40.0, (
            f"the hunt ran {seen['elapsed_s']}s, well past the {network_page.DETECT_BUDGET_S}s ceiling")

    def test_a_row_that_arrives_late_is_aimed_at_without_starting_over(self, monkeypatch):
        """The wait is not a reset: the read that finally shows the network is the read the aim uses."""
        card = words((300, "TestNet Connect"), (340, "TestNetFront 100"))
        wf, reads, slept = self._hunted(monkeypatch, after=card, appears_after=9)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        assert result.success, result.summary
        #: A success still says what it cost: nine hunt reads and forty seconds of waiting, so the aim is not
        #: mistaken for a card that showed the network at once.
        assert result.data["hunt_reads"] == 9, result.data
        assert result.data["waited_s"] == 40.0, result.data
        assert reads["n"] == 10, f"it kept reading after the row appeared: {reads['n']} reads"
        assert wf.clicks, "the row that finally appeared was not clicked"

    def test_the_wait_never_clicks_anything(self, monkeypatch):
        """Every attempt is a read.  On this page a click is a control, and the card may be half drawn."""
        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        network_page.aim_row(wf, "TestNet", item_id="network.one")
        assert wf.clicks == [], f"the hunt clicked while waiting: {wf.clicks}"

    def test_the_refusal_says_how_long_it_waited_and_how_many_times_it_read(self, monkeypatch):
        """Otherwise a refusal reads as "the network is not there" whichever way it was arrived at."""
        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        result = network_page.aim_row(wf, "TestNet", item_id="network.one")
        summary = result.summary
        assert str(network_page.NOT_FOUND_READS) in summary or "reads" in summary, summary
        hunt = [entry for entry in result.data["attempts"] if entry.get("hunt")]
        assert hunt and hunt[-1]["reads"] >= network_page.NOT_FOUND_READS, result.data["attempts"]
        assert hunt[-1]["waited_s"] > 0.0, hunt[-1]

    def test_a_page_that_cannot_be_read_is_not_hunted(self, monkeypatch):
        """"I could not read it" is not "it is not there", and waiting on it turns one fault into five minutes."""
        class Screenless(FakeWorkflow):
            def _shoot(self, item_id, phase, step, *, evidence=False, region=None):
                return None, None

        wf, reads, slept = self._hunted(monkeypatch, after=self.ABSENT)
        wf = Screenless([])
        monkeypatch.setattr(network_page, "words_in_region", lambda frame, box, **kwargs: self.ABSENT)
        seen = network_page.wait_for_row(wf, "TestNet", item_id="network.one")
        assert seen["found"] is False and seen.get("unreadable") is True, seen
        assert seen["reads"] == 1, f"an unread page was re-read {seen['reads']} times"
        assert slept == [], slept

    def test_the_join_half_waits_for_the_network_it_just_forgot(self, monkeypatch):
        """After a forget the row is gone for a real while, and the join must wait rather than report it missing."""
        joined = words((300, "TestNet Connect"), (340, "TestNetFront 100"))
        wf, reads, slept = self._hunted(monkeypatch, after=joined, appears_after=7)
        monkeypatch.setattr(network_page, "type_secret",
                            lambda workflow, text, **kwargs: SimpleNamespace(data={"typed": True}, summary="typed"))
        report = network_page.reconnect_row(wf, "TestNet", "not-a-real-key", item_id="network.forget_and_join_again")
        assert report["clicked"], report
        assert reads["n"] >= 8, f"the join did not wait for the forgotten row: {reads['n']} reads"
        assert len(slept) >= 7, slept
