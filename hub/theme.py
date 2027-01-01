"""The hub's design system: one stylesheet, one set of building blocks, no build step and no CDN.

Why this file exists separately
-------------------------------
The hub is a database of verdicts, and a database you cannot browse is a pile of files.  Every page here is built
from the same parts - `page`, `badge`, `strip`, `banner`, `table`, `facts` - so that one status means one colour
and one shape everywhere, and so that a change to the look is one change rather than fifteen.

There is no JavaScript build and no external asset on purpose.  `SCRIPT` is a handful of lines: it filters a
table as you type and keeps the current time in the footer honest.  A hub that only renders on a machine with a
network and a node toolchain is a hub that cannot be trusted to report on a network.

The markup obeys the same three rules the harness's reports obey:

* a number is always labelled with what it counted - "30 items passed" and "118 items recorded" are different
  claims and are shown as different columns;
* absence is written as absence - "no bundle collected", never "nothing failed", and "not recorded", never
  "passed";
* the hub's own failures stay visible and stay its own, and are never allowed to read as a result about a product.
"""

from __future__ import annotations

import html
import time
from typing import Any

# ---------------------------------------------------------------------------------
# palette and type
# ---------------------------------------------------------------------------------

#: One status, one colour, everywhere: a verdict that is green on a run page is green in the history table.
#: The neutral tones carry the states that are **not** verdicts - `not_run` has its own colour precisely so it
#: cannot be mistaken for `passed`.
CSS = """
:root {
  --bg: #0e1116; --panel: #161b23; --panel-2: #1c2430; --line: #2a3543; --ink: #e6edf3;
  --ink-dim: #97a6b8; --ink-faint: #6d7d90; --accent: #4f9cf9; --accent-ink: #0b1220;
  --passed: #3fb950; --failed: #f85149; --skipped: #d29922; --unknown: #8b949e; --notrun: #6f5fc4;
  --radius: 10px; --gap: 14px; --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
/* Two things made these pages read as a wall: every level of text was about the same size, and long paragraphs
   ran the full 1180px, which is ~150 characters a line - past the point where the eye finds the next line.  So the
   body is a touch larger and airier, prose is given a measure, and the section heading gets space above it instead
   of competing with the table under it. */
body { margin: 0; background: var(--bg); color: var(--ink); font: 15.5px/1.62 system-ui, sans-serif; }
main p, main .note, main .lede, main .banner { max-width: 78ch; }
a { color: var(--accent); text-decoration: none; }
a:hover, a:focus { text-decoration: underline; }
code, pre, .mono { font-family: var(--mono); font-size: 13px; }
pre { background: var(--panel-2); border: 1px solid var(--line); border-radius: var(--radius);
      padding: 10px 12px; overflow: auto; max-height: 26em; }
/* One action, findable without scanning: the dashboard's only control, and it is a link, not a form. */
p.action { margin: 4px 0 26px; }
a.button { display: inline-block; padding: 9px 16px; background: var(--accent); color: var(--accent-ink);
           border-radius: var(--radius); font-weight: 600; }
a.button:hover, a.button:focus { text-decoration: none; background: #6cb0ff; }
header.top { position: sticky; top: 0; z-index: 5; background: #0b0f14;
             border-bottom: 1px solid var(--line); }
header.top .bar { display: flex; align-items: center; gap: 18px; padding: 10px 22px; flex-wrap: wrap; }
.brand { font-weight: 650; letter-spacing: .3px; white-space: nowrap; }
nav.main { display: flex; gap: 2px; flex-wrap: wrap; }
nav.main a { padding: 6px 11px; border-radius: 999px; color: var(--ink-dim); font-size: 14px; }
nav.main a:hover { background: var(--panel-2); color: var(--ink); text-decoration: none; }
nav.main a[aria-current=page] { background: var(--accent); color: var(--accent-ink); font-weight: 600; }
/* The nav's three questions, each labelled, so the nav itself teaches the hierarchy instead of assuming it. */
nav.main .ngroup { display: flex; gap: 2px; align-items: center; flex-wrap: wrap;
                   border-left: 1px solid var(--line); padding-left: 10px; margin-left: 4px; }
nav.main .nlabel { color: var(--ink-faint); font-size: 11px; text-transform: uppercase;
                   letter-spacing: .07em; margin-right: 4px; }
nav.crumbs { color: var(--ink-faint); font-size: 13px; margin: 0 0 8px; }
nav.crumbs a { color: var(--ink-dim); }
nav.crumbs b { color: var(--ink); font-weight: 600; }
/* A drill-down level: a heading that is also the page's own description of what one row of it means. */
.ladder { color: var(--ink-dim); font-size: 13px; }
.ladder b { color: var(--ink); }
main { padding: 24px 26px 70px; max-width: 1180px; }
h1 { font-size: 26px; margin: 0 0 6px; }
/* A heading is a shelf, not a second table.  Three levels used to sit at 15px each, so a page of nine sections
   read as one long list; now the section label is smaller than its rows but separated from them by space, and a
   sub-heading is larger than its rows. */
h2 { font-size: 12.5px; margin: 42px 0 10px; color: var(--ink-faint); text-transform: uppercase;
     letter-spacing: .11em; }
h2:first-of-type { margin-top: 18px; }
h3 { font-size: 16.5px; font-weight: 620; margin: 26px 0 8px; }
p.sub, .note { color: var(--ink-dim); margin: 0 0 16px; }
.note { font-size: 13.5px; line-height: 1.55; }
footer { color: var(--ink-faint); font-size: 12.5px; margin-top: 40px; border-top: 1px solid var(--line);
         padding-top: 12px; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius);
        padding: 14px 16px; margin: 0 0 var(--gap); }
.cards { display: grid; gap: var(--gap); grid-template-columns: repeat(auto-fill, minmax(268px, 1fr)); }
.metric { font-size: 30px; font-weight: 620; line-height: 1.1; }
.metric small { font-size: 12px; color: var(--ink-dim); font-weight: 500; display: block;
                text-transform: uppercase; letter-spacing: .07em; }
.row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.spacer { flex: 1; }
/* Wide tables are where these pages get their density: seven columns in 1180px is ~160px each, so a cell that
   holds a sentence wraps to four lines and the row stops reading as one fact.  The answer here is row height and
   striping, not a horizontal scroll: a wrapper would become the sticky containing block and the column headers
   would stop following a long table down the page, which is the one thing that makes a 36-row table usable. */
table { width: 100%; border-collapse: collapse; margin: 4px 0 10px; }
th, td { text-align: left; padding: 9px 11px; border-bottom: 1px solid var(--line);
         vertical-align: top; }
th { color: var(--ink-dim); font-size: 12px; text-transform: uppercase; letter-spacing: .06em;
     position: sticky; top: 44px; background: var(--bg); }
/* Two columns that carry an identifier rather than a sentence.  Without a width, the longest version string in the
   store decides where `cosmic-settings 1.12.0~1798469446~26.04~081599f` wraps, and a build name broken over three
   lines stops being the one thing a row should be easy to read. */
col.build { width: 25rem; }
col.machine { width: 9rem; }
tr:hover td { background: #141a22; }
table.striped tbody tr:nth-child(even) td { background: #12171f; }
table.striped tbody tr:nth-child(even):hover td { background: #17202b; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
td.nowrap, th.nowrap { white-space: nowrap; }
table.compact td, table.compact th { padding: 7px 10px; }
/* An identifier that carries a program and a version is longer than the column that used to hold a timestamp.
   Breaking it is better than the alternative: a wide code cell pushes the rest of the row out of the window, and a
   reader cannot see the counts beside it. */
table td code { overflow-wrap: anywhere; word-break: break-all; }
.badge { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 12px;
         font-weight: 620; border: 1px solid transparent; white-space: nowrap; }
.b-passed { background: #12261a; color: var(--passed); border-color: #1d3b28; }
.b-failed { background: #2b1416; color: var(--failed); border-color: #4d1f22; }
.b-skipped, .b-deselected { background: #2a2110; color: var(--skipped); border-color: #463518; }
.b-unknown, .b-none { background: #1e242c; color: var(--unknown); border-color: #2f3946; }
.b-not_run, .b-notrun { background: #1d1b30; color: #a99df0; border-color: #322e52; }
.b-running { background: #10233a; color: var(--accent); border-color: #1d3c60; }
.strip { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 0 0 12px; }
.chip { border: 1px solid var(--line); border-radius: 999px; padding: 3px 10px; font-size: 13px;
        background: var(--panel); color: var(--ink-dim); }
.chip b { color: var(--ink); font-variant-numeric: tabular-nums; }
.banner { border-left: 3px solid var(--failed); background: #1b1214; padding: 10px 14px;
          border-radius: 0 var(--radius) var(--radius) 0; margin: 0 0 var(--gap); }
.banner.ok { border-left-color: var(--passed); background: #101a13; }
.banner.info { border-left-color: var(--accent); background: #101720; }
/* The QA export: upstream's checklist, marked, with its nesting kept.  The marks are text, not colour, so a
   printed or copied export still says which lines were proven.  A line is three tiers of type - the claim at
   reading size, its reason smaller and dim, the links smallest - so the eye can scan for the unchecked ones
   without reading the evidence for all 36 lines first. */
.qagroup { margin: 0 0 22px; }
.qagroup h3 { margin: 22px 0 4px; }
ul.qa-list { list-style: none; margin: 0; padding: 0; }
ul.qa-list li.qa { padding: 7px 0; border-bottom: 1px solid #191d23; }
.qamark { display: inline-block; width: 1.4em; font-size: 16px; color: var(--unknown); }
.qachecked .qamark { color: var(--passed); }
.qatext { color: var(--ink); }
.qareason, .qalinks { display: block; margin: 3px 0 0 1.4em; }
.qareason { color: var(--ink-dim); font-size: 13.5px; }
.qachecked .qareason { color: var(--ink-faint); }
.qalinks { font-size: 13px; color: var(--ink-faint); }
.qalinks a { color: var(--ink-dim); }
.facts { display: grid; grid-template-columns: max-content 1fr; gap: 4px 14px; margin: 0 0 10px;
         font-size: 14px; }
.facts dt { color: var(--ink-dim); }
.facts dd { margin: 0; word-break: break-word; }
dl.facts { margin: 0; }
form.inline { display: flex; gap: 8px; align-items: end; flex-wrap: wrap; }
label { font-size: 12px; color: var(--ink-dim); display: block; margin-bottom: 3px; }
input[type=text], input[type=search], input[type=password], select, textarea {
  background: var(--panel-2); color: var(--ink); border: 1px solid var(--line);
  border-radius: 8px; padding: 7px 9px; font: inherit; }
input[type=search] { min-width: 240px; }
input[type=submit], button { background: var(--accent); color: var(--accent-ink); border: 0;
  border-radius: 8px; padding: 8px 14px; font: inherit; font-weight: 620; cursor: pointer; }
input[type=submit].quiet, button.quiet { background: var(--panel-2); color: var(--ink);
  border: 1px solid var(--line); font-weight: 500; }
details { border: 1px solid var(--line); border-radius: var(--radius); margin: 0 0 10px;
          background: var(--panel); }
details > summary { cursor: pointer; padding: 9px 13px; color: var(--ink-dim); font-size: 14px; }
details[open] > summary { border-bottom: 1px solid var(--line); color: var(--ink); }
details > *:not(summary) { margin-left: 13px; margin-right: 13px; }
.timeline { list-style: none; margin: 0; padding: 0; }
.timeline li { border-left: 2px solid var(--line); padding: 0 0 12px 14px; margin-left: 4px; }
.timeline li b { display: block; }
.dot { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 6px; }
.dot-passed { background: var(--passed); } .dot-failed { background: var(--failed); }
.dot-skipped { background: var(--skipped); } .dot-unknown { background: var(--unknown); }
.dot-not_run, .dot-notrun { background: var(--notrun); }
.evid { display: flex; gap: 6px; flex-wrap: wrap; }
.evid a { border: 1px solid var(--line); border-radius: 6px; padding: 1px 7px; font-size: 12px;
          background: var(--panel-2); }
.pct { height: 5px; border-radius: 3px; background: var(--line); overflow: hidden; min-width: 70px; }
.pct > i { display: block; height: 100%; background: var(--passed); }
.dim { color: var(--ink-dim); }
.nowrap { white-space: nowrap; }
.right { text-align: right; }
img.frame { max-width: 100%; border: 1px solid var(--line); border-radius: var(--radius); }
@media (prefers-reduced-motion: no-preference) { .live { animation: blink 2.4s infinite; } }
@keyframes blink { 50% { opacity: .35; } }
"""

