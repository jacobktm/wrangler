#!/usr/bin/env python3
"""What does the Network & wireless page actually draw, and how far does it move while you read it?

Checklist item 1 is the one `not-automated` line this harness has never tried:

    - [ ] Able to disconnect from and connect to a network.

The reason recorded for it on 2026-12-28 was "no runner that survives its own network being switched
off".  Measured 2026-12-29, that reason is half wrong: both lab boxes reach the hub **over Wi-Fi**
(`ip route get 10.17.89.81` -> `dev wlp131s0f0` on 10.17.90.120, `dev wlp192s0` on 10.17.91.235) and
both have their ethernet `unavailable`, so forgetting the active network does cut the hub's watcher -
but the pytest process itself does not die with it: `scripts/lab-run.sh` starts the driver under
`nohup setsid` and every `run_witness` runs on the box.  So the checkbox is automatable, and what is
actually missing is measurements of the page.  This probe makes them and clicks nothing it was not told
to click.

Four questions, because a test written without them would be a guess:

1. **The list reorders, and the same name can appear twice.**  Measured on 10.17.91.235 on 2026-12-29,
   the box's own scan (`nmcli -t -f SSID,SIGNAL,IN-USE,SECURITY dev wifi list`) returns eleven BSSIDs in
   signal order, and `TestNet` **twice** - once at signal 100 not in use, once at signal 75 marked
   `*` in use.  So "click the row called `TestNet`" is not one address.  The probe reads the page twice
   with a measured interval between the frames and reports, per SSID it can match, how far its row moved
   in that interval: that is the drift an aim has to survive.
2. **Where the 2-second budget really goes.**  Injecting a click costs ~0.1 s (`mouseto` + `click`);
   what eats the budget is that a frame is seconds old by the time tesseract has read it.  So capture,
   OCR and locate are timed separately, and the report prints the frame's age at the moment an aim would
   be ready next to the measured drift over that age.  The vision model is not in this path at all:
   one colour-mark pick measured 47-274 s (`workflows/cosmic_settings/settings.py`, `harness/gui/locate.py`),
   which is fifty to a hundred times the whole budget.
3. **The password dialog says nothing about which network it belongs to** - reported by the person
   driving the box, and checkable here: `--aim SSID` clicks one row, archives the frame it clicked from
   **and** the dialog frame as evidence, prints the dialog's words and whether the SSID appears among
   them, then presses Escape.  If the SSID is not in those words, the pair of archived frames is the
   only record of which row was clicked, which is why the test has to archive both.
4. **Is the row below the fold?**  With eleven BSSIDs the list may not fit, so the target is hunted with
   the harness's own scroll loop (`reveal_word`) and the scroll count is printed.  Scrolling is a wheel
   event: it moves the view, not the box's state, and the config diff at the end of this probe proves it.
5. **The networks are one level deeper than the sidebar page, and a keyring dialog sits on them.**
   Measured on 10.17.91.235 (26.04) on 2026-12-30: `go_to_page("network")` reaches
   `active_page='network-and-wireless'`, whose rows are `Wi-Fi Connected >`, `Wired Cable unplugged >` and
   `VPN`; clicking the `Wi-Fi` row takes `active_page` to `wifi` and draws the access points
   (`@ TestNetFront Connect`, `TestNet Rma 2.4 Connect`, and `7 & testnet Connected e` for the in-use one;
   names in these transcripts are synthetic).  A first run of this probe stopped at the sidebar page and reported **0 of 21 SSIDs matched** - the
   honest reading of that is "the harness was not looking at the list", not "the network is not in the list".
   On a box armed for autologin the keyring is locked, so the card also opens with
   `Authentication required / The login keyring did not get unlocked when you logged into your computer` and a
   `Password:` field; the probe cancels it (Escape, the dialog's own Cancel - no password is ever typed) and
   says that it did, because a GUI join has to answer what happens to a network secret while the keyring is
   locked.

What is never clicked: a row whose words match the SSID that is `IN-USE` in the box's own scan.  On a
box whose only uplink is that radio, clicking the uplink's row is the run that needs the detached-runner
design, and this probe is not it.  `--aim` refuses it and says so.

| verdict | meaning |
| --- | --- |
| `page read, N row(s), M of K scan SSID(s) matched` | the page is readable and its rows are addressable |
| `list reordered between reads` | an aim is stale after this long - the number printed with it |
| `list did not reorder in Ns` | a read-then-click within that window is safe on this box today |
| `target found after N scroll(s)` | the row is below the fold and how far down |
| `dialog does not name the network` | the two archived frames are the only record of the click |
| `page not reached` | the Network page could not be opened - nothing here is a product claim |
| `no OCR` | tesseract could not read the page; "cannot read" is not "not there" |

Run: ``.venv/bin/python probes/network_rows.py`` (reads and scrolls only), or
``--ssid TestNetFront`` to point the measurement at one network, or
``--aim TestNetFront`` to click that network's row and archive the dialog, or
``--out DIR`` for the bundle root.
"""
import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness.artifacts import RunArtifacts  # noqa: E402
from harness.cosmic import network  # noqa: E402
from harness.cosmic.displays import positions  # noqa: E402
from harness.cosmic.rows import content_box, control_aim  # noqa: E402
from harness.cosmic.state import CONFIG_ROOT, STATE_ROOT, run_witness, snapshot_config_contents  # noqa: E402
from harness.dotool import key  # noqa: E402
from harness.gui.ocr import OcrUnavailable, find_phrase, words_in_region  # noqa: E402
from workflows.cosmic_settings import CosmicSettingsWorkflow, network_page  # noqa: E402

