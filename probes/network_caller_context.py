#!/usr/bin/env python3
"""Can this box actually run checklist item 1, and from which session would the clicks be made?

    - [ ] Able to disconnect from and connect to a network.

Before anything is disconnected, five things have to be true on the box, and none of them can be read out of a
config file.  This probe asks each of them of the box itself and prints the answers.  It clicks nothing, and the
only thing it starts is a Settings window it stops again.

1. **Which login session a launched app lands in.**  Measured on 10.17.91.235 (26.04) on 2026-12-29: a Settings
   window started from an ssh command ran in `…/user-1000.slice/session-43.scope`, and NetworkManager refused its
   `Disconnect` with `result="fail" reason="Not authorized to deactivate connections"`; the same user's window in
   the seated session (`session-2.scope`, seat0/tty1) was granted.  So the answer is read back from
   `/proc/<pid>/cgroup` after the start, never inferred from the command line (`harness/cosmic/launch.py`).
2. **What NetworkManager grants each context**, asked with `nmcli general permissions` in both - the harness's own
   context and the user manager's tree the app is started in.  Measured the same day: `network-control:auth` from
   the ssh scope, `network-control:yes` from the manager.  A test that skips this question measures its own launch
   method and reports it as a product fault, which is exactly the false finding this probe exists to prevent.
3. **Whether the login keyring is locked**, from the secrets service (`Collection.Locked`), because a locked
   keyring is why COSMIC raises `Unlock Login Keyring` when the Wi-Fi card comes back, and an item that cannot
   read the card cannot judge the page.
4. **Which ways back in the box offers** (`network.rejoin_paths`) and whether the guard accepts them
   (`network.guard`) - on a Wi-Fi-only box a refused guard means nobody may press the button at all.
5. **Whether the journal half of the witness is readable** by this caller.  `nmcli device` samples, and nine
   samples across six seconds missed a deactivate-and-reconnect once; the journal is the record.  Reading it needs
   `adm`, and "cannot read it" is reported as a gap, never as "nothing happened".

Run on the box, in the session environment:

    cd ~/gui-testing && ./scripts/run_probes.sh          # or directly:
    .venv/bin/python probes/network_caller_context.py
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts                   # noqa: E402
from harness.cosmic import launch, network                  # noqa: E402
from harness.cosmic.keyring import locked as keyring_locked  # noqa: E402
from harness.cosmic.state import run_witness, settings_running  # noqa: E402

#: The checklist item these preconditions belong to, so the bundle's detection record names the item.
ITEM = "network.disconnect_and_reconnect"

#: Transient unit this probe uses for its own Settings window.  Prefixed like `launch`'s so a leftover unit is
#: findable by name, and named separately from a run's unit because a probe and a suite may not share one.
PROBE_UNIT = "gui-testing-cosmic-settings-probe"


def session_picture() -> dict:
    """Where this process sits, and what logind says about the sessions on this box."""
    own = launch.process_scope(os.getpid())
    sessions = launch.session_scopes()
    seated = [item for item in sessions["sessions"] if item["seat"]]
    return {"harness_scope": own, "sessions": sessions["sessions"], "seated": seated,
            "graphical_session": sessions["graphical"], "unreadable": sessions["unreadable"],
            "note": sessions["note"]}


def permission_pair() -> dict:
    """The same question asked twice, because the two answers are the finding.

    Asked in the harness's own context (`via_user_manager=False`) and in the user manager's tree, which is where
    :func:`harness.cosmic.launch.start_app` puts the app.  `network-control` is the action a `Disconnect` needs.
    """
    own = network.caller_permissions(via_user_manager=False)
    manager = network.caller_permissions()
    return {"harness_context": own, "user_manager_context": manager,
            "same_answer": own.get("deactivate") == manager.get("deactivate"),
            "would_be_granted_to_launched_app": bool(manager.get("allowed"))}


def start_and_stop_settings() -> dict:
    """Start a Settings window the way a run would, record the scope it landed in, then stop it.

    Nothing is clicked: the question here is only whether the app the harness starts is the equal, in polkit's
    eyes, of the app a person clicks.  The stop is not optional - one window per session is this project's rule.
    """
    env = {key: os.environ[key] for key in launch.PASSTHROUGH_ENV if os.environ.get(key)}
    started = launch.start_app(["cosmic-settings"], unit=PROBE_UNIT, env=env)
    running = settings_running() if started.get("ok") else None
    stopped = launch.stop_app(unit=PROBE_UNIT) if started.get("ok") else {"stopped": False, "note": "never started"}
    return {"start": started, "settings_running": running, "stop": stopped,
            #: Read back, not assumed: an app in the user manager's own tree sits under `/user.slice/user-1000.slice`,
            #: and an app started some other way (an ssh session) does not - which is what polkit judged.
            "in_user_manager_tree": (started.get("scope") or "").startswith("/user.slice/user-")}


def guard_answers() -> dict:
    """The guard's own answer, with the settings it was given, so the refusal can be re-checked later."""
    settings = network.configured_network()
    paths = network.rejoin_paths()
    verdict = network.guard(ssid=settings.get("ssid", ""), psk=settings.get("psk", ""),
                            device=settings.get("interface", ""), destructive=True)
    return {"settings_named": {key: (len(value) if key == "psk" else value)
                               for key, value in sorted(settings.items())},
            "rejoin_paths": paths, "guard": verdict}


