#!/usr/bin/env bash
# Provision the hub's storage: LUKS-encrypted 5TB disks into a ZFS raidz1 pool for the artifact store,
# and a 1TB ext4 disk for the application.  Run it ON THE HUB BOX.
#
# It is separate from every other script here because this is the one that can destroy a machine's data.
# The design and its reasons are in docs/hub-storage.md; this file is the part that has to be careful.
#
# Three rules, and the script is built around them:
#
#   1. **Inspect unless told otherwise.**  With no action flag it prints an inventory and changes nothing.
#      `--apply` is the only destructive mode, and `--dry-run` prints the exact commands it would run.
#   2. **Disks are named by /dev/disk/by-id/... , never sdX.**  Letters move between boots and kernels;
#      one wrong letter here is a destroyed array.  A by-id path resolves to exactly one physical disk, and
#      its serial is printed so a person can match the label on the drive.
#   3. **Nothing with data is wiped on an assumption.**  A disk carrying a filesystem signature, a partition
#      table, or LVM needs its own `--wipe <same by-id>` flag, and `--apply` additionally needs
#      `--i-have-read-this`.  Refusing is cheaper than explaining.
#   4. **The mounts are disks; applications live in subdirectories of them.**  `/srv/hub-app` and
#      `/srv/hub-store` are the two devices and nothing else: an application's code goes in
#      `/srv/hub-app/<name>` and its store in `/srv/hub-store/<name>`, which is its own ZFS dataset
#      (`tank/hub/<name>`).  That is what lets this box serve more than one thing - each application gets its
#      own snapshots, its own quota, its own `zfs send` stream, and its own `zfs destroy`, and none of them
#      shares a directory with another.
#
# usage (on the hub box):
#   sudo scripts/provision-hub-storage.sh --inspect
#   sudo scripts/provision-hub-storage.sh --inspect --pool-disk /dev/disk/by-id/ata-ST5000LM000-2AN170_WCJ4R5M8 ...
#   sudo scripts/provision-hub-storage.sh --apply --dry-run --pool-disk ID --pool-disk ID --pool-disk ID --pool-disk ID \
#        --app-disk ID --wipe ID --wipe ID ... --i-have-read-this
#   sudo scripts/provision-hub-storage.sh --apply ... --app-name wrangler --run-user system76
set -uo pipefail

POOL_DISKS=()
APP_DISK=""
WIPE=()
MODE=inspect
MIN_POOL_GIB=4000          # a 5TB disk request must not be satisfied by a 1TB disk that happens to be free
MIN_APP_GIB=800
POOL_NAME=tank
POOL_DATASET=tank/hub
# Independent mount points, deliberately not nested: a ZFS dataset mounted *inside* the app filesystem's
# mount point makes boot order a question ("what if ZFS mounts before ext4?"), and a hub that comes up with
# an empty directory where its store should be prints an empty results page that looks like a quiet lab.
STORE_MOUNT=/srv/hub-store
APP_MOUNT=/srv/hub-app
# The application's own name, which becomes one subdirectory on each disk and one dataset on the pool:
#   code   /srv/hub-app/wrangler            (a directory on the ext4 application disk)
#   store  /srv/hub-store/wrangler          (the dataset tank/hub/wrangler, mounted there by ZFS)
# A second application on this box is `--app-name other`: /srv/hub-app/other and tank/hub/other.  The parent
# dataset (tank/hub) holds no data of its own - it is the namespace that makes the per-application datasets,
# and therefore their snapshots, quotas and sends, independent of each other.
APP_NAME=wrangler
RUN_USER=system76
STORE_QUOTA=""
KEY_DIR=/etc/guitesting-hub/keys
READ_THIS=0
SCRUB_MONTH=1              # first Sunday of the month, 03:15
PASSPHRASE_FILE=""         # optional: pre-generated recovery passphrase to use (and to hand to a person)

usage() { sed -n '2,26p' "$0"; exit 2; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --inspect) MODE=inspect ;;
    --apply) MODE=apply ;;
    --dry-run) DRY=1 ;;
    --pool-disk) POOL_DISKS+=("$2"); shift ;;
    --app-disk) APP_DISK="$2"; shift ;;
    --wipe) WIPE+=("$2"); shift ;;
    --pool) POOL_NAME="$2"; shift ;;
    --app-name) APP_NAME="$2"; shift ;;
    --run-user) RUN_USER="$2"; shift ;;
    --store-quota) STORE_QUOTA="$2"; shift ;;
    --min-pool-gib) MIN_POOL_GIB="$2"; shift ;;
    --passphrase-file) PASSPHRASE_FILE="$2"; shift ;;
    --i-have-read-this) READ_THIS=1 ;;
    -h|--help) usage ;;
    *) echo "unknown argument: $1" >&2; usage ;;
  esac
  shift
