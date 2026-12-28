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
import json
import re
from pathlib import Path
from typing import Any

#: Field kinds: `text` (blank removes the key), `int` (validated range), `choice` (validated set),
#: `secret` (never rendered, blank means "leave the stored one alone").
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
    {"path": "artifacts.debug", "label": "Archive every frame", "kind": "choice",
     "choices": ("", "true", "false"), "default": "false",
     "help": "true keeps working frames as well as witness frames; it costs bundle size and buries the "
             "evidence, so it is off unless a perception loop is being tuned"},
)

#: Field paths that hold a secret.  Redaction is driven by this list, so a new secret cannot be added without
#: naming it here - which is the point.
SECRET_PATHS = tuple(field["path"] for field in FIELDS if field["kind"] == "secret")

#: Characters that have no business in an address or a model name.  These values are written to a JSON file and
#: never interpolated into a shell command, so this is not an injection guard - it is a typo guard, and a typo
#: in an address is what a "cannot reach the model" hour looks like.
_ADDRESS_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
_BAD_VALUE = (" ", "\n", "\t", ";", "|", "&", "`", "$", "*", "<", ">", "\\", '"', "'")

#: A dotted path into the document, one segment or more: `screenshot_tool` and `llm.ollama.model` are both
#: real keys (the harness reads `config["screenshot_tool"]` at the top level), so a submission that looks like
#: a path but is not in FIELDS is reported as unknown rather than stored.
PATH_RE = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)*$")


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


def validate(submitted: dict[str, str], *, existing: dict[str, Any] | None = None) -> tuple[dict[str, Any],
                                                                                           list[str]]:
    """Build a document from submitted form fields.  Returns (document, errors); errors mean 'nothing saved'.

    Every field in `FIELDS` is accounted for: present-and-blank removes the key (that is how a setting is
    turned off - absent means the harness's own default), absent means unchanged, and a secret is only touched
    when a value or a `clear:` box is submitted.  Partial application is not offered: half a settings change
    applied is how a box ends up pointing at a model that does not exist.
    """
    existing = existing if existing is not None else {}
    document = json.loads(json.dumps(existing))  # deep copy, stdlib, no surprises
    errors: list[str] = []
    for spec in FIELDS:
        path, kind = spec["path"], spec["kind"]
        name = f"clear:{path}"
        if kind == "secret":
            value = (submitted.get(path) or "").strip()
            if submitted.get(name):
                put(document, path, None)
            elif value:
                put(document, path, value)
            continue
        if path not in submitted:
            continue
        raw = (submitted[path] or "").strip()
        if raw == "":
            put(document, path, None)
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
        if kind == "choice":
            if raw not in spec["choices"]:
                errors.append(f"{spec['label']}: {raw!r} is not one of "
                              f"{', '.join(repr(c) for c in spec['choices'] if c) or '(empty)'}")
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
    provider = str(dig(document, "llm.provider") or "ollama")
    section = dig(document, f"llm.{provider}") or {}
    address = section.get("REMOTE_OLLAMA_IP") or section.get("host")
    if not address:
        errors.append(f"provider {provider!r} is selected but its address is empty: a run would fail in the "
                      f"locator, and the harness would blame the model for a settings mistake")
    return prune_empty(document), errors


def redact(document: dict[str, Any]) -> dict[str, Any]:
    """The document with secrets removed - what the unauthenticated `/config.json` endpoint serves."""
    copy = json.loads(json.dumps(document))
    for path in SECRET_PATHS:
        put(copy, path, None)
    return prune_empty(copy)


def secret_fingerprint(document: dict[str, Any], path: str) -> str | None:
    """A short, stable hash of a stored secret: enough to recognise a key, not enough to use it."""
    value = dig(document, path)
    if not value:
        return None
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:10]


def document_sha256(document: dict[str, Any]) -> str:
    """Hash of the document as a box would receive it, so a run's evidence names the settings it ran with."""
    canonical = json.dumps(redact(document), sort_keys=True).encode("utf-8")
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
        "artifacts_debug": dig(document, "artifacts.debug"),
        "secrets_set": {path: secret_fingerprint(document, path) for path in SECRET_PATHS
                        if secret_fingerprint(document, path)},
        "sha256": document_sha256(document),
    }


#: Top-level sections the hub's settings page owns, derived from the field paths so a new field cannot claim a
#: section without being counted.  Ownership here means **replaces**, not blends: the hub is the source of truth
#: for rig settings, and a section merged field-by-field would let a stale box value (an old model name, an old
#: provider's rows) silently win over the settings a person just saved.
HUB_OWNED_SECTIONS = frozenset(spec["path"].split(".")[0] for spec in FIELDS)


def merge_config(hub_document: dict[str, Any], box_document: dict[str, Any]) -> dict[str, Any]:
    """The document a box should receive: the hub's settings for the keys the hub owns, the box's own sections
    kept for everything else.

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
    for key, value in hub_document.items():
        if key.startswith("_"):
            continue
        merged[key] = value
    return prune_empty(merged)


def box_only_sections(hub_document: dict[str, Any], box_document: dict[str, Any]) -> list[str]:
    """Sections the box has that the hub does not model - reported, so a push never silently depends on them."""
    return sorted(key for key in box_document
                  if key not in hub_document and not key.startswith("_"))


def push_argv(target: str, remote_path: str) -> list[str]:
    """The command that delivers the document to a box: the JSON goes on **stdin**, never in the command line.

    A config value in the remote command line would be visible in the box's process list, and one secret field
    makes that a leak.  `umask 077` is in the remote command because the file holds that same field once it
    lands, and the box's own harness reads it as the user who ran it.
    """
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new",
            target, f"umask 077; mkdir -p $(dirname {remote_path}); cat > {remote_path}"]
