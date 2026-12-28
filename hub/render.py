"""The hub's pages: index, per-box, per-run with per-item evidence, jobs, resources.

Two rules survive from the first version of this file, because they are the point of the hub:

1. **A page never claims more than the store holds.**  A run with no bundle collected says
   "No bundle collected" as a banner, `not_run` is shown next to the totals, and `unknown` is rendered with the
   same prominence as `passed` - never recoloured into something reassuring.
2. **Everything is stdlib and self-contained.**  `html.escape` for anything from a box or a person, and no
   third-party CSS, font, framework or script fetched from anywhere: the hub runs on a lab server that may be
   offline, and a dashboard that renders as an unstyled page when a CDN is unreachable is a dashboard nobody
   trusts at the moment they need it.

The presentation was rebuilt on 2026-12-28 into what is here in one place: a colour and spacing scale in `:root`,
and components (`.badge`, `.strip`, `.banner`, `.panel`, `.facts`, `.tablewrap`) used by every page instead of
each page inventing its own markup.  Two reasons that is a correctness change and not decoration:

* the honesty markers are the same object everywhere, so a status cannot be `passed` in green on one page and
  plain text on another - the reviewer reads colour the same way on every screen;
* a reviewer scanning a 118-item run needs the status column to read at a glance, which is what the badge and
  the summary strip are for.  The evidence links stay one click from every row.

The only script on any page is 3 lines that mark the current section in the navigation and filter a table's rows
in the browser.  Neither invents, hides, or reorders evidence: the row count in the served HTML is the number of
items in the manifest, and filtering is a display convenience over rows that are all already in the document.
"""
from __future__ import annotations

import html
import json
from typing import Any

from hub.store import Store, version_evidence_text

