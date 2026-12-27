#!/usr/bin/env bash
# One box, one driver: deploy, prove the offline self-tests, arm, start the run, and read **that run's** verdict from
# the pointer it wrote for itself (never from `ls -1dt`).
#
# usage: lab-run.sh <host> <log-name> "<pytest.sh args, one string>"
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

HOST="$1"; shift
LOG="$1"; shift
LOG="${LOG%.log}.log"            # always an explicit extension: guessing it is how a log gets "missing"
ARGS="$1"; shift
if [[ $# -gt 0 ]]; then echo "extra arguments: put all pytest.sh args in one quoted string" >&2; exit 2; fi
SSH=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=10 -o ServerAliveInterval=30)
QUIET=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3)

echo "### $HOST: deploy"
bash scripts/deploy.sh "$HOST" 2>&1 | tail -2

echo "### $HOST: offline self-tests (no desktop needed), rc from pytest, failures named"
timeout 900 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && .venv/bin/python -m pytest tests/ -q -rf \
  --ignore=tests/system76-power --ignore=tests/cosmic-settings > /tmp/selftests.log 2>&1; echo "pytest rc=$?"; tail -12 /tmp/selftests.log'

echo "### $HOST: arm (passphrase on stdin; its reboot cuts the ssh, rc=255 is expected)"
printf '%s\n' system76 | timeout 600 "${QUIET[@]}" "$HOST" \
  'cd ~/gui-testing && bash scripts/arm_gui_session.sh > ~/logs/arm.log 2>&1; echo "arm rc=$?"; tail -3 ~/logs/arm.log'
echo "ssh rc=$?"

for i in $(seq 1 16); do
  if timeout 40 "${QUIET[@]}" "$HOST" 'true' 2>/dev/null; then echo "  back after $i probe(s)"; break; fi
  sleep 30
done
timeout 400 "${SSH[@]}" "$HOST" 'cd ~/gui-testing && bash scripts/wait_for_session.sh 2>&1 | tail -1'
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
echo "### $HOST: starting ${ARGS} detached"
# Bracketed for the same reason as `watch_run.sh`: `pgrep -f` would otherwise count the checking shell itself, and
# this particular count is the one that decides whether the run started at all.  Measured on 2026-12-27: the 26.04
# attempt printed `started` and `2`, and nothing had launched.
timeout 200 "${QUIET[@]}" "$HOST" "cd ~/gui-testing && nohup setsid bash -c '$EXTRA_ENV ./pytest.sh $ARGS > ~/logs/$LOG 2>&1' \
  > /dev/null 2>&1 < /dev/null & echo started; sleep 3; pgrep -fc '[b]in/pytest' || echo 0"
echo "launch ssh rc=$? (255 would mean the box rebooted under us; 0 with a process count above is the normal ending)"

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
