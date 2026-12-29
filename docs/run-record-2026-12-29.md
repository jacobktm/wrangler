# Run record, 2026-12-29

Continues `run-record-2026-12-27.md`, which carries the 2026-12-27 entries.  The 2026-12-28 work - the hub's
three-scope settings boundary, the checklist join gate, the first A/B declarations - is recorded in
`docs/hub-design.md` where it was built.  This file is where the first **build-verified run** and the three harness
faults it exposed are recorded, because those facts belong to a date and to a run id.

## Lab state

* `10.17.90.120` - Pop!_OS 24.04, HDMI-A-1 @0,0 + eDP-1 @1920,0.  Ran the audio/sound selection against the
  declared candidate build; see below.
* `10.17.91.235` - Pop!_OS 26.04.  Not used today; the hub deploy confirmed it still reaches the hub on both hub
  addresses (`10.17.90.225` and `10.17.89.81`, both `http=200`).

## The first run whose verdicts are attributed to a build: `20261229T042757Z-686942`

Submitted over the lab wire, side `candidate`, `-k "audio or sound"`.  The build check answered from the box's own
`apt-cache`:

    build verdict: matched | side: candidate | subject cosmic-settings
    commit 93fdf5e is the declared one   (installed 1.12.0~1798041764~24.04~93fdf5e)

pytest: **28 passed / 1 failed / 1 error**, 597 deselected.  The bundle holds 127 items and the store's item index
(`INDEX_RULE = 2`) carries all 127 with `build: candidate` + `build_verdict: matched` - the first verdicts this hub
has been able to file under a build's column with proof rather than a guess.

And the one failure and the one error were **both mine**, not the product's:

    test_the_output_volume_row_writes_the_sink   TypeError: int() argument must be a string, a bytes-like
        object or a real number, not 'dict'
    ...TestTheSessionReportsItsOwnResidue...ERROR  TypeError: unsupported operand type(s) for -: 'dict' and 'int'

`device_state()["channels"]` is `{channel: {"raw":…, "percent":…, "db":…}}`; the per-channel volume restore read it
as `{channel: percent}`.  So `set_volume` built its `pactl` argument with `int(<dict>)` and verified the re-read with
`abs(<dict> - int)`: the server-side restore has never verified a per-channel write, and because it runs in a
`finally`, the crash was recorded as **the item failing on the candidate build**.  The manifest said
`added.sound_output_volume.value: failed, "summary": ""` - a harness crash wearing a product verdict, with nothing
next to the red dot.

Fixed (`c2f7a03`): `channel_percents()` / `target_percents()` read the shapes in one place, `set_volume` refuses
with `ok: false` and a note instead of raising out of a hygiene helper, and the session's restore goes through the
same reader.  The pins added in `tests/test_sound_restores.py` **execute the arithmetic** against a stand-in sound
server - every older pin in that file passed while the function was broken, because they only asserted that
`audio.py` contains the string `set-sink-volume`.  A source-text pin proves the words are there and nothing else.

The error is worse in kind than the failure: the `TypeError` escaped the session's residue teardown, so the run
wrote **no `[residue]` line at all**, and a reader counting them got `residue lines: 0` - the same appearance as a
run that left nothing behind.  A self-report that a bug in the code it reports on can silence is not a self-report.
The fixture's sound half is now inside a guard that files the failure as a gap ("NOT counted as clean"), and the
report separates three buckets: *left behind*, *unverifiable*, and **our own restore write did not land** (a sink
left at 51% after we asked `pactl` for 40 is our tooling, and the old wording blamed the app).

The hub side (`58fe199`): `Store.read_report` reads the collected `run.log`'s own `Failures:` / `Errors:` report and
its `Workflow item evidence:` join, and `/run/<host>/<run-id>` shows pytest's reason in a **why pytest said**
column.  The hub quotes the log and does not classify it: "that `TypeError` is ours, not the slider's" is a reading
a person makes against the source.  A bundle with no `run.log` says so on every row instead of showing no reason
anywhere.

## The box was unarmed, and my reboot proved it

After that run, the audio re-run's reboot landed the box at a **greeter with no session**: `loginctl` showed only
`cosmic-greeter` on seat0, no `wayland-N` socket appeared in `/run/user/1000` in 360 s, and `wpctl status` held only
`Dummy Output`.  Diagnosis, all read from the box:

* `/etc/greetd/cosmic-greeter.toml` has **no `[initial_session]` block** and there is no `autologin.json` snapshot -
  the previous run's cleanup restored autologin, which is the harness doing its job.  A hub-driven run arms the box
  and disarms it at the end; between runs the box is unarmed *on purpose*, and rebooting it outside the arming flow
  is a procedure error of mine, not a harness fault.
* The recovery path already existed and is documented: `scripts/arm_gui_session.sh` re-installs the sudoers rule,
  enables autologin, sets keep-setup, disables the idle timers and reboots - refusing while a pytest run is live.

The run driver now branches on what it measures (`grep '^\[initial_session\]' /etc/greetd/cosmic-greeter.toml`)
rather than assuming a ladder that only works on an armed box.

## PipeWire can lose a card the kernel still has

The same diagnosis separated two claims the earlier records had blurred:

* kernel side, this boot: `/proc/asound/cards` lists **both** HDA cards (NVidia 0x22e9, Intel PCH 8086:7f50) and
  `snd_hda_codec_alc882` autoconfigured the ALC1220 with `line_outs=1` - the hardware is present and probed;
* PipeWire side: `wpctl status` shows **no device nodes** and a `Dummy Output` sink.

So "the ALSA card vanished" (run-record 2026-12-27, and again today) is a claim about **PipeWire's node graph**, not
about the kernel losing hardware - and the audio run gate must read PipeWire, not `/proc/asound`, or it waves
through exactly the state that happened.  The driver now refuses to submit unless `wpctl status` shows an `alsa_card`
and no `Dummy Output`; the run that hit this stopped itself before filing any verdict about a card that was not in
the session's server.

## The re-run with a real card: `20261229T051302Z-2fb718` — 115/115

The audio driver rebooted the (armed) box, measured the card against PipeWire rather than the kernel, and
submitted only when `wpctl` showed both `[alsa]` devices and no `Dummy Output`.  The run came back
**115 items, all `passed`**, all attributed `build: candidate` + `build_verdict: matched`
(`cosmic-settings 1.12.0~1798041764~24.04~93fdf5e`), and the item that the earlier run had recorded through
my `TypeError` - `added.sound_output_volume` - now carries two real verdicts, both passed.

The session's self-report came back too:

    [residue] none: the config tree and the sound state are byte-for-byte and percent-for-percent where the run found them

One `[residue]` line where the broken teardown had produced **zero**, which was the whole point of the guard:
the absence of residue is now a claim the store can read, and the absence of the claim is visible as its own
state.

Two read-back faults of mine, same evening, both the "guessed the shape" mistake rather than a store fault:
the raw-JSON index probe asked for `{"entries": …}` when `Store.item_index()` returns a name-keyed mapping
(it printed a convincing `0`), and the job read-back's headline asked for `job["build_check"]`, which the
worker only files when the preflight **refuses** - for a passing run the verdict lives in run meta.  Both
scripts now read the real shapes.  The link record again says `wanted/used 10.17.90.225`, `device wlp129s0`:
the hub's ssh and rsync bound to the copper address and the kernel still chose the radio - the routing-metric
hook is still owed, and the run says so honestly.

## The manual registry, walked end-to-end before anyone used it

Registering the first real manual session in the abstract turned out to be worth doing **before** registering
one against a box, because the walk found four faults, each half-tested and none crossing-tested:

* registration stores items as names; both manual pages called `.get` on those names - the entry page of
  every entry the hub creates would have crashed;
* the record form posts `verdict:<item>` names, the handler read flat `item`/`verdict` names the page never
  sends - "Save verdicts" stored nothing and redirected as if it had;
* an empty verdict defaulted to "cannot tell" - an observation nobody made; now `not_run`, the form's own
  neutral word;
* the version block and witness answers that registration collects from the box were stored and displayed by
  nobody; the entry page now shows them (with the commit embedded in the version string) or states the
  collection gap on an open entry.

And the coverage join for manual items was keyed on bundle item ids, which manual checkboxes do not have -
fixed the same day with declared `manual_ids` join keys (`touchpad.click_behaviour`,
`touchpad.two_finger_scroll`), a generation gate that refuses a manual checkbox with no key
(`manual_join_gaps`), and pins that a recorded verdict reaches its row and a near-miss name joins to nothing
(`tests/test_manual_registry_flow.py`, `tests/test_checklist_join.py`).

No manual session has been registered against a box yet; the walk-through script for that
(`/tmp/opencode/hub-manual-e2e.sh`) records **notes only** - nobody has felt a touchpad gesture, so no verdict
is filed, and a "cannot tell" would be as invented as a "passed".

## The touchpad and Applications pages, measured at last

`probes/touchpad_page.py` and `probes/applications_page.py` ran read-only surveys, then acts, on the armed
24.04 box, and the page measurement this whole week had been owed came back:

* **the Touchpad sub-page writes one key**: `com.system76.CosmicComp/v1/input_touchpad` under
  `~/.config/cosmic` - a Rust `Debug` struct, not a flat TOML. Clicking the second click-behaviour radio
  produced `click_method: Some(ButtonAreas)` where the untouched box had **no file at all**; the Tap switch
  moved `tap_config: enabled` (default is on, the click wrote `false`); every control writes the whole
  struct. `tests/cosmic-settings/test_touchpad_settings.py` now asserts exactly the witnessed halves -
  the scrolling row's act wrote the struct but left `method: Some(TwoFinger)` unchanged, so that test tries
  twice and otherwise **skips as this harness's reach limit**, never a product claim. Items 27/28 gained
  `items`/`test` join entries while staying **manual** for the as-expected half.
* **the Applications page is a list of rows**: the default-terminal control lives on `Default Applications`
  (`active_page=default-apps`), and its Terminal picker writes
  `com.system76.CosmicSettings.Shortcuts/v1/system_actions` = `{"Terminal": "gnome-terminal"}` - the
  previously-missing Shortcuts/v1 setting half, found by act-then-diff. The picker's second item reads
  `{$_] Terminal` to OCR, so the click was aimed by `below="Text Editor"` - the phrase a person would use -
  not by a label the matcher could never see.
* **`xdg-settings` is the wrong instrument on COSMIC**: `get default-terminal-emulator` answers usage text,
  rc=1. The checklist's Super-T witness has to be process/window-based; `probes/super_t_witness.py` measures
  that next, before item 29 asserts anything about the chord.