#: One dark theme, defined once.  The status colours are the only saturated hues, and each status owns exactly
#: one: a reviewer who has learned that red means failed must never find red meaning something else here.
CSS = """
:root {
  --bg: #0e1116; --panel: #161a21; --panel-2: #1b2029; --line: #262d38; --line-soft: #20262f;
  --ink: #e6e9ef; --ink-dim: #99a3b2; --ink-faint: #6b7482;
  --accent: #7aa2f7; --accent-ink: #0e1116;
  --ok: #64d98c; --bad: #ff7b72; --warn: #e3b341; --mute: #b6bec9;
  --radius: 10px; --gap: 1rem;
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg) radial-gradient(1100px 380px at 15% -8%, #1a2130 0%, transparent 62%)
       no-repeat; color: var(--ink); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
h1 { font-size: 1.05rem; font-weight: 650; letter-spacing: .01em; margin: 0; }
h2 { font-size: 1.02rem; font-weight: 600; margin: 2.1rem 0 .5rem; color: var(--ink);
     padding-bottom: .35rem; border-bottom: 1px solid var(--line); }
h2 .note { font-weight: 400; }
h3 { font-size: .92rem; font-weight: 600; margin: 1.25rem 0 .4rem; color: var(--ink-dim); }
p, ul, ol { margin: .55rem 0; }
ul { padding-left: 1.15rem; }
small, .note { color: var(--ink-dim); font-size: .87rem; }
code, pre { font-family: var(--mono); font-size: .84rem; }
code { background: var(--panel-2); border: 1px solid var(--line-soft); border-radius: 4px; padding: .05rem .3rem; }
pre { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); padding: .7rem .85rem;
      overflow-x: auto; margin: .6rem 0; }

/* ---------- shell ---------- */
header.masthead { display: flex; flex-wrap: wrap; align-items: center; gap: var(--gap);
  padding: 1rem 1.5rem; border-bottom: 1px solid var(--line); background: rgba(14,17,22,.72);
  backdrop-filter: blur(6px); position: sticky; top: 0; z-index: 5; }
.brand { display: flex; flex-direction: column; gap: .1rem; margin-right: auto; }
.brand .sub { color: var(--ink-faint); font-size: .8rem; }
nav { display: flex; flex-wrap: wrap; gap: .3rem; }
nav a { color: var(--ink-dim); border: 1px solid transparent; border-radius: 999px; padding: .3rem .8rem;
  font-size: .87rem; }
nav a:hover { color: var(--ink); background: var(--panel-2); text-decoration: none; }
nav a.active { color: var(--accent-ink); background: var(--accent); font-weight: 600; }
main { max-width: 1180px; margin: 0 auto; padding: 1.5rem 1.5rem 4rem; }
footer { color: var(--ink-faint); font-size: .82rem; border-top: 1px solid var(--line-soft);
  margin-top: 2.5rem; padding-top: .8rem; }

/* ---------- components ---------- */
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 1rem 1.1rem; margin: .9rem 0; }
.cardgrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: var(--gap);
  margin: 1rem 0 1.5rem; }
.card { display: block; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
  padding: .95rem 1.05rem; color: inherit; transition: border-color .12s, transform .12s; }
.card:hover { border-color: #38414f; transform: translateY(-1px); text-decoration: none; }
.card .heading { display: flex; align-items: baseline; gap: .5rem; margin-bottom: .45rem; }
.card code { font-size: .95rem; background: none; border: none; padding: 0; color: var(--ink); font-weight: 600; }
.card .strip { margin: 0; }
.card .meta { display: block; color: var(--ink-faint); font-size: .8rem; margin-top: .5rem; }

/* A status is always a badge, everywhere. */
.badge { display: inline-flex; align-items: center; gap: .38rem; border-radius: 999px; padding: .12rem .6rem;
  font-size: .8rem; font-weight: 600; white-space: nowrap; border: 1px solid transparent; }
.badge::before { content: ""; width: .45rem; height: .45rem; border-radius: 50%; background: currentColor;
  flex: none; }
.badge.passed { color: var(--ok); background: rgba(100,217,140,.11); border-color: rgba(100,217,140,.28); }
.badge.failed, .badge.error { color: var(--bad); background: rgba(255,123,114,.11);
  border-color: rgba(255,123,114,.3); }
.badge.skipped { color: var(--warn); background: rgba(227,179,65,.1); border-color: rgba(227,179,65,.28); }
.badge.unknown, .badge.not_run { color: var(--mute); background: rgba(182,190,201,.09);
  border-color: rgba(182,190,201,.26); }
.badge.warn { color: var(--warn); background: rgba(227,179,65,.1); border-color: rgba(227,179,65,.28); }
.badge.ok, .badge.recovered { color: var(--ok); background: rgba(100,217,140,.11);
  border-color: rgba(100,217,140,.28); }
.badge.running, .badge.pending, .badge.queued, .badge.claimed, .badge.collecting, .badge.delivered,
.badge.recovering { color: var(--accent); background: rgba(122,162,247,.12);
  border-color: rgba(122,162,247,.3); }

/* Totals, where a truncation cannot be missed: `not run` keeps its own slot instead of folding into a count. */
.strip { display: flex; flex-wrap: wrap; gap: .35rem; margin: .5rem 0 .9rem; }
.chip { display: inline-flex; align-items: baseline; gap: .35rem; border: 1px solid var(--line);
  border-radius: 999px; padding: .18rem .7rem; background: var(--panel-2); font-size: .82rem;
  color: var(--ink-dim); }
.chip b { color: var(--ink); font-weight: 650; font-size: .95rem; }
.chip.passed b { color: var(--ok); } .chip.failed b { color: var(--bad); } .chip.error b { color: var(--bad); }
.chip.skipped b { color: var(--warn); } .chip.warn { border-color: rgba(227,179,65,.4); }
.chip.warn b { color: var(--warn); }

.banner { border: 1px solid rgba(255,123,114,.35); border-left: 3px solid var(--bad);
  background: rgba(255,123,114,.08); border-radius: var(--radius); padding: .8rem 1rem; margin: 1rem 0; }
.banner.ok { border-color: rgba(100,217,140,.35); border-left-color: var(--ok);
  background: rgba(100,217,140,.07); }
.banner b { color: var(--bad); } .banner.ok b { color: var(--ok); }

.tablewrap { overflow-x: auto; border: 1px solid var(--line); border-radius: var(--radius); margin: .7rem 0; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .5rem .7rem; border-bottom: 1px solid var(--line-soft);
  vertical-align: top; }
th { background: var(--panel-2); color: var(--ink-faint); font-size: .74rem; font-weight: 600;
  text-transform: uppercase; letter-spacing: .07em; white-space: nowrap; }
tbody tr:last-child td { border-bottom: none; }
tbody tr:hover { background: rgba(255,255,255,.025); }
td .note { display: block; }

.facts { display: grid; grid-template-columns: max-content 1fr; gap: .25rem 1.1rem; margin: .6rem 0; }
.facts dt { color: var(--ink-faint); font-size: .78rem; text-transform: uppercase; letter-spacing: .06em;
  padding-top: .18rem; }
.facts dd { margin: 0; }

form { margin: 1rem 0 1.5rem; }
input, select, textarea { font: inherit; font-size: .9rem; color: var(--ink); background: var(--panel-2);
  border: 1px solid var(--line); border-radius: 7px; padding: .4rem .55rem; }
input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent);
  box-shadow: 0 0 0 3px rgba(122,162,247,.18); }
input[type=checkbox] { accent-color: var(--accent); }
button { font: inherit; font-size: .88rem; font-weight: 600; color: var(--accent-ink); background: var(--accent);
  border: 1px solid transparent; border-radius: 7px; padding: .45rem .95rem; cursor: pointer; }
button:hover { filter: brightness(1.08); }
button.secondary { background: var(--panel-2); color: var(--ink); border-color: var(--line); }
.filter { display: flex; align-items: center; gap: .5rem; margin: .6rem 0; color: var(--ink-dim);
  font-size: .85rem; }
details { border: 1px solid var(--line); border-radius: var(--radius); padding: .55rem .9rem; margin: .7rem 0;
  background: var(--panel); }
summary { cursor: pointer; color: var(--ink-dim); font-size: .88rem; }
summary:hover { color: var(--ink); }
.field { width: 100%; }
@media (prefers-reduced-motion: reduce) { * { transition: none; } }
@media (max-width: 720px) { header.masthead { position: static; } .facts { grid-template-columns: 1fr; } }
"""

