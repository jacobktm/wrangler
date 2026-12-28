# Run record, 2026-12-27

Continues `run-record-2026-12-25.md`, which carries the 2026-12-25 and 2026-12-26 entries (the two COSMIC
whole-collection runs, the affordance-band fix, the attribution fix, and the collector's own faults).  This file is
where 2026-12-27's work is recorded, so a date lookup does not have to know which file the day spilled into.

## Lab state

* `10.17.90.120` - Pop!_OS 24.04, two outputs (eDP-1 @0,0 scale 2, HDMI-A-1 @1920,0 scale 1).  COSMIC collection:
  **33 passed / 0 skipped / 0 failed** (`20261227T045247Z-055fd3`).
* `10.17.91.235` - Pop!_OS 26.04, one enabled output (HDMI-A-1 2560x1440 @0,0 scale 1).  COSMIC collection:
  **31 passed / 2 skipped / 0 failed** (`20261227T023558Z-b684db`), the skips being the two display-rearrange halves
  this box cannot run by design.
* `10.17.90.167` - Pop!_OS 22.04, **still unreachable** on 2026-12-27 (`ssh: connect to host 10.17.90.167 port 22:
  No route to host`, re-checked the same day).  Its only verdict remains the 2026-12-11 run
  `20261211T213624Z-7c6a51` at a much older harness digest.
  That is a lab gap, not a harness one, and it is stated here every day it stays true so no green row in the coverage
  table is read as current.

## `MoveToOutput`, measured at last

Both legs, both directions, one press each, judged only by the window box re-measured after the chord:

| probe | start | away | back |
| --- | --- | --- | --- |
| `20261227T071247Z-d0164b` | `[2353, 131, 1057, 797]` HDMI-A-1 | `Super+Shift+Alt+Right` -> `[2353, 130, 1057, 797]` HDMI-A-1 | `Super+Shift+Alt+Left` -> `[431, 144, 1053, 793]` eDP-1 |
| `20261227T073325Z-cc848e` | `[431, 161, 1059, 798]` eDP-1 | `Super+Shift+Alt+Right` -> `[2353, 145, 1057, 797]` HDMI-A-1 | `Super+Shift+Alt+Left` -> `[431, 160, 1059, 798]` eDP-1 |

Phase D re-measured in the second run: pointer parked on eDP-1 and on HDMI-A-1 both put the window at
`[431, 161, 1059, 798]` on eDP-1, so the pointer's output joins re-launching and dragging on the list of things that do
not move this window.  The lever that does is the compositor's chord, and it is now measured rather than wired.

Two probe-side faults had to be fixed to get the measurement, both recorded in full in the 2026-12-25 file: its own
launcher left no window on screen (phase E then measured a `17 x 13` px panel-clock region - the same signature it had
already recorded once), and its closing summary printed `'D': None, 'E': None` over phases that had measured boxes.

## Two collector rules, both found before they cost a run

* `watch_run.sh` had `no pytest process` as its "did not finish" test, which would have declared every multi-boot
  suite dead in the gap between its boots - the 26.04 graphics run takes 13 of them.  The break now also requires that
  nothing awaits a boot (`<bundle>/reboot-marker`, `~/.local/share/gui-testing/run-active`, and the state of
  `gui-testing-resume.service`), and the pin checks that the break needs all three.
* `RUN_DESTRUCTIVE_TESTS=1` can be set once on the workstation and forwarded by `lab-run.sh`, because the reboot suite
  is the only way to exercise the resume ledger and cross-boot verdict stamping.  The default stays "0".

## Four collector faults of mine, all found while both power suites were in flight

Recording these at the same length as product findings, because each one produced a wrong statement about a run:

1. **`pgrep -fc 'bin/pytest'` counts the check itself.** `pgrep -f` matches whole command lines, and the remote
   `bash -c` line quoting that pattern is itself a match, so **an idle box answered 2**.  That number was `lab-run.sh`'s
   evidence that a run had started, and the watcher's evidence that one had died: the driver printed `started / 2` for a
   launch whose bundle I then could not find, and the "did not finish" branch was unreachable.  Both scripts now ask for
   `[b]in/pytest`, which matches real pytest command lines and cannot match the shell that asks.  Pinned by pulling the
   pattern out of each script and matching it against a real pytest line and against the checker's own command line.
   (The same bug in my own hands: `pkill -f "watch_run.sh …"` matched the shell running it and killed that shell,
   `rc=143`.)
2. **An unreachable box was read as a dead run.** 24.04's first poll landed inside a reboot: every probe failed, the
   values came back empty, and the watcher announced *"the run's process is gone, nothing awaits a boot, and no report
   exists - it did not finish"* for a run whose resume unit I then measured as `activating`.  A failed probe is not a
   negative answer.  Each probe now yields a value or the word `unreachable`; `stopped_for_good` requires a numeric
   count and real words; and a box that does not answer ends the poll, never the watch - being unreachable is the
   expected middle of a reboot suite.
3. **A pin of mine was wrong, and said so on the box.**
   `test_the_suite_is_started_detached_rather_than_held_in_a_foreground_ssh` forbade the word `timeout` on any line
   naming `pytest.sh`, which also forbids the 200 s cap on the ssh that *starts* a detached run - a handshake bound,
   not a run cap.  The rule it means to hold is: no timeout around a **foreground** suite, and any cap on a detached
   launch short enough (≤300 s) that it cannot be mistaken for a run limit.  The 24.04 self-test run went
   `1 failed, 210 passed` over exactly that, which is the pin doing its job on the wrong sentence.
4. **I misdiagnosed the detached launch as broken.**  A probe of `nohup setsid` produced a missing marker file and an
   ssh that died mid-test; I read that as the mechanism failing.  What actually happened is that the run I had started
   rebooted the box *during* the probe, which clears `/tmp`.  The mechanism was fine: within minutes both boxes had new
   bundles on the pointer, `power-2604-full.log` and `power-2404-full.log` had content, and both resume units were
   `activating`.  A test whose control is disturbed by the thing under test measures nothing - here, my own run.
5. **And I attached a four-day-old log line to today's arming.**  I wrote that the 26.04 arm had failed with
   `sudo: a terminal is required`.  That message is real - but it is in captured output from **2026-12-24**, before the
   `GUI_TESTING_SUDO_STDIN` path existed.  Today's `~/logs/arm.log` line 18 says the opposite: `authenticated once for
   this run, from stdin, as asked`, with no `not armed` anywhere in the file, and the run went on to reboot and resume -
   which needs the grant that arming installs.  The related trap while checking: `sudo -n true` answers `interactive
   authentication is required` on these boxes **normally**, because the harness grants a narrow rule for
   `/usr/local/libexec/gui-testing-privileged` and not blanket NOPASSWD.  The probe that answers the question is
   `sudo -n /usr/local/libexec/gui-testing-privileged status`, which on 26.04 mid-run returned its JSON state, grant
   live.

## The destructive power suites, run on both boxes with reboots enabled

`RUN_DESTRUCTIVE_TESTS=1` forwarded by `lab-run.sh`, one driver per desktop, watched by `watch_run.sh` after the
collector faults above were fixed.

**24.04, bundle `20261227T104030Z-796326`: `run status: passed`, 53 outcomes, `not_run: 0`, `deselected: 0`, no item
with a missing verdict.**  Every edge of the graphics chain ran and passed across real reboots -
`hybrid_to_integrated`, `integrated_to_nvidia`, `nvidia_to_integrated`, `integrated_to_hybrid`, `hybrid_to_compute`,
`compute_to_integrated`, `integrated_to_compute`, `compute_to_hybrid`, `hybrid_to_nvidia` - and the brightness items
that cross a reboot (`test_brightness_preserved_across_reboot`, `test_brightness_daemon_restart`) passed.  The
`test_gui_graphics_transition[…]` items skipped on the flavor gate (`supports_graphics_switching() == false` on
COSMIC: the quick menu carries a discrete-GPU *notice*, not mode rows), which is by design and leaves those edges
covered by the CLI chain.

**26.04, bundle `20261227T103944Z-b44cf9`: `run status: failed`, 53 outcomes, `not_run: 0`, `deselected: 0`, no item
with a missing verdict.**  Five failures, and they are two different kinds of thing:

* `test_graphics_transition[hybrid_to_integrated]`, `[nvidia_to_integrated]`, `[compute_to_integrated]` - the product
  finding, corroborated again and now on its fifth sighting: every transition *to* `integrated` ends with
  `current='compute'` on this box (`transition nvidia->integrated: current (source) mode = 'compute'`).
* `test_cli_profile_reflected[battery_to_performance]` and `[balanced_to_performance]` - **my harness, not the
  product**, and the details are in the next section.

## A false failure: the applet marked High Performance and the model read "battery"

The two `*_to_performance` items failed on 26.04 while passing on 24.04.  The bundle's own records:

```
action: system76-power profile performance            rc=0
detect: model response 'battery', value 'battery', normalized null
state:  verified=false   ->  FAILED
```

and the archived frame shows the check mark on the **High Performance** row.  Measured in that frame (2560x1440, one
output): the menu's entry ink sits at y `141-171` (Battery), `194-225` (Balanced), `248-279` (High Performance); the
mark column holds ink at y `258-265` - inside the third entry - and nowhere else among the three.  So the CLI switch
took effect and the applet reflected it; my harness failed a correct product state.

How the read worked: one vision-model question about the **whole desktop** ("Which power profile is currently selected
… the current one carries a check mark beside it"), and the answer was accepted on attempt 0 because `battery` is in
the flavor's expected set.  That same frame contains the applet's header, `Battery 100%`, plus a row literally named
Battery - a lure that makes one free-text answer a weak witness for "the applet reflects this change".

What replaced it, in the same distinction the harness already makes everywhere else - measure what can be measured,
read only what needs a reader:

* **the mark is measured**: menu entries come from ink bands in the menu's label column (a label and its description
  are 7-9 px apart, entries 23 px apart), and the selection from mark ink that falls inside one entry.  The slider
  readouts (`10%`, `0%`) share the mark's x range below the rows, and entry-banding is what keeps them from being read
  as selections.
* **the label is read on a crop of one row**, not a desktop.
* **a model word alone cannot fail the item**: on disagreement the pixels are asked.  Mark says the target → verified,
  with the model's disagreement kept in the record; mark says another profile → a genuine divergence; mark unreadable
  → *no witness*, which **skips** rather than passing or failing, and the persisted state keeps `verified: None` so the
  aggregate counts it as unseen rather than verified.

Two skip reasons were fixed on the way: `"no graphics-switching UI on this flavor, or no transitions ran"` offered
alternatives when the workflow already knows which one it hit (this bundle showed nine transitions passing), and the
GUI graphics skip now names the os_id and the capability flag it read.

Pinned offline against the measured geometry in `tests/test_menu_mark_read.py`: third row read from the real bands; a
mark drawn in another row read as that row; six bands grouped into three entries; no mark ink stated as such; two
marks never resolved into a winner; a wrong-shaped menu named rather than measured; percent text never mistaken for a
mark; plus the wiring - pixels consulted before a failure, inconclusive skipped, `verified: None` preserved.


## The resume path, measured rather than read from the code

Both boxes were inspected read-only mid-run (one ssh per host):

```
10.17.90.120  boot 03:45:59  resume.sh carries RUN_DESTRUCTIVE_TESTS=1: yes   resume log 155 lines
              … system76-power graphics integrated: rc=0; [persist_state] saved graphics_transition.nvidia_to_integrated
10.17.91.235  boot 03:46:55  resume.sh carries RUN_DESTRUCTIVE_TESTS=1: yes   resume log 216 lines
              … [get_graphics_mode] parsed mode='compute'
              … transition nvidia->integrated: current (source) mode = 'compute'
```

Three things that were previously only code-level assumptions:

* the opt-in survives the boot - the generated `resume.sh` exports `RUN_DESTRUCTIVE_TESTS=1`, so the post-boot half of
  a destructive run is not silently deselected.  A resume path that lost that flag would end a 13-boot run with a
  plausible-looking "passed" over a fraction of the items;
* the run does come back by itself: `gui-testing-resume.service` was `activating` on both boxes, which for a while was
  the only sign either run was alive;
* the hybrid-graphics product finding is reproducing inside this run too: on 26.04, `nvidia -> integrated` starts from
  `current (source) mode = 'compute'`, the same shape as the three failures recorded in bundle
  `20261226T000157Z-6a6f54`.


## The measured mark read, meeting the real menu, found position cannot identify a check mark

The first run of the new read (bundle `20261227T131607Z-bd7500`, 26.04, the two `*_to_performance` items) behaved
correctly in one respect and wrongly in another.  Correctly: neither item failed on a model word any more — both came
back as *no witness* and **skipped**.  Wrongly, in what it said:

    the applet's mark could not be measured (7 entries carry mark ink: a menu with two marks is not a selection)

Replaying the module against that bundle's archived frame gave the real geometry, and it is not what I had assumed:

* the menu's tall regions in its label column are **eight**, not three: `[70,97]` header, `[141,171]` Battery,
  `[192,225]` Balanced, `[248,279]` High Performance, `[299,341]` and `[358,377]` slider rows, `[393,483]` the discrete
  GPU notice, `[497,551]` a settings row;
* the mark column holds ink at `258-265` (the check mark), `319-330` (`10%`), `361-372` (`0%`), `423-431`/`434-440`
  (the notice's expander) and `521-526` (a settings affordance).

Five regions own mark ink, and **nothing about position distinguishes a check mark from a percent sign** — same column,
same kind of shape.  My height floor was real but nowhere near sufficient, and `expected_rows=3` was a fiction I had
measured off the profile block alone.  What does distinguish them is what the rows *say*: the read now classifies
entries by label — only rows whose first line reads as one of the flavor's profile names are selection rows, and only
those may own a mark — and without labels it refuses rather than picks.  The label is read with `read_words` on the
entry's top line, because these labels ink 13-16 px and the OCR module's own record says `ocr_line` mis-reads at that
size (a 14 px `Scrolling` came back as `ee`; `read_words` read it at conf 97).

The same run exposed two more of my faults:

* the measurement **archived nothing on the path where it gave up** — an early `return` sat above the saving block, so
  the bundle had no evidence behind its own skip.  Evidence is written on every path now, and a pin checks that.
* `test_cli_profile_reflected_in_extension` **failed** with `missing: performance`, a sentence that reads as a COSMIC
  fault when both performance witnesses were inconclusive.  The aggregate keeps three states — seen-and-reflected,
  seen-and-not, **no witness** — and reports `no witness: performance` as a skip unless something was actually seen to
  go wrong.  A tooling gap may not borrow the grammar of a product finding.

## The mark read, end to end on the real applet: the false failures are passes with a pixel witness

Bundle `20261227T155456Z-fa5199` (26.04, `-k profile_reflected`): **7 passed, not_run 0** — including both
`*_to_performance` items that bundle `...b44cf9` had failed.  Their state files say `verified: True, witness: 'measured
check mark'`, and the measurement record shows exactly why it can be trusted:

    marked= 3  note= None
       [70, 97]  'w ener'                          -
       [141,171] 'battery'                         -
       [194,225] ''                                -
       [248,279] 'performance'                     mark
       [314,337] '|e'                        mark  (excluded: not a profile label)
       [358,377] ''                          mark  (excluded)
       [419,458] 'discrete gpu is active and can reduce'  mark  (excluded)
       [497,551] 'applications using nvidia' mark  (excluded)

The check mark was found inside the entry whose label reads as `performance`; four other regions carry mark ink and
were excluded because what they say is not a profile name — including the OCR garbage from the header (`w ener`) and
from a slider value (`|e`), which matches nothing and therefore cannot win.  That is the classification working as
designed on ink, not on a remembered answer.

Two things were fixed after that deploy and still need one box run: `read_words` replacing `ocr_line` for the label
line, and `validate_profile` measuring the mark on the **agreement** path too, so a hallucinated match no longer
carries the item on one word.

## The reboot-in-flight guard lost a race with the kill wave, and three pgrep/bash traps came out with it

The full 26.04 power suite (bundle `20261227T161632Z-1e9bf4`) died **four items into 53**: the log's last act is the
run's own `reboot-graceful`, then the teardown - `autologin restored: True; resume unit removed: True` - so when boot
`0` came up there was nothing to resume.  The guard that has existed since 2026-12-11 precisely to prevent that
answered *false at shutdown*, and four facts settle why:

* replayed afterwards on the same box with the same marker files (the durable one still held boot id `199efd24`,
  written before the reboot), the guard answers True;
* the same code cleared nine reboots on 24.04 the same day;
* the helper's `reboot-graceful` touches no marker;
* the guard's only fragile part is that it **spawned python3 inside a cgroup systemd was actively stopping** - the
  kill wave can take the interpreter before it answers, and `if python3 ...` reads that as false.

A guard that can lose a race is not a guard, so the comparison is now bash builtins and file reads: current boot id
from `/proc`, against `/tmp/gui-testing-reboot-marker`, `~/.local/share/gui-testing/boot-id` and the run's own
`reboot-marker`.  Then the fix itself was caught by its own test: replacing `cat` with the builtin read gave
`cur=$(</proc/...boot_id 2>/dev/null)`, and **the `<word` reduction only applies when nothing follows it** - measured
`len=0`, guard would never have guarded.  Re-measured on the box in three directions (fresh → teardown; marker=this
boot → "Reboot in flight", everything stays armed; marker=another boot → teardown).  Pinned in
`tests/test_pytest_sh_reboot_guard.py`.

Proof, same day: bundle `20261227T184659Z-2588f6` on 26.04 - `test_brightness_preserved_across_reboot` **passed**:
reboot, resume unit ran, test finished across the boot, pointer named a finished bundle.

The same bundle's watch also exposed the **watcher** failing the identical pgrep exit-code trap: `pgrep -c` prints 0
**and exits 1** with no match, so the process probe judged an answering idle box `unreachable` - 46 consecutive
polls of `(unreachable no inactive)` on a box that ssh-answered every one - and `stopped_for_good()`, which requires
a numeric count, could then never be true on a live box.  Report-less runs burned their whole watch budget (this one
2.2 hours) instead of breaking early with an honest UNKNOWN.  Fixed to judge the printed value, pinned like the other
two pgrep rules: bracketed patterns, no `|| echo 0` inside substitutions, no exit-code logic on `pgrep -c`.

Three pgrep/bash traps in one day, all silent, all found by testing the **directions** of a check rather than its
existence: pattern matching its own command line; exit code standing in for a printed value; a builtin read quietly
returning empty.  Each now has a pin that says which.  And the pins written for those traps failed twice more on
the box - not the code, the pin sentences: one took a function body by splitting at the first `}`, which is inside
`"${QUIET[@]}"`; another split on `if measured["marked"] is None:`, a substring of an earlier `elif`, and judged a
window that ended before the call it policed.  Both fixed by splitting at unique anchors (the line-initial `}`,
the refusal's `return`).  End state measured on 26.04 at the day's final digest: **242 offline pins pass**.

## The self-tests on the boxes caught five things, one of them a real flaw

Both boxes ran the offline self-tests at the new digest: `5 failed, 224 passed`.  I wrote four of the five failures,
and the fifth is the one that mattered:

* **My own pin found a genuine defect in the mark read.**  It counted the applet's slider row as a fourth entry and read
  its `10%` digits as that entry's check mark - so the read would have reported the *value text* as the selected
  profile.  Separating a label column from a mark column cannot fix this, because they overlap in x: measured, the
  digits ink x 2470-2530 and the mark x 2505-2545.  What does separate them is measured height - the three profile
  entries ink 31, 32 and 32 px (label plus description) and the slider row 12 px - so entries now carry a 20 px floor.
  I tried separator rules first and measured them (full-width runs at y 398, 476, 572, 625): they do not work, because
  the rule that closes the profile block sits at 398, *below* the slider row.
* `group_rows` returned tuples while the pins compared lists.
* A fixture drew the third row's mark band inside the first entry, where the clamp drew nothing, so the test asserted
  against a frame with no mark in it.
* `test_the_process_check_cannot_match_its_own_command_line` scraped the pgrep pattern out of the watcher's **comments**
  as well as its code, where the old unbracketed pattern is quoted as an example - so it "proved" that the example
  matches its own checker.  Only invoked patterns count now, and the pin asserts it found at least two.
* `test_a_boot_in_progress_is_not_read_as_a_run_that_died` keyed on wording I had replaced the same day; it keys on the
  break condition now.

The pattern worth keeping: four failures were about **my sentences** and failed loudly; the one pin that described the
**world** - the value text must not become a mark - is the one that found a bug.  Both boxes ran the set without a
desktop in about two and a half minutes.

## A launch of mine collided with a run that was finishing: the markers said idle while a reboot was armed

`profile-2404-mark` (24.04) died without ever writing a bundle: the pointer still named the previous run, no pytest
process, no verdict.  The box's own records explain it: at the moment I armed, `bash ./pytest.sh cosmic-settings`
(pid 4033) was still alive — the COSMIC run's **cleanup** was in flight, and its last act is a reboot.  Every gate I
had answered "idle":

* `recovery.suite_is_running()` reads the markers, and `finish_reboot` clears them at the very start of cleanup;
* the `[b]in/pytest` count does not match the wrapper's command line, which is `bash ./pytest.sh ...`;
* the deploy gate stands on both of those.

So my deploy, arm and launch all proceeded onto a desktop that was about to reboot, and the outgoing run's reboot
killed mine at the GUI preflight.  The pointer rule did its job — the run is reported as **wrote no bundle**, not as
someone's result — but the collision itself was avoidable and is now gated: `lab-run.sh` opens by requiring the box to
be process-quiet, counting **both** `[b]in/pytest` and `[p]ytest\.sh` (bracketed, as everywhere), probing up to ten
times, and aborting if it stays busy — and the gate sits before the deploy, since deploying onto a box in cleanup is
what made the collision possible.  Pinned: the wrapper count must exist, the gate must precede `deploy.sh`, and a busy
box must end the driver.

And the gate itself failed its first live use in the other direction - it **aborted an idle box**: the probe was
`$(pgrep -fc "[b]in/pytest" 2>/dev/null || echo 0)`, and `pgrep -c` prints `0` *and* exits 1 when nothing matches, so
the substitution captured `"0\n0"` and the comparison to `"0"` failed.  Measured on the box both ways: the old capture
was literally two lines; the fixed probe (`py=$(pgrep ...); [ -n "$py" ] || py=0`) says `py=0 wrap=0`, the bracketed
wrapper pattern counts a live `bash pytest.sh` decoy, and the driver's exact probe string counts nothing on an idle
box.  Two pgrep rules now come from measurement, not assumption: keep the pattern bracketed in the checking command
line, and never fold `|| echo 0` into a substitution of `pgrep -c`.

The lesson is the day's recurring one: a gate is only as good as the question it asks.  "Do the markers say a run
intends to come back?" and "is this desktop busy?" are different questions, and only during cleanup do they differ -
which is exactly when it costs a run.

## The 24.04 full suite at the final digest: nine CLI graphics edges green, and a setter that clicked a remembered fraction

Bundle `20261227T222630Z-e81a9b` (24.04, all 53 items, `outcomes: 53, not_run: 0`, guard line in the log):

* **24.04 passes all nine CLI graphics transitions** - including both `*_to_integrated` edges that land on
  `compute` on 26.04.  The product defect is 26.04-specific, now corroborated from the other box's green.
* All reboot, brightness, profile-CLI and aggregate items passed - the verified-open search and mark witnesses
  worked through the whole suite, ten boots, no lost resumes.
* Four `test_gui_perf_profile_transition` failures told a different story than any product claim: every summary
  read `cli=balanced` whatever the target, and the archived action line named the cause -
  `set profile battery: raw=(0.955, 0.12) ... src=(1920, 1200) panel=(1920, 1200)` - the setter clicked a
  **fraction remembered from an older arrangement** onto a panel it never verified open, and **returned
  success=True anyway**.  The two items targeting `balanced` passed vacuously; the machine never left it.  The
  new mark witness behaved the whole time: `detected=balanced` was measured ink agreeing with the CLI and
  disagreeing with the item's supposed change - the witnesses exposed their own setter.

The fix: the verified-open search is extracted to `_open_verified_menu` (shared by read and set), and
`set_power_profile_gui` clicks the **center of the target row's measured band** - panel by classification, row
by ink - archiving click, band and menu box.  A session in which no row reads as the target fails with
`tooling: True`; the transition propagates it and the test **skips**: a locator gap borrows neither the grammar
of a product success nor that of a product refusal.  Pinned: no `get_profile_coords` in the setter, measured
panel and row before any click, tooling flag on both gap paths, geometry archived, transition skips.

## The full 26.04 suite at the guard digest, and the two witnesses that still leaned on a model's word

Bundle `20261227T205649Z-58fe5e` (26.04, all 53 items): the **reboot guard worked under real boots** - the log's
harness lines carry `Reboot in flight: leaving autologin, linger, the kernel guard, the grant and the resume unit
armed.` and the run resumed every time: `outcomes: 53, not_run: 0`.  Four failures, cleanly split:

* **product** (kept failing, sixth corroboration): `test_graphics_transition[hybrid_to_integrated]` and
  `[compute_to_integrated]` both end `actual: compute` - on 26.04 every transition *to* `integrated` lands on
  `compute`, the finding recorded since 2026-12-26; the other seven graphics edges pass.
* **my witnesses** (two false failures): `test_gui_perf_profile_transition[battery_to_performance]` failed with
  `detected=battery` from the transition leg's old vision `look()` - the item's archived model answers are
  scattered words that normalize to nothing - and `test_cli_profile_change_reflected_in_extension` failed as
  `summary='profile=battery', normalized: None`, the legacy settings-page detector's word treated as a product
  claim.  The identical claims read correctly from ink in `fa5199`/`8292e1`.

So the last model-word witnesses fell.  `transition_perf_profile`'s GUI leg now asks `read_menu_selection` -
verified open, label-classified rows, mark measured - with re-read arbitration kept: two agreeing pixel reads
against the CLI is a product disagreement, two disagreeing reads a tooling failure.  The applet test reads the
**panel menu** (the checklist's applet, not the settings page) with the aggregate's three states: mark=target
pass, mark=other product failure, **no readable mark skip**.  Pinned: `detect_from_ui` may not appear in the
transition leg; the applet test must skip without a witness and may not call the settings-page detector.

The re-run, bundle `20261227T215817Z-f55c0f` (26.04, `test_gui_profile.py`): **run status passed, 24 outcomes,
not_run: 0** - all six perf transitions **confirmed by the measured mark** (the log carries no re-read and no
`deciding on cli` line, and the archived marked-rows show each mark inside its target row's label band:
battery_to_performance on `performance` [248,279], performance_to_battery on `battery` [141,171], the balanced
pair on `balanced` [194,225]; `se`, `vag 3`, the GPU notice and the NVIDIA row carry mark ink but are excluded
because what they say is not a profile name), the applet reflection test passed, and the ten graphics items
skipped by design.  That run also exposed an evidence flaw worth fixing: every archived
`menu-mark-measured.json` said `selected: None` even for the confirmed reads, because the archive was written
before the decided value was computed - now the label is folded in before the write, pinned by source order.

## The pointer lands where the compositor says, not where the frame says - and the daemon is the only witness that answers

The setter rewrite exposed a third layer.  Bundles `bb13a5`/`9dcd08` (26.04) and `201312` (24.04): with measured
panel and measured row, five of six clicks still missed - and the archived click was arithmetically right
(`menu_box [2200,48,360,578] band [141,171] click [0.9297, 0.1417]` → pixel (2380, 204), inside the battery row).
`probes/set_row_click.py` asked the screen directly and got three answers that fit one line:

    aim at battery band    -> daemon answered balanced     (one row down)
    aim at balanced band   -> daemon answered performance  (one row down)
    aim at performance band-> no change                   (below the list)

landed_y ≈ aimed_y + ~48 px.  `dotool mouseto f` hands the compositor a normalized value and COSMIC's y-mapping
is not the raw frame height - the frame-to-pointer mapping, not the geometry, was wrong.  Same-shape lesson as
the panel drift and the window placement: when a mapping between my coordinates and the screen is in question,
ask something that **answers** - the daemon had known which row every click hit all along.

The setter now calibrates with the daemon: click a labeled row that is not the target, read which profile the
daemon reports, take the offset between that row's measured band and the aimed one (archived in
`outcome["calibration"]`), aim the target click with the offset, and let the daemon deliver the verdict
(`current_profile() == target`).  A frame that went stale self-heals - re-open, re-measure, click again, up to
three fresh frames - and gaps still end as `tooling: True` → skip.  (It also verified two earlier hypotheses
were wrong: OCR takes ~1 s, not tens of seconds, and the menu does not auto-close mid-read - the runs' misses
were the same offset, not a stale menu.)

## Three geometric models of the pointer, three measured defeats - and the design that stopped modeling

The daemon-calibrated setter failed honestly, and its skips said so: bundle `66a598` (26.04) - run status
passed, 24 outcomes, **all six GUI transitions skipped as tooling**, nothing claiming a false success; bundle
`6b619e` (24.04) - four skipped, the two `*_to_balanced` clicks landed.  Its log carried two more measurements:

* the pointer-to-frame mapping is neither the identity nor a constant: aimed y 204 landed the pointer on the
  row at 253 (+49); aimed y 131 landed it on the row at 206 (+75) - the calibration constant did not exist;
* a bad-OCR session read the menu header's `...battery reduced and nerformance` as a real `performance` row,
  so even the label of the target band was untrustworthy - label classification protects the *witness* (a mark
  needs a real label) but a mis-seeded *aim* only moves where the search starts.

So the setter stopped modeling geometry and became a **search with the daemon as oracle**: verified-open menu,
aims seeded from the labeled rows plus offsets (±35/±70, deduped, cap 12), one aim per fresh open, daemon read
after every click, stop when it reports the target - and every aim and answer archived in `outcome["search"]`,
so the bundle contains the whole staircase the search walked.  Exhaustion remains `tooling: True` → skip.

The rule underneath: every check either consults something that can answer (daemon, ink, diff) or is a guess
about the machine.  The pointer mapping was the last guess in the profile path, and it went the way of the
stored fraction, the measured-band click, and the calibrated offset.

The search settled it on 26.04, bundle `20261228T010506Z-8da8e5`: **run status passed, 24 outcomes, `not_run:
0`, all six GUI perf transitions passed** - and the log's staircase shows the search working and the mapping's
true shape: for `performance`, aims 132/96/166 answered `battery`, 202 and even 62 answered `balanced`, and
239 hit `performance`.  The pointer map is **non-monotonic** - aim 62 landing lower than aim 202 - which
forbids every model built so far and suits a search exactly.  No `deciding on cli` or `contradicts` lines:
all six transitions were then witnessed by their measured marks, and the extension reflection test passed in
the same bundle.

The search's first run on 24.04 (bundle `150b43`) then found two holes in **the search itself**, both kept
visible by its own archive: twelve aims across a third of the menu height all "ended at balanced" because the
aim x, derived as a frame fraction, landed on the desktop - the click space is not the 3840-wide frame on that
arrangement; and the two items that "passed" had **started at the target**, so `landed == target` scored a
no-op as a success.  Fixes: the aim x is now the x of the click that demonstrably opened this menu (whatever
space the click lives in, the popup hangs under the tray it hit), and the search primes via the CLI to a
different profile first, so the daemon answering the target can only mean a click moved it.  Both pinned; the
`before`/`after` pair per aim is now in every search entry - the archive caught this, and the archive is what
the fixes serve.

The 26.04 **full suite** at the search digest (bundle `20261228T035515Z-274ddf`): `outcomes: 53, not_run: 0`,
the reboot guard firing again under the 25-boot chain, **all six GUI perf transitions passed** (the archived
staircase for `battery_to_performance`: aims 131.5/96.5/166.5 answered `battery`, 201.5/61.5 `balanced`, 239
hit `performance`), the applet reflection test passed - and the only failures in the whole suite are the
**product finding**: all three `*_to_integrated` edges end `current='compute'` (seventh corroboration; the
other seven graphics edges pass). One incidental fact for the record: the `~/logs/*.log` is truncated by the
resume chain's later boots - the bundle, not the log, is the authoritative witness, and every verdict in
`lab-run.sh` comes from the bundle.

## The tray itself drifts, so the menu read finds the panel by reading it - and 24.04 goes 7/7 with pixel witnesses

`probes/tray_locator.py` mapped the 24.04 panel in one session: **power menu at x 0.94** (`[3480,44,360,557]`, OCR read
battery/balanced/performance), notifications at 0.96-0.97 (`[360x150]`, "do not disturb"), control center at 0.98-0.99
(`[360x243]`, "settings… lock screen") — the tray on the **HDMI** edge.  The failed 18:14 read had opened
notifications at the **eDP** edge from the same calibrated click.  Which output owns the tray and how its icons are
spaced both change between sessions - the panel's version of COSMIC's window-placement drift - so no stored fraction
is safe.

`read_menu_selection` now searches and verifies: candidates ±0.01/±0.02 around the calibrated click, each followed by
capture → diff box → a read of what the popup says; a popup with no power/profile word is dismissed and the next
candidate runs; every attempt is recorded; an exhausted search says `the locator failed`, never "nothing is selected".

The result, bundle `20261227T193126Z-8292e1` (24.04, `-k profile_reflected`): **7 passed, `not_run: 0`** - all six
transitions with `witness: 'measured check mark'`.  The record shows the search working:

    try [0.955, 0.014] → [3480,44,360,150]  (notifications - nothing power-ish read) → dismissed
    try [0.945, 0.014] → [3480,44,360,557]  'battery … performanc…'  → the power menu

and the marks land where the CLI put them, entry by entry: `battery_to_performance` → mark on `performance`;
`balanced_to_battery` → mark on `battery`; `performance_to_balanced` → mark on `balanced`.  Four other regions carry
mark ink (`se`, `vag`, the GPU notice, the NVIDIA row) and are excluded because what they say is not a profile
name - the same eight-region shape as 26.04, at the other flavor's scale.  The "reflected in the extension" claim
now has a measured-pixel witness on **both** flavors.

## The COSMIC collection, re-run on 24.04 after the window-floor refactor: 33/33

Bundle `20261227T155504Z-12ec49` (24.04, whole `cosmic-settings` collection, after the `_window_from_boxes` /
`MIN_WINDOW_AREA_PX` unification and the `window_placement` probe fixes): **run status passed, 33 outcomes,
`not_run: 0`, `deselected: 0`, no item without a verdict behind it.**  That matches the earlier green
(`20261227T045247Z-055fd3`) and matters because this digest changed the one rule every window adoption goes through:
the display-rearrange halves (`test_dragging_a_display_tile_rearranges_the_displays` and its no-op twin), the panel
size/opacity items and the placement loop all passed, so the shared floor measures real windows and still refuses the
`17 x 13` panel-clock regions a failed launch produces.  The harness lines show the other recent fix doing its job
mid-run: eight `[band] nothing readable ... re-capturing once before asking the model` lines - illegible reads
re-captured rather than guessed, and never reported as absent.

## Close: both live boxes green at the search digest, and the day's ledger (these final runs crossed into 2026-12-28)

Bundle `20261228T063832Z-a727bb` (24.04, whole `system76-power` suite, 53 items): **run status passed, outcomes 53,
`not_run: 0`, no item without a verdict behind it** - nine CLI graphics edges green across real reboots, the reboot
guard firing again under the 25-boot chain, brightness/CLI items green, and the six GUI perf transitions green under
the daemon-primed search.  Its per-item view (`20261228T035630Z-d88c37`): three to nine aims per transition, **every
hit a `before != after` click** (the priming makes "the daemon says target" mean "a click did it"), and the mark
witness read back `selected: 'performance'` on the HDMI-edge menu box.  On 26.04: full suite `20261228T035515Z-274ddf`
(53 outcomes, only reds the three `*_to_integrated` product edges - seventh corroboration - while the other seven
graphics edges pass) and GUI file `20261228T045836Z-285598` (24/24 resolved, six transitions passed).  244 offline
pins pass on 26.04 at the final digest; the last stale pin needle (`row_band`, a calibration-era leftover) was
replaced by the opener-x rule the search actually guarantees.

The ledger, one line each, for whoever reads this cold:

* The applet's check mark is measured from ink; a model's word alone can neither pass nor fail a profile claim.
* The menu is found by classifying what the opened panel *says* - the tray changes outputs and pitch between
  sessions, so no stored fraction is safe.
* The applet is *set* by a daemon-oracled search: aim x anchored on the click that opened the menu, a different
  profile primed first, aims seeded from labeled rows plus offsets, the daemon adjudicating every click.  The
  pointer-to-frame mapping is non-monotonic and no model of it survived measurement (e81a9b, bb13a5, 9dcd08,
  201312, 66a598, 150b43); aims, before/after pairs and daemon answers are all archived, pass or fail.
* No-witness states skip; tooling gaps skip; product findings fail.  Three grammars, never borrowed.
* A run's identity is a moved pointer; "wrote no bundle" and "did not finish" are separate claims, and a booting
  box is transient, not a failed launch (the launch now probes ssh and retries).
* Silent traps found by testing directions, not existence: `pgrep` self-match, `pgrep -c`'s exit code,
  `$(<file 2>/dev/null)`'s empty read, pins splitting on substrings (comments, `elif`, `${QUIET[@]}`), quoting a
  remote substitution by echo-testing it on the box, and a guard spawning an interpreter inside the kill wave.
* End state measured on the boxes: 244 offline pins pass on 26.04; full power suites 53/53 with verdicts on
  24.04 (all green) and 26.04 (green except the three `*→integrated` product edges); COSMIC collection 33/33 on
  24.04.  The standing exceptions, stated not hidden: the 26.04 `to integrated -> compute` defect (a product
  finding, six corroborations before this day's two more), and the 22.04 box offline since the day began - its
  coverage stays a lab gap whose last verdict is the 2026-12-11 run `20261211T213624Z-7c6a51`.

## One more guest on the desktop: the ssh-vs-session launch gap, and the keyring dialog that ate 17 items (2026-12-28, after the close)

Two lessons, each caught by the layer below it telling the truth.

**(1) ssh answering is not a desktop existing.**  `cosmic-2404-final2` ended `VERDICT: UNKNOWN` - a late cleanup
reboot from the previous run's resume chain raced the arm, its cleanup **restored (disarmed) autologin** while
the arm assumed it stayed armed, and the box booted to a bare greeter (seat0: only `cosmic-greeter`; the only
uid-1000 session was the ssh probe itself, seat `-`; no autologin line in `/etc/greetd/cosmic-greeter.toml`).
ssh answered, the launch fired, the preflight refused with the right reason, the watcher refused to borrow the
previous verdict.  The launch loop now gates on the preflight's own criterion - a wayland-N socket under
`/run/user/1000`, judged from its printed value - announces the wait, and gets eight tries.  Pinned.

**(2) A foreign window can fail a whole suite, and only the frames can name it.**  `cosmic-2404-final3` drove
a live session and lost 17 items: three failed, fourteen skipped, with twelve different messages.  The bundle's
flushed frames convicted one window: `Unlock Login Keyring ... Authentication required` at x 80..540, y 60..500
- an autologin artifact (the greeter logs `gkr-pam: couldn't unlock the login keyring`), sitting **over the
settings sidebar**.  Its fingerprints were everywhere once read: `words_in_sidebar: ["=", "-", "=", "=", "=",
"—"]` (the sidebar OCRed through the dialog), `38 px changed, active_page='sound'` (clicks landing on the
dialog), and the leftover-window pass unable to close it because `close_window` is gated on `settings_running()`
and this window is not settings.  Post-run probes: no coredumps, clean desktop - the dialog was the whole fault.

`dismiss_blocking_dialogs` (pinned in `tests/test_blocking_dialogs.py`): reads the frame, requires **two
distinct marker words** before pressing anything, sends the dialog's own Cancel (Escape, twice, then the
Alt+F4 chord), re-takes the baseline, and never clicks *Unlock* - no password to give, no test stores secrets,
and a locked keyring is harmless here.  The general rule again: the harness drives a desktop it does not own,
so it must be able to *see* what is on it and say which window is at fault - the archive found this one, as it
found every fault this week.  And in the field it worked: the `final4` log carries
`[cosmic] blocking dialog on the desktop (words read: ['authentication', 'keyring', 'unlock', 'unlocked']);
sent its cancel key` - the dialog that had eaten 17 items was seen and cancelled.

**(3) My launch loop put two suites on one desktop, and the older one's honest cleanup killed the younger.**
Bundles `9eb06e`/`9dfefd` share one interleaved log: final4's first launch landed at 01:58:55, but the ssh
link died before ssh reported, the retry loop trusted the **rc** rather than the **box**, and at 02:10:27 it
launched again.  Two suites closed each other's settings windows ("largest changed region is 18x6: that is
not a window"), 26 items skipped, and when the older run finished normally - report written, 3 passed /
4 failed / 26 skipped - its own cleanup reboot at 02:30:17 cut the younger mid-collection: no session-finish,
no `test_report.txt`, an honest `UNKNOWN`.  Two of my mid-run blames were wrong and the record corrects them:
pytest.sh's tail does **not** reboot (12ec49 ended with no reboot), and the box carries no armed trap -
`gui-testing-recover` is disabled, no pending graphics record, current mode `hybrid`.  The only new fault in
the chain was mine.  Fixed and pinned: a doubtful launch rc is resolved by **counting the box's live pytest
processes and adopting the launch that landed** (`one driver per desktop`); `refuse_if_busy` gates before the
self-test/arm stage and again at the launch, using the process count - deploy.sh's busy check asks a marker
*file*, and files go stale when runs are cut by reboots; `--allow-busy` is the opt-in override.

**(4) A compositor that cannot paint windows is lab state, and the driver must see it before a suite does.**
final5 (`a17d03`) ran alone on a fresh boot and still lost most visual items: `alive=True, boxes=6` (the app
lives, the launch changes 18x6 px), sidebar labels unreadable, and a slider crop the model described as
*"abstract lines and dots ... rather than a slider"*.  The journal answered: 24 ×
`Failed to render texture ... import for wrong devices DrmNode { dev: 57984 }` with
`modifier: Unrecognized(72057594037927951)` - on this hybrid-GPU box the compositor failed to import
nvidia-modified client buffers, so **windows existed but painted nothing**.  The same boot's log also proves
the dialog dismissal working (`[cosmic] blocking dialog ... sent its cancel key`) - after that fix the residue
was no longer the dialog but the GPU state.  Earlier boots of the same day painted fine, so the lever is the
box, not the code; but a red from an invisible window is a product lie, so lab-run now counts the boot's
failed imports in the journal (the user can read it - measured), reboots once and re-asks, and **refuses** a
still-blind session.  One test-side fault fell out of the same run:
`test_power_mode_change_is_witnessed_by_the_daemon` read `result.data["witness_changes"]` before asserting
`result.success`, turning an honest tooling failure into a `KeyError` - verdict first, bookkeeping after.

Two rungs in the same ladder, stated plainly: the *product* verdicts come from witnesses (daemon, ink, diff);
everything about the *box* - sessions, dialogs, GPU state - is the driver's to see, name, and refuse on.
Silence about the second kind is how the first kind gets polluted.

**(5) `\\$` inside a double-quoted ssh string expands at the *driver* - the busy-count helper ran pgrep on
the workstation and mangled the box's command (final6).**  The new `live_pytest_count` was written
`"c=\\$(pgrep ...); [ -n \"\\$c\" ] ..."`; inside double quotes `\\` emits a literal backslash and **frees
`$(`**, so the substitution ran here, not there - and `\\$c` expanded locally into `set -u`'s teeth:
`line 45: c: unbound variable`.  The box got a mangled command, the "did this attempt land?" count read
garbage, the adoption never fired, attempts 5 and 6 each printed `started`, and two suites plus their
cleanups collided again (sudoers removed under a still-running wrapper, no report, an honest `UNKNOWN`).
Fix: the single-backslash form, echo-tested on the box (a clean `0` there, re-verified before shipping);
pinned across both driver scripts: no code line may carry `\\$` in a double-quoted context.  The lesson
generalizes the launch-line finding from earlier the same day: **a remote substitution is judged by what
the box prints, and shipping its quoting starts with echo-testing the exact string on the box.**

**(6) final7 is the run the night was for: 33 outcomes, three grammars, every one backed by a witness.**
Bundle `20261228T105940Z-b50259` on a gate-passed session: **14 passed** (both panel auto-hide items, both
panel sliders, opacity, power page + daemon witness, amplification ×2, appearance mode ×2, dock-switch
writes-its-key, sound rows); **3 skipped as tooling gaps** named as such (display-tile aims unproven - "a
tooling gap, not a statement about the control"; balance-preservation precondition unavailable); and **3
failed as real claims**: dock auto-hide *wrote its key* (that item passed in the same run) with the tiled
precondition established, yet the dock strip moved **0 px** in 1.5 s; and the balance disc *visibly moved*
(x 1270→1235, ratio 0.5→0.289) while the daemon's channels stayed `{front-left: 12, front-right: 10}` -
"the control draws and nothing is sent, which is the failure this split exists to catch".  Those three are
new against `12ec49` (33/33 the same afternoon) on a box that spent the night in GPU turmoil, so they are
**not declared product findings until they reproduce on a fresh gate-passed session** - a targeted six-item
re-probe (`test_dock_autohide`/`test_display_rearrange`/`test_sound_balance`) carries that question.
One more quiet lesson from the same night: the watcher's budget was exactly the hour its own comment said
the collection exceeds, so a healthy still-running suite got an honest-but-needless `UNKNOWN`; the default
is now two hours, pinned.  The watcher rejoined the live run and returned the verdicts - "watch at any
point" working as designed.

**(7) A finished run counts zero.**  final7's first launch ran the collection to completion while the launch
loop sat between attempts; the next attempt saw `0 pytest processes`, read that as "nothing landed", and
launched a second pytest.sh - which resumed the *finished* bundle and ran 69 more minutes.  Three defenses
worked in sequence: the box's busy gate refused my next command ("the box reports 1 pytest process(es)"),
the stray was killed with `b50259`'s report untouched, and the loop now adopts on either signal - a live
process **or a pointer that moved from the pre-launch baseline**, because the pointer is the run's identity
and it does not care whether the run is still working.  Pinned.

Correction added the same night, after the `py-spy` lesson below: the "stray" pytest I killed at final7
turned out to be **archiving** (`ReportWriter.archive`, a 639 MB bundle), and the kill truncated
`20261228T105940Z-b50259.tar.xz` (`xz -t`: unexpected end of input).  The bundle directory - the actual
evidence - survived intact; the archive was regenerated from it (`xz -t` afterwards is the check).  A kill is not free even
when the report is safe: *finishing counts as running* applies to the compression pass too.

**(8) A session can decay component by component, and a red against a missing component is a lie twice
over.**  Probing the 24.04 box after repro runs: `cosmic-panel` was alive and the *top* panel rendered,
but the model read both outputs' bottoms as "a solid black bar without any icons" - **no dock was drawn**,
while the Dock config folder, the settings row and the `autohide` key all still worked - and later the
ALSA card itself vanished from PipeWire, leaving only `auto_null`, which answers volume queries like a
real device.  Both dock auto-hide "failures" (`b50259`/`82da46`, 0 px) measured a strip that held no dock;
the afternoon pass (`12ec49`) measured a real dock moving tens of thousands of px.  A red must claim
something about the product, so the items now *see their subject*: `dock_present` (three-state classifier,
model gates only whether to measure; not-drawn and cannot-tell both skip) and `device_state` treating
`auto_null` as no device.  Recovery for a decayed session is the box, not the code - the reboot ladder
already in lab-run is the lever.

**(9) The audio checks have a manual method, and it disagrees with the automated state.**  Asked how the
audio items get checked by hand: "opening more than one YouTube video in Firefox tabs" - several real
streams holding the sink live while listening.  Every automated reading so far, including the balance
presses that left the channels stuck at `{front-left: 12, front-right: 10}`, was taken with **both sinks
SUSPENDED** on an idle desktop.  That is a different machine state, and a claim made only in it is not
yet a claim.  So the `sound_page` fixture now reproduces the manual method's *structure* - two concurrent
streams, deterministically as looping `pw-play` tones instead of browser and network - and prints
`sink_states()` with every run, so every witness answer can be read in the state it was taken in.  The
six-item re-probe (`cosmic-2404-repro2`) carries the question: dock verdicts against a dock that is
actually drawn, balance against a live sink - or named skips saying why not.

**(10) repro2 (`33f78f`) answered in three grammars, and the new gates showed their worth in the field.**
Dock items: **skipped** by the presence gate with the model's fixed-shape answer in the reason
("`DOCK: NO none` ... no visible application icons") - no more reds about an undrawn strip. Display
tiles: **passed** - the aim tooling recovered in a fresh session, as suspected. Balance: **failed a
third time, and this time under the manual method's own conditions** - the fixture's two tones had the
analog sink `RUNNING` (`states={'...hdmi': 'SUSPENDED', '...analog': 'RUNNING'}` in the log) and the
channels still never moved (`{front-left: 12, front-right: 10}`) while the disc visibly did. One
confound was still open: all three reds were against the analog sink, and the afternoon pass may have
run against HDMI - so a scope run follows with `pactl set-default-sink` aimed at HDMI, which either
narrows the defect to the analog sink or widens the claim to the row itself. The dock's absence was
repaired at the box level (panel `entries` re-registered `Dock`; the folder had survived all along).

One more thermometer lesson about my own impatience: the busy gate refused a launch while repro2 was
**still finishing**, and I suspected a stuck process again - `py-spy dump` closed the argument with a
stack, not a guess: `ReportWriter.archive` was xz-compressing a 227 MB bundle under `nice 12`
(the 639 MB `b50259` had taken ~20 min). "Finishing counts as running" was right; the process was
working. The same tool would have saved the final7 archaeology minutes - a stack is a witness, a
top-snapshot is a rumor.

**(11) The balance defect, scoped by witnesses all the way down: the row draws and sends on HDMI, and
draws without sending on the analog output.**  Three reds (`b50259`/`82da46`/`33f78f`) pinned the analog
sink; setting the server's default to HDMI, the *same item* passed (`fe8e35`): channels 40/40 → 40/34 →
34/40 → 40/40, settled in one attempt, disc and server agreeing.  The afternoon pass (`12ec49`) is
explained by the same fact in retrospect - its witness read `{40, 40}`, which is that box's **HDMI**
volume.  And the thermometer closed the last escape: with the card healthy on a fresh boot,
`pactl set-sink-volume … 60% 20%` on the **analog** sink answers `front-left: 60%, front-right: 20%` -
the device and server can carry a per-channel difference and the witness sees it.  Device healthy,
server healthy, witness healthy; the row still moves nothing on that device in three independent
sessions, live-sink and suspended-sink alike.  That is a product defect: **on this box's analog output,
the Balance row changes the disc it draws and sends the sound server nothing.**  It is the second
named product red, alongside 26.04's `*_to_integrated → compute` family.

The dock family closed the other way - as lab repair, not product: re-registering the panel
(`entries` back to `["Dock", "Panel"]`) repainted the dock, and `5210a1` passed all three dock items,
the two auto-hide ones on a dock the presence gate had *seen*, with real strip movement measured.  The
preservation item (a volume drag must not reset the balance) also passed for the first time - it cannot
be tested at all until the balance can be established off-centre, which is exactly what the HDMI sink
makes possible.  `cosmic-2404-close` runs the whole 33-item collection at the final digest to bind it
to one bundle.

**(12) "A second display plugged in" became a precondition the harness can establish.**  The ask came
from the person on the box: *give the framework the capability to enable that external display*.  The
verb was the compositor's own - `cosmic-randr enable|disable`, measured live on 26.04 moving HDMI-A-1
between `(enabled)` and `(disabled)` with `list` agreeing - the same state the Displays page's
`Enable display` toggle drives.  Into the framework as `set_enabled()` (re-read after every call;
**rc=0 without a state change is a failure**; never raises; remembers `was` so the caller can restore)
and `workflow.enable_display` with a registered cleanup, and the arrangement fixture now *establishes*
the second-display precondition before it would skip.  The first probe of this feature committed my own
residue sin: reading `(enabled)`, then my restore line flipping it to disabled - the discipline applies
to probes.  Offline pins cover every failure path; 26.04's close run is the field test: HDMI deliberately
disabled at launch, the run's own fixture expected to bring it up.

**(13) A killed driver never "completed"; and two drivers on one box is the collision the gates
describe.**  The harness reported the first `cosmic-2604-close` launch "completed, exit 0" while its
driver process was very much alive - I launched a second, and the box's arm stage correctly refused,
naming the first attempt's still-running self-test pytest.  Every confusing "kex reset" in between was
that collision, not sshd.  Two rules: after killing a driver, **pgrep is the truth, the notification is
a rumor**; and one driver's output goes through `tee` to a file I control, because two long runs'
harness captures came back empty or partial and the box-side logs had to reconstruct them.
The one self-test red (`1 failed, 276 passed`) was a **pin bug, not a driver bug**: the busy-gate
ordering assertion searched for the bare phrase `offline self-tests` and found the driver's *header
comment* - first-occurrence matching against prose - while the gate sat exactly where it has always
been, ahead of the stage's echo.  Pinned by anchoring on `echo "### $HOST: offline self-tests`.

**(14) Overlapped displays: the harness caused a product bug, then made it reproducible on purpose.**
`cosmic-2604-close2` died at preflight - "cosmic-randr, xrandr and GDK all failed" - and the two
first guesses (a slow compositor, a missing session environment) were both wrong: the live parse
said `eDP-1 (enabled) Position 2560,0` and `HDMI-A-1 (disabled) Position 0,0` - **a disabled head
KEEPS its position**, so the (0,0)-anchored primary search found only the disabled head and every
resolver refused a perfectly visible desktop.  Geometry now takes the single enabled output as
primary wherever it sits (with `LAST_GEOMETRY_SOURCE` naming the fallback), and refuses honestly
when two heads are live and none holds the origin.  Then the physical bug: repairing eDP-1 back to
(0,0) and letting the enable-workflow bring HDMI up landed **two enabled heads on one origin** -
the compositor accepted it and the monitors overlapped (screenshot 2560x1440, one logical screen
stacked).  Reproduction is now a test, not an anecdote: `layout_report_boxes()` classifies any
arrangement - CONTIGUOUS / GAP / OVERLAP / MIRROR-LIKE, with *touching* rather than bounding-box
arithmetic so different-height side-by-side panels are normal, and disabled heads never counted -
and `tests/cosmic-settings/test_display_overlap_gap.py` re-runs the exact incident steps (disable
the head at the origin, move the panel onto it, re-enable) expecting OVERLAP, plus a page item that
dragging one tile onto another must not stack the outputs.  A pass on the reproduction item means
*witnessed and restored*, not *allowed*: the product claim is the recorded witness.

**(15) The lab boxes happen to be immutable-overlay installs - and the framework must not assume it.**
`findmnt /` on 26.04 reads `subvol=/@overlay-wrangler`: the boxes run an `immutable` Pop!_OS scheme
(their own CLI, documented in the holodeck project on the dev box) with base/recovery/init/name
overlays, and the box's own verbs return a drained box to a fresh state: `switch init` + reboot
(never reset the overlay you are running in - from *outside*, the tool's delete/re-snapshot is
immediate), `reset <name> --from recovery` (**the default source is the *running* overlay** -
without `--from` it freshens onto itself), `switch <name>`, reboot, re-provision.  A working
freshen driver was written and then **deleted** - on instruction, nothing from this project goes
into the holodeck project, which stays purely a *reference* for how the box's `immutable` command
works (its man page on the dev box, `holodeck/immutable.1`, is what the grammar above was verified
against).  The framework's only contract about a target box is "ssh-able, deployable,
armable" - tying it to one lab owner's ISO design would make portability a claim instead of a
property.  What stays in the framework is the knowledge (this entry): when a lab box has
accumulated too much state, *ask the box* how it wants to be reset.

**(16) The sound precondition buzzed; loudness is now a rule, and resources come from the server.**
The Sound items' "two live streams" precondition played two **120-second sines at -13 dBFS**
through whatever volume the sink sat at - "a really annoying buzz that gets really loud", said by
the person sharing the room with the box, with three rules: don't, never probe at 100% volume,
and don't run probes longer than verifying the slider needs.  The fix is `assets/probe-chime.mp3`
(two soft plucks, silence between, ~-31 dBFS peak, loops; synthesized quietly even when the asset
is missing), a sink dropped to 30% for the streams' duration and *restored* when they stop, and
`pw-play --loop` with a shell-loop fallback for releases lacking the flag.  The streams exist to
keep a stream on the Applications sub-page and the sink out of SUSPENDED - a quiet chime proves
exactly as much as a buzz.  The asset's canonical home is the **hub server's `/resources/`**:
boxes resolve resources cache -> hub -> repo copy -> fallback (`config.json: resources.base_url`),
and `docs/hub-design.md` now carries the manual-test registry too - manual items are *registered*,
and while registered the box collects evidence plus a verbatim `apt-cache policy` block, because
Pop version strings embed the source commit (`1.12.0~...~24.04~33991c1`), so a recorded version is
a recorded commit.

