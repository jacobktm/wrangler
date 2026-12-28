# Hub storage: where the evidence lives, and what it costs

Decided 2026-12-28 with the owner, for the hub server (Ubuntu Server on a 128GB system drive, a 1TB
application drive, and four 5TB disks to be pooled).

## Layout

| device | role | mount |
|---|---|---|
| 128GB NVMe | Ubuntu Server (LVM root) | `/` |
| 1TB (ext4, label `guitesting-app`) | **application disk** | `/srv/hub-app` |
| 4×5TB (LUKS2 per disk → ZFS raidz1, pool `tank`) | **the artifact store** | `/srv/hub-store` |

Measured on the box: `tank` ONLINE, raidz1-0 with four `hub-crypt-sd?` vdevs, 18.2TiB of pool space (about
13.6TiB usable after ZFS/raidz1 accounting), `ashift=12`, `compression=zstd`, `autotrim=off` (these are
spinning disks).

### Mounts are devices; applications are subdirectories

The two mounts above are the two devices and nothing else.  An application lives **inside** them, one
subdirectory each, and gets its own ZFS dataset on the pool:

```
/srv/hub-app/wrangler          the harness checkout this hub deploys        (a directory on the 1TB)
/srv/hub-store/wrangler        that application's store                     (dataset tank/hub/wrangler)
    runs/ jobs/ manual/ resources/ config.json
```

The parent dataset `tank/hub` (mounted at `/srv/hub-store`) holds no files of its own - it is the namespace
that makes the per-application datasets.  This is deliberate and it is what lets the box serve more than one
thing:

* **snapshots, quotas, `zfs send` and `zfs destroy` all address a dataset**, so one application's retention,
  backup or deletion never reaches another's data.  A quota on `tank/hub/wrangler` stops a runaway artifact
  writer from filling the pool for everybody;
* **the hub service's write scope is its own subdirectory** (`ReadWritePaths=/srv/hub-store/wrangler`), so a
  bug in the hub cannot write inside a neighbour's data;
* the store subdirectory is `0750`, owned by the service user - on a shared box one application's evidence is
  not another application's readable directory.

A second application is `--app-name other` on the provisioning script: `/srv/hub-app/other` and
`tank/hub/other` mounted at `/srv/hub-store/other`, snapshotted by the same timers (they snapshot **every**
dataset on the pool, which was proven by creating a throwaway `tank/hub/demo-app` and watching it get its own
snapshot before it was destroyed).

Two things are reserved by the hub and worth knowing before placing another service on this box:
**port 8080** (the hub's pages), and the fact that the hub's HTML uses root-absolute paths, so a reverse proxy
must give it its own hostname or port - mounting it under a path prefix like `/hub/` would break every link on
every page.

The store is deliberately **not nested inside** the application mount.  A ZFS dataset mounted inside another
filesystem's mount point makes boot order a question ("what if ZFS mounts before ext4?"), and a hub that comes
up with an empty directory where its store should be prints an empty results page that looks like a quiet lab -
the most convincing kind of wrong.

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

* monthly `zpool scrub` (systemd timer, `zfs-scrub-monthly.{service,timer}`, first Sunday 03:15 UTC), proven at
  install time by `systemd-analyze calendar` plus `systemctl is-active` - this script shipped a timer systemd
  refused to start twice before it learned to check its own work;
* hourly snapshots of **every dataset on the pool**, kept 48, plus daily kept 30, written by
  `/usr/local/libexec/guitesting-hub-snapshot` and driven by `guitesting-hub-snapshot-{hourly,daily}.timer`.
  Not `zfs-auto-snapshot`, and not one dataset: on a box serving several applications, a snapshot regime that
  covers only the first app looks like protection and is not;
* so a bad change or a mistaken deletion is a `zfs rollback`, or a file copy out of `.zfs/snapshot/`, per
  application, without touching anyone else's dataset;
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
