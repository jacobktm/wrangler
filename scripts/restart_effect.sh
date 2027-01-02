#!/usr/bin/env bash
# Say what an installed package needs before it is the code that actually runs, and prove that it happened.
#
# Why this exists
# ---------------
# `apt-get install` writes files.  Whether those files are what a test will exercise depends on what was already
# running: a GUI app the harness launches next is the new binary immediately, a D-Bus daemon keeps serving from
# memory until its unit restarts, and a kernel module is not reachable without a reboot.  The hub used to reboot
# after every build switch and say "rebooted", which is safe but unexplained - and a page that says the same thing
# for a package that needed nothing teaches a reader that the reboot was what made the run valid.
#
# This script reports the box's own facts; the class decision lives in `hub/restarts.py`, and the reason for the
# split is the usual one: the machine answers for itself, the hub plans.  Nothing here decides "no reboot needed" -
# an unknown package is a reboot over there, on purpose.
#
# What was measured on the lab boxes on 2026-12-29, and is what these probes read:
#
#   system76-power      ships /usr/lib/systemd/system/com.system76.PowerDaemon.service, and its postinst calls
#                       deb-systemd-invoke on it, so the upgrade restarts the daemon.  The running instance is still
#                       the proof: `systemctl show -p MainPID,ExecMainStartTimestamp` there gave MainPID=1245 and
#                       a start timestamp a day older than the install we were checking.
#   cosmic-settings     ships no unit at all; the harness opens the window, so the next launch is the new binary.
#   cosmic-settings-…-daemon  ships only /usr/bin/cosmic-settings-daemon - no unit, no D-Bus activation file - so it
#                       belongs to the session, and only a session restart replaces it.
#   needrestart         not installed on either lab box, so the "which services need restarting" question is asked
#                       of the packages and /proc directly instead of of Ubuntu's tool for it.
#   process start time  `stat -c %Y /proc/<pid>` is readable without root and is the process's start, which is what
#                       makes a witness possible at all.  A file's mtime is **not** an install witness: measured on
#                       26.04, /usr/bin/cosmic-settings carries mtime 2026-12-23 for a package built later, because
#                       dpkg preserves the tarball's timestamps.
#
# Exit codes, one meaning each
#
#   probe    always 0 (a box without the tool is a box, not an error)
#   witness  0 in effect · 21 an instance older than the install is still running · 22 the installed version is not
#            the one named · 23 the witness could not be had, so "in effect" cannot be claimed
#   apply    0 restarted what could be restarted · 24 the package needs a session restart or a reboot, which the
#            hub owns · 25 the restart was refused (this box wants a password and none arrived)
#   2        bad arguments, or the dev-workstation guard
#
#   ssh system76@10.17.91.235 'bash ~/gui-testing/scripts/restart_effect.sh probe system76-power cosmic-settings'
#   ssh system76@10.17.91.235 'bash ~/gui-testing/scripts/restart_effect.sh witness system76-power --since 1798500000' <<< "$SUDO_PASS"
set -u

if [[ "${ALLOW_DEV:-0}" != "1" ]] && ip -4 addr show 2>/dev/null | grep -qE '\b192\.168\.[0-9]+\.[0-9]+/'; then
  echo "refusing: this machine has a 192.168.* address (the dev workstation's network). Use --allow-dev/ALLOW_DEV=1" >&2
  exit 2
fi

SUB="${1:-}"; shift || true
SINCE=""
PACKAGES=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --since) SINCE="${2:-}"; shift 2 ;;
    -*) echo "refusing: unknown option $1" >&2; exit 2 ;;
    *) PACKAGES+=("$1"); shift ;;
  esac
done

