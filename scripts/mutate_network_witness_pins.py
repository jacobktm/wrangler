"""Mutation run for the witnesses that decide what a run may claim.

Each mutation breaks one thing these pins are supposed to hold, and the run must go red.  A pin that stays green
while the code is wrong is the failure mode that produced the false PASSED on 2026-12-30: the ordering of a live
test, and the words of a refusal, are both invisible to a scripted run that never trips over them.

Everything is offline: the mutated tree is a throwaway copy, and the pins that run against it are the offline ones.
The copy is scratch, not evidence: nothing a later run depends on lives in it.  The pins it runs are the point, and
they include the placement rules added the same day - which window a compositor shortcut moves is a witness like any
other, because a placement that "succeeded" over a moved dialog is how a run ends up clicking a page it never opened.

Red is not automatically a verdict, so two things are checked before a mutation is called caught: the run has to
finish (print its total), and every pin module has to report the **same counts per module** as an unmutated copy of
the same tree.  Those two are enough to tell a refused pin from a run that decided nothing - deleting a line can make a
pin's own expression raise `KeyError`, which is a pin noticing, while a mutated tree that will not import, or a scratch
copy missing a file, silently drops that module's pins and goes red for a reason that is not a refusal.  The first run
of this harness produced exactly that confusion: two "caught" mutations whose output was a `FileNotFoundError`,
because a pin module had been added to the set that opens a file outside the copied packages, and the comparison that
was supposed to notice was comparing a total, not the modules.  The tally it printed was also twice the truth - an
earlier version summed every `N passed` in the output, including the runner's own `TOTAL` line - which is why the run
of 2026-12-30 said "110 pin(s)" about a set of 55.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

#: The pins under mutation, the runner that runs them, and this repository: all three are found relative to this file,
#: so the harness works from a checkout in any directory and from the copies it makes for itself.
REPO = pathlib.Path(__file__).resolve().parents[1]
#: Every pin module that can see a rule about what a run may claim.  All of them run for every mutation, so "caught"
#: means the whole set noticed - and that set now includes the placement pins in `tests.test_display_randr`, because
#: the item that was lost on 2026-12-30 was lost by a placement attempt, not by a networking rule.
PIN_MODULES = ("tests.test_network_witness_honesty", "tests.test_switch_shape_aim",
               "tests.test_network_card_sections", "tests.test_display_randr", "tests.test_network_item")
PIN_RUNNER = REPO / "scripts" / "run_offline_pins.py"

#: (id, file, exact old text, new text, what it should break)
MUTATIONS = [
    ("holding-another-network-counts-as-still-on-the-named-one",
     "harness/cosmic/network.py",
     'off_named = not holding_expected and (not holding or bool(ssid))',
     'off_named = not holding_expected and not holding',
     "a radio on TestNetFront-2.4G would stop the join half, and the wrong-network finding would be hidden"),
    ("the-state-a-wrong-join-leaves-behind-is-not-named",
     "harness/cosmic/network.py",
     '''            if holding:
                final["note"] = (f"the radio holds {', '.join(held_by)}, not {ssid!r}: the named network is not being "
                                 "held, which is the state a join of it would start from")
''',
     '',
     "the bundle would say 'disconnected' about a link that is up, with no sentence naming the other network"),
    ("which-network-is-held-stops-being-recorded",
     "harness/cosmic/network.py",
     '''                 "holding_others": [name for name in held_by if not (ssid and same_name(name, ssid))],
''',
     '',
     "the record would no longer show a link on an unnamed network, which is the finding of 2026-12-30"),
    ("the-journal-words-that-say-it-was-blocked-stop-being-read",
     "harness/cosmic/network.py",
     '''    blocked = any(marker in stderr.lower() for marker in ("permission denied", "no space left", "not authorized",
                                                          "cannot access the journal"))
''',
     '',
     "a journalctl that exits 0 without handing over the journal would read as a daemon that recorded no activation"),
    ("the-box-is-repaired-before-the-profile-witness-is-read",
     "tests/cosmic-settings/test_network_disconnect_rejoin.py",
     '        profiles_after_join = network.saved_profiles()',
     '        _leave_connected(artifacts, item_id, ssid, psk, device)\n'
     '        profiles_after_join = network.saved_profiles()',
     "a profile that `nmcli --ask device wifi connect` created would be asserted as the page's own save"),
    ("the-wrong-join-verdict-is-guarded-away",
     "tests/cosmic-settings/test_network_disconnect_rejoin.py",
     '        if where["on_expected"] is False:',
     '        if False:',
     "joining TestNetFront-2.4G through the page would keep passing item 1"),
    #: The precondition the guard asks for on a single-route box.  The run of 2026-12-30 spent a boot learning that the
    #: test never takes the copy the guard demands, so the order and the record are both pinned and both mutated here.
    ("the-profile-copy-is-read-for-instead-of-taken",
     "tests/cosmic-settings/test_network_disconnect_rejoin.py",
     '    saved = network.back_up(profile) if profile else {\n        "requested": False, "has": False,',
     '    saved = network.backup_state(profile) if profile else {\n        "requested": False, "has": False,',
     "a single-route box is then refused forever - or passes because someone else once made a copy - and the item's "
     "own way back is never taken while the profile still exists"),
    ("the-profile-copy-is-taken-and-never-shown",
     "tests/cosmic-settings/test_network_disconnect_rejoin.py",
     'artifacts.save_detection(item_id, "detect", saved, step="profile-backup")',
     'artifacts.save_detection(item_id, "detect", saved, step="precheck")',
     "a bundle that says the guard passed would not show the copy the guard relied on, so the refusal and the pass look "
     "identical from the outside"),
    ("the-radio-cycle-asks-its-guard-before-copying-the-profile",
     "tests/cosmic-settings/test_network_wifi_switch.py",
     '    saved = network.back_up(profile) if profile else {"requested": False, "has": False,',
     '    saved = network.backup_state(profile) if profile else {"requested": False, "has": False,',
     "the switch test would skip on every Wi-Fi-only box, or run on one whose copy it never took"),
    #: The toggle rules, which aim and witness the radio half of item 1.  They exist because OCR says nothing where the
    #: switch is drawn, so the only reading is the pixels - and a pixel rule that quietly stops matching reads as a page
    #: with no switch, which a test could then report as "the switch is off".
    ("the-toggle-is-read-from-colour-without-the-grey-drawing",
     "harness/cosmic/rows.py",
     '    for kind, field in (("accent", "accent_px"), ("track", "track_px")):',
     '    for kind, field in (("accent", "accent_px"),):',
     "the off drawing (neutral grey, no accent) would count as no pill, so a switch pressed off would be reported as a "
     "page with no switch rather than as the second half of the cycle"),
    ("the-toggle-stops-being-sized-as-a-pill",
     "harness/cosmic/rows.py",
     '            if not (TOGGLE_MIN_WIDTH <= pill_width <= TOGGLE_MAX_WIDTH\n'
     '                    and TOGGLE_MIN_HEIGHT <= pill_height <= TOGGLE_MAX_HEIGHT):\n'
     '                continue\n',
     '            if False:\n                continue\n',
     "the window's accent border and any wide accent bar become switch aims, so a click lands on something that is not "
     "a control at all"),
    ("the-toggle-pairs-with-the-nearest-label-however-far",
     "harness/cosmic/rows.py",
     '        ranked = sorted(((abs(pill["aim"][1] - centre_y), pill) for pill in pills), key=lambda pair: pair[0])\n'
     '        distance, pill = ranked[0]\n'
     '        if distance <= 50:',
     '        ranked = sorted(((abs(pill["aim"][1] - centre_y), pill) for pill in pills), key=lambda pair: pair[0])\n'
     '        distance, pill = ranked[0]\n'
     '        if True:',
     "the card title 59 px away would win the pairing, and the press would aim at a row that is not the switch's"),
    ("a-region-with-no-toggle-is-called-off",
     "harness/cosmic/rows.py",
     '    if not pills:\n'
     '        return "unknown", (f"no toggle drawn in {list(box)} - the control was not found there, which is not the '
     'same "\n                           "claim as the switch being off")',
     '    if not pills:\n        return "off", "no toggle drawn in the region, read as off"',
     "a page the rule cannot read would satisfy the `drawn off` assertion - which is the difference between a "
     "measurement and a guess about the radio"),
    #: Placement.  `MoveToOutput` is a compositor shortcut delivered to the **focused** window, and the Wi-Fi page is
    #: the one that raises a modal.  Measured on 10.17.90.120 on 2026-12-30 (bundle `20261230T204146Z-2841e9`): three
    #: presses carried the keyring prompt to the wanted output, the settings window never moved, and the whole run
    #: then read and clicked against a window that had never been placed.
    ("the-placement-chord-is-pressed-without-moving-the-window-to-a-page-that-owns-no-secret",
     "workflows/cosmic_settings/settings.py",
     '            page_for_move = self.go_to_page("desktop", item_id=item_id)',
     '            page_for_move = __import__("harness.workflows.base", fromlist=["WorkflowResult"]).WorkflowResult('
     'True, item_id, "mutation")',
     "the chord goes to whatever is focused, so a page that raises the keyring prompt leaves a dialog as the thing "
     "that gets moved - and the placement is then reported for a window that never moved"),
    ("the-keyring-check-stops-happening-before-a-placement-press",
     "workflows/cosmic_settings/settings.py",
     '        dialog = self._keyring_watch(item_id=item_id)',
     '        dialog = {"checked": False, "note": "mutation"}',
     "a prompt that is up when the chord is pressed is a prompt the chord will move, and the record would say the "
     "placement was clean while a dialog sat in front of the page"),
    ("a-dialog-that-moves-is-followed-as-the-window-being-placed",
     "workflows/cosmic_settings/settings.py",
     '            if after["window"] and not self._same_window_size([0, 0, *launched_size], after["window"]):',
     '            if after["window"] and False:',
     "the loop chases the region the diff found instead of the app it launched, and reports `reached` for a dialog "
     "that landed on the wanted output"),
    ("the-card-row-is-clicked-even-when-the-card-is-open",
     "workflows/cosmic_settings/network_page.py",
     '    already_open = active_page() == WIFI_PAGE_ID',
     '    already_open = False',
     "an open card has no parent-page `Wi-Fi` row, so the click aims at the card's own `Wi-Fi` row - the radio "
     "switch - and opening the page turns the radio off, which on these boxes is the uplink"),
    ("the-card-is-clicked-while-it-is-still-reordering",
     "workflows/cosmic_settings/network_page.py",
     '    if not settled["settled"]:',
     '    if False:',
     "the join is the one click whose wrong target is a new saved profile, and on this card consecutive reads put "
     "different networks in the same slot - clicking the best available point is a guess about which network joins"),
    ("the-card-is-never-asked-to-settle-before-the-join-click",
     "workflows/cosmic_settings/network_page.py",
     '    settled = wait_for_settled_list(workflow, item_id=item_id)',
     '    settled = {"settled": True, "reads": 0, "waited_s": 0.0, "max_shift_px": 0, "history": [], "read": None}',
     "every join on this page would rest on coordinates of unknown age, which is what the 2026-12-30 wrong join "
     "measured: the target had moved 147 px between reads a second apart"),
    ("the-read-that-proved-the-card-settled-is-thrown-away",
     "workflows/cosmic_settings/network_page.py",
     '    fresh = settled.get("read") or read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)',
     '    fresh = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)',
     "settling and then reading again re-stales the coordinates by a whole OCR pass, which is the interval in which "
     "this card is measured to reorder"),
    ("the-live-profile-is-deleted-as-if-it-were-inactive",
     "harness/cosmic/network.py",
     "    if name in active:",
     "    if False:",
     "on these boxes Wi-Fi is the only route and deleting a profile deactivates its connection: this cleanup would "
     "drop the run's own ssh under itself, and the pin replays a box standing on the very profile being deleted"),
    ("after-a-wrong-join-the-box-is-not-brought-home-before-the-delete",
     "tests/cosmic-settings/test_network_disconnect_rejoin.py",
     "            home = network.ensure_expected_network(ssid, psk, device=device)",
     '            home = {"fixed": True, "needed": False, "note": "repair skipped"}',
     "the neighbour's profile would be deleted while the box may still be standing on it, which is the same route "
     "loss from the other side; the ordering pin reads the test's own body"),
    ("a-refused-delete-never-escalates-to-the-helper",
     "harness/cosmic/network.py",
     "        rc, output = priv_network_delete(name, timeout=timeout)",
     '        rc, output = (1, "escalation taken out")',
     "measured on 10.17.90.120: the test user gets `Insufficient privileges`, so without the second rung the stray "
     "profile survives and the box reconnects to a network nobody chose after the next reboot"),
    ("the-helper-delete-forgets-its-active-refusal",
     "harness/reboot/helper.py",
     "    if name in held:",
     "    if False:",
     "deleting the profile that holds the active connection also disconnects it: on a Wi-Fi-only box this root verb "
     "would cut the route of the very run that called it"),
]


#: The packages copied into each scratch tree.  A pin that opens a source file reads it by path, so every package a
#: pin reads has to be here: `tests/test_display_randr.py` loads `probes/window_placement.py`, and the first run that
#: added that module to the pin set "caught" two mutations with a `FileNotFoundError` - a crash, not a pin noticing.
#: No `artifacts` or `.git`: a whole-repo copy is 347 MB, and a stray module from the original tree makes a mutation
#: survive for a reason that is not the code.
COPIED_PACKAGES = ("harness", "hub", "tests", "workflows", "probes")

#: Root-level files the pins read as text.  Same rule as the packages: if a pin reads a file, the copy has to carry it,
#: or a mutation is "caught" by a `FileNotFoundError` that broke nothing.  `tests/test_network_item.py` reads
#: `pytest.sh` - the box's entry point, which is where the run's own opt-ins live - so it is here.
COPIED_FILES = ("pytest.sh",)


def _copy_tree(tree: pathlib.Path) -> None:
    """One faithful copy of the packages the pins touch, with no cached bytecode."""
    for package in COPIED_PACKAGES:
        shutil.copytree(REPO / package, tree / package, ignore=shutil.ignore_patterns("__pycache__"))
    for name in COPIED_FILES:
        shutil.copyfile(REPO / name, tree / name)


#: How the offline runner reports one module.  Compared **per module**, because a total can stay equal while one
#: module loses a pin and another gains one - and a module that crashed prints no line at all, which is the case this
#: guard exists to catch.
MODULE_SUMMARY = re.compile(r"^(tests\.[\w.]+): (\d+) passed, (\d+) failed, (\d+) skipped")


def run(tree: pathlib.Path) -> tuple[int, dict[str, tuple[int, int]], bool, str]:
    """Run the offline pins against one copy of the tree.

    The runner is copied in rather than path-poked, because it finds its repository from its own location: a version of
    this harness that rewrote hardcoded paths in a text file was rewriting the tool's source to match a fixture, and it
    broke silently whenever that source changed.

    Returns the exit code, the per-module `(passed, failed)` counts, whether the run **finished** (printed its total),
    and the summary.  "Finished" is part of the answer because red is not a verdict: pins that could not run decide
    nothing, and a runner has to be able to tell that apart from a pin that refused.
    """
    runner = tree / "hubpins.py"
    shutil.copyfile(PIN_RUNNER, runner)
    proc = subprocess.run([sys.executable, str(runner), *PIN_MODULES], cwd=tree, capture_output=True, text=True,
                          timeout=900)
    out = proc.stdout + proc.stderr
    counts = {match.group(1): (int(match.group(2)), int(match.group(3))) for match in
              (MODULE_SUMMARY.match(line) for line in out.splitlines()) if match}
    finished = any(line.startswith("TOTAL") for line in out.splitlines())
    if finished:
        return proc.returncode, counts, finished, " ".join(out.splitlines()[-2:])
    return proc.returncode, counts, finished, (out.strip().splitlines()[-1] if out.strip() else "no output")


def main(argv: list[str] | None = None) -> int:
    #: Optional filter by mutation id, so one survivor can be re-run in seconds instead of twenty minutes.  A typo in
    #: an id is an error rather than a silent no-op: a run that checked nothing and printed no verdict is exactly the
    #: shape this harness was built to refuse.  `argv` is a parameter rather than a read of `sys.argv` so that pin in
    #: `tests/test_mutation_harness.py` can ask for a bad filter without editing the process's arguments.
    wanted = [arg for arg in (sys.argv[1:] if argv is None else argv) if not arg.startswith("-")]
    unmatched = [name for name in wanted if not any(name in ident for ident, *_rest in MUTATIONS)]
    if unmatched:
        print("ABORT: no mutation id contains " + ", ".join(repr(name) for name in unmatched)
              + " - known ids: " + ", ".join(ident for ident, *_rest in MUTATIONS))
        return 2
    #: The baseline is an **unmutated** copy, run exactly like a mutation.  Measuring it from the first mutation
    #: instead makes the comparison compare two mutated trees, so a mutation that deletes a pin - the one thing this
    #: check exists to catch - would set its own baseline.
    with tempfile.TemporaryDirectory(prefix="mutate-baseline-") as tmp:
        tree = pathlib.Path(tmp) / "tree"
        tree.mkdir()
        _copy_tree(tree)
        code, baseline, finished, summary = run(tree)
    if code != 0 or not finished:
        print(f"ABORT: the unmutated copy does not run clean: {summary}")
        return 2
    pins = sum(p + f for p, f in baseline.values())
    print(f"baseline: {pins} pin(s) across {len(baseline)} module(s), from an unmutated copy of "
          f"{', '.join(COPIED_PACKAGES)}")

    attempted = 0
    bad = 0
    for ident, rel, old, new, consequence in MUTATIONS:
        if wanted and not any(name in ident for name in wanted):
            continue
        attempted += 1
        if old not in (REPO / rel).read_text():
            print(f"ABORT: target missing for {ident}: {rel}: {old[:70]}")
            return 2
        with tempfile.TemporaryDirectory(prefix="mutate-") as tmp:
            tree = pathlib.Path(tmp) / "tree"
            tree.mkdir()
            _copy_tree(tree)
            target = tree / rel
            target.write_text(target.read_text().replace(old, new, 1))
            code, counts, finished, summary = run(tree)
        if not finished:
            print(f"ABORT: {ident}: the run printed no total - it stopped before deciding: {summary}")
            return 2
        #: Every module must have run as many pins as the clean copy did.  Compared as **totals per module**, because
        #: a mutation's whole job is to move pins from passed to failed: what must not change is how many pins each
        #: module ran at all.  A mutation that makes a module unimportable, or a scratch copy missing a file, changes
        #: that, and either way the run would be red for a reason that is not a pin refusing.
        ran_baseline = {name: passed + failed for name, (passed, failed) in baseline.items()}
        ran_now = {name: passed + failed for name, (passed, failed) in counts.items()}
        if ran_now != ran_baseline:
            lost = sorted(set(ran_baseline) - set(ran_now))
            moved = {name: (ran_baseline.get(name), seen) for name, seen in ran_now.items()
                     if ran_baseline.get(name) != seen}
            print(f"ABORT: {ident} changed which pins ran: absent={lost or 'none'} changed={moved or 'none'}")
            return 2
        failures = sum(failed for _, failed in counts.values())
        if code != 0 and not failures:
            print(f"ABORT: {ident} exited {code} without a single failed pin: {summary}")
            return 2
        survived = code == 0 and failures == 0
        print(f"{'SURVIVED' if survived else 'CAUGHT  '} {ident}: {failures} pin(s) refused - {summary}")
        if survived:
            print(f"         the pins did not notice: {consequence}")
            bad += 1
    print(f"\n{attempted - bad}/{attempted} mutations caught, each against {pins} pin(s)"
          + (f"  (filtered by: {', '.join(wanted)})" if wanted else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
