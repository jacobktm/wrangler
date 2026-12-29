#!/usr/bin/env bash
# Put one box on a build the hub has declared, and prove that it landed.
#
# Why a script rather than a few ssh calls from the hub: package surgery across a chain of ssh invocations whose
# output the caller half-reads is how a lab ends up with a run whose build nobody can name.  So the box answers
# for itself, one rung at a time, and each exit code means one specific thing:
#
#   2   the arguments are wrong, or this box knows nothing about that package
#   12  the archive does not carry that version - the honest "there is no A side to install here", which is a
#       fact about the lab, not a test failure and not a reason to run on a build nobody declared
#   13  apt refused the install
#   14  apt reported success and the box still reports a different installed version (a held package, a pin, or
#       an apt failure that exited 0 - all of them are why this rung exists separately)
#
# It does **not** reboot, and it does not wait for the session: `scripts/reboot_box.sh` owns the reboot ladder and
# `scripts/wait_for_session.sh` owns the compositor wait, both because their measured behaviour is subtle and the
# hub has to see their exit codes separately.  A component that was swapped while the session was running is not
# in effect until the box comes back, so the caller must do both before launching anything.
#
# On a box running a disposable immutable overlay (@overlay-test), the install lands in that overlay and is gone
# when the overlay is deleted.  That is the safe place to do this.
#
#   ssh system76@10.17.90.120 'bash ~/gui-testing/scripts/switch_build.sh cosmic-settings=1.12.0~1795559883~24.04~33991c1' \
#     <<< "$SUDO_PASS"
set -u

# The same dev-machine guard reboot_box.sh carries: no test or machine-state work happens on the box the code is
# written on, and a script that installs packages is machine-state work.
if [[ "${ALLOW_DEV:-0}" != "1" ]] && ip -4 addr show 2>/dev/null | grep -qE '\b192\.168\.[0-9]+\.[0-9]+/'; then
  echo "refusing: this machine has a 192.168.* address (the dev workstation's network). Use --allow-dev/ALLOW_DEV=1" >&2
  exit 2
fi

if [[ $# -lt 1 ]]; then
  echo "usage: switch_build.sh <package>=<version> [<package>=<version> ...]" >&2
  exit 2
fi

SPECS=()
for spec in "$@"; do
  if [[ "$spec" != *=* || -z "${spec#*=}" || -z "${spec%%=*}" ]]; then
    echo "refusing: '$spec' is not package=version - a bare package name would install whatever is current, which" >&2
    echo "        is the thing this whole feature exists to prevent" >&2
    exit 2
  fi
  SPECS+=("$spec")
done

installed_version() {  # what this box says it has, in its own words
  apt-cache policy "$1" 2>/dev/null | awk '/Installed:/{print $2; exit}'
}

archive_versions() {   # what the archives on this box can actually provide
  apt-cache madison "$1" 2>/dev/null | awk '{print $3}' | sort -u
}

# ---- rung 1: is that version obtainable here at all?  Asked before anything changes, so a box is never left
# between two states because the second half of the pair does not exist any more.
for spec in "${SPECS[@]}"; do
  pkg="${spec%%=*}"; want="${spec#*=}"
  have="$(installed_version "$pkg")"
  echo "SWITCH pkg=$pkg want=$want installed=${have:-none}"
  if [[ "$have" == "$want" ]]; then
    echo "ALREADY pkg=$pkg is $want"
    continue
  fi
  if ! apt-cache policy "$pkg" >/dev/null 2>&1; then
    echo "UNKNOWN pkg=$pkg: this box's apt knows nothing about it" >&2
    exit 2
  fi
  avail="$(archive_versions "$pkg")"
  if ! printf '%s\n' "$avail" | grep -qxF "$want"; then
    echo "NOT-AVAILABLE pkg=$pkg wants $want. This box's archives carry:" >&2
    printf '%s\n' "$avail" | head -10 >&2
    echo "Nothing was installed. An older build that has left the archive cannot be put back by this script." >&2
    exit 12
  fi
done

# ---- rung 2: install.  Password on stdin (never the command line: it would sit in the process list for the
# whole install), and `sudo -n` tried first because the arm step may have armed a whitelisted rule.
SUDO=(sudo -S -p '')
if sudo -n true 2>/dev/null; then SUDO=(sudo -n); fi
read -r PW || PW=""
if [[ ${#SUDO[@]} -eq 2 && -z "$PW" ]] && [[ "${GUI_TESTING_SSH_PASSWORD:-}" != "" ]]; then
  PW="$GUI_TESTING_SSH_PASSWORD"
fi
install_out=""
for spec in "${SPECS[@]}"; do
  if [[ "${#SUDO[@]}" -eq 3 && -z "$PW" ]]; then
    echo "NO-PASSWORD: sudo needs a password and none arrived on stdin; nothing was installed" >&2
    exit 13
  fi
  printf '%s\n' "$PW" | "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get install -y --allow-downgrades \
      --allow-change-held-packages "$spec" 2>&1 | tail -25
  rc=${PIPESTATUS[1]}
  install_out="$install_out $spec(rc=$rc)"
  if [[ "$rc" -ne 0 ]]; then
    echo "APT-REFUSED pkg=${spec%%=*} rc=$rc" >&2
    exit 13
  fi
done

# ---- rung 3: proof, from the box.  apt's exit code is not the evidence; the version it now reports is.
ok=1
for spec in "${SPECS[@]}"; do
  pkg="${spec%%=*}"; want="${spec#*=}"
  now="$(installed_version "$pkg")"
  if [[ "$now" == "$want" ]]; then
    echo "SWITCH-OK pkg=$pkg now=$now"
  else
    echo "NOT-THERE pkg=$pkg wanted $want, this box reports ${now:-nothing}" >&2
    ok=0
  fi
done
if [[ "$ok" -ne 1 ]]; then
  echo "The installs reported success and the box still disagrees about what it has - a hold, a pin, or an apt" >&2
  echo "that exited 0 without doing the job. Not rebooting, not running: this run would be about a build nobody" >&2
  echo "declared." >&2
  exit 14
fi
echo "NOTE the session is still running the old binaries; reboot and wait for the session before launching a suite"
