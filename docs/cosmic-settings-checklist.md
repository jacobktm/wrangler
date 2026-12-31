# COSMIC Settings regression checklist: what the harness can automate, and what it cannot

Source: <https://github.com/pop-os/cosmic-settings/blob/master/TESTING.md> - "a regression testing
checklist for COSMIC Settings and the COSMIC Settings Daemon".  It is **36 checkboxes in 14
subsections**.  This document is the item map: for each checkbox, the GUI action the harness would
take, the witness that proves it, and the verdict.  It is written from measurements on
`10.17.90.120` (Pop!_OS 24.04, COSMIC, `cosmic-settings 1.12.0`), not from reading the source.

## What was measured before any item was attempted

| fact | value | where |
| --- | --- | --- |
| accessibility tree | **none**. `busctl --user list` shows no AT-SPI name and `at-spi-dbus-bus.service` is inactive | 24.04 box |
| consequence | the checklist has to be driven by pixels + `dotool`, and proved out-of-band | - |
| settings pages | 11 sidebar labels OCR cleanly as words: `Network & wireless  Bluetooth  Accessibility  Desktop  Displays  Sound  Power & battery  Input devices  Applications  Time & language  System & accounts` | `runs/settings2` |
| navigation, witnessed | **7 of 7** clicks moved the page, `changed_px` 30k-80k each, 108 s for 10 pages | `runs/nav4`, `runs/nav5` |
| the witness itself | `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page`, JSON, written by the app: `power`, `network-and-wireless`, `bluetooth`, `desktop`, `display`, `sound`, `input-devices`, `applications`, `time`, `system` | the same runs |
| stored ids | are **not** the sidebar labels (`displays` page stores `display`, `Input devices` stores `input-devices`) | the same runs |
| config surface | every setting is one file under `~/.config/cosmic/<app>/v1/<key>`, and a key only appears once it differs from the default - so "the file appeared / changed" is the witness, and deleting it is the cleanup | inventory |
| identity | a COSMIC app's header band is icons, not text (measured over 24 OCR settings for Cosmic Files), so identity comes from the `.desktop` `Name=` plus body words | `docs` in the side project |

## The geometry trap that had to be cleared first

The box gained a second output (which the Displays items require anyway):

```
eDP-1     enabled  Position 1920,0  Scale 200%  mode 3840x2400  Xwayland primary: true
HDMI-A-1  enabled  Position 0,0     Scale 100%  mode 1920x1080  Xwayland primary: false
```

`cosmic-screenshot` returns the **logical union** - a 3840x1200 frame - while `dotool`'s `mouseto`
normalises to the **focused output**, not to the frame.  Dividing frame coordinates by the frame
size therefore mis-aims every click: eight sidebar clicks changed 0-416 px each (hover highlights)
and `active_page` never moved, because a click aimed at frame `(2450,445)` landed 695 px away in
the page content.  Converting through the focused output (`layout.py`: subtract that output's
position, divide by its *logical* size) fixed it: 7/7 and 10/10.

Two rules follow, and both matter for the framework's `harness/dotool`:

1. frame-to-click conversion is per output, and the layout must be re-read from `cosmic-randr`
   rather than cached - the Displays items *change the layout by dragging*;
2. a click on an output other than the focused one is **unreachable** and must be reported as such,
   not aimed at a different screen.  `layout.to_norm` returns `reachable=False` and the harness
   sends nothing.

## Witnesses available on this machine (measured)

| area | witness |
| --- | --- |
| settings navigation | `CosmicSettings/v1/active_page` |
| wallpaper | `CosmicBackground{,.Dark,.Light}/v1/*`, `~/.local/state/cosmic/com.system76.CosmicBackground/v1/wallpapers`, plus a desktop pixel diff |
| dark/light, accent, roundness, density | `CosmicTheme.Mode`, `CosmicTheme.Dark`, `CosmicTheme.Light`, `CosmicTk` are all real namespaces in `~/.config/cosmic` (measured), but none of them had written a key at inventory time, and **which key holds accent / roundness / density is inferred, not located**. Gap 3 below is how they get pinned. |
| panel, dock, tiling | `CosmicPanel/v1`, `CosmicPanel.Panel/v1`, `CosmicPanel.Dock/v1`, `CosmicComp/v1/autotile_behavior` (present), plus a pixel diff in the panel/dock band |
| displays | `cosmic-randr list` (position, scale, mode, enabled) and `cosmic-randr mirror/position/mode/enable/disable/kdl` |
| sound | `pactl get-default-sink`, `pactl list sinks`/`sources` (per-channel `Volume:`, `Balance:`, `Mute:`, `Base Volume:`), `~/.config/cosmic/com.system76.CosmicAudio/v1/amplification_*`, `CosmicSettingsDaemon/v1/default_sink_name`.  `wpctl` is answered by the probe for comparison and is the weaker of the two: `wpctl inspect` gives `audio.channels = "2"` and no per-channel numbers, `wpctl status` labels a **device** as `48. HDA NVidia  [alsa]` (the bracket is the driver), and the two tools number objects separately (`wpctl` showed sinks `35`/`60` where `pactl list sinks short` showed indices `60`/`61`) - so no witness mixes one tool's id with the other's, and streams are named by `media.name`.  Read the witness **while a stream is playing**: measured 2026-12-29 at uptime 6036s, all three HDA codecs sit `suspended` at idle and `pactl` reports the sinks `SUSPENDED`, and the Intel codec is `active` again within 8s of two streams starting (back to suspended ~14s after they stop).  Nothing fades with boot age; `power_save=1` is left alone |
| power | `com.system76.PowerDaemon` (active, `system76-power profile` = `Balanced`), `net.hadess.PowerProfiles ActiveProfile` = `balanced`, `CosmicIdle/v1/{screen_off_time,suspend_*}` |
| date & time | `timedatectl show -p Timezone --value` (currently `America/Denver`), `CosmicAppletTime/v1/{military_time,first_day_of_week,show_seconds}` (all present), and `show_weekday` which is **absent** until the applet's `Date` switch stores an override - measured 2026-12-29, which is why a restore for that key means removing the file |
| hostname | `hostnamectl --static` (currently `pop-os`) |
| network | `nmcli`, `networkctl`, `rfkill` |
| bluetooth | `org.bluez` on the system bus, `bluetoothctl` |
| default apps | `xdg-settings`, `CosmicSettings.Shortcuts/v1` |
| panel applets | OCR of a per-output panel band, derived from `cosmic-randr` |

## Item map

Verdicts: **automatable** = harness actions plus an out-of-band witness; **partial** = the setting
can be applied and read back, but the "as expected" half needs something the harness cannot
produce; **blocked** = needs hardware or a device this box does not have.

### Network & Wireless - Wi-Fi (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| disconnect from and connect to a network | Wi-Fi card -> the network's row kebab -> `Disconnect`; then the kebab -> `Forget this network` -> the dialog's own `Forget`; then the row's own `Connect` and the password the hub holds | NetworkManager's own journal: `audit: op="connection-deactivate" … result= reason=` plus the device line `state change: activated -> deactivating`; `nmcli -t -f NAME,TYPE connection show` for "the profile is gone"; `nmcli device` state **and** a default route for "the box is back", plus **which SSID that is** - the list reorders and the row's own name can be split by OCR, so the click is aimed at a freshly read row whose leftovers do not complete another scanned name, and a box left on a neighbour is repaired before the row can be believed | **automated** on 26.04 (`tests/cosmic-settings/test_network_disconnect_rejoin.py`), with preconditions the harness asks about first - see below |

The forget is **three controls**, and finding that out took a measured failure.  Pressing the row menu's
`Forget this network` deletes nothing: a dialog follows - `Forget this Wi-Fi network?`, "You'll need to enter a
password again to use this Wi-Fi network in the future." - with `Cancel` at `[3536,570,42,11]` and `Forget` at
`[3620,569,40,14]`.  The first attempt at this item stopped at the menu item, found the profile still listed and the
journal empty, and reported a working control as a broken one.  Two more measurements matter for the tooling:

* pressing **Enter** does not answer that dialog (no audit line, profile still there);
* a page-sized OCR read returns the title and `cance`, and **misses the positive button entirely**.  The same frame
  with its button row cropped and read at scale 4 or 6, normal and inverted, returns `Cancel`, `Forget`, and
  `Connect` at `[3796,568]` - the last one belonging to the network list drawn *behind* the dialog.  So the harness
  reads the button row, and only presses a candidate that is the sole match, on the negative's row and within 200 px of
  it (`workflows/cosmic_settings/network_page.py:confirm_dialog`).

One more thing that measurement settled, though not in the way anyone wanted: that dialog's `Forget` **is** live and
it **is** destructive.  The by-hand pass on 10.17.91.235 answered it at about 18:31, and from then on the hub could
not reach that box at all - it had no profile left to reconnect with and no second route to be reached on.  The
delete is therefore not the unproven half of this item any more; the **join** is, and the item cannot be marked green
until a join is witnessed with the box still reachable afterwards.  What that costs is written up under "The night the
box went off the network" below, and it is now a precondition rather than a lesson.



Two things had to be measured before that cell could say **automated**, and both were wrong guesses until they were measured:

1. **"no runner survives its own network being switched off" was false.**  Both lab boxes reach the hub over
   Wi-Fi (`ip route get 10.17.89.81` -> `dev wlp131s0f0` on 10.17.90.120, `dev wlp192s0` on 10.17.91.235) and
   both have ethernet `unavailable`, so the item does cut the hub's watcher - but `scripts/lab-run.sh` starts the
   driver with `nohup setsid` on the box, every witness runs there, and the hub re-reads the box afterwards.  The
   harness asks this instead of assuming it: `harness/cosmic/network.py:detached()` opens `/dev/tty` and checks
   whether it is a session leader.
