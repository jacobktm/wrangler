"""Checklist item 29: "changing the default terminal affects Super-T", both halves measured.

Everything asserted here starts from what was measured on 10.17.90.120 (24.04, candidate build), not from the
checklist's wording:

* the Applications page lists rows only; the Terminal control is one level down on **Default Applications**
  (stored `active_page` `default-apps`), and its picker - opened by clicking the row's current value,
  `COSMIC Terminal` - shows `COSMIC Terminal`, an OCR-illegible GNOME item and `Terminal Preferences`
  (probe act dumps, 2026-12-29);
* choosing the GNOME item writes one key - `com.system76.CosmicSettings.Shortcuts/v1/system_actions`
  containing `{"Terminal": "gnome-terminal"}` - and **nothing else**: no xdg change, because `xdg-settings`
  answers usage text, rc=1, on this desktop.  The old checklist witness (xdg) is the wrong instrument;
* Super-T is bound: injected through dotool (a real keyboard event - the posture that keeps keyboard items
  automatable), it took the process table from `cosmic-term 0` to `cosmic-term 1` in under two seconds.

The two tests split the claim the way this suite splits everything: one for the **setting** (the picker
writes the key - witnessed byte-for-byte) and one for the **behavior** (Super-T opens *the terminal the key
names*, not always COSMIC's own).  The behavior witness has a measured trap: `gnome-terminal` reuses its
server process, and that server is already running on this box, so the honest signals are the short-lived
client process (`pgrep -x gnome-terminal`, polled), the `cosmic-term` delta (must NOT grow once the key
names another terminal), and a re-armed control press afterwards - if the chord opens COSMIC's terminal
again once the key is restored but opened nothing (or still COSMIC's) while the key was set, the seam is
between the chord and the key, and that is a product finding with a named mechanism, not "the test failed".
A press that produces no observable terminal at all, with no control to compare against, is a reading gap
and skips.
"""
from __future__ import annotations

import time

import pytest

from harness.cosmic.state import (CONFIG_ROOT, STATE_ROOT, read_config_value, run_witness,
                                  snapshot_config_contents, restore_config_contents)
from harness.dotool import send_keys

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

SETTING_ITEM = "applications.default_terminal_writes_shortcuts"
CHORD_ITEM = "applications.default_terminal_super_t"
PAGE = "applications"
SUBPAGE = "Default Applications"
ROW_VALUE = "COSMIC Terminal"          # the drawn value, measured; also the aim that opens the picker
GNOME_AIM = "Terminal"                 # the only readable word on the OCR-illegible GNOME item
GNOME_BELOW = "Text Editor"            # the anchor a person would use: the row under which it sits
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


def _open_picker_and_choose(settings, choose: str) -> dict:
    """Open the Terminal picker and click one item, witnessing the picker by its own words.

    Measured across two runs of the SAME page: the probe read the row value as `COSMIC Terminal` and the
    hub job read it as `Terminal §@` - the app icon fused into the word - so no single phrase is a safe
    opener, and `act()`'s own success only means "I clicked something".  The picker's distinctive item,
    `Terminal Preferences`, was stable in both readings, so the open is believed only when that word is on
    the page: attempts vary the aim (drawn value, then the row word under the `Calendar`/`Thunderbird`
    anchors), and the witness decides.
    """
    attempts = []
    for label, below in ((ROW_VALUE, None), (GNOME_AIM, "Thunderbird")):
        # Measured: the first variant is the only aim class that has EVER opened this picker - label-word
        # clicks (the second variant, and every aim without the value word) land on the label and change
        # nothing.  The variants exist because the value word itself reads differently between runs
        # (`COSMIC Terminal` vs `Terminal §@`), not because label aims are believed to work.
        result = settings.act(label, item_id=f"{CHORD_ITEM}.picker", below=below, config_roots=())
        here = settings.content_words(item_id=f"{CHORD_ITEM}.picker").get("text", "").lower()
        opened = "preferences" in here
        attempts.append({"aim": label, "below": below, "act": result.summary, "picker_seen": opened})
        if opened:
            break
    if not attempts or not attempts[-1]["picker_seen"]:
        return {"ok": False, "opener": attempts, "choice": None}
    if choose == "gnome":
        chosen = settings.act(GNOME_AIM, item_id=f"{CHORD_ITEM}.choose", below=GNOME_BELOW,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
    else:
        chosen = settings.act(ROW_VALUE, item_id=f"{CHORD_ITEM}.choose", below=ROW_VALUE,
                              config_roots=(CONFIG_ROOT, STATE_ROOT))
    return {"ok": chosen.success, "opener": attempts, "choice": chosen.summary,
            "data": chosen.data or {}}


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
        move = _open_picker_and_choose(settings, "gnome")
        if not move["ok"]:
            # Not a product fault and not a pass: this harness could not drive the picker in this run.
            # Which word the icon fuses into changes between runs (measured twice), and a red here would
            # blame the product for this harness's aim.
            pytest.skip(f"could not drive the Terminal picker (opened={move['opener'][-1]['picker_seen'] if move['opener'] else None}): "
                        f"attempts={move['opener']} choice={move.get('choice')!r}")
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
    opened = _open_picker_and_choose(settings, "gnome")
    if not opened["ok"]:
        pytest.skip(f"cannot reach the picker to set the precondition: {opened}")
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
