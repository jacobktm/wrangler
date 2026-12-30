#!/usr/bin/env python3
"""Where is the Wi-Fi switch on the Network & wireless page, and what does the box do when it is pressed?

Checklist item 1 is ``Able to disconnect from and connect to a network.``, and the person driving the boxes asked for
two more things the page has to do for that line to mean anything: the radio switched off and back on, and a network
forgotten and joined again.  The second is covered by ``tests/cosmic-settings/test_network_disconnect_rejoin.py``.
The first has never been measured at all, and a test written without these answers would be a guess about coordinates:

1. **Where the control is.**  The card is reached at ``active_page='wifi'``, but the switch that turns the radio off is
   not known to be on that page: the sidebar page's row reads ``Wi-Fi Connected >``, which is a navigation row, and a
   navigation row has no toggle.  So the probe reads both pages, lists every toggle shape ``harness.cosmic.rows``
   recognises (the geometry rule, not OCR's spelling of a picture), and pairs each with the word beside it.  Whatever it
   finds, that is what the test will click.
2. **Whether the press moves the radio, according to the box.**  ``nmcli radio wifi`` and ``rfkill list wifi`` are read
   *after* the page's switch is pressed, never instead of it.  That is the difference between testing a GUI and testing
   a command line: the CLI here validates what the switch did, and no CLI call in this file can switch a radio.
   Measured on 2026-12-30, and the reason the permission check below is not a formality: NetworkManager answers
   ``enable-disable-wifi no`` to an ssh caller and ``yes`` in the ``systemd-run --user`` tree the app is started in.
3. **How long the list takes to come back.**  Reported by the person driving the box on 2026-12-30: after the radio is
   switched back on, ``Visible networks`` stays empty for a few seconds and then fills.  The probe times that from the
   second press, reading the page on a fixed interval, and prints the seconds - so the test waits that long instead of
   calling an unfilled list "the product shows nothing".
4. **How fast it moves while filling.**  Also reported, and measured before on ``probes/network_rows.py``: the list is
   sorted by signal, the scan returned 11 BSSIDs on one call and 8 on the next, and a row is therefore a position that
   goes stale.  During the fill the probe compares consecutive reads row by row and prints the pixel drift, which is
   the number that says whether the 2 s aim budget in ``network_page.AIM_BUDGET_S`` is the right budget.
5. **What the card says while the radio is off.**  Read, not assumed: whether the ``Visible networks`` heading is still
   drawn, whether any rows are, and what words are on the page instead.  Three readings are possible - heading with
   rows, heading with no rows, no heading at all - and they mean different things, so they are recorded separately.

Nothing here scans.  There is no ``--rescan`` and no ``nmcli wifi rescan`` in this file: the product under test is a
settings window, and a harness scanning the air in the background changes the list it is trying to read.  The CLI is
used for three things only - asking the state questions above, validating that the GUI's press had the effect claimed,
and putting the box back if it did not.

Run: ``.venv/bin/python probes/wifi_radio_switch.py`` to answer question 1 and nothing else (reads, and clicks no
switch).  Add ``--cycle`` to answer 2-5, which needs ``RUN_DESTRUCTIVE_TESTS=1`` and, on these boxes whose only route
is the radio being switched, ``GUI_TESTING_ALLOW_WLAN_ONLY=1``.  ``--out DIR`` sets the bundle root.

| verdict | meaning |
| --- | --- |
| `switch found on <page>` | the toggle shape and the word it is paired with, with the aim |
| `no switch shape on the page` | the page draws no toggle: the control may be elsewhere, which is a gap in this probe |
| `radio off in Ns, on in Ns, list filled in Ns` | the switch works, and the two timings the test has to allow |
| `list drifted N px in Ms` | how stale an aim goes while the list fills |
| `refused: ...` | the run is not allowed to cut the box's only route, or the daemon would not let the app act |
| `page not reached` | Settings or the card did not open: this probe's limit, not the product's |
"""
import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import shlex  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic import network  # noqa: E402
from harness.cosmic.network import radio_state, wait_for_radio  # noqa: E402
from harness.cosmic.reach import ALLOW_WLAN_ONLY, may_cut_the_only_uplink, reachability  # noqa: E402
from harness.cosmic.rows import (  # noqa: E402
    content_box,
    switch_aim_for,
    switch_shapes,
    toggle_aim_for,
    toggle_pills,
    toggle_state_at,
)
from harness.cosmic.state import STATE_ROOT, active_page, run_witness, snapshot_config_contents  # noqa: E402
from harness.gui.ocr import OcrUnavailable, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow, network_page  # noqa: E402