And my own fault, recorded: **the workstation checkout's stale, gitignored `config.json` clobbered the
hub-pushed resolved config twice** - `rsync -a` without `--delete` still overwrites files present in the
source, and I had "learned" only the half-lesson (dropped `--delete`, kept the clobber).  The box then
refused `pytest.sh` with `vision endpoint: host/port/model incomplete`.  Fixed at the root: the stale file
left the checkout, every harness rsync now excludes `config.json`, and the authorized channel for that
file is `push_dut_config` - which restored the box (resolved sections plus the box's own `ollama` kept).

## The arming contract, learned the expensive way again

A direct `./pytest.sh tests/cosmic-settings/test_touchpad_settings.py` over ssh **rebooted the box out from
under itself** (`rc=255`) and left it at the greeter.  Reading the scripts afterwards, that was not a fault
but a contract:

* `pytest.sh` with destructive tests on (the default) sets `NEEDS_REBOOT_SETUP=true` — its setup **arms
  autologin and reboots the box at the end**, on purpose;
* the box's recovery unit then force-restored greetd at the next boot — *"Undo GUI test harness leftovers
  when no run is active"* — because the reboot killed pytest **before any run marker existed**, so recovery
  correctly saw an unarmed reboot and un-armed the box;
* the four tests ran anyway and **skipped with real evidence** (bundle `20261229T072116Z-1020c6`: aim and
  navigate artifacts, failed-setup scratch screenshots) — the harness refusing to judge pages it could not
  drive, at the cost of one wasted arm cycle.

The sanctioned path is the hub job: `process_job` → `scripts/lab-run.sh`, which busy-gates, **hard-gates
collect-only before arming**, arms through `arm_gui_session.sh` (its ssh being cut is *expected*), render-
checks the compositor, launches detached, and collects.  A manual one-off GUI test on a lab box is not a
shortcut around that flow — it is the flow's busy-gate enemy.  The touchpad settings run was resubmitted as
a proper hub job (`-k touchpad`, candidate side), read back through `Store` rather than guessed JSON.

## A job that ran nothing tried to file yesterday's evidence as today's run

The first hub job for the touchpad tests (`job-20261229T072509Z`) failed in a way only the last step was
wrong in:

* the flow was healthy end-to-end - busy gate, code digest matched, **564 offline self-tests passed**,
  662 tests collected, armed with the expected ssh cut, session READY, compositor render health clean;
* the **selection** was wrong: I typed a bare `touchpad` into the form because the placeholder showed one.
  The field is forwarded **verbatim** to `pytest.sh`, where a bare word resolves as a *path* - so pytest
  collected nothing, and `lab-run.sh` said so in words: `VERDICT: NO TESTS COLLECTED - the selection
  matched nothing, so no bundle exists`;
* and the worker then took the **last bundle id in the driver output**, which was the driver's own
  `pointer before this run:` line - and collected that **stale bundle from my earlier direct attempt** as
  if it were the new run. `/coverage` briefly showed touchpad hits nobody had earned.

Fixed at both levels (`1643c63`): `new_run_id(output, pointer_before)` refuses any id equal to the pointer
the job started from - "unknown" is the honest state, and the run meta says why - and the form now labels
the field as the verbatim thing it is, with the working shape shown (`-k "audio or sound"`) and the
driver's own refusal quoted.  The store's entry for `20261229T072116Z-1020c6` stays: its four `skipped`
items, with their evidence artifacts, are that bundle's real state from the direct attempt - but a pointer
that never moves will never again be mistaken for a run.

The third deploy-gate failure of the day was again **my pins, not the hub**: a form pin demanded
`&quot;audio or sound&quot;` when the template single-quotes the attribute and emits literal `"`s.  Same
shape as the two manual-registry pins that morning and the index-shape read-backs: writing what I assume
the other side produces instead of reading what it emits.  The gate is what makes seeing that cheap.

The resubmitted job (`-k "touchpad"`, candidate side) is the one whose verdicts count.

## The navigation lesson the store wrote for me

The first real hub job for the touchpad tests (`20261229T081505Z-94039d`) was healthy in every way the flow
controls - armed, session live, build `matched/candidate`, teardown proving `[residue] none` - and every test
skipped with the reason in its own words:

    'Input devices' unreachable: active_page='input-devices' expected 'Input devices', 0 px changed

I had passed the **drawn label** to `go_to_page`, which addresses pages by the keys its tables measured long
ago (`input` -> drawn `Input devices` -> stored id `input-devices`).  The stored id then matched nothing, and
because the settings app had *opened on that very page*, even the pixel witness read zero change - the
harness refusing to believe a page sitting in front of it.  The applications probe had printed the same
mismatch (`expected 'Applications'`) in its own survey output earlier that day, and I had read straight past
it.  Fixed in the test and both probes (`08ef569`): the ids are not the labels - that sentence is in
`PAGE_IDS`'s own comment, written from measurement, and the tables exist precisely so nobody asserts on a
guess.

## The deploy contract cuts both ways, and I cut myself on it

The follow-up job skipped with the **identical text** - and the explanation was me: a hub job deploys **the
hub's tree**, which is whatever the last gated deploy rsynced, not origin.  I had pushed the key fix and
resubmitted without redeploying, so the box faithfully ran the code from before the fix.  The remedy is the
same gate as always - redeploy, then submit - chained this time so the ordering mistake cannot recur inside
one attempt.  Three touchpad entries now sit in the index with real, evidenced `skipped` verdicts and their
named reasons; that is what a run that didn't happen is supposed to look like in the store, and it beats the
alternative - a green nobody earned.

## Items 27/28 closed on the settings half, and item 29 measured through

The third touchpad job finally ran the fixed tree (`20261229T085751Z-9abf52`): **6/6 bundle items passed**,
all attributed `candidate/matched`, `[residue] none` self-report.  Along the way the store wrote me two more
lessons I had refused to learn from its tables:

* `active_page='input-devices' expected 'Input devices', 0 px changed` — I navigated by the **drawn label**
  where the measured tables (`SIDEBAR_LABELS`/`PAGE_IDS`, written from measurement months of runs ago)
  address pages by key.  The settings had opened on that very page, so even the pixel witness read zero:
  a page sitting in front of the harness, declared unreachable.
* `the 'Touchpad' page no longer draws 'Tap to click'` — it did; OCR had interleaved the columns
  (`click Tap to Tap and drag lock Drag` for `Tap to click / Tap and drag / Drag lock`).  The probe that
  measured these rows grouped words by y-coordinate and read them clean; `content_words` does not group,
  and contiguous-phrase assertions through it are this suite's recurring reading trap.  Vocabulary presence
  is now per-word; the controls' existence is carried by the phrase-located act tests.

Then the Super-T witness probe, on an armed-but-jobless box: **`cosmic-term 0 -> 1` within two seconds of
one injected chord** — the binding is real, and the probe's own `save_screenshot` misuse (the same call-shape
mistake I made in the audio driver) died after producing the measurement.  Combined with the picker's
`system_actions = {"Terminal": "gnome-terminal"}` write, that made item 29 automatable honestly:
`tests/cosmic-settings/test_default_terminal.py` carries the settings half (byte-for-byte) and the behavior
half with its measured trap named — gnome-terminal's server is already resident, so a window changes no
process count; the honest signals are the transient client process, the `cosmic-term` delta that must not
grow, and a restored-key control press that makes the mechanism nameable.  Coverage counts:
**19 automated / 14 not-automated / 2 manual / 1 user-stand-in**.

## The picker's geometry, settled by the key witness rather than by a phrase

Item 29's Applications half failed twice in two hub jobs, in opposite directions, and both times the store's
artifacts - not imagination - said why:

* first failure: `control 'COSMIC Terminal' not readable`, with the job's own detect sample showing
  `Terminal §@` - the app icon had fused into the value word.  The same page read `COSMIC Terminal` in the
  probe an hour earlier: **the drawn value is not stable to OCR**, so no single phrase is a safe aim;
* second failure: the word-aim `act("Terminal", below="Text Editor")` reported success, the popup's own
  region repainted (effect box `[3202, 722, 215, 123]`), and the config wrote **nothing** - the click
  landed on a point that dismissed the popup (or the already-selected item).  `act()`'s success only ever
  meant "a click was sent and the screen answered".

