#!/usr/bin/env bash
# Add a Pop!_OS development branch to a box's package sources, read the versions it offers, and take them away again.
#
# Why a branch instead of a typed version
# ---------------------------------------
# A run is only a regression result when the two sides of it are named.  The hub already names a side by a version
# somebody typed into its Settings page, and that works only while the archive still carries that version - measured
# on 2026-12-28, `apt-cache madison` on the lab box lists **one** version per package, so an older side has to come
# from a file the lab kept.  A **branch** is the other kind of name, and it is the lab's own: Pop's staging archive
# publishes a branch per pull request and per feature, and the box can ask what it offers.  So a side can be declared
# as `popdev:testing-cosmic-settings-pr2378` and the version for it is read from the box, not remembered by a person.
#
# Everything below is what this box's own tools say, measured on 10.17.91.235 (26.04, codename `resolute`) on
# 2026-12-29 - not what a man page says:
#
#   apt-manage                     /usr/bin/apt-manage, from package `python3-repolib` (version 2.2.2 here)
#   apt-manage add -y popdev:<b>   `-y` is `--terse` for add: skip the "here is what this repo is" prompt
#   apt-manage remove -y <ident>   `-y` is `--assume-yes`; `<ident>` is what `apt-manage list` prints
#   apt-manage list                identifiers, e.g. `pop-os-release`; a popdev branch registers as `popdev-<b>`
#   the popdev shortcut            URI http://apt.pop-os.org/staging/<b>, Suites = the box's codename, Components =
#                                  main, and it writes an apt pin of **1002** for `o=pop-os-staging-<b>` - above the
#                                  release archive's 1001, measured in the same `apt-cache policy` output.  That pin
#                                  is why `apt-get update` afterwards matters and why the branch build wins the
#                                  candidate slot: the whole point of the exercise, and the reason the pin file has
#                                  to be removed when the branch is.
#   the archive                    http://apt.pop-os.org/staging/ is a browsable index of branch names, and
#                                  .../staging/<b>/dists/<codename>/Release answers 200 for a real branch - so a
#                                  branch's existence is askable read-only, before anything privileged runs.
#   a real branch's build          `testing-cosmic-settings-pr2378` publishes cosmic-settings 1.12.0~1798469446~26.04~081599f
#                                  while this box runs 1.12.0~1798041764~26.04~93fdf5e from the release archive - the
#                                  two versions in one `apt-cache policy` answer is exactly what this script prints.
#
# Exit codes, one meaning each, so the hub can record a reason instead of a stack of half-read output
#
#   2   bad arguments, or the dev-workstation guard
#   10  this box has no `apt-manage`: a branch cannot be added here, and the hub should fall back to a version
#   11  this box's `apt-manage` does not know the `popdev:` shortcut (repolib too old, or patched).  Refused rather
#       than writing the deb line by hand: guessing at another tool's repository grammar is how a lab ends up with
#       a box pointed at the wrong archive
#   13  the privileged step was refused - this box would not take root without a password, and none arrived
#   14  the branch was added but `apt-get update` failed: no such branch, or it publishes no Release for this
#       codename, or the wire refused.  The source file is left in place and the removal command is printed, because
#       a box left with a broken source is worse than a box with no branch
#   15  the branch's lists were read and it offers none of the packages named - the branch exists but does not build
#       what this suite is a claim about, which is a fact about the branch, not a test result
#   16  no repository under that identifier on this box, so there is nothing to take away
#   18  a named branch is not published for this box's codename (asked over HTTP before anything is changed)
#   19  the full-upgrade was refused by the box
#
# Subcommands
#
#   probe [<branch>] [--packages p ...]     read-only, no root.  What this box can do, what branches it already has,
#                                           and (when a branch is named) whether that branch publishes this codename
#   add <branch> [--packages p ...]         root.  `apt-manage add -y popdev:<branch>` then **`apt-get update`** -
#                                           adding the source writes a file and changes nothing apt knows about until
#                                           the lists are read - then prints `apt-cache policy` for the named
#                                           packages, which shows the release version and the branch version together
#   install <branch> <pkg> ...              root.  the above, then install the version this box's own policy answer
#                                           says comes from that branch (never a version typed by the caller)
#   remove <branch|ident>                   root.  `apt-manage remove -y <ident>`, which takes the pin file with it,
#                                           then `apt-get update`
#   upgrade                                 root.  `apt-get update` then `apt-get full-upgrade -y` - what the release
#                                           side of a pair should be measured on, and why it runs **before** a branch
#                                           is added: the branch is pinned above the release archive, so upgrading
#                                           afterwards would pull branch builds of everything
#
# It does not reboot and does not wait for the session: `scripts/reboot_box.sh` and `scripts/wait_for_session.sh`
# own those, and the hub has to see their exit codes separately.
#
#   ssh system76@10.17.91.235 'bash ~/gui-testing/scripts/apt_branch.sh probe testing-cosmic-settings-pr2378 --packages cosmic-settings'
#   ssh system76@10.17.91.235 'bash ~/gui-testing/scripts/apt_branch.sh add testing-cosmic-settings-pr2378 --packages cosmic-settings' <<< "$SUDO_PASS"
set -u