done
DRY="${DRY:-0}"

# Derived once, here, so no function below can invent a different layout.  The application name is validated
# because it becomes a ZFS dataset name AND a path component: a stray `/` or `@` in it would silently address a
# different dataset (ZFS uses `@` for snapshots) or escape the mount point it belongs under.
if [[ ! "$APP_NAME" =~ ^[a-z][a-z0-9_-]*$ ]]; then
  log "refusing: --app-name '$APP_NAME' must be lowercase letters, digits, '-' or '_'"
  log "        it names a dataset (tank/...) and a directory (/srv/...); '@' and '/' mean something else there"
  exit 2
fi
APP_DATASET="$POOL_DATASET/$APP_NAME"
STORE_SUBDIR="$STORE_MOUNT/$APP_NAME"
APP_SUBDIR="$APP_MOUNT/$APP_NAME"

log() { printf '%s\n' "$*"; }
run() {
  # One place for every command so --dry-run cannot miss one, and so the log shows exactly what ran.
  if [[ "$DRY" == 1 ]]; then printf 'WOULD RUN: %s\n' "$*"; return 0; fi
  log "+ $*"
  "$@"; return $?
}

need_root() {
  if [[ $EUID -ne 0 ]]; then
    log "refusing: this needs root (sudo $0 ...).  Nothing in here works without it, and running parts of"
    log "it as a normal user would leave a half-built pool, which is worse than none."
    exit 2
  fi
}

want() { [[ "${DRY}" == 1 ]] || "$@"; }

# ---------------------------------------------------------------- guards