#: Three lines, no dependencies, and no page logic: the nav names the section you are in, and the item table
#: can be narrowed while you read it.  Both only touch what is already in the served HTML.
SCRIPT = """
document.querySelectorAll('nav a').forEach(function (a) {
  var href = a.getAttribute('href'), here = location.pathname;
  if (href === here || (href !== '/' && here.indexOf(href) === 0)) a.classList.add('active');
});
document.querySelectorAll('input[data-filter]').forEach(function (box) {
  box.addEventListener('input', function () {
    var q = box.value.toLowerCase();
    document.querySelectorAll(box.dataset.filter + ' tbody tr').forEach(function (row) {
      row.hidden = q && row.textContent.toLowerCase().indexOf(q) < 0;
    });
  });
});
"""


def page(title: str, body: str, *, subtitle: str = "") -> str:
    nav = "".join(f"<a href='{href}'>{label}</a>" for href, label in [
        ("/", "dashboard"), ("/jobs", "jobs"), ("/runs", "runs"), ("/manual", "manual"),
        ("/resources", "resources"), ("/config", "settings")])
    brand = f"<div class='brand'><h1>{html.escape(title)}</h1>"
    brand += f"<span class='sub'>{html.escape(subtitle)}</span>" if subtitle else ""
    brand += "</div>"
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body><header class=masthead>{brand}<nav>{nav}</nav></header>"
            f"<main>{body}</main>"
            "<footer>cosmic-settings / system76-power verification hub · evidence lives on the pooled dataset "
            "and on the box that produced it · a verdict is only as good as the witness under it</footer>"
            f"<script>{SCRIPT}</script></body></html>")


def esc(value: Any) -> str:
    """Anything that came from a box, a person, or a file goes through this."""
    return html.escape("" if value is None else str(value))


def badge(status: Any) -> str:
    """One status, one shape, one colour - on every page that shows a status."""
    return f"<span class='badge {esc(status)}'>{esc(status)}</span>"


def strip(summary: dict[str, Any], *, extra: dict[str, Any] | None = None) -> str:
    """Totals as chips, with `not run` and `deselected` in their own slots.

    A suite that answered 30 of 449 questions has to say so in the same visual voice as its pass count, or the
    first number a reviewer sees is the reassuring one.  `not run` gets the attention colour when it is nonzero.
    """
    chips = [f"{key} {esc(summary.get(key, 0))}" for key in
             ("passed", "failed", "error", "skipped", "not_run", "deselected")]
    chips += [f"{key} {esc(value)}" for key, value in (extra or {}).items()]
    out = []
    for chip in chips:
        key, _, count = chip.partition(" ")
        if count == "0" and key in ("failed", "error", "not_run", "deselected"):
            continue        # a zero is not a finding; hiding it would be, though, so nonzero always shows
        out.append(f"<span class='chip {esc(key)}{' warn' if key in ('not_run', 'deselected') else ''}'>"
                   f"{esc(key)}<b>{esc(count)}</b></span>")
    return "<div class=strip>" + "".join(out) + "</div>"


