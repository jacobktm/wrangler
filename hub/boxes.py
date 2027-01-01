"""Adding a box: one form, a password used once, and a state a person can act on.

Section 5.1 of the redesign asked for this because the hub had no way in.  A box appeared on `/boxes` only after a
run had been collected from it, which meant the first contact with a machine had to happen somewhere else - by hand,
with no record - and a machine that could not be reached simply did not exist.  Now the form takes an address, a
username and a password, the hub dials the box, and whatever happened is on the box's row with a name.

The password's life is the reason this module exists separately.  It is read once, put in the environment of the ssh
process that needs it, and never written: not to the store, not to a log, not to a page, and not to ssh's command
line, where it would sit in the box's process list for the whole session.  `scripts/box_askpass.sh` is how it gets
to ssh without being stored on disk: OpenSSH asks that script for the passphrase, and the script prints what its own
environment was given.

Every ssh call goes through one injected callable, so the whole ladder can be run against a fake box in the pins.
The fake answers like ssh does - a return code and text - and the pins check what the hub *recorded*, which is the
same thing the box page reads.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Callable

from hub import vocabulary as words
from hub.store import MACHINE_FACTS_COMMAND, Store, parse_machine_facts

#: Where the one-time password lives while ssh needs it.  An environment variable of the child process, because a
#: command-line argument is world-readable in `ps` for the whole session and a file on disk outlives it.
PASSWORD_ENV = "GUI_TESTING_BOX_PASSWORD"

#: The helper OpenSSH calls to ask for a passphrase (section 5.1's "used once, then discarded").
ASKPASS = Path(__file__).resolve().parents[1] / "scripts" / "box_askpass.sh"

#: An address the hub will dial.  Deliberately not a DNS-name check: the lab dials addresses, and a name would be
#: rejected here only to be resolved by ssh anyway.  What this stops is a form value that is not an address at all -
#: a shell metacharacter, a URL, a whole sentence.
HOST_SHAPE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

#: A username on the box.  Not a policy about what a user may be called: a space or a leading `-` in this field
#: changes what the assembled ssh command means.
USER_SHAPE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")

#: Options for the one session that authenticates with the password.  `BatchMode` is absent on purpose - it is what
#: makes ssh refuse to ask - and the password prompt is forced to the askpass helper so nothing waits for a terminal
#: that will never come.
PASSWORD_OPTIONS = [
    "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new",
    "-o", "PreferredAuthentications=password", "-o", "PubkeyAuthentication=no",
    "-o", "KbdInteractiveAuthentication=no", "-o", "NumberOfPasswordPrompts=1",
]

#: Options for every session after that one: key only, and never a prompt.
KEY_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new"]

#: What the box is asked to do with the hub's public key.  The key itself arrives on stdin, never in this string: a
#: key in the command line is visible in the box's process list, and the whole point of the flow is that the hub's
#: credential does not leak.
INSTALL_KEY_COMMAND = """key=$(cat)
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
touch "$HOME/.ssh/authorized_keys" && chmod 600 "$HOME/.ssh/authorized_keys"
if grep -qxF -- "$key" "$HOME/.ssh/authorized_keys" 2>/dev/null; then
  echo "the hub key was already on this box"
else
  printf '%s\\n' "$key" >> "$HOME/.ssh/authorized_keys"
  echo "the hub key was added to this box"
