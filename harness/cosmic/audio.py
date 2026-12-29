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
#: deterministically and offline: two streams of LOW-LEVEL WHITE NOISE, not Firefox and YouTube
#: (network and a browser would add variance the witness does not need).  If the server behaves
#: differently with a live sink, that difference belongs to the precondition, and the items state it.
#:
#: Loudness AND duration are rules, not preferences (stated 2026-12-28 by the person living next to
#: the box: the first form - two 120-second sines at -13 dBFS through a sink sitting at 40-51% - was
#: "a really annoying buzz that gets really loud"; then, of a quiet-but-long chime: "I don't want it
#: making noise for too long"; then the settled form: "generate a white noise audio file at a lower
#: volume so even if the output is at 150% it's not too obnoxious - but make sure you can see what
#: you're looking for to verify the audio at a lower volume").  Noise answers both halves at once:
#: it is STEADY (a meter-readable signal, no gaps), and at a peak of ~-32 dBFS (linear ~0.02) it is
#: readable on PipeWire's own meters - which is what verification at low level means - while
#: +3.5 dB of amplification headroom (150%) keeps it a faint hiss.  `stream_peaks()` makes "audio
#: is flowing at low level" a witnessed fact rather than an assumption.  The sink volume is capped
#: for the streams' duration and restored afterwards: a probe never plays through a 100% sink, and
#: the restore is the same hygiene rule every other write follows (leave the device where you found
#: it).
#: The two streams are deliberately DIFFERENT (stated 2026-12-28: "we need 2 different ones so you
#: can test the 2 different audio streams simultaneously with enough data to separate the streams
#: and validate they work as expected").  Stream A is LOW-band noise (150-1000 Hz), stream B is
#: HIGH-band noise (5-11 kHz): same steady, quiet character, disjoint spectra.  Separation is
#: witnessed three ways: each stream plays under its own PipeWire name (`-P application.name=...
#: media.name=...` on the launch line - the mechanism measured to work here; the `PW_APP_NAME`
#: environment does NOT name a stream on this lab's PipeWire), so the
#: Applications sub-page rows read `probe-stream-a` and `probe-stream-b` - not two identical
#: `pw-play` rows), `stream_peaks()` reads each node's own meter, and `stream_bands()` records the
#: sink's monitor and measures low-band vs high-band power - both streams flowing, apart.
STREAM_APPS = (("probe-stream-a", "probe-noise-a.mp3"), ("probe-stream-b", "probe-noise-b.mp3"))
STREAM_VOLUME_CAP_PCT = 30
NOISE_PEAK = 620          # ~-32 dBFS: wpctl's two-decimal peak display shows 0.02; 150% stays soft
NOISE_SECONDS = 187.0


