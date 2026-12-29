"""Fixtures shared by the COSMIC Settings checklist tests.

Two things happen here, and both are decisions the individual tests should not have to repeat:

* **Capability skip.** `harness.cosmic.capability.cosmic_capability()` answers whether this box can
  run the suite at all - COSMIC session, reachable compositor, `cosmic-settings`/`cosmic-randr`/
  `tesseract` present.  A box that cannot run it reports a skip with the reason, which the report
  prints in its `Skipped:` section; that is different from `not_run`, and different from a pass.
  Measured 2026-12-21: 10.17.90.167 (22.04, GNOME/X11) has no COSMIC at all, so its whole suite must
  be a skip rather than forty tests that click nothing.
* **One window for the whole session.** Measured 2026-12-28 by the person watching the box: the
  old per-test cycle "really doesn't need to happen" - settings closed and reopened once per
  test, a launcher dance and a window flash every few seconds.  The window is now opened once
  and reused while `settings_running()` and an adopted window stand; only a death respawns it
  (close3 measured a useful state: `alive=True, boxes=3` - process alive, no usable window
  after a page crash - which is respawned, not skipped past).  The union rule that made the
  fixture close leftovers is inside `open_settings` itself: a fresh launch is measured as the
  region it changed, and it closes anything running before launching, so one window at a time
  is enforced where the measurement happens, not only at teardown.
"""
from __future__ import annotations

import pytest

from harness.cosmic.capability import cosmic_capability
from workflows.cosmic_settings import CosmicSettingsWorkflow


