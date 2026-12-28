#!/usr/bin/env python3
"""The peer side of the Bluetooth items - verbs the harness calls over ssh on the Pi.

docs/bluetooth-peer-pi.md designed this contract: the harness must be able to SET "the device is
in range" (discoverable), SET pairability, read the link from the OTHER side (state), and undo a
bond (the second witness for `forget & reconnect`).  It is a plain script, run per ssh call - a
resident daemon would add a thing that can drift between runs for no extra witness.

The three-state grammar of the framework applies to these verbs' exits:
  adapter answers (JSON on stdout, rc=0) / adapter present but refused (rc=2 + reason) /
  nobody answers (the harness treats ssh failure as UNKNOWN, never as "no device").

Pairing without a registered agent relies on the controller's SSP capability: with NoInputNoOutput
the stack answers Just Works without confirmation, and the box (COSMIC) is the side with the agent.
If a first real pairing ever shows the Pi refusing for want of an agent, that is a finding to
record here, not a silent retry.

Self-test: ``lab-bt-peer.py selftest`` - adapter up, name is the recorded word, discover answers.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys

# bluetoothctl on Debian 13 (BlueZ 5.82) colors its output; strip before parsing.
ANSI = re.compile(r"\x1b\[[0-9;]*m")
PROP = re.compile(r"^\s*([A-Za-z][A-Za-z ]*?):\s*(.+?)\s*$")


def run(*args: str, timeout: int = 20) -> tuple[int, str]:
    try:
        proc = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "bluetoothctl timed out"
    return proc.returncode, ANSI.sub("", proc.stdout + proc.stderr)


def controller_props() -> dict:
    _, out = run("show")
    props: dict = {}
    for line in out.splitlines():
        head = re.match(r"^Controller\s+([0-9A-F:]{17})\s*(?:\((\w+)\))?", line.strip(), re.I)
        if head:
            props["address"] = head.group(1)
            continue
        m = PROP.match(line)
        if m:
            props[m.group(1).lower().replace(" ", "_")] = m.group(2)
    return props


def device_list() -> list[str]:
    _, out = run("devices")
    return re.findall(r"Device\s+([0-9A-F:]{17})", out, re.I)


def device_info(mac: str) -> dict:
    _, out = run("info", mac)
    props: dict = {}
    for line in out.splitlines():
        m = PROP.match(line)
        if m:
            key = m.group(1).lower().replace(" ", "_")
            props[key] = m.group(2)
    return props


def yes(props: dict, key: str) -> bool:
    return str(props.get(key, "")).strip().lower().startswith("yes")


def cmd_state(_: argparse.Namespace) -> int:
    c = controller_props()
    if "address" not in c:
        print(json.dumps({"error": "no controller answered bluetoothctl show"}))
        return 2
    devices = {}
    for mac in device_list():
        info = device_info(mac)
        devices[mac] = {
            "paired": yes(info, "paired"), "trusted": yes(info, "trusted"),
            "connected": yes(info, "connected"), "bonded": yes(info, "bonded"),
            "name": info.get("name") or info.get("alias"),
        }
    print(json.dumps({
        "controller": {"address": c["address"], "alias": c.get("alias"),
                       "powered": yes(c, "powered"), "discoverable": yes(c, "discoverable"),
                       "pairable": yes(c, "pairable")},
        "devices": devices,
    }, indent=2))
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    rc, out = run("discoverable-timeout", "3600")   # outlive one test item, then self-clear
    rc2, out2 = run("discoverable", args.on_off)
    print(out2.strip() or f"discoverable {args.on_off}")
    return 0 if "successful" in (out + out2).lower() or (rc == 0 and rc2 == 0) else 2


def cmd_pairable(args: argparse.Namespace) -> int:
    rc, out = run("pairable", args.on_off)
    print(out.strip() or f"pairable {args.on_off}")
    return 0 if "successful" in out.lower() or rc == 0 else 2


def cmd_remove_bond(args: argparse.Namespace) -> int:
    rc, out = run("remove", args.mac)
    print(out.strip())
    remaining = device_list()
    print(json.dumps({"removed": args.mac not in remaining, "devices_left": remaining}))
    return 0 if args.mac not in remaining else 2


def cmd_selftest(args: argparse.Namespace) -> int:
    c = controller_props()
    problems = []
    if "address" not in c:
        problems.append("no controller answered bluetoothctl show")
    else:
        if not yes(c, "powered"):
            problems.append("controller is not powered")
        if args.name and c.get("alias") != args.name:
            problems.append(f"alias is {c.get('alias')!r}, recorded word is {args.name!r}")
        _, out = run("discoverable", "on")
        back = controller_props()
        run("discoverable", "off")
        if not yes(back, "discoverable"):
            problems.append(f"discoverable on did not take: {out.strip()}")
    print(json.dumps({"ok": not problems, "controller": c, "problems": problems}, indent=2))
    return 0 if not problems else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("discover", "pairable"):
        p = sub.add_parser(name)
        p.add_argument("on_off", choices=["on", "off"])
        p.set_defaults(func=cmd_discover if name == "discover" else cmd_pairable)
    p = sub.add_parser("remove-bond"); p.add_argument("mac"); p.set_defaults(func=cmd_remove_bond)
    sub.add_parser("state").set_defaults(func=cmd_state)
    p = sub.add_parser("selftest"); p.add_argument("--name", default="qa-testing")
    p.set_defaults(func=cmd_selftest)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
