"""Wi-Fi as the harness meets it: read NetworkManager, and never leave a box unreachable.

This is the state half of the checklist's first line - ``Able to disconnect from and connect to a network.``  The
aiming and clicking live in the workflow; what lives here is the box's own account of its networking, the refusal
that has to happen before anything is disconnected, and the way back in.

Measured on 10.17.91.235 (26.04, ``oryp14``) and 10.17.90.120 (24.04, ``bonw16``) on 2026-12-29, and every rule
below comes from one of those measurements:

* **Both boxes' only uplink is Wi-Fi.**  ``ip route show default`` says ``dev wlp192s0`` / ``dev wlp131s0f0``, and
  both ethernet devices read ``unavailable`` in ``nmcli device``.  The hub reaches them the same way.  So
  disconnecting the active network is not a local experiment: it takes the hub's watcher, its collect and its next
  ssh away.  What does *not* die is the run itself - ``scripts/lab-run.sh`` launches the driver under
  ``nohup setsid`` and every witness here runs on the box - which is why this item is automatable at all.
* **The list moves.**  The same box's scan returned 11 BSSIDs on one call and 8 on the next, with the lab's own
  SSID appearing **twice** (signal 100 not-in-use, signal 75 marked ``*``), sorted by signal.  A row named
  ``System76`` is therefore not one address, and a point read from one frame is stale by the time OCR has finished
  with it.  Nothing in this module clicks; the workflow re-reads before every aim.
* **The harness is not allowed to write, and the desktop is.**  ``nmcli general permissions`` answers
  ``settings.modify.system auth`` and ``enable-disable-wifi no`` - identically in a plain ssh session and in one
  with the desktop's session bus in the environment - while ``settings.modify.own`` is ``yes`` when inactive.
  ``pkaction`` gives ``settings.modify.system`` ``auth_admin_keep`` at every level.  The GUI is never prompted
  because it is the active local seat; an ssh-driven process is not.  That is why forgetting happens in the GUI
  (the claim being tested) and the repair happens through the run's own root grant.
* **Forgetting deletes the secret with the profile.**  While it existed, the lab's profile read
  ``802-11-wireless-security.psk-flags: 0 (none)``: the key lived in that file and nowhere else.  So a rejoin
  cannot be done from what the box still has, and the password has to come from the hub's settings.

One rule holds all of this together: **the harness may use root only to put networking back.**  There is no
privileged "delete this profile" verb, because deleting is the checkbox's action and belongs to the GUI under
test.  Root is the rescue, never the claim.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from typing import Any

from harness.config.config import network_config, settings_provenance
from harness.cosmic.launch import USER_MANAGER_PREFIX
from harness.cosmic.reach import (ALLOW_WLAN_ONLY, PROVE_KEY, credential_verdict,
                           may_cut_the_only_uplink,
                           single_route_needs_backup)
from harness.cosmic.reach import reachability as reach_state
from harness.cosmic.state import run_witness
from harness.reboot.helper import (priv_network_backup, priv_network_backups, priv_network_check,
                           priv_network_compare_key,
                           priv_network_rejoin, priv_network_restore)

__all__ = ["configured_network", "visible", "device_states", "uplink", "saved_profiles", "permissions",
           "caller_permissions", "parse_permissions", "DEACTIVATE_PERMISSION",
           "rejoin_paths", "detached", "guard", "rejoin", "wait_until_connected", "current_network",
           "ensure_expected_network", "state_witnesses",
           "same_name", "row_match_kind", "row_reads_as", "split_scan_line", "parse_default_route",
           "deactivation_events", "parse_journal_deactivations", "DEACTIVATION_REQUEST", "REQUEST_REFUSED"]

#: The scan, machine-readable.  `-t` separates fields with `:` and an SSID may contain one, so a line with the
#: wrong number of fields is reported as unnameable rather than guessed at: a network this harness cannot name is
#: a gap it states, never a network it silently drops.
SCAN_FIELDS = ("SSID", "SIGNAL", "IN-USE", "SECURITY")
#: How long a rejoin is given before the harness says the box is not back.  Longer than an association and a DHCP
#: lease (measured: a lab Wi-Fi join settles in a few seconds), shorter than the hub's ssh patience.
REJOIN_BUDGET_S = 90.0
POLL_S = 2.0

#: The witnesses a networking item records before and after an action.  Each is read-only, and the point of
#: keeping them as a tuple is that a run's bundle then shows the same three questions every time, so "it did not
#: come back" and "it came back on a different interface" are distinguishable after the fact.
STATE_WITNESSES = ("nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev",
                   "nmcli -t -f NAME,TYPE,DEVICE connection show --active",
                   "ip route show default")


def configured_network() -> dict[str, str]:
    """What the hub named for this box: ``ssid``, ``psk`` and optionally ``interface``; ``{}`` if unnamed."""
    return network_config()


def visible(*, device: str = "", timeout: float = 30.0) -> dict[str, Any]:
    """The networks this box can see right now, in the order NetworkManager lists them.

    The order is part of the answer: NM sorts by signal, and the signal changes, so the same call twice can
    return the same names at different positions.  Callers that aim at a row must use a fresh call - and a fresh
    screen - rather than a position remembered from this one.
    """
    target = f" ifname {device}" if device else ""
    answer = run_witness(f"nmcli -t -f {','.join(SCAN_FIELDS)} dev wifi list{target}", timeout=timeout)
    rows, unnameable = [], []
    for line in (answer.get("stdout") or "").splitlines():
        fields = line.split(":")
        if len(fields) != len(SCAN_FIELDS):
            if line.strip():
                unnameable.append(line)
            continue
        ssid, signal, in_use, security = (value.strip() for value in fields)
        if not ssid:
            unnameable.append(f"{line}  (empty SSID: a hidden network)")
            continue
        rows.append({"ssid": ssid, "signal": signal, "in_use": in_use == "*", "security": security})
    report: dict[str, Any] = {"networks": rows, "unnameable": unnameable,
                              "in_use": [row["ssid"] for row in rows if row["in_use"]]}
    if answer.get("returncode"):
        report["note"] = f"nmcli rc={answer['returncode']}: {answer.get('answer')}"
    return report


def scan_ssids(*, device: str = "", timeout: float = 30.0) -> list[str]:
    """The names on this box's air right now, as NetworkManager spells them.

    A page-level check needs neighbours it can **name**, and only the box can supply those: the card's own rows are
    OCR, so comparing a possibly-split row against other possibly-split rows can only find a split when both halves
    happen to be read the same way.  Measured on 2026-12-30 - the lab's card holds `System76` next to
    `TestNetFront`, and a `Connect` aimed at the first joined the second.  `network.name_spill` asks this list
    whether a row's leftover words begin some other real name.

    An empty answer means the box would not say, and the caller must treat that as "no evidence", not as "no
    neighbours": a scan that failed is not a clean page.
    """
    return [row["ssid"] for row in visible(device=device, timeout=timeout)["networks"]]


def device_states(*, timeout: float = 20.0) -> list[dict[str, str]]:
    """Every device NetworkManager knows, with its state and the connection holding it."""
    answer = run_witness("nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev", timeout=timeout)
    rows = []
    for line in (answer.get("stdout") or "").splitlines():
        fields = [value.strip() for value in line.split(":")]
        if len(fields) == 4:
            rows.append({"device": fields[0], "type": fields[1], "state": fields[2], "connection": fields[3]})
    return rows


def wifi_devices() -> list[str]:
    """The radios on this box.  More than one and no name in settings is a refusal, not a coin toss."""
    return [row["device"] for row in device_states() if row["type"] == "wifi"]


def current_network(expected: str, *, device: str = "", timeout: float = 20.0) -> dict[str, Any]:
    """Which network this box is on, in NetworkManager's own words, and whether that is the one `expected` names.

    Written because of what happened on 10.17.91.235 (26.04) on 2026-12-30: the visible list **reordered between the
    read that aimed a click and the click itself**, and the box joined a different network - one of several in this lab
    that share a password.  Joining one of those is still evidence that connecting works, so this function exists to
    report that plainly and to let the run fix it, not to call it a product fault.

    A connection **id** and an SSID are different things, so both are read: `device_states()` says which profile holds
    the radio, and that profile's own `802-11-wireless.ssid` says which network it is for - a profile saved under a name
    of its own is not "the wrong network".  `nmcli` is also asked directly which access point is active, as a second
    reading.  If none of them resolves, `on_expected` is **None**: unknown, not a mismatch, and the readings are kept so
    the next person can see why.
    """
    rows = device_states(timeout=timeout)
    ready = [row for row in rows if row["type"] == "wifi" and row["state"] == "connected"
             and (not device or row["device"] == device)]
    held = ready[0]["connection"] if ready else ""

    #: The SSID the holding profile is actually for.  Quoted because the name came from another program.
    profile_ssid = ""
    profile_answer: dict[str, Any] = {"skipped": "no connected device"}
    if held:
        profile_answer = run_witness(f"nmcli -t -f 802-11-wireless.ssid connection show {shlex.quote(held)}",
                                     timeout=timeout)
        for line in (profile_answer.get("stdout") or "").splitlines():
            _, _, value = line.partition(":")
            profile_ssid = value.strip()
            break

    active = run_witness("nmcli -t -f active,ssid dev wifi", timeout=timeout)
    seen = [line.split(":", 1)[1].strip() for line in (active.get("stdout") or "").splitlines()
            if line.startswith("yes:")]

    readings = [value for value in (profile_ssid, *seen) if value]
    on_expected: bool | None = None
    if readings:
        on_expected = expected in readings
    return {"connected": bool(ready), "connection": held, "profile_ssid": profile_ssid,
            "active_ssids": seen, "expected": expected, "on_expected": on_expected,
            "note": ("" if on_expected else
                     (f"this box is on {seen[0]!r}, not {expected!r}" if on_expected is False and seen else
                      f"nothing on this box says which network it is on, so whether it is {expected!r} is unknown"))}


def uplink(*, timeout: float = 15.0) -> dict[str, str]:
    """Where this box's default route goes: the interface, and the gateway.

    This is the "do not cut your own wire" measurement.  A second default route (a cable, a second radio) is what
    makes a Wi-Fi flap safe to drive from the hub, and its presence or absence is read here rather than assumed
    from what the lab looked like yesterday.
    """
    answer = run_witness("ip route show default", timeout=timeout)
    routes = []
    for line in (answer.get("stdout") or "").splitlines():
        parts = line.split()
        if parts and parts[0] == "default":
            routes.append({"via": parts[2] if len(parts) > 2 and parts[1] == "via" else "",
                           "interface": parts[parts.index("dev") + 1] if "dev" in parts else ""})
    return {"routes": routes, "interfaces": [route["interface"] for route in routes if route["interface"]]}


def saved_profiles(*, timeout: float = 20.0) -> list[str]:
    """The connection profiles this box would reconnect to on its own.  A forget test's "before" picture."""
    answer = run_witness("nmcli -t -f NAME,TYPE connection show", timeout=timeout)
    return [line.split(":")[0].strip() for line in (answer.get("stdout") or "").splitlines()
            if line.split(":")[0].strip()]


