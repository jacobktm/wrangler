"""Cost of cutting this box's Wi-Fi, in reachability terms, read from the box itself.

Measuring the uplinks NetworkManager has - not what the lab's cables looked like yesterday:

    $ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev
    lo:loopback:unavailable:
    enp193s0:ethernet:unavailable:
    wlp192s0:wifi:connected:TestNet

One connected device, and it is the radio.  That is the whole reason the box went dark on 2026-12-29: the forget
step succeeded, the join step did not, and there was no second route left for the hub to come back on.  The old
precondition asked whether the **process** would survive losing Wi-Fi (`detached()`), and the driver was detached,
so it passed - while the box itself had nowhere to be reached.  A detached process dying with the machine is exactly
as unreachable as one holding a tty.
"""
from __future__ import annotations

import subprocess
from typing import Any

#: Opt-in, deliberate, and named: a destructive network item on a box whose only route is the Wi-Fi needs the risk of
#: that accepted in the same run's environment (`GUI_TESTING_ALLOW_WLAN_ONLY=1`) with someone able to reach the box's
#: screen.  The name is the one `scripts/lab-run.sh` forwards and the one the docs name; a pin keeps the two spellings
#: from drifting apart, because an opt-in that arrives under a different name is a refusal the caller was told they had
#: lifted.
ALLOW_WLAN_ONLY = "GUI_TESTING_ALLOW_WLAN_ONLY"

#: Ask the guard to prove the settings' password by attempting a connect on the box before a destructive
#: network item.  Opt-in because it is an action, not a reading - and the action is harmless on a box that is
#: already connected to the network in question: a wrong key fails and leaves the connection alone.
PROVE_KEY = "GUI_TESTING_PROVE_NETWORK_KEY"


#: Deliberately typing the settings' password into **another network's** password prompt, to measure what a wrong
#: password looks like and whether the harness can recover from it.  Opt-in because it is an action on a network this
#: suite has no business touching: COSMIC's prompt does not name its network, so a misclick is exactly this, and the
#: only differences here are intent and the fact that the target was chosen rather than fallen into.  Refused unless
#: the hub names the other network, this box's scan reports it right now, and no profile for it is saved.
ALLOW_WRONG_KEY = "GUI_TESTING_ALLOW_WRONG_KEY"


