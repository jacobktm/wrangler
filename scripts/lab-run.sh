#!/usr/bin/env bash
# One box, one driver: deploy, prove the offline self-tests, arm, run the items that were not green, and read the
# verdict from the pointer the run wrote for itself (never from `ls -1dt`).
#
# usage: lab-run.sh <host> <log-name> "<pytest.sh args, one string>"
set -u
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

echo "### $HOST: running ${ARGS[*]}"
timeout 3600 "${SSH[@]}" "$HOST" 'bash -s' <<EOS
cd ~/gui-testing || exit 1
./pytest.sh $ARGS > ~/logs/$LOG 2>&1
echo "pytest.sh rc=\$?"
EOS
echo "run ssh rc=$? (255 = the run's own cleanup reboot cut it, which is normal)"

# A selection that matches nothing is a different failure from a suite that ran and failed, and it looks like one
# in the log: setup happened, cleanup happened, the box rebooted.  Measured on 24.04, log `cosmic-2404-focus5`.
if timeout 120 "${QUIET[@]}" "$HOST" "grep -q 'collected 0 items' ~/logs/$LOG" 2>/dev/null; then
  echo "VERDICT: NO TESTS COLLECTED - the selection matched nothing, so no bundle exists. Selection was: $ARGS"
  exit 1
fi

echo "### waiting for the pointer to name a bundle other than $BEFORE"
# The rule this whole block exists for: the bundle must be **this run's**, and "no bundle" must be reported as
# unknown rather than quietly resolved to whatever is newest.  On 2026-12-26 a collector built on
# `ls -1dt artifacts/*/ | head -1` printed a previous run's `passed: 4, not_run: 29` as the verdict of a run that
# had been refused and had created nothing.  So: read the pointer the run wrote, require it to have changed,
# require its report to exist, and otherwise say UNKNOWN.
NEW=""
for i in $(seq 1 24); do
  CAND="$(timeout 60 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
  if [[ -n "$CAND" && "$CAND" != "$BEFORE" ]]; then
    if timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$CAND/test_report.txt' ]" 2>/dev/null; then
      NEW="$CAND"; echo "  pointer names a finished bundle: $NEW"; break
    fi
    echo "  pointer names a run still in flight: $CAND"
  fi
  sleep 30
done

if [[ -z "$NEW" ]]; then
  echo "VERDICT: UNKNOWN - no new bundle on the pointer.  Not the old bundle's verdict.  Log tail:"
  timeout 200 "${QUIET[@]}" "$HOST" "tail -8 ~/logs/$LOG" 2>&1
  exit 1
fi

timeout 500 "${SSH[@]}" "$HOST" "b='$NEW'; echo \"bundle \$b\"; sed -n '6,14p' \$b/test_report.txt; \
  echo '=== per item'; grep -E '\[(PASSED|FAILED|SKIPPED)\] tests/' \$b/test_report.txt; \
  echo '=== reasons'; awk '/^Skipped:/,/^Evidence/' \$b/test_report.txt | head -10 | cut -c1-330; \
  awk '/^Failures:/,/^Skipped:/' \$b/test_report.txt | head -8 | cut -c1-330; \
  echo '=== harness lines'; grep -hE '\[time\]|\[band\]|MoveToOutput' ~/logs/$LOG | head -6"
