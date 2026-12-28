# The Bluetooth peer: a Raspberry Pi 5 as a second witness

The three Bluetooth items on the checklist (`device connects`, `disconnect & reconnect`,
`forget & reconnect`) were blocked for one measured reason: **`bluetoothctl devices` is empty**.
The adapter on the lab boxes is powered (`Powered: yes`) - there is simply nothing in range to
pair.  The checklist's own sentence is the design brief: *"One device with a known MAC, left
paired and charged near the box, turns all three into automatable."*

**Built 2026-12-28:** the peer is a **Raspberry Pi 5** (not the Pi 2 B this document first
planned - the 2 B needed a USB dongle because BT arrived with the Pi 3; the 5 needs nothing
added, its onboard controller passes the self-test).

## The identity, recorded as measured

- `qa-testing` - Debian 13 (trixie), BlueZ 5.82, headless, ssh only; **dual-homed**:
  `10.17.89.13` on the lab subnet (reachable from both test boxes) and `192.168.0.144`
  (`qa-testing.local`) on the dev subnet.
- Controller `2C:CF:67:35:F5:FF`, alias `qa-testing` - the deterministic *word* the Bluetooth
  page locator aims at, the same rule every other locator here follows; the MAC is the witness key.
- **Key trust, not passwords:** the Pi accepts the dev box's key and the lab boxes' own
  `id_ed25519` keys (generated per overlay; re-add after an overlay recreation).  The witness
  path `test box -> ssh -> Pi -> lab-bt-peer.py` is verified end to end.

## The peer verbs (implemented: `peer/lab-bt-peer.py`)

The design asked for a daemon; what shipped is a **plain script run over ssh per call** - the
verbs need no resident state, and a daemon is one more thing that can drift between runs:

- `discover on|off` - the peer **appears on demand**, so "no device in range" and "device
  present" are states the harness *sets*, never luck (sets `discoverable-timeout 3600` so the
  window outlives one item, then self-clears);
- `pairable on|off` - pair-mode on the page's Pair/Connect button and the peer's pairability
  are two different settings, and testing one should not silently depend on the other;
- `state` - the paired/connected/bonded sets as JSON, readable from the **other side** of the link;
- `remove-bond <mac>` - resets test state between runs, and gives the forget-pair item a second
  witness: the page forgets on the box, the Pi confirms the bond is gone from *its* list;
- `selftest --name qa-testing` - adapter up, powered, the name is the recorded word, discover
  answers.  **Verified 2026-12-28: ok.**

## What each blocked item becomes

| item | action on the box | witnesses - one on each side of the link |
| --- | --- | --- |
| device connects | bluetooth page -> row `lab-bt-1` -> Pair/Connect | box: `org.bluez` `Paired`/`Connected` true; peer: bond appears, state `connected` |
| disconnect & reconnect | same row -> Disconnect -> Connect | box: `Connected` false then true; peer: sees the transition from its side |
| forget & reconnect | row -> Forget Pair -> pair again | box: device list before/after; peer: `remove-bond` confirms the reverse bond is gone, then re-pair |

The three-state witness grammar applies as everywhere else: **the adapter answers / the device
answers / nobody answers** are three claims, and "the row is not there" and "I cannot read the
row" stay separate.

## The honest open question, and its first partial answer

Whether COSMIC's **Connect** succeeds depends on which profile the peer offers.  Pairing needs
no profile; a *connected* state usually wants something on offer.  **Measured 2026-12-28:** the
Pi's controller advertises only **Handsfree** (`0000111e-...`, roles `peripheral`) - no A2DP
sink until something like pipewire's bluez5 module runs on it.  The harness's first run still
must not assume: it reads **what the page offers for that row** (Pair only? Connect? a profile
list?) and records that as the finding, then drives whatever is there.

**Avoid HID emulation.**  A lab device that can type into the box under test is a false-witness
hazard: it could create the very UI state a later assertion claims to have measured.

## Deploy shape

The Pi is not a COSMIC box and never runs the suite - it is a **peer**: another LAN box the
harness calls over ssh for witness-only answers (`state`, bond lists) and for setting the
in-range/pairable states.  Nothing on it is destructive, so its busy-gate is trivial and its
self-test is `lab-bt-peer.py selftest` - adapter up, name is `qa-testing`, discover answers.
The script currently lives at `/tmp/lab-bt-peer.py` on the Pi; a hub/collect flow should re-rsync
`peer/lab-bt-peer.py` there the same way `scripts/deploy.sh` provisions the COSMIC boxes.
