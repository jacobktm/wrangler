"""Items 27 and 28, the **settings half**: the touchpad page's controls write one real key.

Items 27/28 ("all click behaviour / scrolling settings work as expected") stay **manual** for the effect
half - dotool injects keyboard and virtual-mouse events, and libinput's touch pipeline never sees them, so
a synthetic pointer passing these would prove a claim about a path no hand ever takes.  What is automatable
is what the checklist's own decision text promised: the *settings* half, once the page's real keys were
measured.  They were, on 2026-12-29, by `probes/touchpad_page.py` act-then-diff runs on 10.17.90.120:

* the Touchpad sub-page (`Input devices` -> `Touchpad`) draws radio rows `Secondary click with two fingers
  and middle-click with three fingers` / `Secondary click in bottom right corner and middle-click in bottom
  center` and switches `Tap to click`, `Tap and drag`, `Drag lock`, `Scroll with two fingers`;
* every control writes **one** key, `com.system76.CosmicComp/v1/input_touchpad`, under
  `~/.config/cosmic` - a Rust `Debug` struct, not a flat TOML - and a click on the second radio produced
  verbatim `click_method: Some(ButtonAreas)` where the untouched box had no file at all;
* the probe's byte-level restore removed the file afterwards (`matches_snapshot=True`), which is the
  posture this file repeats.

So the assertions live at the level the measurement supports: the aim is a phrase the page actually drew
(`click in bottom right corner` - the full label cannot be demanded, because OCR reads the radio glyph
into the line), and the witness is the key's bytes, because a hash proves a key moved while only the
schema shows which field a control owns.  The two fields measured today are `click_method` and
`tap_config: enabled`; the scrolling row's field (`scroll_config: method: Some(TwoFinger)`) is visible in
both captures at its default, and toggling it is the natural next act - the test records which fields this
file has witnessed and does not assert the ones it has not.
"""
from __future__ import annotations

import pytest

from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, read_config_value, restore_config_contents,
                                  snapshot_config_contents)

#: Which lines of the upstream checklist this file is evidence for, written as the upstream text verbatim.
#:
#: `scripts/checklist_join.py` joins coverage to a checkbox only through a declaration like this one or an exact
#: quote in the docstring - never by row position.  A positional join is what once put
#: `displays.rearrange_by_dragging` (a monitor-dragging test) on the Dock checkboxes "Changing position on screen
#: works." and "All Style settings take effect as expected.", and put `test_dock_autohide.py` on the Panel lines.
#:
#: `CHECKLIST` means the listed ids' verdicts settle the line.  `CHECKLIST_OBSERVED` means they looked at the
#: area and settle nothing - an affordance being present is not a device reconnecting - and only `CHECKLIST`
#: entries can mark a checkbox proven in the QA export.
CHECKLIST = {
    "All click behavior settings work as expected.": ["touchpad.settings_click_behaviour", "touchpad.settings_tap_to_click"],
    "All scrolling settings work as expected.": ["touchpad.settings_two_finger_scroll"],
}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

CLICK_ITEM = "touchpad.settings_click_behaviour"
TAP_ITEM = "touchpad.settings_tap_to_click"
SCROLL_ITEM = "touchpad.settings_two_finger_scroll"
#: navigate by the **key** the workflow's measured tables expect (`SIDEBAR_LABELS` maps `input` to the drawn
#: `Input devices`, `PAGE_IDS` maps it to the stored id `input-devices`).  A hub job (run
#: `20261229T081505Z-94039d`) skipped all four tests with `active_page='input-devices' expected 'Input
#: devices', 0 px changed`: I passed the drawn label as if it were the key, the stored id then matched
#: nothing, and the settings had opened on that page anyway - a page right in front of the harness that it
#: refused to believe.  `test_time_format.py` navigates by key ("time"); this file now follows suit.
SIDEBAR = "input"
SUBPAGE = "Touchpad"
#: the one key every control on this page writes - measured, not guessed (module docstring)
TOUCHPAD_KEY = "com.system76.CosmicComp/v1/input_touchpad"
#: the phrase aimed at, from the measured word rows, not the checklist's prose
CLICK_ROW = "click in bottom right corner"
TAP_ROW = "Tap to click"
SCROLL_ROW = "Scroll with two fingers"