ITEM = "network.wifi_switch"
#: How long the card is given to fill in after the radio comes back, and how far apart those reads are.  The wait is
#: generous because the report is the *measured* number, not the budget: an unfilled list at 60 s is a finding, an
#: unfilled list at 4 s is a card that is still working.
POPULATE_BUDGET_S = 45.0
POPULATE_READ_INTERVAL_S = 2.0
#: How many reads the fill watch takes once the list has appeared, so the reordering the boxes report has something to
#: be measured across instead of one lucky read.
MIN_FILL_READS = 3
#: Consecutive reads closer than this cannot tell a reordered list from the same list read twice.
DRIFT_MIN_INTERVAL_S = 0.5


def preflight(ssid: str = "") -> dict:
    """Everything that has to be true before a switch is pressed, each question asked of the box.

    None of these are assumptions about the lab.  A radio that is hard blocked, a daemon that would refuse the app, or
    a box with no second route are all reasons not to press, and each says which.
    """
    report = {}
    report["detached"] = network.detached()
    report["permissions"] = network.caller_permissions()
    report["radio"] = radio_state()
    report["devices"] = network.device_states()
    report["routes"] = network.uplink()
    report["active"] = network.current_active_ssids()

    reasons = []
    if not report["permissions"]["readable"]:
        reasons.append(f"NetworkManager would not say what an app may do: {report['permissions']['note']}")
    elif not report["permissions"]["radio_allowed"]:
        reasons.append(f"NetworkManager answers {report['permissions']['radio']!r} for {network.RADIO_PERMISSION} in "
                       "the tree the app starts in: the page's switch would be refused, so pressing it measures "
                       "polkit rather than the control")
    if report["radio"]["hard_blocked"]:
        reasons.append("the radio is hard blocked: no software switch can turn it on, so the cycle cannot be completed")
    if not report["radio"]["readable"]:
        reasons.append(f"the radio's state cannot be read: {report['radio']['note']}")
    allowed = os.environ.get(ALLOW_WLAN_ONLY, "").strip().lower() in ("1", "true", "yes")
    may, why = may_cut_the_only_uplink(active=network.active_now(ssid), others=reachability()["others"],
                                       destructive=True, allowed=allowed)
    report["uplink_allow"] = {"allowed": may, "why": why}
    if not may:
        reasons.append(why)
    report["refusal_reasons"] = reasons
    return report


def toggle_shapes(workflow, *, step: str) -> dict:
    """Every toggle shape on the page being looked at, and the word each one belongs to.

    Read-only: this answers where the control is without touching it.  Both spellings of the pairing are reported -
    the raw shapes, and what ``switch_aim_for`` makes of the label ``Wi-Fi`` - because if the two disagree the
    disagreement is the interesting part.
    """
    frame, _ = workflow._shoot(ITEM, "detect", step)
    if frame is None or not workflow.window:
        return {"readable": False, "note": "no frame or no window", "shapes": [], "aim": None}
    box = content_box(workflow.window)
    try:
        words = words_in_region(frame, box)
    except OcrUnavailable as error:
        return {"readable": False, "note": f"cannot read the page: {error}", "shapes": [], "aim": None}
    shapes = switch_shapes(box, words)
    aim, pairing = switch_aim_for(box, words, network_page.WIFI_CARD_LABEL)
    #: The pixel rule, which is the one that works here: on this card tesseract reads no word at all where the toggle
    #: is, so the word-based rule above reports "no switch on the page" while the frame plainly shows one.  Both are
    #: reported so the difference between the two rules stays visible.
    pills = toggle_pills(frame, box)
    pixel_aim, pixel_pairing = toggle_aim_for(frame, words, network_page.WIFI_CARD_LABEL, box=box)
    rows = network_page._group(words)
    blank, blank_note = network_page.list_is_blank(rows)
    return {"readable": True, "active_page": active_page(), "box": box, "words": len(words), "rows": len(rows),
            "shapes": shapes, "aim": pixel_aim or aim, "pairing": pixel_pairing,
            "word_rule": {"aim": aim, "note": pairing},
            "pixel_pills": pills,
            "blank": blank, "blank_note": blank_note,
            "headings": [row["text"] for row in rows
                         if any(word in row["text"].lower() for word in network_page.NETWORK_SCAN_WORDS)],
            "text": " ".join(word.word for word in words)[:600]}