resolved_disk() {
  # Echo the /dev/sdX a by-id path points at, or fail loudly.  A relative or moved path is a hard stop:
  # this is the exact moment where a wrong device name becomes destroyed data.
  local id="$1" target
  if [[ "$id" != /dev/disk/by-id/* && "$id" != /dev/nvme* && "$id" != /dev/sd* ]]; then
    log "refusing '$id': name pool and app disks by /dev/disk/by-id/... (letters move; serials do not)"
    return 2
  fi
  target="$(readlink -f "$id" 2>/dev/null)"
  if [[ -z "$target" || ! -b "$target" ]]; then
    log "refusing '$id': it does not resolve to a block device right now"
    return 2
  fi
  printf '%s\n' "$target"
}

disk_is_own_work() {
  # True for a disk this script already built: a member of the pool being provisioned, or the application disk
  # already mounted at our own mount point.  Such a disk carries signatures BY DEFINITION - `crypto_LUKS` and
  # `zfs_member` are what an encrypted pool is made of - and re-running `--apply` after a partial build is the
  # normal thing to do.  Measured 2026-12-28: the second run refused its own healthy array ("carries signatures
  # (gpt gpt crypto_LUKS zfs_member)"), which would have nudged a person into re-wiping four good disks just to
  # change a mount point.  Foreign data and our own work are not the same risk, and the guard has to tell them
  # apart to be worth having.
  local disk="$1" name target
  name="$(basename "$disk")"
  if zpool status "$POOL_NAME" 2>/dev/null | grep -q "hub-crypt-$name"; then return 0; fi
  target="$(findmnt -rn -S "${disk}1" -o TARGET 2>/dev/null | head -1)"
  if [[ -n "$target" && "$target" == "$APP_MOUNT" ]]; then return 0; fi
  return 1
}

disk_is_in_use() {
  # Any partition mounted, in fstab, in crypttab, or held by LVM/md means this disk is somebody's data.
  # Checked per whole disk, because "sda1 is not mounted" says nothing about sda2 being /boot.
  #
  # The exception is this script's own work.  The second run of `--apply` - the normal thing to do after a
  # partial build - tripped over its own guard (measured 2026-12-28: "in use: /dev/sda1 is in fstab/crypttab",
  # because the first run had just written those crypttab lines).  A disk that is already a member of the pool
  # being provisioned is not somebody else's data; it is this array, and re-running must be a no-op rather
  # than a refusal.
  local disk="$1" name
  name="$(basename "$disk")"
  if zpool status "$POOL_NAME" 2>/dev/null | grep -q "hub-crypt-$name"; then
    log "  already a member of pool $POOL_NAME (nothing to do for this disk)"
    return 1
  fi
  if findmnt -rn -S "$disk" >/dev/null 2>&1; then return 0; fi
  local part
  for part in $(lsblk -nrp -o NAME,TYPE "$disk" | awk '$2=="part"{print $1}'); do
    if findmnt -rn -S "$part" >/dev/null 2>&1; then log "  in use: $part is mounted"; return 0; fi
    if grep -q "$part" /etc/fstab /etc/crypttab 2>/dev/null; then log "  in use: $part is in fstab/crypttab"; return 0; fi
    if [[ -e "/dev/mapper/$(basename "$part")" ]]; then log "  in use: $part is held by a mapper"; return 0; fi
  done
  if lsblk -nro NAME,FSTYPE "$disk" | grep -q 'LVM2_member\|linux_raid_member'; then
    log "  in use: $disk is an LVM/RAID member"; return 0
  fi
  # The disk that hosts root (or any of its partitions) is never a candidate, whatever else the checks say.
  local root_src root_base
  root_src="$(findmnt -n -o SOURCE / 2>/dev/null)"
  root_base="$(basename "${root_src:-none}")"
  if [[ "$name" == "$root_base" || "$name" == "$root_base"[0-9] || "$name" == "$root_base"p[0-9] ]]; then
    log "  in use: $disk backs root"
    return 0
  fi
  return 1
}

disk_signatures() {
  # Name what is actually on the disk: a partition table, a filesystem on the disk itself, and any
  # filesystem inside a partition.  `wipefs`'s columns are not stable enough to slice by position, so the
  # signature names are matched by value instead.
  local disk="$1" out
  out="$(wipefs -n "$disk" 2>/dev/null | awk 'NR>1 { for (i = 1; i <= NF; i++)
        if ($i ~ /^(gpt|dos|ext[234]|ntfs|vfat|swap|LVM2_member|crypto_LUKS|linux_raid_member)$/) printf "%s ", $i }')"
  out="${out}$(lsblk -nrpo FSTYPE "$disk" 2>/dev/null | awk '$1!=""{printf "%s ", $1}')"
  printf '%s\n' "$out" | tr -s ' ' | sed 's/ $//'
}

inventory() {
  log "=== hub storage inventory (read-only) ==="
  command -v zfs >/dev/null 2>&1 && log "zfs: $(zfs --version 2>&1 | head -1)" || log "zfs: not installed"
  command -v cryptsetup >/dev/null 2>&1 && log "cryptsetup: $(cryptsetup --version)" || log "cryptsetup: not installed"
  [[ -d /dev/disk/by-id ]] || { log "no /dev/disk/by-id here"; return 1; }
  log ""
  printf '%-52s %-14s %-9s %-6s %-12s %s\n' BY-ID SIZE GIB MODEL SERIAL SIGNATURES
  for id in /dev/disk/by-id/*; do
    [[ "$id" == *"-part" || "$id" == *"/dm-"* || "$id" == *"/lvm-pv-"* || "$id" == *"/wwn-"* || "$id" == *"/scsi-"* ]] && continue
    dev="$(readlink -f "$id")"
    [[ -b "$dev" ]] || continue
    case "$(basename "$dev")" in loop*|dm-*) continue ;; esac
    size=$(blockdev --getsize64 "$dev")
    gib=$(( size / 1073741824 ))
    model=$(lsblk -nd -o MODEL "$dev" | tr -s ' ')
    serial=$(lsblk -nd -o SERIAL "$dev" | tr -s ' ')
    sigs="$(disk_signatures "$dev")"
    used=""; disk_is_in_use "$dev" && used="IN USE"
    printf '%-52s %-14s %-9s %-6s %-12s %s %s\n' "$(basename "$id")" "$size" "$gib" "$model" "$serial" "${sigs:-none}" "$used"
  done
  log ""
  log "root filesystem: $(findmnt -n -o SOURCE,FSTYPE /)"
  log "existing pools:  $(zpool list -H -o name 2>/dev/null | tr '\n' ' ' || echo none)"
  log "crypttab:        $(wc -l < /etc/crypttab 2>/dev/null || echo 0) entries"
  log ""
  log "Nothing was changed.  To build: repeat each disk with --pool-disk/--app-disk, add --wipe <same id>"
  log "for every disk that shows signatures, then --apply --dry-run first, then --apply --i-have-read-this."
}

# ---------------------------------------------------------------- build steps

install_packages() {
  if command -v zfs >/dev/null 2>&1 && command -v cryptsetup >/dev/null 2>&1; then
    log "packages already present"
    return 0
  fi
  run apt-get update -qq
  run apt-get install -y zfsutils-linux cryptsetup cryptsetup-initramfs
}

partition_disk() {
  # One GPT partition per disk: starts at 4MiB (alignment, and the LUKS header sits in front of the data),
  # ends 64MiB short so a header backup or a partition table repair has somewhere to live that cannot
  # collide with the data.  ZFS then sits on the *mapper* device, not the raw partition: encrypt-then-ZFS
  # is the order that keeps "pull the disk, the evidence is unreadable" true.
  #
  # The "already partitioned" test is case-insensitive and label-aware because `lsblk` prints PARTTYPE in
  # UPPER CASE: a case-sensitive grep for the lowercase GUID would never match, and a re-run of this script
  # - which is the normal thing to do after a partial build - would then zap a healthy pool.  Caught here,
  # before it ran against a pool with evidence in it.
  local disk="$1" name
  name="$(basename "$disk")"
  if lsblk -nro PARTTYPE,PARTLABEL "$disk" 2>/dev/null | grep -qiE '0fc63daf-8483-477e-8483-94b31f06657b|hub-pool-|hub-app'; then
    log "  partition already present on $name"
    return 0
  fi
  run sgdisk --zap-all "$disk"
  run sgdisk -n 1:4M:-64M -t 1:0fc63daf-8483-477e-8483-94b31f06657b -u 1:"hub-pool-$name" "$disk"
  run partprobe "$disk"
  run udevadm settle
}

luks_disk() {
  local disk="$1" mapname="$2"
  local part="${disk}1"
  if cryptsetup isLuks "$part" >/dev/null 2>&1; then
    log "  already LUKS: $part"
  else
    if [[ ! -f "$KEY_DIR/pool.key" ]]; then
      want mkdir -p "$KEY_DIR"
      want dd if=/dev/urandom of="$KEY_DIR/pool.key" bs=512 count=4 status=none
      want chmod 0400 "$KEY_DIR/pool.key"
    fi
    if [[ "$DRY" == 1 ]]; then
      echo "WOULD RUN: cryptsetup luksFormat --type luks2 $part (keyfile $KEY_DIR/pool.key + recovery passphrase)"
      return 0
    fi
    log "  formatting LUKS2 on $part (aes-xts-plain64, 512-bit key, argon2id)"
    cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --hash sha256 \
        --pbkdf argon2id --iter-time 2000 --batch-mode --key-file "$KEY_DIR/pool.key" "$part" \
      || { log "  luksFormat failed on $part"; return 1; }
    # The recovery passphrase goes on every disk in the pool: one thing for a person to write down, and it
    # is the only way back if the keyfile on the root filesystem is lost.
    cryptsetup luksAddKey --batch-mode --key-file "$KEY_DIR/pool.key" "$part" "$RECOVERY_FILE" \
      || { log "  luksAddKey failed on $part"; return 1; }
  fi
  if ! dmsetup info "$mapname" >/dev/null 2>&1; then
    run cryptsetup open --type luks2 --key-file "$KEY_DIR/pool.key" "$part" "$mapname" || return 1
  fi
  # Header backup next to the app, not on the disk it describes: a damaged LUKS header is otherwise
  # unrecoverable data even with ZFS parity behind it.  Not overwritten on a re-run - `cryptsetup
  # luksHeaderBackup` refuses to clobber an existing file, and a first-run backup is worth keeping.
  want mkdir -p "$KEY_DIR/header-backups"
  if [[ -f "$KEY_DIR/header-backups/$mapname.header" ]]; then
    log "  header backup already present: $mapname.header"
  else
    run cryptsetup luksHeaderBackup "$part" \
        --header-backup-file "$KEY_DIR/header-backups/$mapname.header" || return 1
    run chmod 0600 "$KEY_DIR/header-backups/$mapname.header"
  fi
}

crypttab_entry() {
  local mapname="$1" part="$2"
  if grep -q "^$mapname " /etc/crypttab 2>/dev/null; then
    log "  crypttab entry for $mapname exists"
    return 0
  fi
  # No `discard`: these are spinning disks (autotrim is off on the pool too), and a TRIM path on a
  # rotational device buys nothing and adds a way to lose data.
  run bash -c "printf '%s %s %s luks,timeout=60\n' '$mapname' '$part' '$KEY_DIR/pool.key' >> /etc/crypttab" \
    || return 1
  CRYPTTAB_CHANGED=1
}

create_pool() {
  if zpool list "$POOL_NAME" >/dev/null 2>&1; then
    log "pool $POOL_NAME already exists: $(zpool list -H -o health,size "$POOL_NAME")"
  else
    local members=()
    local id
    for id in "${POOL_DISKS[@]}"; do
      members+=("/dev/mapper/hub-crypt-$(basename "$(resolved_disk "$id")")")
    done
    # ashift=12: these are Advanced Format disks; recording 512-byte blocks into a 4KiB world costs
    # performance forever and cannot be changed after the fact without a rebuild.
    run zpool create -o ashift=12 -o autotrim=off -O canmount=off -O mountpoint=none \
        -O compression=zstd -O atime=off -O xattr=sa -O acltype=posixacl \
        "$POOL_NAME" raidz1 "${members[@]}" || return 1
    run zpool set cachefile=/etc/zfs/zpool.cache "$POOL_NAME"
  fi
  if ! zfs list "$POOL_DATASET" >/dev/null 2>&1; then
    run zfs create -o mountpoint="$STORE_MOUNT" "$POOL_DATASET" || return 1
  fi
  run zfs set compression=zstd atime=off "$POOL_DATASET"
  run mkdir -p "$STORE_MOUNT"

  # The application's own dataset, mounted in a subdirectory of the store mount.  This is the piece that makes
  # the box shareable: snapshots, quota, `zfs send` and `zfs destroy` all address a dataset, so per-application
  # datasets mean one app's backup, retention or deletion never reaches another app's data.  The parent holds no
  # files of its own - it is the namespace.
  if ! zfs list "$APP_DATASET" >/dev/null 2>&1; then
    run zfs create -o mountpoint="$STORE_SUBDIR" "$APP_DATASET" || return 1
  fi
  run zfs set compression=zstd atime=off "$APP_DATASET"
  if [[ -n "$STORE_QUOTA" ]]; then
    run zfs set quota="$STORE_QUOTA" "$APP_DATASET"
    log "  quota on $APP_DATASET: $STORE_QUOTA (a runaway artifact writer cannot fill the pool for everyone)"
  fi

  # Ownership, or the hub service cannot write anything.  It runs unprivileged on purpose; a root-owned store
  # directory means every page it renders is a page it failed to update.  0750 because on a box serving several
  # applications, one app's evidence is not another app's readable directory.
  if ! id "$RUN_USER" >/dev/null 2>&1; then
    log "refusing: --run-user '$RUN_USER' does not exist on this box; create it first, or the store would be"
    log "        root-owned and the hub service would fail every write it attempts"
    return 1
  fi
  if [[ "$DRY" == 1 ]]; then
    printf 'WOULD RUN: chown -R %s:%s %s\n' "$RUN_USER" "$RUN_USER" "$STORE_SUBDIR"
  else
    chown -R "$RUN_USER:$RUN_USER" "$STORE_SUBDIR"
    chmod 0750 "$STORE_SUBDIR"
  fi
  log "store dataset: $(zfs list -H -o name,mountpoint,used,health "$APP_DATASET" 2>/dev/null)"
}

create_app_disk() {
  [[ -n "$APP_DISK" ]] || { log "no --app-disk given: skipping the application disk"; return 0; }
  local dev; dev="$(resolved_disk "$APP_DISK")" || return 2
  local part="${dev}1"
  if findmnt -rn -o TARGET "$part" >/dev/null 2>&1; then
    log "application disk already mounted at $(findmnt -rn -o TARGET "$part")"
    return 0
  fi
  if ! lsblk -nro PARTTYPE,PARTLABEL "$dev" 2>/dev/null | grep -qiE '0fc63daf-8483-477e-8483-94b31f06657b|hub-app'; then
    # `-n 1:4M:0`, not `100%`: sgdisk reads `0` as "to the last usable sector" and rejects `100%` as an end
    # position (measured 2026-12-28: "Could not create partition 1 from 8192 to 100", no partition written,
    # and the mkfs after it then failed on a device that was never created).
    run sgdisk --zap-all "$dev"
    run sgdisk -n 1:4M:0 -t 1:0fc63daf-8483-477e-8483-94b31f06657b -u 1:"hub-app" "$dev"
    run partprobe "$dev"; run udevadm settle
    run mkfs.ext4 -q -L guitesting-app "${dev}1" || return 1
  fi
  run mkdir -p "$APP_MOUNT"
  local uuid; uuid="$(blkid -s UUID -o value "$part" 2>/dev/null)"
  if [[ "$DRY" != 1 && -n "$uuid" ]] && ! grep -q "UUID=$uuid" /etc/fstab; then
    log "+ fstab entry for the application disk"
    printf 'UUID=%s %s ext4 defaults,noatime 0 2\n' "$uuid" "$APP_MOUNT" >> /etc/fstab
  fi
  # Write the fstab entry AND mount it: a hub whose app disk is only promised to the next boot has no
  # /srv/hub-app to install into right now.
  if [[ "$DRY" != 1 ]] && ! findmnt -rn -S "$part" >/dev/null 2>&1; then
    run mount "$APP_MOUNT" || run mount -a
  fi
}

application_directory() {
  # The application's directory on the application disk: `/srv/hub-app/<name>`, sibling to every other
  # application this box serves.  Its own function because it must run on EVERY apply, and `create_app_disk`
  # returns early when the disk is already mounted - measured 2026-12-28, where that early return meant the
  # subdirectory was never created on a re-run and the deploy had nowhere to land.
  if [[ "$DRY" == 1 ]]; then
    printf 'WOULD RUN: mkdir -p %s && chown -R %s:%s %s\n' "$APP_SUBDIR" "$RUN_USER" "$RUN_USER" "$APP_SUBDIR"
    return 0
  fi
  run mkdir -p "$APP_SUBDIR"
  run chown -R "$RUN_USER:$RUN_USER" "$APP_SUBDIR"
  log "application directory: $APP_SUBDIR (owned by $RUN_USER)"
}

timers() {
  # Scrub is the feature that turns "we hope the evidence is intact" into "we looked, on this date".
  want install -d /etc/systemd/system
  # Built with printf, not a heredoc: an unquoted heredoc performed command substitution on the back-ticked
  # pattern in my own comment (`*-*-1-SUN` was "not systemd syntax"), so the unit file that landed on disk was
  # not the one I wrote and systemd refused to start it.  Comment prose belongs outside the payload.
  local want_service want_timer
  want_service=$(printf '%s\n' \
    '[Unit]' "Description=Monthly ZFS scrub for $POOL_NAME" \
    '[Service]' 'Type=oneshot' "ExecStart=/sbin/zpool scrub $POOL_NAME")
  want_timer=$(printf '%s\n' \
    '[Unit]' "Description=Scrub $POOL_NAME monthly" \
    '[Timer]' 'OnCalendar=Sun *-*-01..07 03:15:00' 'Persistent=true' \
    '[Install]' 'WantedBy=timers.target')
  # systemd's calendar spec puts the weekday FIRST (`Sun *-*-01..07 03:15:00` = first Sunday of the month);
  # `*-*-01..07 Sun` parses as nothing and systemd refuses to start a timer with no valid value.
  if [[ "$DRY" == 1 ]]; then
    printf 'WOULD WRITE: /etc/systemd/system/zfs-scrub-monthly.service\n%s\n' "$want_service"
    printf 'WOULD WRITE: /etc/systemd/system/zfs-scrub-monthly.timer\n%s\n' "$want_timer"
    return 0
  fi
  # Content compared, not existence: the bad unit file this script wrote on its first run had to be replaced,
  # and a guard on "file exists" would have left it broken forever.
  for unit in service timer; do
    local path="/etc/systemd/system/zfs-scrub-monthly.$unit"
    local body="$want_service"
    [[ "$unit" == timer ]] && body="$want_timer"
    if [[ ! -f "$path" ]] || [[ "$(cat "$path")" != "$body" ]]; then
      printf '%s\n' "$body" > "$path"
      log "wrote $(basename "$path")"
    fi
  done
  run systemctl daemon-reload
  run systemctl enable --now zfs-scrub-monthly.timer
  # Prove the schedule exists rather than assuming it: a storage-health feature that silently never runs is
  # worse than none, and this same script shipped a timer systemd refused to start twice before it proved it.
  if [[ "$DRY" != 1 ]]; then
    systemd-analyze calendar 'Sun *-*-01..07 03:15:00' 2>&1 | grep -E "Original|Next elapse" | sed 's/^/  /'
    if systemctl is-active --quiet zfs-scrub-monthly.timer; then
      log "scrub timer active: $(systemctl show -p TimerReal elapse 2>/dev/null | cut -d= -f2)"
    else
      log "PROBLEM: zfs-scrub-monthly.timer is not active - the pool will never be scrubbed on a schedule"
      return 1
    fi
  fi
}

snapshots() {
  # Snapshots are the recovery path for a mistake - a bad deploy, a mistaken delete, a run that wrote over
  # evidence.  They are NOT a backup: they live on the same pool.  The off-box backup path is `zfs send`, which
  # is a later piece; what this buys is "yesterday's store is still there".
  #
  # Every dataset on the pool gets snapshotted, not just this application's.  On a box that serves more than one
  # application, a snapshot regime that covers only the first app is a silent gap: the other apps look protected
  # (the pool is scrubbed, the timers exist) and are not.  The scrub below is already pool-wide for the same
  # reason.
  local helper=/usr/local/libexec/guitesting-hub-snapshot
  if [[ "$DRY" == 1 ]]; then
    echo "WOULD WRITE: $helper + hourly/daily snapshot timers (every dataset on $POOL_NAME)"
    return 0
  fi
  cat > "$helper" <<'HELPER'
#!/usr/bin/env bash
# Snapshot every dataset on a pool, with retention.  Kept small and readable on purpose: this is the script a
# person reaches for at 2am, when a cleverer one is a liability.
#
#   guitesting-hub-snapshot [pool] [hourly|daily]
set -uo pipefail
pool="${1:-tank}"
mode="${2:-hourly}"
keep_hourly="${KEEP_HOURLY:-48}"      # 48 hourly snapshots = two days of undo
keep_daily="${KEEP_DAILY:-30}"        # 30 daily = a month
keep=$keep_hourly; stamp=$(date -u +%Y%m%dT%H%M%S)
if [[ "$mode" == daily ]]; then keep=$keep_daily; stamp=$(date -u +%Y%m%d); fi

mapfile -t datasets < <(zfs list -H -o name -t filesystem 2>/dev/null | grep -E "^${pool}(/|$)")
if [[ ${#datasets[@]} -eq 0 ]]; then
  echo "no datasets on pool $pool - nothing snapshotted"; exit 1
fi
failed=0
for dataset in "${datasets[@]}"; do
  zfs snapshot "$dataset@$mode-$stamp" || { echo "SNAPSHOT FAILED: $dataset@$mode-$stamp"; failed=1; }
  # Prune oldest-first, keeping `keep` of this kind, per dataset: one app's retention is another app's business.
  mapfile -t snaps < <(zfs list -H -o name -t snapshot -s creation "$dataset" 2>/dev/null | grep -E "@$mode-")
  excess=$(( ${#snaps[@]} - keep ))
  (( excess > 0 )) || continue
  for snap in "${snaps[@]:0:$excess}"; do
    zfs destroy "$snap" && echo "pruned $snap"
  done
done
echo "$mode: ${#datasets[@]} dataset(s) on $pool snapshotted at $stamp"
exit $failed
HELPER
  chmod 0755 "$helper"
  "$helper" "$POOL_NAME" hourly
  for unit in hourly daily; do
    local path="/etc/systemd/system/guitesting-hub-snapshot-$unit.service"
    local timer="/etc/systemd/system/guitesting-hub-snapshot-$unit.timer"
    local calendar='*:00:00'
    [[ "$unit" == daily ]] && calendar='01:15:00'
    printf '%s\n' '[Unit]' "Description=Pool $POOL_NAME snapshot ($unit)" \
                  '[Service]' 'Type=oneshot' "ExecStart=$helper $POOL_NAME $unit" > "$path"
    printf '%s\n' '[Unit]' "Description=Pool $POOL_NAME snapshot ($unit)" \
                  '[Timer]' "OnCalendar=*-*-* $calendar" 'Persistent=true' \
                  '[Install]' 'WantedBy=timers.target' > "$timer"
    systemctl enable --now "guitesting-hub-snapshot-$unit.timer" ||
      log "PROBLEM: snapshot $unit timer did not start"
  done
  systemctl list-timers --no-pager | grep -i guitesting | sed 's/^/  /'
}

# ---------------------------------------------------------------- main

case "$MODE" in
  inspect)
    inventory
    ;;
  apply)
    need_root
    [[ ${#POOL_DISKS[@]} -ge 3 ]] || { log "refusing: raidz1 needs at least 3 --pool-disk values"; exit 2; }
    [[ "$READ_THIS" == 1 ]] || {
      log "refusing: --apply wipes disks.  Run --inspect, read what it says about every disk you named, then"
      log "re-run with --i-have-read-this.  This is not ceremony: three of the disks on this machine carried"
      log "filesystems (ntfs, ext4) when it was first looked at on 2026-12-28."
      exit 2
    }
    declare -a RESOLVED=()
    for id in "${POOL_DISKS[@]}"; do
      dev="$(resolved_disk "$id")" || exit 2
      own=0
      if disk_is_own_work "$dev"; then
        own=1
        log "  $id ($dev): already a member of $POOL_NAME or our own app disk - not foreign data"
      fi
      if [[ $own == 0 ]] && disk_is_in_use "$dev"; then
        log "refusing: $id ($dev) is in use"; exit 2
      fi
      sigs="$(disk_signatures "$dev")"
      if [[ $own == 0 ]] && [[ -n "$sigs" ]] && ! printf '%s\n' "${WIPE[@]}" | grep -qx "$id"; then
        log "refusing: $id ($dev) carries signatures ($sigs).  If wiping it is what you want, name that same"
        log "disk with --wipe $id"
        exit 2
      fi
      gib=$(( $(blockdev --getsize64 "$dev") / 1073741824 ))
      [[ $gib -ge $MIN_POOL_GIB ]] || { log "refusing: $id is ${gib}GiB, below the ${MIN_POOL_GIB}GiB minimum"; exit 2; }
      model=$(lsblk -nd -o MODEL,SERIAL "$dev" | tr -s ' ')
      log "pool member: $id -> $dev  ${gib}GiB  $model"
      RESOLVED+=("$dev")
    done
    if [[ -n "$APP_DISK" ]]; then
      appdev="$(resolved_disk "$APP_DISK")" || exit 2
      # Same idempotency rule as the pool disks: this disk mounted at *our* mount point is the app disk this
      # script already built, not somebody else's data.  Anything else mounted on it is a refusal.
      app_target="$(findmnt -rn -S "${appdev}1" -o TARGET 2>/dev/null | head -1)"
      if [[ -n "$app_target" && "$app_target" != "$APP_MOUNT" ]]; then
        log "refusing: app disk $APP_DISK is mounted at $app_target, not $APP_MOUNT"; exit 2
      fi
      if [[ -z "$app_target" ]] && disk_is_in_use "$appdev"; then
        log "refusing: app disk $APP_DISK is in use"; exit 2
      fi
      sigs="$(disk_signatures "$appdev")"
      if [[ -z "$app_target" && -n "$sigs" ]] && ! printf '%s\n' "${WIPE[@]}" | grep -qx "$APP_DISK"; then
        log "refusing: app disk $APP_DISK carries signatures ($sigs); name it with --wipe $APP_DISK"; exit 2
      fi
      log "app disk: $APP_DISK -> $appdev $(( $(blockdev --getsize64 "$appdev") / 1073741824 ))GiB"
    fi

    install_packages
    if [[ -n "$PASSPHRASE_FILE" && ! -f "$PASSPHRASE_FILE" ]]; then
      log "refusing: --passphrase-file $PASSPHRASE_FILE does not exist"; exit 2
    fi
    RECOVERY_FILE="${PASSPHRASE_FILE:-$KEY_DIR/recovery-passphrase.txt}"
    if [[ "$DRY" != 1 && ! -f "$RECOVERY_FILE" ]]; then
      want mkdir -p "$KEY_DIR"
      head -c 24 /dev/urandom | base64 | tr -d '\n' > "$RECOVERY_FILE"
      chmod 0600 "$RECOVERY_FILE"
      log "RECOVERY PASSPHRASE for the whole pool (also in $RECOVERY_FILE, mode 0600):"
      log "    $(cat "$RECOVERY_FILE")"
      log "Copy that somewhere OFF this machine and then delete the file.  It is the only way back if the"
      log "keyfile is lost: ZFS parity protects bytes, not keys."
    fi
    CRYPTTAB_CHANGED=0
    for id in "${POOL_DISKS[@]}"; do
      dev="$(resolved_disk "$id")"
      mapname="hub-crypt-$(basename "$dev")"
      log "--- $id ($dev) ---"
      partition_disk "$dev"
      luks_disk "$dev" "$mapname" || { log "LUKS failed on $dev; stopping, not continuing onto the next disk"; exit 1; }
      crypttab_entry "$mapname" "${dev}1"
    done
    create_pool || { log "pool creation failed"; exit 1; }
    create_app_disk
    application_directory
    if [[ "${CRYPTTAB_CHANGED:-0}" == 1 && "$DRY" != 1 ]]; then
      # The keyfile lives on the root filesystem, so it has to be inside the initramfs for the pool to open
      # during boot; without this line cryptsetup-initramfs silently leaves it out and the box boots with no
      # store, which is the failure a reboot would discover.
      if [[ -d /etc/cryptsetup-initramfs && ! -s /etc/cryptsetup-initramfs/conf-hook ]]; then
        run bash -c "printf 'CRYPTSETUP=y\\n' >> /etc/cryptsetup-initramfs/conf-hook"
      fi
      run update-initramfs -u -k all
    fi
    timers
    snapshots
    log ""
    if [[ "$DRY" == 1 ]]; then
      log "dry run complete - nothing was written"
    else
      log "done.  hub env: GUI_TESTING_HUB_ROOT=$STORE_SUBDIR   code: $APP_SUBDIR"
      zpool status "$POOL_NAME" | head -12
    fi
    ;;
  *) log "unknown mode"; exit 2 ;;
esac