def probe_audio_path(name: str) -> str:
    """Resolve a test resource: cache -> hub server -> repo copy -> synthesized quiet fallback.

    The server that hosts this testing (the results hub, `docs/hub-design.md`) is where shared
    resources live; boxes fetch and cache them.  A box that cannot reach the hub still runs: the
    repo copy rides along with deploy, and the fallback needs neither.  Which source answered is
    worth a line in the log, because "the audio file the box used" is a fact about the run.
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

    print(f"[audio] WARNING: resource {name} found nowhere; using the synthesized low-level "
          f"noise fallback", flush=True)
    return noise_wav_fallback(str(Path("/tmp") / f"gui-testing-{name}.wav"))


def noise_wav_fallback(path: str, *, seed: int = 1234, lo: float = 150.0, hi: float = 1000.0,
                       rate: int = 8000) -> str:
    """Band-limited low-level noise written as WAV: steady, peak ~-32 dBFS, deterministic.

    The old generator - one unbroken 120-second sine at 3000/32767 - is what earned the buzz
    complaint.  Noise at NOISE_PEAK/32767 is steady (the meters always read it), quiet (even at
    150% amplification), band-limited (a fallback stream is still separable in the monitor), and
    deterministic, so a fallback run is as readable as an asset run.
    """
    import struct
    import wave

    try:
        import numpy as np

        rng = np.random.default_rng(seed)
        x = rng.uniform(-1.0, 1.0, int(rate * NOISE_SECONDS))
        spec = np.fft.rfft(x)
        freqs = np.fft.rfftfreq(len(x), 1 / rate)
        spec[(freqs < lo) | (freqs > hi)] = 0.0
        x = np.fft.irfft(spec, n=len(x))
        x = (x / np.max(np.abs(x)) * NOISE_PEAK).astype(np.int16)
        pairs = np.column_stack([x, x])
        frames = pairs.tobytes()
    except Exception:                       # numpy missing: plain (unfiltered) seeded noise still works
        import random

        rng = random.Random(seed)
        frames = bytearray()
        for _ in range(int(rate * NOISE_SECONDS)):
            s = rng.randint(-NOISE_PEAK, NOISE_PEAK)
            frames += struct.pack("<hh", s, s)
    with wave.open(path, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return path


def stream_peaks() -> dict:
    """Per-node peak levels straight from PipeWire: audio flowing at low level is SEEN, not assumed.

    The low-volume rule makes the streams inaudible-ish; that is only safe because the server's
    own meters read them.  `pw-dump` carries spa volume strings (`volume: 0.0100 peak: 0.0100 ...`);
    this returns `{app-or-node-name: peak_linear}` for whatever nodes report one.  Forgiving by
    design: an unparsable dump answers `{}` and the caller's precondition stays on its existing
    witnesses (sink not SUSPENDED, Applications rows present) - the peak reading is confirmation,
    and its absence is recorded, never a silent assumption either way.
    """
    import json as _json
    import re

    dump = run_witness("pw-dump 2>/dev/null", timeout=15)
    try:
        data = _json.loads(dump["stdout"])
    except ValueError:
        return {}
    peaks: dict[str, float] = {}
    peak_re = re.compile(r"peak:\s*([0-9.]+)")
    for obj in data if isinstance(data, list) else []:
        info = obj.get("info") or {}
        props = info.get("props") or {}
        name = props.get("application.name") or props.get("node.name")
        if not name:
            continue
        blob = _json.dumps(obj)
        found = peak_re.findall(blob)
        if found:
            try:
                peaks[name] = max(float(v) for v in found)
            except ValueError:
                continue
    return peaks


def stream_bands(seconds: float = 1.5) -> dict:
    """Record the sink's monitor and report LOW-band vs HIGH-band power: both streams, apart.

    The two probe streams are spectrally disjoint (A: 150-1000 Hz, B: 5-11 kHz), so one short
    recording of the sink monitor answers "is each stream separately flowing?" at -32 dBFS -
    narrowband power has processing gain a broadband peak meter does not need to worry about.
    Forgiving like `stream_peaks`: any missing piece (no monitor source, no pw-record, no numpy)
    answers with an `error` key and the precondition stands on its other witnesses.
    """
    import subprocess
    import tempfile

    mon = run_witness("pactl list sources short | awk '{print $2}' | grep -a monitor | head -1")
    source = mon["stdout"].strip()
    if not source:
        return {"error": "no monitor source answered"}
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
        path = handle.name
    recorded = run_witness(f"timeout {int(seconds) + 1} pw-record {source} {path} >/dev/null 2>&1",
                           timeout=seconds + 5)
    if recorded["returncode"] != 0:
        Path(path).unlink(missing_ok=True)
        return {"error": f"pw-record rc={recorded['returncode']}"}
    try:
        import wave

        import numpy as np

        with wave.open(path) as reader:
            rate = reader.getframerate()
            data = np.frombuffer(reader.readframes(reader.getnframes()),
                                 dtype=np.int16).astype(float)
        data = data.reshape(-1, reader.getnchannels())[:, 0]
        spec = np.abs(np.fft.rfft(data)) ** 2
        freqs = np.fft.rfftfreq(len(data), 1.0 / rate)

        def band_db(lo: float, hi: float) -> float:
            band = spec[(freqs >= lo) & (freqs <= hi)].mean()
            return round(float(10.0 * np.log10(band + 1e-12)), 1)

        return {"low_db": band_db(150, 1000), "high_db": band_db(5000, 11000),
                "floor_db": band_db(13000, 15500)}
    except Exception as error:              # missing numpy, empty capture: record, never assume
        return {"error": f"{type(error).__name__}: {error}"}
    finally:
        Path(path).unlink(missing_ok=True)


def probe_streams() -> dict:
    """Per-STREAM state from the server: `{app_name: {index, volume_pct, balance, muted}}`.

    This is what makes "vary each stream independently and verify the CORRECT stream was altered"
    a witnessed claim (stated 2026-12-28): the Applications sub-page rows are keyed here by the
    name each stream plays under, each with its own sink-input index and its own per-channel
    volume.  A UI press on row A must move A's entry and leave B's untouched - read on the
    server's own terms, not inferred from a picture of a slider.  `pactl list sink-inputs` is the
    source; a box whose streams all died answers `{}`.

    `muted` is the same idea for the sub-page's **mute** half of the checklist row: the applications
    page's rows carry no `Mute` word (measured 2026-12-29: the row reads `© probe-stream-a @) 35`), so any
    aim at that control is an aim at an icon, and the only acceptable verdict is the server's own
    `Mute: yes/no` line for that input - never the picture.
    """
    import re

    out = run_witness("pactl list sink-inputs 2>/dev/null")["stdout"]
    streams: dict[str, dict] = {}
    name_re = re.compile(r'application\.name\s*=\s*"([^"]+)"')
    media_re = re.compile(r'media\.name\s*=\s*"([^"]+)"')
    index_re = re.compile(r"Sink Input #(\d+)")
    mute_re = re.compile(r"^\s*Mute:\s*(yes|no)", re.IGNORECASE | re.MULTILINE)
    vol_re = re.compile(r"(front-left|front-right|mono):\s*\d+\s*/\s*(\d+)%")
    balance_re = re.compile(r"balance\s+(-?[0-9.]+)", re.IGNORECASE)
    blocks = out.split("Sink Input #")[1:]
    for block in blocks:
        block = "Sink Input #" + block
        found_name = name_re.search(block)
        found_index = index_re.search(block)
        if not found_name or not found_index:
            continue
        channels = {ch: int(pct) for ch, pct in vol_re.findall(block)}
        balance = balance_re.search(block)
        media = media_re.search(block)
        mute = mute_re.search(block)
        streams[found_name.group(1)] = {
            "index": int(found_index.group(1)),
            "volume_pct": channels,
            "balance": float(balance.group(1)) if balance else None,
            "media_name": media.group(1) if media else None,
            # Absent means unknown, not `False`: a server that stops printing the line must not be read as
            # "not muted", the same reason `balance: None` is not zero.
            "muted": (mute.group(1).lower() == "yes") if mute else None,
        }
    if len(streams) < len(blocks):
        # Two blocks answering the SAME name would silently overwrite each other in the dict.  The
        # name-collision is a fact about the box (measured 2026-12-28 on 1.6.8: `pw-play` ignores
        # PW_APP_NAME entirely - only its `-P application.name=` flag names an input), and a
        # caller deciding "are the streams distinguishable?" has to see it, not infer a smaller world.
        streams["_inputs"] = len(blocks)
        streams["_note"] = f"{len(blocks)} sink inputs answered {len(streams) - 2} distinct names"
    return streams


def wait_for_streams(names: "tuple[str, ...] | list[str]", timeout: float = 12.0,
                     interval: float = 1.5) -> dict:
    """`probe_streams()` until every named input exists on the server, or the deadline passes.

    Measured 2026-12-29 on 10.17.90.120: `start_streams()` returns as soon as the players are launched,
    and the sink inputs exist **two seconds later** - a probe that asked immediately got `{}` and reported
    "no named streams on this box" about a box whose streams were starting fine, while the suite's own
    reads happened to land late enough to see them.  A single read cannot tell "not yet" from "never", and
    the difference is exactly what the caller's skip text is about to claim.

    Returns an **envelope**, `{"inputs": <the server's own mapping>, "wait": seconds, "missing": [...]}`,
    and the separation is not decoration: the first version put `_wait` inside the mapping, and an item that
    reads per-input state then did `v.get("volume_pct")` on a float -
    `AttributeError: 'float' object has no attribute 'get'` in hub run `20261229T102735Z-95c21f`, where a
    passing item failed because of this harness's bookkeeping.  The server's answer stays exactly as the
    server gave it; everything the waiter learned travels beside it.
    """
    deadline = time.monotonic() + timeout
    started = time.monotonic()
    inputs = probe_streams()
    while time.monotonic() < deadline and any(name not in inputs for name in names):
        time.sleep(interval)
        inputs = probe_streams()
    missing = [name for name in names if name not in inputs]
    return {"inputs": inputs, "wait": round(time.monotonic() - started, 1), "missing": missing}


def set_stream_volume(app_name: str, target: "int | dict") -> dict:
    """Write ONE stream's volume with the server's own command and re-read it (hygiene, not verdict).

    Same rule as `set_volume` for devices: the claim was delivered by a UI press, so the undo
    uses the mechanism with no aim error - and it addresses the stream by the index
    `probe_streams()` reported, so restoring A never touches B.  Returns
    `{"ok": bool, "state": ..., "note": ...}`; never raises.
    """
    streams = probe_streams()
    entry = streams.get(app_name)
    if entry is None:
        return {"ok": False, "state": None, "note": f"no sink input named {app_name}"}
    index = entry["index"]
    if isinstance(target, dict):
        values = " ".join(f"{int(p)}%" for _, p in sorted(target.items()))
        command = f'pactl set-sink-input-volume {index} "{values}"'
    else:
        command = f"pactl set-sink-input-volume {index} {int(target)}%"
    written = run_witness(command)
    after = (probe_streams().get(app_name) or {}).get("volume_pct") or {}
    wanted = {f"front-{side}": int(target) for side in ("left", "right")} if isinstance(
        target, int) else {k: int(v) for k, v in target.items()}
    reached = all(abs(after.get(k, -999) - v) <= 1 for k, v in wanted.items())
    return {"ok": written["returncode"] == 0 and reached, "state": after,
            "note": None if reached else f"stream {app_name} answered {after}"}


def settled_stream(app_name: str, want: int, *, timeout: float = 12.0) -> dict:
    """Read the stream's per-input volume until it agrees with `want`, or time out.

    Same reasoning as `settled_state` for devices: the page draws the new number before the
    server reports it, and a single read after a press answered the *previous* value in a
    measured run.  Returns `{"volume_pct": ..., "attempts": n, "settled": bool}`.
    """
    import time

    deadline = time.monotonic() + timeout
    attempts, state = 0, {}
    while True:
        attempts += 1
        entry = probe_streams().get(app_name) or {}
        state = entry.get("volume_pct") or {}
        values = [v for v in state.values() if isinstance(v, (int, float))]
        if values and all(abs(v - want) <= 1 for v in values):
            return {"volume_pct": state, "attempts": attempts, "settled": True}
        if time.monotonic() >= deadline:
            return {"volume_pct": state, "attempts": attempts, "settled": False}
        time.sleep(0.5)


def stop_stream(result: dict, app_name: str) -> dict:
    """End ONE named stream and leave the other running.

    `kill` of the tracked pid does not reach an orphaned `pw-play` child of a shell loop, and
    the asset name in the player's command line is the handle that does - bracketed so the
    pattern never matches the pkill command itself (a footgun this harness already paid for
    once with ssh).  Returns `{...: note}`; never raises.
    """
    import subprocess

    assets = dict((app, asset) for app, asset in STREAM_APPS)
    asset = assets.get(app_name, "")
    stem = asset.split(".", 1)[0]          # probe-noise-a / probe-noise-b: the whole stem matters -
    if not stem:                           # it is what separates A's player from B's
        return {"gone": False, "pkill_rc": None, "note": f"{app_name} is not a probe stream"}
    killed = subprocess.run(f'pkill -f "{stem}[.]"', shell=True,
                            capture_output=True, text=True)
    gone = app_name not in probe_streams()
    return {"gone": gone, "pkill_rc": killed.returncode,
            "note": None if gone else f"{app_name} still answered sink-inputs after pkill"}


def _sink_percent() -> int | None:
    state = device_state("sink") or {}
    channels = state.get("channels") or {}
    values = [v for v in channels.values() if isinstance(v, (int, float))]
    return int(max(values)) if values else None


def start_streams(count: int = 2) -> dict:
    """Put `count` concurrent DIFFERENT streams on the default sink, like the manual method's tabs.

    Each stream plays its own band-limited noise under its own PipeWire name (`-P
    application.name=... media.name=...`, measured to be the mechanism that works on this
    lab's PipeWire), so the Applications sub-page shows `probe-stream-a` / `probe-stream-b`
    rather than two indistinguishable `pw-play` rows.  Returns `{"pids": [...], "note": ...,
    "volume_cap": {...}, "apps": [...]}`; never raises - a box without `pw-play` simply answers
    with no pids, and the caller keeps its existing skip grammar rather than failing on playback
    plumbing.
    """
    import os
    import subprocess

    procs: list = []
    apps: list[str] = []
    cap: dict = {"dropped_from": None, "restored": None}
    if count > 0:
        pct = _sink_percent()
        if pct is not None and pct > STREAM_VOLUME_CAP_PCT:
            set_volume("sink", STREAM_VOLUME_CAP_PCT)
            cap["dropped_from"] = pct
        help_out = run_witness("pw-play --help 2>&1 | tr -d '\\n'")
        help_text = help_out.get("stdout") or ""
        loops = "--loop" in help_text
        # Measured 2026-12-28 on this box (PipeWire 1.6.8): `PW_APP_NAME` in the environment
        # changes NOTHING - every input answered "pw-play" - while `-P application.name=<x>
        # media.name=<x>` shows up in `pactl list sink-inputs` for that input only.  That flag
        # is how a stream gets a name here; the env var still rides along for older releases
        # that honored it.
        props = "--properties" in help_text
        for app_name, asset in STREAM_APPS[:count]:
            path = probe_audio_path(asset)
            base = ["pw-play"] + (["--loop"] if loops else [])
            if props:
                base += ["-P", f"application.name={app_name} media.name={app_name}"]
            env = dict(os.environ, PW_APP_NAME=app_name)
            try:
                if loops:
                    procs.append(subprocess.Popen(base + [path], env=env,
                                                  start_new_session=True,
                                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                else:                   # no --loop flag: a shell loop keeps the stream present
                    flags = " ".join(f"'{a}'" for a in base[1:])
                    procs.append(subprocess.Popen(
                        ["sh", "-c", f"while :; do PW_APP_NAME={app_name} pw-play {flags} '{path}'; "
                                     f"sleep 0.1; done"],
                        start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
                apps.append(app_name)
            except (OSError, FileNotFoundError):
                break
    return {"pids": [p.pid for p in procs], "procs": procs, "apps": apps, "volume_cap": cap,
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


def channel_percents(state: "dict[str, Any] | None") -> dict[str, int]:
    """`{channel: percent}` from a `device_state()` result, whatever shape the channel value came in.

    Measured 2026-12-29 (run `20261229T042757Z-686942`, the hub's own log): `device_state()["channels"]` is
    `{channel: {"raw": …, "percent": …, "db": …}}`, and the code that wrote and checked a per-channel restore
    read it as `{channel: percent}`.  Two TypeErrors followed, one per direction: `f"{int(value)}%"` raised
    `int() argument must be a string, a bytes-like object or a real number, not 'dict'`, and the check
    `abs(got - want)` raised `unsupported operand type(s) for -: 'dict' and 'int'`.  The item that hit it failed
    as a **harness crash**, not as a slider that did not work, and the session's residue report died with the
    same error, which is why that run has no `[residue]` lines at all.

    Every caller of a per-channel write goes through here, so the shape is understood once instead of at each
    call site - which is exactly the arrangement that failed: `device_state` grew the per-channel dict, the
    writers kept reading the old one, and no arithmetic in between noticed.
    """
    percents: dict[str, int] = {}
    for channel, value in ((state or {}).get("channels") or {}).items():
        if isinstance(value, dict):
            value = value.get("percent")
        if isinstance(value, bool) or value is None:
            continue
        try:
            percents[str(channel)] = int(float(value))
        except (TypeError, ValueError):
            continue
    return percents


def target_percents(target: Any) -> "tuple[dict[str, int], int | None]":
    """How a write target should be read: `({channel: percent}, None)` or `({}, scalar)`.

    A scalar (both channels), a `{channel: percent}` map, and the `{channel: {"percent": …}}` map `device_state()`
    actually returns are all things callers hand over, so they are named here rather than assumed at the call
    site.  Anything that carries no number yields empty results, and `set_volume` then reports rather than
    raising: hygiene that crashes the session is worse than hygiene that admits it did nothing.
    """
    if isinstance(target, dict):
        percents: dict[str, int] = {}
        for channel, value in target.items():
            if isinstance(value, dict):
                value = value.get("percent")
            if isinstance(value, bool) or value is None:
                continue
            try:
                percents[str(channel)] = int(float(value))
            except (TypeError, ValueError):
                continue
        return percents, None
    if isinstance(target, bool):
        return {}, None
    try:
        return {}, int(target)
    except (TypeError, ValueError):
        return {}, None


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
    wanted, scalar = target_percents(target)
    if not wanted and scalar is None:
        # Nothing usable was handed over.  This used to be a TypeError travelling out of a hygiene helper, which
        # took the item's verdict and the session's residue report down with it (2026-12-29, run
        # `20261229T042757Z-686942`); a restore that has to refuse says so in the field the caller reads.
        return {"ok": False, "state": device_state(which),
                "note": f"the target carried no percent to write ({str(target)[:120]!r}) - nothing was written"}
    verb = "set-sink-volume" if which == "sink" else "set-source-volume"
    if wanted:
        # `pactl` takes channel values positionally, so the order has to be stable across the write and the
        # re-read; sorting by channel name is what makes the two comparable.
        values = " ".join(f"{percent}%" for _, percent in sorted(wanted.items()))
    else:
        values = f"{scalar}% {scalar}%"
    run_witness(f"pactl {verb} {name} {values} 2>/dev/null")
    state = device_state(which)
    got = channel_percents(state)
    if wanted:
        ok = bool(got) and all(abs(got.get(channel, -99) - percent) <= 2
                               for channel, percent in wanted.items())
    else:
        ok = state.get("percent") is not None and abs(state["percent"] - scalar) <= 2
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
