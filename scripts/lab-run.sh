#!/usr/bin/env bash
# One box, one driver: deploy, prove the offline self-tests, arm, start the run, and read **that run's** verdict from
# the pointer it wrote for itself (never from `ls -1dt`).
#
# usage: lab-run.sh [--allow-busy] <host> <log-name> "<pytest.sh args, one string>"
set -u

# bash reads a script **lazily, by byte offset**.  On 2026-12-27 I committed a new `scripts/lab-run.sh` while an older
# invocation was still executing, and the running shell resumed at an offset into the *new* file and died:
# `line 45: syntax error near unexpected token )' - after it had already launched a 33-item suite on a lab box.  The
# suite and its bundle were fine; the thing that would have read them was not.  So the driver re-execs from a copy
# that cannot move under it.
if [[ -z "${LAB_RUN_STABLE:-}" ]]; then
  mkdir -p /tmp/opencode
  STABLE="/tmp/opencode/lab-run-stable-$$-$(date +%s).sh"
  cp "$(readlink -f "$0")" "$STABLE"
  export LAB_RUN_STABLE="$STABLE"
  exec bash "$STABLE" "$@"
fi

# Options come first and are few: --allow-busy mirrors deploy.sh's flag for the one deliberate case
# (a known zombie run).  Everything else is the fixed positional triple.
ALLOW_BUSY=0
POS=()
for a in "$@"; do
  if [[ "$a" == "--allow-busy" ]]; then ALLOW_BUSY=1; else POS+=("$a"); fi
done
set -- "${POS[@]}"
HOST="$1"; shift
LOG="$1"; shift
LOG="${LOG%.log}.log"            # always an explicit extension: guessing it is how a log gets "missing"
ARGS="$1"; shift
if [[ $# -gt 0 ]]; then echo "extra arguments: put all pytest.sh args in one quoted string" >&2; exit 2; fi
SSH=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=10 -o ServerAliveInterval=30)
QUIET=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3)

# Which of this machine's own links the traffic uses, when the caller states one.  The alternative on a
# multi-homed hub is a kernel tie-break: measured 2026-12-28, `ip route get <lab box>` chose the copper wire and
# then the Wi-Fi after that interface was bounced, which would make a run's timings a property of the route
# table instead of a choice somebody recorded.  Empty means: do not bind, let the route decide, and say nothing.
if [[ -n "${GUI_TESTING_SSH_BIND:-}" ]]; then
    SSH+=(-b "$GUI_TESTING_SSH_BIND")
    QUIET+=(-b "$GUI_TESTING_SSH_BIND")
    echo "### binding all traffic to source $GUI_TESTING_SSH_BIND"
fi

# The box's own count of live suites, as a printed value judged here (never a remote exit code: `pgrep -c`
# prints 0 AND exits 1; brackets so the checking ssh never counts itself - all three rules measured the
# hard way on 2026-12-27).  deploy.sh's busy check asks a marker FILE; files go stale when runs are cut
# by reboots, and a resume-chain re-run with a stale marker started on 24.04 while a fresh launch
# followed it into the same desktop (bundles 9eb06e/9dfefd: interleaved logs, each suite closing the
# other's settings window, and the older run's cleanup reboot killed the younger mid-collection).
# The launch gates ask for the process count itself, and refuse.
live_pytest_count() {
  # Escaped ONCE (measured the other way the hard way, final6): `"c=\\$(...)"` makes the driver itself run
  # the substitution - `\\` emits a literal backslash and frees `$(` - which both ran pgrep HERE (rule one:
  # nothing of a run executes on this workstation) and, under `set -u`, died on `\$c` expanding locally:
  # `line 45: c: unbound variable`.  The box then received a mangled command, the "did this attempt land?"
  # count read garbage, and two launch attempts (5 and 6) each started a suite.  The single-backslash form
  # below is the one echo-tested on the box on 2026-12-27: `$(...)` and `$c` must reach the box verbatim.
  timeout 60 "${QUIET[@]}" "$HOST" "c=\$(pgrep -fc '[b]in/pytest' 2>/dev/null); [ -n \"\$c\" ] || c=0; echo \"\$c\"" 2>/dev/null
}
refuse_if_busy() {
  local n
  n="$(live_pytest_count)"
  if [[ "${n}" =~ ^[1-9] ]]; then
    echo "REFUSING to proceed ($1): the box reports $n pytest process(es) already running." >&2
    echo "  Two suites share one desktop and destroy each other's windows (measured: 9eb06e/9dfefd)." >&2
    echo "  Wait for the run, or pass --allow-busy if you know it is a zombie." >&2
    exit 1
  fi
}
if [[ "${ALLOW_BUSY}" != "1" ]]; then
  refuse_if_busy "before self-tests and arm: even the setup phase reboots the box"
