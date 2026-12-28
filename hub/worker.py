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
import subprocess
import time
from pathlib import Path
from typing import Any

from hub.store import Store, parse_apt_policy, version_evidence_text

RUN_ID_RE = re.compile(r"artifacts/(\d{8}T\d{6}Z-[0-9a-f]{6,12})")

#: A run id on its own: `<8 digits>T<6 digits>Z-<hex>`, which is what `harness/artifacts` names a bundle.
#: Used to check the box's pointer before its contents are allowed to name a directory in the store.
RUN_ID_SHAPE = re.compile(r"(\d{8}T\d{6}Z-[0-9a-f]{6,12})")

SSH_OPTIONS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=25", "-o", "StrictHostKeyChecking=accept-new"]


def run_command(argv: list[str], *, env: dict[str, str] | None = None, timeout: int = 3600) -> dict[str, Any]:
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
        output = (done.stdout or "") + (("\n" + done.stderr) if done.stderr else "")
        return {"argv": argv, "rc": done.returncode, "output": output, "started": started,
                "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    except subprocess.TimeoutExpired:
        return {"argv": argv, "rc": 124, "output": f"timed out after {timeout}s",
                "started": started, "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}


def version_evidence(host: str, user: str) -> tuple[str, dict[str, Any]]:
    """The version block, from the box, verbatim plus parsed.

    `apt-cache policy` is what the owner asked for as the model, and on this OS its `Installed:` line embeds
    the source commit (`1.12.0~1795559883~24.04~33991c1`), so this single command answers "which build produced
    these verdicts" without a second system.
    """
    command = version_evidence_text()
    done = run_command(["ssh", *SSH_OPTIONS, f"{user}@{host}", command], timeout=120)
    return done["output"], parse_apt_policy(done["output"])


def witness_snapshot(host: str, user: str) -> dict[str, str]:
    """A handful of system answers for a manual session: cheap, read-only, and the same kind of witness the
    automated items use.  A manual finding recorded against these is a finding against a described machine."""
    queries = {
        "kernel": "uname -r",
        "desktop": "echo $XDG_CURRENT_DESKTOP",
        "compositor_running": "pgrep -c cosmic-comp || echo 0",
        "session_type": "loginctl show-user $(whoami) -p Display -p Type --value 2>/dev/null | tr '\\n' ' '",
        "outputs": "wlr-randr 2>/dev/null | grep -c -- '--pos' || echo 0",
        "audio_sinks": "pactl list short sinks 2>/dev/null | wc -l",
        "bluetooth_devices": "bluetoothctl devices 2>/dev/null | wc -l",
        "date": "date -Is",
    }
    script = "; ".join(f"echo '## {name}'; {command}" for name, command in queries.items())
    done = run_command(["ssh", *SSH_OPTIONS, f"{user}@{host}", script], timeout=120)
    answers: dict[str, str] = {}
    current = None
    for line in done["output"].splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            answers[current] = ""
        elif current:
            answers[current] = (answers[current] + " " + line).strip()
    return answers


def ssh_push(target: str, remote_path: str, payload: str, *, env: dict[str, str] | None = None,
             attempts: int = 3, read_only: bool = False) -> dict[str, Any]:
    """One ssh transfer of a document, with bounded retries, because the failure mode here is transient.

    Measured 2026-12-28: `kex_exchange_identification: read: Connection reset by peer` from the hub to a lab box
    that every other command was reaching happily a second later - sshd shedding a new connection under load.
    One such hiccup should not decide that a suite ran under settings the hub did not deliver, so the attempt is
    retried with a wait, and the number of attempts is part of the record either way: the retry is not allowed to
    turn a real, persistent failure into a success-shaped one.
    """
    from hub import config as hubconfig

    last: dict[str, Any] = {"rc": 255, "stdout": "", "error": "no attempt made"}
    for attempt in range(1, attempts + 1):
        if read_only:
            argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=25",
                    "-o", "StrictHostKeyChecking=accept-new", target, f"cat {remote_path} 2>/dev/null || true"]
            done = subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)
        else:
            argv = hubconfig.push_argv(target, remote_path)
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
                 env: dict[str, str] | None = None) -> dict[str, Any]:
    """Read **one value** from a box, keeping stdout and stderr apart.

    `run_command` deliberately merges the two, because there its output is evidence to be kept verbatim.  For a
    value that is going to be *parsed*, merging is wrong: measured 2026-12-28, a failed ssh printed
    `Permission denied (publickey,password).` and that string was taken for the pointer's contents - a recovery
    that then "collected" a bundle named `Permission denied (publickey,password).` and called the job recovered.
    A value read must fail on a failed read, which needs the two streams separated.
    """
    argv = ["ssh", *SSH_OPTIONS, target, command]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"value": "", "rc": 124, "error": f"timed out after {timeout}s"}
    return {"value": (done.stdout or "").strip(), "rc": done.returncode,
            "error": ((done.stderr or "").strip() or (done.stdout or "").strip())}


