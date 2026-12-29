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
# Identity rule: a run's bundle is the one **this run** writes to `~/.local/share/gui-testing/last-run`.  Never sort
# the artifacts directory and take the newest - that is how a previous run's verdict gets reported as this one's.
# The third argument is the pointer value from **before** the launch, which makes that comparison exact; without it
# the watcher reads the pointer at its own start and says so, because then "unchanged" can also mean "I joined a run
# whose bundle already existed".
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
# Same rule as lab-run.sh: when the caller states a source address, the watcher's probes cross that same wire,
# so "the box was quiet for six minutes" means the same thing in the log as it does in the job record.
if [[ -n "${GUI_TESTING_SSH_BIND:-}" ]]; then
    QUIET+=(-b "$GUI_TESTING_SSH_BIND")
    SSH+=(-b "$GUI_TESTING_SSH_BIND")
fi
ITERS="${WAIT_ITERS:-240}"          # 240 x 30 s = two hours.  Measured 2026-12-28 (`b50259`): a healthy
                                    # 24.04 cosmic collection was still running when a 120-poll watcher
                                    # gave up; the suite itself never stopped - a too-short budget turns
                                    # a live run into a needless UNKNOWN.
SLEEP="${WAIT_SLEEP:-30}"

# `pgrep -f` matches command **lines**, so an unbracketed pattern matches the check itself: the remote shell running
# `pgrep -fc 'bin/pytest'` has that text in its own command line.  Measured on both boxes on 2026-12-27 - an idle
# box answered `2`.  `[b]in/pytest` matches the same real processes and cannot match itself.
# The user unit the harness installs to continue a run after a boot.  Its state is the strongest sign of life in the
# gap between boots: measured 2026-12-27 on both boxes, `activating` was the only sign either run was still alive.
RESUME_STATE="XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus \
  systemctl --user is-active gui-testing-resume.service 2>/dev/null; true"

if [[ -n "$BEFORE" ]]; then
  BASE_EXPLICIT=1        # captured before the launch: a pointer equal to it is certainly a previous run's
else
  BEFORE="$(timeout 120 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
  BASE_EXPLICIT=0
fi
echo "### watching $HOST; pointer before this watcher: ${BEFORE:-none}$(
  [[ "$BASE_EXPLICIT" == "1" ]] && echo ' (captured before the launch)' || echo ' (read at watcher start)')"

# What a box does when a run is mid-boot: no pytest process, markers left behind, resume unit coming up.  Printed as
# three separate answers because each one rules out a different failure, and "0 processes" alone matches a dead run,
# a boot in progress, and a run that never started.
#
# "No answer" is a fourth state, and it is not evidence about the process.  Measured on 2026-12-27: the 24.04 run's
# first poll landed inside a reboot, every probe failed, the three values came back empty, and the watcher printed
# "the run's process is gone, nothing awaits a boot" for a run whose resume unit was in fact `activating`.  So a
# probe's answer is either a real value or the word `unreachable`, and only real values can satisfy a break.
in_flight() {  # $1 = bundle
  local procs markers resume rc
  # `pgrep -c` prints 0 AND exits 1 when nothing matched: judged by exit code, an answering box with no pytest
  # process reads as `unreachable`, and `stopped_for_good` - which requires a numeric count - can then never be
  # true on a live box (measured 2026-12-27: 46 polls of `(unreachable no inactive)` on a box that ssh-answered
  # every one of them, and the 1e9bf4 run burned the whole watch budget instead of breaking early).  Judge the
  # printed value; let pgrep's exit code mean nothing.  And never fold `|| echo 0` into the substitution: it
  # double-prints, the other pgrep arithmetic trap of the same day.
  procs="$(timeout 60 "${QUIET[@]}" "$HOST" "c=\$(pgrep -fc '[b]in/pytest' 2>/dev/null); [ -n \"\$c\" ] || c=0; echo \"\$c\"" 2>/dev/null)"; rc=$?
  [[ -z "$procs" || "$procs" != *[0-9]* ]] && procs="unreachable"
  markers="$(timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$1/reboot-marker' ] || [ -e ~/.local/share/gui-testing/run-active ] && echo yes || echo no" 2>/dev/null)"; rc=$?
  [[ $rc -ne 0 || -z "$markers" ]] && markers="unreachable"
  resume="$(timeout 60 "${QUIET[@]}" "$HOST" "$RESUME_STATE" 2>/dev/null)"; rc=$?
  [[ $rc -ne 0 || -z "$resume" ]] && resume="unreachable"
  echo "$procs $markers $resume"
}

