# Hub storage: where the evidence lives, and what it costs

Decided 2026-12-28 with the owner, for the hub server (Ubuntu Server on a 128GB system drive, a 1TB
application drive, and four 5TB disks to be pooled).

## Layout

| device | role | mount |
|---|---|---|
| 128GB | Ubuntu Server (already installed) | `/` |
| 1TB | hub app: code checkout, venv, job store, key file | `/srv/guitesting` |
| 4×5TB | **the artifact store** - ZFS raidz1, LUKS2 per disk | `/srv/guitesting/store` (dataset `tank/hub`) |

Usable capacity: ~13.6TiB (three data-equivalents of the four 4.55TiB disks).  That is not a throughput
decision - bundle sizes are tens to hundreds of MB and the hub's own pages are the only reader.  It is a
durability decision, made once, in the shape of the array.

## Why raidz1 and not md+ext4

The hub's claim is **"the bundle is the record"**.  md+ext4 can lose bytes silently: a bad block or a
bit flip lands in a screenshot or a manifest and nothing notices, so the record lies.  ZFS checksums every
block against metadata, `zpool scrub` finds it on a schedule, and raidz1 repairs it from parity.  That
converts "we hope the evidence is intact" into "we checked, on the 14th, and it was".  With four disks the
choice is raidz1 (3 data + 1 parity, ~13.6TiB) or md RAID10 (~9.1TiB); the extra 4.5TiB comes with the
checksums, and a lab that keeps every frame from every run wants both.

Honest costs of this choice, stated where they are paid:

* **One disk failure is survivable, a second one during the rebuild is not.**  A 5TB resilver runs for
  many hours with the array degraded; the store is read-mostly, which helps, but a replacement disk must
  be on the shelf, and the scrub schedule is what makes a latent failure show up while there is still one
  copy to rebuild from.
* **ZFS is a kernel module (DKMS)** - an Ubuntu kernel update pulls a rebuild.  That is why provisioning
  records the ZFS version and the pool's feature flags, and why the app drive is separate: if a ZFS
  update misbehaves, the hub code and its config are still on a plain ext4 filesystem you can read.
* **No hot spare** (owner's call): a rebuild starts when a person puts a disk in, not automatically.
  Accepted deliberately - a spare that is not monitored is a false sense of security, and a five-bay box
  means adding one disk later is easier than shrinking the array now.

## Why LUKS2 under ZFS

The hub holds submitted ssh passwords (briefly) and every frame the lab ever produced.  LUKS2 per disk
means a disk that leaves the box - returned, scrapped, or carried out - is not readable.

The honest limit: the keyfile lives on the same machine (`/etc/guitesting-hub/keys/pool.key`, mode 0400),
so this protects against **physical removal of a powered-off disk**, not against someone who has root on a
running box.  That is the threat that matters here and it is stated rather than oversold.  The recovery
passphrase is the owner's; the header backup goes on the 1TB drive and the owner should copy it off-box,
because a lost LUKS header is unrecoverable data even with ZFS parity.

Order matters: **LUKS first, ZFS on top**.  ZFS-on-partition-then-encrypt is the other way round and does
not give the same "wipe the disk, the data is gone" property.

Variant, documented not chosen: ZFS native encryption (`encryption=aes-256-gcm`) would remove the initramfs
dance and let `zfs send -w` move encrypted evidence to another host.  LUKS was chosen; `provision-hub-storage.sh
--encryption zfs` implements the variant if that ever becomes the better trade.

## What lives where, and why the store is on the pool

`GUI_TESTING_HUB_ROOT` points at the pool mount, so **every write lands on redundant storage immediately**.
A hot/cold split (recent runs on the fast disk, old runs moved later) was considered and rejected: it makes
"where is this run?" depend on a timer, and it leaves the newest evidence - the evidence someone is about
to act on - with one copy.  The 1TB drive holds the app (code, venv, the hub's own database of jobs, the
key file, header backups) so a storage fault cannot take the code that reads the storage down with it.

## Snapshots and scrub

* monthly `zpool scrub` (systemd timer), and the hub surfaces the last scrub time on its index page -
  a storage health claim the hub can back with a command it ran;
* hourly snapshots of `tank/hub`, kept 48h, plus daily kept 30 days (`zfs-auto-snapshot`), so a bad hub
  change or a mistaken deletion is a `zfs rollback` / a file copy out of `.zfs/snapshot`, not a disaster;
* snapshots are not backups: they share the pool.  The off-box backup path is `zfs send` of an incremental
  to a second machine, which is a later piece, not this one.

## The provisioning script

`scripts/provision-hub-storage.sh` is deliberately boring and refuses things:

* **inspect by default** - `--inspect` is the default action; nothing is written unless `--apply` is given;
* disks are named by `/dev/disk/by-id/...`, never `sdX` (device letters change across boots and across
  kernels; a wrong letter here means wiping the wrong disk);
* it refuses the disk that hosts `/`, refuses anything with an in-use partition, and refuses a disk with
  an existing filesystem signature unless `--wipe <by-id>` names that same disk a second time;
* every step is idempotent, so a re-run after a partial install is safe rather than mysterious.