def push_dut_config(target: str, document: dict[str, Any], *,
                    remote_path: str = "gui-testing/config.json",
                    env: dict[str, str] | None = None) -> dict[str, Any]:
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
    """
    from hub import config as hubconfig

    document = {key: value for key, value in document.items() if key != "_unreadable"}
    summary = hubconfig.summary(document) if document else {}
    if not document:
        return {"pushed": False, "ok": False, "sha256": None, "settings": summary,
                "note": "no settings saved on the hub: the box's own config.json was left as it was"}
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    read = ssh_push(target, "gui-testing/config.json", "", read_only=True)
    try:
        box_document = json.loads(read["stdout"]) if read["stdout"].strip() else {}
    except ValueError:
        # A box whose config.json will not parse is a box whose next run will fail in the vision client with a
        # message about JSON.  Replacing it is the fix, and the run record says that is what happened.
        box_document = {}
    if not isinstance(box_document, dict):
        box_document = {}
    merged = hubconfig.merge_config(document, box_document)
    kept = hubconfig.box_only_sections(document, box_document)
    done = ssh_push(target, remote_path, json.dumps(merged, indent=2, sort_keys=True))
    record = {"pushed": done["rc"] == 0, "ok": done["rc"] == 0,
              "sha256": hubconfig.document_sha256(merged), "hub_sha256": hubconfig.document_sha256(document),
              "settings": summary, "rc": done["rc"], "attempts": done.get("attempt"),
              "read_rc": read["rc"], "box_sections_kept": kept, "started": started,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    if done["rc"] == 0:
        record["note"] = (f"pushed to {target}:{remote_path} (0600 on the box"
                          + (f", after {done['attempt']} attempt(s)" if done.get("attempt", 1) > 1 else "")
                          + ")"
                          + (f"; kept the box's own sections: {kept}" if kept else ""))
    else:
        record["note"] = (f"push failed rc={done['rc']} after {done.get('attempt')} attempt(s): this run ran "
                          f"under the BOX's own config.json, not the hub's; {done['error'][:300]}")
    return record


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

    # Recorded before the launch, because it is the only way an interrupted hub can tell the run this job
    # started from whatever ran there before.  `~/.local/share/gui-testing/last-run` is the box's own record of
    # the last bundle it launched - the same pointer lab-run.sh's watcher trusts - and the run name is the log
    # file this launch will write.
    pointer_before = remote_value("cat ~/.local/share/gui-testing/last-run 2>/dev/null", target,
                                  env=env)["value"]
    store.update_job(job["id"], run_name=run_name, pointer_before=pointer_before or None)

    meta: dict[str, Any] = {
        "run_id": None, "host": host, "suite": suite, "selection": tests or None,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None,
        "submitted_by_job": job["id"], "steps": [], "versions": {}, "versions_raw": "",
        "versions_command": version_evidence_text(), "run_status": "unknown", "dut_config": {},
    }

    deploy = run_command(["bash", "scripts/deploy.sh", target], env=env, timeout=900)
    meta["steps"].append({"step": "deploy", "rc": deploy["rc"], "tail": deploy["output"][-800:]})
    if deploy["rc"] not in (0, 10):  # deploy.sh's busy refusal is rc 10: recorded, and the run still proceeds
        meta["error"] = "deploy failed"

    # Settings the box cannot know about its own test rig, delivered before the suite starts, and recorded
    # either way: a verdict about a slider that had to be found by a vision model means nothing unless the run
    # also says which model was asked.
    meta["dut_config"] = push_dut_config(target, store.load_config(), env=env)

    driver = run_command(["bash", "scripts/lab-run.sh", target, run_name, tests], env=env, timeout=7200)
    meta["steps"].append({"step": "driver", "rc": driver["rc"], "tail": driver["output"][-1500:]})
    meta["driver_tail"] = driver["output"][-4000:]
    found = RUN_ID_RE.findall(driver["output"])
    run_id = found[-1] if found else None
    meta["run_id"] = run_id
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    if run_id:
        dest = store.run_dir(host, run_id) / "bundle"
        dest.mkdir(parents=True, exist_ok=True)
        pull = run_command(["rsync", "-a", "-c", "--info=stats1",
                            f"{target}:gui-testing/artifacts/{run_id}/", str(dest) + "/"],
                           env=env, timeout=1800)
        meta["steps"].append({"step": "collect", "rc": pull["rc"], "tail": pull["output"][-500:]})
        log = run_command(["rsync", "-a", "-c", f"{target}:logs/{run_name}.log", str(dest) + "/run.log"],
                          env=env, timeout=300)
        meta["steps"].append({"step": "log", "rc": log["rc"], "tail": log["output"][-200:]})
        manifest = store.read_manifest(host, run_id)
        meta["run_status"] = (manifest or {}).get("status", "unknown")
        meta["summary"] = (manifest or {}).get("summary") or {}

    raw, parsed = version_evidence(host, user)
    meta["versions_raw"], meta["versions"] = raw, parsed
    (store.run_dir(host, run_id or "unidentified") / "versions.txt").write_text(raw, encoding="utf-8")

    store.save_run(host, run_id or f"job-{job['id']}", meta)
    return meta


def recover_run(store: Store, job: dict[str, Any]) -> dict[str, Any]:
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
    """
    target = f"{job.get('user') or 'system76'}@{job['host']}"
    read = remote_value("cat ~/.local/share/gui-testing/last-run 2>/dev/null", target)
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
    pull = run_command(["rsync", "-a", "-c", "--info=stats1",
                        f"{target}:gui-testing/artifacts/{run_id}/", str(dest) + "/"], timeout=1800)
    log_name = job.get("run_name") or run_id
    log_pull = run_command(["rsync", "-a", "-c", f"{target}:logs/{log_name}.log", str(dest) + "/run.log"],
                           timeout=300)
    manifest = store.read_manifest(job["host"], run_id)
    raw, parsed = version_evidence(job["host"], job.get("user") or "system76")
    meta = {"run_id": run_id, "host": job["host"], "suite": job.get("suite"), "started": None,
            "finished": None, "submitted_by_job": job["id"], "recovered": True,
            "steps": [{"step": "recover", "rc": pull["rc"], "tail": pull["output"][-500:]},
                      {"step": "log", "rc": log_pull["rc"], "tail": log_pull["output"][-200:]}],
            "versions": parsed, "versions_raw": raw, "versions_command": version_evidence_text(),
            "run_status": (manifest or {}).get("status", "unknown"),
            "summary": (manifest or {}).get("summary") or {}}
    store.save_run(job["host"], run_id, meta)
    store.update_job(job["id"], state="recovered", run_id=run_id,
                     note=f"collected after the worker died: bundle {run_id} from the box's pointer")
    return {"ok": True, "run_id": run_id,
            "note": f"collected {run_id} ({meta['run_status']}) from {target}; the pointer is the box's own "
                    f"record of the last bundle it launched"}


def start_manual_evidence(store: Store, repo: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """Registration evidence: the version block and a witness snapshot, taken when the session starts."""
    raw, parsed = version_evidence(entry["box"], entry.get("user") or "system76")
    return store.update_manual(
        entry["id"],
        versions=parsed, versions_raw=raw, versions_command=version_evidence_text(),
        witnesses=witness_snapshot(entry["box"], entry.get("user") or "system76"),
        evidence_run=f"manual-{entry['id']}",
    )