#: Client-side, and only the two things a server-rendered page cannot do by itself: filter a table you are
#: already looking at, and keep "state as of" honest against the viewer's clock.  Nothing here decides what a
#: verdict means - that stays in the record and the server.
#: Header text that also names a layout, spelled out rather than inferred from the first word: three other tables
#: have a column called `build` and it holds an A/B chip, so a rule that guessed would make those 25rem wide.
#: The two run tables are the only ones whose `build`/`machine` columns carry an identifier rather than a sentence.
COLUMN_CLASSES = {"build the box reported": "build", "machine": "machine"}

SCRIPT = """
function filterTable(input) {
  var needle = input.value.trim().toLowerCase();
  var card = input.closest('.card'); if (!card) { return; }
  var rows = card.querySelectorAll('table tbody tr'), shown = 0;
  rows.forEach(function (row) {
    var hit = !needle || row.textContent.toLowerCase().indexOf(needle) >= 0;
    row.hidden = !hit; if (hit) { shown++; }
  });
  var out = card.querySelector('.filter-count');
  if (out) { out.textContent = needle ? (shown + ' of ' + rows.length + ' rows match')
                                       : (rows.length + ' rows'); }
}
document.addEventListener('input', function (e) {
  if (e.target.matches('input[data-filter]')) { filterTable(e.target); }
});
"""

