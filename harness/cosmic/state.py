"""Out-of-band witnesses for COSMIC Settings: what the system says, not what the screen looks like.

A checklist item that ends with "the frame changed" proves only that the harness can click.  Every
item in this suite therefore records the system's own answer before and after, in this order of trust:

1. **A witness command** — `system76-power profile`, `timedatectl show -p Timezone --value`,
   `wpctl get-volume`, `cosmic-randr list`, `hostnamectl`.  This is what the verdict is asserted on.
2. **The config diff** — COSMIC stores one file per key under `~/.config/cosmic` and
   `~/.local/state/cosmic`, and writes it only once a value differs from the default.  Diffing that
   tree is how a control's key gets *found*, which is the precondition for writing the next, tighter
   test for that control.  Measured inventory (24.04 box, 2026-12-21): only 8 keys existed before
   anything was touched, and the power-mode control writes **no key at all** — its state lives in the
   daemon — which is exactly the kind of fact a screenshot can never tell you.
3. **`active_page`** — `~/.local/state/cosmic/com.system76.CosmicSettings/v1/active_page` holds the
   page the window believes it is showing.  Measured ids are not the sidebar labels (`display`, not
   `Displays`; `network-and-wireless`, not `Network & wireless`), so navigation is witnessed by this
   file and never by reading the picture back.
4. The frame diff, recorded last and never alone.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Sequence

__all__ = [
    "CONFIG_ROOT",
    "STATE_ROOT",
    "ACTIVE_PAGE",
    "PAGE_IDS",
    "CONTENT_PAGE_IDS",
    "page_matches",
    "active_page",
    "settings_running",
    "snapshot_config",
    "diff_config",
    "config_key_exists",
    "read_config_value",
    "run_witness",
    "run_witnesses",
    "witness_changes",
]

CONFIG_ROOT = Path("~/.config/cosmic").expanduser()
STATE_ROOT = Path("~/.local/state/cosmic").expanduser()
ACTIVE_PAGE = STATE_ROOT / "com.system76.CosmicSettings/v1/active_page"

#: sidebar label -> the id `active_page` actually stores.  Measured by clicking each page and reading
#: the file (runs/nav3: power -> sound -> network-and-wireless -> display -> time), because the ids
#: are not the labels and a test that assumes they are will assert on a guess.
PAGE_IDS = {
    "network": "network-and-wireless",
    "bluetooth": "bluetooth",
    "accessibility": "accessibility",
    "desktop": "desktop",
    "displays": "display",
    "sound": "sound",
    "power": "power",
    "input": "input-devices",
    "applications": "applications",
    "time": "time",
    "system": "system",
    "about": "system",
}


#: A content row's own id, and the sidebar page that row lives under.  Measured by clicking and reading the file
#: (10.17.91.235, 26.04, 2026-12-30): the sidebar word `Network & wireless` stores `network-and-wireless`, and the
#: `Wi-Fi` row inside it stores `wifi`.
#:
#: The relation matters in the other direction as well, and that is what it cost to find out.  On 10.17.90.120 on
#: 2026-12-30 (bundle `20261230T204146Z-2841e9`) the card was already open, a click on the sidebar's
#: `Network & wireless` row changed **0 px** and left the file at `wifi`, and `go_to_page("network")` called that a
#: failure - so every item on the page skipped on a window that was showing exactly the right page, one level deeper
#: than the witness asked for.
CONTENT_PAGE_IDS = {"wifi": "network-and-wireless"}


def page_matches(page_id: str | None, expected: str) -> tuple[bool, str]:
    """Whether `active_page`'s value means the app is showing `expected`, and **how** it matched.

    `exact`, `deeper`, `other`.  Three words because they are three observations: the page asked for, a page inside
    it, and somewhere else.  A navigation step that cannot tell them apart reports a desktop that is already right as
    one that failed, and that is the mistake above.
    """
    if page_id == expected:
        return True, "exact"
    if page_id and CONTENT_PAGE_IDS.get(page_id) == expected:
        return True, "deeper"
    return False, "other"


def active_page() -> str | None:
    """The page COSMIC Settings believes it is showing, or None if it is not stored.

    The file is a JSON string, quotes included, so it is parsed rather than read as text.
    """
    try:
        return json.loads(ACTIVE_PAGE.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


#: What a COSMIC Settings *window* process looks like, as a `pgrep -f` pattern.  Kept as a name so the command
#: lines it has to tell apart can be pinned without running pgrep.
#:
#: The leading `(?:^|/)` is not decoration.  Measured on 10.17.91.235 (26.04) on 2026-12-30, a window started
#: through the user manager (`harness.cosmic.launch.start_app`) has argv[0] `/usr/bin/cosmic-settings`, because
#: systemd-run resolves the name through PATH, and `^cosmic-settings` matched **nothing** while that window was
#: open: `settings_running()` answered "no window" about a desktop that had one.  A path boundary is what makes the
#: launcher-started form (`cosmic-settings`) and the manager-started form (`/usr/bin/cosmic-settings`) the same
#: thing, while `cosmic-settings-daemon` - which has no window - still cannot match, because a `-` is neither a
#: space nor the end of the line.
#:
#: The group is a plain `(^|/)`, not `(?:^|/)`.  Measured on the same box ten minutes after that fix: `pgrep -f` is
#: POSIX extended regex, and it **refused** the non-capturing form - `pgrep: regex error: Invalid preceding regular
#: expression` - so `settings_running()` answered False for a window that was on screen, which is the same wrong
#: answer in a different direction.  Python's `re` accepts both, so no amount of reasoning about the pattern here
#: would have found it: it is pinned against the flavors `pgrep` actually speaks.
SETTINGS_PROCESS_PATTERN = r"(^|/)cosmic-settings( .*)?$"


def settings_running(*, timeout: float = 5.0) -> bool:
    """Whether the COSMIC Settings **window** process is alive.

    `pgrep -x`, not a bare `pgrep -f`: matching the full command line matched the harness's own ssh command
    line, which made a dead window look alive and a liveness witness useless.

    The anchor is not decoration.  Measured on 10.17.91.235 (26.04) on 2026-12-29: the session also runs
    `cosmic-settings-daemon`, and Linux truncates `/proc/<pid>/comm` to 15 characters, which spells exactly
    `cosmic-settings` - so `pgrep -x cosmic-settings` matched the daemon too, `pgrep` counted 2, and this function
    answered "settings is alive" on a desktop with no Settings window at all.  Every caller of `close_window` then
    pressed Alt+F4 into whatever did have focus, and the harness's own `pkill -x cosmic-settings` killed the daemon.
    The anchored full-command-line pattern is what separates them: the window's args are `cosmic-settings`, the
    daemon's are `cosmic-settings-daemon`, and `^cosmic-settings( .*)?$` cannot match the latter.
    """
    done = subprocess.run(["pgrep", "-f", SETTINGS_PROCESS_PATTERN], capture_output=True, text=True,
                          timeout=timeout)
    if (done.stderr or "").strip():
        #: `pgrep` answers a bad pattern on stderr and exits nonzero - the same shape as "no such process".  Saying
        #: nothing would let this function report "no window" for a bug in this file, which is how the 15-character
        #: `comm` truncation was first misread as a desktop fact.
        print(f"[cosmic] settings_running: pgrep refused its pattern ({done.stderr.strip()[:120]}); the answer "
              f"below says nothing about whether a window exists", flush=True)
    return done.returncode == 0


def snapshot_config(root: Path | str = CONFIG_ROOT) -> dict[str, list[Any]]:
    """Size and content hash of every file under a config root, keyed by relative path.

    Cheap and complete: the whole tree measured 8 files on a fresh box.  Hashing rather than storing
    the text keeps the evidence small and still detects a rewrite that changes nothing visible.
    """
    base = Path(root).expanduser()
    state: dict[str, list[Any]] = {}
    if not base.is_dir():
        return state
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        state[str(path.relative_to(base))] = [len(data), hashlib.sha1(data).hexdigest()[:12]]
    return state


def snapshot_config_contents(root: Path | str = CONFIG_ROOT) -> dict[str, bytes]:
    """The same tree with the bytes kept, which is what a restore needs.

    A hash proves something changed; only the bytes can put it back.  This tree is a handful of small
    text files (`'Never'`, `false`, `1.0`), so keeping the contents costs nothing a hash saved.
    """
    base = Path(root).expanduser()
    contents: dict[str, bytes] = {}
    if not base.is_dir():
        return contents
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        try:
            contents[str(path.relative_to(base))] = path.read_bytes()
        except OSError:
            continue
    return contents


def restore_config_contents(root: Path | str = CONFIG_ROOT,
                            contents: dict[str, bytes] | None = None) -> dict[str, Any]:
    """Put the config tree back to a recorded snapshot: rewrite changed files, remove created ones.

    This is the difference between **reporting** residue and **leaving none**.  Measured 2026-12-28 on the
    pristine 24.04 overlay (bundle `20261228T192022Z-1d5d0b`): the session's residue check listed six keys
    that were absent before the run and stored after it (`Panel/v1/autohide None -> 'Never'`, `size None ->
    'XS'`, `show_seconds None -> 'false'` and friends), and a second look at the box found **eleven** such
    files - the check only watched the six names it was written with.  A report with a fixed key list cannot
    prove a clean box; restoring the whole tree and re-measuring can.

    Removing a file is the correct way back for a COSMIC setting: these files store the *override*, and a
    key that was absent means the default.  Deleting an override is not deleting a user's data - it is the
    absence the box was found in.

    The safety valve is the empty snapshot.  A snapshot that came back empty (unreadable root, wrong path,
    a session that started before the tree existed) would make this delete every setting on the box, so an
    empty snapshot restores nothing and says why.
    """
    base = Path(root).expanduser()
    report: dict[str, Any] = {"rewrote": [], "removed": [], "failed": [], "note": None}
    if not contents:
        report["note"] = "empty snapshot: refusing to delete a config tree on the strength of nothing"
        return report

    current = set(snapshot_config_contents(base))
    wanted = set(contents)
    for rel in sorted(wanted - current):
        path = base / rel
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents[rel])
            report["rewrote"].append(rel)
        except OSError as error:
            report["failed"].append(f"{rel}: recreated: {error}")
    for rel in sorted(current & wanted):
        path = base / rel
        try:
            if path.read_bytes() != contents[rel]:
                path.write_bytes(contents[rel])
                report["rewrote"].append(rel)
        except OSError as error:
            report["failed"].append(f"{rel}: rewrite: {error}")
    for rel in sorted(current - wanted):
        path = base / rel
        try:
            path.unlink()
            report["removed"].append(rel)
        except OSError as error:
            report["failed"].append(f"{rel}: remove: {error}")
    after = snapshot_config(base)
    before = {rel: [len(data), hashlib.sha1(data).hexdigest()[:12]] for rel, data in contents.items()}
    report["matches_snapshot"] = after == before
    return report


def config_key_exists(root: Path | str, key: str) -> bool:
    """Whether one named config key exists, for tests that assert on a key by name."""
    return (Path(root).expanduser() / key).is_file()


def read_config_value(root: Path | str, key: str) -> str | None:
    """The stored value of one config key, or None when the key does not exist.

    COSMIC stores one file per key, so the file's text *is* the value: `is_dark` reads `true`, the
    wallpaper key reads a list of per-output paths.  Asserting on the value rather than only on the
    key changing is what lets a test tell "the switch wrote something" from "the switch wrote `true`",
    and it is how item 9's "does not affect other aspects of the theme" becomes a comparison of two
    stored values instead of a screenshot.
    """
    path = Path(root).expanduser() / key
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None


def diff_config(before: dict[str, Sequence[Any]], after: dict[str, Sequence[Any]]) -> dict:
    """What a control wrote.  `appeared` is the common case, because defaults are not stored.

    `values` is additive (measured 2026-12-28, close4: the appearance no-op failed on
    `auto_switch` changing, and the bundle could say WHICH key but not old->new, leaving the
    finding half-readable).  Key lists keep their exact shape for existing consumers; `values`
    records before/after for every changed key so a verdict like "clicking the selected mode
    rewrites a neighbouring setting" can be seen, not just counted.
    """
    changed = sorted(key for key in after if key in before and after[key] != before[key])
    return {
        "appeared": sorted(key for key in after if key not in before),
        "changed": changed,
        "gone": sorted(key for key in before if key not in after),
        "values": {key: {"before": before[key], "after": after[key]} for key in changed},
    }


def run_witness(command: str, *, timeout: float = 60.0) -> dict[str, Any]:
    """Run one witness command and record its answer.

    `shell=True` because the witnesses people write are pipelines (`pactl list sinks | grep -c ...`),
    and every one of them is recorded verbatim so a reviewer can re-run it.  These are read-only
    queries by construction: a witness that changes state is an action and belongs in the workflow.
    """
    done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=timeout)
    return {
        "command": command,
        "returncode": done.returncode,
        "stdout": (done.stdout or "").strip(),
        "stderr": (done.stderr or "").strip(),
        "answer": " ".join(((done.stdout or "") + " " + (done.stderr or "")).split())[:200],
    }


def run_witnesses(commands: Sequence[str], *, timeout: float = 60.0) -> dict[str, dict[str, Any]]:
    """Several witnesses at once, keyed by command text."""
    return {command: run_witness(command, timeout=timeout) for command in commands}


def witness_changes(before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]) -> dict:
    """Which witnesses moved, and how.

    The `moved` list is the usual verdict for a "does this control do anything" item; an empty list
    means either the control is broken or the wrong witness was chosen, and the report shows both
    sides so the reader can tell which.
    """
    moved, unchanged = [], []
    for command, record in before.items():
        other = after.get(command, {})
        if record.get("answer") != other.get("answer"):
            moved.append({"command": command, "before": record.get("answer"),
                          "after": other.get("answer")})
        else:
            unchanged.append({"command": command, "answer": record.get("answer")})
    return {"moved": moved, "unchanged": unchanged,
            "any": bool(moved), "note": "an unchanged witness is a finding, not a formatting detail"}
