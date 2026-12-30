# Configuration

## Config File

Create `config.json` from the example:

```bash
cp config.example.json config.json
```

### What the hub delivers, and what never arrives

When the hub runs a suite on this machine, it writes its own settings to `~/gui-testing/config.json` before the
driver launches, and the run record names which document that was (`dut_config.sha256`) and which sections of the
box's own file it left alone (`box_sections_kept`).

The document a box receives is **flat and already resolved**: universal defaults with that box's differences merged
in.  Three things are deliberately absent, and their absence is the point:

* `hosts` — the hub's per-box profiles.  A box's harness reads a flat file, so shipping the map would mean a
  difference somebody set for this machine applied nowhere while the hub's page showed it as applied;
* `targets` — the lab's declaration of which build a box should be running.  A machine being measured must not be
  able to read or edit the expectation it is being graded against; the hub asks the box what it has installed
  (`apt-cache policy`) and compares on its own side;
* `hub` — the source address the hub calls this box from.

So a fact about this machine that a suite needs (a Bluetooth peer, a display layout) belongs in a section the hub
does not model, and it survives a push.  If the push fails, the run proceeds on this file and the run page says the
settings were the box's, not the hub's.

### Options

```json
{
  "llm": {
    "provider": "ollama",
    "timeout": 300,
    "ollama": {
      "REMOTE_OLLAMA_IP": "192.168.1.100",
      "REMOTE_OLLAMA_PORT": "11434",
      "model": "qwen3-vl:8b"
    },
    "strata": {
      "host": "192.168.1.100",
      "port": "8080",
      "model": "<multimodal-gguf-name>"
    }
  },
  "screenshot_tool": "gnome-dotool",
  "network": {
    "ssid": "TestNet",
    "psk": "example-not-a-real-key",
    "interface": "wlp192s0"
  }
}
```

`screenshot_tool` is optional: omit it and the backend is chosen from
`XDG_CURRENT_DESKTOP` - `cosmic-screenshot` for COSMIC, `gnome-dotool` for
GNOME. The valid values are exactly those two.

**`TestNet` and `example-not-a-real-key` above are placeholders, not this lab's network.**  A real name and a real key
are typed once on the hub's Settings page, live only in the hub's 0600 store, and reach a box only inside the 0600 push
this section describes.  Nothing in this repository holds either one, in code, fixtures, docs or a checklist: the
synthetic spellings exist so the offline pins can still exercise the shapes that matter (a neighbour whose name starts
with the named network, a name the page reads across two words, a name with an underscore, a hidden network with no
name at all).  `scripts/check_staged_secrets.py` enforces it at commit time: it refuses a credential literal that does
not say it is a fixture, a hex run shaped like a digest of one, a command that forces a radio scan, and any staged line
carrying a value the hub currently holds - those values are fetched from the hub when the check runs and are never
listed in this file, because a denylist of secrets is a copy of them.

`network` is the network the Network & wireless checklist item is allowed to disconnect from, and the key for
getting back onto it.  Normally you set it on the hub's Settings page - these are hub fields (`network.ssid`,
`network.psk`, `network.interface`) delivered in the 0600 push - and a box's own copy survives a push only if the
hub has not modelled them.  Neither value can be read off the box:

* **forgetting a network deletes the profile that held its key.**  Measured on the lab's own profile while it
  existed: `802-11-wireless-security.psk-flags: 0 (none)`, meaning the secret lived in that file and nowhere else.
  So a rejoin needs the password from outside, and a name without a password is refused by the validator rather
  than stored;
* **which network may be broken is a decision about the lab**, not a fact about a machine.  Both lab boxes' only
  uplink is Wi-Fi (`ip route show default` → `dev wlp192s0` / `dev wlp131s0f0`, both ethernet `unavailable`), so
  the item that forgets the active network is disconnecting the hub's own path to the box;