The measurement that ended the guessing was `probes/applications_page.py --picker`: open the picker, diff
positioned words against the pre-open reading, click each **new** `Terminal` word's center, read the key
after every click.  The key answered in words:

    Terminal-bearing lines while the picker is open: y705 (the row's value), y747, y783, y819
    click at (2753, 712) -> keys changed=False              (the page's own row word)
    click at (3331, 752) -> keys changed=True, system_actions = { Terminal: "cosmic-term", }

so the popup's items are the words that **only exist while it is open**, and the phrase anchor had been
aiming at the page's row area, not the popup.  Proven by the key: the line at y ~747 is COSMIC's own item
(it wrote `cosmic-term`), and the page's own row word writes nothing.  **Not** proven by that walk: which of
the other lines is the GNOME item - it stopped at the first hit.  So the test drives the geometry (the
`Terminal` words at positions that did not exist pre-open, skipping the line carrying the readable word
`Preferences`: a launcher, not a choice) and lets its own key reads name the item, re-opening and
re-measuring per candidate because the popup closes on every click.  A picker it cannot drive is a skip
carrying the whole attempt trail.

Two public primitives came out of the same gap, because the harness genuinely lacked them: `positioned_words()`
(`content_words` throws coordinates away, so a test could not say "the popup's second item") and
`click_at(point)` (click a **measured** point with before/after frames archived, under the same rule as
`act()`: the verdict is the system witness read afterwards, never the click's own report).

The chooser's own logic was wrong twice while I wrote it - the pre-open word reading taken *after* opening
(so no word could ever look new), and a fake click in the pin calling the method its own patch had just
replaced - and both died in `tests/test_picker_aim_pins.py`, the offline pin that the deploy gate runs on
the box.  That is what pins are for here: this file's assertions only execute on a desktop, but its *logic*
can be pinned against measured boxes without one.

## Item 29 closed by the hub, with its own A/B control inside

The job that ran the fixed tree (`20261229T094749Z-653397`, candidate, `matched`) came back **5/5 passed**
with `[residue] none`, and the artifacts show the claim was witnessed rather than assumed:

* the chooser clicked **two** popup lines - `item-band60` at (3277, 736) then `item-band63` at (3219, 772) -
  which settles by key witness what the walk had left open: the first line is COSMIC's own item (it wrote
  `cosmic-term`), the second wrote `{ Terminal: "gnome-terminal", }` and is the item the checklist is about;
  the page's absolute y had shifted between the probe reading and this run (736/772 vs 752/788), which is
  exactly why each attempt re-measures instead of reusing coordinates;
* the behavior half carried its own control press: with the key set, Super-T left `cosmic-term 0 → 0` while a
  transient `gnome-terminal` client was caught at +212 s of the watch window; after the key was restored, the
  same chord produced `cosmic-term 0 → 1` and no GNOME client.  **The chord does consult the key** - item 29's
  claim, in the system's own process table, with the mechanism named by the control press rather than
  inferred from a green.

`/coverage` now renders item 29 as `passed` with both join keys
(`applications.default_terminal_writes_shortcuts`, `applications.default_terminal_super_t`) and the aim/navigate
artifacts linked.  (The second item-29 row on that page is a different suite's 29 - the GNOME Shell graphics
transition - still unrun; the checklist numbers collide across files and the page keeps them apart by suite.)

## A probe declared a healthy box barren because it read one second too early

The Applications-sub-page probe printed `server sink inputs: {}` and stopped with "no named streams on this
box" - on a box whose audio suite had passed 115/115 hours earlier.  The diagnosis asked every layer in
turn, and the answer was timing: `start_streams()` returns when the players are launched, and PipeWire had
both inputs - each with its own index, per-channel volume and balance, under the harness's own names -
**two seconds later**:

    after +2s: {'probe-stream-b': {'index': 108, 'volume_pct': {'front-left': 50, 'front-right': 50, ...}},
                'probe-stream-a': {'index': 109, ...}}

A single read cannot tell "not yet" from "never", and the caller's skip was about to claim the second one.
`harness/cosmic/audio.py` gained `wait_for_streams(names)` - re-ask inside a budget, report `_wait` and
`_missing` - and the Sound applications item switched to it as well: the suite had only survived this race
by reading later *by accident*.  That same probe was also still navigating by the drawn label
(`PAGE = "Sound"`) after two hub runs had already written the lesson in their own skip text.

The pre-commit name pass caught two defects of mine in this very change - a leftover `_time` after I
inlined the alias, and `wait_for_streams` used without being imported - which is the argument for the hook
existing: both were unexercised-path NameErrors that the offline suite would have found only after a
deploy.

## The Applications sub-page, and three tooling defects in one window

The probe that reads the Sound → Applications sub-page with two named streams playing failed three times,
each time for a different reason, and each time the reason was in this harness rather than in the product:

1. **stream timing**: `server sink inputs: {}` — `start_streams()` returns at launch and PipeWire names the
   inputs ~2 s later; a single read called a healthy box barren.  `wait_for_streams(names)` now re-asks
   inside a budget and reports `_wait`/`_missing`, and the Sound applications item uses it too (it had only
   survived this race by reading late by accident);
2. **label as key**: that probe still passed `PAGE = "Sound"` to `go_to_page`, the same error two hub runs
   had already written into their own skip text.  Now the key `sound`, and the page opened with
   `active_page='sound' expected 'sound', 50065 px changed`;
3. **numpy bookkeeping**: `list(frame.size)` — `.size` is a pixel count, `.shape` is (height, width) — which
   raised `TypeError: 'int' object is not iterable` *after* the sub-page had opened correctly
   (`'Applications': 28658 px, 5 new words`), spending a box window to learn nothing.  The static pin
   `TestFrameShapeIdioms` refuses that pattern tree-wide while leaving the legitimate emptiness test
   (`if not crop.size`) alone — and it was checked against the whole tree before it shipped, so the gate
   fires on the mistake rather than on the checker's own over-reach.

None of these are reasons to distrust the probe once fixed: what it prints is what the page draws, and what
it cannot see it says in words.  Each is a lesson the same day, in the same window, because the box is the
scarce resource and a runner that gates its own preconditions (session, audio card, streams) is what keeps
the window usable.

## What the Sound → Applications sub-page actually is

The probe got there with two named streams playing (`waited 0.0s` — the waiter found both inputs at once
this time, indexes 155/156) and the page and sub-page opened by key (`'Applications': 28658 px, 5 new
words`).  What the sub-page drew, in its own words:

    y=  322         —®
    y=  326         © probe-stream-a @) 35
    y=  371         —®
    y=  375         © probe-stream-b @) 35

so each stream is **one row: an icon, the app name, a printed percent** — and the slider machinery finds
each row separately (`found=True band=[2727, 321, 635, 25]` and `[2727, 370, 635, 25]`, value 35 read by the
model).  That is what items 23/24/25 assert against, and it is why they can address one stream without
touching the other.

The probe's question was whether a row opens anything, and the answer is measured: **no opening marker
exists**, and clicking three different points on the row — right edge (3354, 333), centre (3044, 333), the
name (2735, 333) — changed nothing each time (`words 11 -> 11; appeared []; balance rows []`).  Two
consequences, both bounds rather than faults:

* **there is no per-stream Balance control on this build** — the Applications sub-page offers volume only,
  so item 20's balance claim stays a device-level claim, which is where `test_sound_balance.py` already
  puts it;
* the sub-page's **mute** half remains what the item's own docstring has said it is — unmeasured, with no
  `Mute` word anywhere on the page, so the control is icon-only and belongs to the set-of-marks path, not
  to a phrase aim.  This probe adds evidence for that sentence rather than changing it.

And the probe's traceback found a real defect in the workflow: `slider_read("Balance", ...)` raised
`KeyError: 'band'` because it was the one call site that *indexed* `_slider_band(...)` instead of reading
`.get("band")` — so an absent control crashed instead of reporting `found=False` with a note, which in a
run log reads as a broken harness rather than as a page that has no such row.  Fixed, with two static pins
holding the rule.

## Item 22 is a row, not a slider — and the applet page is reachable

Two read-only surveys, both in the same armed window, both finishing with `config unchanged by this probe`:

**The Sound page (item 22, "device profiles change and reflect on the main Sound page").** The slider
machinery's candidate words answered the page as drawn:

    'Output volume'  band=[2726, 322, 636, 24] row='Output volume 58'  value 58 by=model  ratio 0.576
    'Balance'        band=[2726, 421, 636, 24] row='Balance Left Right' value=None  ratio 0.5 (centre)
    'Profile'        band=[2726, 832, 636, 25] row='Device profiles'    handle None  ("no saturated colour")
    'Mute' / 'Port'  not a word on this page

so the profile control is **not a slider**: it is a row labelled `Device profiles` with an arrow at the right
edge — the model's own reading of the crop was *"a menu item labeled 'Device profiles' with a right-pointing
arrow icon on the far right"*.  That changes what item 22's test has to do: open that row the way the
Applications sub-page is opened, read the list, choose a different profile, and witness the change on the
server (`pactl list cards`) before claiming the page reflects it.  The survey also confirms `Mute` and `Port`
are not words on this page — icon-only, so they belong to the set-of-marks path, not to a phrase aim.

**The clock applet's settings page (items 33/34/35).** `VERDICT: applet sub-page reached`, and the words
name the controls exactly as the checklist describes them:

    'Seconds'  @ [3062, 419]      with a switch glyph at [3302, 413]
    'First' 'day' 'of' 'week'  @ y 615
    'Date' rows at y 321 / 351 / 372 (the `Date & time applet` section, plus a row that closes: aim [3356, 261])
    'Time zone', 'format', '24-hour time', 'Date & time applet'

The switch glyph reads to OCR as `Ol` at x≈3302 — a measured x for the toggle column, which is what a test
needs to aim at without a phrase.  What is still owed before items 33/34/35 can be asserted: the
**act-then-diff** that names the config keys those toggles write.  `docs/cosmic-settings-checklist.md` has
long claimed `CosmicAppletTime/v1/first_day_of_week` and friends, but this harness has only ever read the
page, never written a toggle and diffed the tree — and the rule here is that a key goes into an assertion
only after a probe has watched it change.

## The gate refused my gate: a needle that fired on prose

The redeploy after the surveys stopped at its own first step: `1 failed, 258 passed`, and the failure was
the `list(x.size)` pin I had written an hour earlier - reporting as offenders **the probe's explanatory
comment, the pin's own docstring, and its own assertion message**:

    probes/sound_apps_rows.py:68: # `list(frame.size)` raised `TypeError: 'int' object is not iterable` ...
    tests/test_static_hygiene.py:70: from `list(frame.size)` - after it had opened the Sound page ...

A needle that fires on English is worse than no needle: it spends the box's time and trains people to
distrust the gate.  Both new checks now walk the AST - a `list()` call whose single argument is an attribute
named `size`, and a subscript of a `_slider_band(...)` call with the constant `"band"` - and each is pinned
from both directions, the way the shadowing gate in that same file already is: the crash shape planted and
caught (method form *and* bare-function form), and the legal idioms (`if not crop.size`,
`row.get("band")`) left alone.  Before shipping I ran the two helpers over the whole tree by hand: no
offenders, both planted shapes caught.

Two facts about the runs that followed, because the store keeps them and so must this record: the regression
job that went out under the refused deploy ran against **the previously deployed tree** and came back 33/33
passed (`sound_applications`, `time_format`, `touchpad` items, all `candidate/matched`, `[residue] none`) -
which validates that tree, not the new one.  The job after the successful redeploy is the one that counts as
today's regression.

And the reason it kept happening is worth writing down because it is a shell habit, not a lab event: my chains
were written `bash hub-selftest-and-deploy.sh | tail -8 && curl … /submit`, and a pipeline's exit status is
**the last command's** - `tail` said 0 even when the gate said 1.  Three submissions today therefore went out
under a refused deploy, each producing a real run of the tree that was already live.  Each is recorded here as
validating *that* tree, and the wrapper now carries the instruction to call it as
`bash hub-selftest-and-deploy.sh > log 2>&1; rc=$?` and branch on `rc`.

## Item 33 was covered all along, and the coverage page said it wasn't

The regression run's bundle recorded `time.seconds_in_preview_and_panel.preview-on` and `.panel-on` as
`passed/candidate/matched`, and `/coverage` still rendered item 33 (seconds in the preview and on the panel)
as uncovered.  The cause was in **our** join table, not in the box: `scripts/checklist_map.py` filed the id
`time.seconds_in_preview_and_panel` under item 32 (24-hour time), and the test file's own heading says what
it measures — "Checklist items 32 and 33", with `test_seconds_appear_in_the_settings_preview` labelled
"First half of item 33".

So the dashboard was doing the two things a coverage page must not do at once: over-crediting one item and
declaring another untested.  Fixed by the tests' own words — 32 keeps `time.twenty_four_hour_everywhere`, 33
takes `time.seconds_in_preview_and_panel`, manifest regenerated (`automated 20, not-automated 13`).  Worth
stating plainly because a coverage count is the number a person uses to decide what to write next: a wrong
one doesn't just look bad, it sends effort to the wrong place.

