# The Bluetooth peer: a Raspberry Pi 2 B as a second witness

The three Bluetooth items on the checklist (`device connects`, `disconnect & reconnect`,
`forget & reconnect`) are blocked for one measured reason: **`bluetoothctl devices` is empty**.
The adapter on the lab boxes is powered (`Powered: yes`) - there is simply nothing in range to
pair.  The checklist's own sentence is the design brief: *"One device with a known MAC, left
paired and charged near the box, turns all three into automatable."*

A Raspberry Pi 2 Model B left plugged in next to a lab box is that device.

## The one hardware fact that decides everything

**The Pi 2 Model B has no onboard Bluetooth** - Bluetooth and Wi-Fi arrived with the Pi 3.
So the one thing that must be *added* is a **USB Bluetooth dongle**: anything with a mainlined
Linux driver (CSR 4.0 "RTL-type" dongles, Realtek RTL8761B-class, most things under `btusb`)
works; BlueZ on Raspberry Pi OS treats it like any adapter.  Everything else about the Pi 2 is
more than enough: headless BlueZ is trivial at 1 GB RAM.

## The build

1. **Raspberry Pi OS Lite (32-bit)** - the Pi 2 is 32-bit ARMv7; headless, SSH only.  BlueZ
   (`bluez`, `bluetoothctl`) is in the base image.
2. **Fixed identity, recorded in the harness config**:
   - `btmgmt name lab-bt-1` - the row the harness aims at on the Bluetooth page is found by a
     deterministic *word*, the same rule every other locator here follows;
   - the dongle's MAC recorded once, used as the witness key (`bluetoothctl info <mac>`).
3. **A tiny peer daemon** (one systemd unit, Python + `bluetoothctl`/D-Bus) exposing:
   - `discover on|off` - the peer **appears on demand**, so "no device in range" and "device
     present" are states the harness *sets*, never luck;
   - `pairable on|off` - pair-mode on the page's Pair/Connect button and the peer's pairability
     are two different settings, and testing one should not silently depend on the other;
   - `state` - the paired/connected sets, readable from the **other side** of the link;
   - `remove-bond <mac>` - resets the test state between runs, and gives the forget-pair item a
     second witness: the page forgets on the box, the Pi confirms the bond is gone from *its* list.
4. **Left plugged in near the box**, antenna side toward it, and never moved once its MAC is
   recorded.

## What each blocked item becomes

| item | action on the box | witnesses - one on each side of the link |
| --- | --- | --- |
| device connects | bluetooth page -> row `lab-bt-1` -> Pair/Connect | box: `org.bluez` `Paired`/`Connected` true; peer: bond appears, state `connected` |
| disconnect & reconnect | same row -> Disconnect -> Connect | box: `Connected` false then true; peer: sees the transition from its side |
| forget & reconnect | row -> Forget Pair -> pair again | box: device list before/after; peer: `remove-bond` confirms the reverse bond is gone, then re-pair |

The three-state witness grammar applies as everywhere else: **the adapter answers / the device
answers / nobody answers** are three claims, and "the row is not there" and "I cannot read the
row" stay separate.

## The honest open question, and how to close it

Whether COSMIC's **Connect** succeeds depends on which profile the peer offers.  Pairing needs
no profile; a *connected* state usually wants something on offer - **A2DP sink** (`pipewire`
with the bluez5 module, fine on a Pi 2) or a plain **SPP** `rfcomm` bind.  The harness's first
run should not assume: it reads **what the page offers for that row** (Pair only? Connect? a
profile list?) and records that as the finding, then drives whatever is there.

**Avoid HID emulation.**  A lab device that can type into the box under test is a false-witness
hazard: it could create the very UI state a later assertion claims to have measured.

## Deploy shape

The Pi is not a COSMIC box and never runs the suite - it is a **peer**: another LAN box the
deploy knows about, contributing a witness-only bundle (`state`, bond lists, `journalctl -u
lab-bt-peer`).  Nothing on it is destructive, so its busy-gate is trivial and its self-test is
just "adapter up, name is `lab-bt-1`, discover answers".