def cycle(workflow, aim: list[int], *, history: list[dict]) -> dict:
    """Press the switch twice, and let the box say what happened between the presses.

    The press is the claim; ``wait_for_radio``, the drawn state of the switch and the card reads are the witnesses.
    Between them, nothing here makes the radio do anything.
    """
    report: dict = {"presses": []}
    before = radio_state()
    report["radio_before"] = before
    if not before["enabled"]:
        report["note"] = "the radio is already off before anything was pressed, so this page is not showing an on switch"
        return report

    #: What the control itself is drawn as, before anything is touched.  Measured on this card: an accent-filled pill
    #: `[3280, 315, 42, 24]` with the radio on.
    report["switch_before"] = switch_state(workflow, aim, step="switch-before")

    #: Off.  One press, aimed at the shape that was found, then read the state until it changes - and read the page,
    #: because what the card draws with the radio off is a fact the test has to expect.
    pressed_at = time.monotonic()
    pressed = workflow.click_at(aim, item_id=f"{ITEM}.off")
    report["presses"].append({"want": False, "aim": aim, "success": bool(pressed.success),
                              "summary": pressed.summary})
    off = wait_for_radio(False, press_at=pressed_at)
    report["radio_off"] = {key: off[key] for key in ("reached", "elapsed_s", "since_press_s", "reads", "note")}
    report["switch_after_off"] = switch_state(workflow, aim, step="switch-after-off")
    with_radio_off = page_state(workflow, step="radio-off")
    report["page_with_radio_off"] = with_radio_off

    #: On.  Same aim: the switch stays where it was, unlike a network row.
    pressed_at = time.monotonic()
    pressed = workflow.click_at(aim, item_id=f"{ITEM}.on")
    report["presses"].append({"want": True, "aim": aim, "success": bool(pressed.success),
                              "summary": pressed.summary})
    on = wait_for_radio(True, press_at=pressed_at)
    report["radio_on"] = {key: on[key] for key in ("reached", "elapsed_s", "since_press_s", "reads", "note")}
    report["switch_after_on"] = switch_state(workflow, aim, step="switch-after-on")
    if not on["reached"]:
        report["note"] = (f"the radio never came back on after the second press ({on['note']}): the box may need "
                          "someone at its screen, and no CLI in this probe would have proved the switch works")
        return report

    #: The fill is timed from the press that turned the radio back on, because that is the moment a person watching the
    #: screen would start counting.
    fill = watch_for_fill(workflow, started=pressed_at, history=history)
    report["list_fills"] = fill
    #: And the layout once the card has settled: whether the `Visible networks` section is drawn now, when it was not
    #: drawn (or was) with the radio on and idle.  This is the same question the forget raised, asked of the switch
    #: instead, and asked by reading rather than by deleting a profile.
    report["layout_after_radio_on"] = card_layout(workflow, step="card-after-radio-on")
    return report


def switch_state(workflow, aim: list[int], *, step: str) -> dict:
    """What the switch is **drawn as**, read from the frame at a region around `aim`.

    This is the witness that the press reached the control: `wait_for_radio` proves NetworkManager changed, and this
    proves the page drew the change, which is the half a person at the screen sees.  The region is wider than the pill
    on purpose - the pill's own box moves by 7 px between the two states as its knob slides.
    """
    frame, _ = workflow._shoot(ITEM, "verify", step)
    if frame is None:
        return {"state": "unknown", "note": "no frame, so the switch's drawn state was not read"}
    region = [int(aim[0]) - 55, int(aim[1]) - 28, 110, 56]
    state, why = toggle_state_at(frame, region)
    return {"state": state, "note": why, "region": region}


