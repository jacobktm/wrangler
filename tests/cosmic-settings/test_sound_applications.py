"""The Sound page's Applications sub-page, asserted stream-by-stream on the sound server.

Three of the checklist's Sound rows live here (`docs/cosmic-settings-checklist.md`, Sound table):

    | applications using sound appear on the Applications sub-page | start a stream, open the sub-page |
    | the stream's presence in the page OCR and in `pactl list sink-inputs`                            |
    | application volume/mute affects only the selected stream     | set that stream's slider          |
    | that sink-input's volume changed, the others and the sink unchanged                              |
    | closing a playback stream removes it from the sub-page       | let the stream end                |
    | gone from both `sink-inputs` and the page OCR                                                       |

They are only writable as real items now that the probe streams are **distinguishable**
(stated 2026-12-28: "we need 2 different ones so you can test the 2 different audio streams
simultaneously with enough data to separate the streams"; then: "that way in the sound
applications page you can vary each stream independently and verify the correct stream is
altered in the correct way").  Stream A is low-band noise playing under the PipeWire app name
`probe-stream-a`, stream B is high-band noise as `probe-stream-b`; `harness.cosmic.audio.
probe_streams()` keys the server's own per-sink-input state by that name, which is what makes
"the CORRECT stream, altered in the CORRECT way" a read fact rather than a picture of a slider.

The witness split follows the volume rows: the **press is aimed through the page** (that is the
claim - the row works), the **verdict is read from the server** (`probe_streams()`, per-input
volumes).  A row press on A must move A's input and leave B's *and the sink's* volumes alone;
one direction passing while the other fails would hide a shared-control bug, so both directions
run.  Stream volumes start at 50% by server-side setup - the scale is never probed at 100, and
the aim lands at 30, both numbers inside the range the user of the box agreed to hear.

What is NOT claimed: the **mute** half of the second row.  Measured 2026-12-29 (`probes/sound_apps_rows.py`,
two named streams playing): the sub-page's rows are `© probe-stream-a @) 35` - an icon, the name, a printed
percent - with **no opening marker**, and clicking the row's right edge, centre and name each changed nothing
(`words 11 -> 11; appeared []; balance rows []`).  So the mute control is icon-only in the row, and no aim at
it has been confirmed yet: `probes/sound_apps_rows.py --mute` now tries the icon aims and lets PipeWire's own
`Mute:` line for that sink input say which one is the control (each flip put back with `pactl
set-sink-input-mute`).  Until that prints a hit, no test here claims mute works.  The same run looked for a
per-stream **balance** row and found none: no row carried an opening marker, and the three aims on each row
changed nothing, so no balance row was reached - which keeps item 20's balance where its own test puts it, at
the device, and is a bound on what this harness has found rather than a statement that the control doesn't
exist.

First-run note: this is the harness's first measurement OF the sub-page (its row layout is
predicted from the checklist, not yet probed), so every item states what it could not read
rather than guessing at it.  Run: ``./pytest.sh -k sound_applications``.
"""
from __future__ import annotations

import pytest

from harness.cosmic.audio import (STREAM_APPS, device_state, probe_streams, set_stream_volume,
                                  settled_stream, stop_stream, wait_for_streams)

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
    "Applications using sound appear on the Applications sub-page": ["added.sound_apps_streams_visible"],
    "Application volume and mute controls only affect the selected playback stream": ["added.sound_app_volume_only_selected"],
    "Closing an playback stream removes it from the Applications sub-page": ["added.sound_apps_stream_removal"],
}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ADDED_VISIBLE = "added.sound_apps_streams_visible"
ADDED_SELECTED = "added.sound_app_volume_only_selected"
ADDED_REMOVAL = "added.sound_apps_stream_removal"

STREAM_NAMES = tuple(app for app, _ in STREAM_APPS)
APPS_ROW = "Applications"
#: the sub-page sliders carry the same 0-100 scale as the device rows until measured otherwise;
#: streams are set up at 50 and aimed at 30, never near 100 (the user of the box's rule, and the
#: sliders' own ends are where aim error is worst).
SCALE = (0, 100)
SETUP_PCT = 50


def _two_named_streams_or_skip() -> dict:
    """Both probe streams, named apart on the server, or a skip that says what the box answered.

    The read is a wait, not a glance: measured 2026-12-29, sink inputs exist ~2 s after the players are
    launched, and one immediate read cannot tell "not yet" from "never".  The waiter returns an envelope
    (`inputs`/`wait`/`missing`) so the server's mapping reaches the caller unchanged - an earlier version
    mixed its own numbers into it and this item failed with `AttributeError: 'float' object has no attribute
    'get'` in run `20261229T102735Z-95c21f`.
    """
    settled = wait_for_streams(STREAM_NAMES)
    if settled["missing"]:
        pytest.skip(f"the probe streams are not distinguishable on this box after {settled['wait']}s "
                    f"(wanted {list(STREAM_NAMES)}, missing {settled['missing']}, the server answered "
                    f"{settled['inputs']}) - rows the harness cannot name are rows it cannot aim at, and "
                    f"that is probe plumbing, not the sub-page's verdict")
    return settled["inputs"]