fi

# Measured on 2026-12-27: I launched a profile run on 24.04 while the COSMIC run's **cleanup** was still in flight.
# Its pytest had exited and `finish_reboot` had already cleared the markers, so every existing gate said "idle" -
# but `bash ./pytest.sh cosmic-settings` (pid 4033) was still alive and about to reboot the box.  My run reached the
# GUI preflight and died in that reboot: the pointer never moved, no bundle, no verdict.  A box *finishing* a run is
# not an idle box, and the markers alone cannot see that moment, so the driver asks the process question directly -
# bracketed, as everywhere else, so the check cannot match itself.
echo "### $HOST: box must be quiet before it is touched (processes, not just markers)"
# `pgrep -c` prints 0 **and** exits 1 when nothing matched, so `$(pgrep -c X || echo 0)` yields two lines - which made
# this gate abort a perfectly idle box on 2026-12-27, on its very first use.  Capture, default empty, compare once.
QUIET_PROBE='py=$(pgrep -fc "[b]in/pytest" 2>/dev/null); [ -n "$py" ] || py=0; wrap=$(pgrep -fc "[p]ytest\.sh" 2>/dev/null); [ -n "$wrap" ] || wrap=0'
busy_seen=0
for i in $(seq 1 10); do
  ans=$(timeout 60 "${QUIET[@]}" "$HOST" "$QUIET_PROBE; echo \"py=\$py wrap=\$wrap\"" 2>/dev/null | tr '\n' ' ')
  case "$ans" in
    *"py=0 wrap=0"*) echo "  quiet after $i probe(s): $ans"; break;;
    *"py="*) busy_seen=1; echo "  still finishing a run (probe $i): $ans"; sleep 45;;
    *) echo "  probe $i: no answer (rebooting?); waiting"; sleep 45;;
  esac
done
if ! timeout 60 "${QUIET[@]}" "$HOST" "$QUIET_PROBE; [ \"\$py\" = 0 ] && [ \"\$wrap\" = 0 ]" 2>/dev/null; then
  echo "ABORT: $HOST still has a suite or its cleanup running; one driver per desktop, and finishing counts as running" >&2
  exit 3
fi

echo "### $HOST: deploy"
bash scripts/deploy.sh "$HOST" 2>&1 | tail -2

echo "### $HOST: offline self-tests (no desktop needed), rc from pytest, failures named"
timeout 900 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && .venv/bin/python -m pytest tests/ -q -rf \
  --ignore=tests/system76-power --ignore=tests/cosmic-settings > /tmp/selftests.log 2>&1; echo "pytest rc=$?"; tail -12 /tmp/selftests.log'

# Collect-only over the FULL tree, including the desktop suites the offline pass ignores.  This is
# not a second helping of the same check: a collection error is an *import graph* property, and the
# offline pass deliberately excludes tests/cosmic-settings - so a name collision that only exists
# when the cosmic-settings conftest is imported (measured 2026-12-28: `from conftest import ...`
# bound to tests/cosmic-settings/conftest.py, ImportError, and pytest's default policy aborted the
# whole selection) passes the gate and then destroys a real run: 30 items selected, 0 executed, one
# boot and one arm cycle spent to learn it.  Collection costs about a second; a wasted desktop run
# costs a reboot.
#
# The offline pass above stays ADVISORY (a failing harness pin does not invalidate a product
# measurement, and I have watched it name real bugs while a suite still measured fine).  This gate
# is HARD: if collection is broken, the run would execute nothing, so the box is not armed and not
# launched.
echo "### $HOST: collection over the whole tree (imports must bind before a boot is spent)"
timeout 300 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && .venv/bin/python -m pytest --collect-only -q tests/ > /tmp/collect.log 2>&1; rc=$?; tail -4 /tmp/collect.log; if grep -q "^ERROR\|error during collection" /tmp/collect.log; then echo "COLLECTION ERROR - refusing to arm/launch: the run would execute nothing"; exit 1; fi; echo "collect rc=$rc"'
if [[ $? -ne 0 ]]; then
  echo "refusing to continue: collection is broken on the box"
  exit 1
