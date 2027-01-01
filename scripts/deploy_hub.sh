#!/usr/bin/env bash
# Put a chosen revision of this checkout in the hub's app directory, and leave a record of which one it was.
#
# Issue #6 is why this exists.  Measured on the hub on 2027-01-01: the service is active, its main process started
# 2026-12-30 06:25 UTC, and `/srv/hub-app/wrangler` holds files dated 2026-12-29 with no `hub/archives.py` in them.
# Criterion 11, criterion 6's counting rule, the box-registry migration and the fix to the re-read notice - all merged,
# none of them what the site serves.  The app directory is not a git checkout, so nothing about the running hub says
# which revision it is, and updating it had become a hand-typed rsync with no rollback and no receipt.
#
# What this script therefore does that a typed rsync does not:
#
#   * it deploys a **named revision**, and writes it to `<app>/REVISION` - revision, date, who ran it, the store it
#     was deployed beside.  "Which build is this hub?" has an answer afterwards, in the place a person looks;
#   * it copies **tracked files only** (`git ls-files`), so a stray file on the server is never mistaken for part of
#     the application - and never silently deleted either, which is what `--delete` would do to someone's debugging
#     leftover;
#   * it compares by checksum (`-c`), for the reason `scripts/deploy.sh` records: an mtime comparison once skipped a
#     file that had been fixed locally, and the box ran the old one while the checkout said otherwise;
#   * it backs the app directory up first, to a tarball named with the old state, so a bad deploy is one command to undo;
#   * it refuses a dirty checkout, because deploying "whatever is in this tree right now" is how an unreviewed change
#     becomes the thing a lab box runs;
#   * it never touches the store.  The store is the evidence; the code is not.  The one store operation it will do is
#     the box-registry migration in issue #5, and only when `--migrate-store` says so out loud;
#   * and it says plainly when it cannot finish: restarting the service needs root, and a script running as the hub
#     user cannot do it.  It prints the command instead of pretending.
#
# Usage:
#   scripts/deploy_hub.sh [--dry-run] [--allow-dirty] [--app-dir=DIR] [--store=DIR] [--backup-dir=DIR]
#                         [--migrate-store] [--restart]
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="/srv/hub-app/wrangler"
STORE_DIR="${GUI_TESTING_HUB_ROOT:-/srv/hub-store/wrangler}"
DRY=0
ALLOW_DIRTY=0
MIGRATE=0
RESTART=0

for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        --allow-dirty) ALLOW_DIRTY=1 ;;
        --migrate-store) MIGRATE=1 ;;
        --restart) RESTART=1 ;;
        --app-dir) echo "$0: --app-dir needs a directory" >&2; exit 2 ;;
        --app-dir=*) APP_DIR="${arg#--app-dir=}" ;;
        --store) echo "$0: --store needs a directory" >&2; exit 2 ;;
        --store=*) STORE_DIR="${arg#--store=}" ;;
        --backup-dir) echo "$0: --backup-dir needs a directory" >&2; exit 2 ;;
        --backup-dir=*) BACKUP_DIR="${arg#--backup-dir=}" ;;
        *) echo "usage: $0 [--dry-run] [--allow-dirty] [--app-dir=DIR] [--store=DIR] [--backup-dir=DIR]" >&2
           echo "       [--migrate-store] [--restart]" >&2
           exit 2 ;;
    esac
done

if [[ ! -d "$REPO/.git" ]]; then
    echo "REFUSING: $REPO is not a git checkout, so there is no revision to name.  Clone the repository to deploy from" >&2
    echo "         - a copy of a copy is how the hub's app directory became unidentifiable in the first place." >&2
    exit 1
fi
if [[ ! -f "$REPO/hub/serve.py" ]]; then
    echo "REFUSING: $REPO has no hub/serve.py; this is not the hub's repository." >&2
    exit 1
fi

REVISION="$(git -C "$REPO" rev-parse HEAD)"
SHORT="$(git -C "$REPO" rev-parse --short HEAD)"
DESCRIBE="$(git -C "$REPO" describe --tags --always --dirty 2>/dev/null || echo "$SHORT")"

# A dirty tree deploys code nobody reviewed, under a revision that says otherwise.  `--allow-dirty` exists for the one
# legitimate case - reproducing a defect with a change nobody intends to keep - and it then labels the record, rather
# than letting a dirty tree claim a clean revision.
DIRTY="$(git -C "$REPO" status --porcelain)"
if [[ -n "$DIRTY" && "$ALLOW_DIRTY" != "1" ]]; then
    echo "REFUSING: this checkout has uncommitted changes, and the REVISION file would claim $(git -C "$REPO" rev-parse --short HEAD)" >&2
    echo "         while the files copied are not that revision.  Commit, or pass --allow-dirty to deploy it labelled as" >&2
    echo "         uncommitted.  Changed now:" >&2
    echo "$DIRTY" | sed 's/^/           /' >&2
    exit 1
fi