@pytest.fixture(scope="session", autouse=True)
def residue_report():
    """Leave the box's config and sound state where the run found it, and say whether that worked.

    Reported 2026-12-28 by the person using the box: after runs, values the suite had probed were still
    set (`show_seconds = true` long after its item passed, a sink left at 51% against a 40% start).  A
    WARNING inside one test can miss that - the write may have come from an earlier test whose restore
    printed nothing, or from an interrupted run whose test never reached its `finally`.  The session sees
    the whole run: whatever it leaves, it puts back, and then proves it did.

    **Restore, not report.**  The first version of this fixture only compared a list of six key names, and
    measured runs showed that was not enough twice over: on the pristine 24.04 overlay (bundle
    `20261228T192022Z-1d5d0b`) it named six leftover keys while a second look at the box found **eleven**
    leftover files, because a check that only watches the names it was written with cannot see a key it was
    not written with.  So the baseline is now the whole `~/.config/cosmic` tree with its bytes
    (`snapshot_config_contents`), and the teardown writes back what changed and deletes what the run
    created.  Deleting is the correct return for a COSMIC setting: the file IS the override, and the state
    the box was found in was "no override".

    The verification is measured after the restore, on the same tree, so the sentence
    "every probed value is back where the run found it" is an observation rather than a hope.  What cannot
    be put back - an audio card that vanished mid-run, a config file the run could not read - is named as a
    gap, never as a pass.  And a value the harness asked the server to write back, and the server did not
    write back, is named as **the harness's** failure rather than as state the run left behind: the box is in
    the same state either way, but the sentence decides whether the next person debugs cosmic-settings or our
    own `pactl` path.
    """
    from harness.cosmic.audio import default_device, device_state, set_volume
    from harness.cosmic.state import (CONFIG_ROOT, read_config_value, restore_config_contents,
                                      snapshot_config, snapshot_config_contents)

    #: the keys individual items probe by name.  Kept for the *message* - a leftover `Panel/v1/size` is more
    #: legible to a reviewer than a file path - while the restore itself works on the whole tree.
    keys = ("com.system76.CosmicPanel.Panel/v1/autohide",
            "com.system76.CosmicPanel.Dock/v1/autohide",
            "com.system76.CosmicPanel.Panel/v1/size",
            "com.system76.CosmicPanel.Panel/v1/opacity",
            "com.system76.CosmicAppletTime/v1/show_seconds",
            "com.system76.CosmicAppletTime/v1/military_time")
    config_baseline = {k: read_config_value(CONFIG_ROOT, k) for k in keys}
    tree_baseline = snapshot_config_contents()
    tree_hashes = snapshot_config()
    audio_baseline = {w: device_state(w) for w in ("sink", "source")}
    audio_names = {w: default_device(w) for w in ("sink", "source")}

    yield

    left: list[str] = []
    gaps: list[str] = []
    #: things the harness asked the server to put back and the server did not put back.  Separate from `left`
    #: on purpose - see the print at the end.
    restore_failed: list[str] = []

    # 1. Put the config tree back, then look again.
    restored = restore_config_contents(contents=tree_baseline)
    if restored.get("note"):
        gaps.append(f"config: {restored['note']}")
    if restored["rewrote"]:
        print(f"[residue] config rewritten to the baseline: {restored['rewrote']}", flush=True)
    if restored["removed"]:
        print(f"[residue] config files the run created, removed: {restored['removed']}", flush=True)
    for failure in restored["failed"]:
        gaps.append(f"config: could not restore {failure}")
    after = snapshot_config()
    if after != tree_hashes:
        for rel in sorted(set(after) | set(tree_hashes)):
            if after.get(rel) != tree_hashes.get(rel):
                left.append(f"config file {rel}: {tree_hashes.get(rel)} -> {after.get(rel)}")

    # 2. The named keys, stated in the words a reviewer expects, checked against what was found.
    for k, was in config_baseline.items():
        now = read_config_value(CONFIG_ROOT, k)
        if (now or "") != (was or ""):
            left.append(f"{k}: {was!r} -> {now!r}")

    # 3. Sound state, written back with the server's own command (the aim-free path), then re-read.
    from harness.cosmic.audio import channel_percents
    for which, was in audio_baseline.items():
        if not was:
            gaps.append(f"{which}: no device at session start - nothing to compare against at the end")
            continue
        channels = channel_percents(was)
        attempted = False
        try:
            if channels:
                written = set_volume(which, channels)
                attempted = True
                if not written.get("ok"):
                    gaps.append(f"{which}: could not write the baseline back ({written.get('note')})")
            now = device_state(which)
            changed = channel_percents(now) != channels
        except Exception as error:  # noqa: BLE001 - the report survives its own helper failing
            # Measured 2026-12-29 (run `20261229T042757Z-686942`): a TypeError inside the restore helper killed
            # this fixture's teardown, so the run produced **no residue line at all** - and a hub reading the
            # collected log counted zero.  Silence and a clean bill are not the same result, and a self-report
            # that can be silenced by a bug in the code it is reporting on is not a self-report.
            gaps.append(f"{which}: the sound check itself failed ({type(error).__name__}: {error}); "
                        f"this device is NOT counted as clean")
            continue
        if changed:
            name = default_device(which)
            if name != audio_names[which]:
                gaps.append(f"{which}: the default device changed ({audio_names[which]} -> {name}); "
                            f"its volumes cannot be compared as the same object")
            elif attempted:
                # The harness issued `pactl set-*-volume` with the saved percents and the server answered
                # something else.  That is our write path failing, and saying so is not politeness: a line
                # reading "this run LEFT the sink at 51%" sends the next person to look at cosmic-settings,
                # when the thing to look at is our own restore.  The value really is still wrong on the box
                # either way, so it is reported, never hidden.
                restore_failed.append(f"{which} {name}: asked the server for {channels}, it answered "
                                      f"{now.get('channels')}")
            else:
                left.append(f"{which} {name}: {channels} -> {now.get('channels')}")

    if gaps:
        print("[residue] could not verify these, so they are NOT counted as clean:", flush=True)
        for line in gaps:
            print(f"  [residue] {line}", flush=True)
    if restore_failed:
        print("[residue] the harness's OWN restore write did not land these - our tooling, not the "
              "settings app:", flush=True)
        for line in restore_failed:
            print(f"  [residue] {line}", flush=True)
    if left:
        print("[residue] this run LEFT these away from where it found them, after restoring:", flush=True)
        for line in left:
            print(f"  [residue] {line}", flush=True)
    if not left and not gaps and not restore_failed:
        print("[residue] none: the config tree and the sound state are byte-for-byte and percent-for-percent "
              "where the run found them", flush=True)