2. **the app has to be a caller NetworkManager will obey.**  Measured on 10.17.91.235 on 2026-12-29: three GUI
   `Disconnect` clicks logged
   `audit: op="connection-deactivate" … uid=1000 result="fail" reason="Not authorized to deactivate connections"`
   and changed nothing, while the same click in a window the person had opened themselves logged `result="success"`
   and the device went `activated -> deactivating`.  Same user, same binary, same card.  The difference is the
   login session the process runs in, because polkit answers `allow_active` from it and NetworkManager asks polkit:
   `nmcli general permissions` says `network-control:auth` for a process in an ssh session's cgroup and
   `network-control:yes` for the same user's process started through the user manager.  So
   `harness/cosmic/launch.py` starts COSMIC Settings with `systemd-run --user` and records the cgroup it landed in
   (`/proc/<pid>/cgroup`, read back), and both tests ask `caller_permissions()` and **skip** when the answer is not
   `yes` - a refusal there is a fact about the rig, and reporting it as a broken control is the mistake this
   measures.  `probes/network_caller_context.py` answers all of it on a box before anything destructive runs.

The connect half is driven through the **forget** path on purpose.  What a GUI `Disconnect` alone is worth was
measured on 10.17.91.235 on 2026-12-29 (run `20261230T004238Z-f6e5bf`): the click logged
`audit: op="connection-deactivate" name="TestNet" pid=4644 uid=1000 result="success"` and
`device (wlp192s0): state change: activated -> deactivating (reason 'user-requested')`, the device was still
`disconnected` with no default route 90.7 s later, and the box answered `connected TestNet` again 4 min 44 s after
the click while every join rung the harness had was refused or empty - NetworkManager put it back, and that delay is
an upper bound rather than a measured timer.  A saved profile may therefore reappear on its own, so the only state in
which the interface is known to offer `Connect` and to need the key is after a **forget**.  Forgetting is also the
item's one-way door - the profile is what held the key - which is why `network.guard()` refuses the whole item unless
the hub holds the password and a rejoin path is proven.

### Asking the box whether the settings' password is its own

`network.guard()` proves a way back exists - the named network, a held password, a working rejoin rung - but whether
the held password is the one this access point wants is a question for the box, and asking it badly produced two false
answers on 2026-12-30.  Both are on the record here because both were caused by reading a tool's output instead of
keeping the tool's answer:

* `nmcli -t` answers `field:value`.  A script that measured the whole line reported a **37-character key**, which was
  really `802-11-wireless-security.psk:` (28 characters) plus the value.
* A caller that is not allowed to read a system profile's secret is answered with the literal `<hidden>` - **eight
  characters**, sha256 `<digest of the placeholder>`, verifiable with
  `python3 -c "import hashlib; print(hashlib.sha256(b'<hidden>').hexdigest()[:12])"`.  Measuring that placeholder as a
  passphrase produced a confident note that 10.17.90.120 "keeps a different key".  It does not.

What the boxes actually hold, read where a secret is readable - as root, and through the helper's `network
compare-key` verb, which answers in sentences and never forwards a value or a digest:

| box | where its own secret is kept | its length |
| --- | --- | --- |
| 10.17.91.235 (26.04) | `/etc/netplan/90-NM-bb40a6c3-…yaml` | 10 |
| 10.17.90.120 (24.04) | `network compare-key`, and the same netplan file | 10 |

**No digest of either is recorded here, and none should be added.** This repository carried two sha256 prefixes of the
lab's key and both were deleted on 2026-12-30: the key is ten characters long, so any digest of it can be searched
back, and a digest kept "as evidence" is the same secret in a different font.  The lengths are kept because they are
what the helper answers in - a sentence about how long each side's password is, which is enough to tell a matching
profile from a stale one.

Both are the hub's `defaults.network.psk`, so no per-host password is needed for either box, and the answer the box
gives is the one the harness now uses:

```
$ printf '{"profile": "TestNet", "psk": <the settings' password>}\\n' \\
    | sudo -n /usr/local/libexec/gui-testing-privileged network compare-key
network compare-key: the caller's password and the one 'TestNet' already uses are the same characters (both 10 long)
```

Three answers are kept apart, because collapsing them is what caused the trouble (`credential_verdict` in
`harness/cosmic/reach.py`): the password is **proven** (a connect with it was witnessed on this box), it **matches**
this box's saved profile, or it is **unproven** - which includes the box being unable to say, and is never reported as
a mismatch.  Unproven is a note when a copy of the profile has been taken aside, and a refusal only when it has not:
the copy, not the diagnosis, is what makes a wrong key survivable.  To turn unproven into proven, run with
`GUI_TESTING_PROVE_NETWORK_KEY=1`: the guard attempts a connect first, which cannot strand a box that is already
connected to that network.

A saved profile answering `psk-flags: 0 (none)` says only that the secret lives in the profile's own file.  It says
nothing about whether the settings' password is right, and a profile can be stale or saved for a different access
point wearing the same name: only a connect attempt settles that.

**Nothing in this repository holds a network's key.**  The name, the password and which profile to back up are the
hub's `network.ssid` / `network.psk` / `network.profile` settings - a person enters them once on the settings page and
they become the defaults a box is given - and the item refuses outright when they are empty.  That is not a style
rule: the same value has to be typed into the GUI's password dialog *and* handed to `nmcli --ask` on the way back, so
if it lived in a test file it would also live in a bundle, and a bundle is pulled to the hub and browsed.

The ordinary shape of a reconnect, for reference against what the harness does, was confirmed on 10.17.90.120 on
2026-12-30:

```
$ nmcli device wifi connect TestNet password <the network's key>
Device 'wlp131s0f0' successfully activated with '83344eb9-…'.
```

with `state change: … -> activated (reason 'none')` afterwards and the default route still on that radio.  The
harness reaches the same end in two ways that keep the secret out of argv - `nmcli --ask` with the key on stdin for
the unprivileged rung, and the key inside the saved keyfile for the restore rung - and one way that keeps it out of
every log: the keystrokes a person would type, witnessed only by the pixels they changed.

### The night the box went off the network and stayed off

This is written because it happened, on the box this item was being developed on, and because the harness let it
happen.  Timeline, from the driver's own output and the hub:

| when (box local) | what is known |
| --- | --- |
| 18:23 | `scripts/wait_for_session.sh` reports a usable session; the by-hand pass (`/tmp/forgetandjoin.py`) starts |
| 18:31 | the driver reports the confirmation dialog's buttons, then the forget step runs |
| after that | the hub cannot reach the box: `ssh: connect to host 10.17.91.235 port 22: No route to host`, `ping` 100% loss |
| 19:1x | a sweep of every lab subnet from the hub (all of `10.17.88.0/22`) never answers ARP for the box's MAC `20:bd:1d:75:4e:d7`; its last entry is `STALE` on the hub's **Wi-Fi** |

What the box's own answer had said all along, read earlier that evening:

```
$ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev
lo:loopback:unavailable:
enp193s0:ethernet:unavailable:
wlp192s0:wifi:connected:TestNet
```

one connected device, and it is the radio the test breaks.  The wired port exists and has no cable, no carrier and no
lease - `ip -br addr` gives it no address.

The precondition that existed asked the wrong question.  It asked whether the **process** would survive losing Wi-Fi
(`harness/cosmic/network.py:detached`), and `scripts/lab-run.sh` starts the driver with `nohup setsid`, so the answer
was "yes, detached".  A detached process on a machine nobody can reach is exactly as stuck as one holding a tty.  The
right question is whether the **box** keeps a way to be reached, and that had never been asked.

Two facts made it permanent rather than temporary.  The forget had succeeded - the profile holding the key was gone -
and the join half had not completed, so NetworkManager had nothing to reconnect to.  And the harness's own way back,
`network.rejoin()` through the privileged helper, runs **on the box over ssh**: when ssh is the thing that broke, the
ladder is out of reach too.  That is not a bug in the ladder; it is the definition of the situation the ladder cannot
cover.

So item 1 now carries a hard precondition, measured at ask time (`harness/cosmic/reach.py`):

* `other_uplinks()` counts a second route only when the interface is held connected by NetworkManager, **has an IPv4
  address**, and either carries a default route or has a carrier.  A socket is not a cable, and NetworkManager
  believing in a port without a lease is not a way back - both of those distinctions are pinned
  (`tests/test_reachability.py`, mutation-checked: drop the address rule or the refusal and their own pins fail).
* `guard()` refuses the destructive half when the target is the active uplink and nothing else could carry the
  session, and names the way to accept that risk anyway: `GUI_TESTING_ALLOW_WLAN_ONLY=1`, which
  `scripts/lab-run.sh` only forwards when the caller sets it, and which it prints loudly when item 1 was asked for
  without it.

**Standing condition for item 1:** do not run it on a Wi-Fi-only box unless someone can physically reach that box's
keyboard and screen, or it has a cable in it.  Recovery from the last occurrence is a walk to the box: plug in a
cable, or log in at the console and reconnect (`nmcli --ask device wifi connect TestNet ifname wlp192s0`, with that
box's own key), then re-arm and redeploy as below.

This is not specific to that machine.  Read on the other lab box the same evening, before anything was attempted on
it:

```
$ nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev          # 10.17.90.120
wlp131s0f0:wifi:connected:TestNet
lo:loopback:connected (externally):lo
p2p-dev-wlp131s0f0:wifi-p2p:disconnected:
enp130s0:ethernet:unavailable:
enp213s0:ethernet:unavailable:
$ ip -br addr | head -4
enp130s0         DOWN
enp213s0         DOWN
wlp131s0f0       UP             10.17.90.120/22
```

two wired ports, neither with a carrier, and the Wi-Fi is the only default route - the same single-route shape.  So
the guard refuses item 1 on **both** lab boxes as they are currently cabled, and that refusal is the correct answer,
not an obstacle to route around: item 1 stays un-runnable until a box is cabled or someone stands at its screen.

### The way back that needs nobody: the profile is copied before it is deleted

Every rescue written so far - ssh, the helper's `network rejoin`, this harness itself - needs the network that the
forget just broke.  There is one that does not: a copy of the connection **and its passphrase**, taken while the
profile still exists, and a way to put the profile back that needs nobody at a screen.  It also answers the other way a
rejoin fails - a hub holding a password this access point does not want - because the copy carries the network's own
secret rather than the one in the settings.

Measured on 10.17.90.120 on 2026-12-30, on a box whose profile was **not** lost, and then with a throwaway profile that
was created, activated and deleted:

```
sudo -n /usr/local/libexec/gui-testing-privileged network backup    # stdin: {"profile": "TestNet"}
  -> network backup: from nmcli settings for TestNet ->
     /var/lib/gui-testing/profile-backups/TestNet.keyfile (299 bytes, mode 0600)
