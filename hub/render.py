"""Static, hyperlinked HTML for the store - no build step, no template engine, no trust beyond the bundle.

The point of the hub is a reviewer following a chain without logging into a box:
verdict -> witness -> evidence frame.  Every row links, and every label is a fact the store can support:

* a status comes from the collected manifest;
* "no bundle collected" is a visible state, never a blank table;
* `not_run`/`unknown` are shown at the top of a run page, because those are the words that mean
  "this run did not answer the question";
* resources are listed with their sha256 so a box's cached copy can be compared with the hub's.
"""
from __future__ import annotations

import html
import json
from typing import Any

from hub.store import Store, version_evidence_text

CSS = """
body { font: 15px/1.45 system-ui, sans-serif; margin: 2rem auto; max-width: 1100px; color: #14161a; }
h1 { font-size: 1.5rem; } h2 { font-size: 1.15rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; margin: .75rem 0; }
th, td { text-align: left; padding: .35rem .5rem; border-bottom: 1px solid #d8dbe0; vertical-align: top; }
th { background: #eef0f3; }
a { color: #1a5fb4; text-decoration: none; } a:hover { text-decoration: underline; }
.passed { color: #217d3a; font-weight: 600; } .failed { color: #b21818; font-weight: 600; }
.skipped { color: #8a6d1c; } .unknown, .not_run { color: #555; font-weight: 600; }
code, pre { font-family: ui-monospace, monospace; font-size: .85rem; }
pre { background: #f5f6f8; padding: .6rem; overflow-x: auto; border: 1px solid #d8dbe0; }
form { margin: 1rem 0 2rem; } input, select, textarea { font: inherit; padding: .3rem; margin: .15rem .3rem .15rem 0; }
.note { color: #566; font-size: .9rem; } .banner { border-left: 4px solid #b21818; background: #fdf0f0; padding: .5rem .8rem; }
.ok { border-left-color: #217d3a; background: #f0f7f1; }
"""


def page(title: str, body: str) -> str:
    return (f"<!doctype html><meta charset=utf-8><title>{esc(title)} - COSMIC testing hub</title>"
            f"<style>{CSS}</style><h1><a href=\"/\">COSMIC testing hub</a> / {esc(title)}<h1>"
            f"<nav><a href=\"/\">boxes &amp; runs</a> · <a href=\"/jobs\">jobs</a> · "
            f"<a href=\"/manual\">manual tests</a> · <a href=\"/resources\">resources</a> · "
            f"<a href=\"/config\">settings</a></nav>"
            f"{body}")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _counts(summary: dict[str, Any]) -> str:
    return "  ".join(f"<span class='{key}'>{key} {esc(summary.get(key, 0))}</span>"
                     for key in ("passed", "failed", "skipped", "unknown", "not_run")
                     if summary.get(key) is not None)


# ---------------------------------------------------------------- pages