def banner(head: str, detail: str = "", *, ok: bool = False) -> str:
    """The loud block, always with a reason.  `head` and `detail` are markup the caller has already escaped -
    escaping again here would double-escape anything that came out of `esc()`.
    """
    return f"<div class='banner{' ok' if ok else ''}'><b>{head}</b>{detail}</div>"


def table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(cell for cell in row) + "</tr>" for row in rows)
    return f"<div class=tablewrap><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def facts(pairs: list[tuple[str, str]]) -> str:
    return "<dl class=facts>" + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in pairs) + "</dl>"


def _counts(summary: dict[str, Any]) -> str:
    """Kept for callers that want the counts as plain text; the pages use `strip()`."""
    return " ".join(f"{k} {summary.get(k, 0)}" for k in ("passed", "failed", "error", "skipped", "not_run"))


def index(store: Store) -> str:
    """The dashboard: what is known about each box, and the way to ask for more."""
    boxes = store.boxes()
    body = ["<h2>Boxes</h2>",
            "<p class=note>Every run collected here is the archive the producing box wrote, byte for byte, with a "
            "driver log from the hub's own run of it.  Every run links to its evidence; nothing on this page is a "
            "substitute for looking.</p>"]
    cards = []
    for row in boxes:
        counts = {key: row.get(key, 0) for key in ("passed", "failed", "skipped", "unknown")}
        cards.append(
            f"<a class=card href=\"/box/{esc(row['host'])}\"><div class=heading><code>{esc(row['host'])}</code>"
            f"{badge(row['last_status'])}</div>"
            f"<div class=meta>{esc(row['runs'])} run(s), last {esc(row['last'])}</div>{strip(counts)}</a>")
    if cards:
        body.append("<div class=cardgrid>" + "".join(cards) + "</div>")
    else:
        body.append("<p class=note>Nothing collected yet.  Submit a run below, or use "
                    "<code>scripts/lab-run.sh</code> directly and the hub will collect it when asked.</p>")

    body.append("<h2>Submit a run</h2>"
                "<p class=note>The hub deploys the harness, arms the box, launches the selection, waits for "
                "the bundle, and pulls the evidence back.  The password is used once for that run and then "
                "forgotten from the job record.</p>")
    body.append("<form method=post action=/submit class=panel>"
                "<input name=host placeholder='host (10.17.x.x)' size=22 required> "
                "<input name=user value=system76 size=12 required> "
                "<input name=password type=password placeholder='ssh password' size=16 required "
                "autocomplete=off> "
                "<select name=suite><option>cosmic-settings</option><option>system76-power</option></select> "
                "<input name=tests placeholder='pytest args, e.g. -k \"audio or sound\"' size=40><br>"
                "<button type=submit>submit</button></form>")

    body.append("<h2>Recent runs</h2>")
    rows = []
    for meta in store.runs()[:40]:
        bundle = ("<span class='badge passed'>yes</span>" if meta.get("has_bundle")
                  else "<span class='badge failed'>NO BUNDLE</span>")
        rows.append([f"<a href=\"/run/{esc(meta.get('host'))}/{esc(meta.get('run_id'))}\">"
                     f"<code>{esc(meta.get('run_id'))}</code></a>", esc(meta.get("host")),
                     esc(meta.get("started")), badge(meta.get("run_status")),
                     strip(meta.get("summary") or {}), bundle])
    body.append(table(["run", "box", "started", "status", "counts", "bundle"], rows))

    body.append("<h2>Manual runs</h2><p class=note>The <i>as expected</i> half of some items is manual by "
                "decision, and it is tracked rather than dropped: <a href=/manual>the registry</a> starts the "
                "box's evidence collector so an observation is attributed to a build.</p>")
    body.append("<h2>Known gaps <span class=note>(not defects, and not conclusions)</span></h2><ul>"
                "<li>touchpad <i>as expected</i> - manual by decision: synthetic events bypass the libinput "
                "pipeline being tested</li>"
                "<li>system76-power - no item wired yet, so its checklist stays unverified here</li>"
                "<li>items needing a second physical display, or a device no lab box has</li></ul>")
    return page("boxes & runs", "".join(body), subtitle="evidence for system76-power and cosmic-settings")