def profile_exists(name: str, *, timeout: float = 20.0) -> bool:
    """Whether a named profile is still saved - the witness that a forget happened, and that a rejoin restored it."""
    return name in saved_profiles(timeout=timeout)


def permissions(*, timeout: float = 20.0) -> dict[str, str]:
    """NetworkManager's own answer about what this caller may do, action by action.

    Worth more than reasoning about polkit: it is the daemon's view of the caller that is about to act, measured
    in the same environment the action will run in.
    """
    answer = run_witness("nmcli general permissions", timeout=timeout)
    found = {}
    for line in (answer.get("stdout") or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].startswith("org.freedesktop."):
            found[parts[0]] = parts[1]
    return found


def unprivileged_write() -> tuple[bool, str]:
    """May this caller change networking itself?  True only when NetworkManager says `yes`."""
    answer = permissions()
    for action in ("org.freedesktop.NetworkManager.settings.modify.system",
                   "org.freedesktop.NetworkManager.network-control"):
        if answer.get(action) == "yes":
            return True, f"{action}=yes"
    return False, ("; ".join(f"{action}={answer.get(action, 'not reported')}"
                             for action in ("org.freedesktop.NetworkManager.settings.modify.system",
                                           "org.freedesktop.NetworkManager.network-control"))
                   or "nmcli reported no permissions")


def detached() -> dict[str, Any]:
    """Is this process cut loose from the ssh session, so losing Wi-Fi costs it nothing?

    Measured rather than assumed: ``scripts/lab-run.sh`` starts the driver with ``nohup setsid``, so a real run has
    no controlling terminal.  A probe typed into an ssh shell does have one, and for that process forgetting the
    active network means losing the shell it is being typed in.  The answer decides whether the destructive half
    of the item is allowed at all.
    """
    try:
        os.open("/dev/tty", os.O_RDONLY | os.O_NONBLOCK)
        controlling = True
    except OSError:
        controlling = False
    try:
        leader = os.getsid(0) == os.getpid()
    except OSError:
        leader = False
    return {"detached": not controlling, "controlling_terminal": controlling, "session_leader": leader,
            "how": "opening /dev/tty" if not controlling else "a controlling terminal answers, so this "
                                                             "process dies with its ssh session"}