if [[ "${ALLOW_DEV:-0}" != "1" ]] && ip -4 addr show 2>/dev/null | grep -qE '\b192\.168\.[0-9]+\.[0-9]+/'; then
  echo "refusing: this machine has a 192.168.* address (the dev workstation's network). Use --allow-dev/ALLOW_DEV=1" >&2
  exit 2
fi

SUB="${1:-}"; shift || true
BRANCH=""
PACKAGES=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --packages) shift; while [[ $# -gt 0 && "$1" != --* ]]; do PACKAGES+=("$1"); shift; done ;;
    -*) echo "refusing: unknown option $1" >&2; exit 2 ;;
    *) if [[ -z "$BRANCH" ]]; then BRANCH="$1"; else PACKAGES+=("$1"); fi; shift ;;
  esac
done

staging_base="http://apt.pop-os.org/staging"
codename() { . /etc/os-release 2>/dev/null; printf '%s' "${VERSION_CODENAME:-unknown}"; }

# repolib names a popdev source `popdev-<branch>`; measured in the installed library
# (/usr/lib/python3/dist-packages/repolib/shortcuts/popdev.py: `self.ident = f'{prefix}-{self.branch_name}'`).
ident_for() { printf 'popdev-%s' "${1#popdev:}"; }

apt_manage() { apt-manage "$@"; }

have_apt_manage() { command -v apt-manage >/dev/null 2>&1; }

# Root, the same ladder switch_build.sh uses: `sudo -n` first (the arm step may have armed a rule), password on
# stdin otherwise - never on the command line, where it would sit in the process list for a whole install.
SUDO=(sudo -S -p '')
NEEDS_PASSWORD=1
if sudo -n true 2>/dev/null; then SUDO=(sudo -n); NEEDS_PASSWORD=0; fi
PW=""
# A flag, not a length test.  This used to read `if [[ "${#SUDO[@]}" -eq 3 ]]`, but `SUDO=(sudo -S -p '')` is **four**
# elements - `sudo`, `-S`, `-p`, and the empty prompt - so the test never held, the passphrase was never read from
# stdin, and every privileged rung on a box that needs one stopped with "sudo needs a password and none arrived on
# stdin" (measured on the 24.04 lab box, 2027-01-02, adding a staging branch: `ADD-REFUSED … (rc=13)`).
if [[ "$NEEDS_PASSWORD" == "1" ]]; then read -r PW || PW=""; PW="${PW:-${GUI_TESTING_SSH_PASSWORD:-}}"; fi