def index(store: Store) -> str:
    boxes = store.boxes()
    body = ["<h2>Boxes</h2>",
            "<table><tr><th>box</th><th>runs</th><th>last run</th><th>last status</th>"
            "<th>passed</th><th>failed</th><th>skipped</th><th>unknown</th></tr>"]
    for row in boxes:
        body.append(
            f"<tr><td><a href=\"/box/{esc(row['host'])}\">{esc(row['host'])}</a></td>"
            f"<td>{esc(row['runs'])}</td><td>{esc(row['last'])}</td>"
            f"<td class='{esc(row['last_status'])}'>{esc(row['last_status'])}</td>"
            f"<td>{esc(row['passed'])}</td><td>{esc(row['failed'])}</td>"
            f"<td>{esc(row['skipped'])}</td><td>{esc(row['unknown'])}</td></tr>")
    body.append("</table>")
    if not boxes:
        body.append("<p class='note'>Nothing collected yet.  Submit a run below, or use "
                    "<code>scripts/lab-run.sh</code> directly and the hub will collect it when asked.</p>")

    body.append("<h2>Submit a run</h2>"
                "<p class='note'>The hub deploys the harness, arms the box, launches the selection, waits for "
                "the bundle, and pulls the evidence back.  The password is used once for that run and then "
                "forgotten from the job record.</p>")
    body.append("<form method=post action=/submit>"
                "<input name=host placeholder='host (10.17.x.x)' size=24 required> "
                "<input name=user value=system76 size=12 required> "
                "<input name=password type=password placeholder='ssh password' size=16 required> "
                "<select name=suite><option>cosmic-settings</option><option>system76-power</option></select> "
                "<input name=tests placeholder='pytest args, e.g. -k \"audio or sound\"' size=42><br>"
                "<button type=submit>submit</button></form>")

    body.append("<h2>Recent runs</h2><table><tr><th>run</th><th>box</th><th>started</th><th>status</th>"
                "<th>counts</th><th>bundle</th></tr>")
    for meta in store.runs()[:40]:
        summary = meta.get("summary") or {}
        body.append(
            f"<tr><td><a href=\"/run/{esc(meta.get('host'))}/{esc(meta.get('run_id'))}\">"
            f"{esc(meta.get('run_id'))}</a></td><td>{esc(meta.get('host'))}</td>"
            f"<td>{esc(meta.get('started'))}</td>"
            f"<td class='{esc(meta.get('run_status'))}'>{esc(meta.get('run_status'))}</td>"
            f"<td>{_counts(summary)}</td>"
            f"<td>{'yes' if meta.get('has_bundle') else 'NO BUNDLE'}</td></tr>")
    body.append("</table>")
    return page("boxes & runs", "".join(body))


def box(store: Store, host: str) -> str:
    runs = store.runs(host)
    body = [f"<p class='note'>{len(runs)} collected run(s) for {esc(host)}.  Version evidence is on each "
            "run page: the package version suffix is the source commit.</p>",
            "<table><tr><th>run</th><th>started</th><th>status</th><th>counts</th><th>selection</th>"
            "<th>items</th></tr>"]
    for meta in runs:
        body.append(
            f"<tr><td><a href=\"/run/{esc(host)}/{esc(meta.get('run_id'))}\">{esc(meta.get('run_id'))}</a></td>"
            f"<td>{esc(meta.get('started'))}</td>"
            f"<td class='{esc(meta.get('run_status'))}'>{esc(meta.get('run_status'))}</td>"
            f"<td>{_counts(meta.get('summary') or {})}</td>"
            f"<td><code>{esc(meta.get('selection') or '(whole suite)')}</code></td>"
            f"<td>{esc(meta.get('items'))}</td></tr>")
    body.append("</table>")
    return page(f"box {host}", "".join(body))