def box(store: Store, host: str) -> str:
    runs = store.runs(host)
    body = [f"<h2>Runs on <code>{esc(host)}</code></h2>",
            f"<p class=note>{len(runs)} collected run(s).  Version evidence is on each run page: the package "
            "version suffix is the source commit.</p>"]
    rows = []
    for meta in runs:
        rows.append([f"<a href=\"/run/{esc(host)}/{esc(meta.get('run_id'))}\"><code>{esc(meta.get('run_id'))}"
                     f"</code></a>", esc(meta.get("started")), badge(meta.get("run_status")),
                     strip(meta.get("summary") or {}),
                     f"<code>{esc(meta.get('selection') or '(whole suite)')}</code>", esc(meta.get("items"))])
    body.append(table(["run", "started", "status", "counts", "selection", "items"], rows))
    return page(f"box {host}", "".join(body), subtitle="runs collected from this machine")


def run(store: Store, host: str, run_id: str) -> str:
    """One run: how it was asked, what build it ran against, what it concluded, and the files under that."""
    meta = store.read_meta(host, run_id)
    manifest = store.read_manifest(host, run_id)
    body: list[str] = []
    if not manifest:
        body.append(banner("No bundle collected for this run.",
                          " The verdicts below are not available - what is here is only what the hub recorded "
                          "about asking for the run."))
    elif manifest.get("status") in ("unknown", None) or (manifest.get("summary") or {}).get("not_run"):
        counts = manifest.get("summary") or {}
        body.append(banner(f"Run status {esc(manifest.get('status'))}",
                           f" - not_run {esc(counts.get('not_run', 0))}, deselected "
                           f"{esc(counts.get('deselected', 0))}. Counts here do not mean the suite answered "
                           "every question."))
    body.append("<h2>How it was asked</h2>")
    body.append(facts([
        ("host", f"<code>{esc(meta.get('host'))}</code>"),
        ("suite", esc(meta.get("suite"))),
        ("selection", f"<code>{esc(meta.get('selection') or '(none - whole suite)')}</code>"),
        ("started", esc(meta.get("started"))),
        ("finished", esc(meta.get("finished"))),
        ("status", badge(manifest.get("status") if manifest else meta.get("run_status"))),
    ]))

    versions = meta.get("versions") or {}
    if versions:
        body.append("<h2>Version evidence <span class=note>(the commit is the version suffix)</span></h2>")
        rows = []
        for package, entry in versions.items():
            commit = entry.get("commit")
            link = (f"<a href='https://github.com/pop-os/cosmic-{package.removeprefix('cosmic-')}/commit/"
                    f"{esc(commit)}'><code>{esc(commit)}</code></a>") if commit and package.startswith("cosmic") \
                else f"<code>{esc(commit)}</code>"
            rows.append([esc(package), f"<code>{esc(entry.get('installed'))}</code>", link])
        body.append(table(["package", "installed", "commit"], rows))
        if meta.get("versions_raw"):
            body.append(f"<details><summary>{esc(version_evidence_text())} - verbatim</summary>"
                        f"<pre>{esc(meta['versions_raw'])}</pre></details>")
    else:
        body.append("<p class=note>No version evidence recorded for this run.</p>")

    # What the rig itself was set to.  This belongs on the run page because some verdicts are only meaningful
    # with it: an item that had to find a control through the vision model rested on whatever endpoint these
    # settings named, and a hub that hid that would be asking a reviewer to trust an unrecorded dependency.
    settings = meta.get("dut_config") or {}
    if settings:
        body.append("<h2>Rig settings <span class=note>(what the box could not know about its own test "
                    "rig)</span></h2>")
        if settings.get("pushed"):
            body.append(f"<p>Pushed to the box before the suite started; document "
                        f"<code>{esc(settings.get('sha256'))}</code>.</p>")
            if settings.get("box_sections_kept"):
                body.append(f"<p class=note>Left alone because the hub does not model them: "
                            f"{esc(', '.join(settings['box_sections_kept']))} - facts about that machine, "
                            "which belong on the box.</p>")
        else:
            fallback = "the hub did not deliver its settings to this box"
            body.append(banner(esc(settings.get("note") or fallback),
                               " - read this run's results as the box's own configuration, not the hub's."))
        seen = settings.get("settings") or {}
        if seen:
            body.append(f"<pre>{esc(json.dumps(seen, indent=2, sort_keys=True))}</pre>")
    elif meta.get("run_id"):
        body.append("<p class=note>No rig-settings record for this run: it was not started by this hub, or "
                    "it predates the settings page.</p>")

    if manifest:
        items = manifest.get("tests") or []
        body.append(f"<h2>Items ({len(items)})</h2>")
        body.append("<label class=filter>filter items <input data-filter='#items' size=32 "
                    "placeholder='status, id, or summary'></label>")
        rows = []
        for entry in items:
            item_id = entry.get("id") or ""
            status = entry.get("status") or "unknown"
            evidence = f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/items/{esc(item_id)}/\">files</a>"
            tests = entry.get("tests") or []
            note = f"<span class=note>{esc(tests[0])}</span>" if tests else ""
            rows.append([badge(status), f"<code>{esc(item_id)}</code>{note}",
                         esc((entry.get("summary") or "")[:300]), evidence])
        body.append(table(["status", "item", "summary", "evidence"], rows).replace("<table>", "<table id=items>", 1))
        body.append(f"<p><a href=\"/bundle/{esc(host)}/{esc(run_id)}/\">whole bundle</a> &middot; "
                    f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/test_report.txt\">test_report.txt</a> &middot; "
                    f"<a href=\"/bundle/{esc(host)}/{esc(run_id)}/manifest.json\">manifest.json</a></p>")
    if meta.get("driver_tail"):
        body.append(f"<details><summary>driver output (tail)</summary><pre>{esc(meta['driver_tail'])}</pre>"
                    "</details>")
    return page(f"run {run_id}", "".join(body), subtitle=f"{host} &middot; {esc(meta.get('suite'))}")