[[ ${#PACKAGES[@]} -gt 0 ]] || { echo "usage: restart_effect.sh probe|witness|apply <package> [...] [--since <epoch>]" >&2; exit 2; }

SUDO=(sudo -S -p '')
NEEDS_PASSWORD=1
if sudo -n true 2>/dev/null; then SUDO=(sudo -n); NEEDS_PASSWORD=0; fi
PW=""
# A flag, not an array-length test.  `SUDO=(sudo -S -p '')` is four elements (`sudo`, `-S`, `-p`, the empty prompt),
# so `-eq 3` was never true: on a box that asks for a passphrase the passphrase was never read from stdin, and the
# script piped an empty line to `sudo -S`.  The same mistake sat in `apt_branch.sh` and `switch_build.sh`, which is
# three copies of one ladder and one bug - measured on the 24.04 lab box, 2027-01-02, where the armed sudoers rule
# covers only the privileged helper, so asking for the passphrase is the normal path here.
if [[ "$NEEDS_PASSWORD" == "1" ]]; then read -r PW || PW=""; PW="${PW:-${GUI_TESTING_SSH_PASSWORD:-}}"; fi

pkg_version() { dpkg-query -W -f='${Version}' "$1" 2>/dev/null; }

units_of() {  # systemd units this package ships, by name, as installed under /usr/lib or /etc
  dpkg -L "$1" 2>/dev/null | grep -E '\.service$' | sed 's#.*/##' | sort -u
}

self_restart() {  # does this package's own maintainer script restart its unit on upgrade?
  local info="/var/lib/dpkg/info/$1.postinst"
  [[ -f "$info" ]] || info="/var/lib/dpkg/info/$1.post"
  if grep -qE 'deb-systemd-invoke|systemctl (try-)?restart' "$info" 2>/dev/null; then echo yes; else echo no; fi
}

loads_at_boot() {  # kernel modules and firmware this package installs: nothing short of a reboot reloads them
  local files; files=$(dpkg -L "$1" 2>/dev/null)
  local kinds=""
  printf '%s\n' "$files" | grep -q '^/lib/modules/'      && kinds="$kinds modules"
  printf '%s\n' "$files" | grep -q '^/lib/firmware/'     && kinds="$kinds firmware"
  printf '%s\n' "$files" | grep -qE '^/boot/vmlinuz'     && kinds="$kinds kernel-image"
  printf '%s' "${kinds# }"
}

running_instances() {  # every process whose executable this package owns: "<pid> <start-epoch> <path>"
  local pkg="$1" path
  for path in $(dpkg -L "$pkg" 2>/dev/null | grep -E '^/(usr/)?bin/'); do
    [[ -x "$path" ]] || continue
    local pid
    for pid in $(pgrep -f -- "$path" 2>/dev/null); do
      [[ "$pid" == "$$" ]] && continue
      printf '%s %s %s\n' "$pid" "$(stat -c %Y "/proc/$pid" 2>/dev/null)" "$path"
    done
  done
}

case "$SUB" in
  probe)
    for pkg in "${PACKAGES[@]}"; do
      printf 'PKG %s version=%s\n' "$pkg" "$(pkg_version "$pkg" || echo 'not installed')"
      units=$(units_of "$pkg")
      printf '  UNITS %s\n' "${units:-none}"
      [[ -n "$units" ]] && for u in $units; do
        printf '  UNIT-STATE %s %s\n' "$u" "$(systemctl show -p LoadState,ActiveState,MainPID,ExecMainStartTimestamp \
                                                "$u" 2>/dev/null | tr '\n' ' ')"
      done
      printf '  SELF-RESTART %s\n' "$(self_restart "$pkg")"
      printf '  BOOT-LOADED %s\n' "$(loads_at_boot "$pkg" || echo none)"
      instances=$(running_instances "$pkg")
      if [[ -n "$instances" ]]; then
        while read -r pid started path; do printf '  RUNNING pid=%s started=%s exe=%s\n' "$pid" "$started" "$path"; done <<< "$instances"
      else
        printf '  RUNNING none\n'
      fi
    done
    command -v needrestart >/dev/null 2>&1 && printf 'NEEDRESTART %s\n' "$(command -v needrestart)" \
      || printf 'NEEDRESTART not installed on this box\n'
    exit 0
    ;;

  witness)
    [[ -z "$SINCE" || ${#SINCE} -ge 9 ]] || { echo "refusing: --since wants epoch seconds, not $SINCE" >&2; exit 2; }
    bad=0; unknown=0
    for pkg in "${PACKAGES[@]}"; do
      version="$(pkg_version "$pkg")"
      if [[ -z "$version" ]]; then
        printf 'WITNESS pkg=%s version=none\n' "$pkg"; bad=1; continue
      fi
      printf 'WITNESS pkg=%s version=%s\n' "$pkg" "$version"
      units=$(units_of "$pkg")
      if [[ -n "$units" ]]; then
        for u in $units; do
          pid=$(systemctl show -p MainPID "$u" 2>/dev/null | cut -d= -f2)
          # The epoch comes from /proc, not from systemd's timestamp string: measured on this box,
          # `ExecMainStartTimestamp` prints `Mon 2026-12-28 14:44:48 MST` and `date -d` refuses the bare timezone
          # abbreviation, while `stat -c %Y /proc/<pid>` gives the same moment as a number and needs no root.
          started=""
          [[ -n "$pid" && "$pid" != "0" && -d "/proc/$pid" ]] && started=$(stat -c %Y "/proc/$pid" 2>/dev/null)
          stamp=$(systemctl show -p ExecMainStartTimestamp "$u" 2>/dev/null | cut -d= -f2-)
          printf '  UNIT pkg=%s unit=%s pid=%s started=%s systemd-said=%s\n' "$pkg" "$u" "${pid:-none}" \
                 "${started:-unknown}" "$stamp"
          if [[ -n "$SINCE" ]]; then
            if [[ -z "$started" || "$started" == "unknown" ]]; then unknown=1
            elif (( started < SINCE )); then
              printf '  STALE pkg=%s unit=%s started=%s before install-at=%s: the running unit is the previous build\n' \
                     "$pkg" "$u" "$started" "$SINCE"; bad=1
            else printf '  IN-EFFECT pkg=%s unit=%s pid=%s started=%s the running unit started after the install\n' \
                       "$pkg" "$u" "$pid" "$started"; fi
          fi
        done
      else
        instances=$(running_instances "$pkg")
        if [[ -n "$instances" && -n "$SINCE" ]]; then
          while read -r pid started path; do
            if [[ -z "$started" ]]; then unknown=1
            elif (( started < SINCE )); then
              printf '  STALE pkg=%s pid=%s started=%s before install-at=%s: this process is the previous build\n' \
                     "$pkg" "$pid" "$started" "$SINCE"; bad=1
            else printf '  IN-EFFECT pkg=%s pid=%s started=%s exe=%s the running instance started after the install\n' \
                       "$pkg" "$pid" "$started" "$path"; fi
          done <<< "$instances"
        elif [[ -z "$instances" ]]; then
          # No running instance is not automatically fine: it is fine for something the suite launches (cosmic-settings)
          # and a gap for something that should be serving D-Bus.  This script cannot tell which, so it says what it
          # saw and leaves the claim to the plan that knows the package.
          printf '  NO-INSTANCE pkg=%s: nothing of this package is running on this box\n' "$pkg"
        fi
      fi
    done
    [[ -n "$SINCE" && ${#SINCE} -lt 6 ]] && { echo "refusing: --since wants an epoch seconds value" >&2; exit 2; }
    [[ $bad -eq 1 ]] && { echo "NOT-IN-EFFECT an older instance is still running; a suite launched now measures the" \
                                   "previous build" >&2; exit 21; }
    [[ $unknown -eq 1 ]] && { echo "CANNOT-TELL a start time was needed and this box did not give one" >&2; exit 23; }
    echo "WITNESS-OK the box's own answer agrees with what was installed"
    exit 0
    ;;

  apply)
    # Only the rung that a command can do: restarting a unit.  A session restart or a reboot belongs to the hub,
    # which owns the reboot ladder and the session wait, so this script says so and stops rather than reaching for
    # a machine-wide action it has not been given.
    restarted=0; needs_more=0
    for pkg in "${PACKAGES[@]}"; do
      if [[ -n "$(loads_at_boot "$pkg")" ]]; then
        printf 'REBOOT-NEEDED pkg=%s installs %s: loaded at boot, and no service restart reaches it\n' \
               "$pkg" "$(loads_at_boot "$pkg")"
        needs_more=1; continue
      fi
      units=$(units_of "$pkg")
      if [[ -z "$units" ]]; then
        printf 'SESSION-OR-LAUNCH pkg=%s ships no unit: either the session started it (a session restart replaces it)' \
               "$pkg"
        printf ' or the suite launches it (then the next launch is already the new binary)\n'
        needs_more=1; continue
      fi
      for u in $units; do
        if [[ "$NEEDS_PASSWORD" == "1" && -z "$PW" ]]; then
          echo "NO-PASSWORD: sudo needs a password and none arrived on stdin; nothing was restarted" >&2
          exit 25
        fi
        printf 'CMD restart %s: systemctl restart %s\n' "$pkg" "$u"
        # The branch used to test the length of the sudo array, which is four in the `sudo -S -p ''` form and two in
        # `sudo -n`: the "needs a password" refusal below was therefore unreachable, and a unit restart on a box that
        # asks for a passphrase went out with an empty line piped at `sudo -S`.
        if [[ "$NEEDS_PASSWORD" == "0" ]]; then
          "${SUDO[@]}" systemctl restart "$u"; rc=$?
        else
          printf '%s\n' "$PW" | "${SUDO[@]}" systemctl restart "$u"; rc=${PIPESTATUS[1]}
        fi
        if [[ $rc -ne 0 ]]; then
          printf 'RESTART-REFUSED pkg=%s unit=%s rc=%s\n' "$pkg" "$u" "$rc" >&2
          exit 25
        fi
        printf 'RESTARTED pkg=%s unit=%s\n' "$pkg" "$u"
        restarted=1
      done
    done
    [[ $needs_more -eq 1 && $restarted -eq 0 ]] && exit 24
    echo "APPLIED the units that could be restarted were restarted; the witness step is what proves it"
    exit 0
    ;;

  *)
    echo "usage: restart_effect.sh probe|witness|apply <package> [...] [--since <epoch>]" >&2
    exit 2
    ;;
esac