ITEM = "network.wifi_rows"
#: the field list for a machine-readable scan.  `IN-USE` is the column that says "this is the uplink",
#: which is the one thing a test must refuse to click on a Wi-Fi-only box.
SCAN_FIELDS = "SSID,SIGNAL,IN-USE,SECURITY"
#: the witnesses that state how this box is reached, so the refusal rule below is a measurement and not a
#: guess: the default route's interface, and NetworkManager's own account of its devices.
CONTROL_PATH_COMMANDS = ("ip route show default",
                        "nmcli -t -f DEVICE,TYPE,STATE,CONNECTION dev",
                        "nmcli -t -f NAME,TYPE,DEVICE connection show --active")
#: how far apart the two page reads are spaced when measuring drift.  Shorter than a person's click
#: reaction and longer than an OCR pass, so the drift printed for it is in the range that matters.
DRIFT_INTERVAL_S = 1.0
#: words that mean this row is a section, not a network: navigation is allowed on these, never on a network.
SECTION_WORDS = ("connections", "profiles", "hidden", "hotspot", "vpn", "settings")
#: The row inside the `Network & wireless` page that holds the access-point list.  Measured on
#: 10.17.91.235 (26.04) on 2026-12-30: the sidebar page shows `Wi-Fi Connected >`, `Wired Cable unplugged >`
#: and `VPN`, and clicking `Wi-Fi` takes `active_page` from `network-and-wireless` to `wifi`, where the
#: networks are.  A first run of this probe stopped at the sidebar page and matched **0 of 21** scanned
#: SSIDs - the page it read had no networks on it at all, which is the difference between "the network is
#: not in the list" and "this harness was not looking at the list".
#: the control words the Wi-Fi card draws on its rows, measured on the same box: `Connect` on a network the
#: box is not on, `Connected` on the one it is.  A test that wants to forget or disconnect needs to find the
#: word that is actually drawn, and `Forget` was **not** seen anywhere on this card - so that step is still
#: unmeasured, and saying so is the point of listing what was.
CONTROL_WORDS = ("connect", "connected", "disconnect", "forget", "cancel", "unlock")