fi

echo "### $HOST: arm (passphrase on stdin; its reboot cuts the ssh, rc=255 is expected)"
# The password is a parameter now because the hub submits runs with a password a person typed into a form.
# It defaults to the lab password so hand use is unchanged; nothing here ever prints it.
SSH_PASSWORD="${GUI_TESTING_SSH_PASSWORD:-system76}"
printf '%s\n' "$SSH_PASSWORD" | timeout 600 "${QUIET[@]}" "$HOST" \
  'mkdir -p ~/logs && cd ~/gui-testing && bash scripts/arm_gui_session.sh > ~/logs/arm.log 2>&1; echo "arm rc=$?"; tail -3 ~/logs/arm.log'
echo "ssh rc=$?"

for i in $(seq 1 16); do
  if timeout 40 "${QUIET[@]}" "$HOST" 'true' 2>/dev/null; then echo "  back after $i probe(s)"; break; fi
  sleep 30
done
timeout 400 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && bash scripts/wait_for_session.sh 2>&1 | tail -1'

# A session on this hybrid-GPU box can come up with a compositor that cannot import its clients' buffers:
# the journal fills with `Failed to render texture ... import for wrong devices` (24 of them during
# final5's window, boot of 02:38).  The windows then EXIST - the app is alive, clicks reach it - but paint
# nothing, and every visual verdict silently degrades: sidebars OCR to punctuation, slider crops read as
# "abstract lines and dots", launches change only 18x6 px.  That is lab state, not a product fault, and
# the known lever is a reboot (earlier boots of the same day painted fine).  The suite must not be driven
# into a blind session, so the boot is asked directly (the user can read the journal on these boxes,
# measured), given one reboot, and re-asked; a session that is still blind ends the attempt with the
# reason named - a red from a blind compositor would be a lie about the product.
render_failures() {
  timeout 60 "${QUIET[@]}" "$HOST" 'c=$(journalctl -b --no-pager 2>/dev/null | grep -c "Failed to render texture"); [ -n "$c" ] || c=unknown; echo "$c"' 2>/dev/null
}
rf="$(render_failures)"
if [[ "${rf}" =~ ^[1-9] ]]; then
  echo "compositor render check: $rf failed buffer imports this boot - the known lever is a reboot; rebooting once and re-asking"
  # stdin, not the command line: `echo <pw> | sudo -S` in the remote command puts the password in the box's
  # process list, where any local user (or a `ps` in an artifact) can read it.
  printf '%s\n' "$SSH_PASSWORD" | timeout 60 "${QUIET[@]}" "$HOST" \
    'read -r pw; sudo -n /usr/local/libexec/gui-testing-privileged reboot 2>/dev/null || printf "%s\n" "$pw" | sudo -S reboot' >/dev/null 2>&1
  for i in $(seq 1 16); do
    if timeout 40 "${QUIET[@]}" "$HOST" 'true' 2>/dev/null; then echo "  back after $i probe(s)"; break; fi
    sleep 30
  done
  timeout 400 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && bash scripts/wait_for_session.sh 2>&1 | tail -1' >/dev/null 2>&1
  rf="$(render_failures)"
  if [[ "${rf}" =~ ^[1-9] ]]; then
    echo "REFUSING to launch: this session's compositor still has $rf failed buffer imports after a reboot." >&2
    echo "  Windows exist but paint nothing, so every visual verdict would be a lie about the product (measured: final5/a17d03).  Lab state, not a product fault: fix the GPU/session state and re-run." >&2
    exit 4
  fi
fi
echo "compositor render health: $rf failed imports this boot"

BEFORE="$(timeout 120 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null')"
echo "### pointer before this run: ${BEFORE:-none}"