def jobs(store: Store) -> str:
    body = ["<h2>Jobs</h2><p class=note>One job at a time: a lab box runs one suite at a time, and two "
            "runs in one desktop produce interleaved evidence, which the harness refuses locally and the hub "
            "refuses here.</p>"]
    rows = []
    for job in store.jobs():
        # A job that was claimed but never finished may still have a real run sitting on the box: the hub's
        # worker can die or be restarted mid-suite, and the suite it launched was detached and keeps going.
        # The button asks the box, rather than assuming.
        action = ""
        if job.get("run_name") and job.get("state") in ("abandoned", "failed", "recover failed", "recovered"):
            verb = "collect the run this job launched" if job["state"] != "recovered" else "collect again"
            action = (f"<form method=post action=\"/jobs/{esc(job.get('id'))}/recover\">"
                      f"<button type=submit class=secondary>{verb}</button></form>")
        rows.append([badge(job.get("state")), f"<code>{esc(job.get('id'))}</code>",
                     f"<code>{esc(job.get('host'))}</code>", esc(job.get("suite")),
                     f"<code>{esc(job.get('tests'))}</code>", esc(job.get("created")),
                     f"<a href='/run/{esc(job.get('host'))}/{esc(job.get('run_id'))}'>"
                     f"{esc(job.get('run_id'))}</a>{action}" if job.get("run_id") else action,
                     esc(job.get("error") or job.get("note"))])
    body.append(table(["state", "job", "host", "suite", "selection", "created", "run", "note"], rows))
    return page("jobs", "".join(body), subtitle="what the hub has been asked to run")


def resources(store: Store) -> str:
    body = ["<h2>Resources</h2><p class=note>Boxes resolve a resource as "
            "<code>cache &rarr; hub &rarr; repo copy &rarr; synthesized fallback</code>.  The hashes let a box's "
            "cached copy be compared with the hub's copy, which is the difference between 'the same file' and "
            "'a file with the same name'.</p>"]
    rows = [[f"<a href=\"/resources/{esc(e['name'])}\"><code>{esc(e['name'])}</code></a>", esc(e["bytes"]),
             f"<code>{esc(e['sha256'])}</code>"] for e in store.resources()]
    body.append(table(["name", "bytes", "sha256"], rows) if rows else "<p class=note>Nothing seeded.</p>")
    return page("resources", "".join(body), subtitle="binary inputs the suites play or place")


