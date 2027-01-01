"""The hub-side settings: what a run needs that **cannot be measured on the box it runs on**.

Some facts about a run are discoverable on the device under test — its packages and their commits, its outputs,
its audio sinks, whether the compositor is up.  Those are witnesses, and the harness reads them from the box.
A different set has no answer on the box at all:

* where the vision model lives (address, port, model name) — the box cannot look at its own test rig;
* which provider is active, and the reply budget for one request;
* the hub's own address, so a box knows where to fetch probe audio from;
* the screenshot tool to use, and whether every working frame is archived.

Before this module those lived in a `config.json` that `setup.sh` wrote once, per box, by hand — so the hub's
run records said nothing about which vision server answered, and "we tested it" quietly depended on each box
happening to have a file.  This is that file, held centrally, edited on a page, **pushed to the box by the
worker before the run**, and recorded in the run's evidence.

Two honesty rules the shape follows from:

1. **The page edits what the harness reads.**  The document below is the same shape as the harness's
   `config.json` (see `harness/config/config.py`: `llm.provider`, `llm.timeout`, `llm.ollama.REMOTE_OLLAMA_IP`
   and friends), because a settings page that writes a file nothing consumes is decoration.
2. **A secret is never echoed.**  `llm.strata.api_key` may be set here; the page shows that it is set (and a
   short hash, so "is this the key I think it is" is answerable), the unauthenticated `/config.json` endpoint
   omits it, and only the ssh push to a lab box carries it.  What is *not* editable here at all: the lab host
   allow-list (`hub/store.py`, a code-reviewed boundary) and the box's sudo passphrase (a submitted job secret
   that lives in a 0600 file and is dropped when the job ends).
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from pathlib import Path
from typing import Any

#: Field kinds: `text` (blank removes the key), `int` (validated range), `choice` (validated set),
#: `secret` (never rendered, blank means "leave the stored one alone"), `ip` (validated as an address),
#: `ssid` (a Wi-Fi network name: a space is legal in one, a shell metacharacter is not, because every
#: witness the network item runs goes through `shell=True`).
#: `scope: "hub"` marks a field as the hub's own: not delivered to a box, and not overridable per host, because
#: it describes the hub's side of the connection rather than anything a suite on that box reads.
FIELDS: tuple[dict[str, Any], ...] = (
    {"path": "llm.provider", "label": "Vision provider", "kind": "choice",
     "choices": ("ollama", "strata"), "default": "ollama",
     "help": "which client the harness talks to; the other provider's rows stay editable so switching is a "
             "one-field change"},
    {"path": "llm.timeout", "label": "Reply budget (s)", "kind": "int", "minimum": 5, "maximum": 3600,
     "default": "", "help": "one run, one budget, whatever the server; blank uses the client's own default"},

    {"path": "llm.ollama.REMOTE_OLLAMA_IP", "label": "Ollama address", "kind": "text", "default": "",
     "help": "host or address of the Ollama server; the harness sends screenshots here when the "
             "deterministic locators cannot find a control"},
    {"path": "llm.ollama.REMOTE_OLLAMA_PORT", "label": "Ollama port", "kind": "int", "minimum": 1,
     "maximum": 65535, "default": "11434", "help": ""},
    {"path": "llm.ollama.model", "label": "Ollama model", "kind": "text", "default": "",
     "help": "model name as `ollama list` prints it"},

    {"path": "llm.strata.host", "label": "Strata host", "kind": "text", "default": "", "help": ""},
    {"path": "llm.strata.port", "label": "Strata port", "kind": "int", "minimum": 1, "maximum": 65535,
     "default": "", "help": ""},
    {"path": "llm.strata.model", "label": "Strata model", "kind": "text", "default": "", "help": ""},
    {"path": "llm.strata.api_key", "label": "Strata API key", "kind": "secret", "default": "",
     "help": "stored, never displayed; sent only in the ssh push to a lab box"},

    {"path": "screenshot_tool", "label": "Screenshot tool", "kind": "text", "default": "cosmic-screenshot",
     "help": "the command that captures the screen; blank lets the harness choose"},
    {"path": "resources.base_url", "label": "Resource base URL", "kind": "text", "default": "",
     "help": "where boxes fetch probe audio from - this hub, e.g. http://10.17.89.81:8080/resources"},
    {"path": "artifacts.debug", "label": "Archive every frame", "kind": "bool",
     "choices": ("", "true", "false"), "default": "false",
     "help": "true keeps working frames as well as witness frames; it costs bundle size and buries the "
             "evidence, so it is off unless a perception loop is being tuned.  Stored as a JSON true/false, "
             "because the box asks `bool(value)` and the string \"false\" is truthy in Python"},

    # Written 2026-12-29 for the checklist's first line, "Able to disconnect from and connect to a network",
    # which had been parked as "no runner that survives its own network being switched off".  Measured that
    # day, the parking reason is only half right - `scripts/lab-run.sh` starts the driver under `nohup setsid`
    # and every witness runs on the box, so a Wi-Fi flap costs the hub its watcher and its collect, not the run
    # - and what is actually missing is a network the harness is told about.  It cannot be read off the box:
    #
    #   * forgetting a network **deletes the profile that held its secret** (the lab's own profile reads
    #     `802-11-wireless-security.psk-flags: 0 (none)`), so any rejoin needs the password from outside;
    #   * NetworkManager answers an ssh-driven write at `auth_admin_keep` (`nmcli general permissions` says
    #     `settings.modify.system auth`, `enable-disable-wifi no`), while the desktop session is never asked -
    #     so the GUI is the privileged actor and the harness's own rejoin needs the armed helper;
    #   * the box cannot say which network is *allowed* to be broken, which is a decision about the lab.
    #
    # So a name, a password and (optionally) which radio to use are hub settings.  They are delivered to the
    # box in the usual 0600 push, and the item refuses - rather than skipping quietly - when they are absent.
    {"path": "network.ssid", "label": "Test Wi-Fi network name", "kind": "ssid", "default": "",
     "help": "the network the Network & wireless item connects to, and forgets, by name in the visible list.  "
             "With no name set the item states that this hub has not named a network, instead of pretending a "
             "checklist line was checked"},
    {"path": "network.psk", "label": "Test Wi-Fi network password", "kind": "secret", "pattern": "psk",
     "default": "",
     "help": "the test network's key, never a person's account password.  Stored on the hub, sent to the box in "
             "the 0600 settings push, and kept out of every command line and run record: the rejoin hands it to "
             "`nmcli --ask` on stdin, because `run_witness` records command text verbatim"},
    {"path": "network.profile", "label": "Saved connection name to back up", "kind": "text", "pattern": "profile",
     "default": "",
     "help": "the NetworkManager **profile** whose keyfile is copied aside before the network item forgets anything, "
             "by name, not by path.  Usually the same word as the network name; it differs when a connection was "
             "saved under another name.  Blank means the network name is used.  This is the one way back that works "
             "when the radio is the box's only route: `nmcli connection load` puts the profile, and the key inside "
             "it, back exactly as it was"},
    {"path": "network.other_ssid", "label": "Other Wi-Fi network (different password)", "kind": "ssid",
     "default": "",
     "help": "a network on this lab's air that does **not** take the password above, used to measure what a wrong "
             "password looks like: the network's own `Connect`, this hub's password typed into its prompt, and the "
             "answer read off whether the prompt comes back and whether any association happened.  This is the "
             "misclick case - COSMIC's password prompt does not say which network it belongs to, so typing the good "
             "key into the wrong row is what a stray click actually does.  The harness refuses it unless the box's "
             "own scan names it right now and no profile for it is saved.  No second password is stored anywhere: "
             "the key typed is the one above, which is wrong **for this network**"},
    {"path": "network.interface", "label": "Wi-Fi interface", "kind": "text", "default": "",
     "help": "blank means the device NetworkManager itself calls `wifi`.  Set it when a box has more than one "
             "radio, because the item refuses to act on a device it cannot name"},

    # Measured 2026-12-29 on 10.17.91.235: with the login keyring locked, COSMIC answers the Wi-Fi card with a
    # modal `Unlock Login Keyring / Authentication required` prompt that sits over the page every networking item
    # reads.  The keyring password is the account password on these boxes - `/etc/pam.d/common-password` carries
    # `password optional pam_gnome_keyring.so`, which keeps them in step - and autologin supplies no password at
    # login, which is why the keyring is locked in the first place.  There is no CLI way into a running daemon's
    # locked collection (measured: a second `--unlock` instance says `another secret service is running`, and
    # killing the session's daemon leaves the service with no owner), so the prompt has to be answered the way a
    # person answers it, and that needs the value.
    {"path": "login.password", "label": "Account password (also unlocks the login keyring)", "kind": "secret",
     "pattern": "password", "default": "",
     "help": "the same password the lab uses to log in, sudo and open the login keyring on these boxes.  Used to "
             "answer COSMIC's keyring prompt before a networking item reads the Wi-Fi page; typed as keystrokes, "
             "never logged, and never written into a run record or a bundle"},

    # Written 2026-12-28, when the hub gained a second physical network.  It has a lab link, a QA link and a
    # Wi-Fi link, all of which can reach a lab box, so "which wire carried this run's evidence" is no longer
    # answerable from the kernel's route table - measured directly: with the Wi-Fi and the copper both holding an
    # address in 10.17.88.0/22, the path chosen for a lab box changed when the interface was bounced.  A verdict
    # that took 9 s or 40 s to collect is easier to read when the wire is a stated choice, so the hub binds every
    # ssh and rsync to a named source address and records what it managed to use.
    # Written 2026-12-28, on the request that a regression run should name the build it is a claim about.  A
    # checklist item is only a regression result when the same item has a verdict on both sides of a comparison -
    # the baseline build (A) and the build under test (B) - so the expected version and commit for each side are
    # declared here, per box where a box needs its own, and `hub/builds.py` compares them against what the box's
    # own `apt-cache policy` says.  `scope: "target"` means the hub keeps this and a box does not receive it: an
    # expectation about a build is not a setting a suite reads, and delivering it would let a box's own file be
    # read as though it stated what the hub believed.
    {"path": "targets.cosmic-settings.baseline.version", "kind": "version", "scope": "target",
     "label": "A · baseline cosmic-settings version", "default": "",
     "help": "the package version this box should be running for a cosmic-settings run on the baseline build"},
    {"path": "targets.cosmic-settings.baseline.commit", "kind": "commit", "scope": "target",
     "label": "A · baseline cosmic-settings commit", "default": "",
     "help": "the source commit inside that version string; the identity when both sides have one"},
    {"path": "targets.cosmic-settings.candidate.version", "kind": "version", "scope": "target",
     "label": "B · candidate cosmic-settings version", "default": "",
     "help": "the package version this box should be running for a cosmic-settings run on the candidate build"},
    {"path": "targets.cosmic-settings.candidate.commit", "kind": "commit", "scope": "target",
     "label": "B · candidate cosmic-settings commit", "default": "",
     "help": "the source commit inside that version string; the identity when both sides have one"},
    {"path": "targets.cosmic-settings.baseline.deb", "kind": "file", "scope": "target",
     "label": "A · baseline cosmic-settings held package", "default": "",
     "help": "a .deb published on the hub's Settings page, under 'Files the boxes fetch', for a build the archives no longer carry: the hub "
             "copies it to the box and installs that file, and the box's own version answer is still the proof"},
    {"path": "targets.cosmic-settings.candidate.deb", "kind": "file", "scope": "target",
     "label": "B · candidate cosmic-settings held package", "default": "",
     "help": "a .deb published on the hub's Settings page, under 'Files the boxes fetch', for a build the archives no longer carry"},
    {"path": "targets.system76-power.baseline.version", "kind": "version", "scope": "target",
     "label": "A · baseline system76-power version", "default": "",
     "help": "the package version this box should be running for a system76-power run on the baseline build"},
    {"path": "targets.system76-power.baseline.commit", "kind": "commit", "scope": "target",
     "label": "A · baseline system76-power commit", "default": "",
     "help": "the source commit inside that version string; the identity when both sides have one"},
    {"path": "targets.system76-power.candidate.version", "kind": "version", "scope": "target",
     "label": "B · candidate system76-power version", "default": "",
     "help": "the package version this box should be running for a system76-power run on the candidate build"},
    {"path": "targets.system76-power.candidate.commit", "kind": "commit", "scope": "target",
     "label": "B · candidate system76-power commit", "default": "",
     "help": "the source commit inside that version string; the identity when both sides have one"},
    {"path": "targets.system76-power.baseline.deb", "kind": "file", "scope": "target",
     "label": "A · baseline system76-power held package", "default": "",
     "help": "a .deb published on the hub's Settings page, under 'Files the boxes fetch', for a build the archives no longer carry"},
    {"path": "targets.system76-power.candidate.deb", "kind": "file", "scope": "target",
     "label": "B · candidate system76-power held package", "default": "",
     "help": "a .deb published on the hub's Settings page, under 'Files the boxes fetch', for a build the archives no longer carry"},

    # A side can be a branch instead of a remembered version.  Measured on 2026-12-29: Pop publishes a staging
    # archive at http://apt.pop-os.org/staging/<branch>, one directory per branch and per pull request, and
    # `apt-manage add -y popdev:<branch>` (repolib 2.2.2 on this box) registers it for this release with a pin of
    # 1002 - above the release archive's 1001, which is why the branch build wins afterwards.  The hub stores the
    # branch name only: a branch is rebuilt whenever it moves, so its version is not knowable in advance and is
    # read from the box's own `apt-cache policy` answer after the lists are read.
    {"path": "targets.cosmic-settings.baseline.branch", "kind": "branch", "scope": "target",
     "label": "A · baseline cosmic-settings branch", "default": "",
     "help": "a Pop staging branch name, without the popdev: prefix - the release archive is usually the baseline, "
             "so this is normally left blank and the version declared instead"},
    {"path": "targets.cosmic-settings.candidate.branch", "kind": "branch", "scope": "target",
     "label": "B · candidate cosmic-settings branch", "default": "",
     "help": "a Pop staging branch name, without the popdev: prefix; the hub adds it with apt-manage, reads its "
             "lists, and installs the version this box's own apt-cache policy answer says that branch offers"},
    {"path": "targets.system76-power.baseline.branch", "kind": "branch", "scope": "target",
     "label": "A · baseline system76-power branch", "default": "",
     "help": "a Pop staging branch name, without the popdev: prefix"},
    {"path": "targets.system76-power.candidate.branch", "kind": "branch", "scope": "target",
     "label": "B · candidate system76-power branch", "default": "",
     "help": "a Pop staging branch name, without the popdev: prefix; the version for it is read from the box after "
             "the branch is added and apt-get update has read it"},

    {"path": "hub.bind_address", "label": "Address the hub calls a box from", "kind": "ip", "default": "",
     "scope": "hub",
     "help": "the source address every ssh and rsync to a lab box is bound to; blank lets the kernel route it. "
             "Stays on the hub - a box has no use for the hub's own socket"},
)

#: Sections that never leave the hub, derived from the fields' scope rather than a hand-kept list.
#:
#: They also never become defaults.  A form that edits `defaults` reads the stored document through `defaults_of`,
#: and a fallback that sweeps "every top-level key" into `defaults` would move the hub's socket choice into the
#: document delivered to every box - measured 2026-12-29 as `defaults.hub.bind_address` in the live store, after a
#: hub save followed by an unrelated defaults save.
LOCAL_ONLY_SECTIONS = frozenset(spec["path"].split(".")[0] for spec in FIELDS if spec.get("scope") == "hub")


def editable_fields(*, per_host: bool = False, only_hub: bool = False) -> tuple[dict[str, Any], ...]:
    """The fields a form may edit.

    `per_host` drops the hub's own fields, which have no per-box meaning; `only_hub` is the same filter seen from
    the other side, and is what the hub form uses.  One filter in one place is the point: two hand-written lists
    of "which form owns which field" drift, and the one that drifted is the one a mistake reaches.
    """
    return tuple(spec for spec in FIELDS
                 if not (per_host and spec.get("scope") == "hub")
                 and not (only_hub and spec.get("scope") != "hub"))

#: Field paths that hold a secret.  Redaction is driven by this list, so a new secret cannot be added without
#: naming it here - which is the point.
SECRET_PATHS = tuple(field["path"] for field in FIELDS if field["kind"] == "secret")

#: Characters that have no business in an address or a model name.  These values are written to a JSON file and
#: never interpolated into a shell command, so this is not an injection guard - it is a typo guard, and a typo
#: in an address is what a "cannot reach the model" hour looks like.
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._:-]+$")

#: An apt version string (`1.12.0~1795559883~24.04~33991c1`, `1:2.3+dfsg-1`) and a git commit.  Both are
#: compared exactly, so both are validated as text before they are ever allowed to disagree with a box.
_VERSION_RE = re.compile(r"^[A-Za-z0-9._+~:-]+$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
#: Measured 2026-12-29 against the whole published index of Pop staging branches (278 of them): the names use
#: letters, digits, dots and dashes only - no slash, no colon, no space.  repolib's own validator rejects a slash,
#: and it builds the archive path from the branch, so anything outside this set cannot name a branch.
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
#: A held `.deb` published on the hub's Settings page, under "Files the boxes fetch".  A file **name**, never a path or a URL: the hub takes it
#: out of its own resources directory, so anything that could climb out of that directory, or be read as something
#: other than one file name at the remote end, is refused here rather than in an ssh error on a lab box.
_DEB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+~-]*\.deb$")
_BAD_VALUE = (" ", "\n", "\t", ";", "|", "&", "`", "$", "*", "<", ">", "\\", '"', "'")

#: A Wi-Fi network name, as this project is willing to drive it.  802.11 allows 32 bytes of anything, and a
#: lab's real scan contains names outside printable ASCII (`TestNet Rma 2.4` has a space; a phone hotspot
#: name may hold emoji).  A name with a shell metacharacter would break or inject into a witness built with
#: `shell=True`, and a name outside printable ASCII is read by tesseract unpredictably, so a network whose
#: name needs either is not a test network: the page refuses it and says so rather than storing something the
#: harness cannot aim at.  A space is legal and expected.
#:
#: The metacharacters are refused **inside the character class**, not only by the `_SSID_BAD` clause below, so
#: this one regex is the whole rule: `harness/reboot/helper.py` validates the same field on the box with its own
#: copy, and a pin that compares the two regexes is only meaningful if each one carries every part of the rule.
#: `_SSID_BAD` stays because the message it produces names the reason a name was refused.
_SSID_META = r";|&`$*<>\\\"'"
_SSID_RE = re.compile(r"^(?!.*[" + _SSID_META + r"])[!-~ ]{1,32}$")
_SSID_BAD = tuple(character for character in _BAD_VALUE if character != " ")
#: A WPA2/WPA3 passphrase: 8-63 printable characters, no newline or tab, because the rejoin feeds it to
#: `nmcli --ask` as **one stdin line** and a newline there is two answers, not one secret.
#:
#: Deliberately looser than a name: a real WPA key may contain `;` or `$`, and it never reaches a shell or an
#: argument - the rejoin writes it to a subprocess's stdin.  Refusing characters a valid key can hold would
#: lock the lab out of its own network for a reason that has nothing to do with safety.
_PSK_RE = re.compile(r"^[\x21-\x7e ]{8,63}$")
#: `pattern` names on field specs, so a secret can be validated without becoming a second kind - and
#: `SECRET_PATHS` keeps being derived from `kind == "secret"`, which is what redaction is driven by.
#: A saved connection's name, which on the box is used to build a **filename** in root-owned code, so it is far
#: stricter than an SSID (an SSID may legitimately contain `/`; a filename may not).  Mirrored by
#: `harness/reboot/helper.py:PROFILE_ID_RE` and pinned against it in `tests/test_network_item.py`.
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

_PATTERN_RULES = {"psk": (_PSK_RE, "a WPA passphrase is 8-63 printable characters, with no newline"),
             "password": (re.compile(r"^[ -~]{1,256}$"),
                          "a password is printable characters, with no newline and no leading or trailing space"),
             "profile": (_PROFILE_ID_RE, "a saved connection name is 1-80 characters of letters, digits, `.`, `_`, "
                                         "`-`, with no path separators, because it names a file on the box")}
# The old name stays bound: pins and callers reach `_PATTERNS` by that name.
_PATTERNS = _PATTERN_RULES

#: A dotted path into the document, one segment or more: `screenshot_tool` and `llm.ollama.model` are both
#: real keys (the harness reads `config["screenshot_tool"]` at the top level), so a submission that looks like
#: a path but is not in FIELDS is reported as unknown rather than stored.
#: A dotted settings path.  The first segment stays conservative; later segments may contain `-`, because
#: `targets.cosmic-settings.candidate.version` names a suite and this project's suite names have hyphens.  A path
#: here is a JSON key, never a shell word, so widening it is not a security choice.
PATH_RE = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_-]*)*$")


def field(path: str) -> dict[str, Any] | None:
    return next((item for item in FIELDS if item["path"] == path), None)


def dig(document: dict[str, Any], path: str) -> Any:
    """A dotted path's value, or None if any part is absent."""
    node: Any = document
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def put(document: dict[str, Any], path: str, value: Any) -> None:
    """Set a dotted path, creating sections as needed.  `None` removes the key; `prune_empty` then drops a
    section that ended up empty, so turning a setting off leaves nothing that reads like a setting."""
    parts = path.split(".")
    node = document
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError(f"{path}: {part} is not a section")
    if value is None:
        node.pop(parts[-1], None)
    else:
        node[parts[-1]] = value