#: The nav, in workflow order, as the redesign spec (issue #1, section 4) asks for it.
#:
#: Asked on 2026-12-29 - "the way the data is organized is garbage ... we need a more organized presentation and
#: organizational hierarchy" - and the old nav was part of that: `Checklist`, `Coverage`, `Items`, `Runs`, `Boxes`,
#: `Jobs`, `Manual` on one line, as if they were seven views of one thing.  They were, and the redesign names what
#: replaced them: the work itself - the campaign you are testing, the checklist it answers, the boxes it runs on,
#: the runs that came before - and then the hub's own setup.
#:
#: Every label matches its URL, which is acceptance criterion 8's first half: a nav item called `Runs` pointing at
#: `/history` is a page that renamed itself and left the nav behind.
#:
#: `NAV` stays as the flat sequence the groups are built from: `/campaigns` is separate because it is the top of the
#: ladder rather than one rung, and pins and the claims gate read it as the set of reachable pages.
NAV_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("work", (("/campaigns", "Campaigns"), ("/checklists", "Checklists"), ("/boxes", "Boxes"),
              ("/history", "History"))),
    ("the hub", (("/settings", "Settings"),)),
)

NAV: tuple[tuple[str, str], ...] = (("/campaigns", "Campaigns"),) + tuple(
    entry for _group, entries in NAV_GROUPS for entry in entries)