def manual_list(store: Store) -> str:
    body = ["<h2>Manual test registry</h2>",
            "<p class=note>Some checklist items stay manual <b>by decision</b> - a touchpad's 'works as "
            "expected' half is not something a virtual mouse can answer.  Registering here starts the box's "
            "evidence collector (witnesses + version block) for the duration of the human session, and the "
            "finding is recorded against it.</p>",
            "<form method=post action=/manual/register class=panel>"
            "<input name=box placeholder='box (10.17.x.x)' size=18 required> "
            "<input name=operator placeholder='who is testing' size=16 required> "
            "<input name=items placeholder='item ids, comma separated' size=48 required> "
            "<button type=submit>register and start evidence</button></form>"]
    rows = []
    for entry in store.manuals():
        verdicts = entry.get("verdicts") or {}
        summary = " ".join(f"{item}={verdict}" for item, verdict in sorted(verdicts.items())) or "-"
        rows.append([f"<a href=\"/manual/{esc(entry.get('id'))}\"><code>{esc(entry.get('id'))}</code></a>",
                     f"<code>{esc(entry.get('box'))}</code>", esc(entry.get("operator")),
                     esc(entry.get("started")), esc(entry.get("ended")), badge(entry.get("state")),
                     esc(summary), esc(", ".join(entry.get("items") or []))])
    body.append(table(["id", "box", "operator", "started", "ended", "state", "verdicts", "items"], rows)
                if rows else "<p class=note>Nothing registered.</p>")
    return page("manual tests", "".join(body), subtitle="the half that needs a person")


def verdict_badge(verdict: Any) -> str:
    """A person's word for what they saw, coloured by meaning - and `cannot tell` stays grey."""
    kind = {"works": "passed", "broken": "failed"}.get(str(verdict), "unknown")
    return f"<span class='badge {kind}'>{esc(verdict)}</span>"


def manual_entry(store: Store, entry_id: str) -> str:
    entry = store.manual(entry_id)
    if not entry:
        return page(f"manual {entry_id}", banner("no such manual session",
                                                " - it was never registered, or its file cannot be read"))
    versions = entry.get("versions") or {}
    body = [f"<h2>Manual session <code>{esc(entry_id)}</code> {badge(entry.get('state'))}</h2>"]
    body.append(facts([
        ("box", f"<code>{esc(entry.get('box'))}</code>"),
        ("operator", esc(entry.get("operator"))),
        ("started", esc(entry.get("started"))),
        ("ended", esc(entry.get("ended"))),
        ("state", badge(entry.get("state"))),
        ("items", f"<code>{esc(', '.join(entry.get('items') or []))}</code>"),
    ]))
    if versions:
        body.append("<h2>Version evidence at registration</h2>")
        body.append(table(["package", "installed", "commit"],
                          [[esc(package), f"<code>{esc(item.get('installed'))}</code>",
                            f"<code>{esc(item.get('commit'))}</code>"]
                           for package, item in versions.items()]))
    body.append(f"<details><summary>{esc(entry.get('versions_command') or version_evidence_text())}"
                f" - verbatim</summary><pre>{esc(entry.get('versions_raw'))}</pre></details>")
    if entry.get("witnesses"):
        body.append("<h2>Witnesses collected during the session</h2><pre>"
                    + esc("\n".join(f"{k}: {v}" for k, v in entry["witnesses"].items())) + "</pre>")
    body.append("<h2>Findings</h2>")
    finding_rows = [[f"<code>{esc(item_id)}</code>", verdict_badge(verdict),
                     esc((entry.get("notes") or {}).get(item_id))]
                    for item_id, verdict in sorted((entry.get("verdicts") or {}).items())]
    if finding_rows:
        body.append(table(["item", "verdict", "note"], finding_rows))
    else:
        body.append("<p class=note>No finding recorded yet: this is a session in progress, not a result.</p>")
    body.append("<form method=post action=\"/manual/" + esc(entry_id) + "/record\" class=panel>"
                "<input name=item placeholder='item id' size=40 required> "
                "<select name=verdict><option>works</option><option>broken</option>"
                "<option>cannot tell</option></select> "
                "<input name=note placeholder='what you saw' size=40> "
                "<button type=submit>record finding</button></form>")
    if entry.get("state") != "closed":
        body.append(f"<form method=post action=\"/manual/{esc(entry_id)}/close\">"
                    "<button type=submit class=secondary>close session (stops the box collector)</button>"
                    "</form>")
    body.append(f"<p><a href=\"/bundle/{esc(entry.get('box'))}/{esc(entry.get('evidence_run'))}/\">"
                "evidence bundle</a></p>")
    return page(f"manual {entry_id}", "".join(body), subtitle="one observed item")