def page_state(workflow, *, step: str) -> dict:
    """The card as one read: headings, network rows, the words on screen, and each row's y.

    The rows are kept as `text -> y-centre` so a later read can be compared with this one by **name**: the question is
    whether a network moved down the list, and matching rows by position would answer it with a tautology.
    """
    read = network_page.read_rows(workflow, item_id=ITEM)
    if not read.get("readable", True):
        return {"readable": False, "note": read.get("note", ""), "rows": 0, "network_rows": 0, "headings": [],
                "row_texts": {}}
    rows = read["rows"]
    network_rows = [row for row in rows if network_page._carries_action(row)]
    #: Both lists, named.  `known` is this box's saved profiles and `visible` is the card's scan, and the two are not
    #: interchangeable: a cycle test that waits for "a network row" is satisfied by a saved profile that was there the
    #: whole time, which is the mistake this split exists to prevent.
    known_state, known_note = network_page.list_state(rows, "known")
    visible_state, visible_note = network_page.list_state(rows, "visible")
    return {"readable": True, "rows": len(rows), "network_rows": len(network_rows),
            "headings": [row["text"] for row in rows
                         if any(word in row["text"].lower() for word in network_page.NETWORK_SCAN_WORDS)],
            "row_texts": {row["text"]: row["y"] for row in rows},
            "network_ys": {row["text"]: row["y"] for row in network_rows},
            "known_state": known_state, "known_note": known_note,
            "visible_state": visible_state, "visible_note": visible_note,
            "blank": network_page.list_is_blank(rows)[0], "text": read.get("text", "")[:400]}


def card_layout(workflow, *, step: str) -> dict:
    """Every row on the card in screen order, with its y and what kind of row it looks like.

    This is the layout the section rule will have to be written against, and it is not known in advance.  What has been
    read on this page so far: a `Wi-Fi` card header, a `Known networks` heading, and rows ending in `Connect` or
    `Connected` - while `Visible networks` has been read **absent** on one box and reported present on another after
    the known networks were forgotten.  Those two readings are the difference between an empty list and a list that is
    not drawn, and guessing which one a card is showing is exactly what a section rule must stop.

    The row kinds are the harness's guesses, and labelled as such: a heading carries one of the card's own words, a
    control row carries `Hidden` or `Add network`, and a network row ends in the word the card draws on a network.
    """
    read = network_page.read_rows(workflow, item_id=ITEM)
    if not read.get("readable", True):
        return {"readable": False, "note": read.get("note", ""), "rows": []}
    rows = sorted(read["rows"], key=lambda row: row["y"])
    #: The section rule, applied to the same read: each row filed under the heading above it, and each of the card's two
    #: lists named as `absent`, `blank` or `filled`.  Both are reported next to the raw rows so the grouping can be
    #: checked against the page rather than trusted.
    grouped = network_page.sections(rows)
    heading_y = {heading["y"]: heading["kind"] for heading in grouped["headings"]}
    section_y = {row["y"]: kind for kind, entries in grouped["lists"].items() for row in entries}
    listed = []
    for row in rows:
        text = row["text"]
        lowered = text.lower()
        kind = ("network" if network_page._carries_action(row)
                else "heading" if any(word in lowered for word in network_page.NETWORK_SCAN_WORDS)
                else "control" if "hidden" in lowered or "add network" in lowered else "other")
        listed.append({"text": text, "y": row["y"], "box": row.get("box"), "kind": kind,
                       "section": heading_y.get(row["y"]) or section_y.get(row["y"], "none")})
    return {"readable": True, "active_page": active_page(), "rows": listed,
            "counts": {kind: sum(1 for row in listed if row["kind"] == kind)
                       for kind in ("network", "heading", "control", "other")},
            "lists": {name: network_page.list_state(rows, name)[1] for name in ("known", "visible")},
            "sections": grouped["note"], "missing_headings": grouped["missing"]}