# Only a box that answered every probe may be called finished-but-unnamed.
stopped_for_good() {  # $1 = "procs markers resume"
  local procs markers resume
  read -r procs markers resume <<<"$1"
  [[ "$procs" =~ ^[0-9]+$ && "$procs" -eq 0 && "$markers" == "no" \
     && "$resume" != "active" && "$resume" != "activating" && "$resume" != "unreachable" ]]
}

NEW=""
PREDECESSOR=""
for i in $(seq 1 "$ITERS"); do
  CAND="$(timeout 60 "${QUIET[@]}" "$HOST" 'cat ~/.local/share/gui-testing/last-run 2>/dev/null' 2>/dev/null)"
  if [[ -z "$CAND" ]]; then
    # Nothing came back, which is what a box in the middle of a reboot looks like from here.  It is not a statement
    # about the run, so it cannot end the watch; the reboot suite takes every box down several times.
    echo "  [$i] the box is not answering (booting, or down) - not a verdict about the run"
    sleep "$SLEEP"
    continue
  fi
  if [[ "$CAND" != "$BEFORE" ]]; then
    if timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$CAND/test_report.txt' ]" 2>/dev/null; then
      NEW="$CAND"; echo "  pointer moved and names a finished bundle: $NEW"; break
    fi
    STATE="$(in_flight "$CAND")"
    echo "  [$i] in flight: $CAND ($STATE)"
    if stopped_for_good "$STATE"; then
      echo "  the box answered every probe: no pytest process, nothing awaiting a boot, and no report - it did not finish"
      break
    fi
  elif [[ "$BASE_EXPLICIT" == "0" ]]; then
    # The pointer has not moved since this watcher attached.  That is expected when joining a run whose bundle was
    # written first, so "unchanged" is not evidence either way; what settles it is whether the box is still working.
    STATE="$(in_flight "$CAND")"
    if stopped_for_good "$STATE" && timeout 60 "${QUIET[@]}" "$HOST" "[ -f '$CAND/test_report.txt' ]" 2>/dev/null; then
      PREDECESSOR="$CAND"
      echo "  the box is idle and the pointer still names $CAND, which existed before this watcher started"
      break
    fi
    echo "  [$i] pointer unchanged ($CAND) and the box is not idle ($STATE)"
  else
    # Baseline captured before the launch, and the pointer has not moved: this run has not created a bundle yet.
    STATE="$(in_flight "$CAND")"
    echo "  [$i] pointer still names the previous run ($CAND); this run has written no bundle yet ($STATE)"
    if stopped_for_good "$STATE"; then
      echo "  the box answered every probe and looks idle, so this run produced nothing to follow"
      break
    fi
  fi
  sleep "$SLEEP"
done

if [[ -z "$NEW" ]]; then
  if [[ -n "$PREDECESSOR" ]]; then
    # Reporting it is right only if this run never wrote a bundle of its own, and the reader has to know that is the
    # case being claimed; the label is the difference between a verdict and a coincidence.
    echo "VERDICT: THIS RUN WROTE NO BUNDLE.  The pointer still names the run before it: $PREDECESSOR"
    echo "--- that bundle's verdict, labelled as its own"
    timeout 300 "${SSH[@]}" "$HOST" "sed -n '6,14p' '$PREDECESSOR/test_report.txt'" 2>&1
  else
    echo "VERDICT: UNKNOWN - no finished bundle of this run on the pointer.  Not the previous run's verdict."
  fi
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
  timeout 200 "${QUIET[@]}" "$HOST" "grep -hE '\[time\]|\[band\]|\[cosmic\] slider|MoveToOutput|placement|resume' ~/logs/$LOG | head -12" 2>&1
fi
exit 0