sudo -n /usr/local/libexec/gui-testing-privileged network show
  -> TestNet.keyfile 299 bytes mode=0600 mtime=…          # names and sizes, never contents
sudo -n /usr/local/libexec/gui-testing-privileged network restore  # stdin: {"profile": "TestNet"}
  -> $ nmcli -t -f NAME connection show -> rc=0 TestNet …
     $ nmcli connection up TestNet -> rc=0 Connection successfully activated
```

**The copy is synthesized, not copied off disk.**  Those boxes keep no keyfile to read: their profile lives in
`/etc/netplan/90-NM-<uuid>.yaml`, `/etc/NetworkManager/system-connections` is empty, and nmcli 1.46 has no
`connection show --format KEYFILE` (it answers `Error: --format - no such connection profile`).  So the helper asks
NetworkManager for the profile's own settings (`nmcli --show-secrets -t -f …`) and writes them in keyfile shape.  The
first version of the verb refused because the keyfile directory was empty, which is the same mistake as concluding a
network is not in a list that has not finished rendering.

**`nmcli connection load` does not work there, and says it does.**  Measured:

```
$ nmcli connection load /tmp/gui-testing-probe.keyfile
Could not load file '/tmp/gui-testing-probe.keyfile'      # and nmcli's exit status is 0
<warn> settings: load: no settings plugin could load "/tmp/gui-testing-probe.keyfile"
```

That NetworkManager stores profiles through netplan, so nothing on it reads keyfile text back.  A rescue that trusted
the exit status would have reported a restore that never happened, so the helper asks NetworkManager whether the
profile exists after the load, and where it does not, **rebuilds** it the way a person would:

```
$ nmcli connection add type wifi con-name gui-testing-probe ifname wlp131s0f0 ssid TestNet \
      802-11-wireless-security.key-mgmt wpa-psk 802-11-wireless-security.psk ""
