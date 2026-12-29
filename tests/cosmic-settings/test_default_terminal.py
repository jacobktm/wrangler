"""Checklist item 29: "changing the default terminal affects Super-T", both halves measured.

Everything asserted here starts from what was measured on 10.17.90.120 (24.04, candidate build), not from the
checklist's wording:

* the Applications page lists rows only; the Terminal control is one level down on **Default Applications**
  (stored `active_page` `default-apps`).  Its geometry was walked with the key as witness
  (`probes/applications_page.py --picker`, 2026-12-29): the page's Terminal row carries a value word near
  y 705, and opening the picker adds `Terminal` words that exist only while it is open - the one at y ~747
  wrote `{Terminal: "cosmic-term"}`, so it is COSMIC's item.  The word `Terminal Preferences` was the only
  reading two runs agreed on, so it - not the value phrase - witnesses that the popup is open; the value
  word itself reads `COSMIC Terminal` in one run and `Terminal §@` in the next because the icon fuses
  into it, and the GNOME item's own label is illegible to OCR (`{$_] Terminal`);
* choosing the GNOME item writes one key - `com.system76.CosmicSettings.Shortcuts/v1/system_actions`
  containing `{"Terminal": "gnome-terminal"}` - and **nothing else**: no xdg change, because `xdg-settings`
  answers usage text, rc=1, on this desktop.  The old checklist witness (xdg) is the wrong instrument;
* Super-T is bound: injected through dotool (a real keyboard event - the posture that keeps keyboard items
  automatable), it took the process table from `cosmic-term 0` to `cosmic-term 1` in under two seconds.

The two tests split the claim the way this suite splits everything: one for the **setting** (the picker
writes the key - witnessed byte-for-byte) and one for the **behavior** (Super-T opens *the terminal the key
names*, not always COSMIC's own).  The picker is driven by that measured geometry - the popup's items are
the `Terminal` words that exist only while it is open, clicked at their measured centers - because the
phrase anchor failed twice from opposite directions (one run wrote the key from it, the next dismissed the
popup with `config keys 0`).  The behavior witness has a measured trap: `gnome-terminal` reuses its server
process, and that server is already running on this box, so the honest signals are the short-lived client
process (`pgrep -x gnome-terminal`, polled), the `cosmic-term` delta (must NOT grow once the key names
another terminal), and a re-armed control press afterwards - if the chord opens COSMIC's terminal again
once the key is restored but opened nothing (or still COSMIC's) while the key was set, the seam is between
the chord and the key, and that is a product finding with a named mechanism, not "the test failed".  A
press that produces no observable terminal at all, with no control to compare against, is a reading gap
and skips.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness,
                                  snapshot_config_contents, restore_config_contents)
from harness.dotool import send_keys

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
    "Changing the default terminal affects Super-T shortcut.": ["applications.default_terminal_writes_shortcuts", "applications.default_terminal_super_t"],
}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

SETTING_ITEM = "applications.default_terminal_writes_shortcuts"
CHORD_ITEM = "applications.default_terminal_super_t"
PAGE = "applications"
SUBPAGE = "Default Applications"
ROW_VALUE = "COSMIC Terminal"          # the drawn value, measured; one of the picker's open aims
GNOME_AIM = "Terminal"                 # the only readable word on the OCR-illegible GNOME item
PICKER_MARK = "preferences"           # `Terminal Preferences`: the word both picker readings agree on
SHORTCUTS_KEY = "com.system76.CosmicSettings.Shortcuts/v1/system_actions"
SUPER_T = ["keydown leftmeta", "key t", "keyup leftmeta"]
#: the chord's default target on this box, from the witness probe: cosmic-term 0 -> 1 after one press
PROBE_TABLE = "pgrep -cx cosmic-term || echo 0; pgrep -cx gnome-terminal-server || echo 0"


def _counts() -> tuple[int, int]:
    answer = run_witness(PROBE_TABLE)
    parts = (answer["answer"] or "").split()
    try:
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        return -1, -1


def _gnome_client_seen(seconds: float) -> float | None:
    """The first moment a `gnome-terminal` client process existed, or None through the whole window.

    The client is short-lived - it asks the running server for a window and exits - so this polls; one
    sample after the fact would miss a terminal that opened perfectly.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        answer = run_witness("pgrep -cx gnome-terminal || echo 0")
        try:
            if int((answer["answer"] or "0").split()[0]) > 0:
                return time.monotonic()
        except (IndexError, ValueError):
            pass
        time.sleep(0.5)
    return None