#: The brand is the site's name, not a page's: it points at the campaigns home, which is the hub's front door, and
#: it says what the hub is rather than naming a lab machine.
BRAND = ("/campaigns", "GUI testing hub")


def _crumbs_html(crumbs: tuple[tuple[str | None, str], ...]) -> str:
    """Where this page sits in the ladder, with every step above it clickable.

    A hierarchy you cannot see is not a hierarchy.  Each page names its own parents, so the page that took four
    clicks to reach also says how to get back - and a reader who arrived by a bookmark can still climb out.
    """
    if not crumbs:
        return ""
    parts = []
    for href, label in crumbs:
        parts.append(f'<a href="{esc(href)}">{esc(label)}</a>' if href else f'<b>{esc(label)}</b>')
    return '<nav class=crumbs aria-label="where you are">' + " <span aria-hidden=true>›</span> ".join(parts) + "</nav>"


def page(title: str, body: str, *, subtitle: str = "", current: str = "",
         crumbs: tuple[tuple[str | None, str], ...] = (),
         stamp: str | None = None, refresh: int | None = None) -> str:
    """One full document.

    `current` marks the nav item so a reader always knows which page they are on; `crumbs` names the pages above
    this one; `stamp` states when the data behind the page was read, which is the honest version of "live" - a
    page built from files on disk is a snapshot, and saying the time makes it a dated snapshot rather than an
    implied live feed.  `refresh` is only used while something is genuinely in flight.
    """
    stamp = stamp or time.strftime("%Y-%m-%dT%H:%M:%S%z")
    groups = []
    for label, entries in NAV_GROUPS:
        links = "".join(
            f'<a href="{href}"{" aria-current=page" if href == current else ""}>{esc(name)}</a>'
            for href, name in entries)
        groups.append(f'<span class=ngroup><span class=nlabel>{esc(label)}</span>{links}</span>')
    brand = f'<a class=brand href="{BRAND[0]}"' \
            f'{" aria-current=page" if current == BRAND[0] else ""}>{esc(BRAND[1])}</a>'
    head = f"<meta http-equiv=refresh content='{refresh}'>" if refresh else ""
    #: The tab title carries no lab identity: this hub's own settings name a Wi-Fi network whose name is the same word
    #: the vendor's products are called, and anything written into this repository - a page title included - has to be
    #: safe to publish.  "GUI testing hub" says what the page is without repeating something that is also an SSID.
    return f"""<!doctype html>
<html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1">
<title>{esc(title)} · GUI testing hub</title><style>{CSS}</style>{head}
<body>
<header class=top><div class=bar>
  {brand}<nav class=main>{"".join(groups)}</nav>
</div></header>
<main>{_crumbs_html(crumbs)}<h1>{esc(title)}</h1>{f'<p class=sub>{esc(subtitle)}</p>' if subtitle else ''}
{body}
</main>
<footer>State as of <span class=nowrap>{esc(stamp)}</span> · every verdict on this page was read from a file on
the hub's storage, never inferred · <a href="/glossary">what each status word means</a> ·
<span class=mono>system76-power · cosmic-settings</span></footer>
<script>{SCRIPT}</script></body></html>"""