def run(store: Store, host: str, run_id: str) -> str:
    meta = store.read_meta(host, run_id)
    manifest = store.read_manifest(host, run_id)
    body: list[str] = []
    if not manifest:
        body.append("<div class='banner'><b>No bundle collected for this run.</b> The verdicts below are "
                    "not available - what is here is only what the hub recorded about asking for the run.</div>")
    elif manifest.get("status") in ("unknown", None) or (manifest.get("summary") or {}).get("not_run"):
        summary = manifest.get("summary") or {}
        body.append(f"<div class='banner'><b>Run status {esc(manifest.get('status'))}</b> - "
                    f"not_run {esc(summary.get('not_run', 0))}, deselected {esc(summary.get('deselected', 0))}. "
                    "Counts here do not mean the suite answered every question.</div>")
    body.append("<h2>How it was asked</h2><pre>"
                f"host:    {esc(meta.get('host'))}\n"
                f"suite:   {esc(meta.get('suite'))}\n"
                f"args:    {esc(meta.get('selection') or '(none - whole suite)')}\n"
                f"started: {esc(meta.get('started'))}\n"
                f"finished:{esc(meta.get('finished'))}\n"
                f"status:  {esc(manifest.get('status') if manifest else meta.get('run_status'))}</pre>")

    versions = meta.get("versions") or {}
    if versions:
        body.append("<h2>Version evidence <span class='note'>(the commit is the version suffix)</span></h2>"
                    "<table><tr><th>package</th><th>installed</th><th>commit</th></tr>")
        for package, entry in versions.items():
            commit = entry.get("commit")
            link = (f"<a href='https://github.com/pop-os/cosmic-{package.removeprefix('cosmic-')}/commit/"
                    f"{esc(commit)}'>{esc(commit)}</a>") if commit and package.startswith("cosmic") else esc(commit)
            body.append(f"<tr><td>{esc(package)}</td><td><code>{esc(entry.get('installed'))}</code></td>"
                        f"<td>{link}</td></tr>")
        body.append("</table>")
        if meta.get("versions_raw"):
            body.append(f"<details><summary>{esc(version_evidence_text())} - verbatim</summary>"
                        f"<pre>{esc(meta['versions_raw'])}</pre></details>")
    else:
        body.append("<p class='note'>No version evidence recorded for this run.</p>")

    # What the rig itself was set to.  This belongs on the run page because some verdicts are only meaningful
    # with it: an item that had to find a control through the vision model rested on whatever endpoint these
    # settings named, and a hub that hid that would be asking a reviewer to trust an unrecorded dependency.
    settings = meta.get("dut_config") or {}
    if settings:
        body.append("<h2>Rig settings <span class='note'>(what the box could not know about its own test "
                    "rig)</span></h2>")
        if settings.get("pushed"):
            body.append(f"<p>Pushed to the box before the suite started; document "
                        f"<code>{esc(settings.get('sha256'))}</code>.</p>")
            if settings.get("box_sections_kept"):
                body.append(f"<p class='note'>Left alone because the hub does not model them: "
                            f"{esc(', '.join(settings['box_sections_kept']))} - facts about that machine, "
                            "which belong on the box.</p>")
        else:
            fallback = "the hub did not deliver its settings to this box"
            body.append("<div class='banner'>" + esc(settings.get("note") or fallback) +
                        " - read this run's results as the box's own configuration, not "
                        "the hub's.</div>")
        summary = settings.get("settings") or {}
        if summary:
            body.append("<pre>" + esc(json.dumps(summary, indent=2, sort_keys=True)) + "</pre>")
    elif meta.get("run_id"):
        body.append("<p class='note'>No rig-settings record for this run: it was not started by this hub, or "
                    "it predates the settings page.</p>")

    if manifest:
        items = manifest.get("tests") or []
        body.append(f"<h2>Items ({len(items)})</h2><table><tr><th>status</th><th>item</th>"
                    "<th>summary</th><th>evidence</th></tr>")
        for entry in items:
            item_id = entry.get("id") or ""
            status = entry.get("status") or "unknown"
            evidence = f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/items/{esc(item_id)}/\">files</a>"
            tests = entry.get("tests") or []
            test_link = ""
            if tests:
                test_link = f" <span class='note'>{esc(tests[0])}</span>"
            body.append(f"<tr><td class='{esc(status)}'>{esc(status)}</td>"
                        f"<td><code>{esc(item_id)}</code>{test_link}</td>"
                        f"<td>{esc((entry.get('summary') or '')[:300])}</td><td>{evidence}</td></tr>")
        body.append("</table>")
        body.append(f"<p><a href=\"/bundle/{esc(host)}/{esc(run_id)}/\">whole bundle</a> · "
                    f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/test_report.txt\">test_report.txt</a> · "
                    f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/manifest.json\">manifest.json</a></p>")
    if meta.get("driver_tail"):
        body.append(f"<details><summary>driver output (tail)</summary><pre>{esc(meta['driver_tail'])}</pre></details>")
    return page(f"run {run_id}", "".join(body))