def known_against_visible(*, ssid: str = "") -> dict:
    """The saved profiles and the scan, side by side: the measurement behind "forgetting brings the list back".

    What is being checked, in the box's own answers and without touching anything: how many of the names on this box's
    air already have a saved profile.  If **all** of them do, a card that lists them under `Known networks` and draws
    no `Visible networks` section is behaving as if the visible list meant "networks I do not already have", which is
    the behaviour reported from the box on 2026-12-30.  If some names have no profile and the section is still absent,
    that reading is wrong and the absence needs another explanation.

    Profile names and SSIDs are not the same field, so both are read.  Measured on this box the same day:
    `nmcli -t -f NAME,SSID,TYPE connection show` **fails** - `SSID` is not a field of `connection show`, only of
    `dev wifi list` - and a parser that treated that error as empty output reported "0 saved profiles" on a box with
    one, which is the kind of wrong number that would have made the visible/known reading look like a product finding.
    So: names and types from one witness, and each wireless profile's SSID from its own setting.
    """
    answer = run_witness("nmcli -t -f NAME,TYPE connection show", timeout=30.0)
    saved = []
    for line in (answer.get("stdout") or "").splitlines():
        fields = [value.strip() for value in line.split(":")]
        if len(fields) == 2 and fields[1] in ("802-11-wireless", "802-11-wireless-lan"):
            ssid = run_witness(f"nmcli -g 802-11-wireless.ssid connection show {shlex.quote(fields[0])}", timeout=20.0)
            held = (ssid.get("stdout") or "").strip().splitlines()
            saved.append({"name": fields[0], "ssid": held[0] if held else fields[0],
                          "ssid_read": bool(held) and ssid.get("returncode") == 0})
    scanned = network.scan_ssids()
    unique = list(dict.fromkeys(scanned))
    saved_ssids = [entry["ssid"] for entry in saved]
    unknown = [name for name in unique if not any(network.same_name(name, held) for held in saved_ssids)]
    return {"readable": bool(answer.get("stdout")), "saved": saved, "saved_count": len(saved),
            "scanned_names": unique, "scanned_count": len(unique),
            "scanned_without_profile": unknown,
            "every_scan_name_is_saved": bool(unique) and not unknown,
            "wanted_saved": any(network.same_name(ssid, held) for held in saved_ssids) if ssid else None,
            "note": ("" if answer.get("stdout") else "the saved profiles could not be read, so the comparison did "
                                                     "not happen - which is not the same as having none")}


def watch_for_fill(workflow, *, started: float, history: list[dict]) -> dict:
    """Read the card after the radio comes back and time **its visible list**, not just any row.

    This is where the two things reported from the box get numbers: how long the card takes to draw its scan list after
    the radio returns, and how far a row moves while it does.  Reads are spaced, never rescans.

    The distinction matters and it is the reason this function changed.  An earlier version stopped at the first read
    that held **any** network row and reported "list filled in 1.1s" - on a card whose only row was the saved profile
    under `Known networks`, which had never left.  So the fill is now measured against the card's own scan section, and
    a page where that heading is never drawn is reported as `no visible-networks heading appeared`, which is a different
    statement from a list that stayed empty and a different one again from a list that filled.
    """
    reads: list[dict] = []
    filled_at = None
    heading_at = None
    while time.monotonic() - started < POPULATE_BUDGET_S:
        state = page_state(workflow, step=f"fill-{len(reads) + 1}")
        entry = {"elapsed_s": round(time.monotonic() - started, 1), **state}
        if reads:
            previous = reads[-1]
            if entry["readable"] and previous["readable"]:
                entry["drift_px"] = row_drift(previous, entry)
                entry["interval_s"] = round(entry["elapsed_s"] - previous["elapsed_s"], 1)
        reads.append(entry)
        history.append(entry)
        if entry["readable"]:
            if heading_at is None and entry["visible_state"] != "absent":
                heading_at = entry["elapsed_s"]
            if filled_at is None and entry["visible_state"] == "filled":
                filled_at = entry["elapsed_s"]
        moved = (f"drift={entry['drift_px']} over {entry['interval_s']}s" if "drift_px" in entry else "")
        print(f"  fill read {len(reads)} at +{entry['elapsed_s']}s: visible={entry.get('visible_state')} "
              f"known={entry.get('known_state')} rows={entry['network_rows']} {moved}".rstrip(), flush=True)
        if filled_at is not None and len(reads) >= MIN_FILL_READS:
            break
        time.sleep(POPULATE_READ_INTERVAL_S)
    movements = [read.get("drift_px") for read in reads if isinstance(read.get("drift_px"), dict)]
    comparable = len(reads) - 1
    return {"reads": len(reads),
            "visible_heading_after_s": heading_at, "filled_after_s": filled_at,
            "last_visible_state": reads[-1].get("visible_state") if reads else None,
            "last_visible_note": reads[-1].get("visible_note") if reads else "no read happened",
            "last_known_state": reads[-1].get("known_state") if reads else None,
            "drift_note": ("no drift is reported: " + (
                "the card could not be read twice" if comparable < 1
                else "no row was recognised in two reads in a row")) if not movements else "",
            "max_drift_px": max((value["max"] for value in movements), default=None),
            "rows_matched": sum(value.get("matched", 0) for value in movements),
            "reads_detail": reads}


