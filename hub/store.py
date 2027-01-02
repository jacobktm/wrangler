"""The hub's store: what a run leaves behind, and what the hub is allowed to claim about it.

Design rule carried from the harness: **the bundle is the record**.  Every status the hub shows comes from a
collected `manifest.json`, never from a guess, and a run whose bundle is missing or partial says so in words.
A hub that prints "passed" for something it never saw would be worse than no hub at all, because it would be
the first thing someone believed.

Layout (all under one root, so the whole thing is one rsync/backup):

    <root>/runs/<host>/<run_id>/bundle/     the collected bundle (items/, manifest.json, test_report.txt)
    <root>/runs/<host>/<run_id>/meta.json   how the run was asked for, and the version evidence
    <root>/runs/<host>/<run_id>/versions.txt  `apt-cache policy` output, verbatim
    <root>/jobs/<job_id>.json               submitted work, queued through done
    <root>/campaigns/<id>.json              one pull request: its two sides, its runs, its activity
    <root>/machines/<host>.json             what a box said the machine is (model, product, OS)
    <root>/provisioning/<host>.json         how a box is put together (overlay, subvolume, tool)
    <root>/registry/<host>.json             a box a person added: address, user, state, setup log - no password
    <root>/manual/<entry_id>.json           manually-driven checklist items, with their evidence
    <root>/runs/<host>/<run_id>/manual/<session_id>/session.json   one manual session on one side
    <root>/runs/<host>/<run_id>/manual/<session_id>/capture-*.log  what was captured while a person checked
    <root>/resources/                       files boxes pull (probe noises and friends)

Version evidence is not decoration.  On this OS the package version carries the source commit
(`1.12.0~1795559883~24.04~33991c1`), so "which build produced this verdict" is answerable from the store alone.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from hub import vocabulary as words

#: The rule the item index was built with, stamped into `runs/items.json` and checked on every read.
#:
#: The index is a cache, and its freshness check compares directory mtimes - which notices a new run, but not a
#: **change in what an entry means**.  Version 1 defaulted a run with no recorded build to the candidate side, so
#: `/coverage` counted an unverified observation as a claim about the build under test.  Version 2 records the side
#: as it was answered (possibly empty) and files a verdict on a side only when `build_verdict == "matched"`.  Without
#: this marker, a store upgraded across that change would keep answering from entries the old rule wrote, and the
#: overclaim would outlive the fix that removed it.
INDEX_RULE = 2

#: Packages whose version identifies the thing under test.  The hub records these for every run and every
#: manual registration; a reviewer can always ask "which cosmic-settings commit produced this row".
VERSION_PACKAGES = (
    "cosmic-settings",
    "cosmic-settings-daemon",
    "cosmic-panel",
    "cosmic-comp",
    "cosmic-launcher",
    "cosmic-applets",
    "cosmic-bg",
    "system76-power",
)

#: The lab's own address space.  Submitting is the one hub action that touches a machine, so it is bounded:
#: a hub on a shared network must not become a way to ssh somewhere arbitrary.
ALLOWED_HOST_PATTERNS = (
    re.compile(r"^10\.17\.\d+\.\d+$"),
    re.compile(r"^(lab|system76|pi)[-\w]*\.(local|lan)$"),
)

STATUS_ORDER = ("passed", "failed", "skipped", "unknown", "not_run", "deselected")


def hub_root(default: str | None = None) -> Path:
    """Where the store lives: `GUI_TESTING_HUB_ROOT`, else `~/hub/store`."""
    return Path(os.environ.get("GUI_TESTING_HUB_ROOT") or default or (Path.home() / "hub" / "store")).expanduser()


class Store:
    #: Headings in the box's own result report whose entries are `nodeid` + an indented reason line.
    _REPORT_SECTIONS = ("failures", "errors")

    #: `  [FAILED] added.sound_output_volume.value:   <- tests/x.py::test_a, tests/y.py::test_b` - the only place
    #: the report says which test function produced the item the manifest recorded.
    _EVIDENCE_LINE = re.compile(r"^\[(?P<status>[A-Z_]+)\]\s+(?P<item>[\w.]+)\s*:?\s*(?:<-\s*(?P<tests>.*))?$")

    def __init__(self, root: Path | str | None = None):
        self.root = Path(root) if root else hub_root()
        (self.root / "runs").mkdir(parents=True, exist_ok=True)
        (self.root / "jobs").mkdir(parents=True, exist_ok=True)
        (self.root / "manual").mkdir(parents=True, exist_ok=True)
        (self.root / "resources").mkdir(parents=True, exist_ok=True)

    # ---------- runs ----------

    def run_dir(self, host: str, run_id: str) -> Path:
        return self.root / "runs" / _slug(host) / _slug(run_id)

    def save_run(self, host: str, run_id: str, meta: dict[str, Any]) -> Path:
        directory = self.run_dir(host, run_id)
        directory.mkdir(parents=True, exist_ok=True)
        _write_json(directory / "meta.json", meta)
        return directory

    def save_run_text(self, host: str, run_id: str, filename: str, text: str) -> Path:
        """A verbatim text file **inside** the directory a run's record lives in, made if it is not there yet.

        Measured 2027-01-02 on a campaign job whose driver named no new bundle: the worker wrote `versions.txt` with
        `Path.write_text` before anything had made the run directory, the call raised `FileNotFoundError`, the
        exception left `process_job`, and everything that run had gathered - the deploy step, the driver's streaming
        output, the box's version answers, its machine facts - was thrown away.  The job's error became
        `FileNotFoundError: [Errno 2] No such file or directory: '…/runs/10.17.90.120/unidentified/versions.txt'`,
        which describes the hub's file handling and not the lab.
        """
        directory = self.run_dir(host, run_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / filename
        path.write_text(text, encoding="utf-8")
        return path

    def read_meta(self, host: str, run_id: str) -> dict[str, Any]:
        return _read_json(self.run_dir(host, run_id) / "meta.json")

    def read_manifest(self, host: str, run_id: str) -> dict[str, Any] | None:
        """The bundle's own manifest, if the bundle made it into the store.

        `None` is a state, not a crash: a run whose collection failed has no manifest, and the pages say
        "no bundle" rather than treating that as an empty run.
        """
        for candidate in (self.run_dir(host, run_id) / "bundle" / "manifest.json",
                          self.run_dir(host, run_id) / "manifest.json"):
            if candidate.is_file():
                return _read_json(candidate)
        return None

    def read_report(self, host: str, run_id: str) -> dict[str, Any]:
        """pytest's own result report, read out of the log the box wrote.

        The bundle's manifest records a **status and never a reason**: `added.sound_output_volume` is `failed`
        with an empty summary.  That is how a harness crash and a control that did not work come to look
        identical - and on 2026-12-29 (run `20261229T042757Z-686942`) they were identical on the page while the
        log said `TypeError: int() argument must be a string, a bytes-like object or a real number, not 'dict'`,
        which is a fault of ours, not of the slider.  So the reason is read from the collected log and joined to
        the item ids the manifest recorded: the same file a person would open, with nothing inferred.

        Returns `{"reasons": {nodeid: text}, "items": {item_id: [nodeid, …]}, "note": str | None}`.  A missing
        or unreadable log is a note, never an empty answer presented as a clean one.
        """
        log = self.run_dir(host, run_id) / "bundle" / "run.log"
        if not log.is_file():
            return {"reasons": {}, "items": {}, "note": "no run.log was collected for this run"}
        try:
            text = log.read_text(errors="replace")
        except OSError as error:
            return {"reasons": {}, "items": {}, "note": f"run.log could not be read: {error}"}

        reasons: dict[str, str] = {}
        items: dict[str, list[str]] = {}
        section, last = "", ""
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            heading = stripped.lower().rstrip(":")
            if heading in self._REPORT_SECTIONS:
                section, last = heading, ""
                continue
            if heading == "workflow item evidence":
                section, last = "workflow item evidence", ""
                continue
            if not line[:1].isspace() and stripped.endswith(":") and len(stripped) <= 44:
                # An unindented heading ends the section: `Pytest results:`, and the next thing the report
                # prints.  A section that never ended would swallow the rest of the log and file its lines as
                # reasons.
                section, last = "", ""
                continue
            if section in ("failures", "errors"):
                if "::" in stripped:
                    last = stripped.split()[0]
                    reasons.setdefault(last, "")
                elif last:
                    reasons[last] = (reasons[last] + " " + stripped).strip()[:400]
            elif section == "workflow item evidence":
                match = self._EVIDENCE_LINE.match(stripped)
                if match:
                    nodeids = [part.strip() for part in (match.group("tests") or "").split(",") if part.strip()]
                    bucket = items.setdefault(match.group("item"), [])
                    bucket.extend(node for node in nodeids if node not in bucket)
        return {"reasons": reasons, "items": items, "note": None}

    def runs(self, host: str | None = None) -> list[dict[str, Any]]:
        """Every stored run, newest first, each with its meta and (if present) manifest summary merged in."""
        out: list[dict[str, Any]] = []
        hosts = [self.root / "runs" / _slug(host)] if host else sorted((self.root / "runs").iterdir())
        for host_dir in hosts:
            if not host_dir.is_dir():
                continue
            for run_dir in sorted(host_dir.iterdir(), reverse=True):
                meta_path = run_dir / "meta.json"
                if not run_dir.is_dir() or not meta_path.is_file():
                    continue
                meta = _read_json(meta_path)
                manifest = self.read_manifest(meta.get("host", host_dir.name), run_dir.name)
                if manifest:
                    meta["run_status"] = manifest.get("status")
                    meta["summary"] = manifest.get("summary") or {}
                    meta["items"] = len(manifest.get("tests") or [])
                    # Verdicts counted per checklist item, as the manifest's own item entries say them.  This is a
                    # second vocabulary next to `summary`: a manifest groups pytest tests under checklist items, so
                    # "13 tests passed" and "14 items recorded" are both true of one run and answer different
                    # questions.  Read here, where the manifest is already open, rather than re-reading it per page.
                    per_item: dict[str, int] = {}
                    for test in manifest.get("tests") or []:
                        key = str(test.get("status") or "unknown")
                        per_item[key] = per_item.get(key, 0) + 1
                    meta["item_statuses"] = per_item
                    meta["has_bundle"] = True
                else:
                    meta["run_status"] = meta.get("run_status") or "unknown"
                    meta["has_bundle"] = False
                meta.setdefault("run_id", run_dir.name)
                out.append(meta)
        out.sort(key=lambda m: str(m.get("started") or ""), reverse=True)
        return out

    # ---------- the item index: an item's history across every run ----------
    #
    # Why an index at all.  This store is a database of verdicts, and the question a reviewer actually asks is
    # "has this item ever failed, and what did it look like when it did".  Answering that by opening every
    # manifest on every page view is fine for ten runs and unreasonable for a thousand, so the index is built once
    # and kept honest the same way everything else here is: it is rebuilt whenever a bundle on disk is newer than
    # the index, which means a run that exists can never be missing from an answer.

    def item_index(self) -> dict[str, list[dict[str, Any]]]:
        """`{item name: [verdicts, newest first]}` over every bundle in the store."""
        cached = self._read_item_index()
        if cached is not None and not self._index_stale(cached):
            return cached
        return self.reindex_items()

    def reindex_items(self) -> dict[str, list[dict[str, Any]]]:
        index: dict[str, list[dict[str, Any]]] = {}
        for meta in self.runs():
            host = str(meta.get("host") or "unknown")
            run_id = str(meta.get("run_id") or "")
            manifest = self.read_manifest(host, run_id)
            if not manifest:
                continue
            for test in manifest.get("tests") or []:
                name = str(test.get("id") or "")
                if not name:
                    continue
                evidence = test.get("evidence") or []
                paths = [str(entry.get("path")) for entry in evidence
                         if isinstance(entry, dict) and entry.get("path")]
                index.setdefault(name, []).append({
                    "run_id": run_id, "host": host,
                    # The A/B side this verdict belongs to, and whether that claim was ever verified.  No default:
                    # a run collected before the hub recorded builds, or one whose build check said `not declared`
                    # or `unverifiable`, is **not** a claim about the candidate build, and filing it there would
                    # turn a single unverified observation into a side of a comparison.
                    "build": str(((meta.get("build") or {}).get("side")) or ""),
                    "build_verdict": str(((meta.get("build") or {}).get("verdict")) or ""),
                    "suite": str(meta.get("suite") or ""),
                    "started": manifest.get("created") or meta.get("started"),
                    "verdict": test.get("status") or "unknown",
                    "summary": str(test.get("summary") or ""),
                    "paths": paths, "has_evidence": bool(paths),
                    # The harness files a bundle's evidence under `items/<item id>/`, so the folder is a link
                    # even for an item whose manifest lists no evidence entries - the folder may still exist.
                    "folder": f"items/{name}",
                })
        for entries in index.values():
            entries.sort(key=lambda entry: str(entry.get("started") or ""), reverse=True)
        _write_json(self.root / "runs" / "items.json", {"indexed": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                                        "rule": INDEX_RULE, "items": index})
        return index

    def item_history(self, name: str, *, host: str | None = None,
                     limit: int | None = None) -> list[dict[str, Any]]:
        entries = self.item_index().get(name, [])
        if host:
            entries = [entry for entry in entries if entry.get("host") == host]
        return entries[:limit] if limit else entries

    def item_names(self) -> list[str]:
        """Every item name the store has a verdict for - the vocabulary a search can be run against."""
        return sorted(self.item_index())

    def item_totals(self) -> dict[str, Any]:
        """How big the store is, so a page can say what it counted rather than implying it knows more."""
        index = self.item_index()
        return {"items": len(index), "verdicts": sum(len(entries) for entries in index.values()),
                "runs": len(self.runs())}

    def _read_item_index(self) -> dict[str, list[dict[str, Any]]] | None:
        path = self.root / "runs" / "items.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict) or data.get("rule") != INDEX_RULE:
            # An index written under a different meaning of an entry.  mtimes cannot see this - nothing about the
            # bundles changed, only our rules for reading them - so the cache is dropped and rebuilt from the
            # bundles, which are still the record.
            return None
        items = data.get("items")
        if not isinstance(items, dict):
            return None
        self._index_stamp = str(data.get("indexed") or "")
        return items

    def _index_stale(self, index: dict[str, list[dict[str, Any]]]) -> bool:
        """True when any bundle on disk post-dates the index.

        Directory mtimes, not file contents: a bundle whose manifest has just been written updates its directory,
        so this notices exactly the event that would make an answer wrong - a run that is now known, or a run
        whose verdict has just landed.
        """
        stamp = getattr(self, "_index_stamp", "")
        if not stamp:
            return True
        try:
            indexed = time.mktime(time.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z"))
        except ValueError:
            return True
        runs_dir = self.root / "runs"
        if not runs_dir.is_dir():
            return False
        newest = runs_dir.stat().st_mtime
        for host_dir in runs_dir.iterdir():
            if not host_dir.is_dir():
                continue
            for run_dir in host_dir.iterdir():
                if run_dir.is_dir() and run_dir.stat().st_mtime > indexed:
                    return True
        return newest > indexed

    # ---------- the boxes this hub is configured for ----------
    #
    # The run rows say what a box has *done*.  This says what the hub *believes about the machine*: the address it
    # dials, the user it dials as, how the hub authenticates, and where setup got to.  It exists because the redesign
    # asked that a box a person added is visible before it has ever reported - a lab box that is configured but
    # silent is a fact worth seeing, and under the old rule it simply was not a row.
    #
    # No password lives here, ever: the form uses it once to install the hub's key and the hub authenticates by key
    # afterwards.  The record carries which key file the hub installed from, not a key.

    def box_path(self, host: str) -> Path:
        return self.root / "registry" / f"{_slug(host)}.json"

    def save_box(self, record: dict[str, Any]) -> Path:
        path = self.box_path(str(record["host"]))
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, record)
        return path

    def box(self, host: str) -> dict[str, Any]:
        """What the hub believes about one configured box, or `{}` when nobody has added it."""
        path = self.box_path(host)
        return _read_json(path) if path.is_file() else {}

    def all_boxes(self) -> dict[str, dict[str, Any]]:
        """Every box a person has added, by address.  A box that has only ever reported a run is not here."""
        return {path.stem: _read_json(path) for path in sorted((self.root / "registry").glob("*.json"))}

    def boxes(self) -> list[dict[str, Any]]:
        """One row per box: the configured ones and the ones that have reported, with the counts from the runs.

        The union is deliberate.  A box the hub added but could not reach has to appear, or the page hides exactly the
        failures the person needs to act on; a box that has reported but was never added (a run collected by hand)
        also appears, because pretending it does not exist would lose verdicts that are in this store.  A configured
        box with no runs reports `runs: 0` and keeps its state, which is the difference between "silent" and "absent".
        """
        by_host: dict[str, dict[str, Any]] = {}
        provisioning = self.all_provisioning()
        identities = self.all_machines()
        registry = self.all_boxes()
        for host, configured in registry.items():
            by_host[host] = {"host": host, "runs": 0, "last": None,
                             "last_status": None, "passed": 0, "failed": 0,
                             "skipped": 0, "unknown": 0,
                             "configured": True, "state": str(configured.get("state") or ""),
                             "user": str(configured.get("user") or ""), "added": configured.get("added") or "",
                             "failure": configured.get("failure") or None}
        for meta in self.runs():
            host = str(meta.get("host") or "unknown")
            row = by_host.setdefault(host, {"host": host, "runs": 0, "last": None,
                                            "last_status": None, "passed": 0, "failed": 0,
                                            "skipped": 0, "unknown": 0,
                                            "configured": False, "state": "", "user": "", "added": "",
                                            "failure": None})
            row["runs"] += 1
            if row["last"] is None or str(meta.get("started") or "") > str(row["last"]):
                row["last"] = meta.get("started")
                row["last_status"] = meta.get("run_status")
            summary = meta.get("summary") or {}
            for key in ("passed", "failed", "skipped", "unknown"):
                row[key] += int(summary.get(key) or 0)
        for host, row in by_host.items():
            record = provisioning.get(host) or {}
            identity = identities.get(host) or {}
            configured = registry.get(host) or {}
            row["model"] = identity.get("model") or ""
            row["product"] = identity.get("product") or ""
            row["os"] = identity.get("os") or ""
            row["machine_collected"] = identity.get("collected") or ""
            # A row that came from an older store's box list rather than from a person, and where that came from.  The
            # listing already distinguishes "configured" from "reported"; this says how a configured row got there, which
            # matters when the row was not written by anyone (issue #5).
            row["migrated"] = configured.get("migrated") or {}
            row["overlay"] = record.get("overlay") or ""
            row["scheme"] = record.get("scheme") or ""
            row["provisioning_collected"] = record.get("collected") or ""
            row["last_attempt"] = configured.get("last_attempt") or ""
            row["setup_log"] = configured.get("setup_log") or ""
            # `state` stays empty for a box that has reported but was never added.  It gets no glossary state,
            # because none of the five is true of it: the hub knows this machine exists because evidence arrived
            # from it, not because somebody set it up, and the page says that in a note rather than inventing a word.
        return sorted(by_host.values(), key=lambda row: (str(row.get("model") or ""), str(row["host"])))

    # ---------- a box's provisioning state ----------
    #
    # Separate from the run rows on purpose: "how is this machine put together" is a fact about the machine, not
    # about a run, and it is collected by asking the box (its `immutable` CLI, its mount, its kernel command
    # line).  The record carries the time it was asked, because a lab box's overlay can change underneath the hub
    # - that is the whole point of a reprovision - and an undated machine fact is a claim.

    def provisioning_path(self, host: str) -> Path:
        return self.root / "provisioning" / f"{_slug(host)}.json"

    def save_provisioning(self, host: str, record: dict[str, Any]) -> Path:
        path = self.provisioning_path(host)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, record)
        return path

    def provisioning(self, host: str) -> dict[str, Any]:
        """What the box last said about its own provisioning, or `{}` when it has never been asked."""
        path = self.provisioning_path(host)
        return _read_json(path) if path.is_file() else {}

    def all_provisioning(self) -> dict[str, dict[str, Any]]:
        return {path.stem: _read_json(path) for path in sorted((self.root / "provisioning").glob("*.json"))}

    # ---------- which machine a box is ----------
    #
    # The provisioning record answers *how a box is put together* - overlay, mounts, verbs.  This answers *which
    # box it is*: model code, product name, vendor, OS.  Its own file for the same reasons: it is a fact about the
    # machine rather than a run, it is collected by asking the box, and it carries the time it was asked.  There is
    # deliberately no table of expected machines - lab boxes get replaced, and a registry that outlives the machine
    # it describes becomes the hub's own stale fact.

    def machine_path(self, host: str) -> Path:
        return self.root / "machines" / f"{_slug(host)}.json"

    def save_machine(self, host: str, record: dict[str, Any]) -> Path:
        path = self.machine_path(host)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, record)
        return path

    def machine(self, host: str) -> dict[str, Any]:
        """What this box last said the machine is, or `{}` when the hub has never asked."""
        path = self.machine_path(host)
        return _read_json(path) if path.is_file() else {}

    def all_machines(self) -> dict[str, dict[str, Any]]:
        return {path.stem: _read_json(path) for path in sorted((self.root / "machines").glob("*.json"))}

    # ---------- jobs ----------

    def job_exists(self, job_id: str) -> bool:
        return (self.root / "jobs" / f"{_slug(job_id)}.json").is_file()

    def next_job_id(self, base: str) -> str:
        """A job id that is not already taken, so two jobs asked for in the same second cannot overwrite each other.

        The ids are timestamped to the second, and a pair or a quick retry can produce two jobs inside one second.
        Before the id carried anything but a timestamp the collision was possible but faceless; now it reads as
        `job-…-cosmic-settings-candidate-1.12.0-93fdf5e-2`, which still says what the job is.
        """
        candidate, attempt = base, 1
        while self.job_exists(candidate):
            attempt += 1
            candidate = f"{base}-{attempt}"
        return candidate

    def create_job(self, job: dict[str, Any]) -> Path:
        job_id = job["id"]
        path = self.root / "jobs" / f"{_slug(job_id)}.json"
        _write_json(path, job)
        os.chmod(path, 0o600)  # a submitted password lives in here until the job finishes
        return path

    def job(self, job_id: str) -> dict[str, Any]:
        return _read_json(self.root / "jobs" / f"{_slug(job_id)}.json")

    def update_job(self, job_id: str, **changes: Any) -> dict[str, Any]:
        current = self.job(job_id)
        current.update(changes)
        path = self.root / "jobs" / f"{_slug(job_id)}.json"
        _write_json(path, current)
        os.chmod(path, 0o600)
        return current

    def jobs(self, state: str | None = None) -> list[dict[str, Any]]:
        out = []
        for path in sorted((self.root / "jobs").glob("*.json"), reverse=True):
            job = _read_json(path)
            if state is None or job.get("state") == state:
                job.pop("password", None)  # the list pages never show a secret
                out.append(job)
        return out

    def running_jobs(self) -> list[dict[str, Any]]:
        return [job for job in self.jobs() if job.get("state") == "running"]

    # ---------- the watcher's lines, kept as they arrive ----------
    #
    # `scripts/lab-run.sh` ends in `scripts/watch_run.sh`, which polls the box about every 30 seconds and prints
    # what each poll found: a pytest process count, the resume unit's state, whether the run's pointer has moved,
    # whether the report exists.  Those lines are the only live picture a suite in flight has, and until now the
    # hub held them in a pipe until the run ended, so a person watching the hub could not tell a suite that was
    # still working from one that had died an hour ago.  Appending each line as it arrives costs nothing on the
    # wire - the lines already exist - and makes "what is running, and how is it going" answerable.
    #
    # It stays a log of one command's own words: the hub adds no interpretation to a watcher line, and no page
    # turns one into a verdict.  A suite whose last line is old is not a suite that failed; it is a suite whose
    # watcher has not spoken recently, and the pages say that.

    def live_log(self, job_id: str) -> Path:
        """One job's streaming output, appended line by line while its command runs."""
        return self.root / "jobs" / f"{_slug(job_id)}.live.log"

    def append_live(self, job_id: str, text: str, *, keep: int = 200_000) -> None:
        """Add one line of a running command's output, keeping the file bounded.

        The cap keeps a two-hour watcher from growing without limit; the cut is written into the file as its own
        line, so a reader who scrolls to the top of the output is told the earlier part is gone rather than being
        shown a file that quietly starts mid-run.
        """
        path = self.live_log(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text if text.endswith("\n") else text + "\n")
        os.chmod(path, 0o600)  # same file mode as the job record: this lives beside a record that can hold a password
        if path.stat().st_size > keep:
            tail = path.read_text(encoding="utf-8", errors="replace")[-keep // 2:]
            path.write_text(f"… earlier lines dropped: this file keeps its last {keep // 2} bytes …\n{tail}",
                            encoding="utf-8")
            os.chmod(path, 0o600)

    def read_live(self, job_id: str, *, tail: int = 80) -> dict[str, Any]:
        """What the watcher has said about one job so far, and when it last said anything.

        `updated` is the file's own mtime, not the hub's belief about the run: "the last line arrived at 18:04:11"
        is the fact a reader uses to decide whether a run is healthy or the watcher lost the box.
        """
        path = self.live_log(job_id)
        if not path.is_file():
            return {"lines": [], "count": 0, "updated": "", "note": "this job's command has written no output yet"}
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return {"lines": lines[-tail:], "count": len(lines),
                "updated": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(path.stat().st_mtime)), "note": ""}

    def claim_next_job(self) -> dict[str, Any] | None:
        """Take the oldest queued job, **only if nothing else is running**.

        One worker, one job at a time: a lab box runs one suite at a time, and two hub workers launching into
        the same desktop is the interleaving failure the harness already refuses locally (bundles `9eb06e` /
        `9dfefd`).  The per-job lock file below stops two claims of the *same* job; it never asked whether a
        *different* job was already in flight, and the pin that states this rule caught it (2026-12-28, run on
        the lab box: `job-b stays queued while a job is running` failed, because the second claim succeeded).
        The rule has to live in the store, not in the loop's good manners.
        """
        all_jobs = self.jobs()
        if any(job.get("state") == "running" for job in all_jobs):
            return None
        queued = [job for job in sorted(all_jobs, key=lambda job: str(job.get("created") or ""))
                  if job.get("state") == "queued"]
        if not queued:
            return None
        job_id = queued[0]["id"]
        path = self.root / "jobs" / f"{_slug(job_id)}.json"
        lock = path.with_suffix(".lock")
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return None
        os.close(fd)
        try:
            return self.update_job(job_id, state="running", claimed=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        finally:
            lock.unlink(missing_ok=True)

    def reconcile_orphans(self) -> dict[str, list[str]]:
        """Account for work left `running` by a hub process that is gone.  Called once, at startup.

        The single-consumer rule above needs a way out, or a crash wedges the queue forever: a job stuck in
        `running` makes every later claim return None, and the hub looks idle while refusing all work.  This is
        honest rather than clever - the service is one unit with one worker thread, so at startup a `running`
        job was necessarily claimed by a process that no longer exists.

        It says **abandoned**, not **failed**: the hub stopped knowing about the job, which is not a claim that
        the product run failed.  The run itself may still be executing on the box, and the box's own bundle is
        the record of it - which is exactly why the note tells a person to look there instead of trusting this
        page.  The submitted password goes with it.
        """
        report: dict[str, list[str]] = {"abandoned": [], "locks": []}
        for job in self.running_jobs():
            self.update_job(job["id"], state="abandoned", finished=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            error="the hub process that claimed this job is no longer running; the suite it "
                                  "launched may still be on the box - that box's bundle is the record")
            self.drop_job_secret(job["id"])
            report["abandoned"].append(str(job.get("id")))
        # A claim lock is held only for the microseconds of a claim; a leftover one is a corpse of a killed
        # process, and leaving it would silently block that job forever.
        for lock in sorted((self.root / "jobs").glob("*.lock")):
            lock.unlink(missing_ok=True)
            report["locks"].append(lock.name)
        return report

    def drop_job_secret(self, job_id: str) -> None:
        """Forget the submitted password the moment the work is done with it."""
        current = self.job(job_id)
        current.pop("password", None)
        _write_json(self.root / "jobs" / f"{_slug(job_id)}.json", current)

    # ---------- manual registry ----------

    def create_manual(self, entry: dict[str, Any]) -> Path:
        path = self.root / "manual" / f"{_slug(entry['id'])}.json"
        _write_json(path, entry)
        return path

    def manual(self, entry_id: str) -> dict[str, Any]:
        return _read_json(self.root / "manual" / f"{_slug(entry_id)}.json")

    def update_manual(self, entry_id: str, **changes: Any) -> dict[str, Any]:
        current = self.manual(entry_id)
        current.update(changes)
        _write_json(self.root / "manual" / f"{_slug(entry_id)}.json", current)
        return current

    def record_manual(self, entry_id: str, fields: dict[str, str]) -> dict[str, Any]:
        """File the per-item fields that `/manual/<id>`'s form posts: `verdict:<item>`, `note:<item>`, ...

        The handler used to read flat `item`/`verdict` names the page never sends - saving a verdict from
        the real form stored nothing and redirected as if it had - and an empty verdict defaulted to
        "cannot tell", which is an observation nobody made.  This function is the whole rule, in one place,
        so a test can walk the form's field names through to the store without an HTTP server.  A submission
        with no item fields records nothing and **says so in its return value**: silence is not a receipt.
        """
        touched = sorted({key.split(":", 1)[1] for key in fields
                          if ":" in key and key.split(":", 1)[0] in ("verdict", "note", "evidence")})
        if not touched:
            return {"touched": [], "notice": "the submission carried no item rows "
                                             "(verdict:/note:/evidence: fields), so nothing was recorded"}
        entry = self.manual(entry_id)
        verdicts = dict(entry.get("verdicts") or {})
        notes = dict(entry.get("notes") or {})
        evidence = dict(entry.get("evidence") or {})
        for name in touched:
            if f"verdict:{name}" in fields:
                verdicts[name] = fields[f"verdict:{name}"].strip() or "not_run"
            if f"note:{name}" in fields:
                notes[name] = fields[f"note:{name}"]
            if f"evidence:{name}" in fields:
                evidence[name] = fields[f"evidence:{name}"]
        self.update_manual(entry_id, verdicts=verdicts, notes=notes, evidence=evidence,
                           recorded=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        return {"touched": touched,
                "notice": "recorded " + str(len(touched)) + " item row(s) from this submission: "
                          + ", ".join(f"{name} -> {verdicts.get(name, '(note only)')}" for name in touched)}

    def manuals(self) -> list[dict[str, Any]]:
        return sorted((_read_json(path) for path in (self.root / "manual").glob("*.json")),
                      key=lambda entry: str(entry.get("started") or ""), reverse=True)

    # ---------- manual sessions ----------
    #
    # A manual session belongs to one side of one campaign, and a side is a run.  So the session is stored under
    # that run (issue #1, section 5.4.3: "verdicts carry side and package-version attribution identical to
    # automated verdicts").  A session stored in its own silo would have to be *told* its version, box and
    # checklist revision, and a verdict whose build is a separate opinion is a verdict nobody can check.  Under the
    # run, the attribution is not a field a person filled in - it is the run's own record, the same one an
    # automated verdict is read from, and the evidence a session captures sits beside the bundle it describes.

    def session_dir(self, host: str, run_id: str, session_id: str) -> Path:
        return self.run_dir(host, run_id) / "manual" / _slug(session_id)

    def save_session(self, session: dict[str, Any]) -> Path:
        directory = self.session_dir(str(session["host"]), str(session["run_id"]), str(session["id"]))
        directory.mkdir(parents=True, exist_ok=True)
        _write_json(directory / "session.json", session)
        return directory

    def session(self, host: str, run_id: str, session_id: str) -> dict[str, Any]:
        return _read_json(self.session_dir(host, run_id, session_id) / "session.json")

    def sessions(self, host: str | None = None, run_id: str | None = None) -> list[dict[str, Any]]:
        """Every manual session this store holds, newest first.

        `host`/`run_id` narrow it to one side.  A run with no sessions answers `[]`, which is the same answer a
        run with no bundle gives: nothing was recorded, and that is a fact about the run, not an error.
        """
        found: list[dict[str, Any]] = []
        for meta in self.runs(host):
            ident = str(meta.get("run_id") or "")
            if run_id is not None and ident != str(run_id):
                continue
            directory = self.run_dir(str(meta.get("host") or ""), ident) / "manual"
            if not directory.is_dir():
                continue
            for path in directory.glob("*/session.json"):
                record = _read_json(path)
                if record.get("id"):
                    found.append(record)
        return sorted(found, key=lambda record: str(record.get("started") or ""), reverse=True)

    def find_session(self, session_id: str) -> dict[str, Any]:
        """One session by id, whichever run it is hanging off.

        Pages address a session by its own id, the same way `/runs/<id>` addresses a run, so the id has to be
        resolvable without the caller knowing the box.  A session that does not exist answers `{}` and the page
        says so.
        """
        for record in self.sessions():
            if str(record.get("id") or "") == str(session_id):
                return record
        return {}

    def save_session_capture(self, host: str, run_id: str, session_id: str, name: str, text: str) -> Path:
        """File what a session captured, beside the session record and under the run's own directory.

        The name is the hub's - built from the join key it captures for, extension included - never from anything a
        person typed, so no submitted field can put a file outside this session's directory.  The
        `/bundle/<host>/<run_id>/…` route already serves anything under a run, which is how a verdict reaches this
        file in one click.
        """
        directory = self.session_dir(host, run_id, session_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / _slug(name)
        path.write_text(text, encoding="utf-8")
        return path

    # ---------- campaigns ----------
    #
    # A campaign is the unit of work the site is organized around (issue #1): one PR, many runs over its life. It is
    # stored because it outlives any run inside it - the branch stays and the candidate's commit hash changes - and
    # because "which run is the comparison, and which are history" is a decision a person made, not something to
    # re-derive from mtimes each page load. What it stores are *references* (host + run id), versions as resolved,
    # and the checklist digest each referenced run was measured against; the evidence stays in the bundle.

    def campaign_path(self, campaign_id: str) -> Path:
        return self.root / "campaigns" / f"{_slug(campaign_id)}.json"

    def save_campaign(self, campaign: dict[str, Any]) -> Path:
        path = self.campaign_path(str(campaign["id"]))
        _write_json(path, campaign)
        return path

    def campaign(self, campaign_id: str) -> dict[str, Any]:
        return _read_json(self.campaign_path(campaign_id))

    def campaigns(self) -> list[dict[str, Any]]:
        return sorted((_read_json(path) for path in (self.root / "campaigns").glob("*.json")),
                      key=lambda record: str(record.get("created") or ""), reverse=True)

    def jobs_for(self, campaign_ident: str) -> list[dict[str, Any]]:
        """The jobs a campaign started, oldest first - which is how live state reaches the campaign page.

        Section 5.3 asks that "running, queued, waiting on box" appear on the campaign and the box, with no running
        page and no job table to consult.  The link is a field on the job record: a job started by a campaign names
        it.  Jobs started some other way (a run asked for from the box page, an older record) answer `[]`, and the
        campaign page says so rather than showing nothing and looking idle.
        """
        return [job for job in self.jobs() if str(job.get("campaign") or "") == str(campaign_ident)]

    def find_run(self, run_id: str) -> list[dict[str, Any]]:
        """Every store entry for one run id, whichever box it came from.

        The redesign addresses a run by its own id (`/runs/<id>`), and the store keys runs by box, so the address has
        to be resolved before a page can be built.  More than one answer is possible in principle - the id is a
        timestamp plus random hex - so this returns a list and the caller says which one it picked.
        """
        return [run for run in self.runs() if str(run.get("run_id") or "") == str(run_id)]

    def run_verdicts(self, host: str, run_id: str) -> dict[str, str]:
        """One bundle's verdicts as `{coverage id: verdict}`, which is all a comparison is made of.

        Read from the bundle's own manifest rather than from the item index, because a comparison names its two runs
        exactly: the index is newest-first across the whole store, and a history comparison must not pick up a newer
        run of the same test.  A bundle with no manifest answers `{}` - "no verdicts" - which is a different fact
        from "this run does not exist", and the caller says which.
        """
        manifest = self.read_manifest(host, run_id) or {}
        out: dict[str, str] = {}
        for test in manifest.get("tests") or []:
            name = str(test.get("id") or "")
            if name:
                out[name] = words.verdict_of(test.get("status"))
        return out

    # ---------- resources ----------

    def resource_dir(self) -> Path:
        return self.root / "resources"

    # ---------- settings the hub owns (see hub/config.py) ----------

    def config_path(self) -> Path:
        """`<root>/config.json`: the hub's settings document, the same shape a box's `config.json` has.

        In the store rather than next to the code because the store is the hub's mutable state: it is on the
        pooled dataset, it is in the hourly snapshots, and a settings change that a run depended on can be
        recovered after the fact.  Mode 0600 - one field is an API key.
        """
        return self.root / "config.json"

    def load_config(self) -> dict[str, Any]:
        from hub.config import load
        return load(self.config_path())

    def save_config(self, document: dict[str, Any]) -> None:
        from hub.config import save
        save(self.config_path(), document)

    def resources(self) -> list[dict[str, Any]]:
        out = []
        for path in sorted(self.resource_dir().iterdir()) if self.resource_dir().is_dir() else []:
            if path.is_file():
                out.append({"name": path.name, "bytes": path.stat().st_size,
                            "sha256": _sha256(path)})
        return out


# ---------------------------------------------------------------- version evidence


def parse_version_commit(version: str) -> str | None:
    """The source commit out of a Pop/COSMIC package version.

    `1.12.0~1795559883~24.04~33991c1` -> `33991c1`.  The suffix is the last `~`-separated field and it is a
    hex string; anything else (a plain `1.2.3`, or `1.12.0-1`) has no commit and answers None rather than
    inventing one.
    """
    if "~" not in version:
        return None
    tail = version.rsplit("~", 1)[-1].strip()
    return tail if re.fullmatch(r"[0-9a-f]{7,40}", tail) else None


def parse_apt_policy(text: str) -> dict[str, dict[str, Any]]:
    """Read the `apt-cache policy <pkg>...` output into a per-package block.

    Verbatim output is what gets archived (store/…/versions.txt); this parser only makes it indexable.  A
    package line that is absent from the output stays absent here - "we did not record it" and "it is not
    installed" are different facts and the archive keeps both readable.

    Besides `installed`, `candidate` and `commit`, each block carries `versions`: every row of the package's
    version table, with the origins beneath it.  That is what makes a **branch** usable - the same package with
    one version from the release archive and another from `http://apt.pop-os.org/staging/<branch>` - and the row
    shapes are taken from measured bytes, not assumed.  Captured on 2026-12-29 on 10.17.91.235 with apt pointed at
    a scratch lists directory (`Dir::State::lists`, `Dir::Etc::sourcelist`), which reads both archives without
    touching the box's sources or needing root:

        *** 1.12.0~1798041764~26.04~93fdf5e 1001         <- installed version, priority from the release pin
              1001 http://apt.pop-os.org/release resolute/main amd64 Packages
               100 /var/lib/dpkg/status
           1.12.0~1798469446~26.04~081599f 500           <- the branch's build, unpinned
              500 http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378 resolute/main amd64 Packages

    A table this parser does not recognise leaves `versions` empty.  Callers treat an empty list as "cannot read
    it", never as "nothing offers it", and the branch step refuses and prints the verbatim answer rather than
    installing a guess.
    """
    found: dict[str, dict[str, Any]] = {}
    current: str | None = None
    pending: dict[str, Any] | None = None
    for line in text.splitlines():
        if not line.startswith(" ") and line.rstrip().endswith(":"):
            current = line.rstrip()[:-1].strip()
            found[current] = {"installed": None, "candidate": None, "commit": None, "versions": []}
            pending = None
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith(("Installed:", "Candidate:")):
            key, _, value = stripped.partition(":")
            value = value.strip()
            if value in ("", "none", "(none)"):
                continue
            found[current][key.lower()] = value
            commit = parse_version_commit(value)
            if commit and not found[current]["commit"]:
                found[current]["commit"] = commit
            continue
        # A version row: " *** <version> <priority>" for the installed one, "     <version> <priority>" for the
        # rest.  The leading column is the only difference, so it is matched exactly rather than by stripping - and
        # note the space after `***`, which is what makes the two forms the same width.
        row = re.fullmatch(r"( \*\*\* | {5})(\S+) (\d+)", line)
        if row:
            pending = {"version": row.group(2), "priority": int(row.group(3)),
                       "installed": row.group(1).strip() == "***", "origins": []}
            found[current]["versions"].append(pending)
            continue
        # An origin row: right-aligned priority, then the archive URI and suite, or the dpkg status file.
        origin = re.fullmatch(r" +(\d+) (\S+)(.*)", line)
        if origin and pending is not None:
            uri = origin.group(2)
            rest = origin.group(3).split()
            entry: dict[str, Any] = {"priority": int(origin.group(1)), "uri": uri}
            if uri.startswith("/") or uri == "var":
                entry["origin"] = uri  # /var/lib/dpkg/status and friends: an origin, not an archive
            else:
                if rest:
                    entry["suite"] = rest[0]
                if len(rest) > 1:
                    entry["arch"] = rest[1]
            pending["origins"].append(entry)
    return found


def branch_versions(parsed: dict[str, dict[str, Any]] | None, package: str, branch: str) -> list[dict[str, Any]]:
    """The versions this box's own lists say come from a Pop staging branch.

    This is how a branch becomes a version without anybody typing one: the declaration is the branch, and the
    box's `apt-cache policy` answer says what that branch currently offers.  An empty answer is not proof that the
    branch has nothing - it usually means the source has not been added or `apt-get update` has not read it - so
    callers ask `branch_reading` for the reason instead of treating empty as absent.
    """
    block = (parsed or {}).get(package) or {}
    name = str(branch or "").strip()
    if not name:
        return []
    needle = f"staging/{name}"
    hits = []
    for entry in block.get("versions") or []:
        if any(needle in str(origin.get("uri") or "") for origin in entry.get("origins") or []):
            hits.append(entry)
    return sorted(hits, key=lambda entry: -int(entry.get("priority") or 0))


def branch_reading(parsed: dict[str, dict[str, Any]] | None, package: str, branch: str) -> dict[str, Any]:
    """What this box's policy answer says about that branch, and which archive it does mention.

    The second half matters for honesty: a job that cannot find the branch's version has to say whether the box
    listed the release archive only (the source is not configured, or its lists have not been read) or listed the
    branch and offered something else (the branch does not build this package).
    """
    hits = branch_versions(parsed, package, branch)
    block = (parsed or {}).get(package) or {}
    origins = {str(origin.get("uri") or origin.get("origin") or "")
               for entry in block.get("versions") or [] for origin in entry.get("origins") or []}
    return {"found": bool(hits), "versions": [entry["version"] for entry in hits],
            "best": hits[0]["version"] if hits else None,
            "priority": hits[0]["priority"] if hits else None,
            "origins": sorted(origins), "package": package, "branch": branch}


#: The keys `parse_branch_probe` reads, named here so `scripts/check_probe_protocol.py` can hold
#: `scripts/apt_branch.sh probe` to them.  A parser written against a protocol nobody verifies is a fiction: the
#: first draft of this parser expected `SOURCE` and `PIN` lines that the script never printed, and only a run on a
#: box showed it.
BRANCH_PROBE_KEYS = ("CODENAME", "APT-MANAGE", "VERSION", "VERBS", "ADD-TERSE", "POPDEV-SHORTCUT", "SOURCE", "PIN",
                     "INSTALLED", "CANDIDATE", "BRANCH", "BRANCH-ABSENT")


def parse_branch_probe(text: str) -> dict[str, Any]:
    """Read `scripts/apt_branch.sh probe` into a record about what this box can do about branches.

    Every key is something the box said.  A missing key means the box did not say it, which is recorded as such -
    the hub does not fill in "no apt-manage" from a blank line, because a probe that failed halfway and a box
    without the tool are different facts and only one of them is a fact about the box.
    """
    record: dict[str, Any] = {"sources": [], "pins": [], "packages": {}, "lines": text.count("\n")}
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        key, _, rest = stripped.partition(" ")
        if key == "CODENAME":
            record["codename"] = rest.strip()
        elif key == "APT-MANAGE":
            record["apt_manage"] = None if rest.strip() == "missing" else rest.strip()
        elif key == "VERSION":
            record["apt_manage_version"] = rest.strip()
        elif key == "VERBS":
            record["verbs"] = [verb for verb in rest.split() if verb]
        elif key == "ADD-TERSE":
            record["add_terse"] = rest.strip().startswith("yes")
        elif key == "POPDEV-SHORTCUT":
            record["popdev_shortcut"] = None if "not in" in rest else (rest.strip() or None)
        elif key == "SOURCE":
            if rest.strip() != "none":
                path, _, uri = rest.partition(" uri=")
                record["sources"].append({"file": path.strip(), "uri": uri.strip()})
        elif key == "PIN":
            if rest.strip() != "none":
                path, _, body = rest.partition(" ")
                record["pins"].append({"file": path.strip(), "text": body.strip()})
        elif key in ("INSTALLED", "CANDIDATE"):
            package, _, version = rest.partition(" ")
            record["packages"].setdefault(package.strip(), {})[key.lower()] = version.strip()
        elif key == "BRANCH":
            branch, _, tail = rest.partition(" ")
            code = tail.rsplit("http=", 1)[-1].strip() if "http=" in tail else ""
            record["branch"] = branch.strip()
            record["branch_published"] = code == "200" if code else None
            record["branch_http"] = code or None
        elif key == "BRANCH-ABSENT":
            record["branch_absent"] = rest.strip()
    return record


def version_evidence_text(packages: tuple[str, ...] = VERSION_PACKAGES) -> str:
    """The command a person would type, recorded here so the store and the shell agree."""
    return f"apt-cache policy {' '.join(packages)}"


# ---------------------------------------------------------------- the machine itself
#
# Asked on 2026-12-30 what a run row should lead with, the answer was "the machine type like bonw16 or oryp14",
# not the address.  Both lab boxes call themselves `pop-os` (measured: `hostname` on 10.17.90.120 and
# 10.17.91.235 is the same word), so the address is the only thing that tells them apart today - and an address
# says nothing about which machine a verdict came off.  The model code is what a reviewer reads.
#
# Every path below is world-readable on this lab's boxes, measured 2026-12-30 on both: `product_version` is
# `bonw16` and `oryp14` with no password and no sudo.  That is deliberate.  A machine fact the hub can only get by
# prompting for a password is a machine fact the hub will not have during a run, and a field that is usually empty
# is a field that gets guessed.

#: What to ask a box for the machine it is.  Recorded with the answer so the two agree.
MACHINE_FACTS_COMMAND = (
    'echo "model=$(cat /sys/class/dmi/id/product_version 2>/dev/null)"; '
    'echo "product=$(cat /sys/class/dmi/id/product_name 2>/dev/null)"; '
    'echo "vendor=$(cat /sys/class/dmi/id/sys_vendor 2>/dev/null)"; '
    'echo "hostname=$(hostname 2>/dev/null)"; '
    'echo "os=$(. /etc/os-release 2>/dev/null && echo "$PRETTY_NAME $VERSION_CODENAME")"'
)

#: The fields `MACHINE_FACTS_COMMAND` asks for, in the order a reader sees them.
MACHINE_KEYS = ("model", "product", "vendor", "hostname", "os")


def parse_machine_facts(text: str) -> dict[str, Any]:
    """A box's answer to :data:`MACHINE_FACTS_COMMAND`, as fields.

    Only the fields the box actually answered are in the result.  `/sys/class/dmi/id` is root-only on some
    firmware, and a box that will not answer comes back without `model` - the page then says the box did not
    say, which is a different fact from a box that is not a System76 machine, and a different fact again from a
    model inferred from an address, which is not a fact at all.
    """
    facts: dict[str, Any] = {}
    for line in str(text or "").splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        if key in MACHINE_KEYS and value.strip():
            facts[key] = value.strip()
    return facts


# ---------------------------------------------------------------- helpers


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip())
    return cleaned or "unnamed"


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # a reader never sees half a file


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as error:
        return {"_unreadable": str(error), "_path": str(path)}


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()[:16]


def host_allowed(host: str) -> bool:
    """The submit gate.  Exact lab shapes only: a hub that will ssh to anything is a liability."""
    return any(pattern.fullmatch(host.strip()) for pattern in ALLOWED_HOST_PATTERNS)