def jobs(store: Store) -> str:
    body = ["<h2>Jobs</h2><p class='note'>One job at a time: a lab box runs one suite at a time, and two "
            "runs in one desktop produce interleaved evidence, which the harness refuses locally and the hub "
            "refuses here.</p>",
            "<table><tr><th>job</th><th>state</th><th>host</th><th>suite</th><th>selection</th>"
            "<th>created</th><th>run</th><th>note</th></tr>"]
    for job in store.jobs():
        # A job that was claimed but never finished may still have a real run sitting on the box: the hub's
        # worker can die or be restarted mid-suite, and the suite it launched was detached and keeps going.
        # The button asks the box, rather than assuming.
        action = ""
        if job.get("run_name") and job.get("state") in ("abandoned", "failed", "recover failed", "recovered"):
            verb = "collect the run this job launched" if job["state"] != "recovered" else "collect again"
            action = (f"<form method=post action=\"/jobs/{esc(job.get('id'))}/recover\">"
                      f"<button type=submit>{verb}</button></form>")
        body.append(f"<tr><td>{esc(job.get('id'))}</td><td>{esc(job.get('state'))}</td>"
                    f"<td>{esc(job.get('host'))}</td><td>{esc(job.get('suite'))}</td>"
                    f"<td><code>{esc(job.get('tests'))}</code></td><td>{esc(job.get('created'))}</td>"
                    f"<td>{esc(job.get('run_id'))}{action}</td>"
                    f"<td>{esc(job.get('error') or job.get('note'))}</td></tr>")
    body.append("</table>")
    return page("jobs", "".join(body))


def resources(store: Store) -> str:
    body = ["<h2>Resources</h2><p class='note'>Boxes resolve a resource as "
            "<code>cache &rarr; hub &rarr; repo copy &rarr; synthesized fallback</code>.  The hashes let a box's "
            "cached copy be compared with the hub's copy, which is the difference between 'the same file' and "
            "'a file with the same name'.</p>",
            "<table><tr><th>name</th><th>bytes</th><th>sha256</th></tr>"]
    for entry in store.resources():
        body.append(f"<tr><td><a href=\"/resources/{esc(entry['name'])}\">{esc(entry['name'])}</a></td>"
                    f"<td>{esc(entry['bytes'])}</td><td><code>{esc(entry['sha256'])}</code></td></tr>")
    body.append("</table>")
    return page("resources", "".join(body))


def manual_list(store: Store) -> str:
    body = ["<h2>Manual test registry</h2>",
            "<p class='note'>Some checklist items stay manual <b>by decision</b> - a touchpad's 'works as "
            "expected' half is not something a virtual mouse can answer.  Registering here starts the box's "
            "evidence collector (witnesses + version block) for the duration of the human session, and the "
            "finding is recorded against it.</p>",
            "<form method=post action=/manual/register>"
            "<input name=box placeholder='box (10.17.x.x)' size=18 required> "
            "<input name=operator placeholder='who is testing' size=16 required> "
            "<input name=items placeholder='item ids, comma separated' size=48 required> "
            "<button type=submit>register and start evidence</button></form>",
            "<table><tr><th>id</th><th>box</th><th>operator</th><th>started</th><th>ended</th>"
            "<th>state</th><th>verdict</th><th>items</th></tr>"]
    for entry in store.manuals():
        verdicts = entry.get("verdicts") or {}
        summary = " ".join(f"{item}={verdict}" for item, verdict in sorted(verdicts.items())) or "-"
        body.append(f"<tr><td><a href=\"/manual/{esc(entry.get('id'))}\">{esc(entry.get('id'))}</a></td>"
                    f"<td>{esc(entry.get('box'))}</td><td>{esc(entry.get('operator'))}</td>"
                    f"<td>{esc(entry.get('started'))}</td><td>{esc(entry.get('ended'))}</td>"
                    f"<td>{esc(entry.get('state'))}</td><td>{esc(summary)}</td>"
                    f"<td>{esc(', '.join(entry.get('items') or []))}</td></tr>")
    body.append("</table>")
    return page("manual tests", "".join(body))