## A toggle is a shape, not a word — the third time that lesson was taught

The clock applet's page survey returned `VERDICT: applet sub-page reached` and, among its words, the toggles:
each one drawn as a single shape OCR spells `Ol` at `[3302, 364, 36, 22]` and `[3302, 413, 36, 22]`, sitting
beside words 7–14 px tall.  Matching on the spelling would break the day OCR reads `0|` instead, so the rule
now lives in `harness/cosmic/rows.py` — `switch_shapes()`/`switch_aim_for()` find a control by **being at the
right edge and being tall**, and return a *reason* when a row's band has no such shape ("the row may be a
dropdown or a button, which is a different control"), because an unknown aim is never clicked.  Sound's mute
icon, the Applications rows and now the applet toggles are the same lesson three times, which is why the rule
is a shared one rather than another probe-local hack.  Pinned offline against the measured numbers, including
the negatives: a tall glyph in the text column is an OCR artefact, and `First day of week` gets the reason,
not a click.

`probes/time_applet_settings.py --act Seconds` uses it for the measurement items 34/35 still need: click the
switch, print the config key it writes, click it back, report whether the box is where it was found.  Until a
probe has watched a key change, that key does not go into an assertion — which is why the docs' long-standing
claim about `CosmicAppletTime/v1/*` has not been used as a witness yet.

The offline gate caught one defect in that work the same afternoon, and the direction of the fix matters: my pin
insisted the aim report carry the shape's x (`3302`) and the report only carried the *label's* box and the aim,
so the reader could not see which shape had been chosen.  The report was made to carry all three — label box,
shape box with OCR's spelling, aim — rather than the assertion being relaxed to fit a thinner claim:
`'Seconds' read at [3062, 419, 53, 10], switch shape [3302, 413, 36, 22] (OCR read that picture as 'Ol'), aim [3320, 424]`.

## Item 22's control, and the box's audio fade re-measured

**The control is a row.** The slider machinery's own answer on the Sound page:

    'Output volume'  band=[2726, 322, 636, 24] row='Output volume 58'  value 58 by=model  ratio 0.576
    'Balance'        band=[2726, 421, 636, 24] row='Balance Left Right' value=None  ratio 0.5
    'Profile'        band=[2726, 832, 636, 25] row='Device profiles'    handle None  ("no saturated colour")
    'Mute' / 'Port'  not a word on this page

`Device profiles` is a row with a right-pointing arrow and no slider pixels — the model's reading of that crop
was "a menu item labeled 'Device profiles' with a right-pointing arrow icon on the far right".  So item 22 is
a row-open plus a **server** witness (`pactl list cards`), not a slider drag, and `Mute`/`Port` stay in the
set-of-marks path because they are not words at all.  `probes/sound_device_profiles.py` was written for that:
its first job is to print the card witness **verbatim** (archived) before any parser exists for it, because a
parser pinned to an imagined format is worse than none.