def backup_profile_name(ssid: str = "") -> str:
    """Which saved connection a forget would delete: the hub's `network.profile`, else the network's name.

    A profile's name and its SSID are usually the same word, and on both lab boxes they were; but the copy that
    matters is the **profile**, and a connection can be saved under a name of its own.  Asking the hub rather than
    guessing from the SSID keeps this a setting and not an assumption.
    """
    return str(configured_network().get("profile") or ssid or "")


#: What NetworkManager prints instead of a secret it will not hand to this caller.  Both spellings have been seen.
HIDDEN_PLACEHOLDERS = ("<hidden>", "--", "")


def credential_answer(profile: str, psk: str, *, timeout: float = 30.0) -> dict[str, Any]:
    """Ask this box whether its own saved profile uses the password in the settings.

    The question is asked of the root helper, for two reasons measured on 2026-12-30.  A system profile's secret is
    readable only to root: as the test user, nmcli answers the literal `<hidden>`, and a script that measured that
    eight-character word as a passphrase invented a key this lab never had.  And the answer is not something to carry
    around: the helper compares the two passwords where both are readable and sends back a sentence about lengths, so
    no secret and no digest of one reaches a hub, a bundle or a log.

    Three answers, kept separate on purpose - `matches`, `differs`, `unknown`.  A profile that differs may simply be
    stale, and a profile nobody can read says nothing at all; either way the settings' password has then not been
    *proven*, which is a different claim from it being wrong.
    """
    if not profile or not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$", profile):
        return {"matches": False, "readable": False, "answer": "",
                "note": f"{profile!r} is not a profile name this harness will ask about"}
    rc, output = priv_network_compare_key(profile, psk)
    answer = (output or "").strip()
    if rc == 0:
        return {"matches": True, "readable": True, "answer": answer[:300], "note": ""}
    if rc == 3:
        return {"matches": False, "readable": True, "answer": answer[:300], "note": ""}
    return {"matches": False, "readable": False, "answer": answer[:300],
            "note": answer[:300] or f"the helper answered rc={rc} and said nothing"}


def prove_credentials(ssid: str = "", psk: str = "", device: str = "") -> dict[str, Any]:
    """Prove the settings' password on this box the only way that means anything: try it.

    Written after the opposite mistake.  Comparing the hub's password with the secret in a box's saved profile found
    they differed, and that was treated as the password being wrong - on a box where the very same password had just
    activated the interface.  A saved profile is not an oracle: it can be stale.  What settles the question is a
    connect, and a connect is safe to attempt **while the box is already connected** to that network: a wrong key
    fails and leaves the existing connection alone.  Measured 2026-12-30 on 10.17.90.120:

        $ nmcli --ask device wifi connect System76      # the settings' password on stdin
        Device 'wlp131s0f0' successfully activated with '83344eb9-…'.

    The key goes to the helper as one stdin line, never as an argument, exactly as on the rejoin rungs.
    """
    settings = configured_network()
    ssid = ssid or settings.get("ssid", "")
    psk = psk or settings.get("psk", "")
    device = device or settings.get("interface", "")
    if not ssid or not psk:
        return {"proven": False, "attempted": False,
                "note": "the settings name no password (`network.psk`), so there is nothing to prove"}
    before = wait_until_connected(device=device, timeout=5.0)
    rc, output = priv_network_rejoin(ssid, psk, device=device)
    after = wait_until_connected(device=device, timeout=25.0)
    proven = rc == 0 and after["connected"]
    return {"proven": proven, "attempted": True, "rc": rc, "answer": (output or "")[:200],
            "was_connected": before["connected"], "connected_after": after["connected"],
            "note": ("the access point took the settings' password" if proven else
                     f"the connect with the settings' password failed (rc={rc}): the key is wrong for this access "
                     "point, or the network is not reachable right now")}


def credential_state(ssid: str = "", psk: str = "") -> dict[str, Any]:
    """Can this box be rejoined with the password in the settings?  Asked of the box, before anything is deleted.

    A wrong key is invisible until the join that needs it - by which time the profile that held the right one has been
    forgotten - so the box is asked first.  Nothing about the product is claimed here: this is a statement about the
    settings and this access point.
    """
    settings = configured_network()
    ssid = ssid or settings.get("ssid", "")
    psk = psk or settings.get("psk", "")
    profile = backup_profile_name(ssid) or ssid
    answer = credential_answer(profile, psk)
    return {"profile": profile, "matches": answer["matches"], "readable": answer["readable"],
            "answer": answer["answer"], "note": answer["note"], "held_length": len(psk)}


def backup_state(profile: str = "") -> dict[str, Any]:
    """Whether the profile that a forget would delete is safely copied somewhere a forget cannot reach.

    This is the rung the 2026-12-29 incident proved was missing.  Forgetting a network deletes the profile that holds
    its passphrase, and on a single-route box every other way back (ssh, the helper's `rejoin`, this harness) needs the
    network that just went away.  A saved keyfile is the one recovery that does not: `nmcli connection load` puts the
    profile back with its secret inside it, and `nmcli connection up` reconnects with a key the harness never had to
    hold - which also survives the other failure mode, the hub holding a key this access point does not accept.

    The answer is the helper's own listing, not a hope: it names the file, its size and its mode.  Contents are never
    read here, because they are the passphrase.
    """
    rc, output = priv_network_backups()
    listed = [line.split()[0] for line in (output or "").splitlines() if line.strip()]
    wanted = f"{profile}.keyfile" if profile else ""
    return {"rc": rc, "listed": listed, "has": bool(wanted) and wanted in listed, "wanted": wanted,
            "answer": (output or f"helper show rc={rc}")[:400]}


def back_up(profile: str) -> dict[str, Any]:
    """Ask the helper to copy a profile aside, and confirm from its listing that the copy exists.

    Called before the first click of a destructive network item: a profile can only be saved while it still exists.
    The witness is the listing afterwards, not the copy command's good humour.
    """
    rc, output = priv_network_backup(profile)
    after = backup_state(profile)
    #: The copy command's sentence and the listing's answer are different things, and the first is the one that names
    #: where the copy came from - the profile's file, or NetworkManager's own settings.  Spreading `after` over a key
    #: called `answer` erased it, which is how a run loses the line that explains what it saved.
    return {"requested": rc == 0, "copy_answer": (output or f"helper backup rc={rc}")[:300], **after}


