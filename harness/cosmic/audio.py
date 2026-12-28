"""Read the sound server's own answers, so a Sound-page verdict never rests on a screenshot.

The Sound items in `docs/cosmic-settings-checklist.md` all end in a witness query, and the checklist predicted
`wpctl`.  Measured on the 24.04 lab box, `wpctl` is the weaker of the two: `wpctl get-volume @DEFAULT_AUDIO_SINK@`
answers one number (`Volume: 0.40`) and `wpctl inspect` answers `audio.channels = "2"` and nothing else
channel-shaped.  `pactl list sinks` answers

    Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: 26214 /  40% / -23.88 dB
    Balance: 0.00
    Mute: no
    Base Volume: 65536 / 100% / 0.00 dB

which carries, in one query, the witness for the volume item (the percent), the balance item (two channel
numbers), the mute item (`Mute:`) and the amplification item (`Base Volume:`, and a channel percent above 100).
So this module reads `pactl`.

Four things this file exists to get right, each measured on a lab box rather than assumed:

* **resolve the device by name.** `pactl get-default-sink` is asked first, because 10.17.90.120 has **two sinks**
  (`alsa_output.pci-0000_01_00.1.hdmi-stereo` and `…80_1f.3.analog-stereo`, each with its own volume).  A test
  that compared the page against whichever alias happened to resolve would be reading a device the row on screen
  is not showing.
* **parse `stdout`, never `answer`.** `run_witness`'s `answer` field is the *display* form: whitespace collapsed
  and cut at 200 characters.  That is right for a log line and fatal for this block, which is longer than 200
  characters on a two-sink box and whose structure is its newlines.
* **the `Volume:` line is the only channel source.** The first version of this parser matched `name: raw / NN%`
  anywhere in the block, so `Base Volume: 65536 / 100%` answered as a third channel called `volume`: a sink at
  40% read `{front-left: 40, front-right: 40, volume: 100}`, its mean said 60%, and the test failed as "the row
  reads 40 while the sink is at 60%" - a product fault invented by a regex (measured 2026-12-25, run
  `20261225T012936Z-4e87c3`).
* **`percent` is a mean, and means lie about balance.** It equals the slider's number only while the balance is
  centred.  A box with the speakers shifted has one channel above and one below, so the balance item must compare
  `channels` itself - and it must, for a harder reason than rounding: on this box's server the `Balance:` line the
  sample shows is **not printed at all**.  Pressing the Balance row produced `front-left: 37 / front-right: 31`
  while the parsed `balance` stayed `None` (probe `~/logs/sound-bal1.log`, 2026-12-25).  The field stays in the
  parse because servers that print it are servers this harness may meet again, but a balance verdict reads
  `channels`, never `balance`.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from .state import CONFIG_ROOT, read_config_value, run_witness

#: one device name per line.  Asked for by name rather than using `@DEFAULT_AUDIO_SINK@` in a query: the name is
#: what lets the same block be found again in the listing, and it is printed in every report.
DEFAULT_SINK = "pactl get-default-sink 2>/dev/null"
DEFAULT_SOURCE = "pactl get-default-source 2>/dev/null"
LIST_SINKS = "pactl list sinks 2>/dev/null"
LIST_SOURCES = "pactl list sources 2>/dev/null"

#: `Volume: front-left: 26214 /  40% / -23.88 dB,   front-right: …`.  The raw value is kept because a percent is
#: rounded by pactl and the raw number is what two adjacent readings should be compared on.
CHANNEL_VOLUME = re.compile(
    r"(?P<channel>front-[\w-]+|rear-[\w-]+|side-[\w-]+|mono|center|lfe)\s*:\s*"
    r"(?P<raw>\d+)\s*/\s*(?P<percent>\d+)%\s*(?:/\s*(?P<db>-?[\d.]+)\s*dB)?",
    re.IGNORECASE,
)
#: `Base Volume: 65536 / 100% / 0.00 dB`.  Named in the checklist as the amplification witness, and kept in every
#: reading so a reviewer can see it: measured 2026-12-25 it did **not** move when the amplification switch was
#: toggled, which is why the amplification test asserts on the store key instead.
BASE_VOLUME = re.compile(r"base volume:\s*(\d+)\s*/\s*(\d+)%\s*(?:/\s*(-?[\d.]+)\s*dB)?", re.IGNORECASE)
MUTE_LINE = re.compile(r"^mute:\s*(yes|no)", re.IGNORECASE | re.MULTILINE)
BALANCE_LINE = re.compile(r"^balance:\s*(-?[\d.]+)", re.IGNORECASE | re.MULTILINE)

#: the switch rows on the Sound page store their state under this key, `sink` for the output row and `source` for
#: the input one.  Found by diffing the config tree across a toggle rather than guessed.
AMPLIFICATION_KEY = "com.system76.CosmicAudio/v1/amplification_{which}"

#: the queries that describe the audio state, for a probe or a test that wants "everything, before and after".
#: The last one is the amplification switch's only real witness on this box.
WITNESS_COMMANDS = (
    DEFAULT_SINK,
    DEFAULT_SOURCE,
    "pactl list sinks 2>&1 | grep -iE 'Name:|Volume:|Balance:|Mute:|Base Volume:' | head -16",
    "pactl list sources 2>&1 | grep -iE 'Name:|Volume:|Balance:|Mute:' | head -10",
    "for f in ~/.config/cosmic/com.system76.CosmicAudio*/v1/*; do printf '%s=%s ' \"$(basename $f)\" "
    "\"$(tr -d '\\n' < $f)\"; done",
)
#: a witness whose text cannot be compared for equality, because it describes the session rather than the
#: control: `wpctl status` lists every client with its pid, so it differs between any two readings no matter what
#: a control did.  Judging "did it come back?" against that produced a WARNING on 2026-12-25 about a box that had
#: in fact come back.
VOLATILE_WITNESSES = ("wpctl status",)


def default_device(which: str) -> str | None:
    """The name of the default sink (`which="sink"`) or source (`"source"`), or None with no answer."""
    query = DEFAULT_SINK if which == "sink" else DEFAULT_SOURCE
    return run_witness(query)["stdout"].strip() or None


#: PipeWire's null fallback.  Measured 2026-12-28 (24.04, late in a failing session): the ALSA card had
#: vanished from the server - `pactl list cards short` answered nothing, the only "sink" was
#: `35 auto_null PipeWire float32le 2ch 48000Hz` - and it answers volume queries like a real device.
#: A row tested against it would be measured against a device that swallows sound, which is a lab state,
#: not a product claim, so it is treated as **no device**.
AUTO_NULL = "auto_null"


def device_state(which: str) -> dict[str, Any]:
    """The default device's per-channel volumes, balance, mute flag and base volume.

    `{}` means there is no witness at all - no `pactl`, no default device, a server that words its output
    differently.  Every caller turns that into a **skip**: a missing witness is this harness's gap, never the
    control's fault.
    """
    name = default_device(which)
    if name is None:
        return {}
    if which == "sink" and name == AUTO_NULL:
        return {"name": name, "channels": {},
                "note": "the default sink is auto_null: the sound server exposes no real output device"}
    list_query = LIST_SINKS if which == "sink" else LIST_SOURCES
    listing = run_witness(list_query)["stdout"]
    # Blocks start at `Sink #60` / `Source #61`; keep the one whose `Name:` is the default device.
    blocks = re.split(r"(?m)^(?:Sink|Source) #\d+\s*$", listing)
    block = next((chunk for chunk in blocks if re.search(rf"(?m)^\s*Name: {re.escape(name)}\s*$", chunk)), None)
    if block is None:
        return {"name": name, "note": f"{name} was not found in the output of {list_query!r}"}

    channels: dict[str, dict[str, Any]] = {}
    base: dict[str, Any] = {}
    for line in block.splitlines():
        text = line.strip()
        if text.lower().startswith("volume:"):
            for match in CHANNEL_VOLUME.finditer(text):
                channels[match.group("channel").lower()] = {
                    "raw": int(match.group("raw")),
                    "percent": int(match.group("percent")),
                    "db": float(match.group("db")) if match.group("db") else None,
                }
        elif text.lower().startswith("base volume:"):
            found = BASE_VOLUME.search(text)
            if found:
                base = {"raw": int(found.group(1)), "percent": int(found.group(2)),
                        "db": float(found.group(3)) if found.group(3) else None}

    percents = [channel["percent"] for channel in channels.values()]
    balance = BALANCE_LINE.search(block)
    mute = MUTE_LINE.search(block)
    return {
        "name": name,
        "channels": channels,
        "percent": round(sum(percents) / len(percents)) if percents else None,
        # the highest channel percent, which is the number that goes above 100 when amplification is on
        "max_percent": max(percents) if percents else None,
        "base": base or None,
        "balance": float(balance.group(1)) if balance else None,
        "mute": (mute.group(1).lower() == "yes") if mute else None,
    }


#: how long to wait for the sound server to catch up with the page, and how often to ask.  Measured on
#: 10.17.90.120 (2026-12-25, `~/logs/sound-vol3.log`): a restore press aimed at `51` produced a row reading `51`
#: and a `pactl` read of `31%`, and the same happened at `70`/`50%` - twice in one run, both after the UI had
#: confirmed the new value.  Either the server applies the change a beat later than the page draws it, or the
#: press only lands when something else follows it; a bounded retry tells those apart, and a single immediate
#: read cannot.
SETTLE_TIMEOUT_S = 6.0
SETTLE_POLL_S = 0.7


def settled_state(which: str, want_percent: int | None, *, tolerance: int = 2,
                  timeout: float = SETTLE_TIMEOUT_S,
                  until: "Any" = None) -> dict[str, Any]:
    """Read the device until it agrees, or until `timeout`.

    Agreement is `want_percent` by default - what a volume row settles to.  Controls without a single number
    to settle to (the Balance row: its witness is a *relation* between two channels, not one percent) pass
    `until`, a predicate on the state dict, and it replaces the percent test: the same patience, the same
    `attempts`/`settled` evidence, a different question.

    A slider's verdict is read from the sound server, and the server can answer the *previous* value for a moment
    after the page has drawn the new one.  Asking once right after a click is how a working control gets reported
    as broken, and asking in a bounded loop is also a measurement: `attempts` and `waited_s` say how long the
    server took, and `settled: False` says it never got there - which is a finding about the control, not about
    the timing.
    """
    def agrees(state: dict[str, Any]) -> bool:
        if until is not None:
            return bool(until(state))
        got = state.get("percent")
        return want_percent is None or got is None or abs(got - want_percent) <= tolerance

    deadline = time.monotonic() + timeout
    attempts = 0
    state: dict[str, Any] = {}
    while True:
        attempts += 1
        state = device_state(which)
        if agrees(state):
            state["settled"] = True
            state["attempts"] = attempts
            return state
        if time.monotonic() >= deadline:
            state["settled"] = False
            state["attempts"] = attempts
            state["waited_s"] = round(timeout, 2)
            return state
        time.sleep(SETTLE_POLL_S)


#: --------------------------------------------------------------------------- live playback (the sink must be awake)
#:
#: Every audio reading taken so far happened on an idle desktop, with both sinks `SUSPENDED`.  The way the
#: checklist's audio items get checked **by hand** (stated 2026-12-28) is different: open more than one
#: YouTube video in Firefox tabs, so several real streams hold the sink RUNNING while you listen.  A
#: PipeWire sink that is suspended is a different machine state from one that is live, and a per-channel
#: witness that never moved under a balance press (final7/`82da46`, 2026-12-28, channels stuck at
#: `{front-left: 12, front-right: 10}`) has only ever been seen in that suspended state.  So the harness
#: reproduces the **structure** of the manual method - two concurrent streams into the default sink -
#: deterministically and offline: two looping streams of a QUIET, SHORT-ANNOUNCED chime file, not
#: Firefox and YouTube (network and a browser would add variance the witness does not need).  If the
#: server behaves differently with a live sink, that difference belongs to the precondition, and the
#: items state it.
#:
#: Loudness AND duration are rules, not preferences (stated 2026-12-28 by the person living next to
#: the box: the first form - two 120-second sines at -13 dBFS through a sink sitting at 40-51% - was
#: "a really annoying buzz that gets really loud"; then, of the quiet replacement: "that's even going
#: to be the case with a less annoying sound, I don't want it making noise for too long").  The rule
#: that follows: **the stream is the witness; the sound is a one-time courtesy.**
#: `assets/probe-chime.mp3` announces itself with two soft plucks (~2 s at -31 dBFS) and then runs
#: silent for its remaining ~3 minutes, so each stream start says "I am playing" and the rest of the
#: item plays silently while the sink-inputs stay live.  The sink volume is capped for the streams'
#: duration and restored afterwards: a probe never plays through a 100% sink, and the restore is the
#: same hygiene rule every other write follows (leave the device where you found it).
STREAM_VOLUME_CAP_PCT = 30


def probe_audio_path(name: str = "probe-chime.mp3") -> str:
    """Resolve a test resource: cache -> hub server -> repo copy -> synthesized quiet fallback.

    The server that hosts this testing (the results hub, `docs/hub-design.md`) is where shared
    resources live; boxes fetch and cache them.  A box that cannot reach the hub still runs: the
    repo copy rides along with deploy, and the fallback needs neither.  Which source answered is
    worth a line in the log, because "the chime file the box used" is a fact about the run.
    """
    from harness.config.config import section as config_section

    cache = Path.home() / ".cache" / "gui-testing" / "assets" / name
    if cache.exists() and cache.stat().st_size > 0:
        return str(cache)

    base = (config_section("resources").get("base_url") or "").rstrip("/")
    if base:
        cache.parent.mkdir(parents=True, exist_ok=True)
        got = run_witness(f"curl -fsSL --max-time 30 {base}/{name} -o {cache}.part "
                          f"&& mv {cache}.part {cache}")
        if got["returncode"] == 0 and cache.exists():
            print(f"[audio] resource {name} fetched from the hub: {base}", flush=True)
            return str(cache)

    repo = Path(__file__).resolve().parents[2] / "assets" / name
    if repo.exists():
        return str(repo)

    print(f"[audio] WARNING: resource {name} found nowhere; using the synthesized quiet fallback",
          flush=True)
    return quiet_wav_fallback(str(Path("/tmp") / f"gui-testing-{name}.wav"))


def quiet_wav_fallback(path: str, *, rate: int = 8000) -> str:
    """The announced-then-silent shape written as WAV: one soft pluck, then ~3 minutes of silence.

    The old generator - one unbroken 120-second sine at 3000/32767 - is what earned the buzz
    complaint; the rule now is that the stream, not the sound, is the witness.  Amplitude
    900/32767 (-31 dBFS) for one 1.2-second pluck and silence for the rest keeps the stream live
    and the room quiet.
    """
    import math
    import struct
    import wave

    chord = (220.0, 277.18, 329.63, 440.0)

    def pluck(start_s: float, dur_s: float = 1.2) -> list[int]:
        out: list[int] = []
        for n in range(int(start_s * rate), int((start_s + dur_s) * rate)):
            t = (n - start_s * rate) / rate
            env = min(1.0, t / 0.012) * math.exp(-3.2 * t)
            v = sum(math.sin(2 * math.pi * f * t + i) for i, f in enumerate(chord)) / len(chord)
            s = int(900 * env * v)
            out += [s, s]
        return out

    samples = [0] * int(0.2 * rate) + pluck(0.2) + [0] * int(178.0 * rate)
    with wave.open(path, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<hh", s, s) for s in samples))
    return path


def _sink_percent() -> int | None:
    state = device_state("sink") or {}
    channels = state.get("channels") or {}
    values = [v for v in channels.values() if isinstance(v, (int, float))]
    return int(max(values)) if values else None


def start_streams(count: int = 2) -> dict:
    """Put `count` concurrent streams on the default sink, like the manual method's tabs.

    Returns `{"pids": [...], "note": ..., "volume_cap": {...}}`; never raises - a box without
    `pw-play` simply answers with no pids, and the caller keeps its existing skip grammar rather
    than failing on playback plumbing.
    """
    import subprocess

    procs: list = []
    cap: dict = {"dropped_from": None, "restored": None}
    if count > 0:
        path = probe_audio_path()
        pct = _sink_percent()
        if pct is not None and pct > STREAM_VOLUME_CAP_PCT:
            set_volume("sink", STREAM_VOLUME_CAP_PCT)
            cap["dropped_from"] = pct
        help_out = run_witness("pw-play --help 2>&1 | tr -d '\\n'")
        loops = "--loop" in (help_out.get("stdout") or "")
        for _ in range(count):
            try:
                if loops:
                    procs.append(subprocess.Popen(["pw-play", "--loop", path], start_new_session=True,
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                else:                       # no --loop flag: a shell loop keeps the stream present
                    procs.append(subprocess.Popen(
                        ["sh", "-c", f"while :; do pw-play {path!r}; sleep 0.1; done"],
                        start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            except (OSError, FileNotFoundError):
                break
    return {"pids": [p.pid for p in procs], "procs": procs, "volume_cap": cap,
            "note": None if procs else "pw-play could not be started"}


def stop_streams(result: dict) -> None:
    """End the streams; also `pkill` the players, because the tones loop via the shell in some versions.

    Undoing the volume cap is part of stopping: the cap was a courtesy during playback, and the
    device goes back to exactly the level the run found it at.
    """
    import subprocess

    for proc in result.get("procs") or []:
        try:
            proc.terminate()
        except OSError:
            pass
    cap = result.get("volume_cap") or {}
    if cap.get("dropped_from") is not None:
        back = set_volume("sink", int(cap["dropped_from"]))
        cap["restored"] = bool(back.get("ok"))
        if not cap["restored"]:
            print(f"[audio] WARNING: sink left at the capped volume: {back.get('note')}", flush=True)
    subprocess.run(["pkill", "-f", "pw-[p]lay"], check=False)


def sink_states() -> dict[str, str]:
    """`{name: state}` from `pactl list sinks short` - the `RUNNING`/`SUSPENDED` column.

    The state a reading was taken in, printed with audio verdicts: a balance claim measured against a
    `SUSPENDED` sink and one measured against a `RUNNING` sink are not the same measurement, and the log
    has to be able to say which one it was.
    """
    out = run_witness("pactl list sinks short 2>/dev/null")["stdout"]
    states: dict[str, str] = {}
    for line in out.splitlines():
        fields = line.split("\t")
        if len(fields) >= 5:
            states[fields[1].strip()] = fields[-1].strip()
    return states


def set_volume(which: str, target: "int | dict") -> dict:
    """Write the device's volume with the server's own command and re-read it.

    This is **hygiene, not a verdict**: every audio item's claim was delivered by a UI press witnessed
    through the server, so the reset afterwards should use the mechanism with no aim error.  Measured
    2026-12-28 (bundle `6946a9`): the aim-based restore left the sink at 51% against a 40% start
    (`restore reached=False ... after 10 read(s)`) and the channels skewed `{front-left: 51,
    front-right: 43}` against `{51, 51}` - residue that becomes the next run's wrong precondition.
    `target` is an int percent (both channels) or a `{channel: percent}` dict, exactly the shapes the
    witnesses produce.  Returns `{"ok": bool, "state": ..., "note": ...}`; never raises.
    """
    name = default_device(which)
    if name is None or (which == "sink" and name == AUTO_NULL):
        return {"ok": False, "state": None, "note": "no real default device to set"}
    verb = "set-sink-volume" if which == "sink" else "set-source-volume"
    if isinstance(target, dict):
        values = " ".join(f"{int(p)}%" for _, p in sorted(target.items()))
    else:
        values = f"{int(target)}% {int(target)}%"
    run_witness(f"pactl {verb} {name} {values} 2>/dev/null")
    state = device_state(which)
    got = state.get("channels") or {}
    if isinstance(target, dict):
        ok = all(abs(got.get(ch, -99) - p) <= 2 for ch, p in target.items())
    else:
        ok = state.get("percent") is not None and abs(state["percent"] - int(target)) <= 2
    return {"ok": ok, "state": state,
            "note": None if ok else f"{name} answered {got} after {verb} {values}"}


def amplification(which: str) -> dict[str, Any]:
    """The amplification switch's stored state, which is the only witness it gives on these boxes.

    `{}` means the key has never been written, which is what an untouched install looks like: COSMIC stores a key
    only once it differs from its default, so `(unset)` is a reading, not a failure.  Measured 2026-12-25 on
    10.17.90.120: toggling the row wrote `true` while `Base Volume: 65536 / 100% / 0.00 dB` stayed exactly as it
    was, so the checklist's predicted witness does not move and the key is the verdict.
    """
    key = AMPLIFICATION_KEY.format(which=which)
    value = read_config_value(CONFIG_ROOT, key)
    return {"key": key, "value": value, "on": value is not None and value.strip().lower() == "true"}