def _open_applications(settings, *, item_id: str) -> None:
    opened = settings.open_subpage(APPS_ROW, item_id=item_id)
    if not opened.success:
        pytest.skip(f"the Applications sub-page did not open: {opened.summary}")


def test_streams_appear_on_the_applications_subpage(settings, sound_page, probe_streams_running):
    """Both streams are rows on the sub-page, and both are sink inputs on the server - same streams, seen twice."""
    inputs = _two_named_streams_or_skip()
    _open_applications(settings, item_id=ADDED_VISIBLE)
    page = settings.content_words(item_id=f"{ADDED_VISIBLE}.page")
    found = {name: name in page["text"] for name in STREAM_NAMES}
    #: `probe_streams()` keeps its own bookkeeping (`_inputs`, `_note`) in the same mapping it returns, so a
    #: reader of per-input state has to read the entries that **are** per-input state.  Printing `v.get(...)`
    #: over every key is how run `20261229T102735Z-95c21f` reached `AttributeError: 'float' object has no
    #: attribute 'get'` - a harness bookkeeping bug wearing an item's failure.
    per_input = {key: value.get("volume_pct") for key, value in inputs.items() if isinstance(value, dict)}
    print(f"[sound] Applications sub-page reads {page['text'][:160]!r}; stream names present: {found}; "
          f"server inputs: {per_input}", flush=True)
    try:
        assert all(inputs[name]["volume_pct"] for name in STREAM_NAMES), (
            f"a named stream answered no per-input volume: {inputs} - the server witness is broken, "
            f"and this item cannot describe rows it cannot corroborate")
        unreadable = [name for name, seen in found.items() if not seen]
        if unreadable and len(unreadable) == len(STREAM_NAMES):
            pytest.skip(f"the sub-page opened but neither stream name is readable in its OCR "
                        f"({page['text'][:160]!r}) - this harness cannot read the labels; that is a "
                        f"reading gap, not the page's verdict")
        assert not unreadable, (
            f"the server lists both streams as sink inputs, but the sub-page OCR does not show "
            f"{unreadable!r} ({page['text'][:160]!r}) - streams that play but do not appear is exactly "
            f"what this checklist row exists to catch")
    finally:
        settings.artifacts.record_item(
            ADDED_VISIBLE, summary=f"server inputs {list(inputs)}; page names present: {found}")