def carrier_devices(*, timeout: float = 15.0) -> list[dict[str, Any]]:
    """Interfaces with a link, from `ip -br link`, which is the answer that does not depend on NetworkManager."""
    done = subprocess.run(["ip", "-br", "link"], capture_output=True, text=True, timeout=timeout, check=False)
    rows = []
    for line in (done.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            rows.append({"device": parts[0], "state": parts[1].lower(),
                         "mac": parts[2] if len(parts) > 2 and ":" in parts[2] else ""})
    return rows


def addressed_interfaces(*, timeout: float = 15.0) -> list[dict[str, str]]:
    """Interfaces with an IPv4 address, from `ip -br addr` - what an ssh session actually needs.

    This is the load-bearing part.  NetworkManager can call a device `connected` while nothing can reach it: no
    carrier, no lease, no route.  The box that went dark had `enp193s0` present and unaddressed, and any rule that
    counted a port because it existed would have called that a way back.
    """
    done = subprocess.run(["ip", "-br", "addr"], capture_output=True, text=True, timeout=timeout, check=False)
    rows = []
    for line in (done.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 3:
            rows.append({"device": parts[0], "state": parts[1].lower(),
                         "address": next((field for field in parts[2:] if "." in field and "/" in field), "")})
    return rows


def other_uplinks(devices: list[dict[str, str]], routes: list[str], carriers: list[dict[str, Any]],
                  addresses: list[dict[str, str]] | None = None) -> list[str]:
    """Interfaces that could carry the hub's ssh if the Wi-Fi went: not a radio, and able to answer.

    A device counts when NetworkManager holds it connected **and** it has an IPv4 address **and** it is either a
    default route or has a carrier.  A wired port that is `unavailable` - no cable, no carrier, no lease - is **not**
    counted, and that is the whole difference between a box with a second route and a box with a socket.  A tunnel
    counts only if it carries a default route, because a VPN needs the network it would be rescued by: a `/32` of its
    own is not a way back.
    """
    candidates: list[str] = []
    for row in devices:
        if row["type"] in ("wifi", "loopback"):
            continue
        if row["state"] == "connected" or row["device"] in routes:
            candidates.append(row["device"])
    addressed = {row["device"] for row in (addresses or []) if row["address"] and row["state"] != "down"}
    up = {row["device"] for row in carriers if row["state"] in ("up", "lowerlayerup")}
    return [device for device in candidates
            if device in addressed and (device in routes or device in up)]


def may_cut_the_only_uplink(active: list[str], others: list[str], *, destructive: bool,
                            allowed: bool) -> tuple[bool, str]:
    """Whether a destructive network action may go ahead, and the sentence that says why.

    This is the precondition the first attempt at item 1 lacked.  `guard()` already asked whether the *process* would
    survive; this asks whether the *box* would.  The answer is not a formality: on 10.17.91.235 the forget
    worked, the GUI join did not, and with the radio as the only route the box became unreachable to the hub and to
    its own rejoin ladder, needing someone at its screen.
    """
    if not destructive or not active:
        return True, ""
    if others:
        return True, f"{', '.join(others)} can still carry the session"
    if allowed:
        return True, (f"the Wi-Fi is this box's only route and the run says otherwise with {ALLOW_WLAN_ONLY}=1, so "
                      "this is being attempted with someone able to reach the box's screen")
    return False, (f"{', '.join(active)} is this box's only route - no wired device has a carrier and there is no "
                   "second default route - so if the join step fails the box is unreachable to the hub **and** to "
                   "its own rejoin ladder, and only someone at its screen can bring it back.  Run it with a cable "
                   f"or a second route, or set {ALLOW_WLAN_ONLY}=1 to accept that risk knowingly")


def credential_verdict(matches: bool, readable: bool, proven: bool | None, has_backup: bool) -> tuple[str, str]:
    """Whether a destructive network item may rely on the password in the settings: `ok`, `note` or `refuse`.

    Four answers, and they are not interchangeable - mixing them up is what made this rule twice shout about a
    password that was fine, once about a box whose profile disagrees and once about a box that could not answer:

    * ``proven`` - a connect with this password was **witnessed on this box**.  Nothing else matters.  Measured
      2026-12-30 on 10.17.90.120: `nmcli --ask device wifi connect TestNet` answered
      `Device 'wlp131s0f0' successfully activated with '83344eb9-…'`.
    * ``matches`` - this box's own saved profile holds the same characters.  Good supporting evidence: it was measured
      true on both lab boxes once the secret was read as root (10 characters, sha256 `<digest not recorded here>`).
    * unreadable - the box could not say.  **Not** a mismatch: as a caller that may not read a system profile's
      secret, `nmcli` answers the literal `<hidden>`, eight characters, and measuring that produced a false note.
    * readable and different - the saved profile is stale or belongs to another access point with this name.  Worth
      saying out loud, and survivable, because the profile copied aside *before* the forget carries a way back.

    So only the last case without a saved copy is a refusal: with a copy, a join that fails is a failed test, and
    without one it is a machine nobody can reach.
    """
    if proven:
        return "ok", ("a connect with the settings' password has been witnessed on this box, so the key is proven "
                      "good for this access point")
    if matches:
        return "ok", "the settings' password hashes the same as the one this box's own profile already uses"
    if not readable:
        return "note", ("this box could not say what its own saved profile holds, so the settings' password is "
                        "unproven here - unknown, not wrong"
                        + ("" if has_backup else "; the profile copy taken first is what makes that survivable"))
    if has_backup:
        return "note", ("this box's saved profile holds different characters from the settings' password, so the "
                        "profile is not evidence about it - and the join after a forget will use the settings' "
                        "password, which has not been proven on this access point.  A copy of the profile is saved "
                        "aside, so a join that fails ends with the box brought back, not stranded")
    return "refuse", ("the settings' password is not proven on this box and its saved profile holds different "
                      "characters, with no copy of that profile to load back: prove the password first "
                      "(GUI_TESTING_PROVE_NETWORK_KEY=1 attempts a connect, which cannot strand a box that is "
                      "already connected) or take the copy the guard asks for")


def single_route_needs_backup(allowed: bool, wlan_only: bool, has_backup: bool) -> tuple[bool, str]:
    """On a single-route box the opt-in is only honest with a saved profile behind it.

    `GUI_TESTING_ALLOW_WLAN_ONLY=1` says "someone could walk to this box".  A profile keyfile, loaded back with
    `nmcli connection load`, says "this box can walk itself home" - it carries the real passphrase, so it works even
    when the hub's key is wrong for this access point, and it needs nobody at a screen.  Measured 2026-12-29: the
    delete that stranded 10.17.91.235 is exactly the operation this copy undoes, and a profile can only be copied
    while it still exists.

    The backup is required, not preferred, when the radio is the only route: an unmeasured rescue is not a rescue.
    """
    if not allowed or not wlan_only:
        return False, ""
    if has_backup:
        return True, ("the radio is the only route, so the destructive step also requires - and has - a saved profile "
                      "keyfile to load back")
    return False, ("the radio is this box's only route, so `GUI_TESTING_ALLOW_WLAN_ONLY=1` is not enough by itself: "
                   "back the profile up first (`network back_up`, or `sudo -n /usr/local/libexec/gui-testing-privileged "
                   'network backup` with {"profile": <name>} on stdin), which is the one way back that survives both '
                   "a lost passphrase and a wrong key in the hub's settings")


def reachability(*, timeout: float = 20.0) -> dict[str, Any]:
    """What would still reach this box if its Wi-Fi went away, measured now."""
    from .network import device_states, uplink

    devices = device_states(timeout=timeout)
    routes = uplink(timeout=timeout)["interfaces"]
    carriers = carrier_devices(timeout=timeout)
    addresses = addressed_interfaces(timeout=timeout)
    others = other_uplinks(devices, routes, carriers, addresses)
    return {"others": others, "routes": routes, "devices": devices,
            "carriers": {row["device"]: row["state"] for row in carriers},
            "addresses": {row["device"]: row["address"] for row in addresses},
            "wlan_only": bool([row for row in devices if row["type"] == "wifi" and row["state"] == "connected"])
                         and not others}