**Why that probe gates on the card being present.** Checked on 10.17.90.120 at ~11:10, box up since 03:17:

    wpctl status        Audio Devices: empty, Sinks: `Dummy Output` only
    pactl list cards    (no output at all)
    aplay -l            no soundcards found
    /proc/asound/cards  both cards still listed (HDA NVidia #0, HDA Intel PCH #1)
    /sys/module/snd_hda_intel/parameters/power_save = 1

The kernel still sees the hardware; the sound server has no device for it.  A profile claim measured against
`Dummy Output` would be a claim about nothing, so the probe prints the card state first and stops if it is
empty, and its wrapper arms the box (a reboot) before running.  "Hours into a boot" is still an estimate, so
`/tmp/opencode/box-audio-fade-sampler.sh` now samples, read-only, one line per interval — server devices,
sink names, kernel card count and the codec's `runtime_status` — to turn that estimate into a knee the owner
can act on, and to test the obvious candidate (the driver's one-second `power_save`) against the data.

## Three ways my own tooling overstated what it had — caught while reading the store

Going through the hub's own records for this afternoon turned up three defects in this harness, all of the same
shape: a claim that read better than the data behind it.

**1. A run whose bundle is empty directories, quoting nine artifacts.** `20261229T102735Z-95c21f` was
collected while the box rebooted as its own teardown:

    collect rc=255  rsync: connection unexpectedly closed (24417 bytes received so far) [receiver]
    log     rc=255  Connection reset by 10.17.90.120 port 22

The store holds that bundle's *folders* and almost none of its files; the run page still reproduced the box's
own report, including `Artifacts (9): items/cosmic_settings.session/…`, and every one of those names 404s in
this store.  Fixed at both ends: `hub.worker.pull_bundle()` now retries the pull with grown spacing and records
**each attempt as its own step** (`collect 1`, `collect 2`, `collect 3` — a retry nobody logged is a hub action
nobody can audit), the run's `meta.json` carries `bundle_partial`, and the run page says so above the evidence
and points at the job whose recover action can try again while the box still has the bundle.

**2. Four offline pins that never ran where they would have failed.** The deploy gate's test selection was a
hand-maintained list of files, so every test file written today was invisible to it — including the pins for
today's own fixes.  When I finally ran the whole offline selection on the box, **five** tests failed, four of
them (`test_local_guard.py` ×2, `test_run_report.py` ×2) with

    AttributeError: module 'conftest' has no attribute 'pytest_runtest_setup'

because `import conftest` binds whichever conftest pytest imported first, and on a whole-tree run that was
`tests/cosmic-settings/conftest.py` — which has no configure/setup hooks at all.  Those pins were testing the
launch guard and the evidence-attribution hooks against the **wrong file**.  They now load the root conftest by
path (`tests/_pin_loaders.py`), and the gate runs the marker selection (`not gui and not cosmic and …`) instead
of a list someone has to remember, so a new test file polices itself the day it lands.

**3. A docstring advertising a command that does not exist.** `hub/serve.py` told the reader to run
`python3 -m hub.collect`; the real command is `python3 -m hub.cli collect`.  Small, but this project's rule is
that what a file says a tool does has to be what it does.

**4. A run-page field that could never be filled, so every run displayed a blank.**  While reading today's run
pages I noticed `code on the box: not recorded` on all three of them — including runs whose own `meta.json`
records the deploy step's comparison verbatim:

    == system76@10.17.90.120
      local code:  210 5d6c780364fbbba7
      box code:    210 5d6c780364fbbba7
      code matches

The cell was reading `meta["versions"]`, which is parsed `apt-cache policy` output — the *packages* under test —
looking for a `code_digest` key that no writer has ever produced.  So the one field that says which of this
harness's code produced a verdict had been unreadable-by-construction since it was written, on a dashboard whose
whole purpose is attributing verdicts to builds.  It now parses the deploy step's recorded tail (digest, file
count, and whether the two ends agreed; a `MISMATCH` is named as one), and when there is no digest it says
"these verdicts cannot be tied to a checkout" rather than borrowing a number from a file that measures something
else.  The pins for it use the tails fetched over HTTP out of the hub's own store — the same discipline as
everywhere else in this tree: a parser is written against what the system actually printed, never against what I
expected it to print.

**5. My own prose drifting from the measurements it cites.**  `switch_aim_for`'s docstring justified its 50 px
pairing cap by quoting a `Date` word at `[3062, 321, 29, 10]`; the record for that page only ever measured the
*row* at y 321, never that word's x or height, and the refusal distance the code reports for the dropdown row is
196 px, not the 191 I had written.  Both corrected to what the survey printed, and the 50 px cap — which is the
difference between "this row's toggle, drawn a little high" and "the row below's toggle" — now has pins of its
own: a label one measured pitch (49 px) above its shape pairs and prints the distance, and a label 99 px from the
nearest shape is refused with the distance named.

The pattern is worth naming, because it is the same rule the checklist keeps teaching: state what you actually
have.  A page that quotes a file list it does not hold, a gate whose coverage is a memory, a docstring with a
phantom command and a dashboard field no writer can fill all fail the same way — someone acts on them.

## My own waiter broke an item that had been passing

The first run on the freshly deployed tree — `20261229T102735Z-95c21f`, the same selection that had passed
33-for-33 an hour earlier — came back with one failure, and it was mine:

    tests/cosmic-settings/test_sound_applications.py::test_streams_appear_on_the_applications_subpage
    AttributeError: 'float' object has no attribute 'get'

An hour earlier I had added `wait_for_streams()` so stream presence would be waited for rather than glimpsed,
and it returned the server's mapping **with its own bookkeeping mixed in** (`_wait: 0.0`).  The item reads that
mapping per input — `v.get("volume_pct")` for every value — so the harness's timing number arrived wearing the
shape of a measurement and the failure was charged to the item.  The fix is at the contract, not at the crash
site: the waiter now returns an envelope (`inputs` / `wait` / `missing`) and hands the server's mapping on
untouched, and the print at that site filters to entries that are actually per-input state — necessary
anyway, because `probe_streams()` has always kept its own `_inputs`/`_note` keys in what it returns.

Two things worth keeping in view:

* the suite's offline pins never executed that consumer path, so the crash needed a box to appear — which is
  what the first run on a new tree is for, and why a failed run stays in the store with its traceback rather
  than being rerun away;
* the same run's other twelve outcomes were all `passed/candidate/matched`, including every item 33 half, so
  the coverage join's evidence is real; only my defect was not.

## The redeploy that the earlier refusals were driving toward: `20261229T151238Z-49af00`

The gate finally ran green on the whole offline selection — **588 passed, 7 skipped, 100 deselected** — and the
deploy, restart and page checks followed.  Then the same selection that had been the A/B probe ran on that tree:

    -k "sound_applications or time_format or touchpad"   13 items passed, 0 failed, 687 deselected
    code on the box  215 files · d47a5f0bbdbf74e8  (the deploy step compared this digest on the hub and the box, and they agreed)
    [residue] none: the config tree and the sound state are byte-for-byte and percent-for-percent where the run found them

That is the first box run of the tree carrying the waiter's envelope, `probe_streams`'s `muted`,
`switch_shapes`/`switch_aim_for`, the AST-based gates and the collect retry, and the item my own `wait_for_streams`
had broken an hour earlier is now green with its witness printed:

    added.sound_apps_streams_visible  passed  server inputs ['probe-stream-a','probe-stream-b'];
                                            page names present: {'probe-stream-a': True, 'probe-stream-b': True}
    added.sound_apps_stream_removal   passed  'probe-stream-a': server gone=True, page shows it after=False;
                                              'probe-stream-b' survived

**Coverage moved for the first time today: `/coverage` reads 20 automated / 13 not automated**, and item 33
("seconds take effect in the preview and on the panel") renders as covered, joined to this run's
`time.seconds_in_preview_and_panel` verdicts with its evidence links.  That is the `b91cd9b` join fix, published —
the number the dashboard had been under-crediting all day.

**The code-identity field worked on its first live run.**  Before the deploy, every run page read
`code on the box: not recorded`; this one names `215 files · d47a5f0bbdbf74e8` and says the two ends agreed.
Nothing about the run changed to make that true — only the page's ability to read what the hub had always stored.

## My own serial rule, broken by me: two chains, one abandoned job

I started the gate→deploy→submit chain **twice** (a duplicate of a background command I had already launched).
Both ran; the second one's `systemctl restart guitesting-hub` killed the first one's in-flight job, and the hub's
startup reconcile marked it `abandoned` — `job-20261229T150657Z`, 14 seconds after creation.  What I checked
before calling that harmless, because the hub's own note says the suite may still be on the box:

* the box holds exactly four bundles from today — one per **completed** job — so the abandoned job launched
  nothing and stranded no evidence;
* only one new run id exists (`20261229T151238Z-49af00`), so no two suites shared a desktop;
* the job's record has `run_name` set and `started` absent: the hub had reserved the log name and not yet launched.

The lesson is the same one the hub keeps teaching about me: a command I run twice is not idempotent just because
the tool looks like it is.  Deploy restarts a service; a service restart mid-job is a lab event.  The hub's
startup reconcile is what kept the queue usable afterwards, and the abandoned job stays in the store as a
visible, labelled gap rather than being retried away.

Reading that row is what found two more page defects, both the same shape as the day's others:

* the row's only explanation was the word **`retry`**, as a link to `/jobs` — the page it was already on.  A dead
  self-link wearing the costume of an action, and an older pin in `tests/test_hub_render.py` demanded exactly
  that word, which is how it survived.  The row now carries the hub's real recover control
  (`POST /jobs/<id>/recover`) with a label that says which side gets retried;
* the reason the store wrote — in `error`, not `note` — was never rendered, so every abandoned job sat in the
  table unexplained and I had to read `hub/store.py` to learn what had happened to my own job.

## The armed measurement window: item 22's control, and the keys the applet toggles write

One arm, one boot, three probes (`/tmp/opencode/box-measurement-window.sh`), ordered by what decays.  The box
came up at 08:20:15 with the card present — `wpctl status` naming `HDA Intel PCH Analog Stereo` and
`HDA NVidia Digital Stereo (HDMI)`, `pactl list cards` archiving verbatim:

    Active Profile lines: ['alsa_card.pci-0000_01_00.1: output:hdmi-stereo',
                           'alsa_card.pci-0000_80_1f.3: output:analog-stereo+input:analog-stereo']

**Item 22 - `Device profiles` is a row that opens a sub-page of per-card choosers.**  The Sound page's 15 rows
came back with the row at y 822; the open was decided by what appeared, not by the click:

    profile row: {'y': 822, 'text': 'Device profiles', 'opens': False, 'aim_row': [2773, 827]}
    open 'Device profiles': True 'Device profiles': 27776 px, 6 new words
    === the profile sub-page (4 rows) ===
      y=  241 'Device profiles'
      y=  311 opens=False aim=[2792, 316] 'HDA Intel PCH Duplex'
      y=  312 opens=True  aim=[3214, 319] 'Analog Stereo v'
      y=  361 opens=True  aim=[3165, 366] 'HDA NVidia Digital Stereo (HDMI) Output v'

So each card gets a row naming its **current profile** with an opening marker beside it: the control is a chooser
per card, and the witness is the server's own `Active Profile` line above it.  That is exactly the shape item 22
needs: pick a profile in the chooser, then assert `pactl list cards` reports the new `Active Profile` — the page
never gets the last word.  Two more facts from the same page while I was there: `Output device` and
`Input device` rows open (`opens=True`), and there is an `Amplification` row with the explanation
"Allows raising the volume to 150%" — and the box stores `com.system76.CosmicAudio/v1/amplification_sink`, which
is a witness for that row that no test has used yet.

**The applet's toggles, and the keys they write - one per item, watched changing.**  The page draws its two
switches as the shape OCR spells `Ol`, aimed at `[3320, 375]` and `[3320, 424]`:

    act 'Seconds': 'Seconds' read at [3062, 419, 53, 10], switch shape [3302, 413, 36, 22] 0 px away, aim [3320, 424]
      KEY com.system76.CosmicAppletTime/v1/show_seconds: 'false' -> 'true'      second click: back where the box was

    act 'Date':    'Date' read at [3062, 321, 29, 10], switch shape [3302, 364, 36, 22] 49 px away, aim [3320, 375]
      KEY com.system76.CosmicAppletTime/v1/show_weekday: None -> 'true'         second click: STILL DIFFERENT

Three things are in those two paragraphs.  The **49 px** pairing is the row-pitch cap earning its keep on a real
page: the `Date` label sits a whole row above its own toggle, and a strict same-band rule would have called that
row switch-less while a wider one would have aimed at the `Seconds` row's toggle.  `show_seconds` — item 33's key,
the one `test_time_format.py` already touches — is now a witness I have watched move by a *page* click, not only
by a config write.  `show_weekday` is item 35's key, and it was **absent**: the default is the absence of the
file, so clicking twice leaves `'false'` where the box had nothing, and an absent default can only be restored by
removing the file.  The probe now snapshots the config tree before acting and restores it with
`restore_config_contents`, and the residue it had left (`show_weekday='false'`) was removed on the next window,
with the tree listed afterwards rather than assumed clean.  Item 34 (`first day of week`) got its own fact: the
row has **no switch shape near it** (nearest shape 196 px away), so its control has to be found as a chooser the
way item 22's profile rows were, not aimed at as a toggle.

**What item 31's time zone act is, said by the page.**  `Time zone` is not a word on the applet's page at all —
the probe asked for its aim and got `no word matching 'Time zone' on this page - the aim is unknown, and an
unknown aim is not clicked`.  The zone row lives on the Date & time page; the applet page's words are `Time`,
`format`, `24-hour time`, `First day of week`, `Date & time applet`, `settings`.  The witness stands:
`timedatectl show -p Timezone` → `America/Denver`.

**And a doc claim that survived being checked.**  The checklist has long named
`CosmicAppletTime/v1/first_day_of_week` as the first-day-of-week witness.  It is genuinely present on this box, so
the claim stands — but what the `Date` toggle writes is `show_weekday`, a different key, and the
`First day of week` row has no switch shape near it (nearest shape 196 px away).  The doc now says both, and
records that item 35's control has to be found as a chooser, not aimed at as a switch.

## Two probe deaths the box found, both invisible to every gate I had

**A status word I made up.**  `probes/sound_device_profiles.py` printed all of item 22's geography, then died in
`finalize(status="ok")` with `ArtifactError: invalid run status: 'ok'` — the store's vocabulary is
`passed`/`failed`/`unknown`, and the card-absent path reached for `"skipped"`, a pytest word, which would have
crashed the probe on the path where it is trying hardest to report cleanly.  `check_names`/`check_attrs`/
`check_calls` are all silent on that (method exists, keyword exists, value is a string), so
`scripts/check_finalize_statuses.py` now reads the accepted set **out of `manifest.py`** and polices every call
site; its pins plant `ok` and `skipped`, leave a derived status alone, and fail loudly if the store's vocabulary
moves out from under it.

**A live object in the manifest.**  `probes/sound_apps_rows.py --mute` died with
`TypeError: cannot pickle '_thread.lock' object`, seven frames of standard library below `asdict(self)` in
`Manifest.to_dict`.  No field, no line of mine — and because the manifest is rewritten after every record, the
bundle was already poisoned before the exception.  The store has named unserialisable *evidence* fields by JSON
path since 2026-12-22; `RunArtifacts._save` now does the same for the manifest, walking it the way `asdict`
walks it: `the value at $.tests[0].metadata.handle is a lock, and the manifest is JSON`.

Both defects cost a box window to find, which is the argument for the first one being a gate now.  And the window
itself taught me a driver lesson: I piped each probe through `| tail -45`, which threw away the head of the
traceback — the frames in my own code that name where the bad value was built.  The next window writes whole logs.

## Hub state as the afternoon closes

**Deployed and live:** the hub was redeployed at 10:21 after the offline gate passed on the lab box (the run
that failed an hour earlier had refused my prose-matching pin; after the AST rewrite the gate went green), and
both boxes answered the page checks on both addresses afterwards (`10.17.90.225=200 10.17.89.81=200` from
each).  Two jobs ran the selection this afternoon's harness changes touch —
`-k "sound_applications or time_format or touchpad"`:

* `20261229T101047Z-62bdf7` (on the previously deployed tree): every artifact the watcher printed was
  `passed/candidate/matched`, and its residue line read
  `none: the config tree and the sound state are byte-for-byte and percent-for-percent where the run found them`;
* `20261229T102735Z-95c21f` (the first run on the new tree): 13 outcomes, **12 passed, 1 failed** — and the
  failure was my `wait_for_streams` bookkeeping, not the page.  Both runs stay in the store, because the
  difference between them is the evidence that the redeploy changed something.

**What the live pages show now, and what they still do not.**  `/coverage` reads **20 automated / 13 not
automated** and item 33 renders covered — `b91cd9b`'s join fix is published.  The afternoon's harness code
(`switch_shapes`/`switch_aim_for`, the applet act mode, `probe_streams`'s `muted`, the AST pins, the waiter's
envelope, the collect retry, the code-identity cell) is deployed: the hub's own copy of `hub/render.py` has a
modified time of 15:06:36 and contains `_code_identity`, and the deployed tree's digest is exactly the
`215 files · d47a5f0bbdbf74e8` that the run page quotes.  **Not** deployed: the job-row fix (`4908815`, the real
recover control and the reason column), so the live `/jobs` page still shows the dead `retry` link — that needs
the next gated deploy.

**One fact about how that deploy happened, because it is a trap I fell into and got out of only by luck.**  This
wrapper stages the **working tree**, not a checkout of `HEAD`: the hub's tree at 15:06:36 had the content of
commit `a55a51d`, which I committed 36 seconds *after* the rsync, while `HEAD` at deploy time was still
`3962c63`.  The run's identity came out right only because `deploy.sh` digests both sides and the run quotes that
digest.  A commit-level claim about a deployed hub is therefore meaningless unless the tree was clean when it was
staged, and the wrapper now refuses a dirty tree unless `DEPLOY_DIRTY=1` is set out loud.

**Green in the store today:** `20261229T085751Z-9abf52` (touchpad settings, 6/6), `20261229T094749Z-653397`
(item 29's default terminal, 5/5), `20261229T051302Z-2fb718` (audio, 115/115), and the 33-artifact regression
run above — every one of them `candidate/matched`, every one with its residue line printed.  The stale-bundle
incident (`job-20261229T072509Z` on `20261229T072116Z-1020c6`) is still in the store as an incident, because a
store that quietly forgets its own bad readings is not evidence.

## What still needs a person, and what is owed next

* **Items 27/28's effect halves are manual, and stay manual until someone watches the touchpad.** The settings
  half is green in the store; what is left is "click behaviour / two-finger scroll work **as expected**", which
  is a human judgement about a trackpad, and a manual verdict is recorded only by the person who observed it.
  The hub's `/manual` page takes it: box `10.17.90.120`, your name, items 27 and 28.  Nothing in this harness
  will write those cells.
* **Items 22, 33/34/35 and 24's mute half** are each one measurement away, and the measurements are written and
  gated but not yet run: `probes/sound_device_profiles.py` (needs the card present, so arm-and-reboot first),
  `probes/time_applet_settings.py --act Seconds --act Date` (needs the key diff, because a key enters a test
  only after something watched it change), and `probes/sound_apps_rows.py --mute` (works even on a box whose
  card has faded, since sink inputs live on whatever sink exists).  All three in one armed window, ordered by
  what decays: `/tmp/opencode/box-measurement-window.sh`.
* **The baseline side still cannot exist**: it needs an older `cosmic-settings`/`system76-power` `.deb` from
  the owner, and until then every run is a `candidate` column with an honest blank beside it.
* **Box audio is a lab problem, not a product finding**: `/tmp/opencode/box-audio-fade-sampler.sh` will produce
  the curve; if the codec's `runtime_status` goes to `suspended` before the server's device list empties, the
  `power_save=1` setting is the candidate to change, and that is the owner's call on their hardware.

## The dashboard reads at run level, because that is the level it gets asked about

Asked after looking at the live front page: "having an entry at the dashboard level for each unit test item is
way too cluttered - we're interested more in the test run level."  The page had two item-keyed tables above the
runs - *Latest verdicts* (20 rows of test items) and *Needs a look* (up to 25 more) - so the thing a run is a
claim about sat below a list of its own parts.  Both tables are gone from `/`; the item view now lives where its
name says it does (`/items`), and the dashboard keeps one run-level table.

What a run row now carries, all of it from the store rather than from a summary word: the run's verdict badge, its
bundle link, the box, **what was run** (`-k "sound_applications or time_format or touchpad"`, with the suite named
under it - two runs of `cosmic-settings` that differ only in `-k` are not repeats), the counts that run's manifest
recorded, the build chip, started plus the elapsed minutes, and the hub link the collection crossed.  The counts
cell is where the honesty rules bite:

* `deselected` is rendered as `687 outside this selection`, not as a fourth verdict column - a fact about the
  `-k` expression is not a result;
* `not_run` is `30 collected but not run`;
* a manifest holding an item entry with no pass or fail adds `2 checklist items in the manifest, 1 without a pass
  or a fail`, because the test-level summary of that same run says `1 passed` and neither number replaces the
  other.  This needed a second vocabulary in `store.runs()` (`item_statuses`, counted where the manifest is
  already open) rather than arithmetic on `summary`.
* a bundle the hub only half pulled says `the hub did not finish pulling this bundle: these counts are what
  arrived`, and a run with no bundle says `no bundle collected, so no item was counted` instead of `0 passed`.

Two defects this surfaced, both found by **pre-checking the sentences the pins assert on** rather than trusting
memory:

1. **The dashboard's count and `/items`' filter disagreed about `skipped`.**  The front page counted
   `failed/unknown/error` while my new `not-passed` filter meant "anything not passed".  One shared definition now
   exists (`NOT_A_PASS`), it includes `skipped`, and the reason is in the comment: a declined measurement is
   neither a pass nor a failure, and a count that quietly left it out is a smaller claim than it reads as.  The
   pointer line's breakdown (`1 failed, 1 skipped`) is generated from that same list, and links
   `/items?verdict=not-passed` - the filter that produced the number.
2. **I defined `_run_rows` twice in one file.**  Mid-edit, the new one went in above the old one, and Python binds
   the last definition - so the new columns would have been dead code and the run pages would have kept the old
   layout while every other suite stayed green.  That is exactly the bug class
   `scripts/check_name_shadowing.py` was written for on 2026-12-29; here the pins caught it first because the
   rendered table did not match what they asked for.

The item-level pin that had asserted *the dashboard lists the item that last failed* was rewritten rather than
deleted, and its replacement asserts the opposite shape: no item name and no `/item?name=` link anywhere on `/`,
and the pointer sentence in their place.  A pin that demanded clutter now forbids it.

## A box can be freshened by the hub, if the box says so

The ask: "if it detects an install with my immutable functionality, it should have the capability of
reprovisioning the system for other tests."  The lab boxes that have been set up that way run the immutable BTRFS overlay scheme - `10.17.90.120`'s root is
`/dev/nvme0n1p2[/@overlay-test]`, btrfs, `rootflags=subvol=@overlay-test` - and until today the hub's own page
said a fresh overlay was "not something this hub does yet".  It is now, under the rule that kept the framework
portable in the first place (recorded 2026-12-27): **ask the box, never assume the image design**.

Measured on the box before writing a line of driver:

    immutable --version            immutable 0.1.0
    immutable status (no root)     Pool: /pool / Running: @overlay-test / Boot default: unset / Overlays:
                                   error: btrfs subvolume list failed: ERROR: can't perform the search:
                                   Operation not permitted
    sudo -n true                   sudo: a password is required      # the box was not NOPASSWD-armed
    immutable create --help        Usage: immutable create <NAME> [FROM]
    immutable reset --help         Usage: immutable reset [OPTIONS] <NAME>   --from <FROM>
    immutable switch --help        Usage: immutable switch [OPTIONS] <NAME>  --once
    immutable delete --help        --into <INTO> --reboot -y/--yes

Three rules came straight out of that block.  The **installed CLI is 0.1.0 and the lab's reference man page is
0.5.0**, and they spell the same intent differently (`create NAME [FROM]` versus `create NAME --from SOURCE`): a
driver written from documentation would have failed mid-plan on the machine it drives, so `harness/provision`
parses the box's own `--help` every time it builds a command.  Unprivileged, `status` answers three real questions
and then fails its BTRFS search, so the overlay inventory is recorded as *unreadable, with the CLI's error* - never
as an empty list.  And every verb needs root, so a box that does not answer `sudo -n true` is refused with that
sentence rather than driven into a passphrase prompt.

What exists now: `harness/provision/immutable.py` (detect → classify → read the grammar → build argv → plan,
refusing what it will not do), `probes/provisioning_state.py` (asks the questions, prints the box's verbatim
answers, prints a plan it will never run), and on the hub side a dated per-box record (`/srv/hub-store/wrangler/
provisioning/`), the facts and the conditional control on `/box/<host>`, an `overlay it was last seen in` column
on `/boxes`, and a `kind: reprovision` job.

The job's gates are all before the first connection: lab address, hub idle (it reboots the box the next run would
use), a plan the hub names, a stored record that says the box offered the action, and the overlay name typed back
by hand.  The planner adds the refusals only the box can know: freshening the overlay you are standing in (the
tool documents one handled case - `reset init` rebuilt in the initrd - and this refuses everything else), and an
unnamed source, because this CLI's default source is the **running** overlay, which freshens a box onto itself.
Then each verb runs as its own step, the box reboots, the session is waited for, and the box is asked again: the
job passes when the box reports the expected overlay, and the Jobs row carries
`root subvolume 264 → 291`.  An unchanged subvolume id is called out as "freshened onto itself", and a run page
compares the machine of one run with the machine of the previous one - which is the only way to notice that
`@overlay-test` in the morning and `@overlay-test` in the afternoon are not the same state, because `reset` keeps
the name and changes the subvolume.

The pins found a real bug in my own grammar parser before anything ran: `parse_usage` matched `<NAME>` but not
`[FROM]`, which would have made the box's positional source invisible and pushed the planner into its
"grammar-not-read" refusal path for every create on this lab.  20 hub-side pins and 26 detection-side pins cover
the classifier against the verbatim box output, the grammar against the verbatim `--help`, and the job refusing
**without ever opening a connection** - the command paths in those pins raise on purpose.

## Method note: a pytest-free pre-check for the pages and parsers

Running pytest locally is refused by this repo's own guard, and a box window is the scarcest resource here, so the
hub's render/store/provisioning pins went through a 60-line fixture shim first (`store`, `tmp_path`,
`monkeypatch`, `no_commands` only - no desktop, no ssh, temp directories only).  It ran 89 of them offline and
caught four things I had written wrong, none of which was the product:

* a fixture whose "failing" run was dated **older** than the passing run, pinning the opposite of the
  newest-verdict rule I thought I was pinning;
* `give_up(note, **extra)` colliding with the store's own `note=` field at four call sites;
* a failed question **not being saved**, so a box page would have gone on showing yesterday's overlay after
  today's question timed out - the gap is now stored and dated;
* three pins whose `confirm` field did not match the overlay they were asking about, i.e. my test's own gate
  firing before the one under test.

The shim is not a test runner and does not replace the pytest run on the box; it is what makes that run mean
something the first time.

## The plan probe ran on the box, and the box corrected two of my rules

Both fixes came from running `probes/provisioning_state.py --plan …` against the *installed* CLI, which is the only
way either of them could have been found: every offline pin passed against fixtures copied out of this box's
`--help`, and both bugs were in what I had concluded from those fixtures.

**`create` takes its source *last*, and my planner put it first.** The box prints:

    Usage: immutable create <NAME> [FROM]

so a freshen of `@base` into `campaign-a` is `immutable create campaign-a @base`. The first planner appended the
source and then the name, because the man page in the lab's reference material (a newer 0.5.0) writes the same
intent as `create <NAME> --from <SOURCE>`; the plan the box printed back was

    will run: immutable create @base campaign-a

- an overlay *named* `@base`, snapshotted from a source that does not exist yet. Nothing ran, because the probe
  only prints plans, and that is the whole reason the probe exists. The planner now fills positional **slots** by
  meaning in the order the usage line prints them (`<NAME>` → the name, `[FROM]`/`<FROM>` → the source), refuses a
  slot it has no value for (`[PARTITION]`) instead of skipping it, and refuses a required positional source that
  was not named. Re-run on the box after the fix: `immutable create campaign-a @base`.

