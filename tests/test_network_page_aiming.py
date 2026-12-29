"""Pins for aiming at a Wi-Fi row: the rules that decide a click, without a screen.

No frame is captured here and no OCR is run - `words_in_region` is replaced by the words a page would have
produced, so what these pins hold is the decision logic: one row means click, two rows means refuse, none means
refuse and name what was seen, and the clock is reported rather than assumed.  A real page read is
``probes/network_rows.py``'s job.
"""
from __future__ import annotations

from dataclasses import dataclass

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


LAB_LIST = words((300, "System76 Connected"), (340, "TestNetFront 100"),
                 (380, "TP-Link_IoT_CC56 90"), (420, "TestNet Rma 2.4 80"))


def patched(monkeypatch, wf: FakeWorkflow) -> None:
    """Replace the two things that need a real screen: reading words off a frame, and diffing two frames.

    Saying which parts are stand-ins is the point.  These pins hold the **decision** - which row is aimed at, how
    many rows read as the name, what is reported about the timing - and a real page read with real timings is
    ``probes/network_rows.py``'s job on a box with a COSMIC session.
    """
    monkeypatch.setattr(network_page, "words_in_region", lambda frame, box, **kwargs: wf.words)
    monkeypatch.setattr(network_page, "effect_summary",
                        lambda before, after, aim, **kwargs: {"changed_pixels": 5000, "changed_at_aim": True})


class TestTheAimIsOneRowOrNoClick:
    def test_one_row_reading_the_name_is_clicked_within_the_budget(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TP-Link_IoT_CC56", item_id="network.one")
        assert result.success, result.summary
        assert len(wf.clicks) == 1, wf.clicks
        assert result.data["within_budget"] and result.data["aim_ms"] <= network_page.AIM_BUDGET_S * 1000, \
            result.data
        assert result.data["row_words"] == "TP-Link_IoT_CC56 90", result.data

    def test_a_name_that_is_a_prefix_of_another_is_refused_as_ambiguous(self, monkeypatch):
        """The lab's scan holds `System76` and `TestNetFront`: flattened, one is inside the other."""
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "System76", item_id="network.one")
        assert not result.success and "no unambiguous row" in result.summary, result.summary
        assert wf.clicks == [], "an ambiguous aim must not click at all"
        ambiguous = [entry for entry in result.data["attempts"] if entry.get("ambiguous")]
        assert ambiguous and len(ambiguous[0]["rows"]) >= 2, result.data

    def test_a_name_not_on_the_page_is_refused_with_the_rows_that_were_seen(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "NowhereNet", item_id="network.one")
        assert not result.success
        seen = result.data["attempts"][0]["rows_seen"]
        assert any("TP-Link" in row for row in seen), \
            "a refusal has to say what the page showed, or it reads as the network being absent"

    def test_a_click_that_reached_nothing_is_retried_with_a_fresh_read(self, monkeypatch):
        wf = FakeWorkflow(LAB_LIST, click_ok=False)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNetFront", item_id="network.one")
        assert not result.success
        assert len(wf.clicks) == network_page.LOCATE_ATTEMPTS, \
            "each attempt re-reads and re-aims; a stale point is not reused"

    def test_the_age_of_the_frame_is_reported_beside_the_aim_time(self, monkeypatch):
        """The point of the 2 s budget is staleness, and a report that hides it would let a wrong aim look fine."""
        wf = FakeWorkflow(LAB_LIST)
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "TestNet Rma", item_id="network.one")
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

    def test_a_name_that_matches_the_connected_row_and_another_is_ambiguous(self, monkeypatch):
        wf = FakeWorkflow(words((300, "System76 Connected Forget"), (340, "TestNetFront 100")))
        patched(monkeypatch, wf)
        result = network_page.aim_row(wf, "System76", item_id="network.one")
        assert not result.success and wf.clicks == [], result.summary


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