@pytest.fixture(scope="module")
def cosmic(pytestconfig):
    """A COSMIC Settings window on a box that can run the suite, or a skip."""
    report = cosmic_capability()
    if not report["ok"]:
        pytest.skip(f"box cannot run the COSMIC Settings suite: {report['reason']}")
    yield report


#: nodeids whose test failed or skipped, recorded by the hook below so the fixture can decide whether the
#: working frames are worth keeping
_problem_outcomes: dict[str, list[str]] = {}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Remember failed and skipped phases.

    Working frames stay in scratch for a passing test - one panel item archived 54 files when every capture
    was kept, almost all of them crops of the same strip.  A failure or a precondition skip is the opposite
    case: the frames that led there are the whole point of the run, so the fixture flushes them into the
    bundle for exactly those outcomes.
    """
    outcome = yield
    report = outcome.get_result()
    if report.outcome in ("failed", "skipped"):
        _problem_outcomes.setdefault(item.nodeid, []).append(f"{report.when}:{report.outcome}")


#: the one window of the session, kept between tests (opened by the first that needs it)
_shared_window: dict[str, CosmicSettingsWorkflow] = {}


@pytest.fixture(scope="session", autouse=True)
def one_window_per_session():
    """Close the shared window once, at the end of the session, and report it.

    This is also the honest place for the old per-test "still running after teardown" note: a
    window that outlives the session is harness housekeeping, seen once, not 35 times.
    """
    yield
    wf = _shared_window.pop("wf", None)
    if wf is None:
        return
    closed = wf.close_settings(item_id="cosmic_settings.session")
    if not closed.success:
        print(f"[cosmic] settings window still running at session end: {closed.summary}", flush=True)


@pytest.fixture
def settings(artifacts, cosmic, request):
    """The session's COSMIC Settings window: reused while it lives, respawned when it dies."""
    from harness.cleanup import register_cleanup
    from harness.cosmic.state import settings_running

    wf = _shared_window.get("wf")
    if wf is None:
        wf = CosmicSettingsWorkflow(artifacts=artifacts)
        _shared_window["wf"] = wf
        register_cleanup(wf.close_window)     # an interrupted run still closes the window
    if not (settings_running() and wf.window):
        opened = wf.open_settings(item_id="cosmic_settings.session")
        if not opened.success:
            _shared_window.pop("wf", None)    # a failed open must not poison the shared slot
            pytest.skip(f"COSMIC Settings did not open: {opened.summary}")
        if "not on" in opened.summary:
            # Which output the compositor opened the window on is not the harness's decision, and on a two-output box
            # it decides how legible the page is: six items skipped on 24.04 (bundle 20261226T015444Z-ad7887) over a
            # window placed on the scale-1 output.  Saying so here means a later skip's cause is in the log next to
            # the launch, not only in that item's message.
            print(f"[cosmic] WARNING: {opened.summary}", flush=True)
    yield wf
    problems = _problem_outcomes.get(request.node.nodeid)
    if problems:
        wf.flush_working("failed-" + "-".join(problems))


# --------------------------------------------------------------------------- the Sound page
#: the page key, not the sidebar word: `go_to_page` is answered by
# `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page`, which reads `sound`
SOUND_PAGE = "sound"


@pytest.fixture
def probe_streams_running():
    """The two distinct probe streams, started for the item and stopped after it.

    Its own fixture so an item that needs to END one of them (the "a closed stream leaves the
    sub-page" checklist item) can reach the pids; `sound_page` depends on it for every other
    audio item.  The streams are the manual method's "more than one video in tabs" reproduced
    offline (stated 2026-12-28): two concurrent streams, low-level band-limited noise, each
    under its own PipeWire app name, so separation is provable - loudness/duration rules and the
    resolution chain (hub resource -> repo copy -> fallback) live in `harness/cosmic/audio.py`.
    The state print makes every witness answer readable in the state it was taken in; playback
    itself never decides a verdict.
    """
    from harness.cosmic.audio import STREAM_APPS, probe_streams, sink_states, start_streams, \
        stop_streams, stream_bands, stream_peaks, wait_for_streams

    streams = start_streams(2)
    #: The read is a wait, not a glance: measured 2026-12-29, the sink inputs exist ~2 s after the players
    #: are launched, and a single read here printed `{}` about a box whose streams were starting fine - a
    #: state line that lies is worse than no state line, because the next person reads it as a fact.
    inputs = wait_for_streams(tuple(app for app, _ in STREAM_APPS))
    print(f"[audio] live streams: pids={streams['pids']} apps={streams.get('apps')} "
          f"note={streams['note']} states={sink_states()} peaks={stream_peaks()} "
          f"bands={stream_bands()} waited={inputs.get('_wait')}s missing={inputs.get('_missing')} "
          f"inputs={probe_streams()}", flush=True)
    try:
        yield streams
    finally:
        stop_streams(streams)