def restore(root: Path, contents: dict[str, bytes]) -> dict:
    """Put a config/state tree back to a recorded snapshot, in this probe's own words.

    Current HEAD has `harness.cosmic.state.restore_config_contents` for exactly this, and the box's
    checkout predates it (measured 2026-12-29 on 10.17.91.235: no such function in its `state.py`).  A probe
    that imports a helper the box does not have is a probe that cannot run, so the ~ten lines are carried
    here, with the same rule the harness uses: rewrite what changed, delete what appeared.
    """
    base = Path(root).expanduser()
    wrote, removed = [], []
    for name, payload in (contents or {}).items():
        path = base / name
        if not path.is_file() or path.read_bytes() != payload:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payload)
            wrote.append(name)
    after = snapshot_config_contents(base)
    for name in sorted(set(after) - set(contents or {})):
        try:
            (base / name).unlink()
            removed.append(name)
        except OSError as error:
            print(f"  could not remove {name}: {error}", flush=True)
    return {"rewritten": wrote, "removed": removed}


def flat(text: str) -> str:
    """The letters and digits of a word, lower-cased: what survives tesseract mangling a separator.

    `TestNetFront-2.4G` reaches this code as `TestNetFront-2` `.` `4G` or as `TestNetFront` `OAFront`, and
    comparing flattened strings is the weakest claim that still identifies a row.  It is not equality:
    `TestNet` flattened is a substring of `TestNetFront`, so a match is always reported with the way
    it was made and with every SSID it could be.
    """
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def scan() -> list[dict]:
    """The box's own account of the visible networks, read over `nmcli` (read-only).

    `nmcli -t` separates fields with `:`, and an SSID may contain one, so a line with more fields than
    asked for is reported as unparsable rather than guessed at: a network this probe cannot name is a gap
    it states, never a network it drops silently.
    """
    answer = run_witness(f"nmcli -t -f {SCAN_FIELDS} dev wifi list")
    rows, unparsable = [], []
    for line in (answer.get("stdout") or "").splitlines():
        fields = line.split(":")
        if len(fields) != len(SCAN_FIELDS.split(",")):
            if line.strip():
                unparsable.append(line)
            continue
        ssid, signal, in_use, security = (value.strip() for value in fields)
        if not ssid:
            unparsable.append(f"{line}  (empty SSID: a hidden network)")
            continue
        rows.append({"ssid": ssid, "signal": signal, "in_use": in_use == "*", "security": security})
    if unparsable:
        print(f"  scan lines this probe could not name ({len(unparsable)}):", flush=True)
        for line in unparsable:
            print(f"    {line}", flush=True)
    print(f"  scan: {len(rows)} BSS(s), in use: "
          f"{[row['ssid'] for row in rows if row['in_use']] or 'none recorded'}", flush=True)
    return rows


def control_path() -> None:
    """Print how this box is reached, because a forget test that ignores it disconnects the harness."""
    print("control path (a test must refuse to forget any network in this list):", flush=True)
    for command in CONTROL_PATH_COMMANDS:
        answer = run_witness(command)
        print(f"  $ {command}", flush=True)
        for line in (answer.get("stdout") or answer.get("stderr") or "").splitlines():
            print(f"    {line}", flush=True)