* the harness is not authorised to write to NetworkManager itself: `nmcli general permissions` answers
  `settings.modify.system auth` for an ssh-driven caller, while the desktop session is never asked.  So the
  disconnect/forget happens in the GUI under test, and the harness's way back in is the run's own root grant
  (`sudo -n` on the harness helper's `network` verb), never a general `nmcli` grant.

An unset `network` is reported by the preflight as `test network: NOT CONFIGURED` and makes that one item refuse
itself; it does not stop the rest of the suite.

The `llm.provider` key selects which server the framework talks to:
`ollama` uses the native Ollama API, `strata` uses a Strata
(llama.cpp-based) server over its OpenAI-compatible `/v1/chat/completions`
endpoint. Only the selected provider's section needs values; vision
requires a multimodal model on either side (for Strata, a GGUF with its
mmproj loaded server-side).

| Key | Description | Default |
|-----|-------------|---------|
| `llm.provider` | LLM backend: `ollama` or `strata` | `ollama` |
| `llm.timeout` | Reply budget for one LLM request (seconds) | `300` |
| `llm.ollama.REMOTE_OLLAMA_IP` | Ollama server IP | none — required for `ollama` |
| `llm.ollama.REMOTE_OLLAMA_PORT` | Ollama server port | none — required (convention `11434`) |
| `llm.ollama.model` | Ollama multimodal model | none — required for `ollama` |
| `llm.strata.host` | Strata server host | none — required for `strata` |
| `llm.strata.port` | Strata server port | none — required (llama.cpp convention `8080`) |
| `llm.strata.model` | Model name served by Strata | none — required for `strata` |
| `llm.strata.api_key` | Optional `Bearer` token | none |
| `screenshot_tool` | Screenshot backend | Auto-detected |
| `network.ssid` | the network the Network & wireless item may disconnect from and rejoin | none — that item refuses itself |
| `network.psk` | that network's WPA key (8-63 printable characters; never printed, never in a command line) | none |
| `network.interface` | which radio to act on, when a box has more than one | the device NetworkManager calls `wifi` |

`llm.timeout` sits outside the provider sections on purpose: one run has one
reply budget no matter which server answers. A `timeout` key inside the
selected provider's section is still read, for configs written before it was
hoisted, but it cannot give a provider its own default.

The budget is deliberately generous: requests are queued globally, so a
full-desktop screenshot can sit behind other machines' requests and still be
healthy. A too-small budget is not a harmless choice — a timed-out request
returns no answer, detection retries on it, and once the retries run out the
run records a *wrong* verdict instead of a skipped check. On a slower vision
server raise the key (e.g. `600`); each retry after the first already doubles
the budget, capped at 900 s.

### Loading

Configuration is loaded by `harness.config.config`. It looks for `config.json` in the repo root.

## Environment Variables

### Test Execution

| Variable | Description | Default |
|----------|-------------|---------|
| `RUN_DESTRUCTIVE_TESTS` | Run destructive/reboot tests | `1` |
| `GUI_TESTING_ARTIFACTS` | Override artifacts directory | `./artifacts` |
| `GUI_TESTING_RESUME_RUN` | Resume from specific run directory | - |
| `GUI_TESTING_RESUMED` | Indicates resumed run | - |
| `GUI_TESTING_SETUP_DONE` | Privileged setup completed | - |
| `GUI_TESTING_KEEP_REBOOT_SETUP` | Don't clean up reboot setup | - |

### Display/Desktop

| Variable | Description |
|----------|-------------|
| `XDG_SESSION_TYPE` | `wayland` or `x11` |
| `XDG_CURRENT_DESKTOP` | Desktop environment name |
| `WAYLAND_DISPLAY` | Wayland display |
| `DISPLAY` | X11 display |

### OS Detection

| Variable | Description |
|----------|-------------|
| `TEST_OS_ID` | Override OS ID for tests |
| `OS_ID` | OS ID used by workflows |

## Screenshot Backends

Auto-detected by `setup.sh` based on desktop environment:

| Desktop | Backend | Notes |
|---------|---------|-------|
| COSMIC | `cosmic-screenshot` | Native COSMIC screenshot tool |
| GNOME | `gnome-dotool` | Uses Shift+Print via dotool |
| Pop!_OS 22.04 (jammy) | `gnome-dotool` | Treated as GNOME |
| Default | `cosmic-screenshot` | Fallback |

## Dotool

`dotool` is built and installed by `setup.sh`. It requires:
- uinput kernel module
- Appropriate permissions (usually added to input/uinput groups)

## Artifacts

### Location

Default: `./artifacts/` or `$GUI_TESTING_ARTIFACTS`

Each run creates: `artifacts/<run-id>/`, where the run id is
`YYYYMMDDTHHMMSSZ-<6 hex>` - for example
`artifacts/20261211T174442Z-4e40e2/`.

### Retention

Configured in `conftest.py`:
```python
plan = RetentionPlan((KeepLast(10), KeepFailures()))
```

- Keep last 10 runs
- Always keep runs with failures

## Pytest Configuration

See `pytest.ini`:
```ini
[pytest]
pythonpath = .
testpaths = tests
markers =
    system76_power: tests for the system76-power program
    cli: CLI tests
    gui: GUI tests
    gnome: GNOME/Shell tests
    cosmic: COSMIC desktop tests
    destructive: Destructive tests
    reboot: Tests requiring reboot
```

## Virtual Environment

Created at `./.venv/` by `setup.sh`. Use `pytest.sh` to run tests with venv activated.

## Dependencies

### Runtime
- `ollama>=0.6` - Ollama Python client
- `pillow>=11` - Image processing

### Development
- `pytest>=8` - Testing framework
- `hypothesis>=6` - Property-based testing

### System
- `dotool` - Input injection (built from source)
- Various X11/Wayland tools
- `python3.11+` with venv support
