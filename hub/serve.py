"""The hub process: pages, submissions, resources, and the worker that turns a submission into a collected run.

    python3 -m hub.serve --repo ~/gui-testing --port 8080        # serve (and work the queue)
    python3 -m hub.cli collect <user@host> <run_id>              # pull one run done by lab-run.sh by hand
    python3 -m hub.cli seed-resources                            # copy repo assets/ into the store's resources

The worker runs **one job at a time**.  That is not a throughput choice: a lab box has one desktop, and two
suites in one desktop interleave windows and evidence (measured on 2026-12-27 with two launches I started
myself - bundles 9eb06e/9dfefd - where each run closed the other's settings window and one cleanup reboot
killed the other mid-collection).  The hub must not be able to do that to a box by itself.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from hub import builds
from hub import boxes as box_records
from hub import campaigns
from hub import config as hubconfig
from hub import manual as sessions
from hub import render
from hub import vocabulary as words
from hub.theme import esc
from hub.store import Store, host_allowed
from hub import worker
from hub.worker import process_job, push_dut_config, recover_run

#: Where this hub's archive reads can be pointed at something other than the vendor: `hub.archives.GETTER`, which the
#: offline pins replace.  It is not a knob here on purpose - the seam belongs to the module that owns fetching, so a
#: resolve reached from any path honours it.


class Hub:
    def __init__(self, repo: Path, store: Store):
        self.repo = repo
        self.store = store
        self.working = False
        #: How this hub executes a command.  `None` means `hub.worker.run_command`, which is what a live hub does.
        #: It is a seam rather than a feature: adding a box is three ssh round trips and a harness deploy, and the
        #: pins over that flow have to answer like a box without dialling one - a pin that dialled a lab machine
        #: would be a product test in disguise, and this project does not run those on the hub's own workstation.
        self.run_command = None


def _one(query: dict[str, list[str]], key: str) -> str:
    """One query-string value, or an empty string.  A page that filtered on `None` would filter on the text
    'None', which is the kind of mistake that survives into a lab report."""
    return (query.get(key) or [""])[0].strip()


def _form(handler: BaseHTTPRequestHandler) -> dict[str, str]:
    length = int(handler.headers.get("Content-Length") or 0)
    raw = handler.rfile.read(length).decode("utf-8", "replace") if length else ""
    fields = {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}
    if not fields and raw.lstrip().startswith("{"):
        try:
            fields = {key: str(value) for key, value in json.loads(raw).items()}
        except json.JSONDecodeError:
            pass
    return fields


class Handler(BaseHTTPRequestHandler):
    hub: Hub

    # ---------- plumbing ----------

    def log_message(self, fmt, *args):  # quieter, and every line names the store it is serving
        print(f"[hub] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, status: int, body: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _page(self, html: str) -> None:
        self._send(200, html.encode("utf-8"))

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    # ---------- GET ----------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        store = self.hub.store
        if not parts:
            # The old front door.  A redirect rather than a second copy of the same state: the campaigns home is the
            # hub's front door now, and a bookmark and a nav link must not end up rendering two different dashboards.
            self._redirect("/campaigns")
        elif parts[0] == "campaigns" and len(parts) == 1:
            self._page(render.campaigns_home(store, checklists=self.hub.repo / "checklists"))
        elif parts[0] == "campaigns" and len(parts) == 3 and parts[2] == "checklist.md":
            # One campaign's export: the same comparison table its page shows, as markdown a reviewer can paste into
            # a pull request.  Text, not chrome, for the same reason the other exports are text.  A campaign with no
            # checklist here goes back to its page, which says which of the two it is.
            markdown = render.campaign_export_markdown(store, parts[1], self.hub.repo / "checklists")
            if markdown is None:
                self._page(render.campaign_page(store, parts[1], checklists=self.hub.repo / "checklists"))
            else:
                self._send(200, markdown.encode("utf-8"), "text/markdown; charset=utf-8")
        elif parts[0] == "campaigns" and len(parts) == 3 and parts[2] == "compare":
            # The same table, with one older run put back on the candidate side.  Criterion 10: a fix has to be shown
            # against the run that found the problem, and the only honest way to do that is to render the campaign's
            # own comparison machinery with a substituted side - not to build a second comparison for the link.
            self._page(render.campaign_page(store, parts[1], checklists=self.hub.repo / "checklists",
                                            against=_one(parse_qs(parsed.query), "run")))
        elif parts == ["campaigns", "new"]:
            # The create flow is the campaigns home's form: the button and the bookmark land on the form itself
            # rather than on a second copy of it, and the fragment is how a browser is told "this control, here".
            self._redirect("/campaigns#create-campaign")
        elif parts[0] == "campaigns" and len(parts) == 2:
            self._page(render.campaign_page(store, parts[1], checklists=self.hub.repo / "checklists"))
        elif parts[0] == "glossary":
            self._page(render.glossary_page())
        elif parts[0] == "runs" and len(parts) == 2:
            # A run addressed by its own id, which is how a campaign and a comparison refer to it.  The store keys runs
            # by box, so the id is resolved first, and the box it ran on is named on the page rather than in the URL.
            found = store.find_run(parts[1])
            if found:
                self._page(render.run(store, str(found[0].get("host") or ""), parts[1]))
            else:
                self._page(render.page("run not found",
                                       "<p>No run with that id is in this store. "
                                       '<a href="/history">Every run</a> lists what is.</a></p>'))
        elif parts[0] in ("checklist", "checklists") and len(parts) == 1:
            self._page(render.checklist_page(store, checklists=self.hub.repo / "checklists"))
        elif parts[0] in ("checklist", "checklists") and len(parts) == 2:
            self._page(render.checklist_page(store, checklists=self.hub.repo / "checklists", suite=parts[1]))
        elif parts[0] in ("checklist", "checklists") and len(parts) == 3:
            self._page(render.checklist_item(store, parts[1], parts[2], checklists=self.hub.repo / "checklists"))
        elif parts[0] == "coverage":
            # Section 8: the coverage page's decisions live on the checklists, and its A/B matrix is the comparison
            # on a campaign page.  A redirect keeps an old bookmark arriving at the rule rather than at nothing.
            self._redirect("/checklists")
        elif parts[0] == "export":
            # The export is an action on a campaign (`/campaigns/<id>/checklist.md`), not a page in the nav; the
            # store-wide suite export it replaces mixed two runs without a campaign deciding which two.
            self._redirect("/campaigns")
        elif parts[0] == "box" and len(parts) == 2:
            self._page(render.box(store, parts[1]))
        elif parts[0] == "run" and len(parts) == 4 and parts[3] == "checklist.md":
            # One bundle's own QA export: the contract, marked from this bundle's verdicts alone, with every line it
            # did not settle left unchecked and the reason beside it.  Text rather than a page for the same reason
            # `/export/<suite>.md` is text - a reviewer wants the checklist, not chrome around it.  A bundle that
            # names no suite, or a manifest that cannot be read, goes back to the run page, which says which.
            markdown = render.run_report_markdown(store, parts[1], parts[2],
                                                  checklists=self.hub.repo / "checklists")
            if markdown is None:
                self._page(render.run(store, parts[1], parts[2]))
            else:
                self._send(200, markdown.encode("utf-8"), "text/markdown; charset=utf-8")
        elif parts[0] == "run" and len(parts) == 3:
            self._page(render.run(store, parts[1], parts[2]))
        elif parts[0] == "jobs":
            # The queue page is retired: a job belongs to a campaign (its Activity) or to a box (its requests), and
            # the recover control - the one action the old page offered - travels with the rows to those pages.
            # The POST `/jobs/<id>/recover` stays: an action is not a page.  A bookmark for a job still in the store
            # lands on the page that now holds it, rather than on a generic one.
            wanted = parts[1] if len(parts) > 1 else ""
            known = next((job for job in store.jobs() if str(job.get("id") or "") == wanted), None)
            if known and str(known.get("campaign") or ""):
                self._redirect(f"/campaigns/{known['campaign']}")
            elif known and known.get("host"):
                self._redirect(f"/box/{known['host']}")
            else:
                self._redirect("/campaigns")
        elif parts[0] == "start" and len(parts) == 1:
            # Section 8: starting a run is the create-campaign flow.  The switch page only asked for a run, and the
            # asking now happens beside the campaign the run will belong to; the queue endpoint behind it (`POST
            # /submit`) is retired too, because a job attached to no campaign can never join a comparison.
            self._redirect("/campaigns#create-campaign")
        elif parts[0] == "manual" and len(parts) == 1:
            self._redirect("/history")
        elif parts[0] == "manual" and len(parts) == 2:
            self._redirect(f"/history/manual/{parts[1]}")
        elif parts[0] == "resources" and len(parts) == 1:
            self._redirect("/settings")
        elif parts[0] == "running":
            # Live state is on the campaign that started the job and on the box it is running on; the home page
            # says when something is in flight that belongs to no campaign.
            self._redirect("/campaigns")
        elif parts[0] == "history" and len(parts) == 3 and parts[1] == "manual":
            # Legacy manual entries are history: readable, never an input surface.  New observations are recorded
            # by a session inside a campaign (`/sessions/<id>`), where the side's run supplies the attribution.
            self._page(render.manual_entry(store, parts[2]))
        elif parts[0] == "history":
            query = parse_qs(parsed.query)
            self._page(render.history(store, query=_one(query, "query"), host=_one(query, "host"),
                                      verdict=_one(query, "verdict"), campaign=_one(query, "campaign")))
        elif parts[0] == "items" or parts[0] == "item":
            # Section 8: an item's evidence lives under the run that recorded it.  The cross-run listing went, and
            # the run pages, the box pages and the comparison rows now carry the same verdicts one click from
            # their bundles.
            self._redirect("/history")
        elif parts[0] == "compare" and len(parts) == 1:
            query = parse_qs(parsed.query)
            self._page(render.compare_page(store, baseline=_one(query, "baseline"),
                                           candidate=_one(query, "candidate"),
                                           checklists=self.hub.repo / "checklists"))
        elif parts[0] == "sessions" and len(parts) == 2:
            self._page(render.session_page(store, parts[1], checklists=self.hub.repo / "checklists"))
        elif parts[0] == "boxes" and len(parts) == 1:
            self._page(render.boxes(store, checklists=self.hub.repo / "checklists"))
        elif parts[0] == "settings" and len(parts) == 1:
            query = parse_qs(parsed.query)
            self._page(render.config_page(store, store.load_config(),
                                          saved=bool(query.get("saved")), editing=_one(query, "host")))
        elif parts[0] == "config" and len(parts) == 1:
            # The old name for this page.  A redirect, not a second copy: a bookmark and a link must not end up
            # rendering two different settings forms.
            self._redirect("/settings")
        elif parts[0] == "config.json":
            document = store.load_config()
            self._send(200, (json.dumps(hubconfig.redact(document), indent=2, sort_keys=True) + "\n").encode(),
                       "application/json; charset=utf-8")
        elif parts[0] == "resources" and len(parts) == 2:
            self._serve_file(store.resource_dir() / parts[1], store.resource_dir())
        elif parts[0] == "bundle" and len(parts) >= 3:
            root = store.run_dir(parts[1], parts[2])
            target = root.joinpath(*parts[3:]) if len(parts) > 3 else root
            self._serve_bundle(root, target, parts)
        else:
            self._send(404, render.page("not found", "<p>no such page</p>").encode())

    def _serve_file(self, path: Path, within: Path) -> None:
        within = within.resolve()
        resolved = path.resolve()
        if not resolved.is_file() or not str(resolved).startswith(str(within) + "/"):
            self._send(404, b"not found")
            return
        ctype = ("text/plain; charset=utf-8" if resolved.suffix in
                 (".txt", ".json", ".log", ".csv", ".md") else "application/octet-stream")
        self._send(200, resolved.read_bytes(), ctype)

    def _serve_bundle(self, root: Path, target: Path, parts: list[str]) -> None:
        """Files inside one collected bundle, with a listing for each directory - the chain from a verdict
        to a frame is links all the way down, and nothing outside this run's directory is reachable."""
        root, target = root.resolve(), target.resolve()
        if not str(target).startswith(str(root)):
            self._send(404, b"outside the bundle")
            return
        if target.is_dir():
            names = sorted(p.name + ("/" if p.is_dir() else "") for p in target.iterdir())
            base = "/".join(["", *parts[:3], *[p for p in parts[3:]]]).rstrip("/")
            self._page(render.directory_listing(target.name, base, names))
        elif target.is_file():
            self._serve_file(target, root)
        else:
            self._send(404, b"no such file in this bundle")

    # ---------- POST ----------

    def do_POST(self) -> None:
        parts = [unquote(part) for part in urlparse(self.path).path.split("/") if part]
        store, fields = self.hub.store, _form(self)
        if parts == ["submit"]:
            # Section 8 folds "start a run" into the campaign flow, so this endpoint has no form pointing at it any
            # more.  Leaving it live would keep a second, invisible way to ask for a run - a job that belongs to no
            # campaign and so can never join a comparison - which is the thing criterion 6's single obvious request
            # and the campaign record exist to prevent.  A stale bookmark or script gets the reason, not silence.
            self._send(410, render.page(
                "asking for a run has moved",
                "<div class='banner'>A run is asked for from a <b>campaign page</b>: choose the side, the box and "
                "the selection there, and the job is recorded against that campaign so its verdicts can join the "
                "comparison.  A campaign is created from <a href=/campaigns>Create campaign</a>.</div>").encode())
        elif parts == ["campaigns", "new"]:
            self._campaign_new(fields)
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "start":
            self._campaign_start(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "baseline":
            self._campaign_baseline(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "re-read":
            self._campaign_reread(parts[1])
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "clear-failure":
            self._campaign_clear_failure(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "backfill-failures":
            self._campaign_backfill_failures(parts[1])
        elif len(parts) == 3 and parts[0] == "campaigns" and parts[2] == "manual":
            self._session_start(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "sessions" and parts[2] == "record":
            self._session_record(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "sessions" and parts[2] == "capture":
            self._session_capture(parts[1], fields)
        elif len(parts) == 3 and parts[0] == "sessions" and parts[2] == "end":
            self._session_end(parts[1])
        elif parts == ["boxes", "add"]:
            self._box_add(fields)
        elif len(parts) == 3 and parts[0] == "boxes" and parts[2] == "retry":
            self._box_retry(parts[1], fields)
        elif parts[0] == "manual":
            # The write surface for free-standing manual entries is retired.  An entry attached to no campaign side
            # cannot carry build attribution, and section 8 keeps the entries that already exist as readable
            # history - a form that could add more of them is the defect the migration is closing.
            self._send(410, render.page(
                "manual recording has moved",
                "<div class='banner'>Manual observations are recorded in a <b>manual session</b> started from a "
                "campaign page, on the side you are standing at: the record then inherits that side's box, package "
                "version and checklist revision.  Entries recorded the old way are still readable under "
                '<a href="/history">History</a>, marked unattributed.</div>').encode())
        elif len(parts) == 3 and parts[0] == "jobs" and parts[2] == "recover":
            self._job_recover(parts[1])
        elif len(parts) == 3 and parts[0] == "box" and parts[2] == "reprovision":
            self._box_reprovision(parts[1], fields)
        elif parts == ["config"]:
            self._settings_defaults(fields)
        elif parts == ["settings"]:
            self._settings_defaults(fields)
        elif parts == ["settings", "host"]:
            self._settings_host(fields)
        elif parts == ["settings", "host", "remove"]:
            self._settings_host_remove(fields)
        elif parts == ["settings", "hub"]:
            self._settings_hub(fields)
        else:
            self._send(404, b"no such action")

    def _job_recover(self, job_id: str) -> None:
        """Ask the box what this job launched, and bring it back.

        Run in a thread: collecting a bundle is an rsync over a LAN, and a page that blocks for minutes looks
        like a dead hub.  The job says `recovering` while it happens, so the state is visible rather than
        implied.
        """
        job = self.hub.store.job(job_id)
        if job.get("_unreadable"):
            self._send(404, b"no such job")
            return
        if not job.get("run_name"):
            self._send(409, render.page(
                "nothing to recover", "<div class='banner'>This job never reached the launch step, so the box has "
                                      "nothing of this job's to collect.  Anything there belongs to another "
                                      "run.</div>").encode())
            return
        self.hub.store.update_job(job_id, state="recovering")
        threading.Thread(target=self._recover_and_record, args=(job_id,), daemon=True).start()
        # The box's page carries this job's row - state, reason and the recover control itself - so that is where
        # someone is taken after pulling the trigger, and the row says `recovering` while the thread works.
        self._redirect(f"/box/{job.get('host') or ''}")

    def _recover_and_record(self, job_id: str) -> None:
        job = self.hub.store.job(job_id)
        try:
            outcome = recover_run(self.hub.store, job, repo=self.hub.repo)
            if not outcome.get("ok"):
                self.hub.store.update_job(job_id, state="recover failed", note=outcome.get("note"))
        except Exception as error:  # a failed recovery says so on the page; it never vanishes into a thread
            self.hub.store.update_job(job_id, state="recover failed", note=f"{type(error).__name__}: {error}")

    def _settings_defaults(self, fields: dict[str, str]) -> None:
        """Save the universal defaults.  All-or-nothing, and never over a file it could not read.

        The unreadable case matters more here than anywhere: an unreadable `config.json` (a truncated write, a
        pool that came back wrong) reads as `{}` to the rest of the code, and saving over it would turn "we
        cannot read the settings" into "nothing is configured" - the second is the lie.
        """
        current = self.hub.store.load_config()
        if current.get("_unreadable"):
            self._send(400, render.page(
                "not saved", "<div class=banner>The settings file could not be read, and nothing was written. "
                             "Saving over an unreadable config file would replace 'we cannot read this' with "
                             "'nothing is configured', and a box would then be told the wrong thing.</div>"
                             f"<pre>{esc(str(current['_unreadable']))}</pre>").encode())
            return
        document, errors = hubconfig.save_defaults(current, fields)
        if errors:
            self._send(400, render.config_page(self.hub.store, current, errors=errors).encode())
            return
        self.hub.store.save_config(document)
        self._redirect("/settings?saved=1")

    def _settings_host(self, fields: dict[str, str]) -> None:
        """Save one box's overrides, or open the form for a box that has none yet.

        "Add a box" posts only a host name: that renders the form with the defaults pre-filled, so a person sees
        what the box already inherits before typing anything.  Saving what comes back writes only the
        differences, which is what keeps a later defaults change meaningful.
        """
        host = (fields.get("host") or "").strip()
        current = self.hub.store.load_config()
        if current.get("_unreadable"):
            self._send(400, render.page("not saved", "<div class=banner>The settings file could not be read, "
                                                     "and nothing was written.</div>").encode())
            return
        if not any(key for key in fields if not key.startswith(("host", "clear:"))):
            if not hubconfig.HOST_SHAPE_RE.match(host):
                self._send(400, render.config_page(self.hub.store, current,
                                                   errors=[f"{host!r} is not a usable host name or address"]).encode())
                return
            self._redirect(f"/settings?host={quote(host)}")
            return
        document, errors = hubconfig.validate_host(current, host, fields)
        if errors:
            self._send(400, render.config_page(self.hub.store, current, errors=errors, editing=host).encode())
            return
        self.hub.store.save_config(document)
        self._redirect(f"/settings?host={quote(host)}&saved=1")

    def _settings_host_remove(self, fields: dict[str, str]) -> None:
        """Stop overriding one box.  Its runs keep their recorded settings; only the future changes."""
        host = (fields.get("host") or "").strip()
        current = self.hub.store.load_config()
        document, errors = hubconfig.remove_host(current, host)
        if errors:
            self._send(400, render.config_page(self.hub.store, current, errors=errors, editing=host).encode())
            return
        self.hub.store.save_config(document)
        self._redirect("/settings?saved=1")

    def _settings_hub(self, fields: dict[str, str]) -> None:
        """Save the hub's own link settings, which are never delivered to a box."""
        current = self.hub.store.load_config()
        if current.get("_unreadable"):
            self._send(400, render.page("not saved", "<div class=banner>The settings file could not be read, "
                                                     "and nothing was written.</div>").encode())
            return
        document, errors = hubconfig.save_hub(current, fields)
        if errors:
            self._send(400, render.config_page(self.hub.store, current, errors=errors).encode())
            return
        self.hub.store.save_config(document)
        self._redirect("/settings?saved=1")

    def _box_reprovision(self, host: str, fields: dict[str, str]) -> None:
        """Queue the box's own freshen verbs.  Refused here if the hub has never been told the box can do it.

        Nothing is decided about the *verbs* in this handler - the box's deployed planner does that when the job
        runs, reading the box's own `immutable --help`.  What the handler decides is whether to accept the request
        at all: the address has to be a lab box, the hub has to be idle (a reprovision reboots the machine the next
        run would have used), the plan has to be one the hub names, and the stored provisioning record has to say
        this box offered the action.  A box the hub has never asked is a box it will not reboot.
        """
        if not host_allowed(host):
            self._send(400, render.page("refused", "<div class='banner'>That address is not a lab box, so the hub "
                                                   "will not change its machine state.</div>").encode())
            return
        if self.hub.working or any(job.get("state") in ("queued", "running") for job in self.hub.store.jobs()):
            self._send(409, render.page("busy", "<div class='banner'>A job is already queued or running, and a "
                                                "reprovision reboots the box.  Wait for the job to finish, or the "
                                                "two actions will fight over the same machine.</div>").encode())
            return
        plan_kind = (fields.get("plan") or "").strip()
        overlay = (fields.get("overlay") or "").strip()
        if plan_kind not in render.PROVISION_PLAN_KINDS:
            self._send(400, render.page(
                "refused", f"<div class='banner'>{plan_kind!r} is not a plan the hub names. The plans are "
                           f"{', '.join(render.PROVISION_PLAN_KINDS)}; the box decides what each one can "
                           "legally do.</div>").encode())
            return
        record = self.hub.store.provisioning(host)
        if not record or record.get("_unreadable") or not (record.get("reprovision") or {}).get("possible"):
            why = ((record or {}).get("_unreadable")
                   or "; ".join((record.get("reprovision") or {}).get("reasons") or ["the hub has never asked "
                                                                                    "this box how it is "
                                                                                    "provisioned"]))
            self._send(409, render.page(
                "not offered", f"<div class='banner'>The hub will not reprovision {host}: {why}</div>").encode())
            return
        job = {"id": f"job-{time.strftime('%Y%m%dT%H%M%SZ')}", "state": "queued", "kind": "reprovision",
               "host": host, "user": (fields.get("user") or "system76").strip(), "plan": plan_kind,
               "overlay": overlay, "source": (fields.get("source") or "").strip(),
               "confirm": fields.get("confirm") or "",
               "password": fields.get("password") or "",
               "note": f"reprovision {plan_kind}: overlay {overlay or '(unnamed)'} - this reboots the box",
               "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "created_epoch": int(time.time())}
        # The identifier says which machine change this is, not just when it was asked for.
        job["id"] = self.hub.store.next_job_id(f"{job['id']}-{builds.job_slug(self.hub.store.load_config(), job)}")
        self.hub.store.create_job(job)
        self._redirect(f"/box/{host}")

    def _enqueue(self, fields: dict[str, str], *, campaign: str = "") -> dict[str, Any] | None:
        """Make a job record and put it in the queue - one shape for every way a run gets asked for.

        `campaign` is recorded when a campaign asked for the run, which is what lets the campaign's page show this run
        as live state instead of waiting for the bundle to land.  Every page now asks through a campaign, so an empty
        `campaign` means a job that arrived through no page at all - a script, or a request left over from before the
        campaign record existed.  The campaigns home counts those out loud rather than hiding them.
        """
        host = (fields.get("host") or "").strip()
        if not host_allowed(host):
            self._send(400, render.page(
                "refused", f"<div class='banner'>host {host!r} is not in the lab range.  The hub only submits "
                           "to lab addresses - a machine that will ssh anywhere on request is a liability, not "
                           "a convenience.</div>").encode())
            return
        if self.hub.working or any(job.get("state") in ("queued", "running") for job in self.hub.store.jobs()):
            self._send(409, render.page("busy", "<div class='banner'>A job is already queued or running.  "
                                                "One suite per box, and the hub does not know which box you "
                                                "mean until it is free.</div>").encode())
            return
        job = {"state": "queued",
               "host": host, "user": (fields.get("user") or "system76").strip(),
               # Which side of the A/B pair this run is a claim about, settled at submission so a job sitting in
               # the queue means the same thing when it starts as when it was asked for.
               "build": builds.side_of({"build": fields.get("build")}),
               # A pair job runs one side and queues the other as a second job; the switch tick is what lets the
               # hub move the box between them.  Both are settled here, so a job in the queue means the same thing
               # when it starts as when it was asked for.
               "pair": "other-side" if (fields.get("pair") or "").strip() == "both" else "",
               "switch_build": (fields.get("switch_build") or "").strip() in ("1", "on", "yes", "true"),
               "password": fields.get("password") or "", "suite": fields.get("suite") or "cosmic-settings",
               "tests": fields.get("tests") or "", "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "created_epoch": int(time.time())}
        if campaign:
            # Which campaign asked for this run, recorded at submission: the campaign's page shows a queued or
            # running run as live state, and a run nobody claimed is visible on the campaigns home instead.
            job["campaign"] = campaign
            # Acceptance criterion 11's second half: the versions that were read from the archives when this campaign
            # was named are what this run will be judged against, so they travel on the job.  A campaign started
            # without a box has no archive answer and gets nothing attached - the build check then falls back to the
            # Settings declaration, and the run page says which of the two was used.
            answer = ((self.hub.store.campaign(campaign).get("expectation") or {}).get(job["build"]) or {})
            if answer.get("ok") and (answer.get("version") or answer.get("commit")):
                job["expected"] = {"version": str(answer.get("version") or ""),
                                   "commit": str(answer.get("commit") or "")}
                job["expected_from"] = "archives"
        # Built before the id, because the id is derived from it: `job-20261229T175422Z` says only when, and a
        # queue of those is a list nobody can tell apart.  The timestamp stays first - it is what orders the
        # column and keeps ids unique - and the program, side and declared version follow:
        # `job-20261229T175422Z-cosmic-settings-candidate-1.12.0-93fdf5e`.  A job with no version declared says
        # `no-version-declared` rather than naming a build the Settings page never promised.
        stamp = time.strftime("%Y%m%dT%H%M%SZ")
        slug = builds.job_slug(self.hub.store.load_config(), job)
        job["id"] = self.hub.store.next_job_id(f"job-{stamp}-{slug}")
        self.hub.store.create_job(job)
        return job

    def _campaign_new(self, fields: dict[str, str]) -> None:
        """Name a pull request, and let the hub work out which package and which checklist follow.

        Two answers are the minimum: the repository and the branch.  The suite is not asked for, because the
        checklist comes from the package and the hub already knows which package has one - asking would be a way of
        letting someone pair a pull request with the wrong contract.

        A third answer is optional: the run to compare against.  Acceptance criterion 3 asks that a campaign can
        start with a baseline already in the store, so a hub whose runs predate campaigns is not stuck re-running a
        suite before it can compare anything.  The choice is handed to `choose_baseline` unchanged - if that refuses,
        the campaign is still created (the pull request is real, and refusing to name it would lose the campaign) and
        the page says in its own words that this campaign has no baseline and why the run offered could not be one.

        A fourth answer is the one acceptance criterion 11 asks for: which box's release decides the archives.  When a
        box is named, this handler stops at a confirmation page - both versions read out of the archives, with their
        commit tails, their age and the sentence for anything that could not be read - and stores nothing until the
        page is submitted again with `confirm`.  Nothing runs in either step; the point of stopping is that a wrong
        branch name or a box on another release is cheaper to fix here than after a box has been dialled.
        """
        checklists = self.hub.repo / "checklists"
        repo, branch = str(fields.get("repo") or "").strip(), str(fields.get("branch") or "").strip()
        box = str(fields.get("release_box") or "").strip()
        if box and not str(fields.get("confirm") or "").strip() \
                and not campaigns.precheck(repo=repo, branch=branch, checklists=checklists):
            resolution = campaigns.resolve_sides(self.hub.store, box=box,
                                                 suite=campaigns.known_repos(checklists).get(repo, ""),
                                                 branch=branch)
            self._send(200, render.campaign_confirm(self.hub.store, fields, resolution,
                                                    checklists=checklists).encode())
            return
        expectation = {}
        if box:
            expectation = campaigns.resolve_sides(self.hub.store, box=box,
                                                  suite=campaigns.known_repos(checklists).get(repo, ""),
                                                  branch=branch)
        outcome = campaigns.create_campaign(self.hub.store, repo=repo, branch=branch, checklists=checklists,
                                            expectation=expectation)
        if not outcome.get("ok"):
            self._send(400, render.page(
                "campaign not started",
                f"<div class=banner>{esc(outcome.get('reason') or '')}</div>",
                current="/campaigns", crumbs=(("/campaigns", "Campaigns"), (None, "new campaign"))).encode())
            return
        ident = outcome["id"]
        run_id = (fields.get("baseline_run") or "").strip()
        if not run_id:
            from hub import campaigns as campaign_records

            campaign_records.request_baseline(self.hub.store, ident)
            self._redirect(f"/campaigns/{ident}")
            return
        found = self.hub.store.find_run(run_id)
        if not found:
            self._send(400, render.campaign_page(
                self.hub.store, ident, checklists=self.hub.repo / "checklists",
                notice=("The campaign is started, but that run is not a baseline",
                        f"`{run_id}` is not a run in this store, so the campaign began with no baseline. "
                        "Pick one from the run list on this page, or start a fresh baseline run from the form "
                        "below.")).encode())
            return
        from hub import checklist as hub_checklist

        choice = campaigns.choose_baseline(self.hub.store, ident, host=str(found[0].get("host") or ""),
                                           run_id=run_id,
                                           current_digest=hub_checklist.digest(self.hub.repo / "checklists") or "")
        if choice.get("ok"):
            self._redirect(f"/campaigns/{ident}")
            return
        self._send(400, render.campaign_page(
            self.hub.store, ident, checklists=self.hub.repo / "checklists",
            notice=("The campaign is started, but that run cannot be its baseline",
                    str(choice.get("reason") or ""))).encode())

    def _campaign_start(self, campaign_ident: str, fields: dict[str, str]) -> None:
        """Ask for one side of a campaign's pair to be measured, and tie the job to the campaign.

        The suite and the side come from the campaign, not from the form: a run whose suite was chosen in a form is a
        run that can be compared against the wrong checklist.  Everything else - box, user, password, selection - is
        the same job the switch page would have built, so the campaign does not have its own idea of what a run is.
        """
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        wanted = (fields.get("side") or "candidate").strip()
        side = wanted if wanted in ("baseline", "candidate") else "candidate"
        enriched = dict(fields)
        enriched["suite"] = record.get("suite") or ""
        enriched["build"] = side
        # Both ticks travelled here with the form when the switch page was retired, and both are honoured rather than
        # dropped.  `switch_build` because the campaign is the thing that names the build each side is a claim about,
        # and the worker refuses a run whose box is not on it: without the tick, the sanctioned way to move a box would
        # exist on no page at all.  `pair` because §5.2.4 supports measuring both sides on one box, and the worker's
        # follow-up job is the path that does it - a job the person asked for by ticking, recorded with the id of the
        # run it follows.  Neither is rewritten here: `_enqueue` is the one place a form field becomes a job field, and
        # a handler that pre-translates the tick would leave two spellings of the same choice in the tree.
        job = self._enqueue(enriched, campaign=campaign_ident)
        if job is not None:
            campaigns.started_run(self.hub.store, campaign_ident, job_id=str(job["id"]),
                                  side=side, host=str(job.get("host") or ""))
            self._redirect(f"/campaigns/{campaign_ident}")

    def _campaign_reread(self, campaign_ident: str) -> None:
        """Read both archives again for this campaign, and show what moved (acceptance criterion 11).

        A staging branch is rebuilt when the branch moves, so a campaign can be perfectly named and still be holding two
        versions the vendor no longer publishes.  The hub does not fix that by itself - a campaign page that re-resolved
        on view would make reading a record depend on the vendor's uptime, and would quietly change what the record
        meant - so the person asks, and the answer goes back on the page with the old and new versions beside it.

        The answer is shown rather than redirected to, even when nothing changed: "the branch still publishes this
        build" is a fact worth having on screen before a run is queued against it.
        """
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        outcome = campaigns.re_read(self.hub.store, campaign_ident)
        updated = outcome.get("campaign") or {}
        lines = campaigns.expectation_lines(updated.get("expectation") or {})
        if not outcome.get("ok") and not lines:
            self._send(200, render.campaign_page(
                self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
                notice=("The archives did not answer", str(outcome.get("reason") or ""))).encode())
            return
        #: The sentence is `campaigns.re_read_notice`'s, not written here: what the hub may claim after a re-read
        #: depends on whether the archives answered, and that rule has pins of its own.
        title = campaigns.re_read_notice(outcome, updated.get("expectation") or {})
        self._send(200, render.campaign_page(
            self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
            notice=(title, "; ".join(lines) or str(outcome.get("reason") or ""))).encode())

    def _campaign_clear_failure(self, campaign_ident: str, fields: dict[str, str]) -> None:
        """End one box's open collection failure on this campaign, as the decision the campaign note promises.

        Kept small on purpose: it changes one field of the campaign record and says, in the campaign's own event log,
        that a person ended it rather than a run.  It is not a verdict and does not touch the runs, the boxes or the
        comparison, which is why it redirects instead of rendering a notice - there is no refusal here to explain
        beyond "no such campaign", and that page says so itself.
        """
        host = (fields.get("host") or "").strip()
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        if not host:
            self._send(400, render.campaign_page(
                self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
                notice=("Nothing was cleared", "the form arrived without a box, and guessing which box a collection "
                        "failure belongs to would end the wrong one"))
                .encode())
            return
        campaigns.clear_failure(self.hub.store, campaign_ident, host=host)
        self._redirect(f"/campaigns/{campaign_ident}")

    def _campaign_backfill_failures(self, campaign_ident: str) -> None:
        """Write this campaign's own earlier failed jobs into its record, where section 5.3 says they belong.

        Deliberately a person's action rather than something a page load does: it adds rows to a record.  What it can
        say is bounded by the job records, and every row it writes is labelled as rebuilt, with the job's own note as
        its reason - the hub did not watch these collections fail, and a later reader is entitled to know that.
        """
        outcome = campaigns.backfill_failures(self.hub.store, campaign_ident)
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        self._send(200, render.campaign_page(
            self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
            notice=(f"{outcome['added']} failed collection(s) were rebuilt into this campaign"
                    if outcome["added"] else "Nothing was rebuilt",
                    "Each row carries the job record it came from, the job's own words as its reason, and the sentence "
                    "'written from the job record, not watched happening'.  The campaign's state may now read as a "
                    "failure to decide about rather than as an untouched campaign."
                    if outcome["added"] else
                    "This campaign has no job record that ended with no run and is missing from its own failure list. "
                    "A job that produced a run is not a failure, and a failure already recorded is not added twice."))
            .encode())

    def _campaign_baseline(self, campaign_ident: str, fields: dict[str, str]) -> None:
        """Pick which run a campaign is measured against, or say why that run cannot be the baseline.

        The refusal is the point of the handler.  `hub.campaigns.choose_baseline` rejects a run that tested another
        suite, a bundle with no manifest here, a run that never proved which build it ran on, or a run measured
        against a different revision of the checklist - and each of those is a reason the person has to act on, so
        the reason goes back on the campaign page rather than into a log nobody reads.
        """
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        from hub import checklist as hub_checklist

        digest = hub_checklist.digest(self.hub.repo / "checklists") or ""
        outcome = campaigns.choose_baseline(self.hub.store, campaign_ident,
                                            host=(fields.get("host") or "").strip(),
                                            run_id=(fields.get("run_id") or "").strip(),
                                            current_digest=digest)
        if outcome.get("ok"):
            self._redirect(f"/campaigns/{campaign_ident}")
            return
        self._send(400, render.campaign_page(
            self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
            notice=("That run cannot be this campaign's baseline", str(outcome.get("reason") or ""))).encode())

    def _session_start(self, campaign_ident: str, fields: dict[str, str]) -> None:
        """Open a manual session for one side of one campaign.

        The side comes from the form and everything else comes from the campaign and its run - the box, the run, the
        suite, the checklist revision.  That is the whole point of storing the session under the run: a hand verdict
        inherits its attribution instead of being told it, which is what section 5.4.3 asks for and what
        `hub.manual.recordable` refuses to fake.
        """
        record = self.hub.store.campaign(campaign_ident)
        if not record.get("id"):
            self._send(404, render.page("campaign not found",
                                        '<div class=banner>No campaign with that id. <a href="/campaigns">Campaigns</a> '
                                        "lists what this hub holds.</div>").encode())
            return
        asked = campaigns.sides(self.hub.store, campaign_ident).get((fields.get("side") or "").strip()) or {}
        host = str(asked.get("host") or "")
        live_build = None
        if host and host_allowed(host):
            user = str((self.hub.store.box(host) or {}).get("user") or "")
            if not user:
                for job in self.hub.store.jobs():
                    if str(job.get("host") or "") == host and str(job.get("user") or ""):
                        user = str(job["user"])
                        break
            if user:
                # Dialled through the hub's own seam, the one capture and box-adding use as well, so a pin that
                # replaces `Hub.run_command` answers this question too and no ssh leaves the process.
                argv = ["ssh", *worker.ssh_options(), f"{user}@{host}",
                        worker.version_evidence_text(builds.packages_for(str(record.get("suite") or "")))]
                evidence = str((self.hub.run_command(argv) or {}).get("output") or "")
                live_build = worker.session_build(self.hub.store, host, str(record.get("suite") or ""),
                                                  user=user, evidence=(evidence, None))
            else:
                live_build = {"unreadable": f"this hub does not know a user for {host}, so it cannot ask that box "
                                           "what build it is running"}
        outcome = sessions.start(self.hub.store, campaign_ident=campaign_ident,
                                 side=(fields.get("side") or "").strip(),
                                 manifest=render.manifest_for(self.hub.repo / "checklists",
                                                              str(record.get("suite") or "")),
                                 runner=self.hub.run_command,
                                 target=self._capture_target_for(record, (fields.get("side") or "").strip()),
                                 live_build=live_build,
                                 allow_unread_build=bool((fields.get("unknown_build") or "").strip()))
        if outcome.get("ok"):
            self._redirect(f"/sessions/{outcome['session']['id']}")
            return
        self._send(400, render.campaign_page(
            self.hub.store, campaign_ident, checklists=self.hub.repo / "checklists",
            notice=("No manual session was started",
                    f"{outcome.get('reason')}  Next: {outcome.get('next', '')}")).encode())

    def _session_record(self, session_id: str, fields: dict[str, str]) -> None:
        """File what a person reported about one or more lines, and show them the receipt.

        The session page is rendered back rather than redirected to, because the answer to "did the row I just typed
        land, and under which word?" is the whole point of submitting it.  A redirect would drop the notice, and a
        notice that only appears when something went wrong is the shape that lets a refused verdict look like an
        accepted one.
        """
        outcome = sessions.record(self.hub.store, session_id, fields)
        self._page(render.session_page(
            self.hub.store, session_id, checklists=self.hub.repo / "checklists",
            notice=("Recorded" if outcome.get("ok") else "Nothing was recorded",
                    str(outcome.get("notice") or ""))))

    def _session_capture(self, session_id: str, fields: dict[str, str]) -> None:
        """Restart or collect one line's capture on the box, and show what came of it.

        The session's own captures are started when it opens (section 5.4.1); this route is for the cases that need a
        second attempt - the first start was refused by `sudo -n`, the person wants the witness again for one line, or
        the hub could not reach the box until now.  The commands are built in `hub.manual.capture_commands` and executed
        through `Hub.run_command`, the same seam adding a box uses, so the pins over this flow answer like a box
        instead of dialling one.  Whatever the box answers goes into the session: a capture that failed is a fact about
        this project's tooling, and it is never reported as a result about the software being checked.
        """
        store = self.hub.store
        session = store.find_session(session_id)
        if not session.get("id"):
            self._send(404, render.session_page(store, session_id, notice=("No such session",
                                                                           "the hub has no session with that id")))
            return
        key = (fields.get("id") or "").strip()
        declared = {str(line.get("id")) for line in session.get("lines") or []}
        target = self._capture_target(str(session.get("host") or ""))
        if key not in declared:
            notice = (f"`{key}` is not a line this session was opened for. Its lines are: "
                      + ", ".join(sorted(declared)))
        elif not target:
            notice = (f"no capture was run for `{key}`: the hub does not know how to dial "
                      f"{session.get('host')} for this session. Add the box on /boxes, or use the box page's "
                      "retry, and the capture will run there")
        else:
            action = (fields.get("action") or "").strip()
            if action == "start":
                outcome = sessions.capture_start(store, session_id, key, runner=self.hub.run_command, target=target)
            elif action == "collect":
                outcome = sessions.capture_collect(store, session_id, key, runner=self.hub.run_command, target=target)
            else:
                outcome = {"ok": False, "notice": f"`{action}` is not a capture action - it is `start` or `collect`"}
            notice = str(outcome.get("notice") or "")
        self._page(render.session_page(store, session_id, checklists=self.hub.repo / "checklists",
                                       notice=("Capture", notice)))

    def _capture_target_for(self, record: dict[str, Any], side: str) -> str:
        """How to dial the box one campaign side ran on, or an empty string when there is no such run."""
        chosen = (campaigns.sides(self.hub.store, str(record.get("id") or "")) or {}).get(side) or {}
        if not chosen:
            return ""
        return self._capture_target(str(chosen.get("host") or ""))

    def _capture_target(self, host: str) -> str:
        """How to dial this box for a capture, or an empty string when the hub does not know.

        The user comes from the box registry, and failing that from the job that produced the run - the two places
        this hub already answers "how do I get into this box".  There is no default username: a hub that guesses at a
        machine is a hub whose failures stop being explainable, and the caller says what is missing instead.  The lab
        range is re-checked here rather than trusted from the registry, for the same reason the box routes check it:
        a store entry is data, and the hub dials addresses only inside the lab.
        """
        if not host or not host_allowed(host):
            return ""
        user = str((self.hub.store.box(host) or {}).get("user") or "")
        if not user:
            for job in self.hub.store.jobs():
                if str(job.get("host") or "") == host and str(job.get("user") or ""):
                    user = str(job["user"])
                    break
        return f"{user}@{host}" if user else ""

    def _session_end(self, session_id: str) -> None:
        """Seal a session and put the campaign's answer back on the screen next to it.

        The redirect goes to the campaign, not to the session: sealing is the moment the comparison changes, and the
        page that shows the comparison is the one a person is standing at.
        """
        session = self.hub.store.find_session(session_id)
        outcome = sessions.seal(self.hub.store, session_id,
                                runner=self.hub.run_command,
                                target=self._capture_target(str(session.get("host") or "")))
        session = outcome.get("session") or session
        ident = str(session.get("campaign") or "")
        if not outcome.get("ok"):
            self._page(render.session_page(self.hub.store, session_id,
                                           checklists=self.hub.repo / "checklists",
                                           notice=("Not sealed", str(outcome.get("notice") or ""))))
            return
        self._send(200, render.campaign_page(
            self.hub.store, ident, checklists=self.hub.repo / "checklists",
            notice=("Session sealed", str(outcome.get("notice") or ""))).encode())

    def _box_add(self, fields: dict[str, str]) -> None:
        """Add a box: address, username, and a password used once.

        The form is the whole flow (section 5.1), so the refusals have to be here rather than in a state a person
        goes looking for: `hub.boxes.refusal` is asked synchronously, before anything is written or dialled, and the
        reason goes back on the page that asked.  The setup itself runs in a thread - three ssh round trips and a
        harness deploy is minutes, and a hub that sits silent through them looks dead - with the box's row saying
        `provisioning` the whole time.
        """
        host = (fields.get("host") or "").strip()
        user = (fields.get("user") or "").strip()
        password = fields.get("password") or ""
        reason = box_records.refusal(host, user, password)
        if reason:
            self._send(400, render.page(
                "box not added", f'<div class=banner>{esc(reason)}</div>',
                current="/boxes", crumbs=(("/boxes", "Boxes"), (None, "add a box"))).encode())
            return
        self._provision(host, user, password)
        self._redirect("/boxes")

    def _box_retry(self, host: str, fields: dict[str, str]) -> None:
        """Run setup again for a box the hub already has a row for.

        No password is required, and that is the point: if the hub's key is on the box, a retry after an outage needs
        only the address.  A box the hub has never added is refused in words, because the hub does not know a user or
        an address to retry and guessing one would be a command line built from a form field nobody typed.
        """
        record = self.hub.store.box(host)
        if not record.get("host"):
            self._send(404, render.page(
                "no such box", '<div class=banner>This hub has no box by that address. Add it with the form on the '
                               '<a href="/boxes">Boxes page</a>, which asks for a password once.</div>',
                current="/boxes").encode())
            return
        self._provision(str(record["host"]), str(record.get("user") or ""), fields.get("password") or "",
                        retry=True)
        self._redirect("/boxes")

    def _provision(self, host: str, user: str, password: str, *, retry: bool = False) -> None:
        """The ssh ladder, in a thread, with whatever it learns written to the box's row.

        The exception path keeps the redaction: an ssh or rsync failure that quoted its own command line would
        otherwise put the password in the store under the name of a bug report.
        """
        def work() -> None:
            try:
                box_records.add_box(self.hub.store, host=host, user=user, password=password,
                                    repo=self.hub.repo, run=self.hub.run_command, retry=retry)
                return
            except Exception as error:  # a box the hub failed to add says so on its row; it never vanishes
                detail = box_records.redact(f"{type(error).__name__}: {error}", password)
                record = self.hub.store.box(host) or {"host": host}
                record.update({"host": host, "user": user, "state": words.BOX_ERROR,
                               "last_attempt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                               "failure": {"step": "add", "kind": "the hub itself", "detail": detail,
                                           "next": "The hub could not finish this box at all. The reason is above; "
                                                   "retry from the box's row once it is fixed."}})
                self.hub.store.save_box(record)

        threading.Thread(target=work, daemon=True).start()

def record_crash_outcome(store: Store, job_id: str, error: BaseException) -> None:
    """Close a job the hub itself broke in the middle of, and say which kind of breaking it was.

    Measured 2027-01-02 on `job-20270102T003132Z-cosmic-settings-candidate-1.12.0-1a796a7`, whose record read:

        state:    failed
        error:    FileNotFoundError: [Errno 2] No such file or directory:
                  '/srv/hub-store/wrangler/runs/10.17.90.120/unidentified/versions.txt'
        note:     null
        finished: None

    That came from this queue's own `except` branch, which wrote two fields and skipped the bookkeeping
    `record_job_outcome` does.  Three things were wrong with it.  No `finished`, so a page that sorts or ages work by
    finish time files a dead job with live work.  No `note`, so the row has nothing to show a person.  And the reason
    quoted the hub's file handling as if it were a fact about the lab: the sentence that *was* a fact about the lab
    ("the driver named no new bundle") had been thrown away by the crash, and a reader of that record would go looking
    for a fault on the box.

    The type and message stay, because somebody has to debug this, but they are labelled as the hub's failure and the
    note says in lab words what this row is not: no bundle, no verdict about the box.  The traceback is stored on the
    job - the file is `0600` and the pages render `error` and `note`, not this - with the submitted password cut out
    of it by the same redaction every other kept log goes through.
    """
    record = store.job(job_id) or {}
    secret = str(record.get("password") or "")
    detail = box_records.redact(f"{type(error).__name__}: {error}", secret)
    note = ("the hub stopped part-way through this job, in its own code rather than at the box: whatever this run had "
            "gathered was lost, so this row is not a verdict about the box and no bundle was collected")
    earlier = box_records.redact(str(record.get("note") or ""), secret)
    store.update_job(job_id, state="failed", error=detail, note=(f"{earlier} · " if earlier else "") + note,
                     finished=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                     crash_traceback=box_records.redact(traceback.format_exc(), secret))
    # A hub-side crash is the campaign's problem too: the run it is waiting for is not coming, and the campaign page
    # is where a person would learn that.  Said in the campaign's words, with the hub's sentence as the reason.
    record_campaign_failure(store, record, note)
    # The queue drops the secret in a `finally`, but this function is the one that decides a job is over, and a job
    # that is over has no use for a passphrase - including a crash closed by something other than that loop.
    store.drop_job_secret(job_id)


def record_campaign_failure(store: Store, job: dict[str, Any], reason: str) -> dict[str, Any]:
    """Tell the campaign that waited for this run that the run is not coming.

    Section 5.3 asks for a failed collection to belong to the campaign, not to a job table someone has to go and
    triage elsewhere, and `campaigns.record_failure` was written for it - but nothing called it, so a campaign whose
    jobs all failed read as merely empty.  Measured 2027-01-02 on the live hub: six jobs for
    `testing-cosmic-settings-pr2333`, four of them failed, and `failed_runs: 0`, so the campaign page's
    "N run(s) failed to collect; the campaign is waiting on a retry or a decision" sentence could never appear and
    `campaigns.campaign_comparison` never set its `error` state.  An empty campaign and a campaign that has been
    failing six times are different facts, and the page was showing the first one.

    The campaign's own refusal is kept when it has one (a campaign record that does not exist here answers nothing).
    """
    from hub import campaigns

    ident = str(job.get("campaign") or "")
    if not ident:
        return {"recorded": False, "reason": "this job was not asked for by a campaign"}
    record = store.campaign(ident)
    if not record.get("id"):
        return {"recorded": False, "campaign": ident, "reason": "no campaign record here to hold the failure"}
    outcome = campaigns.record_failure(store, ident, host=str(job.get("host") or ""),
                                       run_id=str(job.get("run_id") or ""), reason=reason)
    return {"recorded": True, "campaign": ident,
            "failures": len((outcome or {}).get("failed_runs") or [])}


def record_job_outcome(store: Store, job_id: str, meta: dict[str, Any]) -> None:
    """Write what a finished job actually achieved, in the state the store will show.

    Two rules, both earned by measurement:

    * a job that produced no bundle and returned an error is **failed**, not done.  On 2027-01-01 this function's
      predecessor wrote `state="done"` unconditionally, overwriting the `state="failed"` and the detailed reason
      `process_job` had already stored for a box that could not be moved onto the build, so the queue showed a
      finished job, the job page quoted the fragment "build switch failed" instead of the two versions and the
      remedy, and the campaign page showed no attempt at all;
    * a run that came back with a problem stays done - the evidence exists - but the problem is in the sentence
      beside it, so "done" never reads as "clean".
    """
    error = str(meta.get("error") or "")
    record = store.job(job_id) or {}
    finished = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if str(record.get("kind") or "") == "reprovision":
        # A reprovision job writes its own ending - state, the verbs it ran, what changed on the box, and the
        # sentence beside it - because its outcome is an overlay answer rather than a collected run.  Rewriting it
        # here would replace that sentence with `status None`.
        return
    if not meta.get("run_id"):
        # The rule from 2027-01-01, widened the same evening: it used to need an `error` string to call a job with no
        # bundle a refusal, and a run that gathered no bundle simply had none, so the queue wrote `state="done"` over
        # a job that had collected nothing.  No bundle is the refusal; the error, the sentence `process_job` returned
        # with the meta, the note already on the job record, or this sentence is the reason.
        meta_note = str(meta.get("note") or "")
        earlier = str(record.get("note") or "")
        reason = error or meta_note or earlier or "no bundle came back from this box, so there is nothing here to judge"
        store.update_job(job_id, state="failed", error=reason, note=meta_note or earlier or reason, finished=finished)
        # The campaign that asked for this run is the place a person looks, so it is told: an empty campaign and a
        # campaign whose runs keep failing are different facts.
        record_campaign_failure(store, record, reason)
        store.drop_job_secret(job_id)
        return
    store.update_job(job_id, state="done", run_id=meta.get("run_id"), finished=finished,
                     note=f"status {meta.get('run_status')}" + (f"; the run has a problem: {error}" if error else ""))
    store.drop_job_secret(job_id)


def worker_loop(hub: Hub, stop: threading.Event) -> None:
    while not stop.is_set():
        job = hub.store.claim_next_job()
        if job:
            hub.working = True
            try:
                record_job_outcome(hub.store, job["id"], process_job(hub.store, hub.repo, job))
            except Exception as error:  # a failed job says so; it never disappears into a thread
                record_crash_outcome(hub.store, job["id"], error)
            finally:
                hub.store.drop_job_secret(job["id"])
                hub.working = False
        else:
            stop.wait(15)


def migrate_store(store: Store) -> dict[str, Any]:
    """Carry an older store's boxes into the registry when a hub comes up with none (issue #5).

    A store written before the registry existed knows its boxes in `config.json`'s `hosts` and in `provisioning/`, and
    the redesign reads neither.  Bringing such a store up without this produces a hub with no boxes: the campaign form
    offers only "no box", no version can be resolved for any campaign (criterion 11 reads a campaign's versions from a
    box's recorded release), and the passwordless retry refuses the very machines this hub already keyed, because that
    route needs a registry row to exist.

    Only a store whose registry is empty is touched, and `hub.boxes.migrate_boxes` writes rows that say what they are -
    `not checked`, user assumed, provenance in the record - so this cannot overwrite anything a person decided.  The
    same call is `python3 -m hub.cli migrate-boxes`, for anyone who wants to see it before a service start does.
    """
    if store.all_boxes():
        return {"written": [], "kept": [], "reason": "this store already has registry rows"}
    migrated = box_records.migrate_boxes(store)
    if migrated["written"]:
        print(f"[hub] migrated {len(migrated['written'])} box row(s) from this store's older records: "
              f"{', '.join(migrated['written'])} - each is marked not checked and needs a retry or "
              "`python3 -m hub.cli identify` before the hub can name a version for it", flush=True)
    return migrated


def main() -> int:
    parser = argparse.ArgumentParser(description="the COSMIC testing hub")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent),
                        help="harness checkout the hub deploys from")
    parser.add_argument("--root", default=None, help="store root (default ~/hub/store)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--no-worker", action="store_true", help="serve pages only")
    args = parser.parse_args()

    store = Store(args.root)
    hub = Hub(Path(args.repo).expanduser(), store)
    Handler.hub = hub
    stop = threading.Event()
    migrate_store(store)

    if not args.no_worker:
        # Before any claim: a job left `running` by a previous hub process would make every claim return None,
        # i.e. a hub that looks idle and refuses all work forever.  Said out loud, because the alternative is a
        # queue that silently never drains.
        reopened = store.reconcile_orphans()
        if reopened["abandoned"] or reopened["locks"]:
            print(f"[hub] reopened work left by a previous process: {reopened}", flush=True)
        threading.Thread(target=worker_loop, args=(hub, stop), daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"[hub] serving {store.root} from {args.repo} on :{args.port} "
          f"(worker {'on' if not args.no_worker else 'off'})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