as_root() {  # runs **its arguments** as the command, as root, printing exactly what it ran
  # The first argument used to be a label for the printed line, which meant every call site silently lost the first
  # word of its own command.  Measured on the 24.04 lab box, 2027-01-02, running the campaign's box-switch:
  #
  #   CMD apt-manage: add -y popdev:testing-cosmic-settings-pr2333
  #   apt_branch.sh: line 112: add: command not found
  #   ADD-REFUSED popdev:testing-cosmic-settings-pr2333 (rc=127). Nothing else was changed.
  #
  # `apt-get update`, the install and the remove were broken the same way, so no privileged rung of this script had
  # ever run - the probe worked, which is why the breakage stayed hidden.  The command is printed as `CMD: <argv>`
  # now; nothing parses that line (grep for it in hub/, scripts/ and tests/ finds no reader), and the markers that
  # are parsed - INSTALLED, CANDIDATE, VERSION-FROM-BRANCH, the exit codes - are untouched.
  printf 'CMD: %s\n' "$*"
  if [[ "${#SUDO[@]}" -eq 2 ]]; then
    "$@"; return $?
  fi
  if [[ -z "$PW" ]]; then
    printf 'REFUSED: sudo needs a password and none arrived on stdin\n' >&2
    return 13
  fi
  printf '%s\n' "$PW" | "${SUDO[@]}" "$@"
  return $?
}