def directory_listing(title: str, base_url: str, names: list[str]) -> str:
    body = [f"<h2>{esc(title)} <span class=note>({len(names)} files)</span></h2>",
            "<ul>" + "".join(f"<li><a href=\"{base_url}/{esc(name)}\"><code>{esc(name)}</code></a></li>"
                             for name in names) + "</ul>"]
    return page(title, "".join(body), subtitle="files in this directory")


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
        body.append(banner("saved.", " The next job pushed to a box carries these values, and that job's run "
                                    "page records them.", ok=True))
    path = store.config_path()
    if document.get("_unreadable"):
        body.append(f"<div class='banner'>{esc(document['_unreadable'])} - every value below reads as unset, "
                    "which is what an unreadable file looks like from here.  Fix the file before trusting a "
                    "run's vision results.</div>")
    else:
        body.append(f"<p class=note>Stored at <code>{esc(path)}</code> (mode 0600, on the pooled dataset, so "
                    "it is in the store's snapshots).  This is the document a box receives as "
                    "<code>~/gui-testing/config.json</code> before a hub job starts its suite.</p>")

    rows = []
    for spec in hubconfig.FIELDS:
        value = hubconfig.dig(document, spec["path"])
        label = f"{esc(spec['label'])}<br><code>{esc(spec['path'])}</code>"
        if spec["kind"] == "secret":
            fingerprint = hubconfig.secret_fingerprint(document, spec["path"])
            if fingerprint:
                current = (f"<code>set ({esc(fingerprint)})</code><br>"
                           "<input type=password name=" + esc(spec["path"]) + " placeholder='replace' "
                           "autocomplete=off> "
                           "<label><input type=checkbox name=clear:" + esc(spec["path"]) + "> remove</label>")
            else:
                current = ("<em>not set</em><br><input type=password name=" + esc(spec["path"]) +
                           " placeholder='set' autocomplete=off>")
        elif spec["kind"] == "choice":
            options = "".join(f"<option value='{esc(choice)}'{selected(value, choice)}>"
                              f"{esc(choice or '(harness default)')}</option>"
                              for choice in spec["choices"])
            current = f"<select name={esc(spec['path'])}>{options}</select>"
        else:
            shown = "" if value is None else value
            current = f"<input name={esc(spec['path'])} value=\"{esc(shown)}\" size=32>"
            if value is None:
                current += (f"<br><span class=note>not set - the harness uses its own default"
                            + (f" ({esc(spec['default'])})" if spec.get("default") else "") + "</span>")
        rows.append([label, current, f"<span class=note>{esc(spec['help']) or '&nbsp;'}</span>"])
    body.append("<h2>Settings</h2>")
    body.append(table(["setting", "value", "what it is for"], rows))
    body.append("<form method=post action=\"/config\"><button type=submit>save settings</button> "
                "<span class=note>blank removes a setting; the provider's address must be non-empty for "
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
                f"<p class=note>Redacted: secrets never leave the store over HTTP.  The ssh push to a lab box "
                f"carries the whole document, because the box's harness is what reads the key.  Hash of the "
                f"redacted document: <code>{esc(hubconfig.document_sha256(document))}</code>, which is recorded "
                "in every run this hub starts.</p>")
    seen_by_run = json.dumps(hubconfig.summary(document), sort_keys=True)
    body.append(f"<p class=note>As a run sees it: {esc(seen_by_run)}</p>")
    return page("settings", "".join(body), subtitle="the rig every job runs against")


def selected(value: Any, choice: Any) -> str:
    return " selected" if (value or "") == (choice or "") else ""