@pytest.fixture
def sound_page(settings, probe_streams_running):
    """The Sound page, reached by its page key, before anything aims at it.

    Shared by the Sound tests so that "how this page is reached" is stated once, and so a failure to
    reach it is the same skip in every one of them.

    Every automated reading so far was
    taken with both sinks `SUSPENDED` on an idle desktop; the balance presses that left the channels
    stuck (`b50259`/`82da46`) have only ever been seen in that state, and a suspended PipeWire sink and
    a live one are not the same machine - hence the streams the companion fixture puts up.
    """
    nav = settings.go_to_page(SOUND_PAGE, item_id="setup.sound_page")
    if not nav.success:
        pytest.skip(f"Sound page unreachable: {nav.summary}")
    yield nav


# --------------------------------------------------------------------------- auto-hide starting state
PANEL_AUTOHIDE = "com.system76.CosmicPanel.Panel/v1/autohide"
DOCK_AUTOHIDE = "com.system76.CosmicPanel.Dock/v1/autohide"
#: auto-hide **off**: the panel and dock are always drawn.  This is the default, and the state the panel and
#: dock items have to start from - the setting also decides where the compositor places a tiled or maximized
#: window, measured on 10.17.90.120 as `[1925, 38, 1911, 1090]` below the panel when off against
#: `[1925, 6, 1912, 1122]` inside its rows when on, so inheriting the other state silently changes what the
#: next run measures.  An earlier version of this suite restored `OnOverlap` instead, which is not the
#: default and left both lab boxes with auto-hide on.
AUTOHIDE_OFF = "Never"


@pytest.fixture
def autohide_off(settings):
    """Both auto-hide switches off before an auto-hide item runs, and off again afterwards.

    It reports what it found and what it changed, and its teardown only ever moves the switches back to off:
    a test that leaves one on is visible in the log rather than inherited by the next box's run.
    """
    from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, read_config_value

    switches = (("Panel", "Automatically hide panel", PANEL_AUTOHIDE),
                ("Dock", "Automatically dock hide", DOCK_AUTOHIDE))

    def settle(subpage: str, label: str, key: str) -> None:
        if read_config_value(CONFIG_ROOT, key) == AUTOHIDE_OFF:
            return
        if not settings.go_to_page("desktop", item_id=f"setup.autohide.{subpage.lower()}").success:
            print(f"[cosmic] WARNING: cannot reach the Desktop page to reset {key}", flush=True)
            return
        if not settings.open_subpage(subpage, item_id=f"setup.autohide.{subpage.lower()}").success:
            print(f"[cosmic] WARNING: cannot open the {subpage} page to reset {key}", flush=True)
            return
        for attempt in range(3):
            if read_config_value(CONFIG_ROOT, key) == AUTOHIDE_OFF:
                break
            settings.act(label, item_id=f"setup.autohide.{subpage.lower()}-{attempt}",
                         config_roots=(CONFIG_ROOT, STATE_ROOT))
        print(f"[cosmic] reset {key} to {read_config_value(CONFIG_ROOT, key)!r}", flush=True)

    found = {key: read_config_value(CONFIG_ROOT, key) for _, _, key in switches}
    print(f"[cosmic] auto-hide values at start: {found}", flush=True)
    for subpage, label, key in switches:
        settle(subpage, label, key)
    yield found
    for subpage, label, key in switches:
        settle(subpage, label, key)
        now = read_config_value(CONFIG_ROOT, key)
        if now != AUTOHIDE_OFF:
            print(f"[cosmic] WARNING: {key} left as {now!r}, expected {AUTOHIDE_OFF!r}", flush=True)