def rejoin_paths() -> dict[str, Any]:
    """Every way back in that this box offers right now, each with the evidence for it.

    Asked **before** anything is disconnected.  The two paths are tried in this order by :func:`rejoin`:

    1. ``nmcli`` as the test user - available only if NetworkManager itself says so (:func:`unprivileged_write`);
    2. the run's own root grant, through the harness helper's ``network`` verb, whose ``check`` action proves the
       sudoers rule works and prints the command it would run, touching nothing.

    Anything else - a reboot, waiting for the person who owns the box - is not a path, and saying so is the point
    of returning ``ok: False``: the item is then refused, and the box stays reachable.
    """
    allowed, why = unprivileged_write()
    check_rc, check_out = priv_network_check()
    helper_ok = check_rc == 0
    backups = priv_network_backups()
    paths = [{"how": "nmcli as the test user", "ok": allowed, "evidence": why},
             {"how": "the harness helper, through the run's sudoers grant", "ok": helper_ok,
              "evidence": check_out or f"helper check rc={check_rc}"},
             {"how": "the saved profile copy: load it back, or rebuild the profile from it", "ok": False,
              "proven": False,
              "evidence": f"backups on this box: {(backups[1] or '').strip()[:200] or 'none'}; taking the copy and "
                          "rebuilding a profile from it were both measured on 10.17.90.120 on 2026-12-30 (299 bytes "
                          "written at 0600 from NetworkManager's own settings, because that box keeps no profile "
                          "file - the profile lives in /etc/netplan/90-NM-83344eb9-….yaml - and a throwaway profile "
                          "rebuilt from those settings activated successfully).  What has not been measured is using "
                          "it after a real forget, so this rung is listed and never counted as a way back by itself"}]
    return {"ok": any(path["ok"] for path in paths), "paths": paths,
            "note": "" if any(path["ok"] for path in paths) else
            "no way back in on this box: the run is not armed (no sudoers grant), and NetworkManager refuses this "
            "caller's writes, so the network item must be refused before anything is disconnected"}


def active_now(ssid: str = "") -> list[str]:
    """The connection(s) holding a connected Wi-Fi device right now."""
    active = [row["connection"] for row in device_states() if row["state"] == "connected" and row["type"] == "wifi"]
    return [name for name in active if not ssid or name == ssid] or active


def guard(ssid: str = "", psk: str = "", device: str = "", *, destructive: bool = True) -> dict[str, Any]:
    """Refuse first: everything that must be true before this box may be disconnected from anything.

    Each reason is a measurement or an absent setting, never a guess about the lab:

    * no network named, or named without a password: the hub has not said which network this item may break, and
      a name without a key is a one-way door (forgetting deletes the profile that held the key);
    * more than one radio and no interface named: refusing to act on a device it cannot name;
    * the name is not in this box's scan right now: there is nothing to connect to, which is stated as the box's
      current state, not as a fault;
    * the target is the active uplink **and** this process can be killed by losing it: the run would end halfway
      through, with the box unreachable;
    * the radio is the box's **only** route: a process that survives losing Wi-Fi is still a process on a machine
      nobody can reach.  Measured 2026-12-29 on 10.17.91.235, which went dark exactly this way;
    * no rejoin path: the hardest one, and the reason this function is called before the first click.
    """
    settings = configured_network()
    ssid = ssid or settings.get("ssid", "")
    psk = psk or settings.get("psk", "")
    device = device or settings.get("interface", "")
    reasons: list[str] = []
    notes: list[str] = []
    if not ssid:
        #: Two different empties, and the reader needs to know which one to go and fix: the hub may never have named a
        #: network, or the hub may have named one and this box was never handed it.  Measured on 2026-12-30, the second
        #: case: 10.17.90.120 was running under a `config.json` from `setup.sh`, and the skip said the hub had named
        #: nothing when the hub had named `System76` two days earlier.
        provenance = settings_provenance()
        reasons.append("no network is named for this item (`network.ssid` is empty in the settings this run read: "
                       f"{provenance.get('path')}, exists={provenance.get('exists')}, "
                       f"mode={provenance.get('mode') or 'unknown'}, modified={provenance.get('modified') or 'unknown'}, "
                       f"sections={provenance.get('sections')}), so nothing here can be evidence about connecting to "
                       "one" + ("" if provenance.get("exists") else
                                "; and this box has no settings file at all, so a hub that has named one has never "
                                "delivered it (scripts/hub_push_settings.sh)")
                       + ("; this box's settings file predates or omits the hub's network section, which a hand-driven "
                          "run never pushes - see scripts/hub_push_settings.sh"
                          if provenance.get("exists") and "network" not in (provenance.get("sections") or []) else ""))
    if ssid and not psk:
        reasons.append("the network is named but its password is not (`network.psk` is empty): forgetting a "
                       "network deletes the profile that held the key, so there is no way back in")
    radios = wifi_devices()
    if not device and len(radios) != 1:
        reasons.append(f"this box has {len(radios)} Wi-Fi device(s) ({', '.join(radios) or 'none'}) and no "
                       f"interface is named in settings, so a click could land on the wrong radio")
    if device and device not in radios:
        reasons.append(f"{device!r} is not a Wi-Fi device on this box (NetworkManager lists "
                       f"{', '.join(radios) or 'none'})")
    seen = visible(device=device)
    if ssid and ssid not in [row["ssid"] for row in seen["networks"]]:
        reasons.append(f"{ssid!r} is not in this box's scan at this moment, so there is nothing to connect to; "
                       f"the scan sees {', '.join(row['ssid'] for row in seen['networks']) or 'nothing'}")
    reach = reach_state()
    allowed = os.environ.get(ALLOW_WLAN_ONLY, "").strip().lower() in ("1", "true", "yes")
    may, why = may_cut_the_only_uplink(active=active_now(ssid), others=reach["others"],
                                       destructive=destructive, allowed=allowed)
    if not may:
        reasons.append(why)
    #: Is the password in the settings the one this access point takes?  A saved profile is not an oracle: the lab's
    #: own notes about "different keys" were two mis-readings of `nmcli` text, and the same box's profile, read as
    #: root, holds the same 10-character password as the hub's settings.  So the box is asked, a placeholder counts as
    #: no answer, and what makes an unproven password survivable is the copy taken before the forget.
    credentials = credential_state(ssid, psk)
    if destructive and ssid and not credentials["matches"] and os.environ.get(PROVE_KEY, "") == "1":
        #: Not known yet, so prove it the only way that means anything: try it, on a box already on that network,
        #: where a wrong key can only fail.
        proof = prove_credentials(ssid, psk, device)
        credentials["proven"] = proof["proven"]
        credentials["proof"] = proof
    else:
        credentials.setdefault("proven", None)
    #: A single-route box may still be asked, but only with the profile saved aside first - the rung that does not
    #: depend on ssh, on the desktop, or on the hub holding the right key.
    saved = backup_state(backup_profile_name(ssid))
    needed, why = single_route_needs_backup(allowed=allowed, wlan_only=reach.get("wlan_only", False),
                                            has_backup=saved["has"])
    if destructive and allowed and reach.get("wlan_only") and not needed:
        reasons.append(why)
    #: The credential verdict is asked after the backup listing on purpose: whether an unproven password is a note or
    #: a refusal depends on whether a way back exists that does not use that password.
    level, key_why = credential_verdict(credentials["matches"], credentials["readable"], credentials.get("proven"),
                                        saved["has"])
    credentials["verdict"] = level
    #: The box's own sentence travels with the verdict.  Every wrong thing said about this lab's network key came
    #: from a person reading a tool's output instead of keeping the tool's answer, so the answer is carried verbatim
    #: into the bundle next to the conclusion drawn from it.
    said = f"  (the box said: {credentials['answer']})" if credentials.get("answer") else ""
    if destructive and ssid and level == "refuse":
        reasons.append(f"the settings' password cannot be relied on for {ssid!r} on this box: {key_why}{said}")
    elif destructive and ssid and level == "note":
        notes.append(f"{key_why}{said}")
    paths = rejoin_paths()
    if destructive and not paths["ok"]:
        reasons.append(paths["note"])
    active = [row["connection"] for row in device_states() if row["state"] == "connected" and row["type"] == "wifi"]
    on_uplink = bool(active) and (ssid in active or active[0] in (ssid, ""))
    if destructive and on_uplink and not detached()["detached"]:
        reasons.append(f"{ssid!r} is the network this box is connected to ({', '.join(active)}), and this process "
                       f"has a controlling terminal, so disconnecting it would end the run in the middle and "
                       f"leave the box unreachable to the hub")
    return {"ok": not reasons, "reasons": reasons, "ssid": ssid, "device": device or (radios[0] if len(radios) == 1
                                                                                     else ""),
            "radios": radios, "scan": {row["ssid"]: row["signal"] for row in seen["networks"]},
            "active": active, "rejoin_paths": paths, "detached": detached(), "reach": reach,
            "backup": saved, "credentials": credentials, "notes": notes}