fi"""

#: The steps, in the order they run, each with the sentence the box page owes when it stops there.  The order is a
#: claim: nothing after `key` can work without it, and `identity` runs before `framework` because reading what the
#: machine is costs one ssh round trip and a failed install should not hide the answer.
STEPS: tuple[tuple[str, str, str], ...] = (
    ("key", "the hub can open a session on its own key, without being asked anything",
     "the hub's public key is not trusted by this box"),
    ("identity", "the box said what machine it is",
     "the box opened a session but did not answer the machine question"),
    ("framework", "the test harness is on the box",
     "the harness could not be put on the box"),
)

#: The reason a step stopped, and what the person is asked to do about it.  These are the failure states section
#: 5.1.3 asked to be first-class: they are not new status words - the box's state stays in the glossary's five -
#: but each one names which action comes next.
NEXT_ACTION = {
    "unreachable": "Check the address and that the box is switched on and on the network.  The hub changed nothing "
                   "on it, so there is nothing to undo.",
    "auth failed": "Check the username, and that this box accepts ssh with a password at all.  A box that allows "
                   "only keys needs its hub key installed once, by whoever holds the box.",
    "host key changed": "This box's host key is not the one the hub recorded.  That happens when a machine is "
                        "reinstalled, and it happens when something is between the hub and the box; find out which "
                        "before dialling it again.",
    "key not accepted": "The password was accepted and the key was written, but the hub still cannot open a session "
                        "on the key alone.  The usual cause is permissions on the box's `~/.ssh` or home directory, "
                        "which make ssh refuse the file rather than say so.",
    "model unreadable": "The box answered the session but not `/sys/class/dmi/id/product_version`.  The hub lists "
                        "boxes by the model they report, so it will keep saying so on this row until it can.",
    "provisioning failed at step": "The log below is the setup output, kept as it came back.  Fix what it names and "
                                   "retry this box from its row.",
    "password missing": "This box has never had the hub's key installed, so it needs a password once.  Add it again "
                        "with the address, username and password.",
}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def redact(text: str, secret: str) -> str:
    """Any occurrence of the password in anything that is going to be kept.

    Nothing should echo it, and a box that did - through a misconfigured ssh, a verbose flag, a remote command that
    prints its own environment - must not turn the store into the place secrets live.  Replacing it, rather than
    dropping the whole output, keeps the log useful: what you lose is the secret, which was never evidence.
    """
    if not secret:
        return text
    return text.replace(secret, "[the password is not recorded here]")


def hub_pubkey(pubkey_file: str = "") -> tuple[str, str]:
    """The hub's own public key, and where it came from.

    Nothing here is a secret, so it is read from the hub's keyring rather than typed into a form or copied into the
    tree - a key that lives in two places is a key that gets stale in one of them.  `pubkey_file` names a particular
    key file, which is what a test or a hub with an unusual keyring needs.  Returns empty text when the hub has no
    key, which is a failure the person has to be told about in words.
    """
    candidates = [Path(pubkey_file)] if pubkey_file else [
        Path(os.environ.get("GUI_TESTING_HUB_PUBKEY", "")) if os.environ.get("GUI_TESTING_HUB_PUBKEY") else None,
        Path.home() / ".ssh" / "id_ed25519.pub",
        Path.home() / ".ssh" / "id_rsa.pub",
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            text = candidate.read_text(encoding="utf-8").strip()
            if text:
                return text, str(candidate)
    return "", ""


def _classify(rc: int, output: str) -> str:
    """What a failed ssh actually means, from the box's own answer.

    Guessing here would be worse than saying `error`: an unreachable box and a refused password need different
    next actions, and the hub is the only thing that has seen the answer.  The markers are ssh's own wording.
    """
    if rc == 0:
        return ""
    text = (output or "").lower()
    if "host key verification failed" in text:
        return "host key changed"
    if "permission denied" in text or "too many authentication failures" in text:
        return "auth failed"
    for mark in ("no route to host", "connection refused", "connection timed out", "timed out after",
                 "name or service not known", "network is unreachable", "connection closed by remote host"):
        if mark in text:
            return "unreachable"
    return ""


class BoxRefused(Exception):
    """The form was asked for something the hub will not dial."""


def refusal(host: str, user: str, password: str, *, retry: bool = False) -> str:
    """Why this form input will not be dialled, or "" when it will.

    Asked for separately from `add_box` because the real work happens in a thread: a hub that answers a bad address
    with a redirect and a state to go and find has moved the error somewhere the person is not standing.
    """
    host, user = str(host or "").strip(), str(user or "").strip()
    if not HOST_SHAPE.fullmatch(host):
        return ("an address is what the hub dials: letters, digits, dots and dashes. The hub will not put anything "
                "else into a command line.")
    if not USER_SHAPE.fullmatch(user):
        return ("a username on the box, lowercase, starting with a letter or underscore. The hub runs tests as this "
                "user and asks the box `whoami` later, so it has to be a real one.")
    if not retry and not password:
        return ("a box the hub has never reached needs a password once, to put the hub's key on it. After that the "
                "hub authenticates by key, and the password is discarded.")
    return ""


def _password_env(password: str) -> dict[str, str]:
    """The environment for the one ssh call that authenticates with a password."""
    return {**os.environ, PASSWORD_ENV: password, "SSH_ASKPASS": str(ASKPASS), "SSH_ASKPASS_REQUIRE": "force"}


def add_box(store: Store, *, host: str, user: str, password: str, repo: Path | None = None,
            run: Callable[..., dict[str, Any]] | None = None, pubkey_file: str = "",
            retry: bool = False) -> dict[str, Any]:
    """Dial a box, put the hub's key on it, read what it is, and record a state that means something.

    The state is written before the work starts and after each step, because this runs in a thread: a person who
    looks at the page while the hub is working has to be able to tell "still working" from "went quiet", and a row
    that only appears at the end cannot tell them.  Nothing here is undone when a step fails - the box keeps its row
    with the failed state and the log, since a box the hub could not set up is still a box the lab has.

    `run` is the callable that executes commands (`hub.worker.run_command`); `password` is the only credential this
    takes and it is not stored; `pubkey_file` names the hub's public key when the keyring default is not the one to
    use.
    """
    run = run or _default_run
    reason = refusal(host, user, password, retry=retry)
    if reason:
        raise BoxRefused(reason)
    host, user = str(host).strip(), str(user).strip()

    record = store.box(host) or {"host": host}
    record.update({"host": host, "user": user, "state": words.BOX_PROVISIONING,
                   "added": record.get("added") or _now(), "last_attempt": _now(),
                   "steps": [], "failure": None})
    if retry:
        record.setdefault("events", []).append({"at": _now(), "text": "setup was retried from the box page"})
    else:
        record["events"] = [{"at": _now(), "text": "a person added this box from the form"}]
    store.save_box(record)

    target = f"{user}@{host}"
    key_text, key_source = hub_pubkey(pubkey_file)
    outcome = _ladder(store, record, target=target, password=password, run=run,
                      repo=repo, key_text=key_text, key_source=key_source)
    record = outcome
    if record["state"] == words.BOX_READY:
        record["last_ready"] = _now()
    store.save_box(record)
    return record


def _default_run(argv: list[str], **kwargs: Any) -> dict[str, Any]:
    from hub import worker

    return worker.run_command(argv, **kwargs)


def _ladder(store: Store, record: dict[str, Any], *, target: str, password: str,
            run: Callable[..., dict[str, Any]], repo: Path | None, key_text: str, key_source: str) -> dict[str, Any]:
    """The three steps, each recorded, stopping at the first one that fails.

    Stopping early is not shyness about doing work: a box that will not take the hub's key cannot run the harness,
    and a box that did not answer the machine question cannot be named, so a later step's failure would bury the
    one that matters.  The step that failed is what the box page names.
    """
    host = record["host"]
    log: list[str] = []

    def note(step: str, done: dict[str, Any]) -> None:
        text = str(done.get("output") or "")
        log.append(f"[{step}] rc={done.get('rc')}\n{text.strip()}")
        record["steps"].append({"step": step, "rc": done.get("rc"), "argv": [
            # The command as it was assembled, with any credential in it replaced.  The injected run records its own
            # argv, and this is what the box page shows, so the hub's rule is that no part of a kept command line is
            # trusted to be free of a secret.
            redact(str(part), password) for part in (done.get("argv") or [])]})
        store.save_box(record)

    def fail(kind: str, state: str, *, step: str, detail: str = "") -> dict[str, Any]:
        record["state"] = state
        record["failure"] = {"step": step, "kind": kind, "detail": redact(detail, password),
                             "next": NEXT_ACTION.get(kind, NEXT_ACTION["provisioning failed at step"])}
        record["setup_log"] = redact("\n".join(log), password)[-4000:]
        record.setdefault("events", []).append({"at": _now(), "text": f"setup stopped at {step}: {kind}"})
        store.save_box(record)
        return record

    # --- step 1: the hub must be able to open a session without being asked anything -------------------------
    probe = run(["ssh", *KEY_OPTIONS, target, "true"], stdin="", timeout=40)
    note("key probe (key only)", probe)
    if probe["rc"] != 0:
        kind = _classify(int(probe["rc"] or 0), str(probe.get("output") or ""))
        if kind == "host key changed":
            return fail("host key changed", words.BOX_ERROR, step="key",
                        detail=str(probe.get("output") or "")[-400:])
        if kind == "unreachable":
            return fail("unreachable", words.BOX_UNREACHABLE, step="key",
                        detail=str(probe.get("output") or "")[-400:])
        if not password:
            return fail("password missing", words.BOX_ERROR, step="key")
        with_key = run(["ssh", *PASSWORD_OPTIONS, target, INSTALL_KEY_COMMAND],
                       env=_password_env(password), stdin=f"{key_text}\n" if key_text else "", timeout=60)
        note("install hub key", with_key)
        kind = _classify(int(with_key["rc"] or 0), str(with_key.get("output") or ""))
        if with_key["rc"] != 0:
            if kind == "auth failed":
                return fail("auth failed", words.BOX_ERROR, step="key",
                            detail=str(with_key.get("output") or "")[-400:])
            if kind == "unreachable":
                return fail("unreachable", words.BOX_UNREACHABLE, step="key",
                            detail=str(with_key.get("output") or "")[-400:])
            return fail("provisioning failed at step", words.BOX_ERROR, step="key",
                        detail=str(with_key.get("output") or "")[-400:])
        if not key_text:
            return fail("key not accepted", words.BOX_ERROR, step="key",
                        detail=f"the hub has no public key to install (looked in {key_source or 'the hub home'})")
        again = run(["ssh", *KEY_OPTIONS, target, "true"], stdin="", timeout=40)
        note("key probe (key only, again)", again)
        if again["rc"] != 0:
            return fail("key not accepted", words.BOX_ERROR, step="key",
                        detail=str(again.get("output") or "")[-400:])
        record["key"] = {"installed": _now(), "from": key_source}
    else:
        # The box already trusted the hub - it has run before, or somebody put the key there by hand.  Recorded as
        # its own fact rather than as an install, because the box page says how the hub gets in.
        record["key"] = {"already": _now()}

    # --- step 2: ask the box what machine it is, with the same call every other page uses --------------------
    facts = run(["ssh", *KEY_OPTIONS, target, MACHINE_FACTS_COMMAND], stdin="", timeout=60)
    note("identity", facts)
    parsed = parse_machine_facts(str(facts.get("output") or ""))
    if facts["rc"] != 0:
        kind = _classify(int(facts["rc"] or 0), str(facts.get("output") or "")) or "model unreadable"
        return fail(kind, words.BOX_UNREACHABLE if kind == "unreachable" else words.BOX_ERROR,
                    step="identity", detail=str(facts.get("output") or "")[-400:])
    if not parsed.get("model"):
        return fail("model unreadable", words.BOX_ERROR, step="identity",
                    detail=str(facts.get("output") or "")[-400:])
    store.save_machine(host, {"host": host, **parsed, "command": MACHINE_FACTS_COMMAND, "collected": _now()})
    record["identity_collected"] = _now()

    # --- step 3: put the harness on the box ----------------------------------------------------------------
    script = str((repo or Path.cwd()) / "scripts" / "deploy.sh")
    deployed = run(["bash", script, target], timeout=900)
    note("framework", deployed)
    if deployed["rc"] not in (0, 10):  # deploy.sh's busy refusal is rc 10: recorded, and the box is still ready
        return fail("provisioning failed at step", words.BOX_ERROR, step="framework",
                    detail=str(deployed.get("output") or "")[-400:])

    record["state"] = words.BOX_READY
    record["failure"] = None
    record["setup_log"] = redact("\n".join(log), password)[-4000:]
    record.setdefault("events", []).append({"at": _now(), "text": "the box is ready: key, model and harness confirmed"})
    return record


def retry_box(store: Store, host: str, *, password: str = "", repo: Path | None = None,
              run: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run the ladder again for a box the hub already knows about.

    A password is optional here, and that is the point of the key step: a box whose hub key is already trusted can be
    retried with nothing but the address, which is what a retry after a network outage should need.
    """
    record = store.box(host)
    if not record.get("host"):
        raise BoxRefused("this hub has no box by that address. Add it from the form on the Boxes page.")
    return add_box(store, host=str(record["host"]), user=str(record.get("user") or ""), password=password,
                   repo=repo, run=run, retry=True)