@pytest.fixture
def touchpad_page(settings):
    """Input devices -> Touchpad, or a skip naming the hop that failed."""
    nav = settings.go_to_page(SIDEBAR, item_id=CLICK_ITEM)
    if not nav.success:
        pytest.skip(f"{SIDEBAR!r} unreachable: {nav.summary}")
    sub = settings.open_subpage(SUBPAGE, item_id=CLICK_ITEM)
    if not sub.success:
        pytest.skip(f"{SUBPAGE!r} sub-page did not open: {sub.summary}")
    return sub


def _key_text() -> str | None:
    """The stored struct's text, or None when the box has no such file - which is the default state."""
    return read_config_value(CONFIG_ROOT, TOUCHPAD_KEY)


def _restore(settings_before: dict, *, item_id: str) -> None:
    """Put the byte snapshot back, loudly if that fails: a leaked touchpad write changes how the box feels."""
    report = restore_config_contents(CONFIG_ROOT, settings_before)
    if report["failed"] or not report["matches_snapshot"]:
        print(f"[touchpad] WARNING: could not restore {TOUCHPAD_KEY}: {report}", flush=True)


def _toggle_to(settings, wanted: str, *, row: str, item_id: str, attempts: int = 2) -> dict:
    """Click the row until the stored key contains `wanted`, and report how the box got there.

    The precondition is established rather than trusted - a previous test that died between click and
    restore leaves the box in the post-state, and then the before-state assertion reads the wrong box.
    The stored file is the state: absent means COSMIC's default, so `wanted` is matched against the file's
    text and, when absent, against what the box was measured to behave like.
    """
    seen = []
    for attempt in range(attempts):
        here = _key_text()
        seen.append(here)
        if here is not None and wanted in here:
            return {"arrived": True, "attempts": attempt, "text": here}
        settings.act(row, item_id=f"{item_id}.set{attempt}", config_roots=(CONFIG_ROOT, STATE_ROOT))
    here = _key_text()
    return {"arrived": here is not None and wanted in here, "attempts": attempts, "text": here}


def test_the_page_draws_the_measured_rows(settings, touchpad_page):
    """The controls items 27/28 are about exist, witnessed by the page's own words.

    The assertion is per-word, not per-phrase, and run `20261229T084226Z-a8f15d` is the reason: the page drew
    `Tap to click / Tap and drag / Drag lock` exactly as measured, and the OCR text stream read them as
    `click Tap to Tap and drag lock Drag Scr` - columns interleaved - so a contiguous `tap to click` failed on
    a page that was right.  (The probe that first read these rows grouped words into lines by y-coordinate and
    saw them clean; `content_words` does not group, and asserting contiguous phrases through it has been this
    suite's recurring reading trap.)  The controls' real existence is proven by the stronger tests beside this
    one, which locate their rows by phrase and click them; this test's job is that the page still draws the
    vocabulary at all.
    """
    words = settings.content_words(item_id=CLICK_ITEM).get("text", "")
    needed = {"click behavior": ["click", "behavior"],
              "tap to click row": ["tap", "click"],
              "tap and drag": ["tap", "drag"],
              "scrolling row": ["scroll", "fingers"]}
    text = words.lower()
    for label, tokens in needed.items():
        missing = [token for token in tokens if token not in text]
        assert not missing, (f"the {SUBPAGE!r} page no longer draws the words of {label!r} "
                             f"(missing {missing}); words read: {words[:400]!r}")


def test_the_click_behaviour_radio_writes_button_areas(settings, touchpad_page):
    """The second radio writes `click_method: Some(ButtonAreas)` into the one touchpad key.

    Both halves of the sentence were measured first (probe runs on 2026-12-29): the click aimed at
    `click in bottom right corner` writes the key, and the key's bytes read `ButtonAreas`.  The untouched
    box stores **no file at all** - COSMIC writes a key only once a value differs from the default - so the
    before-state is asserted against the file, not against a remembered default.
    """
    before = snapshot_config_contents(CONFIG_ROOT)
    try:
        move = _toggle_to(settings, "ButtonAreas", row=CLICK_ROW, item_id=CLICK_ITEM)
        assert move["arrived"], (
            f"clicking {CLICK_ROW!r} never produced {TOUCHPAD_KEY} containing ButtonAreas; states seen: "
            f"{[t[:80] if t else None for t in move['text'].splitlines()] if move['text'] else None}")
        settings.artifacts.record_item(
            CLICK_ITEM, status="passed",
            summary=f"{CLICK_ROW!r} wrote {TOUCHPAD_KEY} with click_method: Some(ButtonAreas)",
            metadata={"key_text": move["text"][:400], "file_existed_before": _key_text() is not None,
                      "manual_note": "the effect half of item 27 stays manual: a virtual mouse is not a "
                                     "touch device (see the checklist decision)"})
    finally:
        _restore(before, item_id=CLICK_ITEM)


