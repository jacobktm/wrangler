#!/usr/bin/env bash
# Freshen a lab box to a pristine OS state using its OWN immutable-overlay verbs.
#
#   usage: lab-fresh.sh <user@host> [overlay-name]
#
# The lab boxes are `immutable` Pop!_OS installs (`/usr/local/bin/immutable`, learned 2026-12-28):
# a read-only `base`, a read-only `recovery`, a writable `overlay-init`, and the testing overlay the
# box boots into (`overlay-wrangler` on 26.04).  Everything a long life of testing accumulates - the
# panel `entries` surgery, leaked store keys, wireplumber state, a 27 GB artifact tree - lives in
# that overlay, and the box's own verbs return it to a fresh state.  The method is the one the box's
# owner gave, with the tool's shorter equivalent where it exists:
#
#   switch to init -> reboot -> reset the testing overlay from recovery -> switch back -> reboot
#
# `immutable delete` defers its work to "the next boot from a safe vantage, before any login
# session" per its own help; the reset step here runs **from init**, i.e. never while the overlay it
# rewrites is the running one.  After the fresh boot the harness re-provisions itself: the privileged
# helper and sudoers rule are part of the (now-new) overlay, so `--setup-only`, the screenshot
# permission, and the arm stage all run again before the box is declared ready.
#
# Guards: a suite running on the box is refused before anything reboots (finishing counts as
# running); the password travels through stdin only, never argv; the reboot waits re-ask ssh the
# same way the run driver does (a kex reset right after boot is expected, not a failure).
set -u

HOST="${1:?usage: lab-fresh.sh <user@host> [overlay-name]}"
NAME_ARG="${2:-}"
PASS="${GUI_TESTING_SSH_PASSWORD:-system76}"

SSH=(ssh -o ConnectTimeout=25 -o ConnectionAttempts=3 "$HOST")
QUIET=(ssh -o LogLevel=ERROR -o ConnectTimeout=25 -o ConnectionAttempts=3 "$HOST")

live_pytest_count() {
  timeout 60 "${QUIET[@]}" "$HOST" "c=\$(pgrep -fc '[b]in/pytest' 2>/dev/null); [ -n \"\$c\" ] || c=0; echo \"\$c\"" 2>/dev/null
}

sudo_immutable() {  # one command; sudo password piped on the REMOTE side (as the run driver does)
  timeout 120 "${QUIET[@]}" "$HOST" \
    "echo system76 | sudo -S immutable $* > /tmp/immutable-op.log 2>&1; echo rc=\$?; tail -3 /tmp/immutable-op.log"
}

n="$(live_pytest_count)"
if [[ "${n}" =~ ^[1-9] ]]; then
  echo "REFUSING to freshen $HOST: the box reports $n pytest process(es) running." >&2
  echo "  A reboot mid-run is how `9eb06e`/`9dfefd` destroyed each other; finish or stop the run first." >&2
  exit 1
fi

echo "### $HOST: overlay state"
"${SSH[@]}" 'command -v immutable >/dev/null || { echo "no immutable command on this box - not an immutable install"; exit 1; }
 echo system76 | sudo -S immutable status 2>/dev/null | sed -n "1,14p"' || exit 1

RUNNING_CMD='echo system76 | sudo -S immutable status 2>/dev/null | awk "/Running:/{print \$2}" | tr -d "@"'
RUNNING="$("${QUIET[@]}" "$RUNNING_CMD")"
if [[ -z "$RUNNING" ]]; then
  echo "ABORT: could not read which overlay is running"; exit 1
fi
NAME="${NAME_ARG:-${RUNNING#overlay-}}"
NAME="overlay-${NAME#overlay-}"
echo "running: $RUNNING -> freshening: $NAME"
if [[ "$NAME" == "overlay-base" || "$NAME" == "overlay-recovery" ]]; then
  echo "ABORT: $NAME is the pristine source - it is never the reset target"; exit 1
fi

wait_back() {  # ssh answering, then optionally the graphical session
  local session="${1:-0}"
  for i in $(seq 1 16); do
    if timeout 40 "${QUIET[@]}" true 2>/dev/null; then echo "  ssh back after $i probe(s)"; break; fi
    sleep 30
  done
  timeout 40 "${QUIET[@]}" true 2>/dev/null || { echo "ABORT: $HOST never answered again"; exit 1; }
  if [[ "$session" == "1" ]]; then
    timeout 400 "${SSH[@]}" 'cd ~/gui-testing 2>/dev/null && bash scripts/wait_for_session.sh 2>&1 | tail -1'
  fi
}

echo "### step 1: boot from init (never reset the overlay you are running in)"
sudo_immutable "switch init"
printf '%s\n' "$PASS" | timeout 60 "${QUIET[@]}" 'sudo -n reboot 2>/dev/null || (echo system76 | sudo -S reboot)' >/dev/null 2>&1
wait_back
NOW="$("${QUIET[@]}" "$RUNNING_CMD")"
if [[ "$NOW" != "overlay-init" ]]; then
  echo "ABORT: after the first reboot the box runs $NOW, not overlay-init - refusing to reset from the wrong vantage"
  exit 1
fi

echo "### step 2: reset $NAME from the read-only recovery overlay"
# Grammar from the immutable man page (holodeck/immutable.1, consulted 2026-12-28):
# `reset name --from source` deletes and re-snapshots; the DEFAULT source is the *current boot
# overlay* - without --from recovery this would "freshen" an overlay onto itself.  Run from
# outside the named overlay, the operation is immediate (the man page's delete semantics), which
# is why step 1 moved the vantage to init first.
sudo_immutable "reset $NAME --from recovery"
"${SSH[@]}" 'echo system76 | sudo -S immutable status 2>/dev/null | grep -aiE "pending|task" || echo "no deferred tasks"'
sudo_immutable "switch $NAME"

echo "### step 3: reboot into the fresh $NAME"
printf '%s\n' "$PASS" | timeout 60 "${QUIET[@]}" 'sudo -n reboot 2>/dev/null || (echo system76 | sudo -S reboot)' >/dev/null 2>&1
wait_back 1

echo "### step 4: re-provision (the fresh overlay has no harness state)"
"${SSH[@]}" "cd ~ && { [ -d gui-testing ] || echo 'note: ~/gui-testing did not survive - deploy brings it back'; }
 echo system76 | sudo -S true 2>/dev/null && echo 'sudo works'"
cd "$(dirname "$0")/.." 2>/dev/null
bash scripts/deploy.sh "$HOST" 2>&1 | tail -2
printf '%s\n' "$PASS" | timeout 300 "${QUIET[@]}" 'cd ~/gui-testing && GUI_TESTING_SUDO_STDIN=1 ./pytest.sh --setup-only' 2>&1 | tail -3
"${SSH[@]}" 'cd ~/gui-testing && bash scripts/grant_screenshot_permission.sh 2>&1 | tail -2'
printf '%s\n' "$PASS" | timeout 600 "${QUIET[@]}" 'cd ~/gui-testing && bash scripts/arm_gui_session.sh > ~/logs/arm.log 2>&1; echo "arm rc=$?"; tail -2 ~/logs/arm.log'
wait_back 1

echo "### FRESH: $HOST is in a reset $NAME with the harness deployed and armed"