#: The user the hub dials when a store never recorded one.  It is the same default `hub.worker` uses for a job with
#: no user, and a migrated row says out loud that this value was **assumed**, not read from anywhere.
DEFAULT_USER = "system76"


def legacy_hosts(store: Store) -> dict[str, list[str]]:
    """Addresses this store knows about from before the registry existed, and where each one was seen.

    Measured on the live hub (issue #5): its box list is `config.json`'s `hosts` map - address to a settings blob, with
    no user and no state - and `provisioning/<address>.json` records a machine the hub put together.  Neither is read by
    anything in the redesign, so a store that had two boxes comes up with none, and the passwordless retry refuses both
    because it needs a registry row to exist.

    Addresses that have only ever *reported a run* are deliberately not here.  `Store.boxes()` already lists those, and
    turning a run into a box row would claim the hub configured a machine it may only ever have collected results from.
    """
    seen: dict[str, list[str]] = {}
    document = store.load_config()
    hosts = document.get("hosts") or {}
    if isinstance(hosts, dict):
        for host in hosts:
            seen.setdefault(str(host), []).append("the store's older box list in `config.json`")
    elif isinstance(hosts, list):  # an older shape some stores were written with
        for host in hosts:
            seen.setdefault(str(host), []).append("the store's older box list in `config.json`")
    for host in store.all_provisioning():
        seen.setdefault(str(host), []).append("a provisioning record for this address")
    return seen