def manual_entry(store: Store, entry_id: str) -> str:
    entry = store.manual(entry_id)
    versions = entry.get("versions") or {}
    body = [f"""<pre>box:      {esc(entry.get('box'))}
operator: {esc(entry.get('operator'))}
started:  {esc(entry.get('started'))}
ended:    {esc(entry.get('ended'))}
state:    {esc(entry.get('state'))}
items:    {esc(', '.join(entry.get('items') or []))}</pre>"""]
    if versions:
        body.append("<h2>Version evidence at registration</h2><table><tr><th>package</th>"
                    "<th>installed</th><th>commit</th></tr>")
        for package, item in versions.items():
            body.append(f"<tr><td>{esc(package)}</td><td><code>{esc(item.get('installed'))}</code></td>"
                        f"<td>{esc(item.get('commit'))}</td></tr>")
        body.append("</table>")
    body.append(f"<details><summary>{esc(entry.get('versions_command') or version_evidence_text())}"
                f" - verbatim</summary><pre>{esc(entry.get('versions_raw'))}</pre></details>")
    if entry.get("witnesses"):
        body.append("<h2>Witnesses collected during the session</h2><pre>"
                    + esc("\n".join(f"{k}: {v}" for k, v in entry["witnesses"].items())) + "</pre>")
    body.append("<h2>Findings</h2><table><tr><th>item</th><th>verdict</th><th>note</th></tr>")
    for item_id, verdict in sorted((entry.get("verdicts") or {}).items()):
        body.append(f"<tr><td><code>{esc(item_id)}</code></td><td>{esc(verdict)}</td>"
                    f"<td>{esc((entry.get('notes') or {}).get(item_id))}</td></tr>")
    body.append("</table>")
    body.append("<form method=post action=\"/manual/" + esc(entry_id) + "/record\">"
                "<input name=item placeholder='item id' size=44 required> "
                "<select name=verdict><option>works</option><option>broken</option>"
                "<option>cannot tell</option></select> "
                "<input name=note placeholder='what you saw' size=48> "
                "<button type=submit>record finding</button></form>")
    if entry.get("state") != "closed":
        body.append(f"<form method=post action=\"/manual/{esc(entry_id)}/close\">"
                    "<button type=submit>close session (stops the box collector)</button></form>")
    body.append(f"<p><a href=\"/bundle/{esc(entry.get('box'))}/{esc(entry.get('evidence_run'))}/\">"
                "evidence bundle</a></p>")
    return page(f"manual {entry_id}", "".join(body))


def directory_listing(title: str, base_url: str, names: list[str]) -> str:
    body = [f"<table><tr><th>{len(names)} entries</th></tr>"]
    for name in names:
        body.append(f"<tr><td><a href=\"{base_url}/{esc(name)}\">{esc(name)}</a></td></tr>")
    body.append("</table>")
    return page(title, "".join(body))