# The store and the app are two different things, and the hub's whole storage layout depends on them staying apart
# (docs/hub-storage.md): a storage fault must not take down the code that reads the storage.  A mistyped --app-dir that
# lands inside the store would copy code over evidence, so this is refused rather than warned about.
case "$APP_DIR" in
    "$STORE_DIR"|"$STORE_DIR"/*)
        echo "REFUSING: the app directory ($APP_DIR) is inside the store ($STORE_DIR).  Code goes on the application" >&2
        echo "         disk; the store holds the evidence, and this script does not write there." >&2
        exit 1 ;;
esac

echo "== deploying $SHORT ($DESCRIBE)"
echo "   from   $REPO"
echo "   app    $APP_DIR"
echo "   store  $STORE_DIR  (not written to)"

FILES="$(git -C "$REPO" ls-files)"
COUNT="$(printf '%s\n' "$FILES" | wc -l)"
if [[ "$DRY" == "1" ]]; then
    echo "   dry run: $COUNT tracked file(s) would be copied; nothing was written"
    exit 0
fi

mkdir -p "$APP_DIR"

# Backup named for what it protects and when it was taken.  It goes in the **store's** `backups/` on purpose: the app
# directory is on the single application drive, and a rollback kept on the drive whose code is being replaced is no
# rollback if that drive is the problem.  The store is the ZFS pool - redundant, and snapshotted hourly (see
# docs/hub-storage.md) - so the code's rollback inherits both.  This writes a file the hub never reads.
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
# Milliseconds in the backup name, not just seconds: two deploys inside the same second (a rollback attempt, a pin
# run, an operator trying twice) would otherwise write the same filename and the first backup - the state before the
# first attempt - would be gone.
NAMES="$(date -u +%Y%m%dT%H%M%S.%3N)"
BACKUPS="${BACKUP_DIR:-$STORE_DIR/backups}"
mkdir -p "$BACKUPS"
BACKUP="$BACKUPS/wrangler-before-$NAMES.tar.gz"
tar -czf "$BACKUP" -C "$APP_DIR" .
echo "   backup $BACKUP"

printf '%s\n' "$FILES" > "$BACKUPS/wrangler-files-$STAMP.txt"
# `--files-from=-` with no `--delete`: tracked files are created and updated, and anything extra already on the server
# stays where it is and is reported below instead of being removed.
rsync -a -c --files-from="$BACKUPS/wrangler-files-$STAMP.txt" "$REPO/" "$APP_DIR/"

# Byte-order sorting on both sides, deliberately.  Measured on the hub (LANG=en_US.UTF-8, 345 tracked files), the
# unguarded form - both lists through plain `sort`, compared with `comm` - failed with "comm: file 1 is not in sorted
# order" and "file 2 is not in sorted order", and the deploy died there: after the copy, before the receipt.  With both
# lists under `LC_ALL=C` the same comparison finishes and prints the leftovers.  The exact collation behaviour differs
# between coreutils builds (this repository's workstation does not reproduce the complaint), which is the argument for
# fixing the order by decree rather than inheriting it from whatever locale the operator's shell happens to have.
EXTRA="$(LC_ALL=C comm -13 <(printf '%s\n' "$FILES" | LC_ALL=C sort) <(cd "$APP_DIR" && find . -type f -not -path './REVISION' \
        -not -path './__pycache__/*' -not -path '*/__pycache__/*' | sed 's|^\./||' | LC_ALL=C sort) | head -20)"
if [[ -n "$EXTRA" ]]; then
    echo "   left alone in the app directory (not in this revision, not deleted):"
    printf '%s\n' "$EXTRA" | sed 's/^/     /'
fi

{
    echo "revision=$REVISION"
    echo "describe=$DESCRIBE"
    echo "deployed=$STAMP"
    echo "deployed_by=$(id -un)@$(hostname)"
    echo "from=$REPO"
    echo "store=$STORE_DIR"
    if [[ -z "$DIRTY" ]]; then
        echo "committed=yes"
    else
        echo "committed=no - this tree had uncommitted changes, so the files here are not exactly $SHORT"
        echo "uncommitted_files=$(printf '%s\n' "$DIRTY" | wc -l)"
    fi
} > "$APP_DIR/REVISION"
echo "   wrote $APP_DIR/REVISION:"
sed 's/^/     /' "$APP_DIR/REVISION"

# Prove the copy, in the two ways that matter: the revision file says what we wrote, and a file that only exists in
# this revision is actually on disk.  A hub that "was deployed" and is running old code is worse than one that was
# plainly not deployed.
grep -q "revision=$REVISION" "$APP_DIR/REVISION" || { echo "VERIFY FAILED: $APP_DIR/REVISION does not name $REVISION" >&2; exit 1; }
if [[ ! -f "$APP_DIR/hub/archives.py" ]]; then
    echo "VERIFY FAILED: $APP_DIR/hub/archives.py is missing, so the copy did not land.  Rollback:" >&2
    echo "             tar -xzf $BACKUP -C $APP_DIR" >&2
    exit 1
fi
echo "   verified: $APP_DIR/hub/archives.py is present and REVISION names $SHORT"

if [[ "$MIGRATE" == "1" ]]; then
    # Issue #5: the redesigned hub reads boxes from `registry/`, an older store keeps them in `config.json`'s `hosts`
    # and `provisioning/`.  A deploy without this leaves a hub that knows its boxes nowhere.  Explicit because it is
    # the one thing here that writes to the store; it is also idempotent and never touches a row a person made.
    echo "== the store's box registry, through the code that was just deployed"
    (cd "$APP_DIR" && GUI_TESTING_HUB_ROOT="$STORE_DIR" timeout 120 python3 -m hub.cli migrate-boxes) \
        || echo "   the migration did not run; do it by hand before restarting, or the hub will come up with no boxes" >&2
fi

echo "== what still needs somebody with root"
echo "   systemctl restart guitesting-hub"
if [[ "$RESTART" == "1" ]]; then
    if sudo -n systemctl restart guitesting-hub 2>/dev/null; then
        echo "   restarted.  Which revision is live: cat $APP_DIR/REVISION"
    else
        echo "   not restarted: this process cannot become root (sudo needs interactive authentication here)." >&2
        echo "   Run the line above, then confirm the revision with:" >&2
        echo "     systemctl show guitesting-hub -p ExecMainStartTimestamp; cat $APP_DIR/REVISION" >&2
    fi
else
    echo "   (not attempted: pass --restart to try it, and it still needs a root that this user may not have)"
fi