def prune_empty(document: dict[str, Any]) -> dict[str, Any]:
    """Drop sections that ended up empty, so a removed key does not leave `{}` behind as if it were a setting."""
    cleaned: dict[str, Any] = {}
    for key, value in document.items():
        if isinstance(value, dict):
            value = prune_empty(value)
            if not value:
                continue
        cleaned[key] = value
    return cleaned


# ------------------------------------------------------------------------------------
# Per-host profiles: universal defaults, plus the exceptions a particular machine needs
# ------------------------------------------------------------------------------------

#: One file holds the universal settings and the per-host exceptions, because the person editing the page has to
#: see both at once, and a run has to name which pair produced its configuration.
DEFAULTS_KEY = "defaults"
HOSTS_KEY = "hosts"

#: Shape only.  Deciding whether a machine may be touched at all is `hub.store.host_allowed`, which stays in
#: reviewed code rather than behind a form field.
HOST_SHAPE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def is_profiled(document: dict[str, Any]) -> bool:
    return DEFAULTS_KEY in document or HOSTS_KEY in document


def defaults_of(document: dict[str, Any]) -> dict[str, Any]:
    """The universal settings.

    A file written before profiles is the universal settings, so it stays readable without a migration step:
    `is_profiled` is false and every key of the document is a default - except the hub's own sections, which were
    never defaults and must not become ones.
    """
    if not is_profiled(document):
        return {key: value for key, value in document.items()
                if not key.startswith("_") and key != "_unreadable" and key not in LOCAL_ONLY_SECTIONS}
    return json.loads(json.dumps(document.get(DEFAULTS_KEY) or {}))


