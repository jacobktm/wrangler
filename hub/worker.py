"""The submit side: deploy, arm, launch, wait, collect.  The hub does not invent a second mechanism for
this - it drives the same scripts a person drives by hand, and records what they said.

`lab-run.sh` already solves the hard parts (deploy, offline self-tests, arm, detached launch, and reading
**that run's** bundle from the pointer it wrote rather than from `ls -1dt`).  The worker's job is to feed it a
submitted target, capture its output, and pull the bundle back into the store.  Where the scripts hardcode the
lab password, the hub supplies it through `GUI_TESTING_SSH_PASSWORD` so a submitted password is used for the
run it was submitted for, then dropped from the job record.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from hub.store import (MACHINE_FACTS_COMMAND, Store, parse_apt_policy, parse_branch_probe,
                       parse_machine_facts, version_evidence_text)

RUN_ID_RE = re.compile(r"artifacts/(\d{8}T\d{6}Z-[0-9a-f]{6,12})")


def new_run_id(driver_output: str, pointer_before: str | None) -> str | None:
    """The bundle THIS launch created - never the bundle the pointer already held.

    Measured 2026-12-29, job-20261229T072509Z: a bare `touchpad` selection reached pytest as a path, matched
    nothing, and lab-run said in words - `NO TESTS COLLECTED - the selection matched nothing` - but its own
    `pointer before this run: .../20261229T072116Z-1020c6` line carried a bundle id, and taking the LAST id in
    the output collected that old bundle as if it were the new run.  A pointer that did not move is not a run;
    "unknown" is the honest answer, and collecting yesterday's evidence under today's job is how a stale
    verdict starts wearing a fresh timestamp.
    """
    started = Path(pointer_before).name if pointer_before else ""
    for run_id in reversed(RUN_ID_RE.findall(driver_output)):
        if run_id != started:
            return run_id
    return None

#: A run id on its own: `<8 digits>T<6 digits>Z-<hex>`, which is what `harness/artifacts` names a bundle.
#: Used to check the box's pointer before its contents are allowed to name a directory in the store.
RUN_ID_SHAPE = re.compile(r"(\d{8}T\d{6}Z-[0-9a-f]{6,12})")

SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new"]


def ssh_options(*, bind: str | None = None) -> list[str]:
    """ssh arguments for one job's traffic, optionally pinned to a source address."""
    return [*SSH_OPTIONS, "-b", bind] if bind else list(SSH_OPTIONS)


def rsync_transport(options: list[str] | None) -> str:
    """rsync's `-e` value.  Safe to join because no option below contains a space.

    None means "the hub's own default options", not "no options": every rsync in a job should cross the same link
    as its ssh, and a caller that forgot to pass `options` would otherwise crash inside a lab job.
    """
    return "ssh " + " ".join(options if options is not None else ssh_options())


def pull_bundle(run_command, *, source: str, dest: str, options: list[str] | None, env: dict,
                attempts: int = 3, timeout: int = 1800, sleep=time.sleep) -> "tuple[list[dict], int]":
    """Pull a run's bundle off the box, retrying a transfer the box's own teardown cuts short.

    Measured 2026-12-29, run `20261229T102735Z-95c21f`: the box rebooted as its teardown, the driver's tail
    ended with `Connection to 10.17.90.120 closed by remote host.`, and the one-shot collect exited 255 with
    `rsync: connection unexpectedly closed (24417 bytes received so far)`.  The hub stored a bundle of **empty
    directories** and the run page went on quoting the box's own list of nine artifacts - a page reading better
    than the data behind it, which is the failure mode this hub exists to avoid.

    Returns `(steps, last_rc)`: one recorded step per attempt, because a retry nobody recorded is a hub action
    that cannot be audited.  The caller marks the run's bundle partial when the last rc is not 0, so the gap is
    in the record rather than in someone's memory.
    """
    steps: list[dict] = []
    rc, last = 1, {"output": "not attempted"}
    for attempt in range(1, attempts + 1):
        last = run_command(["rsync", "-a", "-c", "--info=stats1", "-e", rsync_transport(options),
                            source, dest], env=env, timeout=timeout)
        rc = int(last.get("rc", 1))
        steps.append({"step": f"collect {attempt}", "rc": rc, "tail": str(last.get("output") or "")[-500:]})
        if rc == 0:
            return steps, rc
        if attempt < attempts:
            sleep(20 * attempt)
    return steps, rc


def route_device(target: str, *, bind: str | None = None) -> str:
    """Which of this machine's own interfaces the kernel would use, and what it says the source will be.

    Asked of the kernel rather than assumed, for a reason measured on 2026-12-28: binding a socket to the copper
    address did **not** keep the traffic on the copper wire.  With two interfaces holding an address in
    10.17.88.0/22 and both on-link prefix routes at metric 0, `ip route get <box> from 10.17.90.225` answered
    `dev wlp129s0` after the copper interface had been bounced, and 60 MB collections ran at the wireless rate
    whichever source was bound.  So a source address is a statement about the address, and the device is a
    separate fact that has to be recorded next to it.
    """
    host = target.split("@")[-1]
    argv = ["ip", "route", "get", host] + ([str(bind)] if bind else [])
    if bind:
        argv = ["ip", "route", "get", host, "from", bind]
    done = run_command(argv, timeout=20)
    match = re.search(r"\bdev\s+(\S+)", done["output"] or "")
    return match.group(1) if match else ""


def tcp_reachable(target: str, *, bind: str | None = None, port: int = 22,
                  timeout: float = 5.0) -> tuple[bool, str]:
    """Can this machine open a socket to that box's ssh port - from that source address, if one is given?

    A socket rather than an ssh command: ssh fails for reasons that have nothing to do with the wire (a key the
    hub has not been given, a host key that changed), and a decision about **which of the hub's own addresses is
    usable** must not be made on an authentication answer.  This answers the one question the fallback exists
    for: is this address still a source this machine can use, and is the box reachable through it.
    """
    host = target.split("@")[-1]
    last = ""
    try:
        candidates = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as error:
        return False, f"{host} does not resolve: {error}"
    for family, kind, protocol, _, address in candidates:
        probe = socket.socket(family, kind, protocol)
        try:
            probe.settimeout(timeout)
            if bind:
                probe.bind((bind, 0))
            probe.connect(address)
            return True, ""
        except OSError as error:
            last = str(error)
        finally:
            probe.close()
    return False, last or f"no route to {host}"


def choose_link(document: dict[str, Any] | None, target: str) -> dict[str, Any]:
    """Decide, once per job, which of the hub's addresses and interfaces its traffic to this box uses.

    Why this is measured rather than assumed.  The hub has a lab wire, a QA wire and Wi-Fi, and the lab wire and
    the Wi-Fi both hold an address in 10.17.88.0/22.  Measured on 2026-12-28, `ip route get <lab box>` chose the
    copper and then the Wi-Fi after the copper was bounced - a tie-break, not a decision - and a bound source
    address did not change the interface that was used.  "Which wire carried this evidence, and how long was it
    allowed to take" therefore cannot live in a route table: the hub states an address, asks the kernel which
    device a socket from that address would use for this box, proves a socket really opens, and puts all three in
    the run record.  A fallback to the kernel's own choice is recorded too, because a silent one would make a hub
    fault look like a slow product.
    """
    from hub import config as hubconfig

    wanted = str(hubconfig.dig(document or {}, "hub.bind_address") or "").strip()
    if not wanted:
        return {"wanted": None, "used": "kernel route", "device": route_device(target), "options": ssh_options(),
                "note": "no bind address is set on the hub: the kernel's route decided this job's path, as it "
                        "always can"}
    device = route_device(target, bind=wanted)
    reachable, why = tcp_reachable(target, bind=wanted)
    if reachable:
        return {"wanted": wanted, "used": wanted, "device": device, "options": ssh_options(bind=wanted),
                "note": f"every ssh and rsync in this job is bound to source {wanted}; the kernel's route from "
                        f"that address to this box uses {device or 'an interface the kernel did not name'}"}
    unbound, unbound_why = tcp_reachable(target)
    if unbound:
        return {"wanted": wanted, "used": "kernel route", "device": route_device(target), "options": ssh_options(),
                "note": f"source {wanted} is not usable right now ({why}); this job fell back to the kernel's "
                        "route, so its timings are not the wired ones"}
    return {"wanted": wanted, "used": "none", "device": device, "options": ssh_options(),
            "note": f"neither source {wanted} ({why}) nor the default route ({unbound_why}) reached {target}"}


def run_command(argv: list[str], *, env: dict[str, str] | None = None, timeout: int = 3600,
                stdin: str | None = None, on_line: Any = None) -> dict[str, Any]:
    """Run a local command and keep its output as evidence.

    `stdin` exists for one thing: a sudo password going to the box's stdin, the way `scripts/lab-run.sh` does it.
    A password in the command line would sit in the box's process list for the whole install, and a password in an
    environment variable of an ssh command reaches nowhere at all unless the server accepts it.

    `on_line` (a callable taking one line of text) switches the call to streaming, and it exists because of what
    `lab-run.sh` becomes: it ends in `watch_run.sh`, which polls the box every ~30 s and prints what each poll
    found.  With `capture_output=True` every one of those lines sat in a pipe until the suite finished, so while a
    run was in flight the hub had nothing to show - a suite still working and a suite that had died an hour ago
    looked the same.  Passing `on_line` costs no extra traffic to the box; the lines already existed, they were
    just being withheld.  Note the one difference from the buffered path: stderr is merged into stdout, so the
    lines arrive in the order the command wrote them, which is what "what is it doing right now" needs.
    """
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if on_line is not None:
        return _run_streaming(argv, env=env, timeout=timeout, stdin=stdin, on_line=on_line, started=started)
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, input=stdin)
        output = (done.stdout or "") + (("\n" + done.stderr) if done.stderr else "")
        return {"argv": argv, "rc": done.returncode, "output": output, "started": started,
                "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    except subprocess.TimeoutExpired:
        return {"argv": argv, "rc": 124, "output": f"timed out after {timeout}s",
                "started": started, "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def _run_streaming(argv: list[str], *, env: dict[str, str] | None, timeout: int, stdin: str | None,
                   on_line: Any, started: str) -> dict[str, Any]:
    """The streaming form of :func:`run_command`, returning the same dict shape.

    The reading loop is the wait: this call blocks until the command closes its output, exactly as
    `subprocess.run` did, so the worker's "one job at a time" rule is unchanged.  The timeout becomes a watchdog
    thread, because `Popen.wait(timeout=)` cannot be used while a reader holds the pipe; if it fires, the rc is
    124 like `subprocess.run`'s, so a caller cannot tell the two paths apart by exit code.
    """
    import threading

    chunks: list[str] = []
    expired = threading.Event()

    def _kill() -> None:
        expired.set()
        try:
            process.kill()
        except OSError:
            pass  # already gone: the watcher raced the watchdog, and the rc below says what happened

    try:
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   bufsize=1, env=env,
                                   stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL)
    except OSError as error:
        return {"argv": argv, "rc": 127, "output": f"could not start: {error}", "started": started,
                "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if stdin is not None and process.stdin:
        try:
            process.stdin.write(stdin)
            process.stdin.close()
        except OSError:
            pass  # the command closed its stdin before taking the password; its own rc will say what happened
    watchdog = threading.Timer(timeout, _kill)
    watchdog.daemon = True
    watchdog.start()
    try:
        for line in process.stdout or []:
            chunks.append(line)
            try:
                on_line(line.rstrip("\n"))
            except Exception as error:  # a sink that cannot write must not lose the output or the run
                chunks.append(f"[live sink failed: {type(error).__name__}: {error}]\n")
        rc = process.wait()
    finally:
        watchdog.cancel()
    output = "".join(chunks)
    if expired.is_set():
        rc = 124
        output += f"\ntimed out after {timeout}s"
    return {"argv": argv, "rc": rc, "output": output, "started": started,
            "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def version_evidence(host: str, user: str, *, packages: tuple[str, ...] | None = None,
                     options: list[str] | None = None) -> tuple[str, dict[str, Any]]:
    """The version block, from the box, verbatim plus parsed.

    `apt-cache policy` is what the owner asked for as the model, and on this OS its `Installed:` line embeds
    the source commit (`1.12.0~1795559883~24.04~33991c1`), so this single command answers "which build produced
    these verdicts" without a second system.  `packages` lets a caller ask about the packages a suite is actually
    a claim about; asking the default set and then reporting "the box said nothing about system76-power" would be
    a collection gap of our own making, not a fact about the box.
    """
    command = version_evidence_text(packages) if packages else version_evidence_text()
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command], timeout=120)
    return done["output"], parse_apt_policy(done["output"])


