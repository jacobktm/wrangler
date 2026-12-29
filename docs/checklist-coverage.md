# Checklist coverage

Every applicable item in the upstream test checklist
([`system76-power/TESTING.md`](https://github.com/pop-os/system76-power/blob/master/TESTING.md))
maps to exactly one test, and every test maps back to an item. This page is that
mapping, so a run report can be read as "here is what the checklist says, here is
the test that proved it, here is the evidence the test kept".

Collection count: **53 items** for `./pytest.sh system76-power`
(`tests/system76-power/`: 23 in `test_cli_full.py`, 24 in `test_gui_profile.py`,
5 in `test_brightness.py`, 1 in `test_perf_profile.py`).

## How this page becomes a dashboard page

The tables above are the human record, and the hub reads them - with one correction, made on 2026-12-29: these
tables are no longer the **source of truth**. `scripts/checklist_join.py` builds `checklists/<suite>.json` from the
upstream documents themselves (`docs/upstream/<suite>-TESTING.md`, vendored with a sha256 and drift-checked by
`scripts/check_upstream.py`), and joins coverage to a checkbox line only when a test module **names that line** -
an explicit `CHECKLIST = {<upstream text>: [<ids>]}` declaration, or the line quoted verbatim in the module's
docstring. The generator that used to align coverage **by row position** (`scripts/checklist_map.py`) is deleted,
and the misjoins it produced are why: it put `test_display_rearrange.py`, a monitor-dragging test, on the Dock's
checkboxes "Changing position on screen works." and "All Style settings take effect as expected."

The **mode decisions** still come from `checklists/decisions.json`, each with a date and a reason, because "the
touchpad half is manual" is a measurement about libinput's touch pipeline and not a preference.
`python3 scripts/checklist_join.py --check` fails when a manifest no longer matches the tree, and
`tests/test_hub_checklist.py` pins the same agreement from the other side, so a checkbox edited here and not
regenerated fails a test instead of becoming a wrong claim in front of a reviewer.

`/coverage` on the hub then renders one row per checklist item: its mode, the test that covers it (or the words
saying none does), the newest verdict the store holds for it, and the evidence behind that verdict. Three absences
stay distinct - **no test covers this item**, **no verdict recorded**, **manual by decision** - because they are
three different kinds of work.

## The A/B rule: an item is a regression result when both builds have a verdict

Added 2026-12-28 at the owner's request, because "the Sound items pass" is not a regression statement: it is a
comparison, and a comparison needs both sides. For every suite, the hub holds a declared **baseline build (A)**
and **candidate build (B)** - package version and source commit, editable per box on the Settings page - and:

* each item's row on `/coverage` shows its newest verdict **on each side**, and the counts are split into
  `paired on both builds` / `baseline (A) only` / `candidate (B) only`. A one-sided item is a single observation,
  and the page says so rather than folding it into either total;
* before a suite is armed, the worker asks the box `apt-cache policy` for the packages that suite is a claim
  about and compares against the declaration: **matched**, **mismatched** (refused, before anything is launched),
  **not declared**, **not recorded**, **unverifiable**. See `docs/hub-design.md`;
* closing a gap means putting the box on the other build. Unticked, the hub names the command
  (`sudo apt install --allow-downgrades cosmic-settings=<version>`, or `sudo dpkg -i <held package>` when that side
  is declared as a `.deb` on the Resources page) and leaves the machine alone. Ticked on the submit form, the hub
  runs that install itself through `scripts/switch_build.sh`, proves the version from the box's own answer,
  reboots, waits for the session, and records each step - including the case where neither the archive nor a held
  file can provide that version, which stops the pair with that sentence rather than running on a build nobody
  declared. See `docs/hub-design.md`.
* a verdict counts on a side only if the run that produced it was **verified** to be on that build. Verdicts from
  runs that never proved their build are tallied as `not attributed to a build`, because "this passed" and "this
  passed on the build under test" are different claims.

Worth stating plainly: for most items, A is whatever was installed before the update under test, and the lab has
not been recording both sides until now. Where only B has ever run, `/coverage` will say so - that is the point of
the page.

## CLI checklist


| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profiles can be queried and set | `test_cli_full.py::test_power_profiles_can_be_queried_and_set` | `cli.power_profiles_can_be_queried_and_set` |
| Switchable graphics can be queried (`switchable` / `not switchable`) | `test_cli_full.py::test_laptop_switchable_graphics_can_be_queried` | `cli.laptop_switchable_graphics_can_be_queried` |
| Discrete graphics power state can be queried and set | `test_cli_full.py::test_graphics_power_query_set` | `cli.graphics_power` (guarded item - see [Testing Discrete GPU Power](graphics-power-off.md)) |
| Integrated → NVIDIA | `test_graphics_transition[integrated_to_nvidia]` | `cli.graphics_transition.integrated_to_nvidia` |
| Integrated → Hybrid | `test_graphics_transition[integrated_to_hybrid]` | `cli.graphics_transition.integrated_to_hybrid` |
| Integrated → Compute | `test_graphics_transition[integrated_to_compute]` | `cli.graphics_transition.integrated_to_compute` |
| NVIDIA → Integrated | `test_graphics_transition[nvidia_to_integrated]` | `cli.graphics_transition.nvidia_to_integrated` |
| NVIDIA → Hybrid | `test_graphics_transition[nvidia_to_hybrid]` | `cli.graphics_transition.nvidia_to_hybrid` |
| NVIDIA → Compute | `test_graphics_transition[nvidia_to_compute]` | `cli.graphics_transition.nvidia_to_compute` |
| Hybrid → Integrated | `test_graphics_transition[hybrid_to_integrated]` | `cli.graphics_transition.hybrid_to_integrated` |
| Hybrid → NVIDIA | `test_graphics_transition[hybrid_to_nvidia]` | `cli.graphics_transition.hybrid_to_nvidia` |
| Hybrid → Compute | `test_graphics_transition[hybrid_to_compute]` | `cli.graphics_transition.hybrid_to_compute` |
| Compute → Integrated | `test_graphics_transition[compute_to_integrated]` | `cli.graphics_transition.compute_to_integrated` |
| Compute → NVIDIA | `test_graphics_transition[compute_to_nvidia]` | `cli.graphics_transition.compute_to_nvidia` |
| Compute → Hybrid | `test_graphics_transition[compute_to_hybrid]` | `cli.graphics_transition.compute_to_hybrid` |

The twelve transitions are the edges of `GRAPHICS_CHAIN_ORDER`
(`workflows/system76_power/graphics_transitions.py`), a closed circuit in which
every directed pair appears exactly once. It is rotated at collection time to
start from the mode the machine is actually in, which is why the run needs no
priming transition and no extra reboot (see
[Reboot Handling](reboot-handling.md)). Every edge is therefore present in every
run, whichever mode the machine starts in.

## GNOME Shell checklist

| Checklist item | Test | Item id recorded in the bundle |
|---|---|---|
| Power profile can be switched, and the dots are correct | `test_gui_perf_profile_transition[…]` × 6 (every ordered pair of the three profiles, `PERF_PROFILE_CIRCUIT`) + `test_detect_power_profile`, `test_open_power_settings` | `gui.power_profile_transition.<src>_to_<tgt>`, `gui.power_profile_detect` |
| A power profile change from the CLI is reflected in the extension | `test_cli_profile_reflected[…]` × 6, aggregated by `test_cli_profile_reflected_in_extension` and `test_cli_profile_change_reflected_in_extension` | `cli.profile_reflected.<src>_to_<tgt>`, `cli.profile_reflected` |
| Switching to balanced with brightness maxed drops brightness to 50% | `test_brightness_balanced_max` | `brightness.balanced_max` |
| Switching to battery with brightness maxed drops brightness to 10% | `test_brightness_battery_max` | `brightness.battery_max` |
| Switching to balanced with brightness minimized leaves it alone | `test_brightness_balanced_min` | `brightness.balanced_min` |
| Restarting the daemon with a balanced default leaves brightness alone | `test_brightness_daemon_restart` | `brightness.daemon_restart` |
| After a reboot, brightness is what it was | `test_brightness_preserved_across_reboot` | `cli.brightness_restart` (the workflow's id, kept for continuity with earlier bundles) |
| Integrated → NVIDIA, GUI | `test_gui_graphics_transition[integrated_to_nvidia]` | `gui.graphics_transitions` |
| Integrated → Hybrid, GUI | `test_gui_graphics_transition[integrated_to_hybrid]` | `gui.graphics_transitions` |
| Integrated → Compute, GUI | `test_gui_graphics_transition[integrated_to_compute]` | `gui.graphics_transitions` |
| NVIDIA → Integrated, GUI | `test_gui_graphics_transition[nvidia_to_integrated]` | `gui.graphics_transitions` |
| NVIDIA → Hybrid, GUI | `test_gui_graphics_transition[nvidia_to_hybrid]` | `gui.graphics_transitions` |
| NVIDIA → Compute, GUI | `test_gui_graphics_transition[nvidia_to_compute]` | `gui.graphics_transitions` |
| Hybrid → Integrated, GUI | `test_gui_graphics_transition[hybrid_to_integrated]` | `gui.graphics_transitions` |
| Hybrid → NVIDIA, GUI | `test_gui_graphics_transition[hybrid_to_nvidia]` | `gui.graphics_transitions` |
| Hybrid → Compute, GUI | `test_gui_graphics_transition[hybrid_to_compute]` | `gui.graphics_transitions` |
| Compute → Integrated, GUI | `test_gui_graphics_transition[compute_to_integrated]` | `gui.graphics_transitions` |
| Compute → NVIDIA, GUI | `test_gui_graphics_transition[compute_to_nvidia]` | `gui.graphics_transitions` |
| Compute → Hybrid, GUI | `test_gui_graphics_transition[compute_to_hybrid]` | `gui.graphics_transitions` |
| A switchable-graphics change from the CLI is reflected in the extension | `test_cli_graphics_reflected_in_extension` + `test_detect_graphics_mode` | `cli.graphics_transition` (aggregate), `gui.graphics_mode_detect` |

The GUI transition tests drive the same phase machine as the CLI ones - the mode
is changed by clicking the panel instead of by `system76-power graphics <mode>`,
and both then verify visually - so the two sets cannot drift in what they claim
to have proven. Both skip rather than fail when they do not apply, which is what
"not applicable" means in a run report.

Two different gates apply to two different halves, and conflating them would
either drop applicable checks or keep inapplicable ones:

- **Hardware switchability** - `probe_switchable()`, asked through
  `system76-power graphics` - gates the transition machinery itself
  (`_transition_skip_result`, called by both chains). A machine that does not
  switch skips all 24 transitions: the 12 CLI ones directly, the 12 GUI ones
  because a mode cannot be clicked into existence.
- **The flavor's graphics UI** - `PlatformFlavor.supports_graphics_switching()`,
  asked by `_supports_graphics_ui()` - gates the 12 GUI transitions only
  (`pytest.skip("no graphics-switching UI on this flavor")`). Pop!_OS 24.04 -
  COSMIC - returns `False` there while its hardware *is* switchable, so a
  24.04 run skips 12 items and still runs the 12 CLI transitions; only
  `test_detect_graphics_mode` runs without requiring the visual read.

That split is deliberate: "the desktop has no panel that shows the mode" says
nothing about whether the mode can be changed, and treating it as if it did would
drop 12 checklist items on a machine where every one of them applies. It is also
why adding a release never means editing these tests - the flavor declares the
capability, the hardware declares the switchability.

How a skip should look in the bundle, and how to tell it from a check that
quietly verified nothing:

- `test_report.txt` has a `Skipped:` section naming the test and the reason
  (`not switchable`, `no graphics-switching UI on this flavor`, ...);
- the item's entry is `[SKIPPED]`, not `[UNKNOWN]`;
- an item that is neither passed, failed, nor skipped is listed under
  `Evidence with no passing verdict behind it`, and that list - not the pass
  count - is what says whether a run proved the checklist or merely ran tests.

A capability skip is a normal outcome, not a soft failure: on Pop!_OS 24.04 the
12 GUI transitions skip on purpose, and a run that reported them as unresolved
would look like it had verified nothing.

## Target status: what has actually been run, where

Coverage claims are only as good as the machine they were measured on, so this is the
running record per release, with the artifact that backs each line.

| target | status | evidence |
| --- | --- | --- |
| Pop!_OS 22.04 (GNOME, X11) | **run, complete** | run `20261211T213624Z-7c6a51`: 53/53 items with a verdict, 0 unresolved, bundle audited by `scripts/audit_bundle.py` |
| Pop!_OS 24.04 (COSMIC) | **run, complete** | run `20261221T171445Z-ac3976`: 41 items - 39 passed, 2 failed (`cli.graphics_power`, `cli.graphics_transition.pre_power`, one product fault: `graphics power off` wedges the daemon and leaves kernel workers in D state); 78 tests with `not_run: 0` across **15 boots**; audit reports 196 evidence files, 0 missing, 0 flagged. See `docs/run-record-2026-12-21.md` |
| Pop!_OS 26.04 (COSMIC) | **run, complete** | run `20261221T182038Z-004ef6`: 42 items - 37 passed, 5 failed; 84 tests - 67 passed, 4 failed, 13 skipped, **not_run 0** across **13 boots**; audit reports 196 evidence files, 0 missing, 4 flagged. Failures: the `graphics power off` wedge (`cli.graphics_power`, `cli.graphics_transition.pre_power`) and, new to 26.04, every `->integrated` transition ending in **compute** mode (`hybrid_to_integrated` before=hybrid after=compute; same for nvidia and compute). Preflight measured `os_id=pop-26.04 flavor=popos`, 2560x1600 frame vs 1707x1067 click space at 1.5x. See `docs/run-record-2026-12-21.md`. **Post-rebuild re-run** `20261225T063640Z-4e05f3`: the every-`->integrated`-ends-in-**compute** finding held on the rebuilt box too (three transitions, rc=0, two query confirmations each — two installations now, so it is not a box artifact), the `graphics power off` wedge did **not** recur, and the remaining red is now fully triaged as **this harness's gap, not the product's**: the checklist validates a profile change **through the panel applet**, and on 26.04 the harness's stored clicks (x 0.955) toggle a Do-Not-Disturb style menu — the frames' "notification panel" — while the applet holding the Battery/Balanced/High-Performance rows hangs off the **battery icon** (norm 0.9627). Mapped by click+frame-diff, rows measured with the daemon as witness (Battery 0.090..0.120, Balanced 0.130..0.150, High Performance 0.160..0.190), new `pop-26.04` flavor + `Coords.POP_26`; the sweep gate's frame-vs-primary normalization bug (`menu_box`) fixed on the way. **Then green through the applet itself:** stored coordinates validated by effect 3/3 against the daemon (`~/logs/pop26-validate.log`), and `tests/system76-power/test_gui_profile.py` at digest `fa1b2d32` — bundle `20261225T132123Z-a7f8d2` — **11 passed, 1 failed, 12 skipped**, the skips being the graphics rows this applet does not have (`supports_graphics_switching()` False, so those items stay CLI-covered on 26.04 rather than claimed as GUI-verified). The one failure was reading the applet back, not driving it: `crop_active_display()` could not resolve the active display on a two-output box, fixed by cropping the output at the layout origin (where COSMIC draws the tray and its menus) with the guess logged, and that item then passed, reading `balanced` on its first attempt (bundle `20261225T160416Z-949853`). So the checklist's "change the profile in the **panel applet**" items are witnessed on 26.04 through the applet.  Two things from that run owe recording: it split **3 product
failures** (every `->integrated` transition ending in compute, again) from **9 of the harness's own making** - a
row fraction measured on a 1440 px output applied to a 1067 px one, with the run's own log showing the daemon
never moved.  And bundle `20261225T234511Z-4bf292` is **discarded**: a manual sweep of mine was clicking the same
desktop and switching profiles while it ran, and its verdict table came out looking perfectly normal - which is
why `recovery.suite_is_running()` now stands in front of `pytest.sh`, the preflight, the row measurer and
`deploy.sh`.  On this box the applet items need **one enabled output** (HDMI-A-1 at scale 1, `cosmic-randr
disable eDP-1`): with two, which output COSMIC normalizes a normalized click against moved between sessions, and
the applet's rows are not the same geometry on the 1.5x panel - a sweep of y 0.08..0.30 there found **no row at
all**.  See `docs/run-record-2026-12-25.md`.  **Then clean, on that arrangement:** run
`20261226T000157Z-6a6f54` at digest `c87129ab` - **37 passed, 3 failed, 13 skipped, `not_run: 0`** over 53 items,
one boot.  Every applet item passed in the full suite, including all six
`test_gui_perf_profile_transition` halves and `test_cli_profile_change_reflected_in_extension`, so the nine
failures that run's predecessor had from the click-space/output mismatch are gone - which is the confirmation
that they were the harness's, not the product's.  The three that remain are the product finding, witnessed three
times over in the same run: `verify: current='compute' target='integrated' match=False` for
`hybrid_to_integrated`, `nvidia_to_integrated` and `compute_to_integrated`, with the pre-reboot persisted state
reading `'phase': 'rebooting', 'current': 'integrated'` - the transition is **accepted and read back before the
reboot**, and the box comes up in compute. |

Two runs at the same digest, one per box, with the destructive/reboot half **enabled**
(`RUN_DESTRUCTIVE_TESTS=1`, forwarded by `scripts/lab-run.sh`):

* **24.04, bundle `20261227T104030Z-796326`: `run status: passed`, 53 outcomes, `not_run: 0`, `deselected: 0`, no
  item without a verdict behind it.**  All nine edges of the graphics chain passed across real reboots, as did both
  brightness items that cross one.  This is the checklist's "every transition edge, on a machine that really
  reboots" evidence for 24.04.
* **26.04, bundle `20261227T103944Z-b44cf9`: `run status: failed`, 53 outcomes, `not_run: 0`, `deselected: 0`.**
  Five failures, two kinds: the three `*_to_integrated` transitions are the product finding (fifth corroboration);
  the two `test_cli_profile_reflected[…_to_performance]` items were **a false failure of mine** - the applet's check
  mark sits on High Performance (mark ink y 258-265, inside that entry's ink 248-279) while the vision model answered
  `battery` for the whole desktop, and that word is in the flavor's expected set, so the read was accepted.  The item's
  witness is now a **measured mark position** with the label read on a one-row crop; a model word alone can no longer
  fail it, and an unmeasurable mark comes back as *no witness* (skipped, `verified: None` persisted) rather than as a
  product verdict.  **Re-run after the fix, bundle `20261227T155456Z-fa5199`: 7 passed, `not_run: 0`** - both
  `*_to_performance` items pass with `witness: 'measured check mark'`, the mark measured inside the entry whose label
  reads `performance`, four other mark-ink regions excluded because what they say is not a profile name.  Recorded in
  full in `docs/run-record-2026-12-27.md`.  **24.04, bundle `20261227T193126Z-8292e1`: 7 passed, `not_run: 0`**, all
  six transitions with `witness: 'measured check mark'` after the verified-open search found the drifted tray (the
  panel's output and icon pitch change between sessions - `probes/tray_locator.py`), so the claim holds on both
  flavors with the mark measured from ink.
  **The set leg, re-taught by the boxes.**  Four geometric designs for the applet click - stored fraction,
  measured-band click, calibrated offset, and the search's own first run - each failed on measured grounds
  (bundles e81a9b, bb13a5/9dcd08/201312, 66a598, 150b43): the COSMIC pointer-to-frame mapping is
  **non-monotonic** (aim y 202 lands above aim y 62), scaled arrangements put frame-derived fractions on the
  desktop, and a profile already at the target made no-op clicks score as successes.  The setter is now a
  **search with the daemon as oracle**: aim x anchored on the click that opened this menu, a different profile
  primed via the CLI, aims seeded from the labeled rows plus offsets, the daemon adjudicating every click, the
  whole staircase (aims, before/after pairs, answers) archived pass or fail, exhaustion labeled `tooling` ->
  skip.  Green on both flavors: 26.04 `20261228T045836Z-285598` and 24.04 `20261228T035630Z-d88c37`, six
  transitions each, every hit a `before != after` click corroborated by the measured mark.
* **Whole-suite runs at the final digests.** 24.04, bundle `20261228T063832Z-a727bb`: **`outcomes: 53, not_run:
  0`, run status passed, no item without a verdict** - nine CLI graphics edges green across real reboots (which
  pins the `*_to_integrated`-lands-on-`compute` defect as **26.04-specific**), the reboot guard firing under the
  25-boot chain, all six GUI perf transitions green under the searching setter with measured-mark witnesses.
  26.04, bundle `20261228T035515Z-274ddf`: `outcomes: 53, not_run: 0`, **all six GUI perf transitions passed**;
  its only failures are the product finding - all three `*_to_integrated` edges end `current='compute'` (seventh
  corroboration), while the other seven graphics edges pass.  244 offline pins pass on-box at that digest.
  Provenance for earlier digests the same day: 24.04 `20261227T222630Z-e81a9b` (`outcomes: 53, not_run: 0` -
  nine graphics edges green; its four reds were my setter clicking a stored fraction `(0.955, 0.12)` onto an
  unverified panel while returning `success=True`) and 26.04 `20261227T205649Z-58fe5e` (reboot guard firing;
  two product reds, two model-word witnesses since replaced by measured marks, verified in
  `20261227T215817Z-f55c0f`).

The 26.04 failure is the same fault as the 24.04 one, so the two runs corroborate
each other rather than adding a second problem: `docs/cosmic-platform.md` carries the
journald sequence for both, including the `systemctl list-jobs` output that shows the
harness's own display-manager restore unit queued behind the wedged daemon.

The commands queued for the first 26.04 box, in order, all from this repository:

```bash
./pytest.sh --setup-only          # over ssh -tt, so the GUI session is reachable
sudo /usr/local/libexec/gui-testing-privileged kernel-guard status
python3 scripts/gui_preflight.py  # session, surface size, click surface, AT-SPI presence
python3 scripts/measure_menu_rows.py --y0 0.12 --y1 0.21 --step 0.045
./pytest.sh                       # expect 41 run / 12 [SKIPPED] on a COSMIC desktop
python3 scripts/audit_bundle.py <run-dir>
```

The expectation of 41 run / 12 skipped is a *claim to be checked*, not a result: it follows
from the 24.04 capability measurements, and 26.04 may differ. The first 26.04 run's job is
to report which of those assumptions carried over - most likely candidates for change are the
window-management verbs (`wmctrl` is replaced by `cosmic-tool` on COSMIC) and the settings
app's accessibility tree.

## Tests that exist to make the others trustworthy

These do not correspond to a checklist item, and are the reason a green run means
what it says:

| Test | Item id | Why it is there |
|---|---|---|
| `test_screenshot_permission` | - | A run that cannot screenshot cannot verify anything; it fails first and loudly instead of letting every later GUI read quietly degrade |
| `test_check_brightness` | `brightness.get` | Sanity read of the backlight interface the brightness checklist items depend on |
| `test_get_perf_profile_returns_valid_profile` | `cli.power_profiles_can_be_queried_and_set` (shared with the CLI profile item) | Asserts a queried profile is always one of the three names, so a parse error cannot look like a pass |

## What the bundle holds for each item

For every item id above, `items/<item-id>/<phase>/` holds the command records
(exact argv, return code, stdout, stderr, duration, attempt number), every
screenshot that was shown to the vision model, the prompt text, the raw reply,
the model's element detection, and the active-element crop. `manifest.json` lists
each item with its status and the paths of that evidence; `test_report.txt` is the
human-readable version written at the end. `resume/pytest-output.log` is the
run's full output across every boot. See
[Testing Guide](testing.md#view-artifacts).

A multi-boot run's later half is only the same run if the boot did not change what it was asked to do, so the generated
resume script re-exports the run's opt-ins - measured on both boxes on 2026-12-27, `resume/resume.sh` carries
`RUN_DESTRUCTIVE_TESTS=1` (along with `GUI_TESTING_RESUME_RUN`, `GUI_TESTING_RESUMED` and the helper path).  A resume
path that lost that flag would finish a 13-boot graphics run with a plausible "passed" covering only the items that
needed no boot, and nothing in the bundle would say so.

## New target: the COSMIC Settings regression checklist

<https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md> - 36 checkboxes in 14
subsections.  The item-by-item map, with the witness for each and the verdicts (28 automatable on
this box, 3 partial, 3 blocked on a device, 1 needing a detached runner, 1 needing one measurement),
is in [COSMIC Settings checklist](cosmic-settings-checklist.md).

Two things this target needs that the system76-power work did not: there is **no accessibility tree
on COSMIC** (no AT-SPI name on the session bus, `at-spi-dbus-bus.service` inactive), so the loop is
screenshot + OCR/detection + `dotool`; and clicks must be converted **per output**, because
`mouseto` normalises to the focused display while a screenshot is the whole layout.  Those primitives
are in the framework now (`harness/display/randr.py`, `harness/gui/{ocr,marks,framediff}.py`,
`harness/cosmic/{state,rows,capability}.py`), driven by `workflows/cosmic_settings/settings.py`.

### Items with a test, and the half each one actually witnesses

Collection count for `./pytest.sh cosmic-settings`: **33 tests in 11 files**, measured on 10.17.90.120 on
2026-12-25 (it grew from the **17 tests in 6 files** last measured by `--collect-only` on 2026-12-22: the three
Sound modules - volume, amplification, balance - and the Panel-slider file came after it), covering **7 of the
36 ids** plus the added regression probes.  Whole-suite runs of the old collection: `20261223T174628Z-3476fa`
on 24.04 - **1 failed, 15 passed, 1 skipped** - and `20261223T180402Z-196d4a` on 26.04 - **1 failed, 13 passed,
3 skipped**; the single failure in both was item 32's panel clock.

**The current collection, whole-suite, on 24.04: run `20261225T215842Z-a86baa` at digest `6ae5029a` - 31
passed, 2 skipped, 0 failed, `not_run: 0`, `Run status: passed`.**  Item 32's panel clock, red in both earlier
whole-suite runs, is green on this box now: all five `test_time_format` items passed, including
`test_seconds_appear_in_the_top_panel`.  The two skips are item 7's two mode halves, and the run states why:
clicking `Dark` on the Appearance sub-page wrote nothing - `witnesses moved 0, config keys 0 and
com.system76.CosmicTheme.Mode/v1/is_dark is still unset` - so the test refused to assert on a state it could not
establish.  That gap was closed the same day: the box's release default is dark with no key stored, so the fixture's
establishment click was hitting the already-selected mode; with the fixture fixed, both items passed (run `20261225T232624Z-11b058`), so the 24.04 collection is 33/33 run and green.  The two `test_display_rearrange` items ran and passed for the first time, which a
single-panel box cannot do at all: the 24.04 machine now has a second enabled output (see the 2026-12-25 run
record for what that cost in geometry bugs, and for the arrangement this run was taken on).
**26.04 has now run the same 33-item collection** (it was previously mapped against the 17-test one).  First pass,
digest `376fef5a`, bundle `20261226T015320Z-3112d8`: **27 passed, 3 failed, 3 skipped, `not_run: 0`**.  The three
skips are what a deliberately single-output box predicts (both `test_display_rearrange` halves - that coverage
stays on 24.04, where it passes - and `test_re_committing_the_stored_name_changes_nothing`, which needs the entry
affordance the preceding item could not establish).  All three failures were then traced to this harness and
fixed: two time-format items decided by an unreadable panel strip, and the amplification item asserting on a
stored key instead of effective state.  Re-running exactly those items, bundle `20261226T052609Z-3978a9`:
**4 passed, 0 failed, 0 skipped**, with the panel evidence in the bundle - `Workspaces Applications Dec 25,
10:30PM` before the toggle and `Dec 25, 22:30` after it, so the 24-hour claim is witnessed on 26.04 as well.

**24.04's whole collection at the current digest** (bundle `20261227T045247Z-055fd3`, digest `6a1348b2d2d600f5`):
**33 passed, 0 skipped, 0 failed, `not_run: 0`, `Run status: passed`** - every item of the checklist with a verdict,
and no item left without one.  Both `test_display_rearrange` halves ran (the box has two enabled outputs), and the
added balance-after-volume probe passed, which was the last standing skip on this box; its bundle also records why the
*accurate* slider tier is unavailable there - the pixel read sees only the accent fill on the volume row, never the
unfilled groove, so an absolute press cannot be aimed and the drag tier is used instead.  An earlier run at the previous
digest (bundle `20261226T063438Z-eaa5ff`, digest `93b92bc`) reported **31 passed, 1 failed, 1 skipped**, and its
placement record shows no placement problem anywhere - all 33 settings sessions opened in one launch on eDP-1 at
scale 2.  Both non-passing items there were traced to this harness and
not to cosmic-settings: the failure was my seconds pattern rejecting the clock `1:12:;04AM` that the page was
drawing (fixed by `_seconds_in`: punctuation-only tolerance, and `True`/`False`/`None` so "no seconds" and "cannot
read the seconds" remain different claims), and the skip is the added volume-drag probe on this box, reported with
the aim numbers it produced (`target 94, channels {'front-left': 49, 'front-right': 41}`) rather than as a sound
finding.  **Re-run at a later digest after the window-floor unification** (bundle `20261227T155504Z-12ec49`): again
**33 outcomes, all passed, `not_run: 0`, `Run status: passed`** - including both display-rearrange halves, the items
most dependent on adopting a real window rather than a panel-clock region, so the shared `_window_from_boxes` +
`MIN_WINDOW_AREA_PX` rule is green end to end on this box.

**The final digest at its hardest** (night of 2026-12-28, 24.04): the collection ran through a box in slow
failure - a keyring dialog over the sidebar, a compositor that imported no client buffers (24 journal failures,
gate now refuses such sessions), **no dock drawn**, and the ALSA card eventually vanishing from PipeWire.  Every
apparent red was resolved by *seeing the session state* rather than trusting the click: the dock items now skip
by the `dock_present` witness when nothing is drawn, and passed again after re-registering the panel at the box
(`5210a1`, real strip movement measured, 22-74 k px); the balance family split by device and that one **is** a
product finding: three reds against the **analog** sink (`b50259`, `82da46`, `33f78f`) - the disc moves, the
server's channels stay `{front-left: 12, front-right: 10}` - while the same items pass against **HDMI**
(`fe8e35`: 40/40 → 40/34 → 34/40 → 40/40, settled in one attempt; `5210a1` adds the volume-drag preservation
item), and the thermometer closes the attribution: `pactl set-sink-volume … 60% 20%` on that very analog sink
answers `front-left: 60%, front-right: 20%`, so device, server and witness can all carry the difference the row
does not send.  **On this box's analog output the Balance row draws its disc and sends the sound server
nothing**; on HDMI it works.  The audio items now hold the sink live with two concurrent streams - the manual
method's structure - and record `sink_states()` with every verdict.  (The afternoon's 33/33 passes above were
HDMI-default runs; their balance witnesses read `{40, 40}` - the HDMI volume - which is what makes the whole
history consistent.)  **Close-out at the same digest** (bundle `20261228T151356Z-6946a9`, after the panel
repair and the HDMI-sink scoping): **33 outcomes, 33 passed, `not_run: 0`, `Run status: passed`** - every item
green on one bundle: both display-rearrange halves, all three dock items on a dock the presence gate had seen,
both panel auto-halves, both sliders, opacity, the power page and its daemon witness, amplification ×2,
appearance ×2, the whole time family including the panel-seconds item, and the whole balance family (which is
why its analog red is a scoped defect and not a collection failure).

**(12) The person using the box caught what no verdict could: runs leave residue.**  "the tests don't reset
the probed values back" - and the box agreed: `show_seconds = true` long after its item passed, and
`6946a9`'s own log carried `[sound] WARNING: the sink was left at ...51%..., it was at 40% before this
test (restore reached=False ... after 10 read(s))` plus channels left skewed `{51, 43}` against `{51, 51}`.
A green collection and a dirty desktop are not contradictions: the *verdicts* witness the moment, the
*restores* are aim-based, and an interrupted run never reaches its `finally` at all.  Two fixes, pinned:

* **a restore is hygiene, so it uses the mechanism with no aim error** - `set_volume()` writes the value
  back with the server's own `pactl` command and verifies by re-reading it; the volume item and the
  independence item now call `_restore_backstop` in their `finally`, and both outcomes print;
* **the session reports its own residue** - an autouse session fixture baselines the probed config keys
  and both devices' channel state before the first test and prints `[residue] this run LEFT ...` or
  `[residue] none` at the end.  A single test's WARNING cannot see what another test, or a reboot, left
  behind; the session can.

The box itself was reset by hand (`show_seconds=false`, sink back to `40/40`), and the same night's
26.04 display probes add the state map for the Displays page: one display detected = rows only, no
tiles; second display **connected but disabled** = the full arrangement UI *plus* tabs, an
`Enable display` toggle and a `Mirroring` row - so "no arrangement area" (single) and "arrangement area
with a greyed tile" (disabled) are different page shapes, and the skip grammar added for
`detected_states()` is what keeps them different claims.

**26.04's whole collection at the current digest** (bundle `20261227T023558Z-b684db`, digest `367918661e5fcd09`):
**31 passed, 2 skipped, 0 failed, `not_run: 0`, `Run status: passed`** - the best 26.04 result on record, and the
first that leaves nothing of the checklist unverified except item 17.  The two skips are both
`test_display_rearrange` halves, stated as `item 17 needs a second display plugged in; this box reports
{'HDMI-A-1': (0, 0)}`: 26.04 runs deliberately one output, so that coverage stays on 24.04 by design.  Corrected
2026-12-28: "one output" was a **settings state, not a cable state** - the internal panel had been disabled on
the Displays page, which re-enables it at any time, so the skip wording was changed to distinguish *detected but
DISABLED* from *only one output detected at all* (`detected_states()`).  Measured both ways: with both enabled the
box is a normal two-output layout, and with the external display physically disconnected the Displays page is a
**rows-only page** - `Display options / Resolution 2560x1600 / Refresh rate 300 Hz / Variable refresh rate /
Scale 150% / Additional scale options / Orientation` - with no tiles, no output names and no
`Drag to rearrange them` area at all, which is why the rearrange items skip at the layout check before any
locator is involved.  The two
`Device name` items that had skipped there are now green (bundle `20261227T022839Z-27e37f`: 3 passed, 0 skipped, with
the affordance aim recorded as `(1704, 367)` snapped onto measured ink x 1700-1708, y 362-373, and
`hostnamectl --static` as the witness) - see the 2026-12-26/27 run-record entries for the affordance-band fix and for
the measurement that corrected my diagnosis of it.

**Reading `Run status` honestly.** A `passed` line means every collected item reached a verdict and none failed; the
report also names, separately, (a) items whose evidence no test verified and (b) **evidence no pytest item was
recorded as writing at all**. The second is a harness gap and cannot be settled by any verdict: 24.04 bundle
`20261227T024546Z-2edb05` reported `passed: 2, skipped: 1, not_run: 0` with `Run status: unknown` for exactly that
reason - a fixture's navigation evidence under `time.twenty_four_hour_everywhere`, created before the store knew which
test was running, so nothing could ever claim it. `scripts/why_unknown.py <bundle>` answers that question directly.

**Which output the settings window opens on is a precondition of this suite, not a cosmetic detail.**  On 24.04
the same 33 items, same box, same arrangement: window on eDP-1 (scale 2) - 31 passed / 2 skipped / 0 failed
(`20261225T215842Z-a86baa`) and again 5 passed / 0 skipped on the modules that had been red (`20261226T061954Z-cd9854`);
window on HDMI-A-1 (scale 1) - 25 passed / 6 skipped (`20261226T015444Z-ad7887`).  Nothing else differed.  So the
workflow records the window's box and output in every run (`placement` in `cosmic_settings.session`'s `window`
detection: which output it wanted, which it landed on, how many launches, whether COSMIC restored the same box,
whether a chord moved it) and the session summary warns when the window is not on the output whose text is drawn
largest.  Two levers were measured and one disproved: **re-launching cannot move the window** (three launches, the
same box to the pixel, `20261226T053021Z-9d8523`) because COSMIC restores the placement of an app it has opened
before; **a drag cannot cross outputs** here, because `drag()` needs both endpoints on one reachable output; the
compositor's own `(Super, Shift, Alt) + arrows` -> `MoveToOutput(dir)` is the lever that can, and it is now **measured
on both legs**, not merely wired: probe `20261227T071247Z-d0164b` on 24.04 started with the window at
`[2353, 131, 1057, 797]` on HDMI-A-1, pressed **Super+Shift+Alt+Right** and measured
`[2353, 130, 1057, 797]` on HDMI-A-1 (1 press), then **Super+Shift+Alt+Left** and measured
`[431, 144, 1053, 793]` on eDP-1 (1 press), `reached eDP-1=True` - judged only by the re-measured window box, never by
the keypress being accepted.  Reproduced in the opposite direction in probe `20261227T073325Z-cc848e`: start eDP-1 `[431, 161, 1059, 798]` -> **away** `Super+Shift+Alt+Right` -> `[2353, 145, 1057, 797]` on HDMI-A-1 -> **back** `Super+Shift+Alt+Left` -> `[431, 160, 1059, 798]` on eDP-1, one press per leg again.  That run also re-measured the pointer hypothesis (phase D): pointer parked on eDP-1 and on HDMI-A-1 both produced `[431, 161, 1059, 798]` on eDP-1, so the pointer's output does not decide placement either.  The away leg exists because a lever tested from a start that is already correct proves
nothing, which is what an earlier probe run's "reached eDP-1=True" had been (probe `20261226T061428Z-a7e019`: the box
it measured was a `17 x 13` region at the panel clock, because its launch had produced no window at all - the same
signature that cost phase E twice more on 2026-12-27 until the probe was made to retry through the suite's launcher and
to apply the `MIN_WINDOW_AREA_PX` floor to its own launches).  The shipped file also binds `(Super, Alt) + arrows` to
`SwitchOutput`, which moves focus, not the window - not the verb for this.  What actually returned the six items
in the end was a fresh armed session putting the window back on eDP-1 by itself: placement is session state that
flips, so it is measured every run rather than trusted.

Reading a bundle is easier than it was, and one number changed meaning: **`not_run` is now the truncation signal
only.**  A `-k` run used to report its deselections as un-run work (a clean 4/4 focused run printed `not_run: 29`
and `Run status: unknown`), which is exactly the number that catches a run cut short by a boot that never came
back.  Deselections are recorded apart as `deselected: N` with a line naming them as the caller's filter.  And the
bundle's `Skipped:` section carries each skip's **reason**, which is where the six skips' causes were actually
found (`no point along the 'Device name' row put the caret in an entry: typing never repainted the row (best
15636 px, needs 250)`; `every aim was rejected before input`) instead of in a log hunt.

See `docs/run-record-2026-12-25.md`; older counts in `docs/run-record-2026-12-23.md`.
"Covered" below means the item's own words are asserted; where a checkbox has several claims, the row says
which one is proven and the test records the rest as `not witnessed` in its payload, so the bundle cannot be
read as more than it is.

| item id | test | verdict on 24.04 |
|---|---|---|
| `power.mode_applies_and_shows_in_applet` | `test_power_mode.py` × 3 | **passed** - "takes effect" is asserted on `system76-power profile` (the control writes **no config key**, so the daemon is the only witness); the "reflected by top panel applet" half is recorded as not witnessed, because the panel band OCRs to `Workspaces Applications Dec 22, 11:19AM` with no profile word in it.  Radio-group note in the file: clicking *High performance* repaints the *Balanced* ring, 416 px |
| `appearance.color_mode_applies_per_app_type` | `test_appearance_mode.py` × 2 | **passed** for the mode half: clicking `Light` writes `com.system76.CosmicTheme.Mode/v1/is_dark` (which stores `true`/`false`) and repaints the panel strip; the COSMIC-app and GNOME-app halves are recorded as not witnessed.  The no-op case is asserted too: re-clicking the selected mode writes nothing.  **Skipped on 24.04 on 2026-12-25 morning, then passed the same day** (run `20261225T232624Z-11b058`: 2 passed).  The skip was the fixture's premise, not the desktop: the release default is dark **with no key stored**, so `mode_state` clicking `Dark` to establish a before-state hit the already-selected button - `witnesses moved 0, config keys 0 (hover only)` - while `Light` writes `is_dark=false` and ~97 keys.  The fixture now tries both labels and lets the witness decide which established a mode, and its cleanup removes every key the establishment click created rather than only `is_dark`.  The page's own wording is recorded in the test file: `Mode  ✓Dark  Light`, plus a separate `Automatically switch between light and dark modes` switch the item does not claim. |
| `desktop.panel_autohide_immediate` | `test_panel_autohide.py` × 3 | **all three passed on 24.04 and 26.04** (runs `20261222T225228Z-ee5cc6` and `20261222T225330Z-7391c1`).  The switch writes `com.system76.CosmicPanel.Panel/v1/autohide` between `Never` (off, the default every run starts from) and `OnOverlap`, and `cosmic-panel` keeps one pid throughout.  Both immediacy halves - *enable tiling* (**Super+Y**, `ToggleTiling`) and *disable tiling then maximize* (**Super+M**, `Maximize`; Super+Up is `Focus(Up)`) - are asserted as the panel strip changing about 1.5 s after the click and changing again after the click back, measured on **the output the window is on**: `[1920,0,1920,44]` 22771/22778 px tiled and 3324/3316 px maximized on 24.04, `[2560,0,1707,44]` 18149/18159 and 3507/3507 on 26.04.  The precondition has its own witness - tiling from the box width, the maximize from the strip the press itself moves - so it cannot become a product verdict |
| `desktop.dock_autohide_immediate` | `test_dock_autohide.py` × 3 | **all three passed on both boxes**, same shape on `com.system76.CosmicPanel.Dock/v1/autohide`.  A dock is icons, so the witness is the pixel difference between two screenshots of its own strip, `edge="bottom"`: `[1920,1110,1920,90]` 63355 px (tiled) and 10857 px (maximized) on 24.04, `[2560,977,1707,90]` 58376 px and 11034 px on 26.04.  An earlier row here claimed the switch moved the dock 58372 px on 26.04 and **0 px on 24.04** and called that a release difference; it was not - the 24.04 crop was taken from HDMI-A-1 while the window was tiled on eDP-1, so it measured a dock nothing overlapped.  Measured 2026-12-28 the other way: a session that **draws no dock at
all** (model: "a solid black bar without any icons") still has the settings row and still writes `autohide`, and
the items then "fail" measuring 0 px of nothing - so both auto-hide halves now ask `dock_present` first
(three states; absence and unreadability both skip) and passed again on a repainted dock (`5210a1`) |
| `time.twenty_four_hour_everywhere` | `test_time_format.py` × 2 | **passed on a freshly installed box, 2026-12-24** (run `20261224T185125Z-158626`): the panel read `Dec 24, 11:52AM` before the toggle and `Dec 24, 11:52` two seconds after it.  It had **failed** on the pre-reinstall box (runs of 2026-12-22 and 2026-12-23: preview followed, panel stayed 12-hour at 2 s, 20 s and 45 s), and the rebuild changed both the box's accumulated config and the build (`cosmic-panel 1796686839~5e11c96` → `1797539714~52b13c3`), so which of the two mattered is not recoverable.  Lock-screen half still recorded as not witnessed |
| `time.seconds_in_preview_and_panel` | `test_time_format.py` × 4 | **passed on 24.04 on 2026-12-24** (run `20261224T233836Z-…`: 4 passed, and the panel half saw seconds in its first reading 2 s after the click).  The control was in a subsection no earlier run had opened. The Date & time page's row `Date & time applet settings` (its words read in order: `Date` x 806, `&` 840, `time` 854, `applet` 887, `settings` 932, at y 633-634, opening `>` at `[1401, 632]`) opens a pane whose own column reads `Date` (y 290), `Day of week` (y 339) and **`Seconds`** (x 1142, y 387, conf 96.6) - probe run `20261224T210754Z-13d40d`, which changed nothing.  Four tests: the pane names the row; the row writes `com.system76.CosmicAppletTime/v1/show_seconds` (key found by diffing, not guessed - on a fresh install the file does not exist until the row is touched, because COSMIC stores a key only once it differs from its default); with that key true the page's preview shows a seconds field (`December 24, 2026 at 3:18:36PM`); with it true the top panel does (`Dec 24, 4:01:45 PM`), measured at 2 s, 20 s and 45 s and then once more after a pointer nudge, so "the value did not arrive" and "the value arrived and was not drawn" are told apart rather than conflated.  Three things had to be measured before the claim could be recorded, all of them the harness's: the pane **covers** the page's preview, so it is closed (by its own `Close` word) before the preview is read and re-opened afterwards; the panel's clock runs the meridiem into the seconds (`3:18:36PM`), so `\b` at the end of the seconds pattern rejected a clock that was showing them; and each test **establishes** its precondition, because a box left showing seconds cannot show the change and the first panel attempt skipped while its own skip message contained a panel clock with seconds in it |
| `displays.rearrange_by_dragging` | `test_display_rearrange.py` × 2 | **both passed on 24.04 on 2026-12-24** (run `20261224T205133Z-980d3e`; probe `20261224T204714Z-7799a9`).  The witness is the compositor, not pixels: `cosmic-randr list` states each output's `Position:` and `cosmic-randr position` restores it.  The model picked the tile at `[1184, 357]` in one call, the drag released at `[925, 357]`, and `HDMI-A-1 (0,0) / eDP-1 (1920,0)` became `HDMI-A-1 (1920,0) / eDP-1 (0,0)`.  The aim is found the way every unnamed control's is - the page's words bound the **area** (`Drag to rearrange them` above, the label clusters `23.1" HDMI-A-1 external display` / `18.0" laptop display` below, because `eDP-1` is not drawn as text anywhere and the pictures OCR as `je)`/`©` at conf 46/66), the model picks the picture, and the compositor says which output moved.  Ink segmentation was measured and rejected: the band's ink is the arrangement panel, one group at 944..1263.  The second test drags **within** one column and asserts nothing moved, which is what makes the first test's change mean something |
| `system.hostname_changes` | `test_system_hostname.py` × 3 | **all three passed on 24.04 and 26.04, and on 2026-12-23 the affordance was located by the multimodal model.**  The edit affordance is an **icon** - a pencil on the `Device name pop-os` row - which OCR cannot name.  `edit_row` now asks `harness.gui.locate`: OCR finds the row, OpenCV segments the shapes in the band right of the value, each candidate is marked with a colour+shape id, the model picks one (`PICK: orange` at x=3304 on 24.04, `PICK: cyan` at x=3837 on 26.04), and the row band decides whether the pick took the entry - one model call each, runs `20261223T173230Z-daa4a7` and `20261223T173920Z-927855`.  Ink runs (columns differing from the band's own modal background) remain as the fallback tier, and they are what an earlier version relied on: the aim that produced the 2026-12-22 pass was x 3303 on 24.04 - the pencil - but x 3624 on 26.04, which is the row's **value text**, not the icon; that release's pencil is at x 3829-3846.  The text is clickable too, so the item still passed, but the two releases put the affordance in different places, which is what makes a hard-coded offset unusable.  Clicking it and typing repainted 332 px / 383 px of the row band and `hostnamectl --static` went `pop-os` -> `pop-os-gt`; the no-change case writes nothing, and the test restores `pop-os`.  The earlier red here ("the field takes text, the system never applies it") was withdrawn: clicking that row's **label** sends the keystrokes to Settings' search field, which is why the content area turned into search results |

Everything the suite learned about where the controls actually live is in
[the run record](run-record-2026-12-22.md): the sidebar pages are **card lists**, so `24-hour time`,
`Device name` and `Automatically hide panel` are one level deeper (Date & time, About, Panel), and the
first probes failed because they asked the card-list pages for them.

### Checks beyond the published checklist

`TESTING.md` does not ask about every control on a page, and some of the ones it does not ask about are the ones
most likely to break a user.  These are the harness's own items - they carry `added.` ids in the bundle, so a
reviewer can tell them apart from a checklist verdict - and each is witnessed at the strongest level available:

| added item | test | verdict on 24.04 |
|---|---|---|
| `added.panel_size_slider` | `test_panel_sliders.py` × 2 | **both passed, run `20261225T012420Z-50696b`** (305 s, nothing skipped).  Operability is asserted on the store key `com.system76.CosmicPanel.Panel/v1/size`: a 128 px drag took `XS` -> `L` (fill +128 px, frame changed 40 785 px) and the strip's text went 12 px tall at y 16-30 to 17 px at y 18-56, so the claim "the setting reached the panel" is a second witness rather than an inference from the first.  The run ends with `size` back at `XS`.  The second test asserts the disc sits where the value says it sits: `XS` measured at ratio **0.103** against a band of 0.00-0.18, with the track measured as **fill + groove** - an earlier version of this test failed on a ratio computed against the grey groove alone, which at a mid-range value is only the part of the track right of the handle, and that suspected product fault was withdrawn as an artifact of the divisor |
| `added.panel_opacity_slider` | `test_panel_sliders.py` × 1 | **passed, same run**: the store key `com.system76.CosmicPanel.Panel/v1/opacity` moved `'1.0' -> '0.5'` while the row's printed number moved `100 -> 50` (the model read the first, OCR read the second) and the pixels agreed with both - ratio **0.982 -> 0.496**.  The key is absent on an untouched install, which is why the test treats `(unset)` as a reading and not a failure, and why it says out loud when a first interaction has created a file that no click removes.  **Re-run after the track-clustering change** (run `20261225T015831Z-fa9d19`, 3 passed in 306.76 s), which is what keeps that change from being a silent risk to the tests that were already green |
| `added.sound_page_rows`, `added.sound_output_volume`, `added.sound_input_volume`, `added.sound_volumes_independent` | `test_sound_volume.py` × 4 | **3 passed, 1 skipped, run of `~/logs/sound-vol6.log`** (689.56 s).  The witness is the sound server, not a screenshot: independence in both directions - `aimed at 47: its own sink 27% -> 47%, the other source 85% -> 85%` and the input direction with the sink quiet.  The skip is the harness refusing to guess: the Input row read **385** while the source sat at 85% - row words `['&', '385', 'volume', 'put']`, a noise glyph fused onto the printed `85`, not reproducible in the no-press survey of the identical state - and `_plausible_value` now re-reads once and then treats an out-of-scale number as a reading gap: the test skips, an independence direction is dropped with the evidence printed, and if no direction survives the test skips rather than passes on nothing.  The survey (sound-survey3.log) also named the danger zone on this page: the word `volume` appears five times, y 298 and 554 the two rows, y 462 and 670 the two `Allows raising the volume to 150%` captions - volume-word lines carrying numbers of their own |
| `added.sound_amplification_switch`, `added.sound_amplification_ceiling` | `test_sound_amplification.py` × 2 | **both passed, run of `~/logs/sound-amp6.log`** (246.86 s).  The checklist's `Allows raising the volume to 150%` is now witnessed twice at once, which no earlier run of this harness had done at the amplified end: `ceiling with amplification off: row 100, sink 100%; with it on: row 150, sink 150%` - the page's printed number and the sink's highest channel agreeing, one press each at `[1395, 303]`.  The switch's witness is the store key, and the click names its row by anchor: with `below="Output volume"` the click at `[847, 447]` wrote `amplification_sink` and left `amplification_source` untouched - the single-word label had previously hit the lower twin and written the wrong device's key.  Restores cover **both** switches to their default, which cleaned the `amplification_source: true` the earlier run had leaked; the level restore now runs **before** the switch goes off, because a row of 150 aimed against the 0-100 scale undershoots (0, 21, 27 - the WARNING that caught it was true) |

| `added.sound_balance_works`, `added.sound_balance_after_volume` | `test_sound_balance.py` × 2 | **wired, no verdict yet**.  The balance row prints no number, so there is no percent to type into it: the press is a fraction of the row's own measured track (`press_slider_fraction`), and the claim is read from `pactl`'s two channel percents and its `Balance:`, in that order, with the channel *ratio* required to survive a press on the volume row.  Attempted 2026-12-28 (bundle `20261228T215233Z-2c45a6`), where `setup.sound_page` failed: the balance item folders exist and carry their bands and pixel pairs, but their status is cascade-failed under a failed setup, which is not a judgement about balance and is not counted as one |
| `added.sound_apps_streams_visible`, `added.sound_app_volume_only_selected`, `added.sound_apps_stream_removal` | `test_sound_applications.py` × 3 | **wired, no verdict yet** - the same bundle as above, same failed setup.  The witness is the sound server's own input list, not the page: two different probe streams are played at once (`pw-play -P "application.name=probe-stream-a media.name=probe-stream-b"`), the Applications sub-page is read for both names, one stream's slider is moved and the other's row and server input are re-read to show the move stayed inside one stream.  The **mute** control on that sub-page is unmeasured and stays unwired, so the checkbox about "volume/mute" is covered by half, and the coverage page says so rather than showing a bare `automated` |

### Not yet automated, and what each one needs

| need | items it holds up |
|---|---|
| a locator for each remaining drag target - **the verb itself is proven** (item 17, 2026-12-24: a model-picked tile aim, `dotool` drag, `cosmic-randr` witness) | 15, 19, 20, 31, and the Sound sliders |
| balance against **each available output sink**, not just the default - the analog defect (2026-12-28) surfaced only because `pactl set-default-sink` was aimed by hand; the machinery exists (`pactl set-default-sink`, `sink_states()`, per-channel witness), what is missing is a parameterized run over sinks | the Sound balance item's full claim on multi-device boxes |
| a row that sits below the fold - **fixed 2026-12-24**: `wheel` was missing from the harness entirely, so pages were only ever read in the part that fit the window | anything whose page is taller than the window, including the Panel page's opacity row |
| a maximize verb (no `wmctrl` on COSMIC) | 12, 14, and the tiling-free half of 11 |
| a paired Bluetooth device near the box - **built 2026-12-28**: a Pi 5 (onboard BT, no dongle), dual-homed `10.17.89.13`/`qa-testing.local`, controller `2C:CF:67:35:F5:FF` named `qa-testing`, verbs in `peer/lab-bt-peer.py`, self-test green, witness path box→Pi verified - `docs/bluetooth-peer-pi.md`; the three items themselves are still unwritten | 2, 3, 4 |
| finger/touchpad events - **manual by decision (2026-12-28, on instruction)**: dotool injects keyboard and virtual-mouse events, and a virtual mouse is not a touch device - click/scroll behaviour lives in libinput's per-device touch pipeline, so a synthetic pointer "passing" these proves a claim about a path no hand ever takes. A uinput multi-touch device was considered and rejected: it would exercise libinput, never the sensor, and the checklist's "as expected" is about the hardware stack. The effect stays a human check. **Corrected 2026-12-29**: this row used to add "the settings half (write, read-back, radio-disc witness) stays automated", and that was never true of this tree - there is no `test_touchpad_settings.py` and no `input.touchpad_*` id in `tests/`. The join check in `scripts/checklist_map.py` found it by refusing to accept a join whose id is not a string in the test file it names. The human half now has real join keys - `touchpad.click_behaviour` and `touchpad.two_finger_scroll`, declared in `checklists/decisions.json` and shown on `/coverage` as **manual join key**, because until 2026-12-29 a recorded manual verdict joined to nothing at all (see `docs/hub-design.md`); the settings half waits on the act-then-diff `probes/touchpad_page.py`. **Decided 2026-12-30, on instruction**: there is no automated half, and the tests that had been written as one are deleted (`tests/cosmic-settings/test_touchpad_settings.py`, ids `touchpad.settings_*`). A control writing a stored key is not this checkbox's claim - the claim is what the touchpad does when a finger does the clicking - and a test wired to a manual checkbox turns an unmeasured claim into a green row. The measurement stands: the page writes one key, `com.system76.CosmicComp/v1/input_touchpad`, with `click_method`/`tap_config`/`scroll_config` fields as recorded in `checklists/decisions.json`; what is missing is touch input, not knowledge of the schema | 27, 28 |
| a runner that survives its own network being switched off | 1 |
| a control that opens a **list of choices** rather than a switch: COSMIC draws `>` on those rows, and aiming at the row's word opens the list instead of changing anything | 15 (the panel's auto-hide behaviour), and any other `>` row |
| an X11 client with global shortcuts - **built 2026-12-28**: a synthetic Xlib grabber (`probes/x11_grab_witness.py`, chord Super+Ctrl+Alt+F10 - chosen to dodge the wlroots VT-switch family) and the item are in; the application-shaped version the box's owner uses by hand (**obs-studio start/stop recording**) awaits a first-boot measurement of OBS on a lab box, then becomes the second item, substitute recorded | 30 |
| a measured lock-screen capture | the second half of 32 |
| an app launcher that can open a named COSMIC app and a named GTK app | the two halves of 7 |