def host_names(document: dict[str, Any]) -> list[str]:
    return sorted((document.get(HOSTS_KEY) or {}).keys())


def overrides_for(document: dict[str, Any], host: str) -> dict[str, Any]:
    return json.loads(json.dumps((document.get(HOSTS_KEY) or {}).get(host) or {}))


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """`over` wins per leaf.  A `null` in `over` **removes** the key, which is how one host turns a default off."""
    for key, value in over.items():
        if value is None:
            base.pop(key, None)
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def effective(document: dict[str, Any], host: str | None = None) -> dict[str, Any]:
    """What this host actually receives: the defaults with that host's overrides on top.

    The hub's own sections are carried across as they are stored, because callers that resolve a document are
    asking "what does this hub+box pair mean" - `summary()` names the source address a run was called from, and
    a resolver that dropped it would report that as unset.  What a **box** receives is decided afterwards by
    `for_box`, which drops these sections at every depth, so carrying them here cannot deliver them.
    """
    merged = deep_merge(defaults_of(document), overrides_for(document, host) if host else {})
    for key in LOCAL_ONLY_SECTIONS:
        if isinstance(document.get(key), dict):
            merged[key] = json.loads(json.dumps(document[key]))
    return prune_empty(merged)


def differences(base: dict[str, Any], updated: dict[str, Any]) -> dict[str, Any]:
    """Only the leaves of `updated` that are not what `base` says - including removals, recorded as `null`.

    Storing the difference instead of a copy is what makes "change one default, and every box that never
    overrode it follows" actually true, and it is what a run record can name honestly: this box ran with these
    settings of its own.
    """
    out: dict[str, Any] = {}
    for key, value in updated.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            inner = differences(base[key], value)
            if inner:
                out[key] = inner
        elif key not in base or base[key] != value:
            # A form submits text, and the stored default may be a number: `8002` and `"8002"` are the same
            # setting, and recording the second as an override would pin this box to a value it only appears to
            # disagree with - and then stop it following that default later, for no reason a person can see.
            if key in base and not isinstance(value, (bool, dict, list)) \
                    and not isinstance(base[key], (bool, dict, list)) \
                    and str(base[key]) == str(value):
                continue
            out[key] = value
    for key in base:
        if key not in updated:
            out[key] = None
    return out