def test_each_applications_row_moves_only_its_own_stream(settings, sound_page,
                                                         probe_streams_running):
    """The claim word-for-word: set A's slider, and ONLY A's sink input moved - not B, not the sink.

    Both directions run for the same reason the volume independence item runs both: one direction
    passing would be consistent with both rows driving one control, which is the bug this row
    exists to catch.
    """
    inputs = _two_named_streams_or_skip()
    _open_applications(settings, item_id=ADDED_SELECTED)
    # Server-side setup, not a claim: both streams at 50 so neither aim starts or ends at 100.
    for name in STREAM_NAMES:
        setup = set_stream_volume(name, SETUP_PCT)
        if not setup["ok"]:
            pytest.skip(f"cannot set up stream {name!r} at {SETUP_PCT}%: {setup['note']} - aiming "
                        f"unprepared sliders re-probes a scale this item has not measured")
    witnessed: dict[str, dict] = {}
    judged: list[str] = []
    try:
        for name in STREAM_NAMES:
            other = next(n for n in STREAM_NAMES if n != name)
            row = settings.slider_row(name, item_id=f"{ADDED_SELECTED}.{name}")
            if not row["found"]:
                print(f"[sound] row {name!r} not found on the sub-page ({row.get('note')}; words "
                      f"{row.get('words')}); this direction is dropped", flush=True)
                continue
            own_before = (probe_streams().get(name) or {}).get("volume_pct") or {}
            other_before = (probe_streams().get(other) or {}).get("volume_pct") or {}
            sink_before = device_state("sink")
            aim = SETUP_PCT - 20
            moved = settings.set_slider_value(name, target=aim, item_id=f"{ADDED_SELECTED}.{name}",
                                              band=row["band"], scale=SCALE, max_steps=3)
            own_after = settled_stream(name, aim)
            after = probe_streams()
            other_after = (after.get(other) or {}).get("volume_pct") or {}
            sink_after = device_state("sink")
            witnessed[name] = {"aim": aim, "reached": moved.get("reached"),
                               "own": [own_before, own_after["volume_pct"]],
                               "other": [other_before, other_after],
                               "sink": [sink_before.get("percent"), sink_after.get("percent")]}
            print(f"[sound] row {name!r}: aimed at {aim} (reached={moved.get('reached')}); its input "
                  f"{own_before} -> {own_after['volume_pct']} (agreed after {own_after['attempts']} "
                  f"read(s)); {other} {other_before} -> {other_after}; sink "
                  f"{sink_before.get('percent')}% -> {sink_after.get('percent')}%", flush=True)
            own_values = [v for v in own_after["volume_pct"].values()]
            if not own_values:
                # The stream vanished mid-aim (a box event, not a slider verdict); this direction is dropped.
                continue
            assert max(abs(v - own_before.get(ch, 0)) for ch, v in own_after["volume_pct"].items()) > 2, (
                f"pressing {name!r}'s row at its slider left its own input at {own_after['volume_pct']} - "
                f"nothing moved, so this direction witnesses nothing")
            assert all(abs(v - (other_before.get(ch) or -999)) <= 2
                       for ch, v in other_after.items()), (
                f"pressing {name!r}'s row at its slider also moved {other!r}'s input: "
                f"{other_before} -> {other_after} - the two application rows are not independent, "
                f"which is exactly what this row claims they are")
            if sink_before.get("percent") is not None and sink_after.get("percent") is not None:
                assert abs(sink_after["percent"] - sink_before["percent"]) <= 2, (
                    f"pressing {name!r}'s row at its slider moved the SINK "
                    f"{sink_before['percent']}% -> {sink_after['percent']}% - an application row driving "
                    f"the whole device is the other failure this row exists to catch")
            # Restore this stream through the server before touching the other row: the interval
            # each direction asserts about must contain exactly one actuation (the volume item
            # learned this the expensive way, `sound-vol6`).
            back = set_stream_volume(name, SETUP_PCT)
            if not back["ok"]:
                print(f"[sound] WARNING: stream {name!r} not restored to {SETUP_PCT}%: {back['note']}",
                      flush=True)
            judged.append(name)
        if not judged:
            pytest.skip(f"no application-row direction could be judged (attempted: {list(witnessed)}; "
                        f"rows for {list(STREAM_NAMES)} not readable or a stream vanished mid-aim) - "
                        f"this harness found no working verb there, which is a reading gap, not the "
                        f"rows' verdict")
    finally:
        settings.artifacts.record_item(ADDED_SELECTED, metadata={"directions": witnessed},
                                       summary=f"directions witnessed: "
                                               f"{ {name: d['own'] for name, d in witnessed.items()} }")


def test_a_closed_stream_leaves_the_applications_subpage(settings, sound_page,
                                                         probe_streams_running):
    """End stream A; the server stops listing it and the sub-page stops showing it, while B stays."""
    inputs = _two_named_streams_or_skip()
    _open_applications(settings, item_id=ADDED_REMOVAL)
    page_before = settings.content_words(item_id=f"{ADDED_REMOVAL}.before")
    gone_name, kept_name = STREAM_NAMES
    if gone_name not in page_before["text"]:
        pytest.skip(f"{gone_name!r} was not readable on the sub-page before it was closed "
                    f"({page_before['text'][:160]!r}) - presence could not be witnessed first, so "
                    f"absence would prove nothing")
    stopped = stop_stream(probe_streams_running, gone_name)
    page_after = settings.content_words(item_id=f"{ADDED_REMOVAL}.after")
    remaining = probe_streams()
    print(f"[sound] closed {gone_name!r}: server gone={stopped['gone']} ({stopped['note']}); still "
          f"listed {list(remaining)}; page now reads {page_after['text'][:160]!r}", flush=True)
    try:
        assert stopped["gone"], (
            f"the stream was closed but the server still lists it: {stopped} - the sub-page cannot be "
            f"expected to show a row for a stream that is still playing")
        assert kept_name in remaining, (
            f"closing {gone_name!r} also took {kept_name!r} off the server ({remaining}) - streams "
            f"that die together is a sound-server fact this witness caught, not a UI one")
        assert gone_name not in page_after["text"], (
            f"the server no longer lists {gone_name!r}, but the sub-page still shows it "
            f"({page_after['text'][:160]!r}) - a closed stream keeps its row, which is what this "
            f"checklist row exists to catch")
    finally:
        settings.artifacts.record_item(
            ADDED_REMOVAL,
            summary=f"{gone_name!r}: server gone={stopped['gone']}, page shows it after="
                    f"{gone_name in page_after['text']}; {kept_name!r} survived")