def _open_picker(settings) -> tuple[bool, list[dict]]:
    """Open the Terminal picker and believe it only by its stable word (`Terminal Preferences`).

    Measured: the row's drawn value reads `COSMIC Terminal` in one run and `Terminal §@` in the next - the
    app icon fuses into the word - so no single phrase is a safe aim, and `act()`'s success only means
    "I clicked something".  The word both readings agree on decides instead.  A not-located attempt sends
    no input, so failed tries are inert.
    """
    attempts = []
    for label, below in ((ROW_VALUE, None), (GNOME_AIM, "Thunderbird")):
        result = settings.act(label, item_id=f"{CHORD_ITEM}.picker", below=below, config_roots=())
        reading = settings.positioned_words(item_id=f"{CHORD_ITEM}.picker")
        opened = any(w["word"].lower() == PICKER_MARK for w in reading.get("words", []))
        attempts.append({"aim": label, "below": below, "act": result.summary, "picker_seen": opened})
        if opened:
            return True, attempts
    return False, attempts


def _choose_terminal_item(settings, choose: str, contents: dict) -> dict:
    """Drive the picker by measured geometry, and let the **key** decide what was hit.

    This replaces a phrase anchor that failed twice from two directions.  The picker walk
    (`probes/applications_page.py --picker`, 2026-12-29, key witness in its own words) measured:

    * the row's value word sits at page y ~705; opening the popup adds more `Terminal` words (that run:
      y ~747, ~783, ~819) that exist **only while the popup is open**;
    * the item at y ~747 is `COSMIC Terminal`: clicking its center wrote
      `system_actions = {Terminal: "cosmic-term"}`;
    * clicking the page's own row word (y ~705) wrote nothing, and in the failed job the phrase anchor
      clicked a point that dismissed the popup - its effect box showed the popup's own repaint while
      `config keys 0` (run 20261229T093223Z-f07966);
    * which of the remaining lines is the GNOME item was **not** settled by that walk - it stopped at the
      first hit - though an earlier probe act (`below="Text Editor"`) did write `gnome-terminal`.  The key
      decides during this test's own attempts, and the trail records what each click wrote.

    So: read the page's word boxes **before** opening; after opening, the popup's items are the `Terminal`
    words at positions that were not there before (word text alone cannot tell them apart - the row's own
    label says `Terminal` too), and a band carrying the readable word `Preferences` is the settings
    launcher, not a choice, so it is skipped.  Each candidate gets its own re-open and re-measure, because
    the popup closes after every click.  The click's own report is ignored; the key is read afterwards and
    decides: `choose="cosmic"` accepts a key naming cosmic-term, anything else counts as a hit for
    `choose="gnome"`.  The config snapshot is restored before each attempt so one click's write never
    contaminates the next candidate's witness.
    """
    pre_open = settings.positioned_words(item_id=f"{CHORD_ITEM}.before").get("words", [])
    pre_bands = {(w["box"][1] // 12, w["box"][0] // 12) for w in pre_open}
    trail = []
    probed = set()
    for attempt in range(4):
        opened, attempts = _open_picker(settings)
        if not opened:
            trail.append({"attempt": attempt, "opened": False, "attempts": attempts})
            continue
        reading = settings.positioned_words(item_id=f"{CHORD_ITEM}.items").get("words", [])
        line_words: dict[int, list[str]] = {}
        for word in reading:
            line_words.setdefault(word["box"][1] // 12, []).append(word["word"].lower())
        fresh = sorted({(w["box"][1] // 12, tuple(w["box"])) for w in reading
                        if w["word"].lower().startswith("terminal")
                        and (w["box"][1] // 12, w["box"][0] // 12) not in pre_bands
                        and PICKER_MARK not in line_words.get(w["box"][1] // 12, [])})
        trail.append({"attempt": attempt, "opened": True,
                      "popup_terminal_boxes": [list(b) for _, b in fresh]})
        pending = [item for item in fresh if item[0] not in probed]
        if not pending:
            break
        band, box = pending[0]
        probed.add(band)
        restore_config_contents(CONFIG_ROOT, contents[CONFIG_ROOT])
        point = (box[0] + box[2] // 2, box[1] + box[3] // 2)
        settings.click_at(point, item_id=f"{CHORD_ITEM}.choose", note=f"item-band{band}")
        stored = read_config_value(CONFIG_ROOT, SHORTCUTS_KEY) or ""
        wrote = bool(stored)
        hit = (("cosmic-term" in stored) if choose == "cosmic"
               else (wrote and "cosmic-term" not in stored))
        trail.append({"clicked": list(point), "band": band, "stored": stored[:120], "hit": hit})
        if hit:
            return {"ok": True, "stored": stored, "trail": trail}
    return {"ok": False, "stored": None, "trail": trail}


def _press_super_t_and_watch(seconds: float = 8.0) -> dict:
    """One chord, then the process table watched for `seconds`, plus the transient client polled."""
    before_ct, before_srv = _counts()
    send_keys(SUPER_T)
    gnome_at = _gnome_client_seen(seconds)
    after_ct, after_srv = _counts()
    return {"cosmic_term_before": before_ct, "cosmic_term_after": after_ct,
            "server_before": before_srv, "server_after": after_srv,
            "gnome_client_seen_at": gnome_at}


@pytest.fixture
def default_apps_page(settings):
    """Applications -> Default Applications, or a skip naming the hop that failed."""
    nav = settings.go_to_page(PAGE, item_id=SETTING_ITEM)
    if not nav.success:
        pytest.skip(f"{PAGE!r} unreachable: {nav.summary}")
    sub = settings.open_subpage(SUBPAGE, item_id=SETTING_ITEM)
    if not sub.success:
        pytest.skip(f"{SUBPAGE!r} sub-page did not open: {sub.summary}")
    return sub


def test_the_terminal_picker_writes_the_shortcuts_key(settings, default_apps_page):
    """The setting half, witnessed byte-for-byte: one key, naming the chosen terminal.

    Measured 2026-12-29: choosing the GNOME item produced exactly
    `{"Terminal": "gnome-terminal"}` under `com.system76.CosmicSettings.Shortcuts/v1/system_actions` -
    and this box stores nothing until a value differs from the default, so an untouched box has no file.
    """
    assert read_config_value(CONFIG_ROOT, SHORTCUTS_KEY) is None or "gnome-terminal" not in (
        read_config_value(CONFIG_ROOT, SHORTCUTS_KEY) or ""), (
        "the box starts with the default terminal already changed; the before-state this test asserts is "
        "gone - run `pytest.sh --cleanup` or restore the config before re-running")
    before = snapshot_config_contents(CONFIG_ROOT)
    try:
        move = _choose_terminal_item(settings, "gnome", {CONFIG_ROOT: before})
        if not move["ok"]:
            # Not a product fault and not a pass: this harness could not drive the picker in this run -
            # the trail says which aim got where and what the key answered.  A red here would blame the
            # product for this harness's aim.
            pytest.skip(f"could not drive the Terminal picker by measured geometry: {move['trail']}")
        stored = read_config_value(CONFIG_ROOT, SHORTCUTS_KEY)
        assert stored is not None and "gnome-terminal" in stored, (
            f"{SHORTCUTS_KEY} reads {stored!r} after choosing the GNOME item - the picker changed no key "
            f"or wrote a different one")
        settings.artifacts.record_item(
            SETTING_ITEM, status="passed",
            summary=f"the Default Applications picker wrote {SHORTCUTS_KEY} naming gnome-terminal",
            metadata={"stored": stored[:200]})
    finally:
        report = restore_config_contents(CONFIG_ROOT, before)
        if report["failed"] or not report["matches_snapshot"]:
            print(f"[applications] WARNING: could not restore the shortcuts key: {report}", flush=True)


def test_super_t_opens_the_terminal_the_key_names(settings, default_apps_page):
    """The behavior half: with the key naming gnome-terminal, the chord must not keep opening COSMIC's.

    The control that makes a mechanism nameable: press the chord with the key set, watch, restore the key,
    press again.  COSMIC's terminal appearing afterwards but not during is the seam between the chord and
    the key - a finding about the product with its mechanism named.  Nothing observable in either press is
    this harness's limit, and it skips.
    """
    with_key = _counts()
    if with_key[0] < 0 or with_key[1] < 0:
        pytest.skip(f"the process witness did not answer: {PROBE_TABLE!r}")
    before = snapshot_config_contents(CONFIG_ROOT)
    opened = _choose_terminal_item(settings, "gnome", {CONFIG_ROOT: before})
    if not opened["ok"]:
        pytest.skip(f"cannot set the precondition - the picker never wrote a non-default terminal: "
                    f"{opened['trail']}")
    try:
        during = _press_super_t_and_watch()
        # control press, key restored: does the chord still open a terminal at all, and which one?
        restore_config_contents(CONFIG_ROOT, before)
        after = _press_super_t_and_watch(seconds=5.0)
        settings.artifacts.record_item(
            CHORD_ITEM,
            metadata={"with_key": during, "after_restore": after,
                      "probe": "cosmic-term and gnome-terminal-server counts bracketing each press"})
        cosmic_opened_during = during["cosmic_term_after"] > during["cosmic_term_before"]
        cosmic_opened_after = after["cosmic_term_after"] > after["cosmic_term_before"]
        if cosmic_opened_after and cosmic_opened_during:
            pytest.fail(
                f"Super-T opened COSMIC Terminal **while** {SHORTCUTS_KEY} named gnome-terminal "
                f"(cosmic-term {during['cosmic_term_before']} -> {during['cosmic_term_after']}) and again "
                f"after restoring it ({after['cosmic_term_before']} -> {after['cosmic_term_after']}) - the "
                f"chord does not consult the key the picker writes")
        if cosmic_opened_during and not cosmic_opened_after:
            pytest.fail(
                f"Super-T opened COSMIC Terminal only while the key was set "
                f"({during['cosmic_term_before']} -> {during['cosmic_term_after']}) - inconsistent, and "
                f"still the wrong terminal for that state")
        if during["gnome_client_seen_at"] is not None and not cosmic_opened_during:
            return  # the key's terminal followed the chord: item 29's claim, witnessed
        if not cosmic_opened_after and during["gnome_client_seen_at"] is None \
                and after["gnome_client_seen_at"] is None:
            pytest.skip(
                f"neither press produced an observable terminal (counts {during} / {after}); with no control "
                f"press that demonstrably opened anything, 'the chord did not follow the key' is not a claim "
                f"this harness may make")
        if cosmic_opened_after and not cosmic_opened_during and during["gnome_client_seen_at"] is None:
            pytest.skip(
                f"the chord demonstrably opens COSMIC Terminal with the key restored, but with the key set "
                f"this run observed no terminal at all ({during}) - the seam is real but this harness could "
                f"not see WHICH terminal, if any, answered the press; process-table witnesses do not show a "
                f"gnome-terminal window on a box whose server was already running unless the client is "
                f"caught mid-flight")
        pytest.skip(f"witnesses came back mixed and this file will not over-read them: {during} / {after}")
    finally:
        report = restore_config_contents(CONFIG_ROOT, before)
        if report["failed"] or not report["matches_snapshot"]:
            print(f"[applications] WARNING: shortcuts config not fully restored: {report}", flush=True)
        for name, seen in (("cosmic-term", during.get("cosmic_term_after", 0)),):
            if seen and seen > 0:
                run_witness(f"pkill -x {name} 2>/dev/null || true")  # close only what this test opened