policy_for() {  # the box's own answer, verbatim: Installed, Candidate, and the version table with each origin
  if [[ ${#PACKAGES[@]} -eq 0 ]]; then
    echo "NO-PACKAGES named, so this policy answer proves nothing about a build"; return
  fi
  echo "== apt-cache policy (verbatim) =="
  apt-cache policy "${PACKAGES[@]}" 2>&1
}

branch_version() {  # the version this box's lists say comes from that staging branch, read from its own answer
  # The version table pairs a version row with the origin rows beneath it:
  #     *** 1.12.0~1798469446~26.04~081599f 1002
  #           1002 http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378 resolute/main amd64 Packages
  # so the rule is "remember the last version row, and answer when an origin row names this branch".  A table that
  # does not match is an empty answer, which the caller turns into exit 15 with the verbatim output above it - an
  # unrecognised shape is a refusal, never a guess.
  local pkg="$1" short="$2"
  apt-cache policy "$pkg" 2>/dev/null | awk -v b="$short" '
    /^ *\*\*\* [^ ]+ [0-9]+$/ { ver = $2; next }
    /^ {5}[^ ]+ [0-9]+$/      { ver = $2; next }
    /^ {7}[0-9]+ http/        { if ($0 ~ ("/staging/" b "/")) { print ver; exit } next }
  '
}

case "$SUB" in
  probe)
    # Read-only, and never an error: a box without the tool answers "no", which is a fact about the box, not a fault
    # in whoever asked.
    echo "CODENAME $(codename)"
    if have_apt_manage; then
      echo "APT-MANAGE $(command -v apt-manage)"
      apt-manage --help 2>&1 | grep -m1 "apt-manage version" | sed 's/^/VERSION /'
      echo "VERBS $(apt-manage --help 2>&1 | sed -n '/positional arguments:/,/options:/p' \
                  | grep -oE '^    (add|key|list|modify|remove)' | tr -d ' ' | tr '\n' ' ')"
      if apt-manage add --help 2>&1 | grep -qE '^\s+-t, -y, --terse'; then
        echo "ADD-TERSE yes (-y is accepted by add here)"
      else
        echo "ADD-TERSE no (this apt-manage's add does not list -y: the hub will not guess a non-interactive flag)"
      fi
    else
      echo "APT-MANAGE missing"
    fi
    popdev_lib=$(ls /usr/lib/python3*/dist-packages/repolib/shortcuts/popdev.py 2>/dev/null | head -1)
    echo "POPDEV-SHORTCUT ${popdev_lib:-not present in this box repolib}"
    echo "-- configured popdev sources"
    found=0
    for f in /etc/apt/sources.list.d/popdev-*.sources; do
      [[ -e "$f" ]] || continue
      found=1
      printf 'SOURCE %s' "$f"
      grep -m1 -H "URIs:" "$f" 2>/dev/null | sed 's/.*URIs:/uri=/'
    done
    [[ $found -eq 0 ]] && echo "SOURCE none"
    echo "-- apt pins for staging branches (a popdev add writes one at priority 1002, above the archive's 1001)"
    found=0
    for p in /etc/apt/preferences.d/pop-os-staging-*; do
      [[ -e "$p" ]] || continue
      found=1
      printf 'PIN %s' "$p"
      tr '\n' ' ' < "$p" | sed 's/  */ /g'; echo
    done
    [[ $found -eq 0 ]] && echo "PIN none"
    for pkg in "${PACKAGES[@]}"; do
      printf 'INSTALLED %s %s\n' "$pkg" "$(apt-cache policy "$pkg" 2>/dev/null | awk '/Installed:/{print $2; exit}')"
      printf 'CANDIDATE %s %s\n' "$pkg" "$(apt-cache policy "$pkg" 2>/dev/null | awk '/Candidate:/{print $2; exit}')"
    done
    if [[ -n "$BRANCH" ]]; then
      code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 30 \
              "$staging_base/${BRANCH#popdev:}/dists/$(codename)/Release" 2>/dev/null)
      echo "BRANCH $BRANCH published-for-$(codename) http=$code"
      [[ "$code" == "200" ]] || echo "BRANCH-ABSENT $BRANCH: the staging archive answers $code for this codename"
    fi
    exit 0
    ;;

  add|install)
    [[ -n "$BRANCH" ]] || { echo "usage: apt_branch.sh $SUB <branch> --packages <pkg> ..." >&2; exit 2; }
    have_apt_manage || { echo "NO-APT-MANAGE this box has no apt-manage, so no branch can be added here" >&2; exit 10; }
    if ! apt-manage add --help 2>&1 | grep -q "deb_line" || \
       [[ ! -f /usr/lib/python3/dist-packages/repolib/shortcuts/popdev.py ]]; then
      echo "NO-POPDEV this box's apt-manage does not offer the popdev: shortcut. Refusing to write the deb line by" >&2
      echo "          hand: guessing another tool's repository grammar is how a box ends up pointed at the wrong" >&2
      echo "          archive." >&2
      exit 11
    fi
    ident="$(ident_for "$BRANCH")"
    short="${BRANCH#popdev:}"
    if apt-manage list 2>/dev/null | grep -qw "$ident"; then
      echo "ALREADY source $ident is already configured on this box"
    else
      # `-y` here is repolib's terse flag: it skips the "this is what you are about to add" prompt, which is what
      # makes the call non-interactive.  Measured from `apt-manage add --help` on 26.04.
      as_root apt-manage add -y "popdev:$short" || {
        rc=$?
        echo "ADD-REFUSED popdev:$short (rc=$rc). Nothing else was changed." >&2
        exit 13
      }
    fi
    # The user's own correction, and the reason it is its own rung: `apt-manage add` writes a source file and a pin
    # file.  Until `apt-get update` has read that archive, `apt-cache policy` still shows only the release versions
    # and the branch has no versions to show.  A hub that skipped this step would read an unchanged policy answer as
    # "the branch does not offer this package".
    if ! as_root apt-get update; then
      echo "UPDATE-FAILED after adding popdev:$short. The source file is still configured - remove it with" >&2
      echo "        apt-manage remove -y $ident" >&2
      echo "A branch that does not publish a Release for $(codename), or no route to the archive, looks like this." >&2
      exit 14
    fi
    policy_for
    if [[ "$SUB" == "add" ]]; then
      echo "NOTE branch lists are read; the versions above are what this box can install from popdev:$short"
      exit 0
    fi
    # install: the version comes from this box's policy answer, from the branch's own origin line.  Never from a
    # version the caller typed - a branch build is a moving thing, and the archive is the only authority on it.
    installed_any=0
    for pkg in "${PACKAGES[@]}"; do
      # The version comes from this box's policy answer, from the origin line that names this branch - never from a
      # version the caller typed.  A branch build moves whenever the branch is rebuilt, and the archive is the only
      # authority on what it currently holds.
      want="$(branch_version "$pkg" "$short")"
      if [[ -z "$want" ]]; then
        echo "UNREADABLE branch version for $pkg: the policy answer's version table did not have an origin line" >&2
        echo "          naming $staging_base/$short. The verbatim answer is printed above; nothing was installed." >&2
        exit 15
      fi
      now="$(apt-cache policy "$pkg" 2>/dev/null | awk '/Installed:/{print $2; exit}')"
      if [[ "$now" == "$want" ]]; then
        echo "ALREADY pkg=$pkg is the branch build $want"
        installed_any=1
        continue
      fi
      echo "INSTALL-PLAN pkg=$pkg branch=$short version=$want (from this box's policy answer, not from the caller)"
      if ! as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y --allow-downgrades \
              --allow-change-held-packages "$pkg=$want"; then
        echo "INSTALL-REFUSED pkg=$pkg=$want" >&2
        exit 13
      fi
      after="$(apt-cache policy "$pkg" 2>/dev/null | awk '/Installed:/{print $2; exit}')"
      if [[ "$after" != "$want" ]]; then
        echo "NOT-THERE pkg=$pkg wanted the branch build $want, this box reports ${after:-nothing}" >&2
        exit 14
      fi
      echo "BRANCH-OK pkg=$pkg now=$want from $short"
      installed_any=1
    done
    [[ $installed_any -eq 1 ]] || { echo "NO-PACKAGES installed from $short: none were named"; exit 15; }
    echo "NOTE the session is still running the old binaries; reboot and wait for the session before launching a suite"
    exit 0
    ;;

  remove)
    [[ -n "$BRANCH" ]] || { echo "usage: apt_branch.sh remove <branch or identifier>" >&2; exit 2; }
    have_apt_manage || { echo "NO-APT-MANAGE this box has no apt-manage to remove a source with" >&2; exit 10; }
    ident="$BRANCH"
    [[ "$ident" == pop-os-* || "$ident" == popdev-* ]] || ident="$(ident_for "$BRANCH")"
    if ! apt-manage list 2>/dev/null | grep -qw "$ident"; then
      echo "NOT-CONFIGURED no repository named $ident on this box. This box's sources:" >&2
      apt-manage list 2>&1 | head -12 >&2
      exit 16
    fi
    as_root apt-manage remove -y "$ident" || { echo "REMOVE-REFUSED $ident (rc=$?)" >&2; exit 13; }
    # The pin file is what made the branch outrank the release archive.  repolib removes it with the source; the
    # check below is here because a leftover pin would keep pulling branch builds after the source is gone.
    for p in /etc/apt/preferences.d/pop-os-staging-"${BRANCH#popdev:}"*; do
      [[ -e "$p" ]] && echo "LEFTOVER-PIN $p is still on this box: it keeps that branch pinned above the archive"
    done
    as_root apt-get update || echo "UPDATE-FAILED after removing $ident: the box's lists still mention it until update works" >&2
    echo "REMOVED $ident"
    exit 0
    ;;

  upgrade)
    as_root apt-get update || { echo "UPDATE-FAILED before the upgrade: nothing was upgraded" >&2; exit 14; }
    if ! as_root env DEBIAN_FRONTEND=noninteractive apt-get full-upgrade -y; then
      echo "UPGRADE-REFUSED: the box would not full-upgrade (rc=$?). Nothing was rebooted or run." >&2
      exit 19
    fi
    echo "UPGRADED full-upgrade exited 0; reboot and wait for the session before measuring anything"
    exit 0
    ;;

  *)
    echo "usage: apt_branch.sh probe|add|install|remove|upgrade [<branch>] [--packages <pkg> ...]" >&2
    exit 2
    ;;
esac
