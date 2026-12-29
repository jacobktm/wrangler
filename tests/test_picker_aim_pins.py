"""Pins for the Terminal picker's geometry chooser, offline.

`tests/cosmic-settings/test_default_terminal.py` runs only on a box, and its picker aim failed twice in hub
jobs - once because the drawn value word was not stable to OCR, once because a phrase anchor clicked a
point that dismissed the popup.  The chooser that replaced it decides by **measured geometry plus the
config key**, and that logic is pure enough to pin without a desktop: a fake page whose popup words appear
only while it is open, a fake click that writes or does not, and the trail the chooser must leave behind.

Written 2026-12-29 after those two runs; the boxes are the real measured numbers from
`probes/applications_page.py --picker` on 10.17.90.120.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: the page before the popup: the row's label and its value word
PAGE_WORDS = [{"word": "Terminal", "box": [2725, 707, 57, 10]},
              {"word": "Terminal", "box": [3248, 705, 56, 15]}]
#: the popup open: three more Terminal words, the last line also carrying the readable word Preferences
POPUP_WORDS = [{"word": "Terminal", "box": [3304, 747, 55, 10]},
               {"word": "Terminal", "box": [3248, 783, 57, 10]},
               {"word": "Terminal", "box": [3248, 819, 56, 10]},
               {"word": "Preferences", "box": [3310, 821, 70, 10]}]


def _module():
    """Import the box-only test module by path (its directory name contains a dash)."""
    path = ROOT / "tests" / "cosmic-settings" / "test_default_terminal.py"
    spec = importlib.util.spec_from_file_location("test_default_terminal_under_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeSettings:
    """A page, a popup that is open only until the next click, and a key that answers each click."""

    def __init__(self, writes: dict[int, str]):
        self.writes = writes            #: clicked point y (rounded to 12) -> what the key reads after
        self.open = False
        self.clicks: list[list[int]] = []
        self.restores = 0

    def act(self, label, *, item_id, below=None, config_roots=()):
        self.open = True

        class Result:
            success = True
            summary = f"clicked {label!r}"
            data: dict = {}
        return Result()

    def positioned_words(self, *, item_id, phase="detect"):
        if item_id.endswith(".before"):
            return {"words": list(PAGE_WORDS)}       # read once, before anything opened
        words = PAGE_WORDS + (POPUP_WORDS if self.open else [])
        return {"words": [dict(w) for w in words]}

    def click_at(self, point, *, item_id, note=""):
        self.clicks.append(list(point))
        self.open = False               # measured: the popup closes on every click

        class Result:
            success = True
            summary = f"click at {list(point)} sent"
            data: dict = {}
        return Result()

    def written_value(self, point) -> str:
        return self.writes.get(point[1] // 12 * 12, "")


def _wire(monkeypatch, module, fake, stored):
    """Point the module's key witness and config restore at the fake's ledger."""
    original_click = fake.click_at    # bind first: patching `fake.click_at` would make the closure recurse

    def click_at(point, *, item_id, note=""):
        result = original_click(point, item_id=item_id, note=note)
        stored[0] = fake.written_value(point)
        return result

    monkeypatch.setattr(fake, "click_at", click_at)
    monkeypatch.setattr(module, "read_config_value", lambda root, key: stored[0])
    monkeypatch.setattr(module, "restore_config_contents",
                        lambda root, snapshot: setattr(fake, "restores", fake.restores + 1))
    return fake


class TestTheChooserPicksItemsByGeometryAndKey:
    def test_it_probes_the_measured_popup_lines_in_y_order_and_the_key_decides(self, monkeypatch):
        module = _module()
        fake = _wire(monkeypatch, module, FakeSettings({744: 'Terminal: "cosmic-term"',
                                                        780: 'Terminal: "gnome-terminal"'}), [""])
        out = module._choose_terminal_item(fake, "gnome", {module.CONFIG_ROOT: {}})
        assert out["ok"], f"the non-default item is a real item; trail: {out['trail']}"
        bands = [step["band"] for step in out["trail"] if "band" in step]
        assert bands == [62, 65], f"COSMIC's line writes the default, so probing continues: {bands}"
        assert fake.restores == 2, "each candidate's witness needs a clean before-state"
        assert len(fake.clicks) == 2

    def test_the_preferences_line_is_never_clicked_as_a_choice(self, monkeypatch):
        module = _module()
        fake = _wire(monkeypatch, module, FakeSettings({744: 'Terminal: "cosmic-term"',
                                                        780: 'Terminal: "gnome-terminal"',
                                                        816: 'Terminal: "something-else"'}), [""])
        out = module._choose_terminal_item(fake, "gnome", {module.CONFIG_ROOT: {}})
        clicked_bands = [point[1] // 12 * 12 for point in fake.clicks]
        assert 816 not in clicked_bands, (f"y 819 shares its line with the word `Preferences` - that is "
                                          f"the settings launcher, not a terminal: {fake.clicks}")
        assert out["ok"], out["trail"]

    def test_a_picker_that_never_opens_clicks_nothing_and_says_so(self, monkeypatch):
        module = _module()
        fake = _wire(monkeypatch, module, FakeSettings({}), [""])
        # a page whose popup never appears: `act` claims success, the words say otherwise
        def never_open(*, item_id, phase="detect"):
            return {"words": [dict(w) for w in PAGE_WORDS]}

        monkeypatch.setattr(fake, "positioned_words", never_open)
        out = module._choose_terminal_item(fake, "gnome", {module.CONFIG_ROOT: {}})
        assert not out["ok"]
        assert all(step.get("opened") is False for step in out["trail"]), out["trail"]
        assert fake.clicks == [], "nothing may be clicked on a page whose popup was never witnessed open"

    def test_the_cosmic_choice_is_satisfied_by_its_own_write(self, monkeypatch):
        module = _module()
        fake = _wire(monkeypatch, module, FakeSettings({744: 'Terminal: "cosmic-term"'}), [""])
        out = module._choose_terminal_item(fake, "cosmic", {module.CONFIG_ROOT: {}})
        assert out["ok"] and "cosmic-term" in out["stored"], out["trail"]
        assert len(fake.clicks) == 1, "the wanted item was hit first; probing stops"