def _connect_attempt(ssid: str, psk: str, device: str) -> dict[str, Any]:
    """One unprivileged ``nmcli --ask`` connect.  The key goes on stdin, so it is in no recorded command."""
    command = ["nmcli", "--ask", "device", "wifi", "connect", ssid]
    if device:
        command += ["ifname", device]
    try:
        done = subprocess.run(command, input=psk + "\n", capture_output=True, text=True, timeout=90.0,
                              check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return {"how": "nmcli", "command": " ".join(command), "ok": False, "answer": f"{type(error).__name__}: {error}"}
    answer = " ".join(((done.stdout or "") + " " + (done.stderr or "")).split())[:300]
    return {"how": "nmcli", "command": " ".join(command), "ok": done.returncode == 0, "rc": done.returncode,
            "answer": answer or "nmcli said nothing"}


def rejoin(ssid: str = "", psk: str = "", device: str = "", *, budget_s: float = REJOIN_BUDGET_S) -> dict[str, Any]:
    """Get this box back onto a network, trying each available path, and end with the box's own answer.

    The order is the ladder: the test user first (it is the least privileged thing that could work), then the
    run's root grant, then - if neither worked - a stated failure with the witness attached.  It never reports a
    rejoin it did not witness: the verdict is ``nmcli``'s device state and the default route afterwards, which is
    the same rule every other item here uses.

    This function is what makes the destructive half of the item affordable at all: after giving up on the GUI, the
    harness still puts the box back.
    """
    settings = configured_network()
    ssid = ssid or settings.get("ssid", "")
    psk = psk or settings.get("psk", "")
    device = device or settings.get("interface", "")
    if not ssid or not psk:
        return {"connected": False, "attempts": [],
                "witness": {}, "note": "the hub settings name no network and password (`network.ssid`/`network.psk` "
                                       "on the settings page): nothing was tried, and the box may still be offline"}
    attempts: list[dict[str, Any]] = []
    allowed, why = unprivileged_write()
    if allowed:
        attempts.append(_connect_attempt(ssid, psk, device))
    else:
        attempts.append({"how": "nmcli", "ok": False, "answer": f"not attempted: {why}"})
    if not any(attempt["ok"] for attempt in attempts):
        rc, output = priv_network_rejoin(ssid, psk, device=device)
        attempts.append({"how": "harness helper", "rc": rc, "ok": rc == 0, "answer": output[:300]})
    if not any(attempt["ok"] for attempt in attempts):
        #: The connect paths need the hub to hold a key this access point accepts, and nothing earlier proves it does.
        #: When it does not, the profile copy is the only thing left that carries the network's real secret.  Last rung,
        #: and it only exists if a backup was taken first.
        profile = backup_profile_name(ssid)
        saved = backup_state(profile)
        if saved["has"]:
            rc, output = priv_network_restore(profile)
            attempts.append({"how": "load the saved profile back", "rc": rc, "ok": rc == 0, "answer": output[:300]})
        else:
            attempts.append({"how": "load the saved profile back", "ok": False,
                             "answer": f"no backup of {profile!r} was taken: {saved['answer'][:160]}"})
    waited = wait_until_connected(device=device, timeout=budget_s)
    return {"connected": waited["connected"], "attempts": attempts, "witness": waited,
            "note": "" if waited["connected"] else
            f"not connected after {budget_s:.0f}s on this box: {waited.get('final') or 'no state answer'}"}


def ensure_expected_network(expected: str, psk: str = "", *, device: str = "",
                            budget_s: float = REJOIN_BUDGET_S) -> dict[str, Any]:
    """If this box ended up on a **different** network, put it back on the one the settings name - and say so.

    Measured on 10.17.91.235 (26.04) on 2026-12-30: the visible list reordered between the read that aimed a `Connect`
    and the click, and the box joined another network.  Several networks in this lab share the same passphrase, so a
    wrong join succeeds and leaves the box online - and an item that only checks "is it connected" reports that as the
    named network having come back.  Joining *a* network is still evidence that connecting works, so the run keeps that
    evidence, records which network it actually landed on, and repairs the box state here.

    Only a **known** difference is acted on: when nothing on the box says which network it is on, that is unknown, and
    switching networks on an unknown is an action nobody can justify.  The repair is the same ladder every other path
    in this module uses, so a box that cannot be brought back is reported as unable, not left implied fixed.
    """
    before = current_network(expected, device=device)
    if before["on_expected"] is not False:
        return {"needed": False, "before": before, "after": before, "fixed": before["on_expected"] is not None,
                "note": ("" if before["on_expected"] is True else
                         "this box could not say which network it is on, so nothing was switched: unknown is not a "
                         "difference to act on")}
    ladder = rejoin(ssid=expected, psk=psk, device=device, budget_s=budget_s)
    after = current_network(expected, device=device)
    seen = ", ".join(after["active_ssids"]) or after["connection"] or "no answer about the SSID"
    return {"needed": True, "before": before, "ladder": ladder, "after": after, "fixed": after["on_expected"] is True,
            "note": (f"the GUI joined {before['connection']!r}, not {expected!r}: the join worked, the wrong network "
                     "was joined, and the box has been brought back" if after["on_expected"] is True else
                     f"the box is left on {before['connection']!r} ({seen}) and the ladder did not put it on "
                     f"{expected!r}: this box needs its console")}


def wait_until_connected(*, device: str = "", timeout: float = REJOIN_BUDGET_S) -> dict[str, Any]:
    """Poll the device state until the box is connected, and report what it actually said.

    ``connected`` here means NetworkManager says ``connected`` for a Wi-Fi device (or for the named one), *and* a
    default route exists.  Both, because a device can associate without getting a route, and a route without an
    interface is a different box than the one being tested.
    """
    states, deadline, started = [], time.monotonic() + timeout, time.monotonic()
    final: dict[str, Any] = {}
    while True:
        rows = device_states()
        seen = {row["device"]: row["state"] for row in rows}
        states.append(seen)
        ready = [row for row in rows if row["type"] == "wifi" and row["state"] == "connected"
                 and (not device or row["device"] == device)]
        interfaces = uplink()["interfaces"]
        #: Which profile holds the radio is recorded here as well as whether it is holding one: a box that comes back
        #: onto the **wrong** network is connected, and a record that only says "connected" hides the finding that
        #: matters (measured on 10.17.91.235, where a `Connect` aimed at one row landed on another after the list
        #: reordered, and the box joined a different network).
        final = {"devices": seen, "wifi_connected": bool(ready), "default_route_interfaces": interfaces,
                 "connection": ready[0]["connection"] if ready else "",
                 "elapsed_s": round(time.monotonic() - started, 1)}
        if ready and any((not device or row["device"] in interfaces) for row in ready):
            final["connected"] = True
            break
        if time.monotonic() >= deadline:
            final["connected"] = False
            break
        time.sleep(POLL_S)
    final["states_seen"] = states
    return final


#: NetworkManager's two different words for what a person calls "disconnecting": the **request** it audits from
#: whichever client asked, and the **device** actually coming down.  They are not the same event and on 26.04 they
#: were not the same outcome.
DEACTIVATION_REQUEST = "connection-deactivate"
#: The wording is measured, not assumed.  NetworkManager 1.54.0 on 10.17.91.235 wrote, for the one deactivate that
#: actually took the link down (15:08:51, issued as root):
#:   device (wlp192s0): state change: activated -> deactivating (reason 'user-requested', sys_ifindex ...)
#:   device (wlp192s0): state change: deactivating -> disconnected (reason 'user-requested')
#: The first version of this parser looked for `deactivating device`, which this NetworkManager never writes, so a
#: real disconnect would have been reported as "asked for, never done" - the exact mistake this split exists to avoid.
DEVICE_DEACTIVATION = ("state change: activated -> deactivating", "deactivating -> disconnected",
                       "deactivating device")


def parse_journal_deactivations(text: str) -> dict[str, Any]:
    """Split journal lines into what was *asked* and what NetworkManager *did*.

    Measured on 10.17.91.235 (26.04) on 2026-12-29: clicking COSMIC's `Disconnect` wrote two
    `audit: op="connection-deactivate" ... name="System76" pid=4282 uid=1000` lines - COSMIC's own request - and
    nothing else in that window: no `deactivating device`, no state transition, while `nmcli device` stayed
    `connected` for over six seconds.  Reading the two apart is the whole point: a request that changed nothing is a
    different finding from a disconnect that was undone by autoconnect, and only the journal can tell them apart when
    the gap is shorter than any polling loop.
    """
    requested: list[dict[str, str]] = []
    device: list[dict[str, str]] = []
    for line in (text or "").splitlines():
        lowered = line.lower()
        if DEACTIVATION_REQUEST in lowered:
            found = {"line": line.strip()[:200]}
            #: `uid=` is a substring of `uuid=`, so a split on it lands inside the uuid and yields nothing - which
            #: is how the first version of this parser raised IndexError on the lab's own journal line.  Anchored
            #: patterns are the fix: `\buid=` cannot match inside `uuid=`.
            for key, pattern in (("name", r'name="([^"]*)"'), ("uuid", r'uuid="([^"]*)"'),
                                 ("pid", r"\bpid=(\d+)"), ("uid", r"\buid=(\d+)"),
                                 #: The verdict NetworkManager attaches to its own audit.  These two fields are the
                                 #: difference between a product that ignores a control and a caller that was never
                                 #: allowed to use it, and the first version of this parser dropped them - which is
                                 #: how a testing artefact nearly became a product finding (see `REQUEST_REFUSED`).
                                 ("result", r'result="([^"]*)"'), ("reason", r'reason="([^"]*)"')):
                match = re.search(pattern, line)
                if match:
                    found[key] = match.group(1)
            requested.append(found)
        elif any(mark in lowered for mark in DEVICE_DEACTIVATION):
            device.append({"line": line.strip()[:200]})
    refused = [entry for entry in requested if _refused(entry)]
    return {"requested": requested, "device": device, "refused": refused}


def _refused(entry: dict[str, str]) -> bool:
    """Whether one audited request was answered with a refusal."""
    return (entry.get("result") or "").lower() in {"fail", "failed", "no", "auth"}


#: Measured on 10.17.91.235 (26.04) on 2026-12-29, three times: a `Disconnect` click in COSMIC Settings produced
#: `audit: op="connection-deactivate" ... pid=6048 uid=1000 result="fail" reason="Not authorized to deactivate
#: connections"` and no state change, while the same click three minutes later from a window the person had
#: launched themselves logged `result="success"` and the device went `activated -> deactivating`.  The caller had
#: changed, not the product: the app the harness started from an ssh session sits in that ssh session's cgroup, and
#: polkit answers NetworkManager's `allow_active` rule differently there - `nmcli general permissions` said
#: `network-control:auth` from the ssh session and `network-control:yes` from the user's own manager.  So a request
#: NetworkManager refused is a question about **how the test ran the app**, and must never be recorded as the
#: control being broken.
REQUEST_REFUSED = "not authorized"


def deactivation_events(*, since: str, unit: str = "NetworkManager", timeout: float = 30.0) -> dict[str, Any]:
    """What NetworkManager's own journal says about disconnections since a wall-clock time (`HH:MM:SS`).

    The item needs this because `nmcli device` is a *sampling* witness: on 2026-12-29 nine samples across six seconds
    showed `connected` throughout, and each sample costs about 0.65 s of subprocess, so a fast deactivate-and-
    autoconnect could hide between two of them.  The journal is not sampled; it is the record.

    `readable: False` is not "nothing happened".  Reading the system journal needs membership of `adm` (true of the
    lab accounts on these boxes) and a caller must treat an unreadable journal as no evidence at all.
    """
    answer = run_witness(f"journalctl -u {unit} --no-pager -o short-iso --since {since!r}", timeout=timeout)
    text = answer.get("stdout") or ""
    stderr = (answer.get("stderr") or "").strip()
    #: whether journalctl *itself* failed is a question about journalctl: its return code and its stderr.  The first
    #: version of this also scanned stdout for words like `not authorized`, and NetworkManager writes exactly that
    #: phrase in its own audit lines - measured on 10.17.91.235 on 2026-12-29, where the witness answered
    #: `readable=False` for a journal that had answered fine (rc=0, 8 lines).  Reading a tool's output as if it were
    #: the tool's error is the same mistake this harness keeps naming.
    failed = any(mark in stderr.lower() for mark in ("no space", "permission denied", "access denied",
                                                     "cannot access the journal", "not authorized",
                                                     "failed to open"))
    readable = answer.get("returncode") == 0 and not failed
    parsed = parse_journal_deactivations(text)
    note = ""
    if not readable:
        note = (f"the journal could not be read (rc={answer.get('returncode')}), which says nothing about "
                f"whether anything was disconnected: {stderr[:120] or 'journalctl said nothing'}")
    elif parsed["refused"]:
        #: Said first, because it changes what the other numbers mean: with a refusal in the record, "the device
        #: never came down" describes a caller NetworkManager would not listen to, not a control that does nothing.
        note = (f"{len(parsed['refused'])} of the {len(parsed['requested'])} deactivation requests were refused by "
                f"NetworkManager ({(parsed['refused'][0].get('reason') or 'no reason given')}): the app was not "
                f"running where NetworkManager grants that operation, so this run says nothing about the control")
    elif not parsed["requested"] and not parsed["device"]:
        note = f"no deactivation request and no device deactivation in the journal since {since}"
    return {"readable": readable, "since": since, "unit": unit, "returncode": answer.get("returncode"),
            "stderr": stderr[:160], "lines": len(text.splitlines()) if text else 0, **parsed, "note": note}


#: The permission NetworkManager asks polkit about before it will take a connection down.
DEACTIVATE_PERMISSION = "org.freedesktop.NetworkManager.network-control"


def parse_permissions(text: str) -> dict[str, str]:
    """`nmcli -t general permissions` output as a mapping, action -> `yes`/`no`/`auth`."""
    found: dict[str, str] = {}
    for line in (text or "").splitlines():
        action, _, answer = line.strip().partition(":")
        if action and answer:
            found[action] = answer
    return found


def caller_permissions(*, via_user_manager: bool = True, timeout: float = 20.0) -> dict[str, Any]:
    """What NetworkManager will let **an app started this way** do, asked of the daemon itself.

    `permissions()` above answers about the harness process, which is not the process that clicks.  This one asks in
    the context the app is started in, because that is the context polkit judged.

    Not a question about the app, and not answerable by running nmcli wherever the harness happens to sit: the
    answer belongs to the caller's login session, and the two contexts measured on 2026-12-29 differ
    (`network-control:auth` from an ssh session, `:yes` from the user's own manager).  So by default the question is
    asked through `systemd-run --user`, the same tree :mod:`harness.cosmic.launch` starts the app in, which makes the
    answer about the context the test actually uses.

    `auth` means NetworkManager would ask for an authorisation this session does not have.  Treated here as *not
    allowed*, because a GUI control that needs an approval nobody is going to give does not work in a test run.
    """
    command = "nmcli -t general permissions"
    if via_user_manager:
        command = " ".join(USER_MANAGER_PREFIX) + " --pipe --wait " + command
    answer = run_witness(command, timeout=timeout)
    actions = parse_permissions(answer.get("stdout") or "")
    allowed = actions.get(DEACTIVATE_PERMISSION, "")
    return {"readable": bool(actions) and answer.get("returncode") == 0, "actions": actions,
            "deactivate": allowed or None, "allowed": allowed == "yes", "via_user_manager": via_user_manager,
            "note": ("" if actions else
                     f"no permissions answered (rc={answer.get('returncode')}): "
                     f"{(answer.get('stderr') or '').strip()[:140] or 'nmcli said nothing'}")}


def state_witnesses() -> dict[str, dict[str, Any]]:
    """The three read-only answers a networking item records around each of its actions."""
    return {command: run_witness(command) for command in STATE_WITNESSES}


def as_json(payload: Any) -> str:
    """Compact JSON for a detection record, so a bundle carries the state and not only a screenshot."""
    return json.dumps(payload, default=str, sort_keys=True)


def parse_default_route(text: str) -> list[str]:
    """Which interfaces a ``ip route show default`` answer names.  Exposed for the pins."""
    interfaces = []
    for line in (text or "").splitlines():
        parts = line.split()
        if parts and parts[0] == "default" and "dev" in parts:
            interfaces.append(parts[parts.index("dev") + 1])
    return interfaces


def split_scan_line(line: str) -> dict[str, Any] | None:
    """One ``nmcli -t`` scan line, or None when it cannot be named.  Exposed for the pins."""
    fields = (line or "").split(":")
    if len(fields) != len(SCAN_FIELDS):
        return None
    ssid, signal, in_use, security = (value.strip() for value in fields)
    if not ssid:
        return None
    return {"ssid": ssid, "signal": signal, "in_use": in_use == "*", "security": security}


def same_name(left: str, right: str) -> bool:
    """Whether two spellings name the same network.  Flattened equality, and nothing looser.

    Flattening absorbs what OCR does to a name - `TestNetFront-2.4G` arrives as `TestNetFront-2` `.` `4G`, and
    separators vanish - but a **prefix is not the same network**.  Measured in the lab's own scan on 2026-12-29:
    `System76` and `TestNetFront` sit in the same list, so treating one as containing the other is how a click
    aimed at the lab network lands on the QA one.
    """
    return bool(_flat(left)) and _flat(left) == _flat(right)


def row_match_kind(row_text: str, ssid: str) -> str:
    """How strongly this row reads as this network: `word`, `tokens`, or nothing at all.

    A row carries more than the name - signal bars OCR reads as `7a` or `.`, the word `Connected`, sometimes
    the security - so the comparison cannot be on the whole row.  The rule is that **the name must span whole
    OCR tokens**: one token equal to the flattened name is `word`, and a run of adjacent tokens that
    concatenates to it is `tokens` (measured 2026-12-29: `TestNetFront-2.4G` arrives as the two tokens
    `TestNetFront-2` and `4G`, because OCR breaks the name at the hyphen and the dot).

    The old rule was "the flattened name appears somewhere in the flattened row", and measured on the Wi-Fi
    card of 10.17.91.235 on 2026-12-29 that made the lab's own network read as **six** rows: `& system76
    Connected .`, `7a TestNetFront Connect`, `TestNetFront-2.4G Connect`, `7a NeighbourT20 Connect`,
    `7a TestNet Connect`, `7a TestNet Rma 2.4 Connect`.  A caller that gets six rows back refuses to click,
    so the loose rule did not merely report ambiguity - it made the item unwinnable, and it would have let a
    click aimed at `System76` land on a different network.  Token spans are looser than exact equality where
    looseness is measured (a hyphenated name split by OCR) and as tight as `same_name` where it matters.

    `fused` covers one more measured OCR artifact: the icon in front of a row's name can fuse into the word.
    Measured on the same card on 2026-12-29 (run `20261230T005922Z-c9e4da`, frame
    `items/network.forget_and_join_again.hunt/debug/001-failed-call_skipped-scratch.png`), the connected row read
    `& sSystem76 Connected e e` - an `s` from the signal bars welded onto `System76` - and the token rule answered
    "0 rows read as 'System76'", which skipped the connect half of checklist item 1.  The tolerance is exactly
    **one** character at one end of one token, and nothing looser: dropping the leading `s` from `sSystem76` gives
    the name, while `TestNetFront` and `TestNet` - both on that same page, both wrong targets - stay
    unmatched, because deleting one character from them cannot produce `System76`.
    """
    name = _flat(ssid)
    if not name:
        return ""
    tokens = [_flat(token) for token in str(row_text).split()]
    tokens = [token for token in tokens if token]
    if name in tokens:
        return "word"
    for start in range(len(tokens)):
        joined = ""
        for end in range(start, len(tokens)):
            joined += tokens[end]
            if joined == name and end > start:
                return "tokens"
            if len(joined) >= len(name):
                break
    for token in tokens:
        #: One icon character fused onto the **front** of the name - the measured `sSystem76` above.  One character
        #: only, and only in front, because the icon sits in front of the row's word and a trailing tolerance has
        #: never been measured: on this lab's air, `System76x` is exactly the shape of a real neighbour (`NeighbourT20`,
        #: `TestNet`), so a suffix tolerance is how the wrong network gets disconnected.
        if len(token) == len(name) + 1 and token[1:] == name:
            return "fused"
    return ""


def row_reads_as(row_text: str, ssid: str) -> bool:
    """Whether a screen row reads as this network name.  See :func:`row_match_kind` for how sure that is.

    A caller that gets more than one row back must still treat the aim as ambiguous and re-read the page -
    `probes/network_rows.py` reports that as `AMBIGUOUS` rather than picking one - but it is now ambiguity the
    page actually has, not an artefact of a prefix matching inside a longer name.
    """
    return bool(row_match_kind(row_text, ssid))


def name_spill(row_text: str, ssid: str, other_names: list[str]) -> str:
    """The other network this row's leftovers complete, or `""` when they complete nothing.

    :func:`row_match_kind` can only look at **one row**, so it can only ask "does this row contain the name".  Measured
    on 2026-12-30 that is not enough.  The lab's card holds `System76` next to `TestNetFront` - the scan on
    10.17.90.120 answers, by signal, `System76:100:WPA2`, `TestNetFront:100:WPA3`, `System76:87:WPA2`,
    `TestNet Rma 2.4:82:WPA2`, `System76:70:WPA2` - and the person at the box reported that a `Connect` aimed at the
    lab's network joined **`TestNetFront`**.  Two shapes reach that:

    * the row reads `TestNetFront Connect`, which the token rule refuses, so it cannot be clicked; or
    * OCR puts a space inside the name and the row reads `TestNetFront Connect`.  The wanted name is then **one
      whole token** and the match is `word` - a perfect match - because nothing inside that row says the next word is
      half a network name rather than a decoration.

    The rule for the second shape is anchored rather than loose: the leftovers, read in order, must **complete**
    another name in the scan - `testnet` + `front` is exactly `testnetfront`.  Anything else is not evidence,
    and a looser rule costs more than it looks: "any leftover appears in another name" would refuse the honest row
    `System76 Connected` the moment a neighbour happened to start with `Connect`, and this card's leftovers are
    precisely `Connect`, `Connected`, `Disconnect` and the bars OCR reads as `7a` or `.`.

    `other_names` therefore comes from the box's own scan - not from the other rows, which are OCR themselves, and not
    from a vocabulary of "expected decorations", which is a guess about what the product prints.  An empty list means
    the caller has no scan and this function says nothing: "not known" is neither "fine" nor "wrong".
    """
    name = _flat(ssid)
    if not name:
        return ""
    tokens = [token for token in (_flat(token) for token in str(row_text).split()) if token]
    #: Where the name sits in this row, by the same rules :func:`row_match_kind` uses, so "the leftovers" are defined
    #: for `word`, `tokens` and `fused` matches alike.  The **rightmost** span at the earliest start wins: a row is a
    #: name followed by controls, so the leftovers to test are whatever comes after the name.
    span: tuple[int, int] | None = None
    for start in range(len(tokens)):
        joined = ""
        for end in range(start, len(tokens)):
            joined += tokens[end]
            if joined == name:
                span = (start, end)
        if span:
            break
    if span is None:
        for index, token in enumerate(tokens):
            if len(token) == len(name) + 1 and (token[1:] == name or token[:-1] == name):
                span = (index, index)
                break
    if span is None:
        return ""
    #: The row's controls come **after** its name - this card is laid out name, then `Connect`/`Disconnect` - so the
    #: leftovers are the words after the name, in the order they were read.  The completing part of a split name is a
    #: **prefix** of those leftovers, because the controls follow it: `TestNetFront Connect` leaves
    #: `frontconnect`, and `front` is the half that matters.  No vocabulary of "expected control words" is needed:
    #: what decides the split is whether some name in this box's scan is spelled exactly that way.
    leftovers = tokens[span[1] + 1:]
    for other in other_names:
        flat_other = _flat(other)
        if not flat_other or flat_other == name or not flat_other.startswith(name):
            continue
        need = flat_other[len(name):]
        #: No minimum length on the tail, and the reason is this lab's own air: `System76` and a `System765G`-shaped
        #: 5 GHz name differ by two characters, and a row read `System76 5G Connect` cannot be settled from itself.
        #: Being short is not what makes a match noise - **being a guess** is, and this is not a guess: the completion
        #: is spelled out of a name this box's scan actually reported.
        spent = ""
        for token in leftovers:
            spent += token
            if spent == need:
                return other
            if len(spent) >= len(need):
                break
    return ""


def _flat(value: str) -> str:
    """Letters and digits only, lower-cased: the form OCR and `nmcli` can be compared in."""
    return re.sub(r"[^a-z0-9]", "", str(value).lower())