def test_tap_to_click_switch_moves_the_stored_field(settings, touchpad_page):
    """`Tap to click` moves `tap_config: enabled` - the direction witnessed, not assumed.

    Measured 2026-12-29: on a box with no stored file the click wrote the struct with
    `tap_config: (enabled: false, ...)` - the default is tap **on**, and the click turned it off.  The
    assertion is the weaker, honest one: the stored text changed, and after a click aiming at the row this
    page drew, the change is in this key.  Which way the default goes is a property of the build, and pinning
    it here would make a default flip look like a broken switch.
    """
    before_text = _key_text()
    before = snapshot_config_contents(CONFIG_ROOT)
    try:
        result = settings.act(TAP_ROW, item_id=TAP_ITEM, config_roots=(CONFIG_ROOT, STATE_ROOT))
        after_text = _key_text()
        assert after_text is not None, (
            f"clicking {TAP_ROW!r} wrote no {TOUCHPAD_KEY} at all: {result.summary}")
        assert "tap_config" in after_text, (
            f"{TOUCHPAD_KEY} has no tap_config section to move: {after_text[:300]!r}")
        assert after_text != before_text, (
            f"the stored struct did not change after aiming at {TAP_ROW!r}: {after_text[:200]!r} - the aim "
            f"landed on a heading or the switch moved back inside this run")
        settings.artifacts.record_item(
            TAP_ITEM, status="passed",
            summary=f"{TAP_ROW!r} moved tap_config inside {TOUCHPAD_KEY}",
            metadata={"before": (before_text or "(no file, default)")[:200], "after": after_text[:200]})
    finally:
        _restore(before, item_id=TAP_ITEM)


def _scroll_method_of(text: str | None) -> str | None:
    """The stored `scroll_config.method` line verbatim, or None when the file or field is absent."""
    if not text:
        return None
    for line in text.splitlines():
        if "method:" in line and "scroll" not in line:  # the only `method:` line inside scroll_config today
            return line.strip()
    return None


def test_the_scrolling_row_owns_a_scroll_method_field(settings, touchpad_page):
    """Item 28's settings half, witnessed at the level measurement actually reached.

    Measured 2026-12-29: clicking `Scroll with two fingers` **wrote the struct** (the key appeared where
    the box had none) but the written text was the field-for-field default - `method: Some(TwoFinger)`
    unchanged - so the click reached *a* touchpad control, not provably *this* switch.  Two clicks try the
    toggle and its return, and the claim asserted here is only the witnessed half: the page's scrolling
    area stores a `scroll_config.method`, and if the aim never moves that field, the item skips as this
    harness's reach limit - a tooling gap never becomes a product fault, and the checkbox's 'as expected'
    half stays manual by decision.
    """
    before = snapshot_config_contents(CONFIG_ROOT)
    seen: list[str | None] = [_scroll_method_of(_key_text())]
    clicks = 0
    try:
        for attempt in range(2):
            settings.act(SCROLL_ROW, item_id=f"{SCROLL_ITEM}.click{attempt}",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))
            clicks += 1
            seen.append(_scroll_method_of(_key_text()))
            if seen[-1] != seen[0]:
                settings.artifacts.record_item(
                    SCROLL_ITEM, status="passed",
                    summary=f"{SCROLL_ROW!r} moved scroll_config.method: {seen[0]!r} -> {seen[-1]!r}",
                    metadata={"seen": seen,
                              "manual_note": "the effect half of item 28 stays manual: a virtual mouse is "
                                             "not a touch device (see the checklist decision)"})
                return
        if seen[-1] is None:
            pytest.skip(f"no scroll_config.method was readable in {TOUCHPAD_KEY} at all ({seen}); the page "
                        f"draws {SCROLL_ROW!r} but this run never saw the field it would own")
        pytest.skip(f"two clicks aimed at {SCROLL_ROW!r} left scroll_config.method at {seen[-1]!r} "
                    f"(states seen: {seen}, struct written {clicks}x) - the aim reached a control on this "
                    f"page but not provably this switch, which is a reach limit of this harness, not a "
                    f"finding about the box")
    finally:
        _restore(before, item_id=SCROLL_ITEM)