Connection 'gui-testing-probe' (d7df6ac1-…) successfully added.
$ nmcli connection up gui-testing-probe passwd-file /var/lib/gui-testing/profile-backups/.probe-passwd
Connection successfully activated (D-Bus active path: …/ActiveConnection/8)
# then, as root: the rebuilt profile held a 10-character password, the same characters as the copy
# and a second `nmcli connection up` needed no file at all
```

The empty psk on the create and the `passwd-file` on the bring-up are one decision: the passphrase must not appear in
argv, where any local process can read it for the life of the command.  `nmcli --ask` looked like the cleaner route and
does not cover this case - `nmcli --ask connection modify <id> 802-11-wireless-security.psk` answers `Error: value for
'802-11-wireless-security.psk' is missing` - so the value goes into a `0600` file that NetworkManager reads itself and
the helper deletes in a `finally`.  The probe used its own id and uuid: a measurement that can replace the profile a box
is connected with is not a measurement worth taking.

Three things about those verbs are deliberate:

* **Which profile** is the hub setting `network.profile`, not a guess from the SSID.  On both lab boxes the profile
  name and the network name are the same word, but a connection can be saved under a name of its own, and the copy
  that matters is the profile's.  Blank falls back to the network name.
* The name is validated twice and identically (`hub/config.py:_PROFILE_ID_RE` and
  `harness/reboot/helper.py:PROFILE_ID_RE`, pinned against each other) because on the box it builds a **filename**
  inside root-owned code: `/`, `..`, spaces and metacharacters are refused, and the caller never chooses a path.
  A profile's file on disk is named by uuid, so the helper asks NetworkManager which profiles exist and which settings
  they hold rather than building a path from the id.
* The copy lives in `/var/lib/gui-testing/profile-backups`, `0700`, files `0600`, and nothing - not a frame, not a
  detection record, not this document - ever carries its contents.

`network.rejoin()` walks this as its **last** rung (test user, then the sudoers helper, then the saved profile), and a
single-route box is refused the destructive half unless a backup is already listed: the opt-in
`GUI_TESTING_ALLOW_WLAN_ONLY=1` says "someone could walk to this box"; a saved profile says the box can walk itself
home.  A profile can only be copied while it still exists, which is why the copy is the *first* thing the forget test
does - before its first click, recorded as its own artifact step, with the run skipped on a single-route box if the
copy did not happen.

**Partly measured.**  Taking the copy, and rebuilding a working profile from it with NetworkManager accepting the
activation, were both measured on 10.17.90.120 on 2026-12-30.  What has **not** been measured is using it after a real
forget, because no box has needed it yet: the only single-route boxes are the dark one and the one this runs on.  The
restore ladder is pinned offline (`tests/test_reboot_ladder.py`, `tests/test_network_item.py`,
`tests/test_reachability.py`) - including that a load answering zero while loading nothing is a rebuild, not a success -
and stays marked unproven until it rescues a box.

### The list moved, and the box joined a network the settings never named

Measured on 10.17.91.235 (26.04) on 2026-12-30: the harness read the visible list, aimed at the row for the network the
hub named, and by the time the click landed the list had **reordered** - NetworkManager sorts by signal, and a scan
arrives asynchronously - so the click fell on a different row.  The box came back connected.  It was connected to
**another network**, which in this lab looks identical from a distance because several access points take the same
passphrase.  The person at the box named which one: **`TestNetFront`**, which is in the same scan at the same signal
strength and security (the names are synthetic spellings of what the scan reported; the signal levels and
security strings are the measured ones):

```
$ nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list          # 10.17.90.120, 2026-12-30
TestNet:100:WPA2
:100:WPA2                         <- a hidden network: named by nothing, and unnameable by this list
TestNetFront:100:WPA3
TestNet:87:WPA2
TestNet Rma 2.4:82:WPA2
TestNet:70:WPA2
```

Two things follow, and neither is "the test failed":

* joining a neighbour does prove a connect works, so the run keeps that as evidence rather than discarding it.  What it
  may not do is then assert anything about the name in the settings, or leave the box there.
* a device state of `connected` cannot tell those two apart, so it is not the verdict.

Two different mistakes can aim a click at a neighbour's row, and they need different rules:

| shape | what the row read as | what stops the click |
| --- | --- | --- |
| the name read whole: `TestNetFront Connect` | no token span of `TestNet` (`row_match_kind` answers nothing) | the token-boundary rule, already in place since 2026-12-29 |
| the name split by OCR: `TestNet Front Connect` | a **perfect** match - `TestNet` is one whole token, so the rule above says "this is the network" | `harness/cosmic/network.py:name_spill`, added 2026-12-30 |

The second is the one that was missed, and it is worth stating exactly why the page cannot settle it: `Connected`,
`Connect` and the signal bars OCR reads as `7a` or `.` are decorations, and `Front` is half of a scanned name, and nothing
*inside the row* distinguishes them.  What does is the box's own scan, which names every network on its air.  So
`name_spill` is anchored, not loose: the words after the matched name, read in order, must **complete** a name this
scan reported (names here are synthetic) - `TestNet` + `Front` is exactly the scanned `TestNetFront`.  A looser rule would cost more than it
returns: "any leftover appears in another name" refuses the honest row `TestNet Connected` the moment a neighbour
starts with `Connect`, and that card is full of such rows.  Measured behaviour on that air:

| row read by OCR | `name_spill(row, "TestNet", scan)` |
| --- | --- |
| `TestNet Connect`, `TestNet Connected`, `& TestNet Connected .`, `TestNet 7a Connect` | nothing - clicked |
| `TestNet Front Connect`, `TestNet Front 7a Connect` | `TestNet-Front` - refused |
| `TestNet RMA 2.4 Connect`, `TestNet T20 Connect` | `TestNet Rma 2.4`, `NeighbourT20` - refused |
| `TestNet T200 Connect` | nothing - a longer token is not that name |
| `TestNet 5G Connect` | `TestNet5G` **only if** the scan reports that name; otherwise nothing |

The last row is the deliberate cost: if a 5 GHz variant with that spelling is really on the air, a row that could be
either is not clicked, and the item is re-run rather than a profile written for a network nobody named.  `scan_neighbours()`
is cached for 5 s for this, and **never** consulted by a pin - the pins script it, because a pin that runs `nmcli`
judges the radio of whoever is running the tests (measured: the workstation is on this lab's Wi-Fi, and an unscripted
pin silently acquired a real collision; `tests/test_network_pin_hygiene.py` now pins that rule).

What the harness does at the other ends of the click:

| where | what it asks | what it does with the answer |
| --- | --- | --- |
| before the first click | which SSID is holding this radio (`network.current_network`: the active connection's own `802-11-wireless.ssid`, plus `nmcli -t -f active,ssid dev wifi`) | records it as step `on-network`; **skips** when the box is knowingly on another SSID, because a `Disconnect` there would not be cutting this box's uplink.  "The box could not say" is kept as `unknown` and the item goes ahead - not reading an answer is not an answer |
| when aiming at a row | what the page says **now**, and which names are on the air now | re-reads and re-aims at the current row (`list_moved_before_click`, `re_aim`); refuses if the fresh read does not hold exactly one `Connect` in the named row - zero links is as ambiguous as two |
| after the join, and on the way out | is the box on the named network | step `joined-another-network` names the SSID it really landed on (`which-network-is-unknown` when it cannot say), then `expected-network` repairs to the named one through the same ladder as a box left down.  `_leave_connected` raises if the box is left off the named network, so a run that ends on a neighbour is a harness failure and not a passing row |

The offline pins are `TestTheBoxIsLeftOnTheNetworkItWasToldToUse`,
`TestTheConnectClickIsAimedAtWhatThePageSaysNow` and `TestARowThatNamesANeighbourIsNotTheNetwork`
(`tests/test_network_item.py`) plus `TestTheAimIsOneRowOrNoClick` (`tests/test_network_page_aiming.py`),
mutation-checked: clicking the coordinates from the first read, clicking the first `Connect` in an ambiguous list,
leaving a known wrong network alone, dropping the spill rule, and loosening it to a substring match each fail their
own pin.

### A window was "placed" by moving somebody else's dialog

Both halves of item 1 skipped in bundle `20261230T204146Z-2841e9` (10.17.90.120, 2026-12-30) with one summary:
`the Wi-Fi card is not showing: the Network & wireless page did not open: active_page='wifi' expected
'network-and-wireless', 0 px changed`.  Two unrelated defects were behind that line, and the first was visible to
someone standing beside the box: COSMIC Settings opened on the external output, the login-keyring prompt opened
there too, and then the **prompt** slid across the desk to the built-in output while the settings window never
moved.

**`MoveToOutput` is a compositor shortcut, so it moves whatever window has focus.** The placement path opens
Settings, finds the window on the wrong output, and presses `Super+Shift+Alt+<arrow>` (see *The geometry trap that
had to be cleared first*).  With the prompt up, three presses carried the prompt to the wanted output, and
`measure_window` - which re-derives "the window" from the largest region differing from the windowless baseline -
followed it and reported the placement as reached.  Every read and click after that was aimed at a window that had
never been placed, and the keyring answer that was typed next went into a window a placement press had just moved.
Two rules came out of it:

- the placement path brings this app's own window to the `Desktop` page **before** it presses the chord.  The
  navigation raises the app's window, and `Desktop` reads nothing the login keyring holds, so it cannot raise a
  modal; if the sidebar cannot be read, **no chord is pressed**, because a blind focused-window shortcut is exactly
  the mistake being fixed;
- a box measured after a press is followed only if it has the launched window's own size, within 8 px.  A window
  keeps its size when the compositor moves it between outputs, so size - not position - separates "this window
  moved" from "something else appeared", and the reference is the size the window *arrived* with: letting it roll
  forward is how a loop chases a dialog, agrees with it, and then calls the dialog a placement.

The keyring check still runs before the chord, and `open_settings` now files what that check found beside the
presses (`dialogs`): "no prompt was up" is an observation the bundle should carry, not an assumption the code makes.

**The second defect is the witness, not the window.** `active_page` stores the **deepest** page open, and COSMIC
does not rewrite it when the page above is already open: with the Wi-Fi card showing, the file says `wifi`, and a
click on the sidebar's `Network & wireless` row changes 0 px and leaves `wifi`.  A witness that accepts only
`network-and-wireless` refuses a desktop showing exactly the right page one level down - which is what skipped
every item on that page, twice, on a box whose screen was right.  `harness.cosmic.state.page_matches` now answers
three things (`exact`, `deeper`, `other`) from one measured table (`CONTENT_PAGE_IDS`: `wifi` lives under
`network-and-wireless`), and `go_to_page` records which of the three it got.  `deeper` satisfies the navigation and
does not pretend the card is closed.

Pinned by `TestMovingTheWindowToAnotherOutput` and `TestPlacementSpendsOneLaunch` (`tests/test_display_randr.py`:
the page change precedes the chord; no chord without it; a differently-sized box is named in the record and the
attempt stops rather than pressing into the same dialog again; a 1-2 px frame difference is the same window) and
`TestThePageWitnessKnowsHowDeepItIs` (`tests/test_cosmic_state.py`).  Three placement mutations joined
`scripts/mutate_network_witness_pins.py`, and its pin set now includes the placement module - the item was lost by a
placement attempt, not by a networking rule.

**The same page holds the other half of the hazard: a second click on `Wi-Fi` is a click on the switch.** The card
page draws its own row labelled `Wi-Fi` - the radio toggle, read at y 332 in bundle `20261230T201421Z-2cc0cf` - so
`open_subpage("Wi-Fi")` run against an already open card has no parent-page row to click and would aim at the
toggle, turning the radio off in the act of opening the page.  On a Wi-Fi-only box that is the uplink, and it is the
same shape as the placement bug: a click whose target depends on a page state nobody asked about.  `open_wifi_page`
now reads `active_page` (one file, the daemon's own words) before deciding to click, and records which of the three
ways it reached the card applies: `opened by this click`, `already open: no click sent`, `not open`.  Pinned by
`TestOpeningTheCardNeverPressesTheSwitch` (`tests/test_network_card_sections.py`) and mutated by
`the-card-row-is-clicked-even-when-the-card-is-open`.

### The card reorders once a second, and the connect half of item 1 is aimed at a moving list

Bundle `20261230T205852Z-39b4e8` (10.17.90.120, 2026-12-30) is the first run of item 1 that ended with verdicts
instead of skips:

```
passed   test_disconnect_is_witnessed_by_networkmanager      (item 1, first half)
passed   test_the_wifi_switch_turns_the_radio_off_and_on     (the added switch item)
failed   test_forgetting_a_network_and_join_again            (item 1, second half)
```

The failure is a finding about this card, not a passing row read wrongly.  The assertion says the page's `Connect`
joined a **neighbour** that takes the same passphrase, and the two frames the hunt archived -
`items/network.forget_and_join_again/debug/009-…` and `010-…`, about a second apart - show why the aim could not be
right:

| | first read | second read |
| --- | --- | --- |
| the row the aim wanted | drawn at y 425 | drawn at y 278 (**147 px**) |
| what sits in slot y 425 | the wanted network | a different network |

The harness did everything the previous day's rule told it to: it re-read, saw the row had moved, re-based the aim by
294 px, and clicked - and the list moved again inside the interval a re-read takes.  `Connect` links are drawn at the
same x in every row (measured x 3264, 52 px wide in all of them), so a wrong row means a wrong join, and a wrong join
writes a new saved profile: `profiles_after_join` recorded the neighbour, and the box came back on it.  The witnesses
caught all of it - `joined-another-network` named the SSID, `on_expected: false` refused the verdict, and
`cleanup/expected-network` repaired it, confirmed afterwards by the box's own `connection show --active`.

**A re-read cannot fix a race that is shorter than a read, so the card is asked to stop moving first.**
`workflows/cosmic_settings/network_page.py:wait_for_settled_list` reads the card until two consecutive reads agree -
same set of rows, every row within `SETTLE_TOLERANCE_PX` (4 px: above the 1-2 px OCR box jitter of an unchanged card,
far below the ~24 px row pitch that means a row changed place) - up to 18 s at 3 s apart, sending no input.  If the
card never settles, **no click is sent**: the refusal carries the reads, the wait and the largest shift, because "the
list would not hold still" is a different claim from "the network is not there".  The read that proved the card had
settled is also the read the aim comes from - reading again would make the coordinates older than the freshest ones
that exist.

Pinned by `TestTheCardHasToStopMovingBeforeAPointIsAimedAtIt` (`tests/test_network_card_sections.py`, 25 pins in that
module now): the measured pair of reads is not a settled pair; 2 px of OCR jitter is; a network appearing or vanishing
means the scan changed even if the survivors sit still; the settling call precedes the click in the live code; the
settled read is the one used; a card that keeps moving reports the wait and sends nothing.  Three mutations - clicking
through an unsettled card, never asking the card to settle, and settling and then re-reading anyway - are in
`scripts/mutate_network_witness_pins.py`.

**The same rule then passed on the clean box, and the wrong-network join was ruled a finding rather than a failure.**
Run `item1-235-1412` (bundle `20261230T211807Z-e844c7`, 10.17.91.235, 26.04) came back 3/3: the disconnect, the radio
switch, and `test_forgetting_a_network_and_joining_again` with the join landing on the network the hub named.  The settle
rule is therefore not a theory - the connect half of item 1 has been witnessed by NetworkManager's own state, on a box
with no strays in range.

Run `item1-settled-1406` (bundle `20261230T211317Z-75325e`, 10.17.90.120, 24.04) joined the prefix-neighbour **again**,
with the settle rule in place: that box still had the two strays the earlier run created, and a list with three
near-identical names sorts more than twice.  The ruling from the person running the lab settled what the verdict should
be: *"even if it connects to the wrong network, the ability to connect to a network satisfies the checklist item, so we
can accept that and just clean up afterward."*  So the test's verdict block now reads in that order:

* a join that produces a saved profile and an activated connection **settles the item**, whichever network it landed on;
* landing on the named network is recorded as the better outcome, and landing elsewhere records
  `joined-another-network` - a finding in the bundle, visible, and not a reason to call the control broken;
* a join that leaves **no saved profile at all** stays fatal, because then the page's `Connect` did nothing;
* a card that cannot answer which networks exist is still a skip, never a pass.

**The repair has an order, and the order came from a measurement.**  Deleting the profile that is currently `ACTIVE`
deactivates it, and on a Wi-Fi-only box that is the only uplink: the harness cut its own link by cleaning up first.  So
`ensure_expected_network` runs before the stray goes - home first, then delete - and the thing protected from deletion
is **the named network**, not everything that was in the list beforehand.  Protecting the whole before-set is what left
the strays undeletable on 10.17.90.120 afterwards: a leftover profile is a hazard, not a protected resource.

Deleting a saved profile is root's work (`nmcli connection delete` answers `Insufficient privileges` to the test user -
measured on that box after the run), so `harness.cosmic.network.delete_profile` ladders nmcli -> the reboot helper's
`network delete` verb -> the witness list, and refuses two things by name: anything that is not a profile identifier
(`PROFILE_ID_RE`), and the active connection.  The sudoers grant the arm step installs is argument-unrestricted, so the
new verb needs no new grant - but the **helper snapshot on the box has to be deployed** for the verb to exist there,
which is why the in-run delete on 10.17.90.120 is only proven by the next run, whose deploy step refreshes it.

Pinned by `TestAJoinOfAnotherNetworkIsAcceptedAndCleanedUp` and `TestTheHelpersDeleteVerb`
(`tests/test_network_item.py`, 83 pins in that module now): an accepted wrong join still records the finding, still
repairs home before deleting, and never deletes what it just joined; the helper's verb refuses a name that is not a
profile id and refuses the active one.

What this does **not** claim: the accept-and-cleanup path is proven end to end only on the box that has strays to
clean, and that run's delete went through the unprivileged path and was refused.  Item 1 itself is met - both halves
witnessed on 10.17.91.235 - and the wrong-network join is now a recorded finding about the lab's air, not an open
checklist gap.


Decided on 2026-12-30, and written down because the two numbers answer different questions.  When the harness cannot
**detect** the network it was told to use, it re-reads the card: `NOT_FOUND_WAIT_S = 5.0` between reads,
`NOT_FOUND_READS = 12` reads as a floor, and `DETECT_BUDGET_S = 300.0` as the ceiling - so a hunt that finds nothing
runs to about five minutes rather than to the floor, and a hopeless case still ends.  The same budget applies to the
blank-card wait (`BLANK_REREADS`/`BLANK_WAIT_S` are the same two values), because an empty list is the extreme case of
the network not being there.

The measurements that make waiting the right response, not caution:

* `Visible networks` is seen empty for minutes while the radio stays connected, and **fills in by itself**;
* the join half of item 1 asks for the network this run **just forgot**, so its row is legitimately gone for a while;
* the scan itself is unstable in size and order - 11 BSSIDs on one call, 8 on the next, the lab's SSID twice at
  different signal levels - so one read is a sample, not a fact.

The wait spends **reads only**.  No rescan trigger has ever been measured on this page, and every way of hurrying it
that was tried - scrolling a half-drawn card, clicking a kebab that may already be open - risks landing on a control,
which on this page means disconnecting or forgetting a network nobody agreed to break.  Two exceptions, both about
not lying:

* **an unreadable page is not hunted.**  `read_rows` now reports `readable: False` when there is no frame or no OCR,
  and the wait stops after one read: "I could not read it" is not "it is not there", and spending five minutes on it
  turns one fault into a five-minute silence.
* **the refusal quotes the wait.**  `_refusal_note` says which refusal it was - unread, blank, declined-for-naming-a-
  neighbour, or absent-after-N-reads-and-M-seconds - and a successful aim records `hunt_reads` and `waited_s`, so a row
  that took four minutes to appear is not reported as a card that showed it immediately.

Pinned by `TestWaitingForANetworkToAppear` (`tests/test_network_page_aiming.py`): the numbers themselves, the floor,
the ceiling with a scripted clock, waits only **between** reads, no clicks while waiting, the late row being aimed at
without restarting the hunt, the unread page stopping at one read, and `TestWaitingOutABlankList` for the menu path.
Mutations - stopping at the floor, ignoring the floor, skipping the sleep, sleeping after the last read, hunting an
unread page, or not waiting in `aim_row`/`reconnect_row`/`open_row_menu` - each fail their own pin.

### The hub decided, and the box was never told

The same item skipped twice on 2026-12-30 with the hub's own refusal (`this hub has not named a network for the
item`), on a hub whose settings page had named a network and held its key two days earlier.  The hub was right and the
reason was still misleading,
because the box was reading a `gui-testing/config.json` that `setup.sh` had written on 2026-12-29, with no `network`
section at all.

The difference is **how the run was started**:

* a run submitted **from the hub** pushes its settings onto the box first (`hub/worker.py:push_dut_config`) - the
  network to break, its key, the login password, the vision endpoint;
* a **hand-driven** run (`scripts/lab-run.sh`) deploys code, arms the box and starts the suite.  None of that delivers
  settings, so a box set up before the network settings existed runs under a stale file forever.

`scripts/hub_push_settings.sh <hub-target> <box-ip>` closes that gap using the hub's own code path, run **on the hub**,
reading the store root off the running service rather than guessing it (a `Store()` with no `GUI_TESTING_HUB_ROOT`
silently makes a second, empty store at `~/hub/store` and then reports "no settings saved" about a hub that has plenty -
measured, on the way to writing the script).  It answers in sections, key **lengths**, digests and file modes, never
values.

**A pushed file was not a private one.**  `push_argv` set `umask 077`, and the hub's own record said "0600 on the box".
The file was **0664**: `umask` decides the mode of a file that is *created*, and `cat >` leaves an existing file's mode
alone, so the mode `setup.sh` chose survived every later push.  That file holds this lab's Wi-Fi passphrase and the
login password.  The command now `chmod 600`s the path, `push_dut_config` **reads the mode back** with `ssh_stat_mode`,
records it as `box_mode`, and says `NOT private (want 600)` in the record when it is not - a claim about an intention is
not a measurement.  `harness/config/config.py:settings_provenance()` is the box-side half: when a section comes back
empty it reports which file was read, whether it exists, its mode, its age and its sections, so "unset on the hub" and
"never delivered to this box" are different sentences.  `tests/test_settings_delivery.py` pins all of it, and each
mutation (drop the `chmod`, report the mode `umask` was asked for, stay quiet about a wide mode, drop the mode from the
provenance) fails its own pin.


Item 1 can leave a box unreachable, so the way back has to be a procedure and not a hope.  Both halves were
measured on 10.17.91.235 on 2026-12-30, in this order:

```
# 1. put the box on a clean overlay, from the box itself
immutable switch init            # NOT `@base` or `@overlay-recovery`: measured, neither carries
                                 # /etc/netplan at all, so a Wi-Fi-only box cannot come home from them.
                                 # `@overlay-init` carries the same TestNet netplan file, and it did
                                 # rejoin `TestNet` by itself after the reboot.