# Start the suite **detached** and then poll.  A foreground ssh for the whole suite is the shape this script used, and
# it fails twice over: the 24.04 collection runs longer than any sane ssh cap (measured 2026-12-27: `timeout 3600`
# fired at an hour, `rc=124`, while pytest on the box carried on to the end), and a cap firing looks like a run
# outcome when it is the collector's own limit.  Detached, the run survives its watcher, and `watch_run.sh` can join
# it at any point.
#
# `RUN_DESTRUCTIVE_TESTS=1` here forwards that opt-in to the box rather than leaving it to the caller's shell on the
# box.  A reboot suite is the only way to exercise the resume ledger and the cross-boot verdict stamping, so it has to
# be possible to ask for it from one command - and it has to stay opt-in, so the default here is the same "0" the
# harness uses.
EXTRA_ENV=""
if [[ "${RUN_DESTRUCTIVE_TESTS:-0}" == "1" ]]; then
  EXTRA_ENV="export RUN_DESTRUCTIVE_TESTS=1;"
  echo "### destructive/reboot tests: ON (this box will reboot during the run)"
fi

# Checklist item 1 deletes the Wi-Fi profile of the network the box is sitting on.  `network.guard()` refuses that on a
# box whose only route is that network, and it is right to: measured 2026-12-29 on 10.17.91.235, the forget succeeded,
# the join did not, and the box was left unreachable to the hub and to its own rejoin ladder - someone had to walk to
# its screen.  So the opt-in is spelled out here rather than turned on quietly, and it names the condition that makes
# it survivable.
if [[ "${RUN_DESTRUCTIVE_TESTS:-0}" == "1" && "${ARGS}" == *"test_network_disconnect_rejoin"* ]]; then
  #: The settings item 1 needs are the hub's, and a hand-driven run has no reason to have delivered them: the push is
  #: part of a **hub-submitted** run (`push_dut_config`), not of deploying code.  Measured on 2026-12-30 on
  #: 10.17.90.120, where `gui-testing/config.json` still came from `setup.sh` (2026-12-29) and had no `network`
  #: section: the item skipped, and the reason said the hub had named no network when the hub had named one.  So the
  #: driver reads the box's own sections - names, never values - and says what is missing before the run starts.
  sections="$( "${QUIET[@]}" "$HOST" 'python3 -c "