def esc(value: Any) -> str:
    """Escape for HTML.  `None` becomes an em dash, because an empty cell reads as "no" and a dash reads as
    "not stated"."""
    if value is None:
        return "—"
    return html.escape(str(value), quote=True)


#: Verdicts and states that are not verdicts, each with its own class.  `not_run` and `deselected` are listed
#: here so they are coloured differently from `passed`: a suite that skipped an item is not a suite that proved it.
#:
#: These are the harness's and the store's older words.  The glossary's words - the verdicts, comparison classes,
#: absence reasons and states in `hub.vocabulary` - are coloured by **meaning** instead, through the table below,
#: which is the one colour rule the redesign asks for: green only for `passed`/`proven`, red only for
#: `failed`/`regression`, amber for unsure and waiting, grey for absence.  A reader who learns one colour can read
#: any page, which is the point of keeping the two tables apart: the old words name a record's state, the new words
#: name what a verdict means.
_BADGE_CLASS = {
    "passed": "b-passed", "failed": "b-failed", "skipped": "b-skipped",
    "deselected": "b-deselected", "unknown": "b-unknown", "not_run": "b-not_run",
    "not recorded": "b-not_run", "none": "b-none", "running": "b-running",
    "queued": "b-unknown", "done": "b-passed", "abandoned": "b-failed",
}

#: The four colours, under the names `hub.vocabulary.colour()` returns them by.
_COLOUR_CLASS = {"passed": "b-passed", "failed": "b-failed", "unknown": "b-unknown", "notrun": "b-notrun"}


def badge(status: Any) -> str:
    """A status word, in the colour that word means - never a colour of its own choosing.

    A status the glossary defines gets its colour from the glossary, so `proven` is green and `regression` is red
    on every page at once.  A status only a record uses (a job's `queued`, a bundle's `deselected`) keeps its own
    class.  Anything unknown is amber rather than green: a page that cannot tell shows that it cannot tell.
    """
    from hub import vocabulary as words

    shown = "not recorded" if status is None else str(status)
    term = shown.strip().lower()
    if term in words.COLOUR:
        klass = _COLOUR_CLASS[words.colour(term)]
    else:
        klass = _BADGE_CLASS.get(term.replace(" ", "_"), "b-unknown")
    return f'<span class="badge {klass}">{esc(shown)}</span>'


def dot(status: Any) -> str:
    """The same colour vocabulary as `badge`, for places where a word would be noise (a timeline)."""
    key = str(status if status is not None else "not recorded").strip().lower().replace(" ", "_")
    return f'<span class="dot dot-{_BADGE_CLASS.get(key, "b-unknown")[2:]}"></span>'


def strip(summary: dict[str, Any], *, extra: dict[Any, str] | None = None) -> str:
    """The pytest counts, each labelled with what it counted.

    `deselected` and `not_run` are shown, not folded into "passed": a run of `-k "audio or sound"` that ran 30 of
    409 items is a different claim from a suite pass, and the two must not look alike.  `extra` maps a **label to
    a value** for the counts that are not pytest's - `{"runs in the store": 7}`.  Keyed by label on purpose: keyed
    by value, two counts that happen to agree collapse into one chip and one label disappears, which is how a
    dashboard ends up printing a bare number that means nothing.
    """
    parts: list[str] = []
    for key, label in (("passed", "items passed"), ("failed", "items failed"),
                       ("skipped", "skipped"), ("deselected", "deselected"),
                       ("error", "errors"), ("not_run", "not run")):
        if summary.get(key) is not None:
            parts.append(f'<span class="chip"><b>{esc(summary[key])}</b> {esc(label)}</span>')
    for label, value in (extra or {}).items():
        parts.append(f'<span class="chip"><b>{esc(value)}</b> {esc(label)}</span>')
    joined = "".join(parts) or '<span class="chip">no counts recorded</span>'
    return f'<div class=strip>{joined}</div>'


