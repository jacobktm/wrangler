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
  nothing awaits a boot (`<bundle>/reboot-marker`, `~/.local/share/gui-testing/run-active`), and the pin checks that
  the break needs both.
* `RUN_DESTRUCTIVE_TESTS=1` can be set once on the workstation and forwarded by `lab-run.sh`, because the reboot suite
  is the only way to exercise the resume ledger and cross-boot verdict stamping.  The default stays "0".

Both power suites are being run at the current digest with that opt-in on: `power-2404-full` on 24.04 and
`power-2604-full` on 26.04, one driver per desktop.