import json,pathlib
p = pathlib.Path(\"gui-testing/config.json\")
if not p.is_file():
    print(\"NO-SETTINGS-FILE\")
else:
    d = json.loads(p.read_text())
    n = d.get(\"network\") or {}
    print(\"sections=%s\" % sorted(d))
    print(\"network_keys=%s\" % sorted(n))
    print(\"ssid_named=%s\" % bool(n.get(\"ssid\")))
    print(\"psk_named=%s\" % bool(n.get(\"psk\")))
    print(\"mode=%s\" % oct(p.stat().st_mode & 0o777))
" 2>&1' )"
  echo "### $HOST settings for item 1: $(printf '%s' "$sections" | tr '\n' ' ')"
  case "$sections" in
    *"ssid_named=False"*|*NO-SETTINGS-FILE*)
      echo "### item 1 will SKIP: this box holds no `network.ssid`.  The hub may have one - a hand-driven run never"
      echo "### pushes settings.  Deliver them with: scripts/hub_push_settings.sh <hub-target> <box-ip>" ;;
  esac
  case "$sections" in
    *"mode=0o66"*|*"mode=0o64"*)
      echo "### WARNING: this box's config.json is world-readable and holds the Wi-Fi passphrase and login password."
      echo "### chmod 600 it, and note that hub/config.py:push_argv is what should have set that mode." ;;
  esac
  if [[ "${GUI_TESTING_ALLOW_WLAN_ONLY:-0}" == "1" ]]; then
    EXTRA_ENV="${EXTRA_ENV} export GUI_TESTING_ALLOW_WLAN_ONLY=1;"
    echo "### item 1 on this box's ONLY route: ALLOWED, on the understanding that someone can reach its screen"
  else
    echo "### item 1 will be REFUSED by the guard on a Wi-Fi-only box (no second route)."
    echo "### plug in a cable, or re-run with GUI_TESTING_ALLOW_WLAN_ONLY=1 and someone at the box."
  fi
  #: Same discipline for the second opt-in: this script forwards only what the caller asked for.  "Attempt to prove
  #: the network password" is an action on the network, not a reading of it, and a run that takes actions nobody
  #: asked for is how a box ends up off the network for a reason no one can name.
  if [[ "${GUI_TESTING_PROVE_NETWORK_KEY:-0}" == "1" ]]; then
    EXTRA_ENV="${EXTRA_ENV} export GUI_TESTING_PROVE_NETWORK_KEY=1;"
    echo "### the guard attempts a connect with the hub's password first, and refuses if that fails"
  else
    echo "### the hub's password is NOT attempted first: GUI_TESTING_PROVE_NETWORK_KEY=1 asks for that"
  fi
fi
echo "### $HOST: starting ${ARGS} detached"
# Two pytest processes on one desktop is not two runs, it is one wrecked run: measured 2026-12-28 with
# bundles `9eb06e`/`9dfefd` - a resume-chain re-run (final3's armed unit, re-armed because its cleanup
# could not remove it: "resume unit removed: False") started at 01:58:55, deploy's marker-based busy
# check did not see it, and final4 launched at 02:10:27 into the same desktop.  The logs interleaved,
# each suite closed the other's settings window ("largest changed region is 18x6: that is not a
# window", 26 skips), and when the older run ended its normal cleanup reboot killed the younger one
# mid-collection.  deploy.sh asks the marker; the marker is a file and files go stale.  The launch
# gate asks the box for its live process count - printed value judged remotely, as everywhere - and
# refuses rather than joining the wreck.  --allow-busy overrides for the one deliberate case.
if [[ "${ALLOW_BUSY}" != "1" ]]; then
  refuse_if_busy "at launch: a suite appeared after arm (a resume-chain re-run is exactly this shape)"
fi
# A box mid-boot is transient, not a launch failure.  Measured on 26.04 (`gui-2604-calib`, 2026-12-27): the arm
# phase rebooted the box, and the launch ssh landed on a half-started sshd - `kex_exchange_identification: read:
# Connection reset by peer`, rc=255 - so nothing launched and the run ended in an honest-but-useless UNKNOWN.
# Wait until ssh answers, and retry while no attempt has actually reached the box.  The count verb judges its
# printed value with the empty case defaulted remotely - never `pgrep -c || echo 0` inside the substitution
# (double-print, measured twice today), never exit-code logic on `pgrep -c` (it prints 0 AND exits 1).
launched=0
for try in 1 2 3 4 5 6 7 8; do
  if timeout 60 "${QUIET[@]}" "$HOST" true 2>/dev/null; then
    # ssh answering is not the same as a desktop existing.  Measured 2026-12-28 (`cosmic-2404-final2`): a late
    # cleanup reboot from the previous run's resume chain raced this arm, its cleanup restored autologin while
    # this arm assumed it stayed armed, the box booted to a plain greeter - ssh answered, the launch fired,
    # and the preflight refused (no session env, no wayland socket).  The watcher said UNKNOWN honestly and the
    # log tail named the cause; the launch loop should have waited.  Gate on the preflight's own criterion:
    # a wayland-N socket in /run/user/1000 means the desktop session is up.  Value captured and defaulted
    # remotely (grep -c prints 0 AND exits 1 - never judge it by exit code); the whole probe is one ssh call.
    ready=$(timeout 60 "${QUIET[@]}" "$HOST" "n=\$(ls /run/user/1000 2>/dev/null | grep -c wayland-); [ -n \"\$n\" ] || n=0; echo \"\$n\"" 2>/dev/null)
    if [[ ! "${ready}" =~ ^[1-9] ]]; then
      echo "launch attempt $try: ssh answers but no desktop session yet (no wayland socket under /run/user/1000) - waiting for autologin to bring the session up"
      sleep 30
      continue
    fi
    #: `mkdir -p ~/logs` is not decoration.  Measured on 10.17.91.235 on 2026-12-30, on a box that had just been
    #: reprovisioned onto a fresh overlay: the overlay has no `~/logs`, so the arm's redirect and the run's redirect
    #: both died with "No such file or directory" - `arm rc=1`, and the suite never started while the driver reported
    #: `started` and reached the watcher.  A directory that a box may legitimately not have yet has to be made here.
    timeout 200 "${QUIET[@]}" "$HOST" "mkdir -p ~/logs && cd ~/gui-testing && nohup setsid bash -c '$EXTRA_ENV ./pytest.sh $ARGS > ~/logs/$LOG 2>&1' \
      > /dev/null 2>&1 < /dev/null & echo started; sleep 3; c=\$(pgrep -fc '[b]in/pytest' 2>/dev/null); [ -n \"\$c\" ] || c=0; echo \"\$c\""
    lrc=$?
    if [[ $lrc -eq 0 ]]; then launched=1; break; fi
    # A nonzero ssh rc does NOT mean the launch failed.  Measured 2026-12-28 (`9eb06e`/`9dfefd`): the first
    # attempt's remote `nohup setsid ./pytest.sh` landed at 01:58:55, but the link died before ssh reported,
    # rc came back nonzero, and the loop launched AGAIN at 02:10:27.  Two suites shared one desktop: they
    # closed each other's windows ("largest changed region is 18x6"), 26 items skipped, and when the older
    # one finished, its normal cleanup reboot killed the younger mid-collection - no report, no verdict.
    # So after any doubtful attempt, ask the box whether a suite is now running: that is the fact the retry
    # needs, and the rc is only a rumor about the link.
    n="$(live_pytest_count)"
    if [[ "${n}" =~ ^[1-9] ]]; then
      echo "launch attempt $try: ssh rc=$lrc but the box already runs $n pytest process(es) - this launch LANDED; not launching again (one driver per desktop)"
      launched=1
      break
    fi
    # And the subtler shape, measured on final7 the same night: the first attempt landed AND FINISHED while
    # the loop was between tries - a completed run counts zero, looked like an attempt that never landed,
    # and a second attempt launched a fresh pytest.sh whose conftest resumed the finished bundle. The
    # pointer is the run's identity: if it moved from the pre-launch baseline, a suite of this launch got
    # there, whether it is still running or already filed its report.
    ptr="$(timeout 60 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
    if [[ -n "$ptr" && "$ptr" != "$BEFORE" ]]; then
      echo "launch attempt $try: ssh rc=$lrc but the pointer already names $ptr (baseline: ${BEFORE:-none}) - this launch LANDED and may already be finished; not launching again"
      launched=1
      break
    fi
    echo "launch attempt $try: ssh rc=$lrc (255 = the box was not reachable mid-boot); no suite on the box, so nothing landed - waiting to retry"
  else
    echo "launch attempt $try: ssh not answering yet; waiting for the box to finish booting"
  fi
  sleep 30
done
echo "launch finished: reached_box=$launched (0 means every attempt failed to reach the box - the watcher will call the no-bundle state UNKNOWN, which is the honest label)"

# A selection that matches nothing is a different failure from a suite that ran and failed, and it looks like one
# in the log: setup happened, cleanup happened, the box rebooted.  Measured on 24.04, log `cosmic-2404-focus5`.
sleep 90
if timeout 120 "${QUIET[@]}" "$HOST" "grep -q 'collected 0 items' ~/logs/$LOG" 2>/dev/null; then
  echo "VERDICT: NO TESTS COLLECTED - the selection matched nothing, so no bundle exists. Selection was: $ARGS"
  exit 1
fi

# Everything after this point is the watcher: it requires the pointer to have **moved** from $BEFORE and requires that
# bundle's report to exist, and says VERDICT: UNKNOWN otherwise.  The rules and their reasoning live in watch_run.sh.
bash scripts/watch_run.sh "$HOST" "$LOG" "$BEFORE"
watch_rc=$?

# A run that reached its teardown left the box **unarmed**, and that state reads as a broken box: the cleanup restores
# autologin and removes the sudoers grant, so ssh answers, there is no desktop, and a GUI run started now fails at the
# session wait - a failure of the box's state, not of anything the product did.  Measured 2026-12-30 on both lab boxes
# after the item-1 runs (`item1-settled-1406`, `item1-235-1412`): the log ended at its verdict and said nothing about
# what state the box was in, so re-arming was something the next person had to remember.  The next `lab-run.sh` arms by
# itself; this is the manual step, spelled out.  No passphrase is printed - the command names the variable.
echo "recovery: if this run reached its cleanup, the box is back at the greeter - autologin restored, sudoers grant"
echo "removed.  That is the run ending, not a fault, and a GUI run has to arm out of it.  By hand:"
echo "  printf '%s\n' \"\$PASSPHRASE\" | ssh $HOST 'cd ~/gui-testing && bash scripts/arm_gui_session.sh'"
echo "and the arm step of the next 'scripts/lab-run.sh' does the same thing on its own."
exit "$watch_rc"