def migrate_boxes(store: Store) -> dict[str, Any]:
    """Give every address this store already knew a registry row, without inventing a fact about it.

    This is the migration issue #5 asked for, and the rule that shapes it is that a box row is a claim about a machine:

    * **a row a person made is never touched.**  Migration writes where there is no row and reports what it kept; it
      does not merge, because "the hub last saw this box as unreachable" is somebody's answer to a question.
    * **the state is `not checked`, not `ready` and not `unreachable`.**  Nothing has been asked of this machine since
      the row existed, and the other two words would describe a contact this hub never made.
    * **the user is assumed, and says so.**  The old list recorded no user; `DEFAULT_USER` is what the worker would dial
      anyway, and the row carries a note that it was not read from anywhere.
    * **the provenance is in the record, not only in a commit message.**  `migrated` names which older records the
      address came from, and the box page prints it, so nobody has to guess who created a row.

    A hub whose registry is empty and whose store knows addresses needs this before it can do anything else: criterion
    11 reads a campaign's two versions from a box's recorded release, and a hub with no boxes has nobody to ask.
    """
    known = store.all_boxes()
    written: list[str] = []
    kept: list[str] = []
    for host, sources in sorted(legacy_hosts(store).items()):
        if host in known:
            kept.append(host)
            continue
        at = _now()
        store.save_box({"host": host, "user": DEFAULT_USER, "state": words.BOX_UNCHECKED, "added": at,
                        "steps": [], "failure": None,
                        "migrated": {"at": at, "from": sources,
                                     "user": "assumed: the older records for this address did not store a user"},
                        "events": [{"at": at,
                                    "text": "this row was migrated from " + " and ".join(sources)
                                            + "; the hub has asked this machine nothing since"}]})
        written.append(host)
    return {"written": written, "kept": kept,
            "reason": "" if written or kept
                      else "this store has no box list from before the registry, and nothing to keep"}