reboot

# 2. prove the box is itself again
immutable status                 # Running: @overlay-init
nmcli -f DEVICE,TYPE,STATE,CONNECTION device     # wlp192s0 wifi connected TestNet
ip route get 10.17.89.81         # the hub, over the Wi-Fi link

# 3. the hub's key is not in a fresh overlay's ~/.ssh/authorized_keys: put it back, or the hub's own
#    settings push (hub/worker.py:push_dut_config) fails with `Permission denied (publickey,password)`
#    and the box runs under whatever config.json it already had - which here was none.

# 4. deliver the hub's settings through the hub's own path, then arm the box
scripts/hub_push_settings.sh <hub-target> <box-ip>  # from the workstation: ssh to the hub and push FROM THERE,
#                                                    because the store holding the passphrase lives on the hub (0600)
#                                                    and never on this machine.  A hand-driven run does NOT do this
#                                                    by itself - only a hub-submitted run pushes settings - and
#                                                    skipping it is what made item 1 skip with "the hub has not named a
#                                                    network" on a hub that had.  It prints lengths/modes, not values,
#                                                    and warns if the landed file is not 0600.
cd ~/gui-testing && ./setup.sh                       # sudo needs `-A` + SUDO_ASKPASS from a non-tty ssh
                                                     # session: sudo-rs on 26.04 does not cache a credential
                                                     # across processes, so `printf pw | sudo -S -v` is
                                                     # forgotten a second later
.venv/bin/python scripts/check_setup.py --suite cosmic-settings     # run it with the venv python: with
                                                     # /usr/bin/python3 it also reports opencv missing
printf '%s\n' "$PASS" | ssh box 'cd gui-testing && GUI_TESTING_SUDO_STDIN=1 ./pytest.sh --setup-only'
                                                     # never add -t: the script reads stdin itself and a
                                                     # remote tty echoes the passphrase back
