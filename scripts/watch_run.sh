#!/usr/bin/env bash
# Watch one box until the run it is already running writes a report, then print that run's verdict and nothing else's.
#
# usage: watch_run.sh <host> [<log-name>] [<bundle-before>]
#
# Split out of `lab-run.sh` because a suite can be in flight without a collector attached to it: on 2026-12-27 the
# 24.04 whole-collection run outlasted `lab-run.sh`'s 3600 s foreground ssh (`rc=124`, which is **the collector's cap,
# not the run's outcome**), while pytest on the box carried on regardless.  A watcher that can join a run already
# running is what that situation needs, and it is also the rule this harness already follows - no long foreground ssh,
# poll instead.
#
# Exit 0 = a finished bundle's verdict was printed.  Non-zero = no verdict, with the reason stated rather than a
# number borrowed from whichever bundle happens to be newest.
set -u
HOST="${1:?usage: watch_run.sh <host> [<log-name>] [<bundle-before>]}"; shift
LOG="${1:-}"; [[ -n "$LOG" ]] && shift || true
LOG="${LOG%.log}.log"
BEFORE="${1:-}"
QUIET=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3)
SSH=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=10 -o ServerAliveInterval=30)
ITERS="${WAIT_ITERS:-120}"          # 120 x 30 s = an hour of patience: measured, the 24.04 collection needs >1 h
SLEEP="${WAIT_SLEEP:-30}"

if [[ -z "$BEFORE" ]]; then
  BEFORE="$(timeout 120 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
fi
echo "### watching $HOST; pointer before this run: ${BEFORE:-none}"

NEW=""
for i in $(seq 1 "$ITERS"); do
  CAND="$(timeout 60 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
  if [[ -n "$CAND" && "$CAND" != "$BEFORE" ]]; then
    if timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$CAND/test_report.txt' ]" 2>/dev/null; then
      NEW="$CAND"; echo "  pointer names a finished bundle: $NEW"; break
    fi
    # Still in flight is a **state**, not a failure, and saying which state it is in is the difference between
    # waiting and declaring nothing: the process check is what tells a long run from a run that died silently.
    ALIVE="$(timeout 60 "${QUIET[@]}" "$HOST" "pgrep -fc 'bin/pytest' 2>/dev/null || echo 0" 2>/dev/null)"
    # A reboot run has **no pytest process between boots** - that is the design, not a death.  The bundle's
    # `reboot-marker` and the harness's `run-active` marker are what say "this run intends to come back", so the
    # watcher waits instead of declaring a 13-boot suite finished-but-unnamed.
    WAITING="$(timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$CAND/reboot-marker' ] || [ -e ~/.local/share/gui-testing/run-active ] && echo yes || echo no" 2>/dev/null)"
    echo "  [$i] in flight: $CAND (pytest processes: ${ALIVE:-0}, awaiting a reboot: ${WAITING:-no})"
    if [[ "${ALIVE:-0}" -eq 0 && "${WAITING:-no}" != "yes" ]]; then
      echo "  the run's process is gone, nothing awaits a boot, and no report exists - it did not finish"
      break
    fi
  else
    echo "  [$i] pointer has not moved yet (${CAND:-none})"
  fi
  sleep "$SLEEP"
done

if [[ -z "$NEW" ]]; then
  echo "VERDICT: UNKNOWN - no finished bundle of this run on the pointer.  Not the previous run's verdict."
  if [[ -n "$LOG" ]]; then
    echo "--- log tail"
    timeout 200 "${QUIET[@]}" "$HOST" "tail -8 ~/logs/$LOG" 2>&1
    echo "--- did the selection match anything?"
    timeout 200 "${QUIET[@]}" "$HOST" "grep -c 'collected 0 items' ~/logs/$LOG 2>/dev/null || echo 0" 2>&1
  fi
  exit 1
fi

echo "=== verdict"
timeout 500 "${SSH[@]}" "$HOST" "b='$NEW'; sed -n '6,14p' \$b/test_report.txt; \
  echo '=== per item'; grep -E '\[(PASSED|FAILED|SKIPPED|ERROR)\] tests/' \$b/test_report.txt; \
  echo '=== reasons'; awk '/^Skipped:/,/^Evidence/' \$b/test_report.txt | head -12 | cut -c1-330; \
  awk '/^Failures:/,/^Skipped:/' \$b/test_report.txt | head -10 | cut -c1-330"
echo "=== why (attribution, and what has no verdict behind it)"
timeout 300 "${SSH[@]}" "$HOST" "python3 ~/gui-testing/scripts/why_unknown.py '$NEW' 2>&1 | head -24" || true
if [[ -n "$LOG" ]]; then
  echo "=== harness lines"
  timeout 200 "${QUIET[@]}" "$HOST" "grep -hE '\[time\]|\[band\]|\[cosmic\] slider|MoveToOutput|placement' ~/logs/$LOG | head -10" 2>&1
fi
exit 0
