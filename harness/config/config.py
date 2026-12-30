import json
import os
import time
from pathlib import Path

__all__ = [
    "llm_config",
    "llm_timeout",
    "login_config",
    "network_config",
    "ollama_config",
    "section",
    "settings_provenance",
    "strata_config",
    "get_screenshot_tool",
    "debug_artifacts",
]


def _config_path():
    return Path(__file__).resolve().parents[2] / 'config.json'


def section(name: str) -> dict:
    """One top-level section of config.json, or {} - forgiving read, same as the rest of this module.

    Per-box facts (which Bluetooth peer to reach, say) belong in config.json, never hardcoded in
    test code: `docs/bluetooth-peer-pi.md` names the sections this is for.
    """
    config_path = _config_path()
    if not config_path.exists():
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, ValueError):
        return {}
    value = config.get(name)
    return value if isinstance(value, dict) else {}


def settings_provenance() -> dict:
    """Which settings file this run actually read, and what is in it - names only, never values.

    Added because an empty section can mean two different things, and the difference decides who has to do something:

    * the hub never set it, or
    * the hub set it and this box was never given it - a hand-driven run (`scripts/lab-run.sh`) deploys code and arms
      the box, but the settings push is part of a **hub-submitted** run, so a box whose `config.json` predates the
      setting runs under a stale file.  Measured on 2026-12-30 on 10.17.90.120: the file there still came from
      `setup.sh` on 2026-12-29 and had no `network` section, and checklist item 1 skipped blaming a hub that had in
      fact named the network two days earlier.

    The mode is included because one of these sections holds a passphrase and a login password: a file that is not
    0600 is a finding about the box, not a detail.
    """
    config_path = _config_path()
    report: dict = {"path": str(config_path), "exists": config_path.is_file(), "sections": [],
                    "mode": "", "modified": ""}
    if not report["exists"]:
        report["note"] = ("no settings file on this box: every section is unset, and a hub that has named a network "
                          "has never delivered it")
        return report
    try:
        information = config_path.stat()
        report["mode"] = oct(information.st_mode & 0o777)
        report["modified"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(information.st_mtime))
        with open(config_path, "r", encoding="utf-8") as config_file:
            config = json.load(config_file)
        report["sections"] = sorted(key for key, value in config.items()
                                    if isinstance(value, dict) and value or isinstance(value, (str, int, float, bool)))
        report["empty_sections"] = sorted(key for key, value in config.items() if isinstance(value, dict) and not value)
    except (OSError, ValueError) as error:
        report["note"] = f"this box's settings file could not be read: {type(error).__name__}: {error}"
    if report["mode"] not in ("", "0o600"):
        report["note"] = (f"mode {report['mode']} is wider than 0600, and this file holds the network passphrase and "
                          "the login password")
    return report


def login_config() -> dict:
    """The account credential this hub supplied: `password`, which on these boxes is also the keyring's.

    Needed because COSMIC's Wi-Fi page is gated by a modal `Unlock Login Keyring` prompt while the login keyring
    is locked, and the only way into a running secrets service's locked collection is to answer that prompt the way
    a person does (measured 2026-12-29, and the reasons a CLI route does not exist are in
    `harness/cosmic/keyring.py`).  Autologin is the reason it is locked at all: `pam_gnome_keyring auto_start` has
    no password to work with when nobody types one.

    `{}` when nothing is set, and a caller must then refuse the networking item rather than drive a page it has
    not earned the right to read.  The value is never logged or archived.
    """
    password = str(section("login").get("password") or "")
    return {"password": password} if password else {}


def network_config() -> dict:
    """The Wi-Fi network this suite is allowed to disconnect from: `ssid`, `psk`, maybe `interface`, `profile`.

    Every value here comes from the hub's settings page.  Nothing in this repository carries a network's key: the
    item reads what a person entered, and refuses the item outright when they have not entered it.  That is also why
    the password a GUI join has to type is never written into a test file - it is the same `network.psk` the rejoin
    ladder hands to `nmcli --ask`, from the same place.

    `other_ssid` is the second network of the wrong-password measurement (a **name** only: no second key is stored
    anywhere, because the key that gets typed there is the first one, which is wrong for it).

    These arrive from the hub (`hub/config.py`'s `network.*` fields, delivered in the usual 0600 settings
    push) and are never invented here, because none of them is answerable on the box.  Measured 2026-12-29:
    forgetting a network **deletes the profile that held its key** (`802-11-wireless-security.psk-flags: 0 (none)`
    while the lab's profile existed), so getting back in needs a password that no command on the box can read;
    and which network the lab allows to be broken is a decision about the lab, not a fact about a machine.

    Returns `{}` when nothing is configured.  A caller must then refuse the item and say so in the skip reason:
    a checklist line about networking stays unchecked with a reason, rather than becoming a skip that reads like
    a pass or a pass that never happened.
    """
    return {key: str(value) for key, value in sorted(section("network").items())
            if key in ("ssid", "psk", "interface", "profile", "other_ssid") and str(value or "")}