def machine_facts(host: str, user: str, *, options: list[str] | None = None) -> tuple[str, dict[str, Any]]:
    """What the box says the machine is - model code, product, vendor, OS - verbatim plus parsed.

    Asked with no sudo, because that is the only way this stays true during a run: these paths are world-readable
    on this lab's firmware (measured 2026-12-30) and a password prompt in the middle of a job is a job that fails.
    A box that answers nothing comes back as an empty dict, which the pages render as "the box did not say".
    """
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", MACHINE_FACTS_COMMAND], timeout=60)
    return done["output"], parse_machine_facts(done["output"])


#: the witness questions, one line each.  Module-level so the pin can run the SAME assembled script the
#: snapshot uses and demand that every marker starts a line - the corruption measured on 2026-12-29 on
#: 10.17.91.235 was one query (`tr '\n' ' '` with no closing newline) welding the next marker into its own
#: answer.
WITNESS_QUERIES = {
    "kernel": "uname -r",
    "desktop": "echo $XDG_CURRENT_DESKTOP",
    "compositor_running": "pgrep -c cosmic-comp || echo 0",
    # The `; echo` is load-bearing: `tr '\n' ' '` strips the newline, and the NEXT marker (`## outputs`)
    # then arrives mid-line - measured 2026-12-29 on 10.17.91.235, where session_type came back as
    # `"64 ## outputs 0 0"` and the outputs answer was consumed into it.  A joiner that eats the
    # delimiter between its own value and the next key corrupts two answers with one command.
    "session_type": "loginctl show-user $(whoami) -p Display -p Type --value 2>/dev/null | tr '\\n' ' '; echo",
    # Every command that talks to a daemon is wrapped in `timeout`: the whole snapshot runs as ONE ssh script
    # with one outer budget, so a single client hanging on a bus would take the other seven answers with it.
    "outputs": "timeout 10 wlr-randr 2>/dev/null | grep -c -- '--pos' || echo 0",
    "audio_sinks": "timeout 10 pactl list short sinks 2>/dev/null | wc -l",
    "bluetooth_devices": "timeout 10 bluetoothctl devices 2>/dev/null | wc -l",
    "date": "date -Is",
}


def witness_script() -> str:
    """The exact shell script `witness_snapshot` runs on the box."""
    return "; ".join(f"echo '## {name}'; {command}" for name, command in WITNESS_QUERIES.items())


def parse_witness_answers(output: str) -> dict[str, str]:
    """Split the witness script's output by its own `## name` markers.

    The marker test reads the STRIPPED line.  Measured 2026-12-29 on 10.17.91.235: `session_type` ends in
    `tr '\\n' ' '` with no newline of its own, so the next marker arrived mid-line and the answer came back
    as `"64 ## outputs 0 0"` - one command corrupted two answers, and the page displayed the muddle with
    full confidence.  The query got its `; echo` back, and the parser got this function plus pins, because
    an evidence field nobody parses is an evidence field nobody can trust.
    """
    answers: dict[str, str] = {}
    current = None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            current = stripped[3:].strip()
            answers[current] = ""
        elif current:
            answers[current] = (answers[current] + " " + stripped).strip()
    return answers


def witness_snapshot(host: str, user: str, *, options: list[str] | None = None) -> dict[str, str]:
    """A handful of system answers for a manual session: cheap, read-only, and the same kind of witness the
    automated items use.  A manual finding recorded against these is a finding against a described machine."""
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", witness_script()], timeout=120)
    answers = parse_witness_answers(done["output"])
    return answers


def ssh_push(target: str, remote_path: str, payload: str, *, env: dict[str, str] | None = None,
             attempts: int = 3, read_only: bool = False,
             options: list[str] | None = None) -> dict[str, Any]:
    """One ssh transfer of a document, with bounded retries, because the failure mode here is transient.

    Measured 2026-12-28: `kex_exchange_identification: read: Connection reset by peer` from the hub to a lab box
    that every other command was reaching happily a second later - sshd shedding a new connection under load.
    One such hiccup should not decide that a suite ran under settings the hub did not deliver, so the attempt is
    retried with a wait, and the number of attempts is part of the record either way: the retry is not allowed to
    turn a real, persistent failure into a success-shaped one.
    """
    from hub import config as hubconfig

    last: dict[str, Any] = {"rc": 255, "stdout": "", "error": "no attempt made"}
    opts = options or ssh_options()
    for attempt in range(1, attempts + 1):
        if read_only:
            argv = ["ssh", *opts, target, f"cat {remote_path} 2>/dev/null || true"]
            done = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)
        else:
            argv = hubconfig.push_argv(target, remote_path, options=opts)
            done = subprocess.run(argv, input=payload, capture_output=True, text=True, timeout=120, env=env)
        error = ((done.stderr or "") + (done.stdout or "")).strip()
        last = {"rc": done.returncode, "stdout": done.stdout or "", "error": error, "attempt": attempt,
                "argv": argv}
        if done.returncode == 0:
            return last
        if attempt < attempts:
            time.sleep(3 * attempt)     # sshd shedding connections under load clears in seconds
    return last


def remote_value(command: str, target: str, *, timeout: int = 60,
                 env: dict[str, str] | None = None,
                 options: list[str] | None = None) -> dict[str, Any]:
    """Read **one value** from a box, keeping stdout and stderr apart.

    `run_command` deliberately merges the two, because there its output is evidence to be kept verbatim.  For a
    value that is going to be *parsed*, merging is wrong: measured 2026-12-28, a failed ssh printed
    `Permission denied (publickey,password).` and that string was taken for the pointer's contents - a recovery
    that then "collected" a bundle named `Permission denied (publickey,password).` and called the job recovered.
    A value read must fail on a failed read, which needs the two streams separated.
    """
    argv = ["ssh", *(options or ssh_options()), target, command]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"value": "", "rc": 124, "error": f"timed out after {timeout}s"}
    return {"value": (done.stdout or "").strip(), "rc": done.returncode,
            "error": ((done.stderr or "").strip() or (done.stdout or "").strip())}


def ssh_stat_mode(target: str, remote_path: str, *, env: dict[str, str] | None = None,
                  options: list[str] | None = None) -> str:
    """The mode the pushed file really has on the box, as three digits, or `""` when the box would not say.

    A record that says `0600` because that is what `umask` was asked for is a claim about an intention.  Measured on
    2026-12-30: 10.17.90.120's `gui-testing/config.json` was **0664** after a push the hub recorded as "0600 on the
    box", because `cat >` leaves an existing file's mode alone and that file had been created by `setup.sh` first.  It
    carries the lab's Wi-Fi passphrase and the login password, so the mode is a fact worth measuring rather than
    restating.
    """
    argv = ["ssh", *(options or ssh_options()), target, f"stat -c %a {remote_path} 2>/dev/null || echo unreadable"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]
    return lines[0] if lines and lines[0] != "unreadable" else ""