def journal_is_readable(since: str) -> dict:
    """Can this caller read NetworkManager's record at all?  Asked now, so a run is not surprised later."""
    events = network.deactivation_events(since=since)
    return {"readable": events.get("readable"), "note": events.get("note", ""),
            "requests_recorded": len(events.get("requested") or []),
            "refusals_recorded": len(events.get("refused") or []),
            "device_lines_recorded": len(events.get("device") or [])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="/tmp/probe-runs", help="bundle root (default /tmp/probe-runs)")
    parser.add_argument("--no-settings", action="store_true",
                        help="skip starting the Settings window (answers 1-2 and 4-5 only)")
    args = parser.parse_args()

    artifacts = RunArtifacts.create(args.out, metadata={"probe": "network_caller_context"})
    print(f"BUNDLE {artifacts.run_dir}", flush=True)

    #: Another driver on the same desktop makes the Settings half meaningless - and this project allows one
    #: window per session, so a second one is a mistake either way.
    busy = run_witness("pgrep -af 'pytest|probes/'")
    others = [line for line in (busy.get("stdout") or "").splitlines()
              if "network_caller_context.py" not in line and "pgrep" not in line]
    if others:
        print("VERDICT: not measured - another driver is on this desktop:", flush=True)
        for line in others:
            print(f"  {line}", flush=True)
        artifacts.finalize(status="unknown")
        return 2

    since = time.strftime("%H:%M:%S", time.localtime(time.time() - 3600))

    #: Each answer is printed as it is measured.  A probe that collects everything and prints at the end loses
    #: every answer when the last question raises, and the questions before it were already answered.
    def ask(heading: str, answer) -> dict:
        print(f"\n== {heading}", flush=True)
        print(network.as_json(answer)[:1800], flush=True)
        return answer

    report: dict[str, dict] = {}
    report["sessions"] = ask("sessions and where this process sits", session_picture())
    report["permissions"] = ask("what NetworkManager grants each context", permission_pair())
    report["keyring"] = ask("login keyring, from the secrets service", keyring_locked())
    report["guard"] = ask("the item's own guard and the ways back in", guard_answers())
    report["journal"] = ask("NetworkManager's journal, read by this caller", journal_is_readable(since))
    if not args.no_settings:
        report["settings_window"] = ask("a Settings window started the way a run starts one",
                                        start_and_stop_settings())

    sessions, permissions = report["sessions"], report["permissions"]
    keyring, guard = report["keyring"], report["guard"]
    blockers = []
    if permissions["user_manager_context"].get("deactivate") != "yes":
        blockers.append(f"NetworkManager answers {permissions['user_manager_context'].get('deactivate')!r} for "
                        "network-control in the user manager's tree: an app started that way cannot deactivate a "
                        "connection, so a `Disconnect` click would measure our launch context, not the control")
    if not permissions["harness_context"]["readable"]:
        blockers.append("nmcli general permissions did not answer in either context: the caller's permissions are "
                        "unknown, and unknown is not allowed")
    if not sessions["seated"]:
        blockers.append("logind reports no session with a seat: there is no graphical session to drive")
    if keyring.get("locked") is None:
        blockers.append("the secrets service would not say whether the login keyring is locked")
    if not guard["guard"].get("ok"):
        blockers.append("the item's own guard refuses this box: " + "; ".join(guard["guard"].get("reasons") or []))
    if not report["journal"]["readable"]:
        blockers.append("NetworkManager's journal is not readable by this caller, so the deactivation record - the "
                        "only non-sampling witness this item has - would be missing from a run")

    print("\nVERDICT:", flush=True)
    if blockers:
        for line in blockers:
            print(f"  not ready: {line}", flush=True)
    else:
        print("  ready: this box may run the item, and the app a run starts is a caller NetworkManager obeys",
              flush=True)
    artifacts.save_detection(ITEM, "detect", report, step="preconditions")
    #: `unknown` when a precondition could not be asked, `passed` only when every one of them was answered **and**
    #: accepted.  A box that is not ready is not a box whose networking is broken: that distinction is the whole
    #: point of running this before the destructive item.
    unanswered = (not permissions["harness_context"]["readable"] or keyring.get("locked") is None
                  or not report["journal"]["readable"] or sessions["unreadable"])
    artifacts.finalize(status="unknown" if (blockers and unanswered) else
                       ("passed" if not blockers else "unknown"))
    return 0 if not blockers else 1


if __name__ == "__main__":
    raise SystemExit(main())