**A refused plan still advertised a runnable step.** `--plan reset --name test` on a box standing in `test` was
refused correctly, and the JSON said:

    "argv": [], "runnable": true, "purpose": "delete and re-snapshot 'test' from @base"

The blanking and the flag were computed in the wrong order, so a consumer that read `runnable` (which is exactly
what a hub job would naturally read) would have acted on a refused plan. Now a refused plan marks **every** step
`runnable: false`, keeps the command it declined to run under `withheld` so the page can show it, and the hub's
job loop gates on `runnable` rather than re-deriving its own rule - two definitions of one rule is how the flag
and the argv disagreed in the first place. The probe prints the three kinds of step apart (`will run`, `hub does:
reboot`, `NOT RUN: <withheld command>`) because one word for all three blurs them.

**Privilege is a route, not a gate, and one probe cannot find it.** This box answers both `sudo -n true` and
`sudo -n immutable status` with `sudo: a password is required`. An *armed* box in this lab grants the harness's
own helpers passwordlessly without granting `immutable` at all. So a single privilege probe answers a question
nobody asked, and had been hiding the action on a box that genuinely has it: detection now asks **both** (a
blanket grant and the verb itself) and records which of three routes applies - `passwordless`,
`passwordless-for-other-commands`, or `passphrase-required`. The action is offered regardless, because the job
carries a passphrase to `sudo -S` on **stdin** - the route `scripts/reboot_box.sh --pass-stdin` already uses - and
a job that reaches a passphrase route without one stops before its first verb, with the box's own note in the
reason. Nothing about a passphrase ever goes in a command line, where it would sit in the box's process list for
the whole plan.

103 pins pass offline (33 detection/grammar, 27 hub-side provisioning, 43 render/store); the grammar and the
refusal were then re-checked against the box, which is where both bugs had actually been hiding.

## Item 24's mute half: measured twice, negative, with the aims named

`probes/sound_apps_rows.py --set 35 --mute` (and again with `--open`) ran twice on the corrected tree with both
streams capped at 35%. The page draws two rows and the harness reads each row's slider value from the widget, not
from OCR: `slider 'probe-stream-a' value 35 … band=[2727, 321, 635, 25]`. Every candidate aim left the server
untouched:

    'probe-stream-a' icon left of the name @ [2705, 333]: click sent; muted False -> False
    'probe-stream-a' leftmost word on the row ('©') @ [2733, 332]: click sent; muted False -> False
    'probe-stream-a' right edge of the row @ [3348, 333]: click sent; muted False -> False
    (same three for 'probe-stream-b' at y 382)

and the row-opening question came back the same way: right-edge, centre and name aims each left the page at
`words 11 -> 11`, `appeared []`, no balance row. So on **this** build the Applications page has a per-application
volume slider and no per-application mute or expander at any aim the harness has measured. That is a real answer
about the software, not a gap in the harness - the aims are named, the server's `Mute:` line is the witness, and
both runs are in bundles.

Two things worth recording so the next reader does not repeat them: `--settle` is **not** an option of
`sound_apps_rows.py` (that command line was mine, and argparse refused it before measuring - a clean refusal is
worth more than a silent default), and the earlier off-page aims in this probe were a box-arithmetic error, since
`read_page` boxes are `(text, x, y, w, h)` and the old code read them as corners.

## The fade sampler's `devices` column is broken, and what it did show

`/home/system76/audio-fade.log` holds 40 samples at 120s, `power_save=1` throughout, `uptime=22s → 4703s`:

* `devices=[]` in **every** sample, including the first at 22s of uptime. A column that is empty at 22 seconds is
  a broken query, not a fact about the box - and the same box named two cards over `pactl list cards` two hours
  later. The sampler scrapes `wpctl status` between `/Audio/` and `/Video/` with a pattern that matches nothing on
  this box's output. Nobody should read "the card disappeared" out of that column; the re-read version of the same
  question uses `pactl list cards short`, whose format was checked first.
* `codec_runtime` does move, and that is the column worth keeping: `suspended,active,suspended` at 22s and 142s,
  then `suspended,suspended,suspended` from 262s to 4703s.
* the clock in this log belongs to whichever boot produced each line: the box I probed at 16:52 reported
  `boot: 2026-12-29 08:20:15`, while this log's first line is `15:20:38Z uptime=22s`. A sampler that survives a
  reboot keeps writing, so a "fade curve" is a **per-boot** curve and has to be read with the boot it started in.

So the `power_save=0` question is narrowed to one measurable thing: does a playing stream wake the codec from
`suspended`, or does the codec stay suspended and audio come out of a path that has to be warmed some other way?

### Measured: a stream wakes it, two hours into a boot, with `power_save=1`

`/tmp/opencode/box-codec-wake.sh` ran on `10.17.90.120` at **uptime 6036 s** - long past the point where the old
sampler claimed the audio had faded - with the sampler's broken column replaced by queries whose output format was
checked first (`pactl list cards short`, `pactl list sinks short`, `/sys/bus/hdaudio/devices/*/power/runtime_status`):

| moment | cards | codecs (`C0D0,C1D0,C1D2`) | sink inputs |
| --- | --- | --- | --- |
| idle, t0 | both present | `suspended, suspended, suspended` | 0 |
| two quiet streams playing, t+8s | both present | `suspended, **active**, suspended` | 2 |
| still playing, t+23s | both present | `suspended, **active**, suspended` | 2 |
| streams stopped, t+35s | both present | `suspended, suspended, suspended` | 0 |
| t+60s, t+120s | both present | `suspended, suspended, suspended` | 0 |

Three conclusions, and they change what the harness needs:

1. **The card never disappears with boot age.** Both PipeWire cards were present at 6036 s, and both sinks - in
   state `SUSPENDED`, which is runtime power management, not absence. The old `devices=[]` column was a broken
   query, and the "audio fades as a boot ages" story was never about the card going away.
2. **A stream wakes the codec on demand.** The Intel PCH codec went `suspended → active` inside 8 seconds of two
   streams starting, and back within about 14 seconds of them stopping. So `power_save=0` is **not** needed for
   this harness's audio items: they already start streams, and the witness that matters is read *while a stream is
   playing*. The owner's `power_save` question closes as "leave it at 1"; the requirement it puts on the harness is
   ordering, not kernel parameters - measure during playback, not after.
3. **`wpctl` and `pactl` are not interchangeable, not even for identity.** `wpctl status` prints its devices as
   `48. HDA NVidia  [alsa]` - the bracket holds the **driver**, so the old sampler's pattern, which expected a
   volume like `[0.58]`, matched nothing in the Devices section (that bracket form appears under Sinks). And the
   two tools number separately: the same box showed `wpctl` sinks `35`/`60` against `pactl list sinks short`
   indices `60`/`61`. A witness that mixes one tool's id with the other's would aim at nothing, so the harness's
   sound witnesses stay on `pactl` and name streams by `media.name`, not by index.

## The checklist is the front page, and every item now has to be readable

Two asks in one message: "the primary view for the tests should be the checklist ... a user friendlier default
primary view of results, more details should be accessible", and "if we've added any tests to the checklist we
should write up a friendly checklist item for what it's testing". Both are now enforced by data and a gate rather
than by care.

**What moved.** `/` no longer opens on run tables: it opens on the checklist, grouped by section, one line per
checkbox - the item in a plain sentence, its state, and a detail link. The run rows went below it (newest five,
the full list one click away), because a run is how a checklist line reaches its proof, not the thing the page is
about. `/checklist` is the same list on its own and `/checklist/<suite>/<n>` is the detail page, which is where the
harness's vocabulary went: the upstream checkbox wording, the bundle ids, the verdicts under each id, the runs, the
evidence files, the decision prose. A pin fails if an item id such as `added.sound_apps_streams_visible` appears on
the front page.

**What was written.** 71 checklist items - 36 COSMIC Settings, 35 system76-power - each got a `friendly` sentence,
including the 24 graphics-mode transitions and 6 brightness items whose checkbox text is a fragment nobody
unfamiliar with the repo can read (`Integrated → NVIDIA`). The four items covered by tests *this project* added
(`added.sound_balance_works`, `added.sound_balance_after_volume`, `added.sound_apps_streams_visible`,
`added.sound_app_volume_only_selected`, `added.sound_apps_stream_removal`) also got `coverage_friendly`: what our
test does, said honestly - item 24's line states that the mute half has no test because no aim on that page has
been found that changes the server's mute state, which is today's measured result.

**The gate, so it cannot rot.** `scripts/check_checklist_friendly.py`, wired into `hooks/pre-commit`, refuses: an
item with no `friendly`; a fragment (no sentence ending, under 25 characters); a 240-plus-character paragraph in a
row meant to be scanned; the checkbox cell copied instead of translated; code identifiers or backticks in the
friendly line (that line exists precisely for a reader who does not know the ids); and an `added.*` coverage with
no written-up description, or one too short to name both the action and the witness. 11 pins cover each shape from
both directions, and the gate reports the item by number:

    check_checklist_friendly: OK - 71 checklist items all read as sentences, 4 of them covered by
    an added test and described in words

**One thing the first render taught me.** The state column originally printed the same sentence under every
uncovered item - "the manifest says nothing covers this checkbox; the reason is on its detail page" - about twenty
times, which is noise that trains a reader to skip the column. The manifest already holds the real reason in
`needs`, so the row now quotes its first sentence: *nothing is paired or in range*, *no second card on this box*,
*the box's only link is Wi-Fi*. A row that repeats a boilerplate sentence is a row that says nothing; a row that
quotes the reason is a row a person can act on. Pinned both ways, including the case with no reason at all, which
still gets a word rather than a blank.