def debug_artifacts() -> bool:
    """Keep every intermediate frame in the run bundle, not only the ones a verdict rests on.

    Default off, and off is the right default: one panel auto-hide item archived **54 files** when every
    capture was moved into the bundle, and all but a handful were redundant crops of the same strip.  An
    artifact that is not evidence for something costs archive size, the audit's time, and review time, and it
    buries the frames that do matter.

    So a producer says which frame is a witness (`_shoot(..., evidence=True)`), and frames that are only
    working images stay in scratch until a failure flushes them.  Two ways to turn everything on when a
    perception loop is being tuned:

        GUI_TESTING_DEBUG_ARTIFACTS=1 pytest ...        # per run, no file edited
        "artifacts": {"debug": true}                    # in config.json, per box

    Either one is recorded in the run's `code_digest`-adjacent metadata, so a bundle with 400 frames and a
    bundle with 12 are not compared as if they were the same kind of run.
    """
    flag = os.environ.get("GUI_TESTING_DEBUG_ARTIFACTS", "").strip().lower()
    if flag in ("1", "true", "yes", "on"):
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    config_path = _config_path()
    if not config_path.exists():
        return False
    try:
        with open(config_path, "r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, ValueError):
        return False
    value = (config.get("artifacts") or {}).get("debug", False)
    if isinstance(value, bool):
        return value
    # Text has to be read as text.  `bool("false")` is True in Python, so a config file (or a hub settings push)
    # carrying `"debug": "false"` would switch "archive every frame" **on** while every page and file said off -
    # and a bundle with 400 frames and one with 12 would be compared as the same kind of run.
    return str(value).strip().lower() in ("1", "true", "yes", "on")

def llm_config() -> dict:
    """Provider-aware LLM settings: {'provider', 'timeout', 'ollama', 'strata'}.

    The "llm" section names the active provider, sets the shared request
    policy, and holds each provider's connection settings:

        "llm": {
          "provider": "ollama",
          "timeout": 300,
          "ollama": {"REMOTE_OLLAMA_IP": ..., "REMOTE_OLLAMA_PORT": ..., "model": ...},
          "strata": {"host": ..., "port": ..., "model": ..., "api_key": optional}
        }

    ``timeout`` is deliberately outside the provider sections: one run has one
    reply budget no matter which server answers it.
    """
    config_path = _config_path()
    if not config_path.exists():
        print("ERROR: config file not found. Please run setup.sh")
        return {'provider': 'ollama', 'timeout': None, 'ollama': {}, 'strata': {}}
    with open(config_path, 'r', encoding='utf-8') as config_file:
        config = json.load(config_file)
    llm = config.get('llm') or {}
    return {
        'provider': llm.get('provider', 'ollama'),
        'timeout': llm.get('timeout'),
        'ollama': llm.get('ollama') or {},
        'strata': llm.get('strata') or {},
    }

def llm_timeout() -> float | None:
    """Configured reply budget in seconds, or ``None`` if unset.

    ``llm.timeout`` is the single knob. A key inside the selected provider's
    section is still accepted, for configs written before it was hoisted, but it
    is read the same way for every provider - a provider class never gets to
    have its own default.
    """
    llm = llm_config()
    provider_section = llm.get(llm['provider']) or {}
    for raw in (llm.get('timeout'), provider_section.get('timeout')):
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None

def ollama_config() -> dict:
    return llm_config()['ollama']

def strata_config() -> dict:
    return llm_config()['strata']

def get_screenshot_tool() -> str | None:
    config_path = _config_path()
    if not config_path.exists():
        return None
    try:
        with open(config_path, 'r', encoding='utf-8') as config_file:
            config = json.load(config_file)
        tool = config.get('screenshot_tool')
        if isinstance(tool, str):
            tool = tool.strip()
            if tool:
                return tool
    except Exception:
        pass
    return None