def flatten_paths(document: dict[str, Any], prefix: str = "") -> list[str]:
    """The leaf paths of a (possibly nested) document, for reporting which settings a host overrides."""
    leaves: list[str] = []
    for key, value in document.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            leaves.extend(flatten_paths(value, prefix=f"{path}."))
        else:
            leaves.append(path)
    return sorted(leaves)


def load(path: Path) -> dict[str, Any]:
    """Read the hub's config document.  An unreadable or corrupt file is reported, never quietly treated as empty.

    A hub that read a half-written config as "nothing configured" would run its next suite with no vision
    endpoint and blame the model for it.
    """
    path = Path(path)
    if not path.exists():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return {"_unreadable": f"cannot read {path}: {error}"}
    if not text.strip():
        return {}
    try:
        document = json.loads(text)
    except ValueError as error:
        return {"_unreadable": f"{path} is not valid JSON: {error}"}
    if not isinstance(document, dict):
        return {"_unreadable": f"{path} holds {type(document).__name__}, expected an object"}
    return document


def save(path: Path, document: dict[str, Any]) -> None:
    """Write the document, 0600, atomically enough that a crash cannot leave a truncated config behind.

    0600 because it may carry the API key.  Write-then-rename because the harness reads this file mid-run on
    the box, and a reader that catches the instant of a partial write gets a JSON error it cannot explain.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(prune_empty(document), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(path)


def apply_fields(existing: dict[str, Any], submitted: dict[str, str], *,
                 per_host: bool = False, only_hub: bool = False) -> tuple[dict[str, Any], list[str]]:
    """Apply submitted form fields onto a copy of `existing`.  Returns (document, errors).

    Every editable field is accounted for: present-and-blank removes the key (that is how a setting is turned
    off), absent means unchanged, and a secret is only touched when a value or a `clear:` box is submitted.
    Partial application is not offered: half a settings change applied is how a box ends up pointing at a model
    that does not exist.

    `per_host` drops the hub's own fields, and is the reason a host form and the defaults form share one
    implementation - two validators for the same fields drift apart, and the second one is the one a mistake
    reaches.
    """
    document = json.loads(json.dumps(existing or {}))  # deep copy, stdlib, no surprises
    errors: list[str] = []
    for spec in editable_fields(per_host=per_host, only_hub=only_hub):
        path, kind = spec["path"], spec["kind"]
        name = f"clear:{path}"
        if kind == "secret":
            raw_secret = submitted.get(path) or ""
            value = raw_secret.strip()
            if submitted.get(name):
                put(document, path, None)
            elif value:
                # A secret is checked but never echoed: an error line is shown on a page and written to logs,
                # and a password that appears in a validation message has leaked twice over.
                pattern = _PATTERNS.get(spec.get("pattern") or "")
                if raw_secret != value:
                    errors.append(f"{spec['label']}: leading or trailing spaces are refused rather than "
                                  f"trimmed, because the box would then use a password nobody typed")
                elif pattern and not pattern[0].match(value):
                    errors.append(f"{spec['label']}: refused - {pattern[1]}.  "
                                  f"The value itself is not shown")
                else:
                    put(document, path, value)
            continue
        if path not in submitted:
            continue
        raw = (submitted[path] or "").strip()
        if raw == "":
            put(document, path, None)
            continue
        if kind == "ssid":
            submitted_raw = submitted[path] or ""
            if submitted_raw != submitted_raw.strip():
                errors.append(f"{spec['label']}: a network name with leading or trailing spaces is refused, "
                              f"not trimmed - the list on the screen has to be matched against this string "
                              f"exactly")
                continue
            if not _SSID_RE.match(raw) or any(bad in raw for bad in _SSID_BAD):
                errors.append(f"{spec['label']}: {raw!r} is not a name this harness can drive: 1-32 printable "
                              f"characters, no shell metacharacters (every witness for this item runs through "
                              f"a shell), and at most 32 characters because that is what 802.11 names")
                continue
            put(document, path, raw)
            continue
        if kind == "int":
            try:
                number = int(raw)
            except ValueError:
                errors.append(f"{spec['label']}: {raw!r} is not a number")
                continue
            low, high = spec.get("minimum"), spec.get("maximum")
            if low is not None and number < low or high is not None and number > high:
                errors.append(f"{spec['label']}: {number} is outside {low}..{high}")
                continue
            put(document, path, number if path.endswith("timeout") else str(number))
            continue
        if kind == "bool":
            # Stored as a real JSON boolean.  The box-side reader is `bool(value)`, and `bool("false")` is True in
            # Python: a hub that delivered the text "false" would switch "archive every frame" **on** on every box
            # it pushed to, silently, while the page said it was off.  Measured in review on 2026-12-29.
            if raw.lower() not in ("true", "false", "1", "0"):
                errors.append(f"{spec['label']}: {raw!r} is not true or false")
                continue
            put(document, path, raw.lower() in ("true", "1"))
            continue
        if kind == "choice":
            if raw not in spec["choices"]:
                errors.append(f"{spec['label']}: {raw!r} is not one of "
                              f"{', '.join(repr(c) for c in spec['choices'] if c) or '(empty)'}")
                continue
            put(document, path, raw)
            continue
        if kind in ("version", "commit"):
            # An apt version and a git commit are both strings a person copies, and both are compared exactly:
            # a stray character here produces a "mismatched" verdict about a build that is actually correct,
            # which is the worst kind of false alarm because it teaches nobody to trust the check.
            pattern = _VERSION_RE if kind == "version" else _COMMIT_RE
            if not pattern.match(raw):
                what = "a package version (digits, dots, ~, +, :, -)" if kind == "version" \
                    else "a git commit of 7-40 hex characters"
                errors.append(f"{spec['label']}: {raw!r} is not {what}")
                continue
            put(document, path, raw)
            continue
        if kind == "branch":
            # A branch name is a URL fragment on other people's infrastructure, so it is checked the way the tool
            # that consumes it checks it: repolib's `PopdevSource.validator` rejects a `/` and an empty branch, and
            # builds the archive path as http://apt.pop-os.org/staging/<branch>.  The `popdev:` prefix is refused
            # here because the hub adds it - storing "popdev:foo" would ask for /staging/popdev:foo, an archive
            # that does not exist, and the failure would surface as an apt error minutes into a job.
            if raw.startswith("popdev:"):
                errors.append(f"{spec['label']}: write the branch name on its own ({raw.split(':', 1)[1]!r}); the "
                              "hub adds the popdev: prefix when it calls apt-manage")
                continue
            if not _BRANCH_RE.match(raw):
                errors.append(f"{spec['label']}: {raw!r} is not a branch name - letters, digits, dot, dash and "
                              "underscore, with no slash and no popdev: prefix")
                continue
            put(document, path, raw)
            continue
        if kind == "file":
            # A held `.deb`, named and nothing else: the hub takes it out of its own resources directory, so a
            # path or URL here would be a settings mistake that only surfaces on a lab box.
            if not _DEB_RE.match(raw):
                errors.append(f"{spec['label']}: {raw!r} is not one .deb file name published on the Resources "
                              "page (no path, no URL)")
                continue
            put(document, path, raw)
            continue
        if kind == "ip":
            # `ipaddress` rather than a regex, because the whole point of this field is that a socket gets opened
            # to the value: something that parses as text but is not an address ("10.17.90") would fail on a lab
            # box, minutes into a job, with a message about ssh.
            try:
                ipaddress.ip_address(raw)
            except ValueError:
                errors.append(f"{spec['label']}: {raw!r} is not an IPv4 or IPv6 address; blank means the hub "
                              "lets the kernel choose")
                continue
            put(document, path, raw)
            continue
        # text
        if any(bad in raw for bad in _BAD_VALUE) or (path != "resources.base_url"
                                                     and not _ADDRESS_RE.match(raw)):
            errors.append(f"{spec['label']}: {raw!r} contains characters no address or model name uses")
            continue
        if path == "resources.base_url" and not raw.startswith(("http://", "https://")):
            errors.append(f"{spec['label']}: must start with http:// or https://")
            continue
        put(document, path, raw)
    unknown = sorted(key for key in submitted
                     if not key.startswith("clear:") and not field(key) and PATH_RE.match(key))
    if unknown:
        errors.append(f"not a setting this hub knows: {', '.join(unknown)}")
    return document, errors


def cross_field_errors(document: dict[str, Any]) -> list[str]:
    """Checks that only mean anything on a resolved document, not on one field at a time."""
    errors: list[str] = []
    # Only a provider that was actually selected is checked.  Falling back to "ollama" here would refuse a
    # document that simply has no vision settings yet - and a settings page that refuses to save an unfinished
    # document is a page nobody fills in.
    provider = str(dig(document, "llm.provider") or "")
    section = dig(document, f"llm.{provider}") or {} if provider else {}
    address = section.get("REMOTE_OLLAMA_IP") or section.get("host")
    if provider and not address:
        errors.append(f"provider {provider!r} is selected but its address is empty: a run would fail in the "
                      f"locator, and the harness would blame the model for a settings mistake")
    # A network the harness is allowed to disconnect from is named by a name **and** a way back in.  Measured
    # 2026-12-29: forgetting a network deletes the profile that held its key (the lab's own profile reads
    # `802-11-wireless-security.psk-flags: 0 (none)`), so a name with no password is a one-way door, and on the
    # lab boxes - whose only uplink is Wi-Fi - a one-way door is a box nobody can reach, not a failed test.
    ssid = str(dig(document, "network.ssid") or "")
    psk = str(dig(document, "network.psk") or "")
    if ssid and not psk:
        errors.append(f"network name {ssid!r} is set but its password is not: forgetting a network deletes the "
                      f"profile that held its key, so there is no way back in without it and the harness must "
                      f"refuse the item")
    if psk and not ssid:
        errors.append("a network password is stored but no network name is: a secret with nothing to use it "
                      "on is only a secret, and the item still has nothing to connect to")
    return errors


def save_defaults(document: dict[str, Any], submitted: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """Apply the universal-defaults form onto the stored document.

    The form edits `defaults`, not the top level, and it leaves `hosts` byte-for-byte alone.  That separation is
    the whole point of profiles: a default that moves should reach every box that never overrode it, and a box
    that did override it must not be edited by an unrelated change.  Per-host differences are stored against the
    defaults they were written next to, and the Settings page shows each box's resolved values, so a difference
    that now matches a new default is visible rather than silently reinterpreted.
    """
    updated, errors = apply_fields(defaults_of(document), submitted)
    if not errors:
        errors = cross_field_errors(updated)
    if errors:
        return document, errors
    stored: dict[str, Any] = {DEFAULTS_KEY: updated}
    # Sections this form does not edit are carried through untouched.  `hosts` is here because one box's difference
    # must not be rewritten by an unrelated default; `hub` is here because the hub's socket choice is not a default
    # at all, and losing it silently turns a stated link back into "the kernel decides".
    for key in (HOSTS_KEY, *LOCAL_ONLY_SECTIONS):
        value = json.loads(json.dumps(document.get(key) or {}))
        if value:
            stored[key] = value
    return prune_empty(stored), []


def save_hub(document: dict[str, Any], submitted: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """Apply the hub's own settings (`hub.*`), which are never part of a box's document.

    Deliberately a separate form and a separate save: mixing them is how a socket choice ends up delivered to, or
    overridable by, the machine it points at.
    """
    temp: dict[str, Any] = {"hub": json.loads(json.dumps((document.get("hub") or {})))}
    updated, errors = apply_fields(temp, submitted, only_hub=True)
    if errors:
        return document, errors
    stored = json.loads(json.dumps(document))
    if updated.get("hub"):
        stored["hub"] = updated["hub"]
    else:
        stored.pop("hub", None)
    return prune_empty(stored), []


def remove_host(document: dict[str, Any], host: str) -> tuple[dict[str, Any], list[str]]:
    """Forget a box's overrides.  The box keeps the defaults; nothing about the box itself is deleted, because the
    store's list of boxes comes from its runs and that record is not this page's to erase."""
    stored = json.loads(json.dumps(document))
    hosts = stored.get(HOSTS_KEY) or {}
    if host not in hosts:
        return document, [f"{host!r} has no settings of its own to remove"]
    hosts.pop(host)
    if not hosts:
        stored.pop(HOSTS_KEY, None)
    return prune_empty(stored), []


def validate(submitted: dict[str, str], *, existing: dict[str, Any] | None = None) -> tuple[dict[str, Any],
                                                                                           list[str]]:
    """The universal defaults.  Per-host settings go through `validate_host`."""
    document, errors = apply_fields(existing or {}, submitted)
    if not errors:
        errors = cross_field_errors(document)
    return prune_empty(document), errors


def validate_host(document: dict[str, Any], host: str,
                  submitted: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """One host's overrides, stored as a **difference** from the defaults rather than as a copy.

    A host is edited as if it were a whole document, so the form can show what that box would actually receive -
    inherited values included - and the leaf-by-leaf difference against the defaults is what gets written under
    `hosts.<host>`.  Two reasons that matters: a defaults change still reaches every box that never overrode it,
    and a run record can name the exceptions rather than reprinting settings that came from the defaults.

    A field the host sets back to the default value is dropped from its overrides: "same as the default" and
    "overrides to the same value" mean the same thing to the next person editing defaults, and keeping the second
    one is how a box silently stops following a default it agrees with.
    """
    if not HOST_SHAPE_RE.match(host or ""):
        return document, [f"{host!r} is not a usable host name or address"]
    base = defaults_of(document)
    #: The form carries the box it is editing as a field named `host`, and that name is not one of the box's
    #: settings.  Measured on 2026-12-29 by posting the form's own shape: with the name passed through, the
    #: unknown-key scan reported it and **every** per-box save was refused with "not a setting this hub knows:
    #: host".  A page that could open a box's profile could never save it.
    submitted = {key: value for key, value in (submitted or {}).items() if key != "host"}
    updated, errors = apply_fields(effective(document, host), submitted, per_host=True)
    if not errors:
        errors = cross_field_errors(updated)
    if errors:
        return document, errors
    if isinstance(updated, dict):
        # The hub's own section is carried into the resolved view so a form shows a truthful document, but it is
        # not this box's setting.  Differencing it against the defaults would file `hub.bind_address` as a host
        # override - stripped before delivery, so the page would advertise an override that changes nothing.
        updated = {key: value for key, value in updated.items() if key not in LOCAL_ONLY_SECTIONS}

    stored = (json.loads(json.dumps(document)) if is_profiled(document)
              # Migrating an unprofiled file is done at the moment a host is first added, not by a separate
              # step: the universal settings move under `defaults`, where `defaults_of` already knows to look.
              else {DEFAULTS_KEY: json.loads(json.dumps(base))})
    if not is_profiled(document):
        # The migration moves the *universal* settings under `defaults`.  The hub's own section is not a universal
        # setting and has nowhere to go inside `defaults`, so it is carried across at the top level: otherwise
        # adding the first box to a plain file would quietly unset the address the hub calls its boxes from.
        for key in LOCAL_ONLY_SECTIONS:
            if document.get(key):
                stored[key] = json.loads(json.dumps(document[key]))
    stored.setdefault(HOSTS_KEY, {})
    diff = differences(base, updated)
    if diff:
        stored[HOSTS_KEY][host] = diff
    else:
        stored[HOSTS_KEY].pop(host, None)
    return prune_empty(stored), []


def _redact_one(document: dict[str, Any]) -> dict[str, Any]:
    copy = json.loads(json.dumps(document))
    for path in SECRET_PATHS:
        put(copy, path, None)
    return prune_empty(copy)


def redact(document: dict[str, Any]) -> dict[str, Any]:
    """The document with secrets removed - what the unauthenticated `/config.json` endpoint serves.

    The profile shape is walked, not assumed: secrets live at `defaults.llm.*` and at `hosts.<box>.llm.*`, and a
    redaction written for the flat shape would publish a per-box API key from the store's own HTTP endpoint.
    """
    if not is_profiled(document):
        return _redact_one(document)
    served: dict[str, Any] = {DEFAULTS_KEY: _redact_one(defaults_of(document))}
    hosts = {host: _redact_one(overrides_for(document, host)) for host in host_names(document)}
    if hosts:
        served[HOSTS_KEY] = hosts
    # `prune_empty` is deliberately not applied to the whole served document: a host whose only override was a key
    # redacts to `{}`, and an empty entry here is the evidence that something was removed, not a section to tidy
    # away.
    return served


def dumps_redacted(document: dict[str, Any]) -> str:
    """The document **as a box would receive it**, secrets removed, as displayable JSON.

    Goes through `for_box` rather than dumping the hub's own document, so what the settings page shows is what a
    box gets - not the hub's keys plus a promise that some of them are dropped later.
    """
    return json.dumps(redact(for_box(document)), indent=2, sort_keys=True)


def fingerprint(value: Any) -> str:
    """A short, stable hash of a value: enough to recognise that a secret is set, not enough to use it."""
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:10] if value else ""


def secret_fingerprint(document: dict[str, Any], path: str) -> str | None:
    """A short, stable hash of a stored secret: enough to recognise a key, not enough to use it."""
    return fingerprint(dig(document, path)) or None


def document_sha256(document: dict[str, Any]) -> str:
    """Hash of the document **as a box would receive it**, so a run's evidence names the settings it ran with.

    `for_box` is part of that, not an afterthought: a hash of the hub's whole document would change when the hub's
    own socket settings changed, and a run's settings identity should not depend on which wire the hub used.
    """
    canonical = json.dumps(redact(for_box(document)), sort_keys=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()[:16]


def summary(document: dict[str, Any]) -> dict[str, Any]:
    """The one-line answer to "what was the rig configured as for this run" - secrets excluded."""
    provider = str(dig(document, "llm.provider") or "ollama")
    section = dig(document, f"llm.{provider}") or {}
    return {
        "provider": provider,
        "address": section.get("REMOTE_OLLAMA_IP") or section.get("host"),
        "port": section.get("REMOTE_OLLAMA_PORT") or section.get("port"),
        "model": section.get("model"),
        "timeout": dig(document, "llm.timeout"),
        "screenshot_tool": dig(document, "screenshot_tool"),
        "resources_base_url": dig(document, "resources.base_url"),
        "bind_address": dig(document, "hub.bind_address"),
        "targets": {suite: {side: (dig(document, f"targets.{suite}.{side}") or {})
                            for side in ("baseline", "candidate")}
                    for suite in ("cosmic-settings", "system76-power")
                    if any(dig(document, f"targets.{suite}.{side}") for side in ("baseline", "candidate"))},
        "artifacts_debug": dig(document, "artifacts.debug"),
        "secrets_set": {path: secret_fingerprint(document, path) for path in SECRET_PATHS
                        if secret_fingerprint(document, path)},
        "sha256": document_sha256(document),
    }


#: Top-level sections the hub's settings page owns, derived from the field paths so a new field cannot claim a
#: section without being counted.  Ownership here means **replaces**, not blends: the hub is the source of truth
#: for rig settings, and a section merged field-by-field would let a stale box value (an old model name, an old
#: provider's rows) silently win over the settings a person just saved.
#: Sections that stay on the hub: its own socket settings, and the builds it expects a box to be running.  A
#: box's `config.json` is for settings a suite reads; "which build do we believe this machine is on" is a
#: statement about the lab, and delivering it would let a machine's own file be read as the hub's belief.
NOT_DELIVERED_SECTIONS = frozenset(spec["path"].split(".")[0] for spec in FIELDS
                                   if spec.get("scope") in ("hub", "target"))

HUB_OWNED_SECTIONS = frozenset(spec["path"].split(".")[0] for spec in FIELDS
                               if spec.get("scope") not in ("hub", "target"))


def for_box(document: dict[str, Any]) -> dict[str, Any]:
    """The part of the hub's document that a box may see.

    Everything the hub sends to a box is a rig setting.  `hub.*` is not: it says how the hub reaches the box, and
    delivering it would let a suite on a lab machine read - or, if somebody edited the box's copy, steer - the
    hub's own socket choices.  `targets.*` is not either: it is the lab's belief about a build, and a box's own
    file being read as that belief is how a check on a machine ends up grading the machine's own claim.

    The strip is **depth-aware**, because that is where the leak actually was.  Both sections are legitimately
    stored inside `defaults` (a hub-wide declaration) and inside `hosts.<box>` (a per-box one), and dropping them
    only at the top level left them travelling inside those sections - measured 2026-12-29, when a hub save
    followed by a defaults save put `hub.bind_address` into `defaults` and the next push would have shipped it.

    `hosts` itself is not delivered at all.  A box's harness reads a flat document; its own difference has to be
    resolved by the hub first, which is what `merge_config`'s `host=` does.  Shipping every box's differences to
    every box would be a leak with no reader on the other end.
    """
    def stripped(section: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in section.items() if key not in NOT_DELIVERED_SECTIONS}

    out: dict[str, Any] = {}
    for key, value in document.items():
        if key in NOT_DELIVERED_SECTIONS or key.startswith("_") or key == HOSTS_KEY:
            continue
        if key == DEFAULTS_KEY and isinstance(value, dict):
            out[key] = stripped(value)
        else:
            out[key] = value
    return out


def merge_config(hub_document: dict[str, Any], box_document: dict[str, Any], *,
                 host: str | None = None) -> dict[str, Any]:
    """The document a box should receive: the hub's settings for the keys the hub owns, the box's own sections
    kept for everything else.

    With a `host`, the hub's document is **resolved for that box first** - universal defaults plus that box's
    differences.  Without it, a per-box difference never reaches the box: the delivered file carries `defaults`
    and an inert `hosts` blob that a box's flat reader ignores, so a setting somebody set for one machine on the
    Settings page silently does not apply there, while the page shows the resolved value.  That gap between what
    the page claims and what the machine receives is the reason `host=` is not optional in `push_dut_config`.

    A box's `config.json` is not only rig settings.  It also holds facts about that machine - which Bluetooth
    peer to reach (`docs/bluetooth-peer-pi.md`), and anything else a suite needs to know about the hardware in
    front of it.  Overwriting the whole file with the hub's document would delete those, and the next run that
    needs a peer would fail for a reason that has nothing to do with the product.

    So: sections the hub models are replaced (that is the point of a central settings page - no stale field on
    a box may outvote what a person just saved), and sections the hub does not model are left exactly as the
    box had them.  The second half is what `box_only_sections` reports, so a run's evidence says which parts of
    its own configuration the hub did not control.
    """
    merged = json.loads(json.dumps(box_document))
    source = effective(hub_document, host) if host else hub_document
    for key, value in for_box(source).items():
        merged[key] = value
    return prune_empty(merged)


def box_only_sections(hub_document: dict[str, Any], box_document: dict[str, Any], *,
                      host: str | None = None) -> list[str]:
    """Sections the box has that the hub does not model - reported, so a push never silently depends on them.

    Compared against the resolved document when a host is given, because that is what was actually delivered:
    a section the hub models for this box is not a section the box was left alone about.
    """
    source = effective(hub_document, host) if host else hub_document
    modelled = set(for_box(source)) | set(NOT_DELIVERED_SECTIONS)
    return sorted(key for key in box_document if key not in modelled and not key.startswith("_"))


def push_argv(target: str, remote_path: str, *, options: list[str] | None = None) -> list[str]:
    """The command that delivers the document to a box: the JSON goes on **stdin**, never in the command line.

    A config value in the remote command line would be visible in the box's process list, and one secret field
    makes that a leak.  `umask 077` is in the remote command because the file holds that same field once it
    lands, and the box's harness is what reads it as the user who ran it.

    `umask` alone is **not** enough, and measuring that is why the `chmod` is here too: umask decides the mode of a
    file that is *created*, and `cat >` on a file that already exists leaves the existing mode alone.  Measured on
    2026-12-30, 10.17.90.120's `gui-testing/config.json` was still mode **0664** after a push the hub recorded as
    "0600 on the box" - it had been written by `setup.sh` first, and the world-readable file holds this lab's Wi-Fi
    passphrase and the login password.  So the mode is set, and `push_dut_config` reads it back rather than quoting
    the intention.

    `options` carries the ssh arguments the hub's chosen source address lives in, so a push crosses the same wire
    as the rest of the job rather than whatever the route table happens to prefer.
    """
    return ["ssh", *(options or ["-o", "BatchMode=yes", "-o", "ConnectTimeout=25",
                                 "-o", "StrictHostKeyChecking=accept-new"]),
            target, f"umask 077; mkdir -p $(dirname {remote_path}); cat > {remote_path}; chmod 600 {remote_path}"]