def banner(head: str, detail: str = "", *, ok: bool = False, info: bool = False) -> str:
    kind = " ok" if ok else (" info" if info else "")
    return f'<div class="banner{kind}"><b>{esc(head)}</b>' \
           f'{f"<div class=note>{esc(detail)}</div>" if detail else ""}</div>'


def table(headers: list[str], rows: list[list[str]], *, empty: str = "nothing recorded",
          compact: bool = False, striped: bool | None = None) -> str:
    """A table, or a sentence.  The sentence matters: an empty table looks like "no rows exist" and a sentence
    can say which of the two it is.

    A header word that is also a CSS name (`build`, `machine`) adds a class to its column, so the columns that carry
    an identifier can be given a width instead of letting the longest string in the store wrap them to ribbons.
    """
    if not rows:
        return f'<p class=note>{esc(empty)}</p>'
    head = ""
    for header in headers:
        attribute = ' class="n"' if header.startswith("#") else ""
        head += f"<th{attribute}>{esc(header.lstrip('#'))}</th>"
    # A column whose name is a layout name gets a `<col>` with that class, so the columns carrying an identifier
    # can be given a width without every caller having to know about it.  `<col>` is the only place a width can go
    # that applies to the whole column: cells arrive here as opaque strings from 30 different builders.
    columns = "".join(f'<col class="{COLUMN_CLASSES[header]}">' if header in COLUMN_CLASSES else "<col>"
                      for header in headers)
    # Every cell is an element, and that is not a cosmetic detail.  HTML5 does not wrap loose text inside a `<tr>`
    # in a cell: it foster-parents it **out of the table**, before it.  Until 2026-12-30 this function joined bare
    # cell strings, so every table on the hub rendered as an empty grid with its contents run together above it -
    # which is exactly the wall of text the dashboard was criticised for ("…on 10.17.90.12011 min deploy →
    # collect38 items38 passed…"), and why no column, no row height and no striping ever took effect.  A caller
    # that already wrote its own `<td>` is left alone rather than double-wrapped.  No page does that since
    # section 8 retired the manual-entry form; a manual session writes its own table in `session_page`.
    body = "".join("<tr>" + "".join(cell if cell.lstrip().lower().startswith("<td") else f"<td>{cell}</td>"
                                    for cell in row) + "</tr>" for row in rows)
    # Striping is for the long tables - `/history`, a campaign's comparison, a 36-row checklist - where the eye has to
    # carry a row across six columns.  On a two-row table it is noise, so the default is by length, and a caller that
    # knows better can say so.  There is deliberately no scroll wrapper: a wrapper makes the wrapper the sticky
    # containing block, and the column headers would stop following a long table down the page.
    classes = [ "compact" if compact else "", "striped" if (len(rows) >= 8 if striped is None else striped) else "" ]
    attributes = " ".join(name for name in classes if name)
    return (f'<table class="{attributes}"><colgroup>{columns}</colgroup>'
            f'<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>')


def facts(pairs: list[tuple[str, str]]) -> str:
    """Label/value pairs.  Values are already-markup strings; the caller escapes what it got from a file."""
    rows = "".join(f"<dt>{esc(label)}</dt><dd>{value}</dd>" for label, value in pairs if value)
    return f'<dl class=facts>{rows}</dl>' if rows else '<p class=note>nothing recorded</p>'


def search_box(*, placeholder: str = "filter this table", value: str = "") -> str:
    """A filter that works without a server round-trip.  The count it prints is labelled as rows of *this*
    table, because "42 matches" out of an unknown denominator is not a number a reader can use."""
    return f'<div class=row><input type=search data-filter placeholder="{esc(placeholder)}" ' \
           f'value="{esc(value)}" aria-label="filter"> ' \
           f'<span class="note filter-count"></span><span class=spacer></span></div>'


def progress(done: int, total: int) -> str:
    """A bar, and beside it the two numbers.  A bar alone would be decoration: the reader needs to know what
    the bar is a fraction of."""
    if not total:
        return '<span class="note">no items recorded</span>'
    pct = round(100 * done / total)
    return f'<div class=row><div class=pct><i style="width:{pct}%"></i></div>' \
           f'<span class="note mono">{done}/{total} items recorded</span></div>'