def config_page(store: Store, document: dict[str, Any], *, errors: list[str] | None = None,
                saved: bool = False) -> str:
    """The hub's settings: what a run needs that no box can answer about itself.

    The honesty rule is the same one the run pages follow.  A field that has never been set is shown as
    **not set**, next to the default the harness would use instead - not as a value the hub is pretending to
    have.  A secret is shown as its fingerprint or as not set, never as its characters.  And the page says what
    it does NOT control, so nobody hunts through forms for the lab allow-list.
    """
    from hub import config as hubconfig

    body: list[str] = []
    if errors:
        body.append("<div class='banner'><b>not saved</b> - nothing was changed, because a half-applied "
                    "settings change is how a box ends up pointed at a model that does not exist:"
                    "<ul>" + "".join(f"<li>{esc(error)}</li>" for error in errors) + "</ul></div>")
    if saved:
        body.append("<div class='banner ok'><b>saved</b>. The next job pushed to a box carries these values, "
                    "and that job's run page records them.</div>")
    path = store.config_path()
    if document.get("_unreadable"):
        body.append(f"<div class='banner'>{esc(document['_unreadable'])} - every value below reads as unset, "
                    "which is what an unreadable file looks like from here.  Fix the file before trusting a "
                    "run's vision results.</div>")
    else:
        body.append(f"<p class='note'>Stored at <code>{esc(path)}</code> (mode 0600, on the pooled dataset, so "
                    "it is in the store's snapshots).  This is the document a box receives as "
                    "<code>~/gui-testing/config.json</code> before a hub job starts its suite.</p>")

    body.append("<table><tr><th>setting</th><th>value</th><th>what it is for</th></tr>")
    for spec in hubconfig.FIELDS:
        value = hubconfig.dig(document, spec["path"])
        label = f"{esc(spec['label'])}<br><code>{esc(spec['path'])}</code>"
        if spec["kind"] == "secret":
            fingerprint = hubconfig.secret_fingerprint(document, spec["path"])
            if fingerprint:
                current = (f"<code>set ({esc(fingerprint)})</code><br>"
                           "<input type=password name=" + esc(spec["path"]) + " placeholder='replace'> "
                           "<label><input type=checkbox name=clear:" + esc(spec["path"]) + "> remove</label>")
            else:
                current = ("<em>not set</em><br><input type=password name=" + esc(spec["path"]) +
                           " placeholder='set'>")
        elif spec["kind"] == "choice":
            options = "".join(f"<option value='{esc(choice)}'{selected(value, choice)}>"
                              f"{esc(choice or '(harness default)')}</option>"
                              for choice in spec["choices"])
            current = f"<select name={esc(spec['path'])}>{options}</select>"
        else:
            shown = "" if value is None else value
            current = f"<input name={esc(spec['path'])} value=\"{esc(shown)}\" size=34>"
            if value is None:
                current += (f"<br><span class='note'>not set - the harness uses its own default"
                            + (f" ({esc(spec['default'])})" if spec.get("default") else "") + "</span>")
        help_text = esc(spec["help"]) or "&nbsp;"
        body.append(f"<tr><td>{label}</td><td>{current}</td><td class='note'>{help_text}</td></tr>")
    body.append("</table>")
    body.append("<form method=post action=\"/config\"><button type=submit>save settings</button> "
                "<span class='note'>blank removes a setting; the provider's address must be non-empty for "
                "the selected provider, and the page says so rather than saving a run that would fail</span>"
                "</form>")

    body.append("<h2>Not settable here, on purpose</h2><ul>"
                "<li><b>the lab address allow-list</b> (<code>hub/store.py: ALLOWED_HOST_PATTERNS</code>) - the "
                "boundary that decides which machine the hub will ever ssh to, changed in reviewed code, not "
                "through a form</li>"
                "<li><b>a box's sudo passphrase</b> - submitted with the job, held in that job's 0600 file, "
                "dropped when the job ends; it is not a hub setting</li>"
                "<li><b>the store root and mount points</b> - <code>GUI_TESTING_HUB_ROOT</code> in "
                "<code>/etc/guitesting-hub/env</code>, because moving the store is a filesystem operation that "
                "a web form cannot do safely</li></ul>")

    body.append("<h2>What a box receives</h2><pre>"
                f"{esc(json.dumps(hubconfig.redact(document), indent=2, sort_keys=True))}</pre>"
                f"<p class='note'>Redacted: secrets never leave the store over HTTP.  The ssh push to a lab box "
                f"carries the whole document, because the box's harness is what reads the key.  Hash of the "
                f"redacted document: <code>{esc(hubconfig.document_sha256(document))}</code>, which is recorded "
                "in every run this hub starts.</p>")
    seen_by_run = json.dumps(hubconfig.summary(document), sort_keys=True)
    body.append(f"<p class='note'>As a run sees it: {esc(seen_by_run)}</p>")
    return page("settings", "".join(body))


def selected(value: Any, choice: Any) -> str:
    return " selected" if (value or "") == (choice or "") else ""