def push_dut_config(target: str, document: dict[str, Any], *, host: str = "",
                    remote_path: str = "gui-testing/config.json",
                    env: dict[str, str] | None = None, options: list[str] | None = None,
                    link: dict[str, Any] | None = None) -> dict[str, Any]:
    """Deliver the hub's settings document to a box, over the same ssh channel the run uses.

    The values here are the ones no box can answer about itself - where the vision model is, which provider,
    the reply budget, where to fetch probe audio.  They go over **ssh with the JSON on stdin**, not through the
    HTTP endpoint and not in the command line: one field may be an API key, and a value on a remote command line
    is visible in the box's own process list.

    Three outcomes, all recorded, none of them silent:

    * pushed - the run used the hub's settings, and `sha256` names which document that was;
    * not configured - the hub has no settings saved, so the box's existing `config.json` is **left alone**.
      Writing `{}` there would turn "nobody set this up" into "this box has no vision endpoint", and the next
      run's locator failures would look like product faults;
    * failed - the push errored; the run proceeds on the box's own file, and the run page says the settings are
      the box's, not the hub's, so nobody reads the verdict as one made under these settings.

    `host` is the box being pushed to, and it is not decoration: the document is resolved for that box (universal
    defaults plus its own differences) before it is delivered and before it is summarised.  Resolving for neither
    would send a box a flat file plus an inert `hosts` blob, so a difference somebody set for that machine on the
    Settings page would not apply there while the page showed it as applied - and `summary()` of the unresolved
    document would report the wrong provider in the run record, which is a claim about the rig that produced every
    verdict on the page.
    """
    from hub import config as hubconfig

    document = {key: value for key, value in document.items() if key != "_unreadable"}
    resolved = hubconfig.effective(document, host) if host else document
    summary = hubconfig.summary(resolved) if document else {}
    if not document:
        return {"pushed": False, "ok": False, "sha256": None, "settings": summary,
                "note": "no settings saved on the hub: the box's own config.json was left as it was"}
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    read = ssh_push(target, "gui-testing/config.json", "", read_only=True, options=options)
    try:
        box_document = json.loads(read["stdout"]) if read["stdout"].strip() else {}
    except ValueError:
        # A box whose config.json will not parse is a box whose next run will fail in the vision client with a
        # message about JSON.  Replacing it is the fix, and the run record says that is what happened.
        box_document = {}
    if not isinstance(box_document, dict):
        box_document = {}
    merged = hubconfig.merge_config(document, box_document, host=host or None)
    kept = hubconfig.box_only_sections(document, box_document, host=host or None)
    done = ssh_push(target, remote_path, json.dumps(merged, indent=2, sort_keys=True), options=options)
    #: The mode, measured on the box, not the mode the push meant to create: this file carries the lab's Wi-Fi
    #: passphrase and the login password, and `umask` has no effect on a file that already existed.
    mode = ssh_stat_mode(target, remote_path, env=env, options=options) if done["rc"] == 0 else ""
    record = {"pushed": done["rc"] == 0, "ok": done["rc"] == 0,
              "sha256": hubconfig.document_sha256(merged), "hub_sha256": hubconfig.document_sha256(document),
              "settings": summary, "rc": done["rc"], "attempts": done.get("attempt"),
              "box_mode": mode or "unknown",
              "read_rc": read["rc"], "box_sections_kept": kept, "started": started,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if done["rc"] == 0:
        record["note"] = (f"pushed to {target}:{remote_path} (mode {mode or 'unknown'} on the box, read back"
                          + (f", after {done['attempt']} attempt(s)" if done.get("attempt", 1) > 1 else "") + ")"
                          + ("" if mode == "600" else
                             f"; NOT private (want 600): this file holds the network passphrase and the login "
                             f"password, and mode {mode or 'unknown'} means other accounts on that box can read them")
                          + (f"; kept the box's own sections: {kept}" if kept else ""))
    else:
        record["note"] = (f"push failed rc={done['rc']} after {done.get('attempt')} attempt(s): this run ran "
                          f"under the BOX's own config.json, not the hub's; {done['error'][:300]}"
                          + (f"; the hub was reaching this box from source {link['used']}" if link else ""))
    return record


def resolve_profile(store: Store, host: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The settings document this host should receive, and a record of where each part came from.

    Universal defaults plus that box's overrides - and the record names the overrides, so a run page can say
    "this box ran with `llm.strata.model` of its own" instead of reprinting settings that came from the defaults.
    A run whose box had undocumented exceptions is a run whose results cannot be compared with another box's.
    """
    from hub import config as hubconfig

    document = store.load_config()
    overrides = hubconfig.overrides_for(document, host)
    return hubconfig.effective(document, host), {
        "profile": host if overrides else "defaults",
        "host_overrides": hubconfig.flatten_paths(overrides),
        "hosts_with_settings": hubconfig.host_names(document),
    }


def _checklist_record(repo: Path) -> dict[str, Any]:
    """Which checklist revision this run is a claim against, as far as this tree can say.

    The upstream files change - checkboxes are added, wording changes, an item stops applying - so "the Sound
    items passed" is a claim against a particular checklist.  A run records the digest of the manifests the hub
    had, and how many items each suite listed at the time.  A missing directory is recorded as missing rather than
    as zero items: "0 of 0 covered" would read like a perfect score.
    """
    from hub import checklist

    directory = Path(repo) / "checklists"
    if not directory.is_dir():
        return {"digest": "", "suites": {}, "note": "no checklists directory in the hub's tree"}
    suites: dict[str, Any] = {}
    for path in sorted(directory.glob("*.json")):
        if path.stem.startswith("_") or path.stem == "decisions":
            continue
        manifest = checklist.load_manifest(directory, path.stem)
        if manifest.get("_unreadable"):
            suites[path.stem] = {"unreadable": manifest["_unreadable"]}
            continue
        items = manifest.get("items") or []
        entry: dict[str, Any] = {"items": len(items)}
        # Counted apart because they are claimed apart: the upstream digest names the vendor's contract, and our
        # added lines - same join rules, different author - are named by the additions digest.
        ours = sum(1 for item in items if not item.get("upstream", True))
        if ours:
            entry["added"] = ours
        suites[path.stem] = entry
    return {"digest": checklist.digest(directory), "suites": suites}


def build_check(store: Store, host: str, suite: str, side: str, *, user: str = "system76",
                 env: dict[str, str] | None = None, options: list[str] | None = None,
                 expected: dict[str, Any] | None = None,
                 expected_from: str = "",
                 evidence: tuple[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """What this box says it is running, against what this side was supposed to be.

    Asked before the box is armed, because a suite that ran on the wrong build is worse than a suite that did
    not run: its verdicts get filed under a checklist and read as claims about a build that was never touched.
    A box that will not answer is `unverifiable`, which is recorded and does not stop the job - refusing to run
    because ssh was moody would turn a hub problem into a missing result.

    `expected` is what the **job** was told to run - a campaign's resolved version when it has one - and it wins over
    the Settings declaration, because the campaign's answer is the one shown to a person before the run was started,
    and it is the version the job's own id names.  `expected_from` records which of the two was used and travels into
    the run's build block, so the page can say where the promise came from.  Left empty, this reads the declaration,
    which is how every run before criterion 11 was judged - and still is for a campaign that named no box.

    `evidence` is the box's answer, pre-supplied: the sibling of `Hub.run_command`.  This project does not run product
    tests against a lab box from the hub's own workstation, and "the job's version is the one that was compared" is a
    rule worth holding offline, so a pin can hand this function the answer a box would have given.
    """
    from hub import builds, config as hubconfig

    if expected and (expected.get("version") or expected.get("commit")):
        expected = {key: str(value) for key, value in expected.items()
                    if key in ("version", "commit", "branch", "deb") and value not in (None, "")}
    else:
        expected = builds.declared(hubconfig.effective(store.load_config(), host), suite, side)
        expected_from = "settings"
    subject, context = builds.subject_for(suite), builds.context_for(suite)
    packages = builds.packages_for(suite)
    command = version_evidence_text(packages)
    if evidence is None:
        raw, parsed = version_evidence(host, user, packages=packages, options=options)
    else:
        raw, parsed = evidence
    if not parsed:
        return {"side": side, "verdict": "unverifiable", "expected": expected, "found": {},
                "expected_from": expected_from, "subject": subject, "command": command,
                "detail": ["the box gave no apt-cache policy answer: the run records the build it was believed "
                           "to be on, and nothing verified it"]}
    result = builds.compare(expected, parsed, subject=subject, context=context)
    result.update({"side": side, "command": command, "expected_from": expected_from, "raw": raw[:4000],
                   "labels": {name: parsed[name].get("installed") for name in parsed}})
    return result


def session_build(store: Store, host: str, suite: str, *, user: str = "system76",
                  options: list[str] | None = None,
                  evidence: tuple[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """What this box says it is running **now**, for the moment a hand verdict is about to be filed.

    A run's build answer is established by the job: read before the suite is armed, so its verdicts are known to belong
    to that build.  A manual session has no such step - it is a person at a keyboard, and the box may be on any build
    by the time the session opens, including one the campaign never asked for.  Section 5.4.3 asks hand verdicts to
    carry "package-version attribution identical to automated verdicts", and identical means the build is read from
    the box, not copied from the campaign's note about a run that finished days ago.

    This asks `apt-cache policy` for the packages this suite is a claim about and returns the subject package's own
    answer.  Nothing here decides whether that answer is acceptable: the comparison needs the side the session is
    being opened on, which is a campaign fact (`hub.manual` holds it), and keeping this function free of that decision
    is what lets a route, a pin or a repair run ask it the same way.

    `evidence` is the sibling of `Hub.run_command`, same as `build_check`: a pin hands this function the answer a box
    would have given rather than dialling a lab machine from the workstation.
    """
    from hub import builds

    packages = builds.packages_for(suite)
    subject = builds.subject_for(suite)
    command = version_evidence_text(packages)
    if evidence is None:
        raw, parsed = version_evidence(host, user, packages=packages, options=options)
    else:
        # A caller may hand us the box's answer as text alone - the hub's route does exactly that, because it dials
        # through `Hub.run_command` so a pin can answer without a box - and we parse it here rather than asking the
        # caller to know this parser.
        raw, parsed = evidence[0], (evidence[1] if evidence[1] is not None else parse_apt_policy(evidence[0]))
    block = parsed.get(subject) if isinstance(parsed.get(subject), dict) else {}
    installed = str(block.get("installed") or "")
    answer = {"command": command, "subject": subject, "installed": installed,
              "offered": sorted({str(row.get("version")) for row in block.get("versions") or []
                                 if row.get("version")}),
              "raw": raw[:2000]}
    if not parsed:
        answer["unreadable"] = ("the box gave no apt-cache policy answer, so this hub cannot say what build it is "
                                "running")
    elif not installed or installed == "none":
        answer["unreadable"] = (f"the box reports `{subject}` is not installed, so this hub cannot say what build "
                                "it is running")
    return answer


def reboot_box(host: str, user: str, *, env: dict[str, str] | None = None,
               options: list[str] | None = None) -> dict[str, Any]:
    """Reboot through the box's own ladder, and expect the connection to die.

    `scripts/reboot_box.sh` walks the order this project measured (privileged helper, `sudo -n`, password on
    stdin, and never the raw `reboot -f` without an explicit flag).  An ssh that exits 255 here usually means the
    box went down, which was the point, so the answer to "did it work" is whether the box comes back - which
    `wait_for_ssh` decides - and not this exit code.
    """
    command = "bash ~/gui-testing/scripts/reboot_box.sh --pass-stdin"
    password = str((env or {}).get("GUI_TESTING_SSH_PASSWORD") or "")
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command],
                       env=env, timeout=300, stdin=(password + "\n") if password else "")
    return {"rc": done["rc"], "tail": done["output"][-600:],
            "note": "ssh ended as a reboot ends - by the connection dying" if done["rc"] == 255 else ""}


def wait_for_ssh(host: str, user: str, *, env: dict[str, str] | None = None, options: list[str] | None = None,
                 budget: int = 600) -> dict[str, Any]:
    """Poll until the box answers ssh again, or the budget runs out.

    A socket first and an `ssh true` second: a port can accept while sshd is still coming up, and a box that
    accepts connections but will not run a command is not back.  No reboot is treated as finished until this
    returns, because every later step - install, launch, collect - otherwise fails for a reason that has nothing
    to do with the software under test.
    """
    target = f"{user}@{host}"
    deadline = time.time() + budget
    tries, answer = 0, ""
    bind = options[options.index("-b") + 1] if options and "-b" in options else None
    while time.time() < deadline:
        tries += 1
        reachable, why = tcp_reachable(target, bind=bind)
        if not reachable:
            answer = why
            time.sleep(10)
            continue
        probe = run_command(["ssh", *(options or ssh_options()), target, "true"], env=env, timeout=45)
        if probe["rc"] == 0:
            return {"ok": True, "tries": tries, "note": f"ssh answered after {tries} probe(s)"}
        answer = probe["output"][-300:]
        time.sleep(10)
    return {"ok": False, "tries": tries, "note": f"ssh did not come back within {budget}s: {answer[-300:]}"}


def wait_for_session(host: str, user: str, *, env: dict[str, str] | None = None,
                     options: list[str] | None = None, budget: int = 300) -> dict[str, Any]:
    """Wait for the box's graphical session, with the box's own script.

    This is the measured lesson from 2026-12-23: a suite launched right after a reboot skips everything at the
    capability gate ("no Wayland compositor reachable"), and the only clue was a socket timestamp.  A pair job
    reboots between its two sides, so it has to pay this toll or its second run proves nothing.
    """
    env = dict(env or os.environ)
    env["WAIT_SESSION_TIMEOUT"] = str(budget)
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}",
                        "bash ~/gui-testing/scripts/wait_for_session.sh"], env=env, timeout=budget + 120)
    return {"ok": done["rc"] == 0, "rc": done["rc"], "tail": done["output"][-800:]}


def install_build(store: Store, job: dict[str, Any], *, host: str, user: str, suite: str, to_side: str,
                  env: dict[str, str] | None = None, options: list[str] | None = None,
                  expected: dict[str, Any] | None = None, expected_from: str = "") -> dict[str, Any]:
    """Put the box on the build this run is a claim about, and prove that it landed.

    Reached only for a job whose submitter ticked the box-switch, and the hub never invents a build to install: the
    version is the same answer the run is **judged against** - a campaign's, read from the archives when the campaign
    resolved one, otherwise the declaration on the Settings page.  Measured on the live hub, 2027-01-01, this function
    used the Settings declaration unconditionally while its caller judged the run against the campaign's archive
    answer, so a campaign job asked the box to install `1.12.0~1798041764~24.04~93fdf5e` and then reported the box -
    correctly - as not running the candidate build `1.12.0~1798480931~24.04~1a796a7` it had been asked to compare.  An
    archives-resolved campaign could therefore never satisfy its own box-switch.  One resolution, in `builds`
    .expected_for, is what keeps the install and the judgment talking about the same build.

    Every rung is recorded: the command, its exit code, the box's version answer before and after, the reboot and the
    session wait.  A version the archive no longer carries is rc 12 and stops the job with that reason: an A side
    nobody can install is a fact about the lab, and it is neither a product failure nor a reason to run on the wrong
    build.
    """
    from hub import builds

    if expected is None:
        # Called without the caller's answer (a repair run, a pin): resolve it the same way, preferring whatever the
        # job itself carries over the Settings page, so a second caller cannot quietly introduce a second rule.
        carried = job.get("expected") or {}
        if carried.get("version") or carried.get("commit"):
            expected, expected_from = builds.expected_for(store.load_config(), job)
        else:
            expected, expected_from = builds.declared(store.load_config(), suite, to_side, host=host), "settings"
    expected_from = expected_from or "archives"
    subject = builds.subject_for(suite)
    packages = builds.packages_for(suite)

    # A side declared by **branch** is a different piece of surgery from a side declared by version: the branch has
    # to be registered with apt-manage, its lists read, and its version read from the box before anything can be
    # installed.  Dispatched here so the caller's rules stay in one place - the box-switch tick is what authorises
    # either, and the record of every step lands in the job either way.
    if not expected.get("version") and expected.get("branch"):
        branch_run = enable_branch(store, job, host=host, user=user, suite=suite, side=to_side, env=env,
                                   options=options)
        record = {"ok": branch_run["ok"], "rc": branch_run.get("rc", 0), "subject": subject, "to_side": to_side,
                  "branch": str(expected["branch"]), "mode": "branch",
                  "command": "; ".join(str(step.get("command")) for step in branch_run.get("steps") or []),
                  "steps": branch_run.get("steps") or [], "tail": "",
                  "note": branch_run["note"]}
        if not branch_run["ok"]:
            return record
        finished = int(time.time())
        restart = restart_after_install(store, job, host=host, user=user, packages=packages, env=env,
                                        options=options, installed_epoch=finished)
        record["restart"] = restart
        if not restart["ok"]:
            record["ok"] = False
            record["note"] = (f"branch {expected['branch']} is installed and read, but the installed build is not "
                              f"demonstrably the one that is running: {restart['note']}")
        return record

    if not expected.get("version"):
        return {"ok": False, "rc": 2, "subject": subject, "to_side": to_side, "command": "", "tail": "",
                "note": f"no version is declared for {subject} on the {builds.SIDE_LABEL[to_side]} side, so there "
                        "is nothing for the hub to install"}
    wanted = str(expected["version"])
    held = str(expected.get("deb") or "")
    remote_held = ""
    if held:
        # A build the archives no longer carry, named on the Settings page as a file this hub publishes.  The file
        # is copied to the box first, and the box's own version answer is still the proof afterwards: a held `.deb`
        # is a claim about the past, and only the machine can say what it now has installed.
        local = store.resource_dir() / held
        if not local.is_file():
            return {"ok": False, "rc": 12, "subject": subject, "to_side": to_side, "command": "", "tail": "",
                    "wanted": wanted, "held": held,
                    "note": f"the hub's Settings page does not hold {held}: publish it under \"Files the boxes "
                            "fetch\" on that page before asking for a run on that side"}
        remote_held = f"~/gui-testing/held/{held}"
        prepare = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}",
                               "mkdir -p ~/gui-testing/held"], env=env, timeout=60)
        push = run_command(["rsync", "-a", "-e", rsync_transport(options), str(local),
                            f"{user}@{host}:{remote_held}"], env=env, timeout=900)
        if push["rc"] != 0:
            return {"ok": False, "rc": 12, "subject": subject, "to_side": to_side, "command": "",
                    "tail": push["output"][-800:], "wanted": wanted, "held": held,
                    "prepare": prepare["output"][-200:],
                    "note": f"the hub could not copy its own {held} to the box: that side cannot be installed "
                            "on this box right now"}
    command = (f"bash ~/gui-testing/scripts/switch_build.sh --deb {remote_held} {subject}={wanted}"
               if remote_held else f"bash ~/gui-testing/scripts/switch_build.sh {subject}={wanted}")
    password = str((env or {}).get("GUI_TESTING_SSH_PASSWORD") or "")
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command],
                       env=env, timeout=1800, stdin=(password + "\n") if password else "")
    reasons = {
        0: "installed, and the box re-read its own version as the declared one",
        2: f"the box has no {subject} stanza to switch",
        12: (f"the held file {held} is not usable on this box, or the archive does not carry {subject}={wanted}: "
             "that side cannot be installed here" if held else
             f"the archive does not carry {subject}={wanted}: that side cannot be installed on this box"),
        13: "the install was refused",
        14: "the install reported success, but the box still reports a different installed version",
        127: "the box has no scripts/switch_build.sh - it is running a copy of this project older than the "
             "box-switch, so redeploy it before asking for a pair run",
    }
    record: dict[str, Any] = {"ok": done["rc"] == 0, "rc": done["rc"], "subject": subject, "to_side": to_side,
                              "command": command, "wanted": wanted, "tail": done["output"][-2500:],
                              "expected_from": expected_from,
                              "note": reasons.get(done["rc"], f"the switch script exited {done['rc']}")}
    if held:
        record["held"] = held
        record["pushed"] = bool(remote_held)
    if not record["ok"]:
        return record
    # Installed is not the same as in effect, and how far apart they are depends on the package: measured on the lab
    # boxes, `cosmic-settings` ships no unit at all (the harness launches it, so the next launch is the new binary),
    # `system76-power` ships a unit and its postinst restarts it, and a kernel or nvidia driver package is only
    # reachable by rebooting.  So the hub asks `hub/restarts.py` for the class - unknown means reboot - does the
    # least that plan asks for, and then asks the box to prove the new build is the running one.  The old behaviour
    # was an unconditional reboot, which was safe and said nothing.
    finished = int(time.time())
    restart = restart_after_install(store, job, host=host, user=user, packages=packages, env=env,
                                    options=options, installed_epoch=finished, wanted_version=wanted)
    record["restart"] = restart
    for entry in restart.get("steps") or []:
        if entry.get("step") == "reboot":
            record["reboot"] = entry
        elif entry.get("step") == "ssh back":
            record["ssh"] = entry
        elif entry.get("step") == "session":
            record["session"] = entry
    if not restart["ok"]:
        record["ok"] = False
        record["note"] = (f"the install succeeded, but the installed build is not demonstrably the one that is "
                          f"running: {restart['note']}")
    return record


def branch_probe(store: Store, host: str, suite: str, side: str, *, user: str = "system76",
                 env: dict[str, str] | None = None, options: list[str] | None = None) -> dict[str, Any]:
    """Ask the box, read-only and without root, what it can do about staging branches.

    The questions are the ones the flow depends on, and every answer comes from the box: does it have
    `apt-manage`, does that build know the `popdev:` shortcut, does its `add` accept the terse flag that makes the
    call non-interactive, which branch sources are already configured, which staging pins are in
    `/etc/apt/preferences.d` (a leftover pin keeps pulling branch builds long after anyone asked for one), and for
    the declared branch, whether that archive publishes this box's release.

    A box without the tool is not an error: it answers "no", and the hub falls back to a declared version.
    """
    from hub import builds

    expected = builds.declared(store.load_config(), suite, side, host=host)
    branch = str(expected.get("branch") or "")
    packages = builds.packages_for(suite)
    command = ("bash ~/gui-testing/scripts/apt_branch.sh probe"
               + (f" {branch}" if branch else "") + " --packages " + " ".join(packages))
    done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command], env=env, timeout=240)
    record = parse_branch_probe(done["output"])
    record.update({"rc": done["rc"], "command": command, "declared_branch": branch or None,
                   "side": side, "suite": suite,
                   "raw": done["output"][:4000]})
    if done["rc"] == 127:
        record["unreadable"] = "this box has no scripts/apt_branch.sh: it is running a copy of this project older " \
                               "than branch support, so redeploy it before asking for a branch run"
    return record


def enable_branch(store: Store, job: dict[str, Any], *, host: str, user: str, suite: str, side: str,
                  env: dict[str, str] | None = None, options: list[str] | None = None) -> dict[str, Any]:
    """Put a box on the staging branch this hub declared for that side, and prove where it landed.

    The order is the whole design, and it was stated by the person who asked for the feature:

    1. **full-upgrade and reboot first.**  A branch's archive is pinned above the release archive - repolib writes
       `Pin-Priority: 1002` for `o=pop-os-staging-<branch>`, against the release archive's measured 1001 - so a
       machine upgraded *after* the branch is added would take branch builds of everything, not of the package under
       test.  Upgrading first also makes the release side mean what it says: current release, not whatever the box
       happened to have.
    2. `apt-manage add -y popdev:<branch>`;
    3. **`apt-get update`.**  Adding a source writes a `.sources` file and a pin file and teaches apt nothing:
       until the lists are read, `apt-cache policy` still shows one version and the branch looks empty.  This rung
       is also where a branch that does not exist fails, with apt's own exit code;
    4. read the box's policy answer, which is where the branch's current version is written down - the hub never
       installs a version it invented;
    5. install that exact version, then restart whatever has to restart (see `restart_after_install`).

    Everything is recorded step by step: command, exit code, the box's version answer before and after.  A step that
    fails leaves the earlier steps recorded, because a half-applied branch is a fact about the lab the next person
    needs to see.
    """
    from hub import builds

    expected = builds.declared(store.load_config(), suite, side, host=host)
    branch = str(expected.get("branch") or "")
    subject = builds.subject_for(suite)
    packages = builds.packages_for(suite)
    password = str((env or {}).get("GUI_TESTING_SSH_PASSWORD") or "")
    if not branch:
        return {"ok": False, "rc": 2, "steps": [],
                "note": f"no branch is declared for {subject} on the {builds.SIDE_LABEL[side]} side, so there is "
                        "no branch to add"}

    steps: list[dict[str, Any]] = []

    def step(label: str, command: str, *, stdin: str = "", timeout: int = 1800) -> dict[str, Any]:
        done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command],
                           env=env, timeout=timeout, stdin=stdin)
        entry = {"step": label, "command": command, "rc": done["rc"], "tail": done["output"][-1500:]}
        steps.append(entry)
        store.update_job(job["id"], branch_steps=steps)
        return entry

    def ask(label: str, command: str, *, timeout: int = 240) -> dict[str, Any]:
        """One read-only ssh, recorded like the privileged rungs below.

        Split from `step` because the two mean different things to a reader: `step` changed the box, `ask` did not, and
        a page that lists them alike teaches a person that a probe is a mutation.
        """
        done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}", command],
                           env=env, timeout=timeout)
        entry = {"step": label, "command": command, "rc": done["rc"], "read_only": True,
                 "tail": done["output"][-1500:]}
        steps.append(entry)
        store.update_job(job["id"], branch_steps=steps)
        return entry

    #: Asked first, before anything is upgraded or rebooted, because the questions are free and the consequences of
    #: not asking were measured.  `branch_probe` existed with no caller (issue #11) while this function went straight
    #: to `apt_branch.sh full-upgrade` - which reboots the box - and only reached `apt-manage add` two rungs later, so
    #: a box that has no `apt-manage`, or an archive that does not publish this box's release, was discovered after
    #: the machine had already been changed.  The probe is what lets the hub answer issue #9's question in the box's
    #: own words instead of guessing from the hub's package lists.
    probe = branch_probe(store, host, suite, side, env=env, options=options)
    ask("probe", str(probe["command"]))
    store.update_job(job["id"], branch_probe=probe)
    if probe.get("unreadable"):
        return {"ok": False, "rc": 127, "steps": steps, "probe": probe,
                "note": probe["unreadable"]}
    if "apt_manage" in probe and probe["apt_manage"] is None:
        # The box *said* `APT-MANAGE missing`.  Note the membership test: the parser leaves the key out when the box
        # never answered, and its own docstring refuses to read a blank as a "no" - a probe that failed halfway and a
        # box without the tool are different facts, and only one of them is a reason to stop here.  The install rung
        # already answers rc 10 for this same box ("this box has no apt-manage"), so the knowledge was never missing;
        # what was missing was asking before the upgrade rebooted the machine.
        # "this machine has no way to hold a branch source", with the lines that would change that quoted from
        # `builds.branch_hint` so the next step is a copy-paste rather than a guess.
        return {"ok": False, "rc": 13, "steps": steps, "probe": probe,
                "note": f"{host} has no apt-manage (the probe asked, and the box answered), so the branch "
                        f"`{branch}` cannot be added here; this box reports release "
                        f"{probe.get('codename') or 'unknown'}. What it would take instead: "
                        f"{'; '.join(builds.branch_hint(subject, branch, codename=str(probe.get('codename') or '')))}"}
    if probe.get("branch_absent"):
        # Named by the box, not inferred: `apt_branch.sh probe` prints `BRANCH-ABSENT <branch>` when the staging
        # archive for that branch does not publish this box's release.  The install rung already knows this case - it
        # answers rc 14, "the branch is not published for this box's release" - and by then the box has been upgraded
        # and rebooted and the source file is left configured on it.  Asking first is the difference between a refusal
        # that changed nothing and one that has to explain a half-changed machine.
        return {"ok": False, "rc": 12, "steps": steps, "probe": probe,
                "note": f"the box reports no staging archive publishing branch `{branch}` for its release "
                        f"({probe.get('codename') or 'codename not reported'}), so there is nothing to install here. "
                        "Ask for this side as a version instead, or pick a branch that publishes this release"}

    if not password:
        # Every rung here is privileged, and the box's own scripts read the password from stdin rather than the
        # command line.  Asking for it in the job rather than failing five steps deep is the difference between a
        # clear page and a half-changed machine.
        return {"ok": False, "rc": 13, "steps": steps,
                "note": "the branch flow needs root on the box (apt-manage, apt-get update, full-upgrade, install) "
                        "and this job carries no password: submit it with the password field, or move the box by "
                        "hand and submit without the box-switch tick"}

    # 1. release side first: upgrade, reboot, session.
    upgrade = step("full-upgrade", "bash ~/gui-testing/scripts/apt_branch.sh upgrade",
                   stdin=password + "\n", timeout=3600)
    if upgrade["rc"] != 0:
        return {"ok": False, "rc": upgrade["rc"], "steps": steps,
                "note": {"14": "the box's own `apt-get update` failed before the upgrade, so no branch work was "
                               "attempted",
                         "19": "the box refused the full-upgrade; the branch was not added and nothing was run",
                         "13": "the box would not take root for the upgrade; nothing was changed"}.get(
                     str(upgrade["rc"]), f"the upgrade step exited {upgrade['rc']}")}
    reboot = {"step": "reboot after the upgrade", **reboot_box(host, user, env=env, options=options)}
    steps.append(reboot)
    back = {"step": "ssh back after the upgrade", **wait_for_ssh(host, user, env=env, options=options)}
    steps.append(back)
    store.update_job(job["id"], branch_steps=steps)
    if not back["ok"]:
        return {"ok": False, "rc": 20, "steps": steps,
                "note": f"the box was upgraded and rebooted but ssh did not come back: {back['note']}"}
    session = {"step": "session after the upgrade", **wait_for_session(host, user, env=env, options=options)}
    steps.append(session)
    if not session["ok"]:
        return {"ok": False, "rc": 20, "steps": steps,
                "note": f"upgraded, but the box did not come back with a usable graphical session: "
                        f"{session['tail'][-300:]}"}

    # 2-4. add the branch, read its lists, install the version this box says that branch offers.
    install = step("branch install", f"bash ~/gui-testing/scripts/apt_branch.sh install {branch} "
                                     f"--packages {' '.join(packages)}", stdin=password + "\n", timeout=3600)
    reasons = {
        0: f"branch {branch} is configured, its lists are read, and the named packages are on the build that "
           "branch offers",
        10: "this box has no apt-manage, so a branch cannot be added here - declare a version or a held .deb for "
            "that side instead",
        11: "this box's apt-manage does not offer the popdev: shortcut, and this project does not write another "
            "tool's repository line by hand",
        13: "the box refused the privileged step (apt-manage add, apt-get update or the install)",
        14: f"`apt-get update` failed after adding popdev:{branch}: the branch is not published for this box's "
            "release, or the archive refused. The source file is still configured on the box",
        15: f"branch {branch} was added and read, and it offers none of the packages this suite judges - the "
            "branch exists but does not build what this run is a claim about",
    }
    if install["rc"] != 0:
        return {"ok": False, "rc": install["rc"], "steps": steps,
                "note": reasons.get(install["rc"], f"the branch step exited {install['rc']}")}

    # The proof is the box's policy answer, not apt's exit code.  Asked with the same expectation the run itself will
    # be judged against, so the branch step and the run cannot disagree about what "the right build" means.
    expected, expected_from = builds.expected_for(store.load_config(), job)
    preflight = build_check(store, host, suite, side, user=user, env=env, options=options,
                            expected=expected, expected_from=expected_from)
    store.update_job(job["id"], branch_steps=steps, branch_policy=preflight.get("raw", "")[:4000])
    return {"ok": True, "rc": 0, "steps": steps, "policy": preflight, "branch": branch,
            "note": f"branch {branch} added and read; the box's own version answer is what the build check reports"}


def session_failure_note(sessions_output: str, user: str) -> str:
    """What the box's own session list says about a session wait that failed.

    `loginctl list-sessions --no-legend` prints `SESSION UID USER SEAT TTY CLASS …`.  The **seat** column is what
    makes a session graphical, and this comes from measurement rather than from the manual: on the 24.04 lab box,
    2027-01-01, after the install ladder rebooted it, the box answered

        1  987 cosmic-greeter seat0 tty1 active no -
        10 1000 system76       -     -   active no -

    - the greeter holding the display, and the test user present only as an ssh login.  "The box gave no start time
    for the running instance" is true of that state and useless in it; what a person needs is which of the two
    situations they are in, because one needs a minute more and the other needs someone at the keyboard.
    """
    seated: list[tuple[str, str]] = []
    named: list[str] = []
    for line in (sessions_output or "").splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        owner, seat = parts[2], parts[3]
        named.append(owner)
        if seat and seat != "-":
            seated.append((owner, seat))
    holders = sorted({owner for owner, _ in seated})
    if any(owner == user for owner, _ in seated):
        seat = next(seat for owner, seat in seated if owner == user)
        return (f"{user} has a session on {seat!r} and the hub still could not see the desktop start, "
                "so the wait is too short or the desktop is still coming up - look at the box, do not re-run the "
                "install")
    if holders:
        return (f"the display is held by {', '.join(holders)} and {user} has no session on any seat: the box came "
                "back from the reboot at its greeter. Log in on that box, or give the test user autologin, before "
                "an install that needs a desktop session can be witnessed")
    if named:
        return (f"no session on any seat, and {user} appears in the box's session list only without a seat "
                f"(it is logged in over ssh): nobody is logged in graphically on this box")
    return f"the box answered its own session list with nothing in it, so it is up and idle with no login at all"


def restart_after_install(store: Store, job: dict[str, Any], *, host: str, user: str,
                          packages: tuple[str, ...], env: dict[str, str] | None = None,
                          options: list[str] | None = None, installed_epoch: int | None = None,
                          wanted_version: str = "") -> dict[str, Any]:
    """Make the installed build the running one - as little as that takes, and with the box's proof.

    The class of restart comes from `hub/restarts.py`: measured for the packages this lab suites against, a family
    pattern for kernels and drivers, and a **reboot** for anything unknown, because assuming "no restart needed" is
    the mistake that measures the old binary and files the verdicts under the new one.

    The plan is only a plan.  What a run may claim depends on the witness: this box's own answer about the running
    instance (`systemctl show` for a unit, `stat -c %Y /proc/<pid>` for anything else - both readable without root)
    compared with the moment the install finished.  A file's mtime is deliberately not used: measured on 26.04,
    `/usr/bin/cosmic-settings` carries a December 23 mtime for a package built later, because dpkg preserves the
    tarball's timestamps.
    """
    from hub import restarts

    # No per-package override is read here on purpose.  A class that says "no reboot needed" is a claim about the
    # machine, and this project does not offer a control that can only be reached by hand-editing the hub's settings
    # file: a run whose safety came from an invisible line in config.json is the kind of record nobody can re-check.
    # If a lab ever needs to override a class, it becomes a labelled field on the Settings page and appears in the
    # job record as declared rather than measured.
    plan = restarts.plan(packages)
    record: dict[str, Any] = {"plan": plan, "installed_epoch": installed_epoch, "steps": [], "ok": False}
    if plan["restart"] in ("none", "launch"):
        # Nothing has to restart: the suite starts this program itself, so the next launch is the new binary.  Said
        # out loud because "no reboot" looks like an omission unless the page explains it.
        record["ok"] = True
        record["note"] = plan["restart_because"]
    elif plan["restart"] == "service":
        done = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}",
                            "bash ~/gui-testing/scripts/restart_effect.sh apply " + " ".join(packages)],
                           env=env, timeout=300,
                           stdin=(str((env or {}).get("GUI_TESTING_SSH_PASSWORD") or "") + "\n"))
        record["steps"].append({"step": "restart the units", "rc": done["rc"], "tail": done["output"][-1200:]})
        if done["rc"] != 0:
            record["note"] = {"24": "this package needs more than a unit restart",
                              "25": "the box refused the unit restart (no root)",
                              "127": "this box has no scripts/restart_effect.sh: redeploy the project on it"}.get(
                          done["rc"], f"the restart step exited {done['rc']}")
            return record
    else:
        # session/reboot: the hub owns the reboot ladder and the session wait, and a COSMIC session restarted over
        # ssh is not something this project has measured a safe way to do, so a session class reboots the box and
        # the page says why.
        record["steps"].append({"step": "reboot", **reboot_box(host, user, env=env, options=options)})
        back = {"step": "ssh back", **wait_for_ssh(host, user, env=env, options=options)}
        record["steps"].append(back)
        if not back["ok"]:
            record["note"] = f"the box was rebooted but ssh did not come back: {back['note']}"
            return record
        session = {"step": "session", **wait_for_session(host, user, env=env, options=options)}
        record["steps"].append(session)
        if not session["ok"]:
            # Asked, not assumed: the box's own session list is what separates "the desktop has not finished
            # starting" from "nobody logged in", and the two need different fixes.  Measured on the 24.04 lab box
            # after this ladder rebooted it, 2027-01-01: `loginctl list-sessions` showed
            # `1 987 cosmic-greeter seat0 tty1 …` and `10 1000 system76 - - …` - the greeter holding the display
            # and the test user present only over ssh.  Falling through to the witness in that state produced
            # "this box gave no start time for the running instance", which is true and useless.
            seen = remote_value("loginctl list-sessions --no-legend", f"{user}@{host}", env=env,
                                options=options)
            record["steps"].append({"step": "who is logged in", "rc": seen["rc"], "value": seen["value"],
                                    "command": "loginctl list-sessions --no-legend"})
            record["note"] = session_failure_note(seen["value"], user)
            return record

    witness = run_command(["ssh", *(options or ssh_options()), f"{user}@{host}",
                           "bash ~/gui-testing/scripts/restart_effect.sh witness " + " ".join(packages)
                           + (f" --since {installed_epoch}" if installed_epoch else "")],
                          env=env, timeout=240)
    parsed = restarts.parse_witness(witness["output"])
    record["witness"] = parsed
    record["witness_raw"] = witness["output"][-2000:]
    record["witness_rc"] = witness["rc"]
    claimed = restarts.witness_ok(parsed, restart=plan["restart"],
                                  wanted_package=str(packages[0] if packages else ""),
                                  wanted_version=wanted_version, installed_epoch=installed_epoch)
    record["witness_claim"] = claimed
    if witness["rc"] != 0 or not claimed["ok"]:
        # Both readings have to agree before the hub says "the new build is running".  The script's exit code and the
        # hub's own reading of the same timestamps can disagree - a unit that restarted while an old process lingered
        # is one such case - and a disagreement is a reason not to claim, never a reason to pick the friendlier one.
        reasons = {"21": "an instance older than the install is still running, so a suite launched now would measure "
                        "the previous build",
                   "22": "the box reports a different installed version than the one the plan named",
                   "23": "the box would not give a start time for the running instance, so 'the new build is "
                         "running' cannot be claimed",
                   "127": "this box has no scripts/restart_effect.sh: redeploy the project on it"}
        record["note"] = (reasons.get(str(witness["rc"]), f"the witness step exited {witness['rc']}"
                                    if witness["rc"] != 0 else "") + " " + claimed["note"]).strip()
        return record
    record["ok"] = True
    record["note"] = f"the box's own answer says the installed build is the running one ({plan['restart']})"
    if plan["unknown"]:
        record["note"] += f"; assumed because unmeasured: {', '.join(plan['unknown'])}"
    return record


# ---------------------------------------------------------------------------------
# provisioning: asking a box how it is put together, and freshening it when it says it can
# ---------------------------------------------------------------------------------

#: The box-side half of the provisioning answer.  The hub deliberately does not reimplement the classifiers or
#: the verb grammar: the deployed tree on the box has them, and the box's own `immutable --help` is what defines
#: the grammar.  A hub that grew its own copy would drift from the code that actually runs.
PROVISION_PROBE = "cd ~/gui-testing && .venv/bin/python probes/provisioning_state.py --no-bundle --json"


def parse_marked_json(output: str) -> dict[str, Any]:
    """Every `##NAME-BEGIN … ##NAME-END` JSON block in a box's output.

    Markers rather than "find the first `{`": the same stream carries the box's verbatim answers, which contain
    braces, and a parser that guesses would read a mount option as a record.  A block that is not JSON comes back
    labelled unreadable, because a silently missing record is the failure this layer exists to avoid.
    """
    blocks: dict[str, Any] = {}
    name: str | None = None
    buffer: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("##") and stripped.endswith("-BEGIN"):
            name, buffer = stripped[2:-len("-BEGIN")], []
        elif stripped.startswith("##") and stripped.endswith("-END") and name:
            text = "\n".join(buffer)
            try:
                blocks[name] = json.loads(text)
            except ValueError:
                blocks[name] = {"_unreadable": f"the block between the markers was not JSON: {text[:300]}"}
            name = None
        elif name is not None:
            buffer.append(line)
    return blocks


def provisioning_record(store: Store, host: str, *, user: str = "system76", env: dict[str, str] | None = None,
                        options: list[str] | None = None, plan_kind: str = "", overlay: str = "",
                        source: str = "") -> dict[str, Any]:
    """Ask the box what it is (and optionally what a freshen would take), and keep the answer with its date.

    The date is part of the record, not decoration: a lab box's overlay changes underneath the hub - that is what
    a reprovision *is* - so an undated machine fact is a claim a reviewer cannot place.
    """
    command = PROVISION_PROBE
    if plan_kind:
        command += (f" --plan {shlex.quote(plan_kind)} --name {shlex.quote(overlay)}"
                    f" --source {shlex.quote(source)}")
    got = remote_value(command, f"{user}@{host}", timeout=300, env=env, options=options)
    blocks = parse_marked_json(got["value"])
    record = blocks.get("PROVISIONING-JSON")
    if not isinstance(record, dict) or record.get("_unreadable"):
        reason = (record or {}).get("_unreadable") or got["error"][:300]
        gap = {"_unreadable": f"the box returned no provisioning record (rc={got['rc']}, {reason})",
               "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "command": command}
        # Saved, not dropped.  A box page that keeps showing yesterday's overlay because today's question failed
        # would be the hub's own stale fact, and a control offered from a stale record could reboot a box that no
        # longer says it can be rebooted.
        store.save_provisioning(host, gap)
        return gap
    record["collected"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    record["command"] = command
    if plan_kind:
        plan_block = blocks.get("PROVISIONING-PLAN")
        record["plan"] = plan_block if isinstance(plan_block, dict) else {
            "_unreadable": "the box printed no plan block, so no plan was built"}
    store.save_provisioning(host, record)
    return record


def _privileged_command(argv: list[str], record: dict[str, Any],
                        env: dict[str, str] | None = None) -> tuple[str | None, str]:
    """How to ask this box for root, from the answer the box gave - and a refusal when it has no route.

    Two routes, both already measured on this lab: a box that answers `sudo -n immutable status` runs the verb
    directly; a box that asks for a passphrase gets `sudo -S` with the passphrase on **stdin**, the way
    `scripts/reboot_box.sh --pass-stdin` and `scripts/lab-run.sh` already do it.  A passphrase never goes in the
    command line - it would sit in the box's process list for the whole plan.
    """
    quoted = " ".join(shlex.quote(str(part)) for part in argv)
    if record.get("privileged"):
        return f"sudo -n {quoted}", ""
    password = str((env or {}).get("GUI_TESTING_SSH_PASSWORD") or "")
    if not password:
        return None, ("this box asks for a passphrase to run its overlay verbs (its own answer: "
                      f"{(record.get('root_access') or {}).get('note', 'no note recorded')}), and the job carries "
                      "none")
    return f"sudo -S -p '' {quoted}", password + "\n"


def reprovision_box(store: Store, job: dict[str, Any], *, env: dict[str, str] | None = None,
                    options: list[str] | None = None) -> dict[str, Any]:
    """Run a box's own freshen verbs, one recorded step each, and prove the box landed where it says it did.

    Three gates come before anything mutates:

    * the box must have said it is an immutable overlay install with the verbs and the root to do this;
    * the plan must build from the box's own grammar with no refusal - freshening the overlay the box is standing
      in is refused by the planner, and an unnamed source defaults to the **running** overlay, which freshens a
      box onto itself;
    * the person who asked must have typed the overlay name back, because the cost of an accidental click here is
      a lab box's whole campaign state.

    Then: each verb, the reboot, the session wait, and **asking the box again**.  The job's verdict is that last
    comparison, not the exit codes: `immutable switch` returns 0 whether or not the next boot lands where it was
    pointed, and a reboot is only over when the box answers.
    """
    host, user = job["host"], job.get("user") or "system76"
    kind = str(job.get("plan") or "")
    overlay = str(job.get("overlay") or "")
    source = str(job.get("source") or "")
    target = f"{user}@{host}"
    steps: list[dict[str, Any]] = []

    def give_up(reason: str, *, note: str = "", **extra: Any) -> dict[str, Any]:
        store.update_job(job["id"], state="failed", error=reason, note=note or reason,
                         provisioning_steps=steps, **extra)
        return {"ok": False, "error": reason, "steps": steps, "host": host}

    if str(job.get("confirm") or "").strip() != overlay.strip():
        return give_up("the overlay name was not typed back exactly, so the reprovision was not attempted",
                       note="this action replaces a box's state; typing the name back is the confirmation")

    before = provisioning_record(store, host, user=user, env=env, options=options)
    steps.append({"step": "ask-before", "record": {key: before.get(key) for key in
                                                   ("scheme", "overlay", "privileged", "overlays_note",
                                                    "collected")}})
    if before.get("_unreadable"):
        return give_up(f"the box could not be asked how it is provisioned: {before['_unreadable']}",
                       note="nothing was changed")
    if not (before.get("reprovision") or {}).get("possible"):
        reasons = (before.get("reprovision") or {}).get("reasons") or ["the box did not answer"]
        return give_up("this box did not offer a reprovision: " + "; ".join(reasons)[:400],
                       note="the hub does not run overlay verbs on a machine that did not say it has them")

    planned = provisioning_record(store, host, user=user, env=env, options=options, plan_kind=kind,
                                  overlay=overlay, source=source)
    plan_doc = planned.get("plan") or {}
    steps.append({"step": "plan", "plan": plan_doc})
    if plan_doc.get("_unreadable"):
        return give_up(f"the plan could not be read back from the box: {plan_doc['_unreadable']}",
                       note="nothing was changed")
    if plan_doc.get("refused"):
        return give_up("the plan was refused before anything ran: " + "; ".join(plan_doc["refused"])[:400],
                       note="nothing was changed")

    for spec in plan_doc.get("steps") or []:
        argv = spec.get("argv") or []
        # The box decided which steps are runnable (`plan()` marks a refused plan's steps not runnable and empties
        # their argv).  Re-deriving it here would be a second definition of the same rule, and a step the box did
        # not offer is not the hub's to invent; a `<placeholder>` is a step the hub performs, not a command.
        if not spec.get("runnable") or not argv or str(argv[0]).startswith("<"):
            continue
        command, stdin = _privileged_command(argv, before, env)
        if command is None:
            return give_up(stdin, note="nothing was changed: the box needs a passphrase for its overlay verbs and "
                                       "this job was submitted without one")
        done = run_command(["ssh", *(options or ssh_options()), target, command], env=env, timeout=900, stdin=stdin)
        steps.append({"step": "run", "command": command, "purpose": spec.get("purpose"), "rc": done["rc"],
                      "tail": done["output"][-800:]})
        if done["rc"] != 0:
            return give_up(f"`{argv[0]}` failed with rc={done['rc']}: {done['output'][-300:]}",
                           note=f"the box was changed part-way through a {kind} plan; the steps above are what ran")

    reboot = reboot_box(host, user, env=env, options=options)
    steps.append({"step": "reboot", **reboot})
    back = wait_for_ssh(host, user, env=env, options=options)
    steps.append({"step": "wait-for-ssh", **back})
    if not back["ok"]:
        return give_up(f"the box did not come back after the reprovision: {back['note']}",
                       note="this needs a person: the boot entry or the overlay may be wrong, and the box is up "
                            "or down, not both")
    session = wait_for_session(host, user, env=env, options=options)
    steps.append({"step": "wait-for-session", **session})

    after = provisioning_record(store, host, user=user, env=env, options=options)
    steps.append({"step": "ask-after", "record": {key: after.get(key) for key in
                                                  ("scheme", "overlay", "privileged", "overlays_note",
                                                   "collected")}})
    expected = str((plan_doc.get("expected") or {}).get("overlay") or overlay)
    landed = str(after.get("overlay") or "")
    before_id = str((before.get("root") or {}).get("subvolid") or "")
    after_id = str((after.get("root") or {}).get("subvolid") or "")
    changed = {"before_subvolid": before_id, "after_subvolid": after_id, "changed": before_id != after_id}
    if after.get("_unreadable"):
        return give_up(f"the box came back but would not say what it is running: {after['_unreadable']}",
                       provisioning_changed=changed,
                       note="the verbs ran and the box answered ssh; the verification is what is missing")
    if landed != expected:
        return give_up(f"the box is running overlay {landed!r}, not the {expected!r} the plan asked for",
                       provisioning_changed=changed,
                       note="the verbs ran and the box rebooted; it did not land where it was pointed")
    store.update_job(job["id"], state="done", provisioning_steps=steps, provisioning_changed=changed,
                     note=f"reprovisioned {host}: now running overlay {landed!r}"
                          + (f", root subvolume {before_id} -> {after_id}" if changed else
                             f", root subvolume id {before_id} unchanged - the box reports the same subvolume, "
                             "so this freshen did not create a new one"))
    return {"ok": True, "host": host, "overlay": landed, "steps": steps, "changed": changed}


def queue_follow_up(store: Store, job: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any] | None:
    """The second side of an A/B pair, as its own job.

    Two jobs rather than one long one: each side is a separate bundle, a separate checklist claim, and a separate
    recovery point if the hub is restarted, and the store's one-suite-per-box gate keeps them off each other's
    desktop.  Only queued when the first side actually produced a collected run - a run that never launched says
    nothing about a build, and switching the box to compare it against would hide the reason it failed.
    """
    from hub import builds

    if not job.get("pair"):
        return None
    if not meta.get("run_id"):
        return None
    other = "baseline" if builds.side_of(job) == "candidate" else "candidate"
    follow = {key: value for key, value in job.items()
              if key in ("host", "user", "password", "suite", "tests")}
    follow.update({
        "id": "",
        "state": "queued",
        "build": other,
        # The tick that let the hub move the box is what queues the switch with the follow-up; a pair submitted
        # without it is two runs a person starts themselves, on builds they moved themselves.
        "switch_build": bool(job.get("switch_build")),
        "pair": "",
        "parent_job": job["id"],
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "created_epoch": int(time.time()),
        "note": f"the {builds.SIDE_LABEL[other]} side of the pair started by {job['id']}"
                + ("" if job.get("switch_build") else " - the box must be moved to that build by hand first"),
    })
    # The follow-up is a second claim about a different build, so its id names that build rather than borrowing
    # the word "other-side": two queued jobs that both say `other-side` tell a reader nothing about which side is
    # which, and the pair's whole point is that the two sides differ.
    follow["id"] = store.next_job_id(f"job-{time.strftime('%Y%m%dT%H%M%SZ')}-{builds.job_slug(store.load_config(), follow)}")
    store.create_job(follow)
    return follow


def process_job(store: Store, repo: Path, job: dict[str, Any]) -> dict[str, Any]:
    """Deploy -> launch -> wait -> collect, recording every step.  Returns the meta it saved."""
    host, user = job["host"], job.get("user") or "system76"
    suite = job.get("suite") or "cosmic-settings"
    tests = str(job.get("tests") or "").strip()
    created = str(job.get("created_epoch") or int(time.time()))
    run_name = f"hub-{created}-{host.replace('.', '-')}"

    env = dict(os.environ)
    if job.get("password"):
        env["GUI_TESTING_SSH_PASSWORD"] = str(job["password"])
    target = f"{user}@{host}"

    # Which of the hub's own links this job crosses, decided once and recorded.  The hub has a lab wire, a QA
    # wire and Wi-Fi; the lab wire and the Wi-Fi both hold an address in 10.17.88.0/22, and measured on
    # 2026-12-28 the path the kernel chose for a lab box changed when an interface was bounced.  Everything below
    # - deploy, the driver, the watcher, the collect - is told the same address, so a collection that took 4 s
    # rather than 9 s is explained by a stated choice instead of by luck.
    link = choose_link(store.load_config(), target)
    if link["used"] != "kernel route":
        env["GUI_TESTING_SSH_BIND"] = str(link["used"])
    options = link["options"]

    # A reprovision job is not a run: it changes the machine instead of measuring software on it, and it belongs
    # to the box's own provisioning verbs.  Handling it here (rather than in the run path) keeps the run path's
    # build gate, arming and collection untouched, and gives the destructive job its own recorded steps.
    if job.get("kind") == "reprovision":
        return reprovision_box(store, job, env=env, options=options)

    # Recorded before the launch, because it is the only way an interrupted hub can tell the run this job
    # started from whatever ran there before.  `~/.local/share/gui-testing/last-run` is the box's own record of
    # the last bundle it launched - the same pointer lab-run.sh's watcher trusts - and the run name is the log
    # file this launch will write.
    # ---- which build this run is a claim about, checked before anything is launched
    from hub import builds

    side = builds.side_of(job)
    # The expectation is resolved once, here, from the job: a campaign that resolved its versions judges this run
    # against those, and every other run against the Settings declaration.  Resolved before the first check so the
    # job's id, the preflight and a re-check after a box move all answer the same question.
    expected, expected_from = builds.expected_for(store.load_config(), job)
    preflight = build_check(store, host, suite, side, user=user, env=env, options=options,
                            expected=expected, expected_from=expected_from)

    # A job that ticked the box-switch authorized the hub to move the box to the declared build.  The install
    # happens before anything is armed, and its own record - command, exit code, version answers, reboot, session
    # wait - is written to the job whether it worked or not.
    if preflight["verdict"] == "mismatched" and job.get("switch_build"):
        move = install_build(store, job, host=host, user=user, suite=suite, to_side=side, env=env, options=options,
                             expected=expected, expected_from=expected_from)
        store.update_job(job["id"], build_switch=move)
        if move["ok"]:
            # Re-checked against the **same** expectation.  Left to resolve it again from the Settings page, a box
            # moved onto the campaign's archive build would be judged against someone's typed number and found
            # mismatched - which is how a successful install turned into a refusal naming the build the box was
            # not on, on a job that had just put it there.
            preflight = build_check(store, host, suite, side, user=user, env=env, options=options,
                                    expected=expected, expected_from=expected_from)
            preflight["after_switch"] = True
        else:
            store.update_job(job["id"], state="failed", build_check=preflight, build_switch=move,
                             note=f"the box could not be moved to the {builds.SIDE_LABEL[side]} build this suite "
                                  f"is a claim about: {move['note']}"[:400])
            return {"error": "build switch failed", "build": preflight, "switch": move,
                    "host": host, "suite": suite}

    if preflight["verdict"] == "mismatched":
        # Refuse before arming: deploy, the settings push and the driver would all touch a machine that is about
        # to give evidence about a build it is not running.  The job's own record carries the two versions.
        #
        # Unconditional on purpose.  An earlier version of this branch had a `force_build` escape hatch that no
        # form, page or document offered - a door reachable only by editing a job file, which is the kind of path a
        # reviewer reads as a guarantee and a lab uses to break one.  The sanctioned way to run a mismatched box is
        # the box-switch tick above, which moves the machine and records it; if an override is ever genuinely
        # needed, it becomes a labelled control with the mismatch still on the page.
        hint = builds.install_hint(preflight.get("subject") or builds.subject_for(suite),
                                   str((preflight.get("expected") or {}).get("version") or ""),
                                   held=str((preflight.get("expected") or {}).get("deb") or ""))
        store.update_job(job["id"], state="failed", build_check=preflight,
                         note=f"this box is not on the {builds.SIDE_LABEL[side]} build this suite is a claim "
                              f"about: {'; '.join(preflight['detail'])[:300]}. Move it yourself ({hint}) or "
                              "submit with the box-switch ticked, and the hub will do it and record it.")
        return {"error": "wrong build", "build": preflight, "host": host, "suite": suite}

    pointer_before = remote_value("cat ~/.local/share/gui-testing/last-run 2>/dev/null", target,
                                  env=env, options=options)["value"]
    store.update_job(job["id"], run_name=run_name, pointer_before=pointer_before or None)

    meta: dict[str, Any] = {
        "run_id": None, "host": host, "suite": suite, "selection": tests or None,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None,
        "submitted_by_job": job["id"], "steps": [], "versions": {}, "versions_raw": "",
        "versions_command": (version_evidence_text(builds.packages_for(suite)) if suite in builds.SUITE_SUBJECT
                             else version_evidence_text()),
        "run_status": "unknown", "dut_config": {},
        "link": {"wanted": link["wanted"], "used": link["used"], "device": link.get("device"),
                 "note": link["note"]},
        "checklist": _checklist_record(repo),
        "build": preflight,
    }

    deploy = run_command(["bash", "scripts/deploy.sh", target], env=env, timeout=900)
    meta["steps"].append({"step": "deploy", "rc": deploy["rc"], "tail": deploy["output"][-800:]})
    if deploy["rc"] not in (0, 10):  # deploy.sh's busy refusal is rc 10: recorded, and the run still proceeds
        meta["error"] = "deploy failed"

    # Settings the box cannot know about its own test rig, delivered before the suite starts, and recorded
    # either way: a verdict about a slider that had to be found by a vision model means nothing unless the run
    # also says which model was asked.
    meta["dut_config"] = push_dut_config(target, store.load_config(), host=host, env=env, options=options,
                                         link=link)

    # Streaming, deliberately: everything `lab-run.sh` prints after the launch is `watch_run.sh` polling the box
    # and saying what it saw, and that is the only live view of a suite in flight.  Buffering it until the run
    # finished is why the hub could not answer "what is running, and is it going anywhere".
    driver = run_command(["bash", "scripts/lab-run.sh", target, run_name, tests], env=env, timeout=7200,
                         on_line=lambda line: store.append_live(job["id"], line))
    meta["steps"].append({"step": "driver", "rc": driver["rc"], "tail": driver["output"][-1500:]})
    meta["driver_tail"] = driver["output"][-4000:]
    run_id = new_run_id(driver["output"], pointer_before)
    meta["run_id"] = run_id
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if run_id is None:
        # Said as a lab fact, because it is one: nothing was launched, or the suite died before it wrote a bundle.
        # This is also what keeps the queue from calling the job `done` - `record_job_outcome` treats a run with no
        # bundle as a refusal, and the sentence below is the reason it shows.
        meta["error"] = "the driver named no new bundle"
        meta["note"] = ("the driver named no NEW bundle: a selection that matches nothing, or a launch that "
                        "never started, must not collect the bundle the pointer already held - measured "
                        "2026-12-29, job-20261229T072509Z with a bare `touchpad` selection: lab-run said "
                        "`NO TESTS COLLECTED`, and the old pointer's id appeared in its own output and was "
                        "mistaken for a run") if pointer_before else (
            "the box's `last-run` pointer was empty and the driver named no bundle either, so nothing launched: "
            "the suite never started, or it died before writing a bundle")

    if run_id:
        dest = store.run_dir(host, run_id) / "bundle"
        dest.mkdir(parents=True, exist_ok=True)
        # The collect is retried, because the box routinely reboots as its own teardown and the pull is then
        # cut mid-stream.  Measured 2026-12-29, run `20261229T102735Z-95c21f`: the driver's tail ends with
        # `Connection to 10.17.90.120 closed by remote host.` and the collect exited 255 with
        # `rsync: connection unexpectedly closed (24417 bytes received so far)` - so the hub stored the
        # **directories** of a bundle and almost none of its files, while the run page went on quoting the
        # box's own artifact list.  One shot at a teardown-raced pull loses evidence; three, spaced past the
        # reboot, normally does not.
        steps, rc = pull_bundle(run_command, source=f"{target}:gui-testing/artifacts/{run_id}/",
                                dest=str(dest) + "/", options=options, env=env)
        meta["steps"].extend(steps)
        if rc != 0:
            # Stated in the record, not left for someone to infer from missing files a week later: the bundle in
            # this store is partial, so the file names quoted from the box's own report may have no bytes here.
            meta["bundle_partial"] = True
        log = run_command(["rsync", "-a", "-c", "-e", rsync_transport(options),
                           f"{target}:logs/{run_name}.log", str(dest) + "/run.log"],
                          env=env, timeout=300)
        meta["steps"].append({"step": "log", "rc": log["rc"], "tail": log["output"][-200:]})
        if log["rc"] != 0:
            meta["bundle_partial"] = True
        manifest = store.read_manifest(host, run_id)
        meta["run_status"] = (manifest or {}).get("status", "unknown")
        meta["summary"] = (manifest or {}).get("summary") or {}

    packages = builds.collect_packages(suite)
    raw, parsed = version_evidence(host, user, packages=packages, options=options)
    meta["versions_raw"], meta["versions"] = raw, parsed
    # The command is recorded as the one that was actually run.  Before 2026-12-30 every collect asked one global
    # list - eight COSMIC packages plus system76-power - and a cosmic-settings run page then carried verdicts about
    # packages that suite never touched.  Asking the suite's own packages also means a missing `system76-power`
    # block is no longer printed on a COSMIC page as a collection gap.
    meta["versions_command"] = version_evidence_text(packages) if packages else version_evidence_text()
    # Which machine this run came off, from the machine.  Asked in the same breath as the versions because both are
    # facts about the box the run just ran on, and both outlive this run: the version is what the verdicts describe
    # and the model is who described them.  Both lab boxes call themselves `pop-os` (measured), so an address is
    # the only label that separates them - and an address is not a fact about a machine.
    identity_raw, identity = machine_facts(host, user, options=options)
    meta["machine_raw"], meta["machine"] = identity_raw, identity
    store.save_machine(host, {"host": host, **identity, "command": MACHINE_FACTS_COMMAND,
                              "collected": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    # A run collected before campaigns existed, or started from a box page, carries no campaign, and the history
    # filter says that rather than showing a blank table.  Recorded here because this is the moment the run stops
    # being a job and becomes a thing a comparison can cite.
    if job.get("campaign"):
        meta["campaign"] = str(job["campaign"])
        meta["campaign_side"] = str(job.get("build") or "")
    # Which side the box is **on now**, as the box itself says.  A pair job leaves the machine on the other build,
    # and the next run's expectation depends on that, so it is a fact about the machine worth recording rather
    # than something the next person has to guess.
    meta["left_on"] = builds.which_side(store.load_config(), suite, parsed, host=host)
    # Which overlay the box was standing in while this bundle was produced.  Cheap to ask (one read-only ssh) and
    # it is the fact that makes two runs comparable: verdicts from `@overlay-test` and from a fresh
    # `@overlay-campaign` are not the same machine's state, and a page that never says which overlay drew them
    # invites exactly that comparison.  Asked after the bundle, so the answer describes the machine the run ran on
    # rather than the machine as it is a day later.
    machine = provisioning_record(store, host, user=user, env=env, options=options)
    meta["provisioning"] = {
        "scheme": machine.get("scheme"), "overlay": machine.get("overlay"),
        "subvol": (machine.get("root") or {}).get("subvol"),
        "subvolid": (machine.get("root") or {}).get("subvolid"),
        "tool": (machine.get("cli") or {}).get("version"), "collected": machine.get("collected"),
        **({"_unreadable": machine["_unreadable"]} if machine.get("_unreadable") else {})}
    # One identity for a run and the files filed under it.  This line used to write `versions.txt` under
    # `run_id or "unidentified"` and the record under `run_id or job["id"]`, with `Path.write_text` into a directory
    # that only `save_run` creates: on a run whose driver named no new bundle the write raised FileNotFoundError, the
    # exception left `process_job` before anything was stored, and the deploy step, the driver's output, the box's
    # version answers and its machine facts were all discarded.  Measured 2027-01-02, the campaign job that had just
    # put a candidate build on the box: its recorded reason became a Python message about a path.
    follow = queue_follow_up(store, job, meta)
    if follow:
        meta["follow_up_job"] = follow["id"]  # stored, not just returned: a pair should read as a pair on the run
    if run_id:
        store_run_and_join(store, job, meta)
        store.save_run_text(host, run_id, "versions.txt", raw)
    else:
        # A launch that produced no bundle is evidence about **this job**, not a run: minting a run directory for it
        # would put a bundle-less row in a history a reader counts in runs.  What the box did answer - its version
        # lists, its machine facts, and the driver's own words - is kept where the job page can show them.
        # (Before this, the same facts were written to a half-made run directory and then lost to the crash above.)
        store.update_job(job["id"], job_evidence={
            "steps": meta["steps"], "driver_tail": meta.get("driver_tail", ""), "versions": meta["versions"],
            "versions_raw": meta["versions_raw"], "machine": meta["machine"], "error": meta.get("error", ""),
            "link": meta["link"]})
    return meta


def join_campaign(store: Store, job: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    """Put a collected run into the campaign that asked for it, and record what that did.

    A campaign's candidate side *is* its newest collected run: `campaigns.sides` returns it, and the comparison
    table, the campaign page's candidate column and the manual-session gate all read that side.  Nothing called
    `campaigns.add_candidate` - the function was written, `choose_baseline` was wired to two routes, and the
    candidate half stayed empty.  Measured 2027-01-02: the campaign for `testing-cosmic-settings-pr2333` had six
    jobs and `candidate_runs: 0`, and the eleven runs already in that box's store all carry `campaign: None`, so the
    collect path that records which campaign asked never handed the run to the campaign.  `compare_runs` can only
    answer "both sides need a bundle with a manifest", and `manual.recordable` can only answer "this campaign has no
    run on that side yet" - which is how the manual-session feature came to look untested rather than unreachable.

    The baseline is deliberately not filled here.  Which run is the baseline is a person's choice on the campaign
    page - `choose_baseline` refuses a run measured against a different checklist revision for exactly that reason -
    and having the hub take "whichever run arrived first with `side=baseline`" would make that choice for them.

    The answer goes into the run's meta as `campaign_join`, so the run page says whether it joined and, if not, why:
    a run that arrived and joined nothing is otherwise indistinguishable from a run that was never asked for.
    """
    from hub import campaigns

    ident = str(job.get("campaign") or "")
    side = str(job.get("build") or "")
    run_id = str(meta.get("run_id") or "")
    if not ident:
        return {"joined": False, "reason": "this run was not asked for by a campaign"}
    if not run_id:
        return {"joined": False, "reason": "there is no bundle here to join it to"}
    if side == "baseline":
        return {"joined": False,
                "reason": "a baseline run is chosen on the campaign page; the hub does not pick which run is the "
                          "baseline",
                "next": f"/campaigns/{ident}"}
    outcome = campaigns.add_candidate(store, ident, host=str(job.get("host") or ""), run_id=run_id)
    if not outcome.get("ok"):
        return {"joined": False, "campaign": ident, "reason": str(outcome.get("reason") or "")}
    return {"joined": True, "campaign": ident, "side": "candidate", "run_id": run_id,
            "candidates": len((outcome.get("campaign") or {}).get("candidate_runs") or [])}


def recovered_build(job: dict[str, Any], store: Store, *, options: list[str] | None = None,
                    evidence: tuple[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The build claim for a run collected after the worker died, judged from the evidence the recovery pulled.

    The normal path asks the box what it is running *before* the suite starts, so the verdict is a preflight.  A
    recovered run has no preflight: the run is over and the box is asked afterwards.  That difference is recorded here
    rather than smoothed over - `measured` says `after the run`, and the sentence says what that can and cannot
    support.  It can support "this box reports this version now, and the same package answers with the candidate
    pinned higher"; it cannot support "the suite ran on that version", because nothing in the bundle says so.  A run
    whose build answer was gathered after the fact therefore must not become one side of a comparison on the strength
    of this verdict alone, and `campaigns.choose_baseline` reads the same field.

    The expectation is the job's own - a campaign's resolved version when it has one - so the recovered run is judged
    against the sentence the campaign showed before it ran, not against a Settings declaration that may have changed
    since.
    """
    answer = build_check(store, str(job.get("host") or ""), str(job.get("suite") or ""),
                         str(job.get("build") or ""), user=str(job.get("user") or "system76"),
                         options=options, expected=dict(job.get("expected") or {}),
                         expected_from=str(job.get("expected_from") or ""), evidence=evidence)
    answer["measured"] = "after the run, when the bundle was recovered"
    answer["note"] = (str(answer.get("note") or "") + " | this build answer was read after the run finished: it says "
                                                     "what the box reports now, not what the suite ran on").strip()
    return answer


def store_run_and_join(store: Store, job: dict[str, Any], meta: dict[str, Any]):
    """Save the run's record, let it join the campaign that asked for it, then save it again with that answer.

    The order is the entire function.  `campaigns.add_candidate` asks the **store** what the run is (`run_brief` reads
    `meta.json`), so a run that has not been saved yet reads as testing no suite at all and is refused with
    "that run tested no suite, and this campaign is about cosmic-settings" - a sentence that is not true of it.

    That was the first version of this fix, and every pin in `tests/test_campaign_join.py` passed: the fixture saved
    the run record before calling the join, so the pins were answering about a record the path never builds.  It is
    the same blind spot as the missing caller this change is about, one level down, and it is why the pins below drive
    the ordering rather than only the rule.
    """
    directory = store.save_run(str(job.get("host") or ""), str(meta.get("run_id") or ""), meta)
    meta["campaign_join"] = join_campaign(store, job, meta)
    store.save_run(str(job.get("host") or ""), str(meta.get("run_id") or ""), meta)
    return directory


def recover_run(store: Store, job: dict[str, Any], *, repo: Path | None = None) -> dict[str, Any]:
    """Collect the run a dead worker left on the box, and attach it to the job.

    The hub can be restarted (I restarted mine, deploying a fix, 2026-12-28) while a job is mid-flight.  The
    startup reconcile then marks that job `abandoned` - correctly, because the hub stopped knowing about it - but
    the **suite it launched is still running on the box**, detached, and will write its bundle there.  Losing the
    evidence because the collector restarted is a hub failure, not a lab one, so the hub is given a way back:
    the box's own pointer names the bundle, and the job's `pointer_before` proves whether that bundle is the one
    this job launched or one that was there already.

    It refuses rather than guesses.  An empty pointer, or a pointer still naming the pre-launch run, means this
    job produced nothing to collect - and that is written down instead of a bundle from another run being filed
    under this job's name.

    `repo` is the hub's own checkout, and it is optional only because a caller that has no tree (a test, a repair
    run from elsewhere) should still be able to recover evidence.  Without it the recovered run says plainly that
    its checklist revision is unknown, which is what makes a campaign refuse it as a baseline instead of accepting
    an unattributed comparison.
    """
    target = f"{job.get('user') or 'system76'}@{job['host']}"
    link = choose_link(store.load_config(), target)
    options = link["options"]
    read = remote_value("cat ~/.local/share/gui-testing/last-run 2>/dev/null", target, options=options)
    if read["rc"] != 0:
        return {"ok": False, "note": f"cannot read the box's pointer (rc={read['rc']}): {read['error'][:200]}"}
    pointer = read["value"]
    if not pointer:
        return {"ok": False, "note": "the box's pointer is empty: no bundle has been launched since it was read"}
    named = RUN_ID_SHAPE.search(pointer)
    if not named:
        # The pointer is a file on the box.  Whatever is in it has to look like a run id before it is used to
        # name a directory in the store - otherwise a stray word, or a value written by a different harness
        # version, becomes a "run" that no bundle supports.
        return {"ok": False, "note": f"the pointer does not name a run: {pointer[:80]!r}"}
    if pointer == job.get("pointer_before"):
        return {"ok": False, "note": f"the pointer still names the run that was there before this job "
                                     f"({pointer}); this job launched no bundle, so there is nothing to recover"}
    run_id = named.group(1)
    dest = store.run_dir(job["host"], run_id) / "bundle"
    dest.mkdir(parents=True, exist_ok=True)
    pull = run_command(["rsync", "-a", "-c", "--info=stats1", "-e", rsync_transport(options),
                        f"{target}:gui-testing/artifacts/{run_id}/", str(dest) + "/"], timeout=1800)
    log_name = job.get("run_name") or run_id
    log_pull = run_command(["rsync", "-a", "-c", "-e", rsync_transport(options),
                            f"{target}:logs/{log_name}.log", str(dest) + "/run.log"], timeout=300)
    manifest = store.read_manifest(job["host"], run_id)
    # Same rule as the normal collect: a run record asks about its own suite's packages, so a recovered
    # cosmic-settings run does not arrive carrying a system76-power block it never claimed.
    from hub import builds
    packages = builds.collect_packages(str(job.get("suite") or ""))
    raw, parsed = version_evidence(job["host"], job.get("user") or "system76", packages=packages, options=options)
    meta = {"run_id": run_id, "host": job["host"], "suite": job.get("suite"), "started": None,
            "finished": None, "submitted_by_job": job["id"], "recovered": True,
            "steps": [{"step": "recover", "rc": pull["rc"], "tail": pull["output"][-500:]},
                      {"step": "log", "rc": log_pull["rc"], "tail": log_pull["output"][-200:]}],
            "versions": parsed, "versions_raw": raw,
            "versions_command": version_evidence_text(packages) if packages else version_evidence_text(),
            "run_status": (manifest or {}).get("status", "unknown"),
            "summary": (manifest or {}).get("summary") or {}}
    # The build claim, judged from the answer this recovery already pulled.  A recovered run used to arrive with
    # version evidence and no verdict, so the campaign page could see which version the run was *asked* to be about
    # and not whether the box agreed.
    if job.get("suite"):
        meta["build"] = recovered_build(job, store, options=options, evidence=(raw, parsed))
    # The two facts a recovered run used to arrive without.  The checklist revision is what makes its verdicts a
    # claim against a document rather than a rumour, and the campaign tie is what makes the run visible to the page
    # that asked for it.  Neither is invented when unknown: `_checklist_record` says when there is no checklists
    # directory, and a job with no campaign records nothing rather than guessing one.
    meta["checklist"] = _checklist_record(repo) if repo else {"digest": "", "suites": {},
                                                              "note": "the hub did not say which tree it recovered "
                                                                      "this from, so the checklist revision is not "
                                                                      "known"}
    if job.get("campaign"):
        meta["campaign"] = str(job["campaign"])
        meta["campaign_side"] = str(job.get("build") or "")
    store_run_and_join(store, job, meta)
    store.update_job(job["id"], state="recovered", run_id=run_id,
                     note=f"collected after the worker died: bundle {run_id} from the box's pointer")
    return {"ok": True, "run_id": run_id,
            "note": f"collected {run_id} ({meta['run_status']}) from {target}; the pointer is the box's own "
                    f"record of the last bundle it launched"}

