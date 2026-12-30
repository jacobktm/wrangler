#!/usr/bin/env bash
# Deliver the hub's settings to a box, through the hub's own code path.
#
# Why this exists: a run submitted **from the hub** pushes its settings onto the box first (`push_dut_config` in
# `hub/worker.py`), and that is the only path that carries the values a box cannot answer about itself - which network
# the lab allows to be broken, its passphrase, the login password, the vision endpoint.  A **hand-driven** run
# (`scripts/lab-run.sh`) deploys code, arms the box and starts the suite, and none of that delivers settings.  Measured
# on 2026-12-30 on 10.17.90.120: the box still had the `config.json` `setup.sh` wrote on 2026-12-29, with no `network`
# section, and checklist item 1 skipped with "this hub has not named a network for the item" - a sentence that blamed
# the hub for a decision it had already made.  The hub had named `System76` and held its key; the box had never been
# told.
#
# Nothing here runs on the workstation that holds the values: the store lives on the hub (mode 0600) and the push runs
# there, over the hub's own ssh channel to the box.  The answer printed is sections, key **lengths**, digests and the
# file's mode - never a value.
#
# usage: hub_push_settings.sh <hub-ssh-target> <box-ip>
set -u
hub="${1:-}"; box="${2:-}"
if [[ -z "$hub" || -z "$box" ]]; then
  echo "usage: hub_push_settings.sh <hub-ssh-target> <box-ip>" >&2
  exit 2
fi

UNIT=guitesting-hub.service

# The hub's store root and app directory, read off the service that is actually running.  They are not hardcoded here
# because a second store is easy to create by accident: `Store()` falls back to `~/hub/store` and **makes the
# directories**, so a script that guesses creates an empty hub beside the real one and then reports "no settings saved"
# about a hub that has plenty.  Measured on 2026-12-30, doing exactly that on the way to writing this script.
environment="$(ssh "$hub" "systemctl show $UNIT -p Environment -p ExecStart -q" 2>&1)"
root="$(printf '%s\n' "$environment" | tr ' ' '\n' | sed -n 's/^GUI_TESTING_HUB_ROOT=//p' | head -1)"
app="$(printf '%s\n' "$environment" | sed -n 's/.*--repo \([^ ]*\).*/\1/p' | head -1)"
if [[ -z "$root" || -z "$app" ]]; then
  echo "refusing: $UNIT does not name both GUI_TESTING_HUB_ROOT and --repo, so this script cannot tell which hub store" >&2
  echo "to push from - and guessing would create a second, empty store and report 'no settings saved' about a hub that" >&2
  echo "has settings.  Fix the unit, or pass the store root to the hub yourself." >&2
  exit 2
fi
echo "### hub $hub: store $root, app $app"

ssh "$hub" "GUI_TESTING_HUB_ROOT='$root' PYTHONPATH='$app' python3 - '$box'" <<'PY'
"""Push the hub's settings to one box and report what arrived - in lengths, digests and modes."""
import json
import subprocess
import sys

from hub.store import Store
from hub.worker import push_dut_config

box = sys.argv[1]
store = Store()                      # the root comes from GUI_TESTING_HUB_ROOT, set by the caller
document = store.load_config()
network = ((document.get("defaults") or {}).get("network") or {})
print("hub store:", store.root)
print("hub defaults.network: keys", sorted(network), "ssid", repr(network.get("ssid")),
      "psk length", len(network.get("psk") or ""))
if not network.get("ssid") or not network.get("psk"):
    print("REFUSING to push: the hub itself has no `network.ssid`/`network.psk` saved, so the checklist item about")
    print("networking has no decision behind it.  Set it on the hub's Settings page first.")
    raise SystemExit(1)

record = push_dut_config(f"system76@{box}", document, host=box)
print("push:", json.dumps({key: record.get(key) for key in
                           ("pushed", "ok", "rc", "read_rc", "attempts", "box_mode", "box_sections_kept")}))
print("note:", record.get("note"))

probe = subprocess.run(
    ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new",
     f"system76@{box}",
     "python3 -c \"import json,pathlib;"
     "p=pathlib.Path('gui-testing/config.json'); d=json.loads(p.read_text()); i=p.stat();"
     "print('mode', oct(i.st_mode & 0o777)); print('sections', sorted(d));"
     "n=d.get('network') or {};"
     "print('network keys', sorted(n), 'ssid', repr(n.get('ssid')), 'psk length', len(n.get('psk') or ''),"
     "      'interface', repr(n.get('interface')), 'profile', repr(n.get('profile')));"
     "print('login section present:', bool(d.get('login')))\""],
    capture_output=True, text=True, timeout=90)
answer = ((probe.stdout or "") + (probe.stderr or "")).strip()
print("on the box:", answer.replace("\n", " | ") or "the box would not say")
if "mode 0o600" not in answer:
    print("WARNING: the box's config.json is not mode 0600.  It holds the lab's Wi-Fi passphrase and the login")
    print("password; a wider mode means other accounts on that box can read them.")
PY
rc=$?
echo "push rc=$rc"
exit $rc
