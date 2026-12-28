"""The submit side: deploy, arm, launch, wait, collect.  The hub does not invent a second mechanism for
this - it drives the same scripts a person drives by hand, and records what they said.

`lab-run.sh` already solves the hard parts (deploy, offline self-tests, arm, detached launch, and reading
**that run's** bundle from the pointer it wrote rather than from `ls -1dt`).  The worker's job is to feed it a
submitted target, capture its output, and pull the bundle back into the store.  Where the scripts hardcode the
lab password, the hub supplies it through `GUI_TESTING_SSH_PASSWORD` so a submitted password is used for the
run it was submitted for, then dropped from the job record.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from hub.store import Store, parse_apt_policy, version_evidence_text

RUN_ID_RE = re.compile(r"artifacts/(\d{8}T\d{6}Z-[0-9a-f]{6,12})")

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

    meta: dict[str, Any] = {
        "run_id": None, "host": host, "suite": suite, "selection": tests or None,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "finished": None,
        "submitted_by_job": job["id"], "steps": [], "versions": {}, "versions_raw": "",
        "versions_command": version_evidence_text(), "run_status": "unknown",
    }

    deploy = run_command(["bash", "scripts/deploy.sh", target], env=env, timeout=900)
    meta["steps"].append({"step": "deploy", "rc": deploy["rc"], "tail": deploy["output"][-800:]})
    if deploy["rc"] not in (0, 10):  # deploy.sh's busy refusal is rc 10: recorded, and the run still proceeds
        meta["error"] = "deploy failed"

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


def start_manual_evidence(store: Store, repo: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """Registration evidence: the version block and a witness snapshot, taken when the session starts."""
    raw, parsed = version_evidence(entry["box"], entry.get("user") or "system76")
    return store.update_manual(
        entry["id"],
        versions=parsed, versions_raw=raw, versions_command=version_evidence_text(),
        witnesses=witness_snapshot(entry["box"], entry.get("user") or "system76"),
        evidence_run=f"manual-{entry['id']}",
    )