def rows_of(words, *, tolerance: int = 12) -> list[dict]:
    """Group words into screen rows by vertical centre, left to right.

    `content_words` throws coordinates away and `find_phrase` groups only for one label at a time, so a
    probe that has to describe a whole list does its own grouping - the same y-centre rule `find_phrase`
    uses, stated here so the two can be compared.
    """
    lines: list[dict] = []
    for entry in words:
        centre = entry.box[1] + entry.box[3] // 2
        placed = False
        for line in lines:
            if abs(line["y"] - centre) <= tolerance:
                line["words"].append(entry)
                line["y"] = sum(w.box[1] + w.box[3] // 2 for w in line["words"]) // len(line["words"])
                placed = True
                break
        if not placed:
            lines.append({"y": centre, "words": [entry]})
    for line in lines:
        line["words"].sort(key=lambda entry: entry.box[0])
        line["text"] = " ".join(entry.word for entry in line["words"])
    return sorted(lines, key=lambda line: line["y"])


def match_rows(rows: list[dict], ssids: list[str]) -> dict[str, list[dict]]:
    """Which screen rows read as which SSID, and how sure that reading is.

    `word` means one OCR word flattens to the whole SSID - the strong case; `tokens` means a run of adjacent words
    concatenates to it, which is what happens when OCR breaks a hyphenated name apart.  Both come from
    :func:`harness.cosmic.network.row_match_kind`, so the probe and the eventual test answer with the same rule:
    the earlier version of this function used plain containment, and on 2026-12-29 it reported the lab's own
    `TestNet` as matching six rows on this card, which is an artefact of the rule, not a fact about the page.
    A row matching two SSIDs is still reported under both, because that is real ambiguity.
    """
    out: dict[str, list[dict]] = {}
    for ssid in ssids:
        for line in rows:
            kind = network.row_match_kind(line["text"], ssid)
            if not kind:
                continue
            target = flat(ssid)
            first = next((entry for entry in line["words"] if target in flat(entry.word)), line["words"][0])
            out.setdefault(ssid, []).append({
                "y": line["y"], "x": first.box[0], "text": line["text"],
                "matched_by": kind,
                "aim": list(control_aim(first.box)),
            })
    return out


def print_matches(matches: dict[str, list[dict]], *, limit: int = 40) -> None:
    shown = 0
    for ssid, hits in sorted(matches.items()):
        for hit in hits:
            ambiguous = ""
            print(f"    {ssid!r} y={hit['y']:<5} x={hit['x']:<5} via={hit['matched_by']:<4} "
                  f"aim={hit['aim']} row={hit['text']!r}{ambiguous}", flush=True)
            shown += 1
            if shown >= limit:
                print(f"    ... {len(matches)} SSID(s) listed, rows truncated at {limit}", flush=True)
                return


def timed_read(workflow, *, step: str) -> dict:
    """One page read, timed in the three parts, with the frame it read.

    The age of the frame when an aim is ready is the number a 2 s budget is judged against: everything
    after the capture is bookkeeping, so `age_ms` is how long the screen has had to move under the point
    that is about to be clicked.
    """
    started = time.monotonic()
    frame, _ = workflow._shoot(ITEM, "detect", step)
    captured = time.monotonic()
    if frame is None or not workflow.window:
        return {"frame": None, "words": [], "capture_ms": int((captured - started) * 1000),
                "ocr_ms": 0, "locate_ms": 0, "age_ms": 0, "note": "no frame or no window"}
    box = content_box(workflow.window)
    try:
        words = words_in_region(frame, box)
    except OcrUnavailable as error:
        return {"frame": frame, "words": [], "box": box, "note": f"no OCR: {error}"}
    ocr_done = time.monotonic()
    located = rows_of(words)
    read_done = time.monotonic()
    return {"frame": frame, "words": words, "box": box, "rows": located,
            "capture_ms": int((captured - started) * 1000),
            "ocr_ms": int((ocr_done - captured) * 1000),
            "locate_ms": int((read_done - ocr_done) * 1000),
            "age_ms": int((read_done - started) * 1000)}


def drift(first: dict[str, list[dict]], second: dict[str, list[dict]], *, interval_ms: int) -> list[dict]:
    """How far each named network's row moved between the two reads, in pixels and per second."""
    report = []
    for ssid, hits in sorted(second.items()):
        before = first.get(ssid) or []
        for hit in hits:
            near = min(before, key=lambda entry: abs(entry["y"] - hit["y"]), default=None)
            moved = abs(hit["y"] - near["y"]) if near else None
            report.append({"ssid": ssid, "y": hit["y"], "previous_y": near["y"] if near else None,
                           "moved_px": moved,
                           "px_per_s": round(moved * 1000 / interval_ms, 1) if moved is not None else None})
    return report


def hunt(workflow, ssid: str) -> dict:
    """Scroll until the network's row is readable, and count the scrolls it took."""
    hunt_words = ssid.split()[0] if ssid.split() else ssid
    if hasattr(workflow, "reveal_word"):
        return workflow.reveal_word(hunt_words, item_id=f"{ITEM}.hunt")
    return {"found": False, "word": hunt_words, "note": "this checkout has no reveal_word"}


def row_control(line: dict) -> str:
    """Which control word this row draws, measured from the row's own words."""
    words = [entry.word.lower() for entry in line["words"]]
    for control in CONTROL_WORDS:
        if control in words:
            return control
    return ""


#: the read-only commands that say what this caller may do to NetworkManager.  `nmcli general permissions`
#: is NetworkManager's own answer about the caller, worth more than a guess about polkit.
PERMISSION_COMMANDS = ("nmcli general permissions",
                       "pkcheck --action-id org.freedesktop.NetworkManager.settings.modify.system "
                       "--process " + str(os.getpid()))
POLKIT_ACTION = "org.freedesktop.NetworkManager.settings.modify.system"
#: the desktop session's own actor: the applet that changes networks without asking for a password is the
#: benchmark for what the GUI path may do, and `pkcheck` can be asked about it read-only.
SESSION_ACTORS = ("cosmic-session", "cosmic-comp", "cosmic-settings")


def rejoin_capability() -> None:
    """Print what a rejoin would be allowed to do, before any design promises one.

    The ladder this test needs ends in ``nmcli device wifi connect <SSID> password <PSK>``, so the question is
    whether the process that has to run it is authorised.  Measured on 10.17.91.235 on 2026-12-29:

    * `nmcli general permissions` -> `settings.modify.system  auth` and `enable-disable-wifi  no`, for a plain
      ssh caller **and** for the same caller with the desktop's session bus in its environment, so the launch
      context changes nothing and an ssh-driven `nmcli` cannot modify a system connection;
    * `pkaction` -> `settings.modify.system` is `auth_admin_keep` at every implicit level, while
      `settings.modify.own` is `yes` when inactive: a caller may touch **its own** connections and no others;
    * the lab's own profile is system-wide (`connection.permissions: --`) with `psk-flags: 0 (none)`, which is
      why a rejoin needs the password from settings: forgetting deletes the profile that held the secret.

    Nothing here is clicked, created or deleted.  `--probe-privileges` is the flag that would try a write.
    """
    print("what a rejoin is allowed to do (read-only):", flush=True)
    for command in PERMISSION_COMMANDS:
        answer = run_witness(command)
        print(f"  $ {command}", flush=True)
        for line in (answer.get("stdout") or answer.get("stderr") or "").splitlines()[:24]:
            print(f"    {line}", flush=True)
    for actor in SESSION_ACTORS:
        found = run_witness(f"pgrep -x {actor} | head -1")
        pid = (found.get("stdout") or "").strip()
        if not pid:
            continue
        answer = run_witness(f"pkcheck --action-id {POLKIT_ACTION} --process {pid}")
        print(f"  the GUI actor {actor} (pid {pid}) for {POLKIT_ACTION}: "
              f"{answer.get('answer') or 'no answer'}", flush=True)
        break
    active = run_witness("nmcli -t -f NAME,TYPE connection show --active | grep 802-11-wireless | head -1")
    profile = (active.get("stdout") or "").split(":")[0].strip()
    if not profile:
        print("  no active wireless profile named by NetworkManager - this box is not on Wi-Fi right now",
              flush=True)
        return
    answer = run_witness("nmcli -f connection.permissions,connection.autoconnect,"
                         "802-11-wireless-security.psk-flags,802-11-wireless-security.key-mgmt "
                         f"connection show '{profile}'")
    print(f"  the active wireless profile {profile!r}:", flush=True)
    for line in (answer.get("stdout") or answer.get("stderr") or "").splitlines():
        print(f"    {line}", flush=True)


def probe_privileges() -> None:
    """Try one inert write and one delete, to answer what the read-only commands only imply.

    Asked for by name, never by default: it creates a saved profile that is **never activated** and then
    deletes it, so the radio and the running connection are untouched either way.  What it settles is whether
    `nmcli` may create and remove a profile as this caller at all - the difference between a rescue that runs
    as the test user and one that needs the armed helper's `sudo -n` grant.
    """
    name = f"harness-probe-{os.getpid()}"
    print(f"PROBE --probe-privileges: creating saved profile {name!r} (never activated), then deleting it",
          flush=True)
    created = run_witness(f"nmcli connection add type wifi ifname '*' con-name {name} ssid {name}")
    print(f"  add rc={created['returncode']} {created.get('answer')}", flush=True)
    deleted = run_witness(f"nmcli connection delete {name}")
    print(f"  delete rc={deleted['returncode']} {deleted.get('answer')}", flush=True)
    left = run_witness(f"nmcli -t -f NAME connection show | grep -c '^{name}$'")
    print(f"  profile still present: {(left.get('stdout') or '?').strip()}", flush=True)


def aim_and_archive(workflow, workflow_frame_read: dict, hit: dict, *, ssid: str) -> dict:
    """Click one network's row, archiving the frame it came from *and* the dialog that follows.

    The instruction this exists for: the password box gives no indication of which network was clicked.
    If the scan's words do not contain the SSID, the pair of archived frames is the only record of what
    was clicked, so both are saved with `evidence=True` and the aim, the row's words and the frame's age
    are saved beside them as a detection record.
    """
    before, _ = workflow._shoot(ITEM, "action", f"row-{flat(ssid)}", evidence=True)
    aim = tuple(int(value) for value in hit["aim"])
    clicked = workflow._click_frame(aim[0], aim[1], note=f"network row {ssid!r}", item_id=ITEM)
    time.sleep(1.2)
    dialog, _ = workflow._shoot(ITEM, "verify", "dialog", evidence=True)
    words = []
    if dialog is not None and workflow.window:
        try:
            words = words_in_region(dialog, content_box(workflow.window))
        except OcrUnavailable as error:
            print(f"  dialog: no OCR ({error})", flush=True)
    text = " ".join(entry.word for entry in words)
    names_it = flat(ssid) in flat(text)
    record = {"ssid": ssid, "aim": list(aim), "row_words": hit["text"], "matched_by": hit["matched_by"],
              "click": clicked, "dialog_words": [entry.word for entry in words][:120],
              "dialog_names_the_network": names_it,
              "frame_age_ms_at_click": workflow_frame_read.get("age_ms")}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(ITEM, "action", record, step="aim-archive")
    print(f"  dialog words: {text[:300]!r}", flush=True)
    print(f"  dialog names {ssid!r}: {names_it}", flush=True)
    if not names_it:
        print("  VERDICT: dialog does not name the network - the two archived frames are the only "
              "record of which row was clicked", flush=True)
    key("esc")
    time.sleep(0.6)
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ssid", action="append", default=[],
                        help="measure this network's row specifically (repeatable).  Default: every SSID "
                             "the box's own scan reports.")
    parser.add_argument("--aim", metavar="SSID", default="",
                        help="click this network's row and archive the dialog.  Refused if the network is "
                             "IN-USE: on a box whose only uplink is Wi-Fi, that row is the harness's own "
                             "connection and clicking it needs the detached-runner design.")
    parser.add_argument("--probe-privileges", action="store_true",
                        help="create one saved profile that is never activated, then delete it, to answer "
                             "whether nmcli may write at all as this caller.  Off by default.")
    parser.add_argument("--out", default="/tmp/probe-runs", help="bundle root (default /tmp/probe-runs)")
    args = parser.parse_args()

    artifacts = RunArtifacts.create(args.out, metadata={"probe": "network_rows", "ssid": args.ssid,
                                                        "aim": args.aim})
    #: Every exit below that happens **before a page was read** finalizes as `unknown`, and that choice is the
    #: project's rule, not a formality: the artifact store accepts `failed`, `passed` and `unknown` and rejects
    #: anything else, and "Settings did not open", "no OCR" and "another driver is on this desktop" are this
    #: probe's limits, not findings about the Network & wireless page.  A `failed` bundle here would put a
    #: harness gap on a checklist line about connecting to a network.
    print(f"BUNDLE {artifacts.run_dir}", flush=True)
    workflow = CosmicSettingsWorkflow(artifacts=artifacts)

    #: Refuse a second driver on the same desktop: two of them clicking one screen produce numbers that
    #: describe neither run, and a drift figure from a page someone else was scrolling is worthless.
    busy = run_witness("pgrep -af 'pytest|probes/'")
    others = [line for line in (busy.get("stdout") or "").splitlines()
              if "network_rows.py" not in line and "pgrep" not in line]
    if others:
        print("VERDICT: page not reached - another driver is on this desktop:", flush=True)
        for line in others:
            print(f"  {line}", flush=True)
        artifacts.finalize(status="unknown")
        return 2

    print(f"arrangement: {positions()}", flush=True)
    control_path()
    rejoin_capability()
    if args.probe_privileges:
        probe_privileges()
    networks = scan()
    #: One target per **name**, not per BSS.  Measured on 10.17.91.235 on 2026-12-30: the scan lists `TestNet`
    #: three times (signal 97, 92, and 71 marked `*`) while the card draws it once, so passing the scan's
    #: 21 BSSIDs at the page would ask the same question three times and report one row as several matches -
    #: which the ambiguity check below would then call an ambiguous aim.
    targets = list(args.ssid) or list(dict.fromkeys(row["ssid"] for row in networks))
    in_use = {row["ssid"] for row in networks if row["in_use"]}

    tree_before = snapshot_config_contents(CONFIG_ROOT)
    state_before = snapshot_config_contents(STATE_ROOT)
    print(f"config files before: {len(tree_before)}, state files before: {len(state_before)}", flush=True)

    workflow.close_settings(item_id=ITEM)
    if not workflow.open_settings(item_id=ITEM).success:
        print("VERDICT: page not reached - Settings did not open", flush=True)
        artifacts.finalize(status="unknown")
        return 1
    walked = network_page.open_wifi_page(workflow, item_id=ITEM)
    print(f"wifi card: {walked.summary}"
          f"{'  (keyring dialog cancelled)' if (walked.data or {}).get('keyring_dialog_dismissed') else ''}",
          flush=True)
    if not walked.success:
        print(f"VERDICT: page not reached - {(walked.data or {}).get('stage')}: {walked.summary}", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="unknown")
        return 1

    first = timed_read(workflow, step="read-1")
    if first.get("note"):
        print(f"VERDICT: no OCR - {first['note']}", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="unknown")
        return 2
    print(f"read 1: capture={first['capture_ms']}ms ocr={first['ocr_ms']}ms "
          f"locate={first['locate_ms']}ms age_at_aim={first['age_ms']}ms words={len(first['words'])}",
          flush=True)
    print(f"rows on the Wi-Fi card ({len(first['rows'])}):", flush=True)
    for line in first["rows"]:
        control = row_control(line)
        print(f"    y={line['y']:<5} {line['text']!r}"
              f"{f'  [{control}]' if control else ''}", flush=True)
    print("  (the card draws one row per SSID; the scan's duplicate BSSIDs are not duplicate rows - measured "
          "2026-12-30: `TestNet` appears 3 times in `nmcli dev wifi list` and once on this card)", flush=True)
    first_matches = match_rows(first["rows"], targets)
    print("rows matched to scan SSIDs (first read):", flush=True)
    print_matches(first_matches)
    ambiguous = {ssid: hits for ssid, hits in first_matches.items() if len(hits) > 1}
    for ssid, hits in sorted(ambiguous.items()):
        print(f"  AMBIGUOUS: {ssid!r} reads at {len(hits)} rows (y "
              f"{', '.join(str(hit['y']) for hit in hits)}) - a name is not an address on this page",
              flush=True)

    section_rows = [line["text"] for line in first["rows"]
                    if any(word in line["text"].lower() for word in SECTION_WORDS)]
    print(f"rows that read as sections rather than networks: {section_rows}", flush=True)

    time.sleep(DRIFT_INTERVAL_S)
    second = timed_read(workflow, step="read-2")
    if second.get("note"):
        print(f"VERDICT: no OCR on the second read - {second['note']}", flush=True)
        workflow.close_settings(item_id=ITEM)
        artifacts.finalize(status="unknown")
        return 2
    interval_ms = first["age_ms"] + int(DRIFT_INTERVAL_S * 1000) + second["age_ms"]
    second_matches = match_rows(second["rows"], targets)
    moved = drift(first_matches, second_matches, interval_ms=interval_ms)
    print(f"read 2: capture={second['capture_ms']}ms ocr={second['ocr_ms']}ms "
          f"rows={len(second['rows'])} (reads {interval_ms}ms apart)", flush=True)
    moved_rows = [entry for entry in moved if entry["moved_px"]]
    for entry in moved:
        print(f"    {entry['ssid']!r} y={entry['previous_y']} -> {entry['y']} "
              f"moved={entry['moved_px']}px rate={entry['px_per_s']}px/s", flush=True)
    if moved_rows:
        worst = max(moved_rows, key=lambda entry: entry["moved_px"])
        print(f"VERDICT: list reordered between reads - {worst['ssid']!r} moved {worst['moved_px']}px in "
              f"{interval_ms}ms ({worst['px_per_s']}px/s); a frame {first['age_ms']}ms old is already off "
              f"by about {int((worst['px_per_s'] or 0) * first['age_ms'] / 1000)}px when OCR finishes",
              flush=True)
    else:
        print(f"VERDICT: list did not reorder in {interval_ms}ms - a read-then-click inside that window "
              "was safe on this box at this moment, which is a measurement of one moment, not a property",
              flush=True)

    #: Below the fold: the scan sees eleven BSS, and the window shows what fits.  A target that is not
    #: readable on the first read is a scroll question, not an absence.
    for ssid in (args.ssid or []):
        if first_matches.get(ssid):
            print(f"{ssid!r} was readable without scrolling", flush=True)
            continue
        found = hunt(workflow, ssid)
        print(f"{ssid!r}: {json.dumps(found)[:400]}", flush=True)
        if found.get("found"):
            again = timed_read(workflow, step="after-hunt")
            hits = match_rows(again["rows"], [ssid]).get(ssid, [])
            print_matches({ssid: hits})

    if args.aim:
        ssid = args.aim
        if ssid in in_use:
            print(f"REFUSED --aim {ssid}: it is the IN-USE network, and on this box that row is the "
                  "harness's own uplink; this probe does not cut its own wire", flush=True)
        else:
            hits = match_rows(second["rows"], [ssid]).get(ssid, [])
            if not hits:
                print(f"REFUSED --aim {ssid}: no row on this page reads as that network", flush=True)
            elif len(hits) > 1:
                print(f"REFUSED --aim {ssid}: {len(hits)} rows read as it (y "
                      f"{', '.join(str(hit['y']) for hit in hits)}); the aim would be a guess", flush=True)
            else:
                aim_and_archive(workflow, second, hits[0], ssid=ssid)

    config_diff = {key: (tree_before.get(key), snapshot_config_contents(CONFIG_ROOT).get(key))
                   for key in set(tree_before) | set(snapshot_config_contents(CONFIG_ROOT))
                   if tree_before.get(key) != snapshot_config_contents(CONFIG_ROOT).get(key)}
    state_diff = {key: (state_before.get(key), snapshot_config_contents(STATE_ROOT).get(key))
                  for key in set(state_before) | set(snapshot_config_contents(STATE_ROOT))
                  if state_before.get(key) != snapshot_config_contents(STATE_ROOT).get(key)}
    print(f"config tree changed: {sorted(config_diff) or 'nothing'}", flush=True)
    print(f"state tree changed: {sorted(state_diff) or 'nothing'} "
          "(the active_page file is expected: it records which page is open)", flush=True)
    if config_diff:
        print(f"config restored: {json.dumps(restore(CONFIG_ROOT, tree_before))[:300]}", flush=True)

    print(f"VERDICT: page read, {len(first['rows'])} row(s), "
          f"{len(first_matches)} of {len(targets)} target SSID(s) matched by name", flush=True)
    workflow.close_settings(item_id=ITEM)
    artifacts.finalize(status="passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