**Vocabulary, kept honest.** The dashboard's counts now say which level they describe: `{settled}/{checkboxes}
checklist items with a verdict` at the top, and below it "N **test** item(s) have a most recent verdict that is not
a pass" - because a checklist checkbox and a bundle item id are not the same unit, and the earlier wording let a
reader add the two numbers together.

## Making the checklist readable turned up fifteen tests that answer no checkbox

The friendly-line work had a side effect nobody expected: writing the gate that describes what our own added tests
check also made it possible to ask the reverse question - **which ids does this project's code emit that no checkbox
claims?** Fifteen, and they split into two kinds, both worth recording because they are different facts.

**Coverage the checklist never asks for (three).** `added.panel_size_slider` and `added.panel_opacity_slider`
(`tests/cosmic-settings/test_panel_sliders.py`) exercise the panel's size and opacity controls; COSMIC Settings'
`TESTING.md` has no panel-size or transparency checkbox, so those two tests answer a question the upstream list
never asks. `added.display_overlap_gap` (`tests/cosmic-settings/test_display_overlap_gap.py`) measures the gap left
between two displays after a rearrange, which is finer than the one line upstream does have about rearranging by
dragging. All three have runs recorded in `docs/checklist-coverage.md` - they are real work whose results reach the
store and then never reach the checklist.

**Evidence ids that assert nothing (the rest).** `added.sound_page_rows`, `added.sound_rows`, `added.applications_page`,
`added.touchpad_page`, `added.window_placement`: page-state dumps and geometry readings recorded beside a verdict,
not claims in their own right. Left unnamed they would have looked like missing coverage, which is a different kind of
wrong.

Both kinds are now declared in `checklists/beyond-checklist.json`, one id per line with a sentence saying what it
measures and why no checkbox asks for it. `scripts/check_checklist_friendly.py` refuses an `added.*` id that is
neither joined to a checkbox nor declared there, and refuses a declaration whose reason is shorter than a sentence,
and refuses a declaration that has gone stale because the join was later added. The scan looks at probes, drivers and
the suite tests under `tests/<suite>/` - not the harness's own unit tests, which fabricate bad ids on purpose, as
this gate's pins do.

**And a join that the documents already stated, which the table had lost.** Item 19 ("output and input volume sliders
work independently") and item 21 ("amplification toggles work") say in `docs/cosmic-settings-checklist.md` that they
are covered - "**automated** as `added.sound_output_volume`…", "**automated** as `added.sound_amplification_switch`
and `added.sound_amplification_ceiling`" - and the hand-kept join table had no row for either. So the coverage page
called both checkboxes uncovered while their tests existed and had passed runs written up two sections away.
`COSMIC_IDS`/`COSMIC_TESTS` now carry items 19 and 21, both got a `coverage_friendly` write-up like the other
added-test items, and the join gate was widened: an id named in a checkbox's own document line must be in the join
table, not just an id introduced by the word "**wired**". Two exclusions keep that gate honest rather than noisy - a
test file cited by a row (`test_sound_volume.py`) is not a bundle id, and a `setup.*` id names the harness's own
preparation, never the product claim, so joining one would invent coverage (item 20's row cites `setup.sound_page`
exactly because a setup failure is why no verdict stands).

**One line of prose was wrong on the box-side probe, and is fixed here rather than there.** The provisioning probe's
plan output labels steps `will run` / `hub does` / `NOT RUN:`, and a refused plan now marks *every* step not runnable
- the earlier version left the reboot step looking runnable, which is the kind of thing a person reads as permission.

## Job identifiers: the timestamp stays, and the id says what the job claims

Asked while looking at the live queue: *"as far as job identifiers the timestamp is useful but program names and
version tested is friendlier."* Fair. A page of `job-20261229T175422Z` rows is unorderable by eye, and a pair job
queues two of them a second apart.

An id is now `job-<when>-<program>-<side>-<version>`, e.g. `job-20261229T175422Z-cosmic-settings-candidate-1.12.0-33991c1`.
The timestamp stays first: it is what orders the column and keeps two requests apart. The program is the package the
suite is a claim about (`subject_for`, not the test directory), the side is `baseline`/`candidate`, and the version
is the tail of what this hub **declares for that box and side** - package version plus the `apt-cache policy` commit,
because the build epoch and release repeat what the box and the timestamp already say. Per box, since the 24.04 and
26.04 machines are declared different builds. A reprovision job's id names the overlay it will create instead:
`…-overlay-campaign-a`. The follow-up job of a pair used to be `…-other-side`, which told a reader nothing about
which side it was; it now carries its own side and version.

Two rules, both pinned (`tests/test_job_identity.py`, 14 pins):

* **no slot is filled with something nobody declared.** A side with no version on the Settings page gets
  `no-version-declared` in its own id - the same fact the install step refuses on. A hub whose id reads
  `cosmic-settings-1.12.0` while the declaration is empty would be inventing the subject of a run.
* **existing ids are never rewritten.** An identifier is a citation: the abandoned job `job-20261229T150657Z` is
  quoted in this record, in the store, and in the recover control's action URL. The jobs page says explicitly that
  older jobs keep their ids.

Uniqueness moved into the store (`Store.next_job_id`): ids are timestamped to the second, and a pair or a quick retry
can produce two inside one second - before, the second `create_job` would have overwritten the first's file. The
second one now gets a `-2` and still says what the job is. Also fixed on the way: a collected run with no `run_id`
was filed under `f"job-{job['id']}"`, which read as `job-job-20261229T…`.

## Naming a side by branch, and knowing what has to restart

Two asks in one stretch of the afternoon, both about the A/B pair:

> *as far as testing different versions we need to be able to specify the branch to test and it can check versions
> from that. Before running tests it should full-upgrade and reboot the target system then it can sudo apt-manage add
> -y popdev:<branch> to add the version to test to repos then apt policy can show both the release version and the
> version to test*

> *after apt-manage it needs to apt update to pull the new packages*

> *the program needs to be aware of what programs need a reboot after install to be available and which don't*

### What the tools actually said (all read-only, all from 10.17.91.235, 26.04 `resolute`)

`apt-manage` is `repolib` 2.2.2 from `python3-repolib`, and `popdev:` is its own shortcut, documented in the
installed library as `popdev:branchname`:

| question | the box's answer |
|---|---|
| URI for a branch | `http://apt.pop-os.org/staging/<branch>`, Suites = `resolute`, Components = `main` |
| what it writes | `/etc/apt/sources.list.d/popdev-<branch>.sources` **and** `/etc/apt/preferences.d/pop-os-staging-<branch>` with `Pin-Priority: 1002` for `o=pop-os-staging-<branch>` |
| what `-y` means on `add` | `--terse` (skip the "this is what you are adding" prompt); on `remove` it is `--assume-yes` |
| branch name rule | its own validator rejects a `/` and an empty branch |
| does the archive list branches | yes: 278 of them at `http://apt.pop-os.org/staging/`, using letters, digits, dots and dashes only |
| is a branch askable read-only | `.../staging/<branch>/dists/resolute/Release` → 200 (measured `testing-cosmic-settings-pr2378`) |
| what that branch publishes | `cosmic-settings 1.12.0~1798469446~26.04~081599f` |
| what the box runs | `cosmic-settings 1.12.0~1798041764~26.04~93fdf5e`, `system76-power 1.2.8~1797592678~26.04~03dd74e` |

The priorities are the reason the order of operations matters, and they came from apt itself, obtained without root
and without changing the box by pointing apt at a scratch lists directory (`Dir::Etc::sourcelist`,
`Dir::State::lists`):

```
cosmic-settings:
  Installed: 1.12.0~1798041764~26.04~93fdf5e
  Candidate: 1.12.0~1798041764~26.04~93fdf5e
  Version table:
     1.12.0~1798469446~26.04~081599f 500
        500 http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378 resolute/main amd64 Packages
 *** 1.12.0~1798041764~26.04~93fdf5e 1001
       1001 http://apt.pop-os.org/release resolute/main amd64 Packages
        100 /var/lib/dpkg/status
```

Saved as `tests/fixtures/apt_policy_two_origins.txt`.  Three facts in those bytes: the release archive is pinned at
**1001** (not apt's 500 default), an un-pinned staging branch is **500**, so it is `apt-manage`'s **1002** pin that
makes the branch build the candidate - and `apt-get update` is what puts the 500 row there at all.  Without that
update the table is indistinguishable from a branch that offers nothing, which is why the hub treats it as a separate
rung with its own exit code (14) rather than as part of "add the repo".

So the sequence `scripts/apt_branch.sh` runs is: full-upgrade → reboot → wait for the session → `apt-manage add -y
popdev:<branch>` → `apt-get update` → read the box's own policy answer → install *that* version.  The upgrade comes
first because the branch is pinned above the release archive: upgrading afterwards would pull branch builds of
everything on the machine.  Every rung has one exit code and a recorded tail (10 no apt-manage, 11 no `popdev:`
shortcut, 13 refused privilege, 14 update failed, 15 branch offers none of our packages, 16 nothing configured to
remove, 18 branch not published for this release, 19 upgrade refused).

### What has to restart, read off the packages

| package | class | measured from |
|---|---|---|
| `cosmic-settings` | `launch` | `dpkg -L` ships no unit; the harness launches the window itself |
| `cosmic-settings-daemon` | `session` | ships only `/usr/bin/cosmic-settings-daemon`, no unit and no D-Bus activation file |
| `system76-power` | `service` | ships `com.system76.PowerDaemon.service`; postinst calls `deb-systemd-invoke` on it |
| kernel / driver / firmware | `reboot` | `dpkg -L` shows `/lib/modules`, `/lib/firmware`, `/boot/vmlinuz` |
| anything unknown | `reboot`, marked unmeasured | the safe direction, stated as an assumption in the job record |

`needrestart` — Ubuntu's own answer to this question — is **not installed** on either lab box.  The witness is
`stat -c %Y /proc/<pid>` (measured: daemon pid 1245, `started=1798494288`), because `systemctl show -p
ExecMainStartTimestamp` prints `Mon 2026-12-28 14:44:48 MST` and `date -d` refuses that bare timezone.  A file's
mtime is not an install witness and is never used: `/usr/bin/cosmic-settings` carries mtime `2026-12-23` for a
package built later, because dpkg preserves the tarball's timestamps.

### Two defects found on the way, both mine

1. **A parser written against a protocol its producer does not emit.**  `parse_branch_probe` read `SOURCE` and `PIN`
   lines; the first draft of `apt_branch.sh probe` printed neither.  Caught only by running the probe on a box.
2. **Shell quoting that `bash -n` cannot see.**  One echoed word was written `echo '… box\'s repolib'`; bash closes
   the word at that apostrophe and reads the rest of the file inside a string.  The script ran, exited 0, and skipped
   four lines of its own output — which on a hub page would have printed an absence as a fact about the box.

Both classes are now gated by `scripts/check_probe_protocol.py`, wired into `hooks/pre-commit`: it holds each script
to the key list its reader declares (`BRANCH_PROBE_KEYS`, `RESTART_KEYS`), and flags an escaped apostrophe inside
single quotes or a single-quoted word spanning lines.  Its pins include the exact line that broke, so the gate cannot
 quietly forget the bug it was written for.  New pins: `tests/test_apt_branch.py` (23), `tests/test_restart_effect.py`
(16), `tests/test_probe_protocol_gate.py` (10) — 299 offline pins green, 2 parametrized ones waiting for a lab-box
pytest.

### Not done yet

Nothing on this batch has touched a box's package state: no branch has been added, no full-upgrade run, no unit
restarted.  That needs a go-ahead, and a password for a box where `sudo -n true` answers "a password is required".