def row_drift(previous: dict, current: dict) -> dict:
    """How far the rows moved between two reads, matching them by the words they read as.

    Rows are matched by text, not position, because the whole question is whether the position moved: a list sorted by
    signal puts a different network first every time the signal changes.
    """
    previous_rows, current_rows = previous.get("row_texts") or {}, current.get("row_texts") or {}
    if not previous_rows or not current_rows:
        #: `page_state` does not keep row texts; the caller that wants drift reads rows itself.  Reported rather than
        #: guessed, so a drift figure is never quietly a zero.
        return {"matched": 0, "max": None, "note": "row texts not kept between reads"}
    matched, largest = 0, 0
    for text, y in previous_rows.items():
        if text in current_rows:
            matched += 1
            largest = max(largest, abs(current_rows[text] - y))
    return {"matched": matched, "max": largest}


def leave_connected(*, ssid: str) -> dict:
    """Validate, with the box's own answers, that the cycle left it on the network it started on.

    A radio cycle needs no rejoin ladder when the switch works: NetworkManager brings a saved connection back by
    itself, which is the point of the wait.  If it does not come back, that is a finding about the page or the daemon,
    and it is said before anything is repaired.
    """
    connected = network.wait_until_connected(timeout=network.REJOIN_BUDGET_S)
    now = network.current_active_ssids()
    return {"connected": connected.get("connected"), "devices": connected.get("devices"),
            "active_ssids": now, "expected": ssid, "on_expected": ssid in now if ssid else None,
            "note": ("" if ssid and ssid in now else
                     f"the box is on {now or 'nothing'}, not the network it started on")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cycle", action="store_true",
                        help="press the switch off and back on.  Needs RUN_DESTRUCTIVE_TESTS=1 and, on a box whose "
                             "only route is the radio, GUI_TESTING_ALLOW_WLAN_ONLY=1.")
    parser.add_argument("--out", default="/tmp/probe-runs", help="bundle root (default /tmp/probe-runs)")
    args = parser.parse_args()

    artifacts = RunArtifacts.create(args.out, metadata={"probe": "wifi_radio_switch", "cycle": args.cycle})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)

    busy = run_witness("pgrep -af 'pytest|probes/'")
    others = [line for line in (busy.get("stdout") or "").splitlines()
              if "wifi_radio_switch.py" not in line and "pgrep" not in line]
    if others:
        print("VERDICT: page not reached - another driver is on this desktop:", flush=True)
        for line in others:
            print(f"  {line}", flush=True)
        artifacts.finalize(status="unknown")
        return 2

    configured = network.configured_network()
    state_before = snapshot_config_contents(STATE_ROOT)

    workflow.close_settings(item_id=ITEM)
    if not workflow.open_settings(item_id=ITEM).success:
        print("VERDICT: page not reached - Settings did not open", flush=True)
        artifacts.finalize(status="unknown")
        return 1

    #: Everything below is inside a `finally` that closes Settings, because a probe that crashes and leaves a window
    #: open leaves the desktop claimed for the next driver.  The first run of this probe did exactly that: a KeyError
    #: ended it mid-page and Settings stayed up.  The close's own answer is printed, because a `finally` that calls
    #: close and ignores its verdict is how a second run of this probe left a window alive anyway - Alt+F4 goes to
    #: whatever has focus, and with the radio cycling the focus is not guaranteed to be the settings window.
    try:
        return measure(workflow, artifacts, args, configured, state_before)
    finally:
        closed = workflow.close_settings(item_id=ITEM)
        print(f"settings closed: {closed.summary}", flush=True)
        if closed.metadata.get("process_alive"):
            print("  the window is still alive: this probe is not claiming the desktop is free for the next driver",
                  flush=True)