reboot; scripts/wait_for_session.sh                  # then `mkdir -p ~/logs`, which a fresh overlay lacks:
                                                     # without it the arm log and the run log both die with
                                                     # "No such file or directory" and the driver still prints
                                                     # `started` (scripts/lab-run.sh now makes it)

# 5. only then, the item itself
.venv/bin/python probes/network_caller_context.py    # the preconditions, answered by the box
RUN_DESTRUCTIVE_TESTS=1 scripts/lab-run.sh <host> <log> "cosmic-settings/test_network_disconnect_rejoin.py -q -rs"
```

### Bluetooth (3)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| device connects | bluetooth page -> the device row -> Pair/Connect | `bluetoothctl info <mac>`, `org.bluez` `Connected` | **blocked**: adapter is powered (`Powered: yes`) but `bluetoothctl devices` is empty - nothing is paired or in range |
| paired device disconnect & reconnect | same row -> Disconnect -> Connect | same | **blocked** as above |
| paired device forget & reconnect | same row -> Forget Pair -> pair again | `org.bluez` device list before/after | **blocked** as above |

One device with a known MAC, left paired and charged near the box, turns all three into automatable
items.  The harness side is otherwise ready.

### Desktop - Wallpaper (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| clicking a different wallpaper switches to it immediately | desktop page -> wallpaper picker -> a thumbnail | `CosmicBackground*/v1/*`, the `wallpapers` state file, and a full-desktop pixel diff | **automatable** |
| leaving the page and coming back does not change the wallpaper | wallpaper -> another page -> back | same, before/after must be byte-identical | **automatable** |

### Desktop - Appearance (4)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| dark/light: COSMIC app switches immediately, GNOME app after restart | appearance page -> mode control | `CosmicTheme.Mode/v1/*`; for the "immediately" half, a pixel diff of an open COSMIC window; for the GNOME half, open a GTK app, switch, restart it, diff again | **automatable** (slow: the restart half needs a second pass) |
| accent colour | appearance page -> accent control | the config key that appears (namespace inferred as `CosmicTk`, key not yet located) + a pixel diff of a window's accent | **automatable** |
| roundness, and that it does not change colour mode | appearance page -> roundness control | the key that appears, plus asserting the colour-mode and accent keys are unchanged - the item says "does not affect other aspects of the theme", which is a second assertion, not a screenshot | **automatable** |
| interface density | appearance page -> density control | the key that appears + measured widget sizes before and after | **automatable** |

### Desktop - Panel (2) and Dock (4)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| enable tiling; "automatically hide panel" takes effect immediately | **Super+Y** (`ToggleTiling`, session state - tiling writes **no** config key, so `CosmicComp/v1/autotile_behavior` is not the witness), then Desktop -> Panel -> `Automatically hide panel` | `com.system76.CosmicPanel.Panel/v1/autohide` (`Never` <-> `OnOverlap`), tiling from the window's box width (1911/1920 on 24.04, 1706/1707 on 26.04 vs 1032 floating), and a pixel diff of the panel strip **on the output the window is on** - measured 22771 px on 24.04, 18149 px on 26.04, `cosmic-panel` pid unchanged | **automated, passed on 24.04 and 26.04** (`test_panel_autohide.py`) |
| disable tiling; maximize a window; auto-hide still immediate | tiling off, then **Super+M** (`Maximize` - Super+Up is `Focus(Up)`, not maximize), then the switch | same; the maximized box measures `[1920,32,1920,1168]` on 24.04 and `[2560,32,1707,1035]` on 26.04, and the strip diff across the switch is 3324 px / 3507 px | **automated, passed on both** |
| enable tiling; "automatically hide dock" immediate | **Super+Y**, then Desktop -> Dock -> `Automatically dock hide` | `com.system76.CosmicPanel.Dock/v1/autohide` + a pixel diff of the dock strip (`edge="bottom"`, one output): 63355 px on 24.04, 58376 px on 26.04 | **automated, passed on both** (`test_dock_autohide.py`) |
| disable tiling; maximize; dock auto-hide immediate | same, with Super+M | same: 10857 px on 24.04, 11034 px on 26.04 | **automated, passed on both** |
| changing position on screen | dock page -> position control | `CosmicPanel.Dock/v1/*` + the dock's measured position from a frame | **automatable** |
| all Style settings take effect as expected | dock page -> each style control | one sub-case per control, each with its own pixel witness | **automatable**, and it is *N* assertions, not one - the harness must enumerate the controls it found on the page |

`CosmicComp/v1/autotile_behavior` is measured present.  `CosmicPanel`, `CosmicPanel.Panel` and
`CosmicPanel.Dock` are measured namespaces with no written keys yet, so the exact key per control is
gap 3 below - and the pixel band witness does not depend on finding it.

### Displays (2)

Both need a second output, which the box now has. The page's own words were read by OCR:
`Drag displays to rearrange them`, `23.1" HDMI-A-1 external display`, `18.0" laptop display`,
`Enable display`, `Mirroring`, `Don't mirror`.

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| plug in a second display; rearrange by dragging | displays page -> drag one display tile onto another | `cosmic-randr list` positions before/after (`Position: 0,0` vs `1920,0`) | **automatable**. Note the recursion: dragging *changes the layout*, so the click geometry has to be re-read after the drag, not cached. |
| display mirroring works | displays page -> `Mirroring` | `cosmic-randr list` mirror state, plus identical content in both output halves of a frame | **automatable** |

### Sound (7)

Page words read (probe `20261225T012201Z-da3269`, 24.04, with the line each sits on):
`Output volume 40` (y 298), `Output device` (y 348), `Balance Left —●— Right` (y 397, **no number on the row** -
its ends are the words), `Amplification` (y 440) with its caption `Allows raising the volume to 150%`,
`Input volume 100` (y 555), a second `Amplification` (y 648), `Applications` (y 734), `Device profiles` (y 806).
No `Mute` word anywhere on the page, so a mute control there is icon-only and belongs to the set-of-mark path.
Devices measured: two sinks (`alsa_output.pci-0000_01_00.1.hdmi-stereo` and `…80_1f.3.analog-stereo`) and the
matching sources, so profile changes have something to change between - and the row under test has to be compared
with the device `pactl get-default-sink` names, not with whichever alias resolves.

The witness is **`pactl`, not the `wpctl` this table used to predict**: `wpctl inspect @DEFAULT_AUDIO_SINK@` on
this box answers `audio.channels = "2"` and nothing else channel-shaped, while `pactl list sinks` answers per
channel (`Volume: front-left: 26214 / 40% / -23.88 dB, front-right: …`), plus `Balance:`, `Mute:` and
`Base Volume:`.  `harness/cosmic/audio.py` is the one reader of it.

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| output and input volume sliders work independently | press each row where its value belongs, then drag if the press missed | the row's printed percent against `pactl`'s per-channel percent, and that a press on one row leaves the other device's percent alone | **automated** as `added.sound_output_volume`, `added.sound_input_volume`, `added.sound_volumes_independent` (`tests/cosmic-settings/test_sound_volume.py`) |
| output balance works and not reset by the volume slider | press the balance row to one side, then drive the volume row | `pactl`'s **two channel percents** and its `Balance:` - asserted in that order, and the channel *ratio* has to survive the volume change | **wired** as `added.sound_balance_works` and `added.sound_balance_after_volume` (`tests/cosmic-settings/test_sound_balance.py`): the row prints no number, so the press is a fraction of the row's own measured track.  No verdict yet - the 2026-12-28 attempt (bundle `20261228T215233Z-2c45a6`) failed at `setup.sound_page`, and items under a failed setup are cascade-failed, not judged |
| amplification toggles work | press the row's label (measured: the label at `[815, 448]` is the point that acts) | **`~/.config/cosmic/com.system76.CosmicAudio/v1/amplification_sink`**, whose value flips.  The witness this table predicted - `Base Volume:` moving above 0 dB - **does not move**: measured 2026-12-25, a click that wrote `amplification_sink: true` left `Base Volume: 65536 / 100% / 0.00 dB` and both channel volumes exactly as they were.  What the switch raises is the ceiling the volume row may reach, which is what its caption says | **automated** as `added.sound_amplification_switch` and `added.sound_amplification_ceiling` (`tests/cosmic-settings/test_sound_amplification.py`) |
| device profiles change and reflect on the main Sound page | profile control -> another profile | `pactl list cards` active profile + the page's own text after re-OCR | **automatable** |
| applications using sound appear on the Applications sub-page | start two **named** probe streams, open the sub-page | the stream names in the page OCR and in `probe_streams()` (per-sink-input state keyed by `application.name`) | **wired** as `added.sound_apps_streams_visible` (`tests/cosmic-settings/test_sound_applications.py`), first run pending |
| application volume/mute affects only the selected stream | set each stream's slider, both directions; streams set up at 50, aimed at 30 | that sink-input's volume changed via `settled_stream`, the **other stream's and the sink's** unchanged; restore by `pactl set-sink-input-volume` on the witnessed index | **wired** (volume half) as `added.sound_app_volume_only_selected`; the mute control is unmeasured and stays unwired |
| closing a playback stream removes it from the sub-page | `stop_stream` one named stream | gone from `probe_streams()` and from the page OCR while the other stream survives | **wired** as `added.sound_apps_stream_removal`, first run pending |

Two locator facts this page settled, because both would have produced a confident wrong verdict:

* **the two volume rows share the word `volume`** (x 855 on the output row, x 843 on the input one), so a row must
  be named as the whole phrase - `Output volume`, `Input volume`.  Asking for `Volume` takes the leftmost token,
  which is the input row: an "output volume" test written that way would have driven the microphone and reported
  success;
* **two rows carry the single word `Amplification`**, at y 440 and y 648, both at the same x.  The band locator
  takes the topmost and says so in its note, and the verdict is confirmed by **which key moved** - the output row
  writes `amplification_sink`, the input row `amplification_source`.

### Power & Battery (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing power mode takes effect and is reflected by the top panel applet | power page -> one of the four modes read by OCR (`Extended battery life`, `Balanced`, `Quiet performance and moderate power usage`, `High performance`) | `system76-power profile` (daemon active) **and** `net.hadess.PowerProfiles ActiveProfile`, plus OCR of the panel band for the applet icon | **automatable** - and this is the item where this harness already has system76-power coverage, so the GUI half and the CLI half meet here |

### Input Devices - Touchpad (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| all click behaviour settings work as expected | input devices page -> Trackpad -> each click-behaviour control | the config key each control writes (not yet located; found by act-then-diff of `~/.config/cosmic`) | **partial**: applying and reading back the setting is automatable; the "as expected" half needs finger events. The device is present (`i2c_designware.3-event-mouse`). **Decided 2026-12-28: this half stays manual** - a uinput multi-touch device was rejected (a virtual device exercises libinput, not the sensor; dotool's virtual mouse is not touch input at all). |
| all scrolling settings work as expected | same, scrolling controls | same | **partial**, same reason |

### Applications (2)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing the default terminal affects Super-T | applications page -> default terminal | `xdg-settings` / the config key, then press Super-T and witness a terminal window appearing | **automatable** |
| global shortcuts in X11 applications work (e.g. Discord) | set a shortcut, then press it inside an X11 app | `CosmicSettings.Shortcuts/v1` for the setting; the effect needs an X11 client | **wired** (effect half) as `shortcuts.global_x11` (`tests/cosmic-settings/test_global_shortcuts_x11.py`): a synthetic Xlib grabber (`probes/x11_grab_witness.py`, chord Super+Ctrl+Alt+F10) is the substitute for Discord, and the summary says so in those words so nobody reads it as the checklist's example app.  The application-shaped version the box's owner uses by hand is OBS Studio start/stop recording, still unmeasured.  The **setting** half - writing and reading back `CosmicSettings.Shortcuts/v1` - is not written in this tree |

### Time & Language - Date & Time (5)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing time zone works | date & time page -> time zone | `timedatectl show -p Timezone --value` (currently `America/Denver`) | **automatable** |
| 24-hour time takes effect in the Settings preview, the top panel and the lock screen | the 24-hour switch | `CosmicAppletTime/v1/military_time` (present, 5 bytes) + OCR of the panel clock + a capture while locked | **automatable for two of three**, then blocked on one question: does `cosmic-screenshot` return the lock screen rather than refusing? Not yet measured. |
| seconds take effect in the preview and on the panel | the seconds switch | `CosmicAppletTime/v1/show_seconds` (watched `'false' -> 'true'` on 2026-12-29: the applet page's switch at `[3320, 424]`, level with the `Seconds` word at `[3062, 419]`) + panel clock OCR showing `HH:MM:SS` twice, one second apart | **automatable** |
| first day of week takes effect in the Calendar applet | the control | `CosmicAppletTime/v1/first_day_of_week` (present, 1 byte) + OCR of the opened calendar popover.  Note the control is **not** a switch: the applet page's `First day of week` row has no toggle shape near it (nearest shape 196 px away, measured), so the aim has to come from whatever that row really is - a dropdown, like `Device profiles` on the sound page | **automatable** |
| turning date on/off for the applet works | the control | `CosmicAppletTime/v1/show_weekday` (measured 2026-12-29: the key is **absent** by default, one click on the switch at `[3320, 375]` stores `'true'`, a second click stores `'false'`, and only removing the file restores the absence the box was found in) + the panel clock OCR showing or hiding the date | **automatable** |

### System & Accounts - About (1)

| checkbox | action | witness | verdict |
| --- | --- | --- | --- |
| changing hostname works (check terminal prompt) | system page -> About -> the **pencil icon** on the `Device name pop-os` row.  Clicking the row's *label* does **not** focus the entry: it puts the caret in Settings' search field, and the content area becomes search results (`Hardware model` leaves the page) - that is what made an earlier red look like a product fault.  Commit with **Tab**; Enter activates a control on this page | `hostnamectl --static` `pop-os` -> `pop-os-gt` and back, plus the row's own band: 332 px repainted on 24.04 (aim x 3303), 383 px on 26.04 (aim x 3624).  The terminal-prompt half is **not** witnessed by the test - it records the shell prompt as a follow-up rather than asserting it | **automated, passed on 24.04 and 26.04** (`test_system_hostname.py`) |

## Tally

| verdict | count | of 36 |
| --- | --- | --- |
| automatable now, on this box, with an out-of-band witness | 28 | 78% |
| partial - setting applied and read back, the behaviour half needs something extra | 3 | 8% |
| blocked on hardware or a device | 3 | 8% |
| waiting on one measurement (lock-screen capture) | 1 | 3% |
| needing a detached runner because it cuts its own link | 1 | 3% |
| **of the 28: asserted by the suite, and green on 24.04 and 26.04** (items 7, 11, 12, 13, 14, 26, 36) | 7 | 19% |

The last row is a subset of the first, not an extra category.  Those seven ids are asserted end to end today
and the run record and `docs/checklist-coverage.md` carry their numbers.  Two more ids are asserted but do
**not** pass, and stay visible rather than being moved to a skip: item 32 (`time.twenty_four_hour_everywhere`)
is green in the Settings preview and **red on the 24.04 panel**, where the clock kept reading `12:15PM` at 2 s,
20 s and 45 s after the toggle while the same read passes on 26.04; and item 33
(`time.seconds_in_preview_and_panel`) skips as a recorded gap because no seconds control could be found on the
Date & time page.

The three blocked items are the Bluetooth ones: the adapter is powered, but `bluetoothctl devices`
is empty - nothing is paired or in range.  A pairable device left charged near the box takes that
list to zero, and the X11-shortcuts item becomes automatable once a substitute client is chosen and
named in the result.

## What has been built and proven since this map was written

Four tools, currently in the side project (`~/ui_detect_eval`) and destined for the framework as a
`harness/som` module plus `tests/cosmic_settings/`:

| tool | what it does | measured |
| --- | --- | --- |
| `layout.py` | `cosmic-randr` to Output objects, the logical union, per-output frame→`mouseto` conversion, and an **unreachable** verdict for a point on another output | 8 offline tests; reproduces the 695 px miss |
| `settings_app.py` | open COSMIC Settings, measure its window, re-read the layout every call | `frame_matches_layout: true` on a two-output box |
| `settings_nav.py` | walk the sidebar by OCR word, witnessed by `active_page` | **10/10** pages, `changed_px` 29k-80k each, 108 s |
| `settings_control.py` | act on one named control, with witness commands and a `~/.config/cosmic` diff before and after | power mode green, 24.6 s |

### Item 26 (Power & Battery) is green

> Changing power mode takes effect and is reflected by top panel applet. - the GUI and daemon half

```
click 'High performance'   -> system76-power profile      Balanced -> Performance
                            -> PowerProfiles ActiveProfile balanced  -> performance
--revert Balanced           -> both back; cleanup back_to_baseline; 24.6 s, 5 captures
```

`wrote_config: false` - power mode is daemon state, not a cosmic-config key, so a test for this
control must assert on the daemon.

### Two rules that only measurement could give

1. **A correct click often changes something somewhere else.** Clicking the `High performance`
   radio changed two 16x16 rings - `[2720,506]` newly filled and `[2720,449]` emptied - and neither
   box contains the aim point `(2768,511)`.  The framework's existing "a changed region must contain
   the aim point" check would have called this correct click a miss, so `effect_summary()` reports
   `changed_at_aim` *and* `changed_at_other_control`, and the witness commands carry the verdict.
2. **A control's indicator is not its label.** `Balanced` OCRs at x~2754 while its ring sits at x
   2720-2736, so matching a repaint to a control needs a row band (`row_band()`), not the word box.

Both are the same lesson the calculator runs taught in a different guise - `landed` is necessary and
not sufficient - now quantified on a settings page.

## Issue regression probes

cosmic-settings has ~71 open issues plus a long closed list, and one label the maintainers use -
`needs-testing` - that says "please lock this in".  Probes below are written against **an issue's
own steps**, so they are red while the bug is present and green once it is fixed.  Four have been
run on the 24.04 COSMIC box (`10.17.90.120`, `cosmic-settings 1.12.0`); the rest are the map.

| issue | what it reports | the probe | witness | measured / expected |
| --- | --- | --- | --- | --- |
| [2006](https://github.com/pop-os/cosmic-settings/issues/2006) `bug`, `needs-testing` (closed) | pressing a digit with a shortcut selected crashed the app | sidebar `Input devices` → row `Keyboard` → row `View and customize shortcuts` → category `System` → a shortcut row → press `1` | `pgrep -x cosmic-settings` before and after, plus the page still having words | **green**: 1→1 process, 65 words after, 47,857 px changed by the key. The frame after the press shows a **`Replace`** conflict popover, which is the proof the recorder was live - the state the crash needed |
| [1573](https://github.com/pop-os/cosmic-settings/issues/1573) (closed) | no default selection visible for Click Behavior / Scrolling | `Input devices` → `Touchpad`, then count filled radio marks per group band | one filled 16x16 accent disc per radio group (an unselected radio draws no accent at all) | **green**: one disc in each band, `[2720,612]` and `[2720,909]`, area 176 each |
| [1102](https://github.com/pop-os/cosmic-settings/issues/1102) (closed) | the Displays page showed no connected monitors at all | `Displays`, then compare tiles to `cosmic-randr list` | tiles/tabs on the page vs the compositor's enabled outputs | **green**: 2 tiles for 2 enabled outputs. Observation, not an assertion: the built-in's tab reads `18.0" laptop display` with no `eDP-1` in its text |
| [889](https://github.com/pop-os/cosmic-settings/issues/889) (closed) | display tiles should be numbered from 1, and screens identifiable | same page, read the tile digits | OCR of the digits inside the tiles | **not yet witnessed**. The tiles visibly show `1` and `2` in the capture, but the OCR pass returned no digit tokens there, so this build looks fixed while the probe cannot say so |

### The accent rule, which the probes nearly got wrong

The first version of the radio check looked for cyan pixels.  That is wrong twice over: the accent
is a **user setting** (issue [2357](https://github.com/pop-os/cosmic-settings/issues/2357) is about
it resetting), and a witness that breaks on a theme change fails *silently* - it reports "nothing is
selected" for a page that is drawing correctly.  So `accent.py`:

* `configured_accent()` asks the config.  Measured on this box: **no accent key is written at all**
  (8 keys exist under `~/.config/cosmic`, none theme-related), so the answer is `stored: false` - the
  default is in effect.  Which key the Appearance accent control writes is still unlocated; the act-then-diff probe on that page is how it gets pinned, and that probe is also the 2357 test.
* `dominant_accent()` asks the frame: the modal saturated hue inside a UI box *is* the accent in
  use (measured `rgb(60,123,134)`, hue bin 94).
* `accent_marks()` matches by **hue, not colour distance** - COSMIC draws switches with a gradient,
  so one switch is not one RGB, and a colour tolerance that works on cyan clips bars on another
  theme.  A filled radio is then a disc (16x16, ≥55% fill, ≥60 px); an on switch is a bar
  (48x24); a window border is neither, which is what the first version got wrong.
* every run logs `describe()` - the colour and whether it was derived - so a reader can see what a
  check assumed instead of having to trust it.

`fixtures/touchpad_radio_groups*.png` pin this: the same measured page, one copy with its hue
shifted to a red accent, and the same two discs are found in both.

### Probes worth writing next, by issue

| issue | the test in one line | verdict for the harness |
| --- | --- | --- |
| [2178](https://github.com/pop-os/cosmic-settings/issues/2178) open | set 24-hour time, change region, the panel clock must still be 24-hour | **automatable, expected red now**: `CosmicAppletTime/v1/military_time` + panel-band OCR, which already reads `Dec 21, 1:53PM` on both outputs |
| [2357](https://github.com/pop-os/cosmic-settings/issues/2357) open | set an accent, click the neighbouring appearance controls, the accent must survive | **automatable, expected red**, and it is also how the accent config key gets located |
| [2330](https://github.com/pop-os/cosmic-settings/issues/2330) open | the accent swatch list must not contain duplicate colours | **automatable**: enumerate swatches by shape, dedupe by colour |
| [2352](https://github.com/pop-os/cosmic-settings/issues/2352) open | adding a startup app must not blank the page | **automatable**: word count in the content box after the add; a blank page is a low word count, which is exactly what OCR measures |
| [2331](https://github.com/pop-os/cosmic-settings/issues/2331) open | the display rectangle must survive the smallest resolution | **automatable**, and it is a drag/dropdown test: `cosmic-randr mode` state + the tile still present |
| [2350](https://github.com/pop-os/cosmic-settings/issues/2350) open | the Sound page must show the Input section | **automatable canary**: the page's words must contain the input section whenever `pactl list sources` is non-empty |
| [2324](https://github.com/pop-os/cosmic-settings/issues/2324) open | changing a special-character option must not switch the keyboard layout back to the primary | **automatable**: two layouts configured, then `CosmicComp/v1/xkb_config` before and after |
| [2301](https://github.com/pop-os/cosmic-settings/issues/2301), [2239](https://github.com/pop-os/cosmic-settings/issues/2239), [2287](https://github.com/pop-os/cosmic-settings/issues/2287) closed | search + navbar toggle, navbar toggle with a sidebar open, absurd window size | **automatable crash family**: the steps, then process-alive plus content-word-count witnesses. 2287 needs the drag/resize verb |
| [2316](https://github.com/pop-os/cosmic-settings/issues/2316) closed | an already-added startup app must not appear in the Add list | **automatable**: add one, reopen the picker, the app's name must not be in the list |
| [1628](https://github.com/pop-os/cosmic-settings/issues/1628) closed | typing special characters into a field must work | **automatable**: type into the hostname/device-name field, then OCR the field and `hostnamectl --static` |
| [2179](https://github.com/pop-os/cosmic-settings/issues/2179) closed | a "show day of week" toggle must take effect in the panel clock | **automatable**: config key + panel-band OCR (the band already reads `Dec 21, 1:53PM`) |
| [2283](https://github.com/pop-os/cosmic-settings/issues/2283) closed | the icon-theme row must show the theme that is actually set | **automatable**: the row's text vs the configured icon theme |
| [1660](https://github.com/pop-os/cosmic-settings/issues/1660) closed | volume must not reset to 100% at every boot | **automatable with the reboot ladder**: `wpctl get-volume` before reboot, after boot, assert preserved |
| [1434](https://github.com/pop-os/cosmic-settings/issues/1434) `needs-testing` open | the Panel page's `Show on display` must not be empty after a monitor goes away | **automatable with care**: `cosmic-randr disable HDMI-A-1` instead of a cable pull, then read the dropdown, then re-enable. Needs the recovery path written down first, because disabling an output changes the click geometry under the harness |
| [1408](https://github.com/pop-os/cosmic-settings/issues/1408) `needs-testing` open | the "confirm monitor change" dialog must be clickable | **automatable**: `cosmic-randr mode` to trigger it, then find and click `Confirm`, witness = the mode stuck |
| [773](https://github.com/pop-os/cosmic-settings/issues/773) `needs-testing` closed | cosmic-settings must not eat CPU when bluetoothd cannot start | **automatable but invasive**: mask `bluetoothd`, open the Bluetooth page, sample CPU. Reversible with `systemctl unmask` |
| [636](https://github.com/pop-os/cosmic-settings/issues/636) closed | Mouse primary-button swap must work as expected | **partial**: the setting and its key are readable; the behaviour needs a real mouse |

## Harness gaps to close before writing tests

1. **Per-step geometry re-read. Closed** by `settings_app.open_settings()`: the layout comes from
   `cosmic-randr` on every call, because the Displays items change the layout by dragging.  Still to
   do: re-read *within* a multi-step test, not only at launch.
2. **Focus is part of the state. Closed** in behaviour: `layout.to_norm` returns `reachable=False`
   and `click_frame` refuses to send, logging why.  Still to do: an explicit focus step (click the
   target window first) for anything that has to run on the non-focused output.
3. **Act-then-diff for config keys. Closed** by `settings_control.snapshot_config()` /
   `diff_config()`: snapshot `~/.config/cosmic` and `~/.local/state/cosmic`, act, diff, and record
   the key that appeared.  Measured so far: power mode writes **no** key (it is daemon state), and no
   accent key exists on a box where the accent was never changed - which is why the diff has to be
   reported even when it is empty.
4. **Per-output panel and dock bands.** Applet witnesses need the band of *each* output, derived
   from `cosmic-randr`, not a fixed pixel strip - the same class of bug as the old hard-coded
   `1920` width in the side project.
5. **A detached execution path** for anything that drops the network.
6. **The drag verb, proved.** The Displays and Sound items are all drags (display tiles, sliders,
   balance).  A drag is `buttondown`, paced `mousemove`, `buttonup`; on two outputs the pacing has
   to be in the focused output's space.  Nothing in this checklist should be attempted until a drag
   is demonstrated with a witness.
7. **Lock-screen capture** must be measured before the lock-screen half of the 24-hour item can be
   claimed.
8. **Never assume a colour.** The accent is a user setting, so a check that looks for cyan fails
   silently on another theme - it reports "nothing is selected" for a page drawing correctly.
   `accent.py` reads the configured accent when one is written and otherwise derives the modal
   saturated hue from the frame, matches marks by **hue** rather than colour distance (COSMIC
   gradients switches, so one switch is not one RGB), and logs the colour it used.  Pinned by two
   fixtures of the same measured page in two accent colours.
9. **A section heading is not a control.** COSMIC settings pages put a bold heading above a
   container whose rows carry chevrons; clicking the heading changes ~100 px of hover and nothing
   else.  Navigation must target the row's own words (`View and customize shortcuts`, not
   `Keyboard shortcuts`), aim across the row's middle, and record the frame delta of each hop so a
   dead click is visible in the evidence instead of being carried forward as progress.
10. **A regression probe has to be able to fail on the buggy build.**  The 2006 probe reaches the
    shortcuts page, selects a row and presses a digit, and the app survives - but "survives" is only
    a regression test if the same steps crashed the affected build.  The frame after the press shows
    the `Replace` conflict popover, which is the evidence the key-binding recorder was live, the
    state the issue says the crash needed.  Confirming the probe really is red on a buggy
    `cosmic-settings` needs an older package, and that is the one thing these probes cannot show on
    a fixed box.
