"""Command-line pieces of the hub that are not the server.

    python3 -m hub.cli collect          <user@host> <run_id>   pull one bundle a hand-run already produced
    python3 -m hub.cli seed-resources                          copy the repo's assets into the store for /resources
    python3 -m hub.cli identify         <user@host>            ask one box what machine it is
    python3 -m hub.cli migrate-boxes                           carry an older store's box list into the registry

`hub` is a package with no `__main__`, so the module has to be named: `-m hub collect` fails with "hub is a
package and cannot be directly executed", which is what an earlier version of this docstring claimed.

Both matter for the same reason: a run that lives only on a lab box is evidence nobody reviews.  `collect`
works for runs started by `scripts/lab-run.sh` directly (the way I usually work) as well as runs the hub
started itself.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from hub import vocabulary as words
from hub.store import MACHINE_FACTS_COMMAND, MACHINE_KEYS, Store, parse_apt_policy, version_evidence_text
from hub.worker import SSH_OPTIONS, machine_facts, version_evidence

ASSET_SOURCES = ("assets",)


def collect(store: Store, target: str, run_id: str, *, log_name: str | None = None) -> dict:
    host = target.split("@")[-1]
    user = target.split("@")[0] if "@" in target else "system76"
    dest = store.run_dir(host, run_id) / "bundle"
    dest.mkdir(parents=True, exist_ok=True)
    pulled = subprocess.run(["rsync", "-a", "-c", "--info=stats1",
                             f"{target}:gui-testing/artifacts/{run_id}/", str(dest) + "/"],
                            capture_output=True, text=True)
    if log_name:
        subprocess.run(["rsync", "-a", "-c", f"{target}:logs/{log_name}.log", str(dest) / "run.log"],
                       capture_output=True, text=True)
    manifest = store.read_manifest(host, run_id) or {}
    # The suite is read from the bundle before the versions are asked, because the question should match the run:
    # a hand-run `cosmic-settings` bundle gets `apt-cache policy cosmic-settings cosmic-settings-daemon`, not the
    # hub's whole COSMIC-plus-power list.  An unknown suite asks the general list rather than a guessed one.
    from hub import builds
    suite = str((manifest.get("metadata") or {}).get("suite") or "")
    packages = builds.collect_packages(suite)
    raw, parsed = version_evidence(host, user, packages=packages)
    (store.run_dir(host, run_id) / "versions.txt").write_text(raw, encoding="utf-8")
    identity_raw, identity = machine_facts(host, user)
    store.save_machine(host, {"host": host, **identity, "command": MACHINE_FACTS_COMMAND,
                              "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    meta = {"run_id": run_id, "host": host, "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "run_status": manifest.get("status"),
            "summary": manifest.get("summary") or {}, "selection": (manifest.get("metadata") or {}).get("args"),
            "suite": (manifest.get("metadata") or {}).get("suite"),
            "versions": parsed, "versions_raw": raw,
            "versions_command": version_evidence_text(packages) if packages else version_evidence_text(),
            "machine": identity, "machine_raw": identity_raw, "machine_command": MACHINE_FACTS_COMMAND,
            "rsync_rc": pulled.returncode, "rsync_tail": pulled.stdout[-400:]}
    store.save_run(host, run_id, meta)
    return meta


def identify(store: Store, target: str) -> dict[str, Any]:
    """Ask one box what machine it is, and record the answer under its address.

    The store's run rows show a model only when some run asked for it, so a store with runs from before this was
    asked would otherwise keep labelling boxes by cable.  This asks without running a suite.  The answer is kept
    with the time it was asked, because a lab box gets replaced and an undated machine fact becomes a claim.
    """
    host = target.split("@")[-1]
    user = target.split("@")[0] if "@" in target else "system76"
    raw, parsed = machine_facts(host, user)
    record = {"host": host, **parsed, "command": MACHINE_FACTS_COMMAND,
              "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if not raw.strip():
        record["_unreadable"] = "the box gave no answer at all, so nothing is known about what it is"
    store.save_machine(host, record)
    return record


def seed_resources(store: Store, repo: Path) -> list[str]:
    """Copy the repo's assets into the store.  The repo copy is the seed (design: cache -> hub -> repo ->
    synthesized), so the hub's copy and the tree's copy start from the same bytes and then diverge openly."""
    copied: list[str] = []
    for name in ASSET_SOURCES:
        source = repo / name
        if not source.is_dir():
            continue
        for path in sorted(source.iterdir()):
            if path.is_file():
                shutil.copy2(path, store.resource_dir() / path.name)
                copied.append(path.name)
    return copied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m hub")
    parser.add_argument("--root", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    collect_parser = sub.add_parser("collect", help="pull one run's bundle into the store")
    collect_parser.add_argument("target", help="user@host")
    collect_parser.add_argument("run_id")
    collect_parser.add_argument("--log", default=None, help="box-side log name to collect with the bundle")

    sub.add_parser("seed-resources", help="copy repo assets into the store's resources")

    sub.add_parser("migrate-boxes", help="give the addresses an older store knew a registry row, marked not checked")

    identify_parser = sub.add_parser("identify", help="ask one box what machine it is, and record the answer")
    identify_parser.add_argument("target", help="user@host")

    args = parser.parse_args(argv)
    store = Store(args.root)
    repo = Path(__file__).resolve().parent.parent

    if args.command == "identify":
        record = identify(store, args.target)
        facts = ", ".join(f"{key}={record[key]}" for key in MACHINE_KEYS if record.get(key))
        print(f"{args.target}: {facts or 'the box said nothing'}")
        print(f"record: {store.machine_path(record['host'])}")
        return 0 if any(record.get(key) for key in MACHINE_KEYS) else 1
    if args.command == "collect":
        meta = collect(store, args.target, args.run_id, log_name=args.log)
        print(f"collected {args.run_id} from {args.target}: status {meta['run_status']}, "
              f"summary {meta['summary']}, rsync rc={meta['rsync_rc']}")
        print(f"store: {store.run_dir(meta['host'], args.run_id)}")
        if not meta["versions"]:
            print("no version evidence parsed - the box answered something unexpected to "
                  f"{version_evidence_text()}", file=sys.stderr)
        return 0 if meta["rsync_rc"] == 0 else 1
    if args.command == "migrate-boxes":
        from hub import boxes as box_records
        outcome = box_records.migrate_boxes(store)
        print(f"registry rows written: {', '.join(outcome['written']) or '(none)'}")
        if outcome["kept"]:
            print(f"rows already present, left alone: {', '.join(outcome['kept'])}")
        if not outcome["written"] and not outcome["kept"]:
            print(outcome["reason"])
        for host in outcome["written"]:
            print(f"{host}: state {words.BOX_UNCHECKED}, user assumed ({box_records.DEFAULT_USER}); the hub has not "
                  "asked this machine anything.  `python3 -m hub.cli identify <address>` or a retry from the box page "
                  "is what makes a version resolvable for it.")
        return 0

    copied = seed_resources(store, repo)
    print(f"seeded {len(copied)} resource(s) into {store.resource_dir()}: {', '.join(copied) or '(none)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