def measure(workflow, artifacts, args, configured: dict, state_before: dict) -> int:
    """The measurements themselves, with Settings open and guaranteed to be closed afterwards."""
    #: Question 1, with nothing pressed: the sidebar page and the card, each read for toggle shapes.
    walked = workflow.go_to_page("network", item_id=ITEM)
    print(f"network page: {walked.summary} active_page={active_page()!r}", flush=True)
    sidebar = toggle_shapes(workflow, step="sidebar-page")
    print(f"  sidebar: {len(sidebar['shapes'])} word-rule shape(s), {len(sidebar['pixel_pills'])} pixel pill(s); "
          f"{sidebar['pairing']}", flush=True)

    card = network_page.open_wifi_page(workflow, item_id=ITEM)
    print(f"wifi card: {card.summary}", flush=True)
    on_card = toggle_shapes(workflow, step="wifi-card")
    print(f"  card: {len(on_card['shapes'])} word-rule shape(s), {len(on_card['pixel_pills'])} pixel pill(s); "
          f"{on_card['pairing']}", flush=True)
    print(f"  card headings={on_card['headings']} blank={on_card['blank']} ({on_card['blank_note']})", flush=True)

    #: The card's layout in screen order, because the section rule has to be written against a measured page and not
    #: against an assumption about where COSMIC draws its second list.
    layout = card_layout(workflow, step="card-layout")
    print(f"card layout: {json.dumps(layout.get('counts', {}))}", flush=True)
    for row in layout.get("rows", []):
        print(f"    y={row['y']:5d} {row['kind']:<8} {row['text'][:70]}", flush=True)

    #: ...and the same card measured against the box's saved profiles, which is the checkable form of "forgetting the
    #: known networks gets the Visible networks list back".
    comparison = known_against_visible(ssid=configured.get("ssid", ""))
    print(f"saved profiles: {comparison['saved_count']}; names on air: {comparison['scanned_count']}; "
          f"without a profile: {comparison['scanned_without_profile']}; "
          f"every scanned name already saved: {comparison['every_scan_name_is_saved']}", flush=True)
    if comparison["every_scan_name_is_saved"]:
        print("  every name on this box's air already has a profile here, so a card that draws no `Visible networks` "
              "section is consistent with that section meaning networks this box has not saved before", flush=True)
    artifacts.save_detection(ITEM, "verify", {"sidebar": sidebar, "card": on_card, "layout": layout,
                                              "profiles": comparison}, step="page-measurement")

    candidates = [(page, found) for page, found in (("wifi card", on_card), ("sidebar page", sidebar)) if found["aim"]]
    if not candidates:
        print("VERDICT: no switch shape on the page - the control is not where this probe looked, "
              "which is a gap in the probe and not a claim about Settings", flush=True)
        artifacts.finalize(status="unknown")
        return 2
    page_name, found = candidates[0]
    print(f"VERDICT: switch found on {page_name}: aim {found['aim']} - {found['pairing']}", flush=True)

    if not args.cycle:
        print("no press: --cycle runs the off/on cycle and the two timings", flush=True)
        artifacts.finalize(status="unknown")
        return 0

    if os.environ.get("RUN_DESTRUCTIVE_TESTS") != "1":
        print("VERDICT: refused - RUN_DESTRUCTIVE_TESTS is not 1, and switching a radio off takes a box off its "
              "network", flush=True)
        artifacts.finalize(status="unknown")
        return 2
    checks = preflight(configured.get("ssid", ""))
    for key in ("permissions", "radio", "routes", "uplink_allow"):
        print(f"  {key}: {json.dumps(checks[key])[:220]}", flush=True)
    if checks["refusal_reasons"]:
        print("VERDICT: refused - " + "; ".join(checks["refusal_reasons"]), flush=True)
        artifacts.finalize(status="unknown")
        return 2

    history: list[dict] = []
    report = cycle(workflow, found["aim"], history=history)
    artifacts.save_detection(ITEM, "verify", {"switch": {"page": page_name, "pairing": found["pairing"],
                                                         "shapes": found["shapes"]}, "cycle": report},
                             step="radio-cycle")
    off, on, fill = report.get("radio_off", {}), report.get("radio_on", {}), report.get("list_fills", {})
    drawn = tuple(report.get(key, {}).get("state")
                  for key in ("switch_before", "switch_after_off", "switch_after_on"))
    print(f"switch drawn as: {' -> '.join(str(state) for state in drawn)}", flush=True)
    for key in ("switch_before", "switch_after_off", "switch_after_on"):
        print(f"  {key}: {report.get(key, {}).get('note', '')}"[:200], flush=True)
    print(f"radio: off reached={off.get('reached')} {off.get('since_press_s')}s after the press over "
          f"{off.get('reads')} read(s); on reached={on.get('reached')} {on.get('since_press_s')}s after the press over "
          f"{on.get('reads')} read(s)", flush=True)
    for label, entry in (("off", off), ("on", on)):
        if entry.get("note"):
            print(f"  radio {label}: {entry['note']}", flush=True)
    print(f"page with radio off: {json.dumps(report.get('page_with_radio_off', {}))[:300]}", flush=True)
    print(f"list after the radio came back: {fill.get('reads')} read(s), visible={fill.get('last_visible_state')} "
          f"heading at {fill.get('visible_heading_after_s')}s filled at {fill.get('filled_after_s')}s, "
          f"max drift {fill.get('max_drift_px')} px over {fill.get('rows_matched')} matched row(s)", flush=True)
    print(f"  visible list: {fill.get('last_visible_note')}", flush=True)
    print(f"  known list: {fill.get('last_known_state')}; {fill.get('drift_note')}", flush=True)

    back = leave_connected(ssid=configured.get("ssid", ""))
    print(f"left connected: {json.dumps(back)[:260]}", flush=True)
    state_after = snapshot_config_contents(STATE_ROOT)
    changed = sorted(set(state_before) ^ set(state_after))
    print(f"state files changed: {len(changed)} {changed[:6]}", flush=True)

    #: Two separate claims, printed separately, because they are proven by different witnesses and the honest report
    #: keeps them apart: that the **control** changed, read from the frame, and that the **radio** changed, read from
    #: NetworkManager.  A press that moved one and not the other is a finding, and so is one that could not be read.
    control_changed = drawn == ("on", "off", "on")
    radio_changed = bool(off.get("reached")) and bool(on.get("reached"))
    print(f"claim, the control's drawing changed: {'yes' if control_changed else 'no'} ({drawn})", flush=True)
    print(f"claim, the radio followed the presses: {'yes' if radio_changed else 'no'}", flush=True)
    if back["on_expected"] and radio_changed and control_changed:
        print(f"VERDICT: the switch reads on -> off -> on and the radio followed it - off {off['since_press_s']}s and "
              f"on {on['since_press_s']}s after the presses", flush=True)
        artifacts.finalize(status="passed")
        return 0
    if back["on_expected"] and radio_changed:
        print("VERDICT: the radio followed both presses, but the control was not read changing state, so the page's "
              "own behaviour is unproven - the frames are archived and the rule needs widening, which is a gap here "
              "and not a fault in Settings", flush=True)
        artifacts.finalize(status="unknown")
        return 0
    print("VERDICT: the cycle did not complete as claimed - see the readings above; a radio that never came back is "
          "a finding about the switch or the daemon, and a card that never filled is a finding about the card",
          flush=True)
    artifacts.finalize(status="failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
