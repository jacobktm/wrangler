"""The hub's pages: a browser for a store of verdicts.

`hub.theme` holds the design system; this file holds what each page *claims*.  The claims are the part worth
reading, because they are where the harness's honesty rules get enforced in HTML:

* Every count says what it counted.  `30 passed` from `-k "audio or sound"` and `118 recorded` are both true of
  the same run and mean different things, so they appear in different columns and never replace each other.
* Absence is written as absence.  No bundle says "no bundle collected"; an item with no verdict says "not
  recorded".  Neither is ever rendered in the colour of a pass.
* The hub's own faults stay visible on the run page and stay the hub's.  A failed step, an unreadable settings
  file, a settings push that did not land - shown, and worded so they cannot be read as results about a product.
* Evidence is one click from the verdict it proves.  An item row links to the frames, witness text and logs that
  the harness recorded for it; the item page links every verdict that item ever had to the files behind it.

Nothing here invents a verdict: a page reports what a bundle, manifest, witness or job record says, and when the
record is silent it says the record is silent.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from hub import vocabulary as words
from hub.store import Store, parse_version_commit
from hub.theme import (CSS, SCRIPT, badge, banner, dot, esc, facts, page, progress, search_box, strip, table)

# Re-exported so callers (and the pins in tests/) keep the one name for "the hub's HTML".
__all__ = ["CSS", "SCRIPT", "badge", "banner", "dot", "esc", "facts", "index", "history", "items", "item",
           "page", "progress", "run", "box", "boxes", "jobs", "resources", "manual_list", "manual_entry",
           "config_page", "directory_listing", "strip", "search_box", "table", "verdict_badge", "selected",
           "campaigns_home", "campaign_page", "campaign_answers", "campaign_export_markdown", "glossary_page"]

#: The reprovision plans the hub offers in a form.  The authority on what a plan means and whether it is allowed
#: is `harness.provision.immutable.PLAN_KINDS` on the box, which builds the commands from that box's own CLI
#: grammar and refuses what it will not do; this list only names what a person may ask for.  A hub test keeps the
#: two lists from drifting apart silently, and an unknown kind is refused by the planner before it runs.
PROVISION_PLAN_KINDS = ("fresh-overlay", "switch", "reset")

#: A run's row is only as good as its newest fact; these are the states that mean "still moving".
LIVE_JOB_STATES = ("queued", "running", "recovering", "deploying")

#: What "not a pass" means, in one place.  The dashboard counts items by this and the items page filters by it, so
#: the number on the front page and the list it links to cannot drift apart.  `skipped` belongs here: it is the
#: harness recording that it declined to measure something, which is neither a pass nor a failure, and a count
#: that silently left it out would make "N items are not a pass" a smaller claim than it looks.
NOT_A_PASS = ("failed", "unknown", "error", "skipped")

#: The hub's ladder, in one place, because "organize this hierarchically" needs a stated ladder rather than nine
#: pages that each feel like the front door.  Every page's breadcrumbs are built from these levels, and the
#: dashboard prints this sentence so the shape is written down somewhere a person can read it.
#:
#: One rule per level, and one kind of thing per page: a page is a list of runs, or a list of checkboxes, or a
#: list of files - never two of those at once.  That is the fix for "no one wants to dig through so much
#: information to figure out what they're looking for": each click answers one question and shows one row type.
LADDER = (
    ("/campaigns", "the campaigns - one row per pull request, the ones with regressions first"),
    ("/campaigns/<id>", "one campaign: its two sides, every checkbox, what it found, its activity, its export"),
    ("/campaigns/<id>/checklist.md", "one campaign's QA export - the same comparison table, in markdown"),
    ("/checklists", "the checklists this hub measures against - one row per checklist"),
    ("/checklists/<suite>", "one checklist's checkboxes - one row per checkbox, in plain words"),
    ("/checklists/<suite>/<n>", "one checkbox - what it asks, what covers it, every verdict recorded for it"),
    ("/boxes", "every configured box, by model, with its state"),
    ("/history", "the runs - one row per run, with its counts"),
    ("/compare", "any two runs of one checklist, checkbox by checkbox"),
    ("/runs/<id>", "one run - what it settled, checkbox by checkbox"),
    ("/bundle/<box>/<id>/", "the files that are the proof, folder by folder"),
    ("/glossary", "the one status vocabulary every page on this site uses"),
)


def _ladder_html() -> str:
    """The ladder, written out, so a reader learns the shape once and can then navigate by expectation."""
    steps = " › ".join(f'<a href="{esc(href)}"><b>{esc(href)}</b></a> {esc(clause)}' for href, clause in LADDER)
    return (f'<p class="note ladder">How this hub is arranged, top to bottom: {steps}.  Each page lists one kind '
            'of thing; the search box in the header reaches any level from anywhere.</p>')


def _crumbs(*entries: tuple[str | None, str]) -> tuple[tuple[str | None, str], ...]:
    """Breadcrumbs for a page.  `None` as the href means "this is where you are" and renders as plain text."""
    return tuple(entries)


def _run_crumbs(host: str, run_id: str, *tail: str) -> tuple[tuple[str | None, str], ...]:
    """Dashboard › Runs › box › run › whatever page of the run you are on."""
    entries: list[tuple[str | None, str]] = [("/", "Dashboard"), ("/history", "Runs"),
                                             (f"/box/{esc(host)}", host), (f"/run/{esc(host)}/{esc(run_id)}", run_id)]
    if tail:
        entries.append((None, " › ".join(tail)))
    return tuple(entries)


def _when(value: Any) -> str:
    """A timestamp for a table cell.  Unparseable stamps are shown as they are rather than dropped: a bundle
    with a broken `created` is a fact about the bundle."""
    text = str(value or "")
    return text if text else '<span class=note>not recorded</span>'


def _verdict_of(meta: dict[str, Any]) -> str:
    return str(meta.get("run_status") or meta.get("status") or "unknown")


def _bundle_root(host: str, run_id: str) -> str:
    return f"/bundle/{esc(host)}/{esc(run_id)}"


# ---------------------------------------------------------------------------------
# campaigns - the site's front door (issue #1)
# ---------------------------------------------------------------------------------
#
# The redesign asks the hub to be organised around pull requests rather than around runs: one campaign is one PR, it
# outlives its runs, and the answer the site exists to give is the comparison - what the candidate proved against what
# the baseline proved.  Everything here reads `hub.comparison`, the one table, because acceptance criterion 7 says the
# page and the export showing different counts is a bug by definition, and the only way to make that true is for them
# to be the same call.


def manifest_for(checklists: Path | None, suite: str) -> dict[str, Any]:
    """The checklist a campaign answers, from the hub's own tree.

    A campaign with no manifest is not a campaign with an empty checklist: the hub has lost the document, and saying
    so is the difference between a page that reads "nothing to test" and one that admits it cannot ask the question.
    """
    from hub import checklist

    if not checklists:
        return {}
    manifest = checklist.load_manifest(Path(checklists), suite)
    return {} if manifest.get("_unreadable") else manifest


def campaign_answers(store: Store, checklists: Path | None = None) -> list[dict[str, Any]]:
    """One answer per campaign: its record, its comparison table, its counts and its state.

    The campaigns home, the campaign page and the campaign export all call this.  `state` and the counts come from
    the table, never from a person choosing a label, which is what keeps a campaign that found regressions from
    being marked as a failure of the hub.
    """
    from hub import campaigns

    answers: list[dict[str, Any]] = []
    for record in store.campaigns():
        answers.append(_campaign_answer(store, str(record.get("id") or ""), checklists))
    return answers


def campaign_export_markdown(store: Store, ident: str, checklists: Path | None, *, base: str = "") -> str | None:
    """One campaign's markdown export, or `None` when there is nothing to export.

    The export and the campaign page are the same table (section 5.6: if they ever disagree, that is a bug by
    definition), so this builds its rows through the same `_campaign_answer` the page renders and hands them to
    `hub.campaign_export`.  `None` means the campaign or its checklist is not here at all, and the caller says so
    rather than serving an empty document that reads as "nothing to test".
    """
    from hub import campaign_export

    record = store.campaign(ident)
    if not record.get("id"):
        return None
    answer = _campaign_answer(store, ident, checklists)
    manifest = manifest_for(checklists, str(answer.get("suite") or ""))
    if not manifest:
        return None
    return campaign_export.export(answer, manifest, base=base,
                                  machine=lambda host: store.machine(str(host or "")))


def _campaign_answer(store: Store, ident: str, checklists: Path | None, *, against: str = "") -> dict[str, Any]:
    """One campaign's answer, built the one way: the record, its suite's manifest, the jobs it started.

    `against` is passed through to `hub.campaigns.campaign_comparison`, which is the only place a side is chosen.
    A page that re-picked the runs would be a second counting rule, and section 5.6 says a page and a table that
    disagree is a bug by definition.
    """
    from hub import campaigns

    record = store.campaign(ident)
    suite = str(record.get("suite") or "")
    manifest = manifest_for(checklists, suite)
    jobs = store.jobs_for(ident)
    answer = campaigns.campaign_comparison(store, ident, manifest,
                                           running=any(str(job.get("state") or "") in LIVE_JOB_STATES for job in jobs),
                                           against=against)
    answer["jobs"] = jobs
    answer["suite"] = suite
    answer["manifest"] = manifest
    answer["manifest_items"] = len(manifest.get("items") or [])
    answer["manifest_missing"] = not manifest
    return answer


#: The order the campaigns home lists campaigns in: what needs attention, then what is waiting, then what is done.
#: A campaign is in an attention state when its comparison says the candidate made something worse, because that is
#: the question a reviewer is trying to answer, and a list sorted by recency buries it.
HOME_ORDER = (words.CAMPAIGN_WAITING_MANUAL, words.CAMPAIGN_RUNNING, words.CAMPAIGN_ERROR, words.CAMPAIGN_DRAFT,
              words.CAMPAIGN_COMPLETE)


def _campaign_needs_attention(answer: dict[str, Any]) -> bool:
    """Whether a campaign's comparison found the candidate made something worse."""
    headline = answer.get("headline") or {}
    return bool(headline.get("regressions") or headline.get("failing_both"))


def _campaign_sort_key(answer: dict[str, Any]) -> tuple[int, str]:
    """Attention first, then most recently created.  `HOME_ORDER` is the only ranking this page has."""
    state = str(answer.get("state") or "")
    rank = 0 if _campaign_needs_attention(answer) else \
        (HOME_ORDER.index(state) + 1 if state in HOME_ORDER else len(HOME_ORDER) + 1)
    return rank, str(answer.get("created") or "")


def _counts_line(headline: dict[str, Any] | None) -> str:
    """Every comparison class that exists, each labelled with what it counted.

    Printed in full even for classes at zero, because "proven 4, regression 0" is a different claim from a page that
    stayed quiet about regressions, and a reader cannot tell which happened from a count that hides its own zeros.
    """

    if not headline:
        return '<span class=note>no comparison yet: both sides need a measured run of one checklist</span>'
    counts = headline.get("counts") or {}
    parts = [f'{badge(name)} <b class=mono>{counts.get(name, 0)}</b>'
             for name in words.COMPARISON_ORDER]
    settled = headline.get("settled", 0)
    return ('<span class=row>' + ' <span class=dim aria-hidden=true>·</span> '.join(parts) + '</span>'
            f'<p class=note>{settled} of {headline.get("total", 0)} checkboxes have a comparison that is an answer; '
            'the rest are absences, and each one says why.</p>')


def campaigns_home(store: Store, *, checklists: Path | None = None) -> str:
    """The front door: the campaigns, attention first, with the latest campaign's answer on the page itself.

    Acceptance criterion 1: the proven count and the regression list for the latest campaign are visible without
    opening another page.  The list below it carries counts only, so "what needs looking at" is one screen and the
    detail of each is one click away rather than a wall.
    """

    answers = sorted(campaign_answers(store, checklists), key=_campaign_sort_key)
    body: list[str] = ['<p class=lede>Each campaign is one pull request: a candidate build, the release build it is '
                       'compared against, and the checkboxes both sides were asked about.  A campaign keeps every run '
                       'made against its branch, and the comparison is always against the newest of them.</p>']
    body.append(f'<p class=action><a class=button href="/campaigns/new">New campaign</a> '
                '<span class=note>name the repo and branch; the checklist and both build versions come from that, '
                'not from anything you type</span></p>')
    #: Live state has to reach the front door even when there are no campaigns to hang it on: a run in flight that no
    #: campaign claimed is a real thing happening on a box, and a home page that goes quiet about it reads as "nothing
    #: is running".
    unclaimed = [job for job in store.jobs() if not str(job.get("campaign") or "")
                 and str(job.get("state") or "") in LIVE_JOB_STATES]
    if unclaimed:
        body.append(banner(f"{len(unclaimed)} run(s) in flight that no campaign claimed",
                           "A run started outside a campaign - from a box page, or an older record - has no side and "
                           "no comparison, so it is listed here rather than silently missing from a campaign page. "
                           'See <a href="/history">History</a>, and the page of the box it is running on.',
                           info=True))
    if not answers:
        body.append(banner("No campaigns yet",
                           "A campaign is what this hub organises itself around: pick a pull request, and it holds "
                           "the candidate and baseline runs, the comparison, the manual sessions and the export.",
                           info=True))
        body.append(campaign_new_form(store, checklists))
        return page("Campaigns", "".join(body), current="/campaigns",
                    refresh=30 if unclaimed else None, crumbs=((None, "Campaigns"),))

    latest = max(answers, key=lambda answer: str(answer.get("created") or ""))
    body.append("<h2>Latest campaign</h2>")
    body.append(campaign_lede(latest))
    body.append(_counts_line(latest.get("headline")))
    regressions = (latest.get("headline") or {}).get("regressions") or []
    if regressions:
        body.append(f'<h3>Regressions - passed on the baseline, failed on this candidate '
                    f'({len(regressions)})</h3>')
        body.append(_attention_rows(store, latest, regressions))
    failing = (latest.get("headline") or {}).get("failing_both") or []
    if failing:
        body.append(f'<h3>Failing on both sides - not this change\u2019s doing, still broken ({len(failing)})</h3>')
        body.append(_attention_rows(store, latest, failing))
    if not regressions and not failing:
        body.append('<p class=note>Nothing in this campaign came out worse on the candidate.</p>')

    body.append(f'<h2>All campaigns ({len(answers)})</h2>')
    rows = []
    for answer in answers:
        campaign = answer.get("campaign") or {}
        counts = (answer.get("headline") or {}).get("counts") or {}
        rows.append([
            f'<a href="/campaigns/{esc(answer.get("id"))}">{esc(_campaign_label(campaign))}</a>',
            badge(str(answer.get("state") or "")),
            f'{counts.get(words.PROVEN, 0)} / {counts.get(words.REGRESSION, 0)}',
            f'{len(answer.get("candidate_runs") or [])}',
            f'{_when(campaign.get("created"))}',
        ])
    body.append(table(["campaign", "state", "proven / regression", "runs", "opened"], rows))
    body.append('<p class=note>`proven / regression` are the two numbers a reviewer acts on. Every other class, and '
                'what each one means, is on the campaign page and in the '
                '<a href="/glossary">glossary</a>.</p>')
    body.append(campaign_new_form(store, checklists))
    return page("Campaigns", "".join(body), current="/campaigns",
                refresh=30 if unclaimed else None, crumbs=((None, "Campaigns"),))


def campaigns_home_prefill(store: Store, checklists: Path | None) -> list[dict[str, Any]]:
    """The answers this page is built from, as one call the pins can also make."""
    return campaign_answers(store, checklists)


def _campaign_label(campaign: dict[str, Any]) -> str:
    """A campaign's name in human words: the PR, not an identifier.

    Acceptance criterion 8: an IP address or a timestamp never titles a page.  The repo and branch are what a person
    would call this work, and the branch is the part that stays constant while the candidate's commit hash moves.
    """
    repo = str(campaign.get("repo") or "")
    branch = str(campaign.get("branch") or "")
    if repo and branch:
        return f"{repo} · {branch}"
    return repo or branch or str(campaign.get("id") or "unnamed campaign")


def campaign_lede(answer: dict[str, Any]) -> str:
    """The one-line answer at the top of a campaign: its state, in words, plus what is holding it open."""
    campaign = answer.get("campaign") or {}
    head = f"{_campaign_label(campaign)} · {answer.get('state')}"
    note = str(answer.get("status_note") or "")
    if str(answer.get("state") or "") == "error" and not note:
        note = "a side or a collection failed in a way that needs a decision"
    return banner(head, note, ok=not answer.get("side_missing") and not answer.get("failures"))


def _attention_rows(store: Store, answer: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    """The lines a campaign got wrong, each linking to both sides' evidence.

    One click from a verdict to its proof is acceptance criterion 6, so both sides are linked here rather than
    "open the campaign and find them yourself".
    """
    out = []
    for row in rows:
        out.append([f'{row.get("n")}',
                    _checkbox_text(row),
                    _side_verdict(store, answer.get("baseline"), row, "baseline"),
                    _side_verdict(store, answer.get("candidate"), row, "candidate"),
                    badge(str(row.get("comparison"))),
                    esc(row.get("reason"))])
    return table(["#", "checkbox", "baseline (A)", "candidate (B)", "comparison", "what that means"], out)


def _checkbox_text(row: dict[str, Any]) -> str:
    """The upstream line, in upstream's words, with our own lines labelled as ours."""
    text = esc(row.get("checkbox") or "")
    if not row.get("upstream", True):
        text += ' <span class=note>(our line, not upstream\u2019s)</span>'
    return text


def _item_evidence(store: Store, host: str, run_id: str, item_id: str) -> str:
    """One coverage id's evidence folder as a link, or as a sentence when the folder is not there.

    A link that 404s is a page claiming evidence it does not have.  A bundle whose manifest names an id whose folder
    did not arrive is the hub losing evidence, and that is what gets said - not a missing link, and not a sentence
    that reads like a result about the software under test.
    """
    folder = store.run_dir(host, run_id) / "bundle" / "items" / str(item_id)
    if not folder.is_dir():
        return f'{esc(item_id)} <span class=note>(no evidence folder in this bundle)</span>'
    return f'<a href="{_bundle_root(host, run_id)}/items/{esc(item_id)}">{esc(item_id)}</a>'


def _side_verdict(store: Store, side: dict[str, Any] | None, row: dict[str, Any], which: str) -> str:
    """A side's verdict for one checkbox, linked to the evidence that recorded it.

    The link goes to the coverage folder in that run's bundle - the frames, witness text and logs for those ids -
    because a verdict that takes two clicks to check is a verdict a reviewer will not check.

    A line a person settled is linked to the session that settled it, and to whatever was captured while they were
    doing it.  Both are one click, like a test's evidence folder: "a person said so" is a claim about a person's
    observation, and the note and the capture are what make it checkable.
    """
    if not side or not side.get("run_id"):
        return f'<span class=note>{esc(words.NO_VERDICT)}: no run on this side</span>'
    verdict = row.get(which)
    if verdict is None:
        reason = str(row.get("absence") or "no verdict recorded on this side")
        return badge(words.NO_VERDICT) + f' <span class=note>{esc(reason)}</span>'
    host, run_id = str(side.get("host") or ""), str(side.get("run_id") or "")
    ids = (row.get("evidence") or {}).get(f"{which}_ids") or []
    links = [_item_evidence(store, host, run_id, str(name)) for name in ids]
    for record in (row.get("manual") or {}).get(which) or []:
        session = str(record.get("session") or "")
        links.append(f'<a href="/sessions/{esc(session)}">the session that recorded this</a>')
        for path in record.get("evidence") or []:
            links.append(f'<a href="{_bundle_root(host, run_id)}/{esc(str(path))}">what was captured</a>')
    if links:
        return badge(str(verdict)) + f'<br><span class=evid>{" ".join(links)}</span>'
    return (badge(str(verdict)) + '<br><span class=note>nothing recorded this line - neither a coverage id in this '
            'bundle nor a session on this run</span>')


def _comparison_table(store: Store, answer: dict[str, Any]) -> str:
    """Every checkbox of the campaign's checklist, both sides, and the class the two sides make.

    This is the table the campaign page and the export share (section 5.5), so it renders exactly what
    `hub.comparison.table()` returned - same rows, same classes, same counting rule - and adds nothing of its own.
    A line the hub's own tests cover is labelled as the hub's line, and a parent line says how many of its sub-items
    are proven, because upstream wrote two headings as checkboxes and no test settles a heading.
    """
    rows = []
    for row in answer.get("rows") or []:
        reason = str(row.get("reason") or "")
        if row.get("children"):
            reason = f'{reason} (sub-items {", ".join(str(child) for child in row["children"])})'
        rows.append([f'{row.get("n")}',
                     _checkbox_text(row),
                     _side_verdict(store, answer.get("baseline"), row, "baseline"),
                     _side_verdict(store, answer.get("candidate"), row, "candidate"),
                     badge(str(row.get("comparison"))),
                     esc(reason) or '<span class=note>no reason recorded</span>'])
    return table(["#", "checkbox", "baseline (A)", "candidate (B)", "comparison", "what that means"], rows,
                 empty="this checklist has no checkboxes, which is not the same as every checkbox being settled")


def _side_facts(store: Store, side: dict[str, Any] | None, missing: bool) -> str:
    """One side of a campaign, in the words a reviewer needs: which run, which build, which box, when.

    The model leads and the address follows it, because the machine is the thing whose behaviour is being compared;
    the address is provenance, not identity.  A version is shown with the commit tail that package carries, since on
    this OS the version string is what ties a verdict to a build.
    """
    from hub.store import parse_version_commit

    if missing or not side:
        source = str((side or {}).get("source") or "")
        if source == "requested":
            return ('<span class=note>a fresh baseline run was requested and has not been measured yet</span>')
        return '<span class=note>no run picked for this side yet</span>'
    host, run_id = str(side.get("host") or ""), str(side.get("run_id") or "")
    machine = store.machine(host) if host else {}
    model = str(machine.get("model") or "") or "model not reported"
    version = str(side.get("version") or "")
    commit = parse_version_commit(version) or ""
    parts = [f'<a href="/runs/{esc(run_id)}">{esc(run_id)}</a>',
             f'{esc(model)}',
             _when(side.get("started"))]
    facts_line = " · ".join(parts)
    build = f'<br><span class=mono>{esc(version)}</span>' if version else \
            '<br><span class=note>package version not recorded</span>'
    if version and not commit:
        build += ' <span class=note>(no commit in this version string, so which build it was is not proved)</span>'
    provenance = f'<br><span class=note>{esc(host)} · build {esc(side.get("build_verdict") or "not recorded")}' \
                 f' · checklist {esc(side.get("checklist_digest") or "not recorded")}</span>'
    return facts_line + build + provenance


def campaign_page(store: Store, ident: str, *, checklists: Path | None = None, against: str = "",
                  notice: tuple[str, str] | None = None) -> str:
    """One campaign: what it compared, what that came to, and everything that led to it.

    Ordered the way section 7 asks - the answer first, then the evidence, then provenance and admin in a collapsed
    section - and every object on it links to its parent: a run to this campaign and to its box, a checkbox to the
    checklist it belongs to.

    `against` shows the campaign's baseline beside one named older run instead of beside the newest one.  The page
    says which two runs are on the table, and says that the campaign's own comparison is the newest run - a viewing
    that quietly replaced the campaign's answer would be indistinguishable from the answer.
    """
    record = store.campaign(ident)
    if not record.get("id"):
        return page("campaign not found",
                    banner("No campaign with that name",
                           "This hub keeps a campaign per pull request, named from its repo and branch. If a campaign "
                           "was removed, its runs are still here as history.", info=True)
                    + '<p class=action><a class=button href="/campaigns">All campaigns</a></p>',
                    current="/campaigns", crumbs=(("/campaigns", "Campaigns"), (None, "campaign not found")))

    answer = _campaign_answer(store, ident, checklists, against=against)
    campaign = answer.get("campaign") or {}
    label = _campaign_label(campaign)
    body: list[str] = []
    if notice:
        # A decision the hub refused belongs at the top of the page the decision was made on, in the same place the
        # answer would have gone: a refusal in a footer is a refusal that gets missed and retried.
        body.append(banner(notice[0], notice[1]))
    body += [campaign_lede(answer), _counts_line(answer.get("headline"))]

    if answer.get("against_missing"):
        body.append(banner("That run cannot go on the candidate side",
                           answer["against_missing"] + " - nothing was substituted, and the comparison below is "
                           "the campaign's own.  A comparison between two runs that do not belong to one campaign is "
                           "a question worth asking, but it is not this campaign's question, and the hub does not "
                           "answer one by pretending it answered the other."))
    elif against:
        body.append(banner("This is a viewing, not the campaign's answer",
                           f"The baseline is shown beside {answer['against']}, the run you asked for, because a fix "
                           "only means something next to the run that found the problem.  The campaign's own "
                           "comparison - the baseline against its newest run - is one click away below, and nothing "
                           "here changed which run the campaign considers its candidate.", info=True))
        body.append(f'<p class=action><a class=button href="/campaigns/{esc(ident)}">'
                    'Back to the campaign’s own comparison</a></p>')

    body.append('<p class=action>'
                f'<a class=button href="/campaigns/{esc(ident)}/checklist.md">Copy the marked checklist</a> '
                f'<a class=button href="/history?campaign={esc(ident)}">Every run this campaign asked for</a> '
                '<span class=note>the export is the same comparison table this page shows, in markdown</span></p>')

    if answer["manifest_missing"]:
        body.append(banner("This hub has no checklist for the package this campaign tests",
                           f"The campaign names the suite <code>{esc(answer['suite'])}</code>, and the hub's "
                           "checklists directory has no manifest by that name. Nothing on this page can be called "
                           "proven until that document is here - the hub cannot ask a question it does not have."))

    body.append("<h2>The two sides</h2>")
    body.append(facts([("baseline (A)", _side_facts(store, answer.get("baseline"), answer.get("baseline_missing"))),
                       ("candidate (B)", _side_facts(store, answer.get("candidate"), not answer.get("candidate")))]))
    own_runs = answer.get("history") or []
    if answer.get("suite"):
        # Choosing which run is the baseline is a human decision, so it is offered here, on the campaign.  It is
        # offered even when the campaign has no runs of its own: a hub that already has runs from before campaigns
        # existed gets its first baseline from those, and a campaign with nothing in it would otherwise be a page
        # with no way to become comparable.
        body.append('<details class=admin><summary>Pick which run is the baseline</summary>'
                    '<p class=note>The comparison above is the picked baseline against the newest candidate.  '
                    'A run becomes the baseline only when a person chooses it, and the hub refuses a run measured '
                    'against a different revision of the checklist - comparing across two documents is how a '
                    'renamed checkbox turns into a phantom regression.</p>'
                    + _baseline_choices(store, ident, answer) + "</details>")
    if own_runs:
        body.append(f'<h3>Earlier runs on this branch ({len(own_runs)})</h3>')
        rows = [[f'<a href="/runs/{esc(str(run.get("run_id")))}">{esc(str(run.get("run_id")))}</a>',
                 f'<span class=mono>{esc(run.get("version") or "not recorded")}</span>',
                 esc(str(store.machine(str(run.get("host") or "")).get("model") or "model not reported")),
                 _when(run.get("started")),
                 f'<a href="/campaigns/{esc(ident)}/compare?run={esc(str(run.get("run_id")))}">'
                 'compare this run with the baseline</a>']
                for run in own_runs]
        body.append(table(["run", "package version", "box", "started", "comparison"], rows))
        body.append('<p class=note>The comparison above is against the newest run. These stay listed because a fix '
                    'is only meaningful beside the run that found the problem.</p>')

    if answer.get("failures"):
        body.append(banner(f"{len(answer['failures'])} run(s) on this campaign failed to collect",
                           "The hub lost the evidence, which is the hub's problem and not a result about the software. "
                           "Start the run again from the campaign's actions; the failure clears when a run arrives.",
                           ))
        body.append(table(["box", "reason", "when"],
                          [[esc(str(failure.get("host") or "")), esc(str(failure.get("reason") or "")),
                            _when(failure.get("at"))] for failure in answer["failures"]]))

    headline = answer.get("headline") or {}
    for title, rows in (("Regressions", headline.get("regressions") or []),
                        ("Failing on both sides", headline.get("failing_both") or [])):
        if rows:
            body.append(f'<h2>{title} ({len(rows)})</h2>')
            body.append(_attention_rows(store, answer, rows))

    body.append(f'<h2>Every checkbox ({len(answer.get("rows") or [])})</h2>')
    body.append(search_box(placeholder="filter these checkboxes"))
    body.append(_comparison_table(store, answer))

    body.append(_manual_section(store, ident, answer))

    body.append("<h2>Activity</h2>")
    jobs = answer.get("jobs") or []
    if jobs:
        # The full job rows, not a summary of them: the recover control, the reason column and the side the job
        # was asked for all live in `hub.render._job_rows`, and a campaign page with a thinner copy of the job
        # table would leave the control - "ask the box what this job launched" - on a page nobody visits.
        body.append(_job_rows(jobs))
        body.append(_watcher_block(store, jobs))
    else:
        body.append('<p class=note>No run has been started from this campaign, so there is nothing in flight.</p>')
    body.append(_campaign_run_form(ident, answer))
    events = campaign.get("events") or []
    if events:
        body.append('<ul class=timeline>' + "".join(
            f'<li><b>{esc(str(event.get("text") or ""))}</b><span class=note>{_when(event.get("at"))}</span></li>'
            for event in events) + "</ul>")

    body.append('<details><summary>Provenance and identifiers</summary>'
                + facts([("campaign id", f'<code>{esc(ident)}</code>'),
                         ("package and suite", f'<code>{esc(answer["suite"])}</code>'),
                         ("checklist revision this hub is on",
                          f'<code>{esc(_hub_checklist_digest(checklists))}</code>'),
                         ("baseline source", esc(str((answer.get("baseline") or {}).get("source") or "none"))),
                         ("runs in this campaign",
                          esc(str(len(campaign.get("candidate_runs") or [])) + " candidate, "
                              + ("1 baseline" if answer.get("baseline") else "no baseline"))),
                         ]) + "</details>")
    return page(label, "".join(body), current="/campaigns",
                refresh=30 if any(str(job.get("state") or "") in LIVE_JOB_STATES
                                  for job in answer.get("jobs") or []) else None,
                crumbs=(("/campaigns", "Campaigns"), (None, label)))


def _baseline_choices(store: Store, ident: str, answer: dict[str, Any]) -> str:
    """Every run this campaign could plausibly be measured against, each with the choice attached.

    Two sections, because there are two kinds of candidate baseline.  The campaign's own runs are the ones it asked
    for; the suite's other runs in this store are the ones the campaign never asked for and might still be the right
    baseline - on a hub that has runs from before campaigns existed, that is where every baseline is.  Both go
    through `choose_baseline`, which is the only place a baseline is decided, so the page cannot accept a run the
    record layer would refuse.
    """
    from hub import campaigns
    picked = str((answer.get("baseline") or {}).get("run_id") or "")
    seen: set[str] = set()
    own = []
    # The picked baseline first: a person choosing a baseline needs to see what is currently chosen, not only the
    # runs that could replace it.  A campaign whose baseline came from the store's older runs would otherwise show
    # a picker with no sign that a choice had already been made.
    for run in ([answer.get("baseline")] + [answer.get("candidate")] + list(answer.get("history") or [])):
        # A requested baseline is a placeholder with no run behind it yet, and offering it as a choice would be a
        # control that posts an empty run id.
        if run and str(run.get("run_id") or "") and str(run.get("run_id") or "") not in seen:
            seen.add(str(run.get("run_id") or ""))
            own.append(run)
    known = set(seen)
    suite = str(answer.get("suite") or "")

    def rows_for(runs: list[dict[str, Any]]) -> list[list[str]]:
        out = []
        for run in runs:
            run_id = str(run.get("run_id") or "")
            if run_id == picked:
                state = '<span class=note>this is the baseline</span>'
            elif not run.get("has_bundle"):
                state = "<span class=note>no bundle here, so no verdicts</span>"
            else:
                state = (f'<form method=post action="/campaigns/{esc(ident)}/baseline">'
                         f'<input type=hidden name=host value="{esc(str(run.get("host") or ""))}">'
                         f'<input type=hidden name=run_id value="{esc(run_id)}">'
                         '<button type=submit>Make this the baseline</button></form>')
            out.append([f'<a href="/runs/{esc(run_id)}">{esc(run_id)}</a>',
                        f'<span class=mono>{esc(run.get("version") or "not recorded")}</span>',
                        esc(str(store.machine(str(run.get("host") or "")).get("model") or "model not reported")),
                        f'<code>{esc(str(run.get("checklist_digest") or "revision not recorded"))}</code>',
                        state])
        return out

    headers = ["run", "package version", "box", "checklist revision it answered", "choice"]
    columns = [table(headers, rows_for(own), empty="this campaign has not measured a run yet")]
    elsewhere = [campaigns.run_brief(store, str(run.get("host") or ""), str(run.get("run_id") or ""))
                 for run in store.runs()
                 if str(run.get("suite") or "") == suite and str(run.get("run_id") or "") not in known
                 and store.read_manifest(str(run.get("host") or ""), str(run.get("run_id") or ""))]
    if elsewhere:
        shown = elsewhere[:12]
        columns.append(f'<h4>Other runs of {esc(suite)} in this store ({len(elsewhere)})</h4>')
        columns.append(table(headers, rows_for(shown)))
        columns.append('<p class=note>These were never asked for by this campaign - a hub that has runs from before '
                       'campaigns existed gets its baseline from here.  Making one the baseline records the choice '
                       "and refuses the run if its checklist revision is not this hub's.</p>")
    return "".join(columns)


def _campaign_run_form(ident: str, answer: dict[str, Any]) -> str:
    """Ask this campaign for a run on one side, and nothing else.

    The suite and the side are the campaign's business, so they are not in the form: what a person chooses here is the
    box, the login, and how long the password lives.  The password is posted to the hub and never written to a page or
    a record that outlives the job.
    """
    sides = {"baseline": answer.get("baseline"), "candidate": answer.get("candidate")}
    missing = [side for side in ("baseline", "candidate") if not (sides[side] or {}).get("run_id")]
    recommended = missing[0] if missing else "candidate"
    return (
        '<details class=admin><summary>Start a run from this campaign</summary>'
        '<p class=note>The checklist and the package come from the campaign; what you choose is the box. '
        f'{esc(recommended)} is missing a measured run, so that is the side offered first.</p>'
        f'<form method=post action="/campaigns/{esc(ident)}/start" class=grid>'
        '<label>side <select name=side>'
        + "".join(f'<option value={side}{" selected" if side == recommended else ""}>{side}</option>'
                  for side in ("candidate", "baseline"))
        + '</select></label>'
        '<label>box <input name=host required placeholder="address in the lab range"></label>'
        '<label>user <input name=user value=system76></label>'
        '<label>sudo password <input name=password type=password autocomplete=off '
        'placeholder="kept for this job only"></label>'
        '<label>which tests <input name=tests placeholder="empty runs the whole suite"></label>'
        '<button type=submit>Start the run</button></form></details>')


def compare_page(store: Store, *, baseline: str = "", candidate: str = "",
                 checklists: Path | None = None) -> str:
    """Two runs out of history, per checkbox - the same table a campaign page shows.

    Acceptance criterion 5 exists so an ad hoc question ("is this older run really the same as this newer one?") uses
    the same machinery as a campaign rather than a second counting rule.  `hub.campaigns.ad_hoc_pair` decides whether
    the two runs may be compared at all, and this page shows its reason verbatim when they may not: a table of two
    runs that answered different checklists is not a comparison, it is a fabrication with column headers.
    """
    from hub import campaigns as campaign_records

    body = [_compare_form(store, baseline=baseline, candidate=candidate)]
    if not baseline and not candidate:
        body.append('<p class=note>A comparison is two runs of <b>one checklist</b>.  The hub refuses the pairs that '
                    'are not - a different checklist, a different revision of it, a run with no bundle here, or the '
                    'same run twice - and says which, rather than printing a table that would read like an answer.</p>')
        return page("Compare two runs", "\n".join(body), current="/history",
                    crumbs=(("/history", "History"), (None, "compare two runs")),
                    subtitle="the per-checkbox comparison, for any two runs of one checklist")

    pair = campaign_records.ad_hoc_pair(store, baseline, candidate)
    if not pair.get("ok"):
        body.append(banner("That pair cannot be compared", str(pair.get("reason") or "")))
        return page("Compare two runs", "\n".join(body), current="/history",
                    crumbs=(("/history", "History"), (None, "compare two runs")))

    answer = {"rows": [], "headline": None, "suite": pair["suite"],
              "baseline": pair["baseline"], "candidate": pair["candidate"]}
    manifest = manifest_for(checklists, pair["suite"])
    result = campaign_records.compare_runs(store, pair["baseline"], pair["candidate"], manifest)
    answer["rows"], answer["headline"] = result["rows"], result["headline"]
    body.append(banner("This is not a campaign's answer",
                       "It is these two runs, checkbox by checkbox. Nothing here picked a baseline, started a run, "
                       "or changed which run any campaign considers its candidate.", info=True))
    body.append(_counts_line(answer["headline"]))
    body.append("<h2>The two sides</h2>")
    body.append(facts([("baseline (A)", _side_facts(store, pair["baseline"], False)),
                       ("candidate (B)", _side_facts(store, pair["candidate"], False))]))
    body.append("<h2>The comparison</h2>")
    body.append(_comparison_table(store, answer))
    body.append(f'<p class=action><a class=button href="/history?query={esc(str(pair["candidate"]))}">'
                'Find these runs again</a> ')
    body.append('<a class=button href="/campaigns">Campaigns</a></p>')
    return page("Compare two runs", "\n".join(body), current="/history",
                crumbs=(("/history", "History"), (None, "compare two runs")),
                subtitle=f"{pair['baseline']['run_id']} against {pair['candidate']['run_id']}")


def _compare_form(store: Store, *, baseline: str, candidate: str) -> str:
    """The two run ids, with the store's runs offered as suggestions.

    A get form, not a post, because the comparison is a question worth pasting into a bug report - the same rule
    `/history`'s filters follow.  The datalist is convenience only: the ids are typed as freely as they are cited
    everywhere else on this site.
    """
    options = "".join(f'<option value="{esc(str(run.get("run_id")))}">'
                      f'{esc(str(store.machine(str(run.get("host") or "")).get("model") or "model not reported"))} '
                      f'- {esc(str(run.get("suite") or "no suite"))} - {esc(_when(run.get("started")))}</option>'
                      for run in store.runs()[:40])
    return (f'<form method=get action=/compare class=grid>'
            f'<label>run A (the side you are comparing against) <input name=baseline list=runs value="{esc(baseline)}"'
            f' size=28></label>'
            f'<label>run B (the side under test) <input name=candidate list=runs value="{esc(candidate)}"'
            f' size=28></label>'
            f'<datalist id=runs>{options}</datalist>'
            '<button type=submit>Compare</button></form>')


def _manual_section(store: Store, ident: str, answer: dict[str, Any]) -> str:
    """The checkboxes a person has to check, what the campaign's sessions have recorded, and how to start one.

    Split by side, because that is what a session is for: the same line checked on the baseline and on the candidate
    is a comparison, and the same line checked on one side only is one verdict (and the table says so).  The reason a
    side cannot have a session is shown here rather than only on the refusal, so the person at the box learns it
    before walking to the machine.
    """
    from hub import manual as sessions

    recordable, keyless = sessions.lines(answer.get("manifest") or {})
    by_n = {int(row["n"]): row for row in answer.get("rows") or [] if str(row.get("n") or "").isdigit()}
    parts = [f'<h2>Manual checkboxes ({len(recordable)})</h2>']
    if not recordable:
        parts.append('<p class=note>This checklist declares no checkbox a person can record. A line becomes '
                     'recordable by declaring a hand join key in the checklist\'s decisions file; until it does, a '
                     'verdict recorded against it would join nothing, and the hub will not offer a form for an answer '
                     'it cannot place.</p>')
        if keyless:
            parts.append(table(["#", "checkbox", "why it cannot be recorded"],
                               [[f'{line.get("n")}', esc(str(line.get("checkbox") or "")),
                                 '<span class=note>no hand join key is declared for this line</span>']
                                for line in keyless]))
        return "".join(parts)

    for side in ("baseline", "candidate"):
        label = "baseline (A)" if side == "baseline" else "candidate (B)"
        parts.append(f'<h3>{label}</h3>')
        rows = []
        for line in recordable:
            row = by_n.get(int(line["n"])) if line.get("n") is not None else None
            hand = ((row or {}).get("manual") or {}).get(side) or []
            if hand:
                recorded = "; ".join(
                    f'{badge(str(rec.get("verdict")))} in '
                    f'<a href="/sessions/{esc(str(rec.get("session") or ""))}">{esc(str(rec.get("session") or ""))}</a>'
                    + (f' — {esc(str(rec.get("note") or ""))}' if rec.get("note") else "") for rec in hand)
            elif str((row or {}).get("absence") or "") == words.MANUAL_PENDING:
                recorded = f'<span class=note>{esc(words.MANUAL_PENDING)} - no session on this side has recorded it</span>'
            else:
                recorded = '<span class=note>settled by this run\'s test, not by a session</span>'
            capture = sessions.capture_for(str(line.get("id") or ""))
            watch = (f'<code>{esc(capture["command"])}</code>' if capture["command"]
                     else f'<span class=note>{esc(capture["why"])}</span>')
            rows.append([f'{line.get("n")}',
                         f'{esc(str(line.get("checkbox") or ""))}'
                         f'<br><span class=mono>{esc(str(line.get("id") or ""))}</span>', recorded, watch])
        parts.append(table(["#", "checkbox", "what this side records", "captured while it is checked"], rows))
        allowed = sessions.recordable(store, ident, side)
        in_progress = sessions.open_session(store, ident, side)
        if in_progress:
            parts.append(f'<p class=action><a class=button href="/sessions/{esc(str(in_progress["id"]))}">'
                         'Open the session in progress on this side</a> '
                         '<span class=note>one session at a time per side: two open sessions would leave the '
                         'comparison not knowing which one is this side\'s answer</span></p>')
        elif allowed.get("ok"):
            parts.append(f'<form method=post action="/campaigns/{esc(ident)}/manual" class=inline>'
                         f'<input type=hidden name=side value="{esc(side)}">'
                         '<button type=submit>Start a manual session for this side</button></form>'
                         '<p class=note>The session is stored under this side\'s run, so every verdict it records '
                         'carries the same package version, box and checklist revision as the run\'s own verdicts. '
                         'It counts when you end it.</p>')
        else:
            parts.append(f'<p class=note>{esc(str(allowed.get("reason") or ""))}.  '
                         f'Next: {esc(str(allowed.get("next") or ""))}</p>')

    every = sessions.for_campaign(store, ident)
    parts.append(f'<h3>Sessions on this campaign ({len(every)})</h3>')
    if not every:
        parts.append('<p class=note>No manual session has been opened on this campaign.</p>')
    else:
        parts.append(table(["session", "side", "state", "started", "ended", "lines recorded"],
                           [[f'<a href="/sessions/{esc(str(session.get("id")))}">'
                             f'{esc(str(session.get("id")))}</a>',
                             esc(str(session.get("side") or "")), badge(str(session.get("state") or "")),
                             _when(session.get("started")), _when(session.get("ended")) if session.get("ended")
                             else '<span class=note>still open</span>',
                             str(len([entry for entry in session.get("records") or [] if entry.get("verdict")]))]
                            for session in every]))
    if keyless:
        parts.append('<p class=note>' + str(len(keyless)) + ' manual line(s) on this checklist cannot be recorded '
                     'because no hand join key is declared for them.</p>')
    return "".join(parts)


def _capture_line(entry: dict[str, Any] | None, declaration: dict[str, str]) -> str:
    """What this line's capture is doing right now, in words the hub can prove.

    Section 5.4.1 asks the session page to say what is being captured for the item in progress.  "In progress" is a
    fact about a process on a box, so the sentence is built from what the hub actually did about it: started, kept,
    produced nothing, or never started because this hub could not dial the box.  A line with no declared capture says
    that too - the alternative is a blank cell that reads like a failure.
    """
    if not declaration["command"]:
        return f'<span class=note>{esc(declaration["why"])}</span>'
    head = f'<code>{esc(declaration["command"])}</code>'
    if not entry:
        return f'{head}<br><span class=note>not started on this session</span>'
    if entry.get("file"):
        return f'{head}<br><span class=note>kept - {entry.get("lines")} line(s) in `{esc(str(entry["file"]))}`</span>'
    if entry.get("started"):
        return f'{head}<br><span class=note>being captured now, since {_when(entry.get("at"))}</span>'
    return (f'{head}<br><span class=note>not running: exit {esc(str(entry.get("rc") or ""))} - '
            f'{esc(str(entry.get("detail") or ""))[:140]}</span>')


def session_page(store: Store, session_id: str, *, checklists: Path | None = None,
                 notice: tuple[str, str] | None = None) -> str:
    """One manual session: the lines it was opened for, the verdict form, and what was captured.

    Ordered the way section 7 asks - the session's own state first, then what it recorded, then provenance.  The
    state matters more here than on most pages: while a session is open its records are notes, and a person at the
    box who believed otherwise would think the campaign had an answer it does not have yet.
    """
    from hub import manual as sessions

    session = store.find_session(session_id)
    if not session.get("id"):
        return page("session not found",
                    banner("No manual session with that id",
                           "Sessions are stored under the run they were started for. The campaign page lists the "
                           "sessions it has had.", info=True)
                    + '<p class=action><a class=button href="/campaigns">All campaigns</a></p>',
                    current="/campaigns", crumbs=(("/campaigns", "Campaigns"), (None, "session not found")))

    ident = str(session.get("campaign") or "")
    record = store.campaign(ident)
    label = f'{record.get("repo") or ""} {record.get("branch") or ""}'.strip() or ident
    host, run_id = str(session.get("host") or ""), str(session.get("run_id") or "")
    open_now = str(session.get("state") or "") == words.SESSION_OPEN
    body: list[str] = []
    if notice:
        body.append(banner(notice[0], notice[1]))
    body.append(banner(f'Session {session.get("state")} - {session.get("side")} side',
                       ("Nothing recorded in an open session is a verdict on the campaign yet. Ending the session "
                        "seals it into the campaign, and the comparison on the campaign page starts using it."
                        if open_now else
                        "This session is sealed: what it recorded is the "
                        f'{session.get("side")} side\'s answer, carried with that run\'s package version.'),
                       info=open_now))

    manifest = manifest_for(checklists, str(session.get("suite") or ""))
    declared = {str(line["id"]): line for line in session.get("lines") or []}
    recorded = {str(entry.get("id")): entry for entry in session.get("records") or [] if entry.get("verdict")}
    captures = {str(entry.get("id")): entry for entry in session.get("captures") or []}
    rows = []
    for key, line in declared.items():
        entry = recorded.get(key)
        watch = _capture_line(captures.get(key), sessions.capture_for(key))
        verdict = (badge(str(entry.get("verdict"))) + (f'<br><span class=note>{esc(str(entry.get("note") or ""))}</span>'
                                                       if entry.get("note") else "")) if entry \
            else f'<span class=note>{esc(words.MANUAL_PENDING)}</span>'
        rows.append([f'{line.get("n")}', esc(str(line.get("checkbox") or "")), watch, verdict])
    body.append("<h2>The lines this session was opened for</h2>")
    body.append(table(["#", "checkbox", "what is captured while you check it", "recorded so far"], rows))

    if open_now:
        fields = "".join(
            f'<tr><td>{esc(str(line.get("n")))}<br><span class=mono>{esc(key)}</span></td>'
            f'<td>{esc(str(line.get("checkbox") or ""))}</td>'
            f'<td><select name="verdict:{esc(key)}"><option value=""></option>'
            f'<option value="{words.PASSED}">{esc(words.PASSED)}</option>'
            f'<option value="{words.FAILED}">{esc(words.FAILED)}</option></select></td>'
            f'<td><input name="note:{esc(key)}" size=48 placeholder="what you saw"></td></tr>'
            for key, line in declared.items())
        body.append('<h2>Record what you saw</h2>'
                    '<p class=note>A verdict is <b>passed</b> or <b>failed</b>, and a line you did not check is left '
                    'blank: filing a verdict for a line nobody checked would be the hub recording an observation '
                    'that was never made. A note without a verdict is kept as a note.</p>'
                    f'<form method=post action="/sessions/{esc(str(session.get("id")))}/record">'
                    f'<table><tr><th>#</th><th>checkbox</th><th>verdict</th><th>note</th></tr>{fields}</table>'
                    '<p class=action><button type=submit>Save these rows</button></p></form>')

        capture_fields = "".join(
            f'<tr><td>{esc(str(line.get("n")))}<br><span class=mono>{esc(key)}</span></td>'
            f'<td><code>{esc(sessions.capture_for(key)["command"])}</code>'
            f'<br>{_capture_line(captures.get(key), sessions.capture_for(key))}</td>'
            f'<td><button name="action" value="start">start it again</button> '
            f'<button name="action" value="collect">collect now</button></td></tr>'
            for key, line in declared.items() if sessions.capture_for(key)["command"])
        if capture_fields:
            body.append('<h2>Capture</h2>'
                        '<p class=note>These start when the session starts, run on the box, and are kept beside this '
                        'session in the store, linked from the verdict they belong to.  Ending the session stops them '
                        'and files what they produced.  The controls here are for the cases that need a second try: a '
                        'capture the box refused (no passwordless sudo, no such tool), or one you want filed before '
                        'you move on.  A capture that fails is written down as a failed capture - your verdict still '
                        f'stands, and a tool that did not run is not a result about the product. Each capture ends by '
                        f'itself after {sessions.CAPTURE_SECONDS} seconds.</p>'
                        f'<form method=post action="/sessions/{esc(str(session.get("id")))}/capture">'
                        '<table><tr><th># / line</th><th>command and what it is doing</th><th>action</th></tr>'
                        f'{capture_fields}</table>'
                        '<p class=action><input name=id placeholder="the line id above" size=34>'
                        '<button type=submit>Send</button></p></form>')
        body.append(f'<form method=post action="/sessions/{esc(str(session.get("id")))}/end">'
                    '<p class=action><button type=submit>End this session and seal it into the campaign</button></p>'
                    '</form>')
    else:
        body.append('<p class=action><a class=button href="/campaigns/'
                    f'{esc(ident)}">Back to the campaign</a> <span class=note>a sealed session records nothing '
                    'further; start a new one for more lines</span></p>')

    if captures:
        body.append("<h2>Captures</h2>")
        body.append(table(["line", "what was captured", "evidence"],
                          [[f'<span class=mono>{esc(str(entry.get("id")))}</span>',
                            _capture_line(entry, {"command": str(entry.get("command") or ""), "why": ""}),
                            (f'<a href="/bundle/{esc(host)}/{esc(run_id)}/manual/{esc(str(session.get("id")))}'
                             f'/{esc(str(entry.get("file")))}">open the log</a>' if entry.get("file")
                             else '<span class=note>nothing was filed for this line, so there is no log to open; '
                                  'the session\'s activity log says why</span>')]
                           for entry in captures.values()]))

    events = session.get("events") or []
    if events:
        body.append("<h2>Activity</h2><ul class=timeline>" + "".join(
            f'<li><b>{esc(str(event.get("text") or ""))}</b><span class=note>{_when(event.get("at"))}</span></li>'
            for event in events) + "</ul>")

    body.append('<details class=admin><summary>Provenance and identifiers</summary>' + facts([
        ("session", f'<code>{esc(str(session.get("id")))}</code>'),
        ("campaign", f'<a href="/campaigns/{esc(ident)}">{esc(label)}</a>'),
        ("side", esc(str(session.get("side") or ""))),
        ("the run these verdicts belong to", f'<a href="/runs/{esc(run_id)}"><code>{esc(run_id)}</code></a> '
         f'on <code>{esc(host)}</code>'),
        ("checklist revision this session answers", f'<code>{esc(str(session.get("checklist_digest") or ""))}</code>'),
        ("opened", _when(session.get("started"))), ("ended", _when(session.get("ended"))),
    ]) + "</details>")
    body.append(f'<p class=action><a class=button href="/campaigns/{esc(ident)}">Back to the campaign</a> '
                f'<a class=button href="/runs/{esc(run_id)}">The run this session hangs off</a></p>')
    return page(f'manual session {session.get("id")}', "".join(body), current="/campaigns",
                crumbs=(("/campaigns", "Campaigns"), (f"/campaigns/{esc(ident)}", label),
                        (f"/runs/{esc(run_id)}", run_id), (None, "manual session")),
                subtitle=f'{session.get("side")} side - {len(declared)} line(s) - '
                         f'{len(recorded)} recorded')


def campaign_new_form(store: Store, checklists: Path | None) -> str:
    """Name a pull request, and the hub decides the package and the checklist.

    The repository list is read out of the checklists this hub carries, so the form cannot offer a campaign for a
    package there is no contract for - and a campaign with no checklist could never answer anything.

    The baseline question is on the same form, because acceptance criterion 3 asks for it there: either the campaign
    starts by asking for a fresh baseline run, or it starts with a run this store already has.  Runs of every suite
    are listed under their suite, and a mismatch is refused by `choose_baseline` rather than filtered out here - the
    record layer is the only place a baseline is decided, so the form's job is to show the choices and let the rule
    say no in words.
    """
    from hub import campaigns as campaign_records

    repos = campaign_records.known_repos(checklists)
    options = "".join(f'<option value="{esc(repo)}">{esc(repo)} ({esc(suite)})</option>'
                      for repo, suite in sorted(repos.items()))
    by_suite: dict[str, list[str]] = {}
    for run in store.runs():
        run_id = str(run.get("run_id") or "")
        suite = str(run.get("suite") or "")
        if not run_id or not suite or not store.read_manifest(str(run.get("host") or ""), run_id):
            continue
        model = str(store.machine(str(run.get("host") or "")).get("model") or "model not reported")
        when = _when(run.get("started"))
        by_suite.setdefault(suite, []).append(
            f'<option value="{esc(run_id)}">{esc(run_id)} - {esc(model)} - {esc(when)}</option>')
    baseline_options = ['<option value="">request a fresh baseline run on the current release version</option>']
    for suite in sorted(by_suite):
        baseline_options.append(f'<optgroup label="{esc(suite)}">{"".join(by_suite[suite])}</optgroup>')
    return ('<details class=admin><summary>Start a campaign for a pull request</summary>'
            '<p class=note>A campaign is one pull request: the repository and its branch. The package, the suite and '
            'the checklist all follow from the repository, and a branch that already has a campaign is the same '
            'campaign, not a new one.</p>'
            '<form method=post action="/campaigns/new" class=grid>'
            f'<label>repository <select name=repo required>{options}</select></label>'
            '<label>branch <input name=branch required placeholder="the branch as it appears in the repository">'
            '</label>'
            f'<label>which run is the baseline <select name=baseline_run>{"".join(baseline_options)}</select></label>'
            '<p class=note>A run from another suite, or one measured against a different revision of the checklist, '
            "is refused on the campaign page with the reason, rather than accepted and compared anyway.</p>"
            '<button type=submit>Start the campaign</button></form></details>')


def _hub_checklist_digest(checklists: Path | None) -> str:
    """The checklist revision this hub's own tree carries, as one digest.

    A campaign's runs each name the revision they answered; the hub names the one it is on.  Those two being
    different is why a baseline can be refused, so the number belongs on the page rather than only in a log.
    """
    from hub import checklist as hub_checklist

    if not checklists or not Path(checklists).is_dir():
        return "this hub's checklists directory is not known to this page"
    return hub_checklist.digest(Path(checklists)) or "not computable from that directory"


def glossary_page() -> str:
    """The one status vocabulary, on one page, linked from every page's footer.

    Section 6 asked for this because the hub had grown sixteen spellings of absence and each one was somewhere a
    reviewer could mistake a gap for a failure.  A word that appears on a page has to mean one thing everywhere, so
    this page is the definition and the pins over `hub.vocabulary` are what stop a seventeenth appearing.
    """
    rows = []
    for family, term, meaning in words.glossary():
        rows.append([esc(family), badge(term), f'{esc(meaning)}'])
    body = ['<p class=lede>Every badge, table cell and export marker on this site is one of these words.  Nothing '
            'else spells a status, and that is a rule with pins behind it, not a hope.</p>']
    body.append(table(["family", "term", "what it means"], rows))
    body.append("<h2>The colour rule</h2>")
    body.append('<p>Green only for <b>passed</b> and <b>proven</b>.  Red only for <b>failed</b> and '
                '<b>regression</b>.  Amber for <b>unknown</b> and for anything waiting.  Grey for absence - a '
                'checkbox nobody measured, a side that has not run, a line this lab has no test for.  A colour '
                'never carries a meaning these words do not.</p>')
    body.append('<p class=note>An absence is never counted as an answer: a campaign\u2019s totals say how many '
                'checkboxes have a comparison that is an answer, and the rest are listed with the reason they are '
                'empty.</p>')
    return page("Glossary", "".join(body), current="/glossary",
                crumbs=((None, "Glossary"),),
                subtitle="the hub's whole status vocabulary, defined once")


# ---------------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------------

def index(store: Store, *, checklists: Path | None = None) -> str:
    """The front door, and it opens on the store rather than on the submit form.

    The hub's purpose is to be asked "what has this rig proved, and where is the proof", so the first screen is
    the store's own state - newest runs, what is running now, what last failed, what is waiting on a person.
    The switch lives on its own page (`/start`), linked from the nav on every page: asked on 2026-12-30 whether the
    form should move above the run history or off the page, a switch at the top of the page a person opens to read
    is the worse answer, and a form at the bottom of a page that grows is found only by scrolling.  Every block here
    is capped and says what it left out, because this page has to keep working when the store holds 20 checklists
    and 200 runs rather than 2 and 3.  (`/history` deliberately has no form either: it is the record.)
    """
    runs = store.runs()
    boxes = store.boxes()
    jobs = store.jobs()
    live = [job for job in jobs if str(job.get("state")) in LIVE_JOB_STATES]
    open_manual = [entry for entry in store.manuals() if str(entry.get("state")) != "closed"]
    attention = _items_needing_attention(store)

    body: list[str] = []

    # ---- what the store holds, in one line, each number labelled with what it counted
    passed_runs = sum(1 for meta in runs if _verdict_of(meta) == "passed")
    failed_runs = sum(1 for meta in runs if _verdict_of(meta) == "failed")
    directory = checklist_dir(store, checklists)
    rows_by_suite = _coverage_rows(store, directory)
    settled = sum(1 for _, _, rows in rows_by_suite for row in rows if row.get("verdict"))
    not_pass = sum(1 for _, _, rows in rows_by_suite for row in rows if row.get("verdict") in NOT_A_PASS)
    checkboxes = sum(len(rows) for _, _, rows in rows_by_suite)
    body.append('<div class=cards>')
    body.append(_metric(f'{settled}/{checkboxes}' if checkboxes else "none", "checklist items with a verdict"))
    body.append(_metric(not_pass, "of those, not a pass"))
    body.append(_metric(len(runs), "runs collected"))
    body.append(_metric(f'{len(boxes)}', "boxes reporting"))
    body.append('</div>')
    if rows_by_suite:
        body.append(
            f'<p class=note>The checklist is the contract, so its numbers come first: {checkboxes} checkboxes across '
            f'{len(rows_by_suite)} suite(s), {settled} of them with a verdict recorded, {not_pass} of those verdicts '
            f'not a pass, and {checkboxes - settled} with none.  '
            f'<b>A checkbox with no verdict is not a failed checkbox</b>: the kinds of absence are counted apart at '
            f'<a href=/checklist>Checklists</a>, a nav-bar link on every page, and the A/B pairing is at '
            f'<a href=/coverage>Coverage</a>.</p>')
    body.append(
        f'<p class=note>{len(runs)} collected run(s) below: {passed_runs} ended passed and {failed_runs} ended '
        'failed; the rest are <span class=mono>unknown</span> because their bundle never arrived or never '
        'finalised. A run that was never collected is not a run that passed.</p>')

    # ---- in flight
    if live:
        body.append("<h2>In flight</h2>")
        rows = [[badge(job.get("state")),
                 f'<a href="/jobs">{esc(job.get("id"))}</a>',
                 f'<code>{esc(job.get("host"))}</code>',
                 esc(job.get("suite")),
                 _when(job.get("started") or job.get("created")),
                 f'<span class=note>{esc((job.get("note") or "")[:120])}</span>'] for job in live]
        body.append(table(["state", "job", "box", "suite", "started", "latest step"], rows))
        body.append('<p class=note>The Jobs page refreshes itself while a job is in flight; this one does not, so '
                    'a job that started after this page was rendered is not shown as finished.</p>')

    # ---- the checklist is not a block on this page.  Asked on 2026-12-30: "the checklist block just doesn't belong
    # on the dashboard, we have a checklist link in the navigation menu at the top".  Two suites read fine and 20
    # would not, and the nav bar reaches the real thing from every page without scrolling.  What stays is the
    # contract's two numbers in the strip above - a count is not a block - and the link.
    if not rows_by_suite:
        body.append(banner("No checklist manifests in this hub's tree",
                           "The hub reads checklists/&lt;suite&gt;.json from its own checkout. Without them nothing "
                           "here is measured against a checklist - a fact about the hub's files, not about whether "
                           "the project has a checklist."))

    # ---- runs: what this dashboard is for.  A row is a brief summary - when it ran, how long the record says it
    # took, what it counted - and the run page holds the detail.  The item-by-item view of the same store is
    # `/items` and `/checklist/<suite>`.
    body.append("<h2>Runs</h2>")
    body.append(_dashboard_run_rows(runs[:DASHBOARD_RUNS], known_machines=store.all_machines()))
    shown = min(DASHBOARD_RUNS, len(runs))
    not_passed = [meta for meta in runs if _verdict_of(meta) != "passed"]
    body.append(
        f'<p class=note>Showing the newest {shown} of {len(runs)} collected runs.  {len(not_passed)} of all '
        f'{len(runs)} runs are not a <span class=mono>passed</span> record - including the ones whose bundle '
        f'never arrived - and are <a href="/history?verdict=unknown">filterable on the runs page</a>.  A run\'s '
        'counts are only what its own selection could reach: a run that recorded 9 checklist items says nothing '
        'about the rest of the checklist, and a run that was never collected has no counts to show.</p>')
    if attention:
        body.append(f'<p class=note>{len(attention)} test item(s) have a most recent verdict that is not a pass.  '
                    'That list, with the files behind each verdict, is on '
                    '<a href="/items?verdict=not-passed">the items page</a>; an item with no verdict at all is '
                    'not in it, because no verdict is not a verdict of bad.</p>')
    else:
        body.append('<p class=note>No test item\'s most recent verdict is a failure - a statement about this '
                    'store, which holds no failed verdict right now.  Item history is on <a href=/items>the items '
                    'page</a>.</p>')
    body.append('<p class=note>This page does not push: nothing here talks to a box, and the footer says when the '
                'store was read. A page that quietly refreshed would make an old snapshot look like a current '
                'one.</p>')

    # ---- boxes
    body.append("<h2>Boxes</h2>")
    rows = []
    for row in boxes:
        rows.append([_box_label(row),
                     f'<span class=n>{esc(row["runs"])}</span>',
                     badge(row.get("last_status")),
                     _when(row.get("last")),
                     f'<span class=n>{esc(row.get("passed", 0))}</span>',
                     f'<span class=n>{esc(row.get("failed", 0))}</span>',
                     f'<span class=n>{esc(row.get("unknown", 0))}</span>'])
    body.append(table(["box", "#runs", "last run", "last run started", "#passed", "#failed", "#not recorded"],
                      rows, empty="no runs have been collected yet"))

    # ---- waiting on a person
    if open_manual:
        body.append("<h2>Manual runs left open</h2>")
        rows = [[f'<a href="/manual/{esc(entry.get("id"))}">{esc(entry.get("id"))}</a>',
                 f'<code>{esc(entry.get("box"))}</code>', esc(entry.get("operator")),
                 _when(entry.get("started")), f'{len(entry.get("items") or [])} items recorded',
                 badge(entry.get("state"))] for entry in open_manual]
        body.append(table(["entry", "box", "operator", "started", "items", "state"], rows))
        body.append('<p class=note>A manual entry is a person\'s record of something the harness cannot observe '
                    'by itself - a touchpad gesture, for example. It is never shown as a harness verdict.</p>')

    # ---- the store's own condition
    body.append("<h2>The hub's own state</h2>")
    config = store.load_config()
    body.append(facts([
        ("settings", ("unreadable - the hub will not run a job until it can read them"
                      if config.get("_unreadable") else
                      ("saved" if config else "not configured: boxes keep their own config.json"))),
        ("hosts with their own settings", esc(", ".join(_host_names(config)) or "none - universal defaults only")),
        ("jobs", f'{len(jobs)} recorded, {len(live)} in flight'),
        ("resources", f'{len(store.resources())} files served to boxes'),
        ("open manual entries", esc(len(open_manual))),
    ]))

    # ---- where the switch lives now: a link, not the form.  Asked on 2026-12-30: "starting a run either deserves
    # its own page with a link to it higher up so it doesn't need to be scrolled for, or the form needs to be above
    # the run history".  Above the history is the option that makes the dashboard worse - a switch at the top of the
    # page a person opens to read - so the form leaves this page entirely and the nav carries it.
    body.append('<p class=action><a class=button href="/start">start a run</a> '
                '<span class=note>the switch is its own page, one click from the nav bar on every page.  Nothing on '
                'this page starts anything: the dashboard is for reading, and a page that is both a record and a '
                'switch makes it easy to start a run while meaning to read one.</span></p>')
    return page("Test results", "\n".join(body), current="/",
                subtitle="Every verdict the harness has recorded from machine state, with the files behind it.")


def start(store: Store) -> str:
    """The switch: ask the hub for a run, on its own page, reachable from the nav without scrolling.

    Moved off the dashboard on 2026-12-30 for the reason the request gave - a form at the bottom of a long page is
    found by scrolling, and a form jammed above the run history turns the reading page into a control panel.  What
    travels with it is the reference prose about what a job does to a box: rungs, restarts, overlays.  It is the
    material for the decision the form asks for, and it had no business on a dashboard at all.

    The page also says what is already in flight, because starting a second run on a box that is busy is the most
    common way to waste ten minutes: `deploy.sh` refuses a busy box, and the hub files that refusal, so a person
    who did not know the box was busy gets a failed job instead of a run.
    """
    jobs = store.jobs()
    live = [job for job in jobs if str(job.get("state")) in LIVE_JOB_STATES]
    body: list[str] = []
    if live:
        rows = [[badge(job.get("state")),
                 f'<a href="/jobs">{esc(job.get("id"))}</a>',
                 f'<code>{esc(job.get("host"))}</code>',
                 esc(job.get("suite")),
                 _elapsed_cell(job)] for job in live]
        body.append(table(["state", "job", "box", "suite", "so far"], rows))
        body.append('<p class=note>These are in flight now.  A box that is already running a suite refuses a new '
                    'deploy - <code>deploy.sh</code> answers busy and the hub files that as a failed job, not as a '
                    'run - so start a second suite on a <b>different box</b>, or wait.  Live progress is on '
                    '<a href=/running>Running now</a>.</p>')
    else:
        body.append('<p class=note>Nothing is in flight, so no box is busy.  Live progress for whatever you start '
                    'appears on <a href=/running>Running now</a>.</p>')
    body.append(_submit_form(store, store.boxes()))
    body.append('<p class=note>Started here, a job is queued and a worker takes it: the hub does not talk to a box '
                'while you are filling this in.  What the job then does is recorded step by step on '
                '<a href=/jobs>Jobs</a>, and every run it produces is on <a href=/history>Runs</a>.</p>')
    return page("Start a run", "\n".join(body), current="/start",
                crumbs=_crumbs(("/", "Dashboard"), (None, "Start a run")),
                subtitle="One suite, one box, one side of the A/B pair - and the hub checks the build before it arms.")


def checklist_dir(store: Store, override: Path | None = None) -> Path:
    """Where the manifests live: the hub's own checkout, because a checklist is code-adjacent - it changes in the
    same commit as the tests that cover it, and a run's code digest already names that tree.  The override exists
    so a test or a non-default layout can point at another directory without inventing a second hub."""
    return Path(override) if override else Path(store.root).parent / "checklists"


def _coverage_rows(store: Store, directory: Path) -> list[tuple[str, dict[str, Any], list[dict[str, Any]]]]:
    """One entry per suite: its manifest, and its items joined to the verdicts this store holds."""
    from hub import checklist

    index = store.item_index()
    manuals = store.manuals()
    out: list[tuple[str, dict[str, Any], list[dict[str, Any]]]] = []
    for suite in checklist_suites(directory):
        manifest = checklist.load_manifest(directory, suite)
        if manifest.get("_unreadable"):
            out.append((suite, manifest, []))
            continue
        out.append((suite, manifest,
                    checklist.paired(checklist.rows(manifest, index, manuals), index, suite=suite)))
    return out


#: Files in `checklists/` that are not suite manifests, so no page should treat them as one.
#:
#: `decisions.json` holds the reviewed decisions the manifests draw on, and `beyond-checklist.json` holds item ids
#: that answer no upstream checkbox, each with a reason - a registry, not a checklist.  Neither has an `items`
#: list, and listing either as a suite makes the hub print "this suite's manifest could not be read" about a file
#: that was never meant to be read that way: a false alarm about the hub's own files, on a page whose whole job is
#: to report facts about the lab.  `scripts/check_checklist_friendly.py` skips the same names, and a pin keeps the
#: two lists from drifting apart.
NON_SUITES = ("decisions", "beyond-checklist")


def checklist_suites(directory: Path) -> list[str]:
    """Suites that have a manifest, sorted.  Derived from the directory so a new suite appears when its file
    does, with no list to remember.  The files in :data:`NON_SUITES` are not suites: they are the reviewed
    decisions and the beyond-checklist registry that the manifests draw on."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.json")
                  if not path.stem.startswith("_") and path.stem not in NON_SUITES)


#: Words the store owns.  A manifest's `needs` prose may mention them ("automated, passed on both"), and quoting
#: that on the front page would let a document's claim read like this store's verdict - so such a reason is kept on
#: the item's page instead.
_VERDICT_WORD = re.compile(r"\b(passed|failed|unknown|error|skipped)\b", re.IGNORECASE)
#: A reason that is only a marker, which reads better as a sentence than as a quote.
_MARKER_ONLY = re.compile(r"^(automatable|blocked)( as above)?$", re.IGNORECASE)
#: A dotted name (`touchpad.two_finger_scroll`), a path, or a filename: the harness's vocabulary, which the primary
#: view is written to avoid.  On the item's detail page they are shown on purpose.
_CODEISH = re.compile(r"\b[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+\b|[\w./-]*/[\w./-]*|\b[\w.-]+\.(?:py|md|json|txt|deb|ini)\b")
#: A reason that begins by naming the coverage kind ("automated as …", "wired as …") exists to point at bundle ids,
#: so it belongs on the item's page rather than in the primary view.
_MODE_MARKER = re.compile(r"^(automated|automatable|wired)\b", re.IGNORECASE)
#: A tail left dangling when a code reference is lifted out of an otherwise good sentence.
_DANGLING_TAIL = re.compile(r"\s+(as|and|with|under the join key|under the|in|for|of|that|the|a|its)\s*$",
                            re.IGNORECASE)


def _quotable_reason(row: dict[str, Any]) -> str:
    """The manifest's own reason for an item's state, in a form the front page may print, or "" if it may not.

    The screen exists because quoting the manifest's prose verbatim produced two kinds of nonsense and one kind of
    lie.  Item 21's note is "**automated** as `added.sound_amplification_switch` and … (`tests/…`)", and taking out
    the code references left "automated as and (tests/cosmic-settings/)" - worse than no reason.  A note like item
    20's "no verdict stands yet: the 2026-12-28 attempt failed at `setup.sound_page`" holds the word `failed`, and a
    sentence from a document must not read like this store's verdict in a column that means the verdict.  So:

    * any reason holding a word the store owns (`passed`, `failed`, …) is not quoted;
    * a reason that opens by naming the coverage kind is not quoted, because its subject is the bundle ids;
    * a bare marker (`automatable`, `blocked as above`) becomes a sentence in `_checklist_status`;
    * code references go, with the punctuation around them, and a reason that does not survive as at least four
      words is left on the item's page rather than shown in pieces.
    """
    text = str(row.get("needs") or "").replace("**", "").replace("`", "").strip()
    if not text or _VERDICT_WORD.search(text):
        return ""
    first = re.split(r"[.;]\s", text, maxsplit=1)[0].strip()
    if not first or _MARKER_ONLY.fullmatch(first) or _MODE_MARKER.match(first):
        return ""
    cleaned = re.sub(r"\([^()]*\)", lambda m: " " if _CODEISH.search(m.group(0)) else m.group(0), first)
    cleaned = re.sub(r"(?:" + _CODEISH.pattern + r")[,;]?", " ", cleaned)
    cleaned = _DANGLING_TAIL.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip().strip("(),;:").rstrip(",;: ")
    if len(cleaned.split()) < 4:
        return ""
    return (cleaned[:170] + "…") if len(cleaned) > 170 else cleaned


def _checklist_status(row: dict[str, Any]) -> tuple[str, str]:
    """One checklist row's state, and the sentence that says how it is known.

    The order of the cases is the whole point.  A recorded harness verdict outranks everything, because it is a
    machine reading of state; a person's manual record is next and is always labelled as a person's; and only when
    neither exists does the manifest's mode speak - which describes what *could* be measured, not what happened.
    An item with no verdict is never shown as a failure, and an item whose mode is `automated` but which has no
    verdict in this store says "no verdict recorded", not "passed".

    Where the manifest holds a reason (`needs`) the row quotes it, because the first version of this view printed
    one generic sentence about twenty times, which is noise that teaches a reader to skip the column.  What the
    quote is allowed to say is screened by `_quotable_reason`.
    """
    verdict = row.get("verdict")
    if verdict in ("passed", "failed", "unknown"):
        return str(verdict), "the newest run that covered this checkbox recorded it from machine state"
    hand = row.get("manual") or []
    if hand:
        newest = hand[0]
        for record in hand:
            if str(record.get("started") or "") > str(newest.get("started") or ""):
                newest = record
        return f'by hand: {newest.get("verdict") or "no verdict given"}', \
               "a person recorded this; the harness cannot observe it"
    mode = row.get("mode")
    word = {"not-automated": "no test yet", "manual": "needs a person",
            "user-stand-in": "needs a stand-in"}.get(mode, "not settled yet")
    reason = _quotable_reason(row)
    needs = str(row.get("needs") or "").replace("**", "").replace("`", "").strip()
    # An `automated` item's word is always "no verdict recorded" when the store holds none: the mode says a test
    # exists, so a reason like "automatable (slow: …)" would contradict the column next to it.  That note is real
    # and stays on the item's page.
    if mode == "automated":
        if reason and not reason.lower().startswith("automatable"):
            return "no verdict recorded", reason
        return "no verdict recorded", "a test exists, but no collected bundle in this store reported it"
    if reason:
        return word, reason
    if re.fullmatch(r"automatable( as above)?", needs, re.IGNORECASE):
        return word, "no test covers this checkbox yet, and the manifest records that it could be automated"
    if re.fullmatch(r"blocked( as above)?", needs, re.IGNORECASE):
        return word, "the manifest marks this item as blocked; its reason is on the item's page"
    if mode == "manual":
        return "needs a person", "this checkbox is a person's judgement by decision, and nothing has recorded one"
    if mode == "user-stand-in":
        return "needs a stand-in", "the harness can drive it only as far as a person's account of what they saw"
    if mode == "not-automated":
        return "no test yet", "no test in this project claims this checkbox"
    return "unknown", "this item has no mode in the manifest, which is a hub-side gap, not a lab result"


def _checklist_summary(rows: list[dict[str, Any]]) -> str:
    """One line above a suite's table: what this store can speak to, so the rows below are read in that light.

    The sentence that matters most is the one said when nothing is settled - otherwise a page of
    "no verdict recorded" rows looks like a page of quiet failures.
    """
    settled = [row for row in rows if row.get("verdict")]
    not_pass = [row for row in settled if row.get("verdict") in NOT_A_PASS]
    uncovered = [row for row in rows if not row.get("item_ids") and not row.get("manual_ids")]
    parts = [f"{len(rows)} checkbox(es)"]
    # Whose checkboxes: a page that says "40" under a heading naming a 36-line vendor document invites a wrong
    # reading, so the page splits its own number.
    ours = sum(1 for row in rows if not row.get("upstream", True))
    if ours:
        parts[0] += f" ({len(rows) - ours} upstream, {ours} this project added)"
    parts.append(f"{len(settled)} with a verdict" + (f", {len(not_pass)} of them not a pass" if not_pass else ""))
    if uncovered:
        parts.append(f"{len(uncovered)} that no test or manual entry claims")
    line = ", ".join(parts) + "."
    if not settled:
        line += (" Nothing on this page is a failure: every line describes what could be measured, and this "
                 "store holds no reading of it yet.")
    return f'<p class=note>{esc(line)}</p>'


def _checklist_table(rows: list[dict[str, Any]], suite: str) -> str:
    """One suite's checklist as a person reads it: section, the item in one plain sentence, and its state.

    This is the primary view of the project's results: the checklist is the contract, so the front page answers
    item by item in the words the manifest carries, and everything more specific - the checkbox's own phrasing,
    the witness, the decision prose, the evidence files - is one click away on the item's page.
    """
    tables: list[str] = []
    section = None
    rows_in: list[dict[str, Any]] = []

    def flush() -> None:
        if not rows_in:
            return
        body = []
        for row in rows_in:
            word, why = _checklist_status(row)
            friendly = row.get("friendly") or ""
            line = esc(friendly) if friendly else \
                f'{esc(row.get("checkbox") or "")}<span class=note> (no plain-language description in the ' \
                'manifest for this item)</span>'
            # Whose line this is: upstream's contract, or a claim this project added to it.  The two read the
            # same way on the page, so the page has to say - a reviewer must never take our line for Pop!_OS's.
            ours = ("" if row.get("upstream", True) else
                    ' <span class=note>our line, not upstream\'s</span>')
            chip = ""
            if row.get("coverage_friendly"):
                chip = ' <span class=note>our own test - <a href="/checklist/' \
                       f'{esc(suite)}/{esc(row.get("n"))}">how it checks it</a></span>'
            body.append([f'<span class=n>{esc(row.get("n"))}</span>',
                         f'{line}{ours}{chip}<br><span class=note>{esc(why)}</span>',
                         badge(word),
                         f'<a href="/checklist/{esc(suite)}/{esc(row.get("n"))}">detail</a>'])
        tables.append(table(["#", "what this checks", "state", ""], body))

    for row in rows:
        if row.get("section") != section:
            flush()
            section, rows_in = row.get("section"), []
            if section:
                tables.append(f'<h3>{esc(section)}</h3>')
        rows_in.append(row)
    flush()
    return "\n".join(tables) or '<p class=note>This manifest holds no items.</p>'


def checklist_page(store: Store, *, checklists: Path | None = None, suite: str = "") -> str:
    """The checklist itself: the project's contract, and what this store can say about each line of it.

    Four numbers per suite, kept apart because they are four different claims - how many checkboxes there are,
    how many have a verdict, how many are not a pass, and how many no test covers.  A single "covered" number
    would hide the last one, which is usually the interesting one.
    """
    from hub import checklist, qareport

    directory = checklist_dir(store, checklists)
    rows_by_suite = _coverage_rows(store, directory)
    if not rows_by_suite:
        return page("Checklist", banner(
            "No checklist manifests in this hub's tree",
            "The hub reads checklists/&lt;suite&gt;.json from its own checkout; without them it has nothing to "
            "report against. That is a fact about the hub's files, not about whether the project has a "
            "checklist."), current="/checklist")

    # ---- `/checklist` with no suite named is a list of checklists, not every checklist laid out end to end.
    # Asked on 2026-12-29, one step after the same request about the dashboard: two suites of 36 and 35 readable
    # lines is 71 rows on one page, which nobody reads, and the page that answers "which checklist am I looking
    # for" needs one row per checklist.
    if not suite:
        body = []
        rows_html = []
        for name, manifest, rows in rows_by_suite:
            if manifest.get("_unreadable"):
                rows_html.append([f'<b>{esc(name)}</b>',
                                  f'<span class=note>manifest unreadable: {esc(manifest["_unreadable"])}</span>']
                                 + [""] * 6)
                continue
            tally = checklist.counts(checklist.paired(rows, store.item_index(), suite=name))
            settled = tally["with a verdict"]
            source = str(manifest.get("source") or "")
            citation = ('<span class=note>no upstream document named</span>' if not source else
                        f'<a href="{esc(qareport.blob(manifest))}">upstream <code>TESTING.md</code></a>'
                        f'<br><span class=note>document sha256 '
                        f'<code>{esc(str(manifest.get("document_sha256") or "not recorded"))}</code></span>')
            if manifest.get("additions_sha256"):
                ours = sum(1 for _row in rows if not _row.get("upstream", True))
                citation += (f'<br><span class=note>+ {ours} line(s) this project added '
                             f'(sha256 <code>{esc(str(manifest["additions_sha256"]))}</code>)</span>')
            rows_html.append([
                f'<a href="/checklist/{esc(name)}"><b>{esc(name)}</b></a>',
                citation,
                f'<span class=n>{tally["checklist items"]}</span>',
                f'<span class=n>{settled}</span>',
                f'<span class=n>{tally["passed"]}</span>',
                f'<span class=n>{tally["failed"]}</span>',
                f'<span class=n>{tally["checklist items"] - settled}</span>',
                f'<span class=n>{tally["manual"]}</span>',
            ])
        body.append(table(["checklist", "upstream document", "checkboxes", "with a verdict", "passed", "failed",
                           "no verdict", "needs a person"], rows_html, compact=True))
        body.append('<p class=note>One row per checklist: click it for the line-by-line view, where each checkbox '
                    'is written as a sentence and carries its state and a detail page.  <b>A checkbox with no '
                    'verdict is not a failed checkbox</b>, and the last two columns count two different kinds of '
                    'absence - nothing recorded yet, and a person\'s judgement by decision.  What each item is '
                    'covered by, on which side of the A/B pair, is on <a href=/coverage>Coverage</a>.</p>')
        broken = [(name, checklist.join_faults(manifest)) for name, manifest, _ in rows_by_suite]
        broken = [(name, faults) for name, faults in broken if faults]
        if broken:
            body.append(banner("These checklists have a coverage join nobody can vouch for",
                               "In " + ", ".join(esc(name) for name, _ in broken) + ": "
                               + "<br>".join(esc(fault) for _name, faults in broken for fault in faults)
                               + ".  Regenerate with <code>python3 scripts/checklist_join.py</code>, which refuses "
                                 "to write a manifest whose coverage it cannot account for."))
        return page("Checklists", "\n".join(body), current="/checklist",
                    subtitle="One row per checklist in this hub's tree; the lines are a click away.")

    wanted = [entry for entry in rows_by_suite if entry[0] == suite]
    if not wanted:
        known = ", ".join(esc(name) for name, _manifest, _rows in rows_by_suite)
        return page("Checklist", banner("No such checklist",
                                        f'This hub has no manifest named "{esc(suite)}".  It reads: {known}.'),
                    current="/checklist")
    body: list[str] = []
    for name, manifest, rows in wanted:
        body.append(f"<h2>{esc(name)}</h2>")
        if manifest.get("_unreadable"):
            body.append(banner("This suite's manifest could not be read", str(manifest["_unreadable"])))
            continue
        tally = checklist.counts(checklist.paired(rows, store.item_index(), suite=name))
        settled = tally["with a verdict"]
        not_pass = sum(1 for row in rows if row.get("verdict") in NOT_A_PASS)
        body.append('<div class=cards>')
        body.append(_metric(tally["checklist items"], "checkboxes in this suite"))
        body.append(_metric(settled, "with a recorded verdict"))
        body.append(_metric(not_pass, "of those, not a pass"))
        body.append(_metric(tally["not-automated"], "no test covers them yet"))
        body.append('</div>')
        faults = checklist.join_faults(manifest)
        if faults:
            body.append(banner("This suite's coverage join is not accountable",
                               "The manifest has gaps nobody can vouch for, so the verdict column below may be "
                               "missing verdicts that exist: "
                               + "<br>".join(esc(fault) for fault in faults)))
        missing_friendly = [row.get("n") for row in rows if not row.get("friendly")]
        if missing_friendly:
            body.append('<p class=note>Item(s) ' + ", ".join(str(n) for n in missing_friendly)
                        + ' have no plain-language description in the manifest, so this page shows the checkbox\'s '
                          'own wording instead and says so. The gate '
                          '<code>scripts/check_checklist_friendly.py</code> is what keeps this list empty.</p>')
        body.append(_checklist_summary(rows))
        body.append(_checklist_table(rows, name))
        body.append(f'<p class=note>The mode of each item (automated, manual, needs a stand-in, not automated) '
                    f'and the decision prose behind it are on '
                    f'<a href="/coverage">the coverage page</a>, which also shows both sides of the A/B pair.</p>')
    if suite:
        body.append('<p class=note><a href=/checklist>every suite</a></p>')
    return page("Checklist", "\n".join(body), current="/checklist",
                subtitle="The upstream checklists, in the project's own words, with what this store can say about "
                         "each line.")


def _resource_base(store: Store) -> str:
    """The absolute base URL the hub's links should use, or "" for hub-relative.

    A QA export gets pasted into a pull request, where a relative link resolves against the wrong host.  The
    Settings page already stores the address boxes are told to use for resources (`resources.base_url`), and that is
    the same public address of this hub, so the export reuses it rather than inventing a second setting.  When it is
    not set, links stay relative and the export says so on its first lines - an export that quietly produced
    host-less links would look like it was written for a hub nobody can reach.
    """
    from hub import config as hubconfig

    return str(hubconfig.dig(store.load_config(), "resources.base_url") or "")


def export_page(store: Store, suite: str, *, checklists: Path | None = None) -> str:
    """The QA export, on screen: the upstream checklist with its marks, every line linked to its evidence.

    This is the page a person opens when the question is "can this build go out?" - not a table of runs, not a
    dashboard, but the contract itself, marked.  The order, headings and wording are upstream's, so a reviewer
    recognises the checklist; what the hub adds is the box, the reason beside an empty one, and a link to the
    evidence behind each line.

    The two builds are named above the list as **versions with commit tails**, because a branch name is a label that
    moves while a version names one set of bytes.  Nothing here is a verdict the store did not record: an empty box
    always carries its reason, and the reasons keep apart "no test covers this", "no verdict recorded", "only one
    build measured", "not comparable", and "this is a regression".

    Lines this project added to the checklist appear last, in a group headed "Additions this project makes", with the
    additions digest in the facts above them.  They are marked by exactly the same rules - they are not a softer
    tier of claim - and they are kept out of upstream's sections so nobody reads one as the vendor's box.
    """
    from hub import builds, checklist, qareport

    directory = checklist_dir(store, checklists)
    manifest = checklist.load_manifest(directory, suite)
    if manifest.get("_unreadable"):
        return page("QA export", banner("This suite's manifest could not be read", str(manifest["_unreadable"])),
                    current="/export")
    report = qareport.summary(store, suite, manifest)
    body = [f'<p class=lede>{report["proven"]} of {report["total"]} checkboxes are proven on this pair. '
            'An empty box always says why.</p>']
    facts = [f'<dt>{esc(builds.SIDE_LABEL[side])}</dt><dd>{esc(qareport.side_label(report["sides"][side], suite))}</dd>'
             for side in builds.SIDES]
    facts.append(f'<dt>checklist document</dt><dd><code>{esc(report["document_sha256"])}</code> — '
                 f'<a href="{esc(report["blob"])}">{esc(report["blob"])}</a></dd>')
    if report["additions_sha256"]:
        facts.append(f'<dt>our additions</dt><dd>{report["ours"]} line(s), marked in their own section below — '
                     f'<code>{esc(report["additions_sha256"])}</code></dd>')
    body.append("<dl class=facts>" + "".join(facts) + "</dl>")
    if report["regressions"]:
        body.append(banner(f"{len(report['regressions'])} regression(s) on this pair",
                           "Passed on the baseline, failed on the candidate: "
                           + ", ".join(f'line {esc(str(row["n"]))} ({esc(row["checkbox"])})'
                                       for row in report["regressions"])))
    body.append(f'<p class=note>Plain text for a pull request: <a href="/export/{esc(suite)}.md">'
                f'{esc(suite)}-checklist.md</a> — the same marks, reasons and links in markdown.</p>')
    body.append(_export_list(suite, report, root=directory.parent, base=""))
    body.append('<p class=note>Every mark comes from a recorded verdict joined to a build the box itself confirmed. '
                'A line whose only evidence is a person&#39;s manual verdict is linked and left unchecked, because a '
                'manual entry here carries no build attribution. A parent line is marked from its sub-items, and the '
                'line says so.</p>')
    body.append('<p class=note>The links above are relative, because you are already on this hub. The markdown file '
                'uses absolute links, because a pull request is not.</p>')
    return page(f"QA export · {suite}", "\n".join(body), current="/export",
                crumbs=_crumbs(("/", "Dashboard"), ("/export", "QA exports"), (None, suite)),
                subtitle="The upstream checklist, marked from this store's evidence, with a link behind each line.")


def _export_list(suite: str, report: dict[str, Any], *, root: Path, base: str = "") -> str:
    """The marked checklist itself, as an outline that keeps upstream's own nesting.

    Each line is three rows of type, not one long sentence: the claim at reading size, then why it is or is not
    proven, then the links.  Inline made a 36-line checklist read as one 760-word paragraph, and a reviewer
    scanning for the unchecked ones could not find them.

    The lines this project added (`docs/additions/<suite>.md`) are listed after upstream's, in a group labelled as
    ours.  They are not spliced into upstream's sections: the page, like the markdown export, has to keep the
    vendor's contract and our claims apart, or a reviewer reads one of ours as a box Pop!_OS wrote.
    """
    from hub import checklist_doc, qareport

    _document, lines = checklist_doc.load(suite, root)
    by_n = {int(row["n"]): row for row in report["rows"]}

    def item(line, row_n: int) -> str:
        mark, note, rule = report["states"].get(row_n, (" ", "", ""))
        row = by_n.get(row_n)
        links = qareport.evidence_links(row, suite, base=base) if row else []
        parts = [f'<li class="qa{" qachecked" if mark == "x" else ""}" '
                 f'style="margin-left:{line.depth * 20}px">',
                 f'<span class=qamark>{"☑" if mark == "x" else "☐"}</span>'
                 f'<span class=qatext>{esc(line.text)}</span>']
        if note or rule not in ("pair rule", "no coverage"):
            reason = esc(note) + (f' <i>· {esc(rule)}</i>' if rule not in ("pair rule", "no coverage") else "")
            parts.append(f'<span class=qareason>{reason}</span>')
        if links:
            parts.append('<span class=qalinks>' + " · ".join(_as_anchor(link) for link in links) + "</span>")
        parts.append("</li>")
        return "".join(parts)

    out: list[str] = []
    heading_shown, open_group = "", False
    for line in lines:
        heading = f"{line.section} › {line.subsection}" if line.subsection else line.section
        if line.depth == 0 and heading != heading_shown:
            if open_group:
                out.append("</ul></div>")
            heading_shown, open_group = heading, True
            out.append(f'<div class=qagroup><h3>{esc(heading)}</h3><ul class="qa-list">')
        out.append(item(line, line.n))
    _additions_document, addition_lines = checklist_doc.load_additions(suite, root)
    if addition_lines:
        if open_group:
            out.append("</ul></div>")
        out.append('<div class=qagroup><h3>Additions this project makes</h3>'
                   '<p class=note>Not upstream&#39;s boxes: claims this project&#39;s tests settle that '
                   f'<code>TESTING.md</code> never asks, from <code>docs/additions/{esc(suite)}.md</code>. '
                   'Same marks, same join rule, and their own digest in the header above.</p><ul class=qa-list>')
        offset = len(lines)  # the manifest numbers our lines after upstream's, in the same order
        for line in addition_lines:
            out.append(item(line, offset + line.n))
        out.append("</ul></div>")
    return "".join(out)


def _as_anchor(link: str) -> str:
    """One markdown link from the export, as a real anchor: the export and the page state the same facts."""
    match = re.match(r"\[(.*)\]\((.*)\)", link)
    if not match:
        return f"<code>{esc(link)}</code>"
    label, href = match.group(1), match.group(2)
    return f'<a href="{esc(href)}">{esc(label.replace("`", ""))}</a>'


def export_index(store: Store, *, checklists: Path | None = None) -> str:
    """Every QA export this hub can produce, with what each one settles.

    One row per suite, because a release decision is made per package.  The two build columns say whether the pair
    behind a row has actually been measured: "not measured" means the hub declared that side and never ran a verified
    run on it, which is not a bad result - it is the absence of one, and it is printed that way.
    """
    from hub import checklist, qareport

    directory = checklist_dir(store, checklists)
    rows = []
    for suite in checklist_suites(directory):
        manifest = checklist.load_manifest(directory, suite)
        if manifest.get("_unreadable"):
            rows.append([f"<code>{esc(suite)}</code>", "—", "—", manifest["_unreadable"], "—", "—"])
            continue
        report = qareport.summary(store, suite, manifest)
        rows.append([f'<a href="/export/{esc(suite)}"><b>{esc(suite)}</b></a>',
                     f'{report["proven"]} of {report["total"]}',
                     f'<b class="{"bad" if report["regressions"] else "note"}">{len(report["regressions"])}</b>',
                     esc(qareport.side_label(report["sides"]["baseline"], suite)),
                     esc(qareport.side_label(report["sides"]["candidate"], suite)),
                     f'<a href="/export/{esc(suite)}.md">markdown</a>'])
    if not rows:
        return page("QA exports", banner(
            "No checklist manifests in this hub's tree",
            "The hub reads <code>checklists/&lt;suite&gt;.json</code> from its own checkout, and an export is that "
            "checklist marked with this store's verdicts. With no manifest there is nothing to mark - which is a "
            "statement about the hub's files, not about whether the project has a checklist."), current="/export")
    body = [table(["suite", "proven", "regressions", "baseline (A) build", "candidate (B) build", ""], rows,
                  compact=True),
            '<p class=note>Both build columns name the <b>version the box reported</b> and its commit tail, because a '
            'branch name is a label that moves while a version names one set of bytes.  "proven" counts checkboxes '
            'the pair rule settled - it is not a percentage of success, and an unchecked box is not necessarily a '
            'failure.</p>']
    return page("QA exports", "\n".join(body), current="/export",
                crumbs=_crumbs(("/", "Dashboard"), (None, "QA exports")),
                subtitle="One export per suite: the upstream checklist, marked from the hub's evidence.")


def report_markdown(store: Store, suite: str, *, checklists: Path | None = None) -> str | None:
    """The export as plain markdown: what gets pasted into a pull request description.

    The same call that draws the page, so the file and the page cannot disagree about a mark or a link.  Returns
    `None` when the suite has no readable manifest, and the route turns that into an on-screen reason rather than a
    bare 404: "which file is missing, in which directory" is the useful thing to say.
    """
    from hub import checklist, qareport

    directory = checklist_dir(store, checklists)
    manifest = checklist.load_manifest(directory, suite)
    if manifest.get("_unreadable"):
        return None
    return qareport.export(store, suite, manifest, base=_resource_base(store), root=directory.parent)


def run_report_markdown(store: Store, host: str, run_id: str, *,
                        checklists: Path | None = None) -> str | None:
    """One bundle's QA export as markdown: the contract, marked from **that bundle's** verdicts.

    The store-wide export answers "can this build go out?" and only the pair rule can answer that.  A reviewer
    holding one bundle needs a different question answered - *which lines did this run actually settle, and which did
    it leave unspoken* - and borrowing the pair-rule export for that would either check nothing (one side is never a
    pair) or overstate (one run is never a release).  So this file earns its marks from the bundle alone and says so
    in its first lines, with the weaker rule spelled out above the marks.

    `None` when the bundle names no suite or the manifest cannot be read; the route says which, rather than 404.
    """
    from hub import checklist, qareport

    try:
        meta = store.read_meta(host, run_id)
    except Exception:
        return None
    suite = str((meta or {}).get("suite") or "")
    if not suite:
        return None
    directory = checklist_dir(store, checklists)
    manifest = checklist.load_manifest(directory, suite)
    if manifest.get("_unreadable"):
        return None
    return qareport.run_export(store, host, run_id, suite, manifest, base=_resource_base(store),
                               root=directory.parent)


def checklist_item(store: Store, suite: str, number: str, *, checklists: Path | None = None) -> str:
    """One checklist item, fully: its words, what our test does, the verdict, and the files behind it."""
    from hub import checklist

    directory = checklist_dir(store, checklists)
    manifest = checklist.load_manifest(directory, suite)
    if manifest.get("_unreadable"):
        return page("Checklist item", banner("This suite's manifest could not be read",
                                             str(manifest["_unreadable"])), current="/checklist")
    wanted = next((item for item in manifest.get("items") or [] if str(item.get("n")) == str(number)), None)
    if wanted is None:
        available = ", ".join(str(item.get("n")) for item in manifest.get("items") or [])
        return page("Checklist item", banner(f"No item {number} in {suite}",
                                             f"This suite numbers its items {available}. Nothing was invented to "
                                             "fill the gap."), current="/checklist")
    joined = checklist.paired(checklist.rows(manifest, store.item_index(), store.manuals()),
                              store.item_index(), suite=suite)
    row = next((entry for entry in joined if str(entry.get("n")) == str(number)), {})
    word, why = _checklist_status(row)
    body = [f'<p class=lede>{esc(row.get("friendly") or wanted.get("checkbox") or "")}</p>']
    body.append(facts([
        ("suite / item", f'<code>{esc(suite)}</code> item <span class=n>{esc(number)}</span>'),
        ("section", esc(wanted.get("section") or "not grouped")),
        ("the checkbox's own words", esc(wanted.get("checkbox") or "")),
        ("state", f'{badge(word)} <span class=note>{esc(why)}</span>'),
        ("how this project treats it", esc(f'{wanted.get("mode") or "no mode recorded"}'
                                           + (f' · decided {wanted["decided"]}' if wanted.get("decided") else ""))),
        ("test", (f'<code>{esc(wanted["test"])}</code>' if wanted.get("test")
                  else '<span class=note>no test file covers this checkbox</span>')),
        # The bundle ids a verdict is recorded under.  They are the harness's vocabulary, so they stay off the
        # front page - but on this page a reader needs to see which claim the verdict column was computed from,
        # and whether there is one at all.
        ("bundle ids", ('<span class=mono>' + esc(", ".join(str(name) for name in row.get("item_ids") or []))
                        + '</span>') if row.get("item_ids") else
                       (f'<span class=mono>{esc(", ".join(row.get("manual_ids") or []))}</span> '
                        '<span class=note">(a person\'s record is joined on this name)</span>'
                        if row.get("manual_ids") else
                        '<span class=note>none - no verdict can be joined to this checkbox</span>')),
    ]))
    if row.get("coverage_friendly"):
        body.append("<h2>What our test does</h2>")
        body.append(f'<p class=note>{esc(row["coverage_friendly"])}</p>')
    if wanted.get("decision"):
        body.append("<h2>The decision on this item</h2>")
        body.append(f'<p class=note>{esc(wanted["decision"])}</p>')
    if wanted.get("needs"):
        body.append("<h2>What it still needs</h2>")
        body.append(f'<p class=note>{esc(wanted["needs"])}</p>')
    ids = [str(name) for name in row.get("item_ids") or []]
    if ids:
        body.append("<h2>Verdicts the harness recorded for it</h2>")
        rows_out = []
        for name in ids:
            for entry in store.item_index().get(name, []):
                host, run_id = str(entry.get("host") or ""), str(entry.get("run_id") or "")
                rows_out.append([f'<code>{esc(name)}</code>', badge(entry.get("verdict")),
                                 f'<a href="/run/{esc(host)}/{esc(run_id)}">{esc(run_id)}</a>',
                                 f'<code>{esc(host)}</code>', _when(entry.get("started")),
                                 '<span class=note>' + esc("no build attributed") + '</span>'
                                 if not entry.get("side") else f'<span class=mono>{esc(entry["side"])}</span>',
                                 " ".join(f'<a href="{_bundle_root(host, run_id)}/{esc(str(path))}">'
                                          f'{esc(str(path).rsplit("/", 1)[-1])}</a>'
                                          for path in (entry.get("paths") or [])[:6])
                                 or '<span class=note>no evidence files</span>'])
        body.append(table(["item id", "verdict", "run", "box", "started", "build", "evidence"], rows_out,
                          empty="no collected bundle in this store has reported any of these item ids"))
    else:
        body.append('<p class=note><b>No bundle item id is wired to this checkbox.</b> That is the strongest form '
                    'of "not covered": no test in this project claims it. If the reason is hardware or a missing '
                    'device, the line above says so.</p>')
    hand = row.get("manual") or []
    if hand:
        body.append("<h2>What a person recorded</h2>")
        body.append(table(["entry", "verdict", "operator", "when", "note"],
                          [[f'<a href="/history/manual/{esc(record.get("entry"))}">'
                            f'{esc(record.get("entry"))}</a>',
                            badge(record.get("verdict")), esc(record.get("operator")),
                            _when(record.get("started")), esc(str(record.get("note") or ""))[:300]]
                           for record in hand]))
        body.append('<p class=note>A manual record is a person\'s account of something the harness cannot observe. '
                    'It never becomes a harness verdict.</p>')
    body.append(f'<p class=note><a href=/checklist>the checklist</a> · <a href=/coverage>coverage and the A/B '
                f'pair</a> · <a href=/history>every run</a></p>')
    return page(f"{suite} item {number}", "\n".join(body), current="/checklist",
                subtitle=esc(row.get("friendly") or wanted.get("checkbox") or ""))


def coverage(store: Store, *, checklists: Path | None = None) -> str:
    """Every checklist item, its mode, the test that covers it, and the verdict the harness recorded.

    This is the page that makes a run report mean something: it answers "what does the checklist still not
    settle" rather than "how many items passed".  Three kinds of absence are kept apart because they are three
    different facts - no test covers the item, a test exists but this store holds no verdict for it, and the item
    is a person's check with a manual entry beside it.
    """
    from hub import checklist

    body: list[str] = []
    directory = checklist_dir(store, checklists)
    rows_by_suite = _coverage_rows(store, directory)
    if not rows_by_suite:
        body.append(banner("No checklist manifests in this hub's tree",
                           "The hub reads checklists/<suite>.json from its own checkout. Without them the "
                           "coverage page has nothing to report - which is a statement about the hub's files, "
                           "not about whether the project has a checklist."))
        return page("Coverage", "\n".join(body), current="/coverage")

    for suite, manifest, rows in rows_by_suite:
        body.append(f"<h2>{esc(suite)}</h2>")
        if manifest.get("_unreadable"):
            body.append(banner("This suite's manifest could not be read", str(manifest["_unreadable"])))
            continue
        # Which checkbox is settled by which item id is declared by the test that covers it (`CHECKLIST` in the
        # module, joined by `scripts/checklist_join.py`), and a join that has drifted makes the tallies below wrong
        # in a direction the page cannot see: a wired checkbox counted as uncovered, or an id no test file contains
        # counted as covered.  The generator refuses to write such a manifest, so anything reaching this page came
        # from a hand edit or an older checkout - and the page says so rather than printing the number.
        join_faults = checklist.join_faults(manifest)
        if join_faults:
            body.append(banner("This suite's coverage join is not accountable",
                               "This manifest has gaps nobody can vouch for, so the counts on this page are not "
                               "trustworthy: " + "<br>".join(esc(fault) for fault in join_faults)
                               + ".  Regenerate with <code>python3 scripts/checklist_join.py</code> - it fails "
                                 "rather than writing a manifest whose coverage it cannot account for."))
        plans = (manifest.get("join_gaps") or {}).get("lines_without_coverage") or []
        if plans:
            body.append(banner("Not on the harness yet",
                               f"{len(plans)} of this suite's checkboxes have no test that settles them. Each one "
                               "says on its row why, and what would settle it; that is coverage to write, not a "
                               "result about the software under test.", info=True))
        tally = checklist.counts(rows)
        body.append(strip({}, extra={
            "checklist items": tally["checklist items"],
            "automated": tally["automated"],
            "manual by decision": tally["manual"],
            "checked with a stand-in app": tally["user-stand-in"],
            "not automated yet": tally["not-automated"],
            "mode not stated": tally["unknown"],
            "with a recorded verdict": tally["with a verdict"],
            "latest verdict passed": tally["passed"],
            "latest verdict failed": tally["failed"],
            "paired on both builds": tally["paired on both builds"],
            "one build only": tally["baseline (A) only"] + tally["candidate (B) only"],
            "not attributed to a build": tally["not attributed to a build"],
        }))
        body.append(f'<p class=note>Source: <code>{esc(manifest.get("source"))}</code>, parsed from '
                    f'<code>{esc(manifest.get("parsed_from"))}</code>. The item text is the document&#39;s own; '
                    'the '
                    'modes and the item-to-id mapping are reviewed decisions in <code>checklists/</code>.</p>')
        body.append(search_box(placeholder="filter by item, mode or section"))
        rows_html = []
        for row in rows:
            evidence = ""
            if row.get("run_id"):
                root = _bundle_root(str(row.get("host")), str(row.get("run_id")))
                evidence = (f'<a href="/run/{esc(row["host"])}/{esc(row["run_id"])}">run</a>'
                            + "".join(f'<a href="{root}/{esc(path)}">{esc(path.rsplit("/", 1)[-1])}</a>'
                                      for path in (row.get("paths") or [])[:4]))
            manual = "".join(f'<a href="/manual/{esc(record["entry"])}">{esc(record["verdict"] or "open")}</a>'
                             for record in (row.get("manual") or [])[:3])
            test = (f'<a href="/item?name={esc(row["item_ids"][0])}"><code>{esc(row["test"])}</code></a>'
                    if row.get("test") and row.get("item_ids") else
                    (f'<code>{esc(row["test"])}</code>' if row.get("test") else
                     '<span class=note>no test covers this item</span>'))
            rows_html.append([
                f'<span class=mono>{esc(row.get("n"))}</span>',
                badge(row.get("verdict")) if row.get("verdict") else
                '<span class=note>no verdict recorded</span>',
                _side_cell((row.get("sides") or {}).get("baseline"),
                           unverified=bool((row.get("sides") or {}).get("unattributed"))),
                _side_cell((row.get("sides") or {}).get("candidate"),
                           unverified=bool((row.get("sides") or {}).get("unattributed"))),
                f'<span class=chip>{esc(row["mode"])}</span>',
                f'<b>{esc(row["checkbox"])}</b>'
                + (f'<div class=note>{esc(row["section"])}</div>' if row.get("section") else "")
                + (f'<div class=note>decision ({esc(row.get("decided"))}): {esc(row["decision"])}</div>'
                   if row.get("decision") else "")
                + (f'<div class=note>needs: {esc(row["needs"])}</div>' if row.get("needs") and
                   row["mode"] != "automated" else ""),
                test,
                ((f'<span class=note>{esc(", ".join(row["item_ids"]))}</span>' if row.get("item_ids") else "")
                 + (f'<span class=note>manual join key: {esc(", ".join(row["manual_ids"]))}</span>'
                    if row.get("manual_ids") else "")),
                f'<span class=evid>{evidence or '<span class=note>nothing collected</span>'}</span>',
                manual])
        body.append(table(["#", "latest verdict", "A · baseline", "B · candidate", "mode",
                           "the checklist asks", "test", "bundle ids", "evidence", "manual entry"],
                          rows_html, compact=True))
        body.append(f'<p class=note>{tally["checklist items"]} items listed, which is the whole checklist for '
                    f'this suite: no row is hidden and no row is invented. A "no verdict recorded" cell means this '
                    'store holds no collected bundle that recorded that id - it does not mean the item passed or '
                    'failed.  In the two build columns, "none" means no verdict here was verified against that '
                    'declared build, and "no verified build" means a verdict exists but the run that made it never '
                    'proved which build it was taken on.</p>')
    return page("Coverage", "\n".join(body), current="/coverage",
                subtitle="The upstream checklists, this project's coverage of each item, and the verdicts on record.")


#: How many runs the front page lists before it says "and N more, on the page that lists them".  Asked on
#: 2026-12-30: "it's fine at the start where we've so far only got 2 but what about when there are 20 or more?"  A
#: dashboard that grows with the store stops being a dashboard, so the front page caps its list - and always states
#: how many it left out, so a capped page never reads as the whole store.  The checklist block is gone rather than
#: capped: the nav bar reaches it from every page, so a copy here would only grow.  See `index`.
DASHBOARD_RUNS = 12


def _build_chip(build: Any) -> str:
    """A run's side of the pair, in a table cell."""
    from hub import builds

    if not isinstance(build, dict) or not build:
        return '<span class=note>side not recorded</span>'
    side = str(build.get("side") or "candidate")
    return (f'<span class="chip">{esc(builds.SIDE_LABEL.get(side, side))}</span>'
            + f' {badge(build.get("verdict"))}')


def _build_cell(build: Any) -> str:
    """Which side a run belongs to, and whether the box agreed with the declaration."""
    from hub import builds

    if not isinstance(build, dict) or not build:
        return '<span class=note>not recorded: this run predates the hub naming a build</span>'
    side = str(build.get("side") or "candidate")
    return f'<b>{esc(builds.SIDE_LABEL.get(side, side))}</b> ' + badge(build.get("verdict"))


def _build_block(store: Store, build: dict[str, Any], meta: dict[str, Any]) -> str:
    """What was declared, what the box said, and what that means for the verdicts on this page.

    Five verdicts, five sentences, because they are five different facts: `matched` is the comparison a
    regression result needs; `mismatched` means these verdicts belong to a build nobody intended; `not declared`
    means nothing validated them; `not recorded` is a collection gap; `unverifiable` is the hub admitting it
    could not ask.  None of them is rendered as a pass.
    """
    from hub import builds

    if not build:
        return ('<p class=note>No build record: this run predates the hub comparing a box against a declared '
                'build, so nothing here validates which build produced these verdicts.</p>')
    verdict = str(build.get("verdict") or "")
    details = [str(line) for line in (build.get("detail") or [])]
    head = {
        "matched": "The box was on the build this run is a claim about",
        "mismatched": "The box was not on the build this run was supposed to be about",
        "not declared": "No build is declared for this side, so nothing validated this run",
        "not recorded": "The box did not report the packages this suite is about",
        "unverifiable": "The hub could not ask the box which build it was on",
    }.get(verdict, "The build comparison returned something unrecognised")
    out = [banner(head, "; ".join(details) or "(no detail recorded)", ok=verdict == "matched")]
    expected = build.get("expected") or {}
    found = build.get("found") or {}
    subject = str(build.get("subject") or builds.subject_for(str(meta.get("suite") or "")))
    rows = []
    for name in sorted(found):
        judged = name == subject
        state = found.get(name) or {}
        rows.append([f'<code>{esc(name)}</code>' + ('' if judged else ' <span class=note>context</span>'),
                     f'<code>{esc(expected.get("version") or "—")}</code>' if judged
                     else '<span class=note>not judged</span>',
                     f'<code>{esc(expected.get("commit") or "—")}</code>' if judged
                     else '<span class=note>not judged</span>',
                     f'<code>{esc(state.get("installed") or "not recorded")}</code>',
                     f'<code>{esc(state.get("commit") or "not recorded")}</code>'])
    if not rows:
        rows = [[f'<code>{esc(name)}</code>', f'<code>{esc(expected.get("version") or "—")}</code>',
                 f'<code>{esc(expected.get("commit") or "—")}</code>',
                 f'<code>{esc(state or "not recorded")}</code>', '<span class=note>not recorded</span>']
                for name, state in sorted((build.get("labels") or {}).items())]
    out.append(table(["package", "declared version", "declared commit", "installed", "its commit"], rows,
                     compact=True, empty="neither a declaration nor a box answer to compare"))
    out.append(_left_on_line(meta))
    out.append(_pair_gap_note(store, meta))
    return "".join(out)


def _left_on_line(meta: dict[str, Any]) -> str:
    """Which side the box was left on, in the box's own words, after this run.

    A pair job ends with the machine on the other build, and the next submission's expectation depends on that.
    An empty record is not "nothing changed": it means the box's version answer matched neither declaration, or
    matched both because the two sides were declared identically - and the sentence says so instead of guessing.
    """
    from hub import builds

    if "left_on" not in meta:
        return ('<p class=note>Which build the box was left on was not recorded for this run, so a later run on '
                'this machine cannot be read against it.</p>')
    side = str(meta.get("left_on") or "")
    if side in builds.SIDES:
        return (f'<p class=note>After this run the box is on <b>{esc(builds.SIDE_LABEL[side])}</b>, as its own '
                '<code>apt-cache policy</code> answer says. A run submitted against this machine next is measured '
                'against that build unless somebody moves it.</p>')
    return ('<p class=note>After this run the box&#39;s version answer matches neither declared side - or both, '
            'if the two sides were declared the same build. Either way a later run here cannot be labelled A or B '
            'from the box&#39;s own answer.</p>')


def _subject_of_run(store: Store, host: str, meta: dict[str, Any]) -> tuple[str, str]:
    """The package this run's verdicts are a claim about, and in plain words how that name was arrived at.

    Three sources, ordered by how directly they speak about **this** run, and the page says which one it used:

    * the run's own build check (`build.subject`) - the strongest, because it is in the record;
    * this hub's settings for the run's suite and side, which is a plan the box was never compared against when
      the run carries no build check;
    * the harness's table for the suite, which is a convention and is labelled as one.

    `builds.subject_for()` deliberately answers for an unknown suite with a guess, so it is not used here by
    that route: an unknown suite gets the empty string and a sentence saying nothing names this run.  A label
    guessed onto a run is how a run starts to claim it tested a package it never touched.

    The second value is **plain text**, not markup: it is passed to `banner()`, which escapes its argument, and
    to `facts()`, which does not - so it is built without markup or entities and each call site escapes what it
    needs.  A string that is half-markup is how a page ends up printing `&lt;code&gt;`.
    """
    from hub import builds

    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    subject = str(build.get("subject") or "")
    if subject:
        return subject, "named by this run's own build check"
    suite = str(meta.get("suite") or "not recorded")
    side = str(build.get("side") or builds.side_of(meta))
    package = str(builds.declared(store.load_config(), suite, side, host=host).get("package") or "")
    if package:
        return package, (f"named by this hub's settings for suite {suite} on {builds.SIDE_LABEL[side]}; this run "
                         "carries no build check, so that declaration was never compared with the box's answer")
    if suite in builds.SUITE_SUBJECT:
        return builds.SUITE_SUBJECT[suite], (f"named only by the harness's table for suite {suite} - neither this "
                                             "run's record nor this hub's settings do")
    return "", "nothing names a package for this run"


def _archive_text(origin: dict[str, Any]) -> str:
    """One origin line of an `apt-cache policy` version table, in the words a reviewer checks it in."""
    uri = str(origin.get("uri") or origin.get("origin") or "")
    if not uri:
        return "an archive line the hub could not read"
    bits = [f'<code>{esc(uri)}</code>']
    if origin.get("suite"):
        bits.append(esc(str(origin["suite"])))
    if origin.get("arch"):
        bits.append(esc(str(origin["arch"])))
    bits.append(f'priority {esc(origin.get("priority"))}')
    return " ".join(bits)


def _package_state(store: Store, host: str, meta: dict[str, Any]) -> str:
    """What the box's version block says about the package under test, in a form a person can read.

    The block used to be reachable only as the verbatim `apt-cache policy` dump at the bottom of the page, where
    the package a run is about sits in an alphabetical list of eight - asked on 2026-12-30 about exactly that
    screenshot: "this really needs to show data for the package actually being tested".  The dump stays, verbatim,
    because it is the evidence; what is added above it is the reading of it: the subject first, then the version
    table the box's own lists returned - installed versus candidate, the priority numbers, and which archive
    offers what.

    Nothing here is inferred.  Every line comes from `parse_apt_policy` applied to the bytes the box sent, and the
    four things it cannot say are said instead: no version block collected, the block mentions no such package,
    the version table is unreadable, and no source names this run's package.
    """
    from hub import builds

    versions = meta.get("versions") if isinstance(meta.get("versions"), dict) else {}
    raw = str(meta.get("versions_raw") or "")
    command = str(meta.get("versions_command") or "")
    asked = f' by <code>{esc(command)}</code>' if command else ""
    if not versions:
        if raw.strip():
            lines = len(raw.splitlines())
            return (f'<p class=note>The box answered{asked} and the hub could not read a package out of '
                    f'{lines} line{"" if lines == 1 else "s"} of it.  The answer is kept verbatim under '
                    '<b>Raw records</b>, and nothing is inferred from it here.</p>')
        return (f'<p class=note>No version block in this run&#39;s record: the box was never asked what it was '
                'running, or the answer did not survive the collect.  Which build produced these verdicts is '
                'therefore not in this record - a gap in what the hub collected, not a fact about the box.</p>')

    subject, provenance = _subject_of_run(store, host, meta)
    count = f'{len(versions)} package{"" if len(versions) == 1 else "s"}'
    out: list[str] = [f'<p class=note>The box was asked{asked}, and answered about {count}.  Read here with the '
                      'package this run is a claim about first; the verbatim answer, in the order the box gave '
                      'it, is under <b>Raw records</b>.  Whether the box matched what this hub declared is the '
                      'build block above; this section is the box&#39;s own state, and what its lists would '
                      'offer it.</p>']

    if not subject:
        out.append('<p class=note><b>No package is named for this run</b>, so nothing below can be marked as the '
                   'one its verdicts describe.  This run has no build record, this hub declares no target package '
                   'for its suite, and its suite is not one the harness has a table for.</p>')
    elif subject not in versions:
        out.append(banner("The version block does not mention the package this run is about",
                          f"{subject} ({provenance}) is not among the {count} in the box's answer.  That is what "
                          "the box reported back; it is not proof the package is absent from the box, and it is "
                          "why the verbatim answer below is the thing to check."))
    else:
        block = versions[subject] or {}
        installed = str(block.get("installed") or "")
        candidate = str(block.get("candidate") or "")
        commit = str(block.get("commit") or "")
        out.append(f"<h3><code>{esc(subject)}</code> - the package this run&#39;s verdicts describe</h3>")
        out.append(facts([
            ("installed on that box", f'<code>{esc(installed)}</code>' if installed
             else '<span class=note>the block does not state an installed version</span>'),
            ("candidate - what a plain install would pick", f'<code>{esc(candidate)}</code>' if candidate
             else '<span class=note>the block does not state a candidate</span>'),
            ("commit the version names", f'<code>{esc(commit)}</code>' if commit
             else '<span class=note>no commit tail in this version, so the commit was never checked</span>'),
            ("how the package for this run was named", esc(provenance)),
        ]))
        entries = block.get("versions") or []
        if not entries:
            out.append('<p class=note>The hub cannot read this package&#39;s version table from the answer - the '
                       'rows are not the shape <code>parse_apt_policy</code> was written against.  <b>&#34;Cannot '
                       'read it&#34; is not &#34;nothing offers it&#34;</b>: the verbatim block under <b>Raw '
                       'records</b> is the record, and a job that needed one of these versions would refuse rather '
                       'than install a guess.</p>')
        else:
            rows = [[f'<code>{esc(entry.get("version"))}</code>',
                     "<b>installed</b>" if entry.get("installed") else '<span class=note>on the lists, not '
                                                                       'installed</span>',
                     f'<span class=n>{esc(entry.get("priority"))}</span>',
                     "; ".join(_archive_text(origin) for origin in (entry.get("origins") or []))
                     or '<span class=note>no archive line the hub could read for this version</span>',
                     # The commit tail of *that* version, so the two sides of a pair can be told apart in this one
                     # table without reading a full version string off the screen.
                     (f'<code>{esc(parse_version_commit(str(entry.get("version") or "")))}</code>'
                      if parse_version_commit(str(entry.get("version") or ""))
                      else '<span class=note>no commit tail</span>')]
                    for entry in entries]
            out.append(table(["version this box's lists offer", "", "priority", "offered by", "its commit"],
                             rows, compact=True))
            other_versions = [entry for entry in entries if not entry.get("installed")]
            if other_versions:
                out.append(f'<p class=note>The box&#39;s own lists offer '
                           f'{len(other_versions)} other version{"s" if len(other_versions) != 1 else ""} of this '
                           'package.  Which one <code>apt</code> installs is decided by the priority '
                           'numbers above, not by which string is newest - and moving a box to one of them is '
                           f'what the install steps on <a href=/start>Start a run</a> do, never this page.</p>')
            else:
                out.append('<p class=note>Nothing else in the box&#39;s answer offers another version of this '
                           'package, so the box is on the only version its own lists know about.</p>')

    suite = str(meta.get("suite") or "")
    context = list(builds.context_for(suite)) if suite in builds.SUITE_SUBJECT else []
    beside = [(name, info) for name, info in sorted(versions.items())
              if name != subject and name in context]
    # Everything else in the answer belongs to no claim this run makes.  New records cannot contain any - the
    # collect now asks the suite's own packages (`builds.collect_packages`) - but records collected before
    # 2026-12-30 were all asked the same eight-package list, so an old run still carries `cosmic-panel`,
    # `cosmic-comp` and `system76-power`.  They are named, folded, and not tabled: deleting them from the page
    # would misdescribe what was collected, and showing them as rows is what made a cosmic-settings run look like
    # a claim about the power daemon.
    unrelated = [name for name in sorted(versions) if name != subject and name not in context]
    if beside:
        rows = []
        for name, info in beside:
            state = info or {}
            rows.append([f'<code>{esc(name)}</code>',
                         "beside the subject, never judged",
                         f'<code>{esc(state.get("installed"))}</code>' if state.get("installed")
                         else '<span class=note>not installed</span>',
                         f'<code>{esc(state.get("candidate"))}</code>' if state.get("candidate")
                         else '<span class=note>not stated</span>',
                         f'<code>{esc(state.get("commit"))}</code>' if state.get("commit")
                         else '<span class=note>no commit tail</span>'])
        out.append("<h3>The packages beside the subject</h3>")
        out.append(table(["package", "what it is here", "installed", "candidate", "its commit"], rows, compact=True))
        out.append('<p class=note>Each of these is stamped from its own build: the app&#39;s version and the '
                   'daemon&#39;s differ by design, which is why only the package named above is judged against a '
                   'declaration.  A context package is recorded because &#34;the app is this build and beside it '
                   'sits this daemon&#34; is the claim a reviewer reads.</p>')
    if unrelated:
        out.append(f'<details><summary>{len(unrelated)} package'
                   f'{"s" if len(unrelated) != 1 else ""} in this answer that are not part of this suite&#39;s claim'
                   f'</summary><p class=note>This run was collected by a hub that asked every run the same list of '
                   'packages.  They are named here because that is what the record contains, and kept out of the '
                   'tables above because this run&#39;s verdicts are a claim about '
                   f'<code>{esc(subject)}</code>{", and the packages beside it" if context else ""}, not about these.  '
                   'A collect now asks only the suite&#39;s own packages, so newer records do not carry them.</p>'
                   f'<p class=mono>{esc(", ".join(unrelated))}</p></details>')
    return "".join(out)


def _provisioning_cell(meta: dict[str, Any]) -> str:
    """Which machine this bundle came from: the overlay the box said it was running."""
    record = meta.get("provisioning") if isinstance(meta.get("provisioning"), dict) else {}
    if not record:
        return '<span class=note>not recorded: this run predates the hub asking a box what it is running</span>'
    if record.get("_unreadable"):
        return f'<span class=note>the box did not answer: {esc(str(record["_unreadable"])[:180])}</span>'
    return (f'<span class=mono>{esc(record.get("scheme") or "?")} / {esc(record.get("overlay") or "?")}</span>'
            f' <span class=note>root subvolume {esc(record.get("subvol") or "?")} '
            f'id {esc(record.get("subvolid") or "?")}, tool {esc(record.get("tool") or "?")}</span>')


def _machine_note(store: Store, meta: dict[str, Any]) -> str:
    """Whether the run next to this one on the same box came from the same machine state.

    An overlay's *name* is not its state: `immutable reset` re-snapshots the same name as a new subvolume, so two
    runs both "in `@overlay-test`" can be a box that was wiped in between.  The subvolume id is what tells them
    apart, and this sentence is where a reader finds out before comparing two verdicts.
    """
    here = meta.get("provisioning") if isinstance(meta.get("provisioning"), dict) else {}
    if not here.get("overlay"):
        return ('<p class=note>This run has no machine record, so nothing here can say whether the runs either '
                'side of it came from the same overlay. That is a collection gap of the hub\'s, not a fact about '
                'the box.</p>')
    peers = [other for other in store.runs(str(meta.get("host") or ""))
             if str(other.get("run_id") or "") != str(meta.get("run_id") or "")
             and isinstance(other.get("provisioning"), dict) and other["provisioning"].get("overlay")]
    if not peers:
        return ('<p class=note>No other run from this box has a machine record, so this run is the first '
                'reference point for which overlay its verdicts came from.</p>')
    peer = peers[0]["provisioning"]
    if peer.get("overlay") != here.get("overlay"):
        return (f'<p class=note><b>Different machine:</b> the run before this one here was in overlay '
                f'<span class=mono>{esc(peer.get("overlay"))}</span> and this one in '
                f'<span class=mono>{esc(here.get("overlay"))}</span>. A config, package or profile written in the '
                'earlier run is not necessarily present in this one, so the two runs are not a before/after of one '
                'machine unless the overlays were built from the same source.</p>')
    if peer.get("subvolid") and peer.get("subvolid") != here.get("subvolid"):
        return (f'<p class=note><b>Same overlay name, different subvolume:</b> the earlier run was in '
                f'<span class=mono>{esc(peer.get("subvol"))}</span> id '
                f'{esc(peer.get("subvolid"))} and this one in id {esc(here.get("subvolid"))}. The box was '
                'freshened between these runs, so anything written in the earlier one is gone.</p>')
    return (f'<p class=note>Same machine as the previous run here: overlay '
            f'<span class=mono>{esc(here.get("overlay"))}</span>, root subvolume id '
            f'{esc(here.get("subvolid") or "not recorded")}. State written by that run can be read by this one.</p>')


def _pair_gap_note(store: Store, meta: dict[str, Any]) -> str:
    """How much of this suite has a verdict on the other side of the pair.

    The store exists to make this sentence possible: not "this run passed 30 items" but "these 30 items have
    never been checked against the other build", with the command that would close the gap.  The hub runs that
    command only for a job whose submitter ticked the box-switch, and records it; otherwise it names the command
    and leaves the machine alone, because what a machine has installed is a decision about the machine.
    """
    from hub import builds

    suite = str(meta.get("suite") or "")
    side = str((meta.get("build") or {}).get("side") or "candidate")
    other = "baseline" if side == "candidate" else "candidate"
    pairs = builds.pair_state(store.item_index(), suite=suite or None)
    only_here = sum(1 for entry in pairs.values() if entry.get(side) and not entry.get(other))
    both = sum(1 for entry in pairs.values() if entry.get(side) and entry.get(other))
    unattributed = sum(1 for entry in pairs.values()
                       if entry.get("unattributed") and not (entry.get("baseline") or entry.get("candidate")))
    expected = builds.declared(store.load_config(), suite, other, host=str(meta.get("host") or ""))
    # `sentences`, not `words`: `words` is this module's alias for `hub.vocabulary`, and a local list by that name
    # would be a place where the vocabulary's own functions stop being reachable.
    sentences = [f"{both} item(s) in this suite have a verdict on both builds; {only_here} have one on "
                 f"{builds.SIDE_LABEL[side]} only, and those are single observations rather than comparisons."]
    if unattributed:
        sentences.append(f"{unattributed} item(s) have a verdict whose run never proved which build it was taken on, "
                         "so they are not counted on either side of the pair.")
    if expected.get("version"):
        package = builds.subject_for(suite)
        held = str(expected.get("deb") or "")
        how = builds.install_hint(package, str(expected["version"]), held=held)
        if held:
            sentences.append(f"To close a gap, this box has to be on {builds.SIDE_LABEL[other]} "
                             f"({expected['version']}), which the archives here do not carry: the hub publishes "
                             f"{held} on its Resources page, copies it to the box and installs that file ({how}).  "
                             "Tick the box-switch on the submit form and the hub does that, proving the version from "
                             "the box's own answer; without the tick the command is yours to run.")
        else:
            sentences.append(f"To close a gap, this box has to be on {builds.SIDE_LABEL[other]} "
                             f"({expected['version']}).  Submit a run for that side and tick the box-switch, and the "
                             f"hub installs it, proves the version from the box's own answer, reboots and waits - "
                             f"recording every step.  Without the tick the hub changes nothing on the machine and the "
                             f"command is yours to run: {how}.")
    else:
        sentences.append(f"Nothing is declared for {builds.SIDE_LABEL[other]} of this suite, so there is no other "
                         "side to run yet.")
    return f'<p class=note>{" ".join(esc(word) for word in sentences)}</p>'


def _build_claim(entry: Any) -> str:
    """Which side of the pair one recorded verdict belongs to, or why that cannot be said.

    This reads an **index entry** (`build`, `build_verdict`), which is a different shape from the run record
    `_build_cell` renders: an index entry says what one verdict claimed, a run record says what the whole run was
    checked against.  Keeping them apart is deliberate - merging the two is how a per-item cell starts reporting a
    run-level verdict it never saw.

    Three states are kept apart on the item pages: no build recorded at all (an older run), a side named but never
    verified, and a side the box confirmed.
    """
    from hub import builds

    side = str((entry or {}).get("build") or "")
    verdict = str((entry or {}).get("build_verdict") or "")
    if not side:
        return '<span class=note>build not recorded</span>'
    label = builds.SIDE_LABEL.get(side, side)
    if verdict == "matched":
        return f'<span class="chip">{esc(label)}</span>'
    return f'<span class="chip">{esc(label)}</span> <span class=note>{esc(verdict or "unverified")}</span>'


def _side_cell(entry: Any, *, unverified: bool = False) -> str:
    """An item's newest verdict on one side of the pair, or the words saying there is none.

    Two different "none", because they are two different facts and the page is read by someone deciding what to run
    next: `none` means no verdict here was verified against that declared build, while `no verified build` means a
    verdict **does** exist and its run never proved which build it was taken on.  Collapsing the second into the
    first would hide the runs whose build claim the hub could not check.
    """
    if not entry:
        return '<span class=note>no verified build</span>' if unverified else '<span class=note>none</span>'
    return (badge(entry.get("verdict")) + f' <span class=note>{esc(entry.get("host"))} '
            f'{esc(_when(entry.get("started")))}</span>')


def _targets_form(document: dict[str, Any], *, host: str = "") -> str:
    """The A/B declaration: the expected version and commit per suite, per side.

    These stay in the hub's document and are **not** delivered to a box: "which build do we believe this machine
    is on" is a claim about the lab, and writing it into a box's own config would let the box's file be read as
    the hub's belief.  A box that needs different values - a 24.04 machine and a 26.04 machine genuinely differ
    - sets them in its own profile, which is why this block is drawn for a host page too.

    It is the only place these fields appear on a page.  Duplicating them in the form below would put two inputs
    with the same name on one page, and because a blank submission **removes** a setting, the form submitted last
    would silently decide which build the hub believes a box is on.
    """
    from hub import builds, config as hubconfig

    action = "/settings/host" if host else "/settings"
    effective = hubconfig.effective(document, host) if host else hubconfig.effective(document)
    parts = ['<p class=note>The version and commit a box is expected to be running, per suite and per side.  A '
             'run on a side the box is not on is refused before the box is armed, and the record names both '
             'versions.  Left blank, runs still happen and record what they found, with nothing validating them '
             '- which the run page says out loud.</p>']
    parts.append(f'<form method=post action={action}>')
    if host:
        parts.append(f'<input type=hidden name=host value="{esc(host)}">')
    for suite, subject in sorted(builds.SUITE_SUBJECT.items()):
        parts.append(f'<div class=row><b class=note>{esc(suite)}</b>'
                     f'<span class=note>judged package: <code>{esc(subject)}</code>'
                     + (f'; recorded but not judged: '
                        f'{", ".join(f"<code>{esc(name)}</code>" for name in builds.context_for(suite))}'
                        if builds.context_for(suite) else '') + '</span>')
        for path, _kind in builds.field_paths(suite):
            spec = hubconfig.field(path) or {}
            parts.append(_input_for(spec, hubconfig.dig(effective, path)))
        parts.append('</div>')
    label = "Save this box's declared builds" if host else "Save the declared builds"
    parts.append(f'<div class=row><input type=submit value="{label}">'
                 f'<a class=quiet href=/settings{"?host=" + esc(host) if host else ""}>reload</a></div></form>')
    parts.append('<p class=note>One version per suite and side, and it is the <b>subject</b> package that is '
                 'judged. A COSMIC build stamps each package from its own build - measured on the 24.04 lab box: '
                 '<code>cosmic-settings 1.12.0~1798041764~24.04~93fdf5e</code> beside '
                 '<code>cosmic-settings-daemon 1.12.0~1797612346~24.04~966416c</code> - so judging the daemon '
                 'against the app&#39;s declaration would refuse a box that is exactly right. Companions are '
                 'recorded next to the verdict and not judged.</p>')
    parts.append('<p class=note>These settings stay on the hub.  A box that needs different values overrides '
                 'them in its own profile on this page.</p>')
    parts.append('<p class=note><b>A side can be a branch instead of a remembered version.</b>  Pop publishes a '
                 'staging archive per branch and per pull request at '
                 '<code>http://apt.pop-os.org/staging/&lt;branch&gt;</code>, and this box&#39;s own '
                 '<code>apt-manage add -y popdev:&lt;branch&gt;</code> registers it.  Write the branch name without '
                 'the <code>popdev:</code> prefix (measured: the published index holds 278 branch names, using '
                 'letters, digits, dots and dashes only).  A branch is rebuilt whenever the branch moves, so the '
                 'version for that side is <b>read from the box</b> after the source is added and '
                 '<code>apt-get update</code> has read it - the hub never installs a number it made up.  What '
                 '<code>apt-cache policy</code> then shows for one package is both builds, which is the point: the '
                 'release archive&#39;s version at priority 1001, and the branch&#39;s at 1002 once '
                 '<code>apt-manage</code> writes its pin (measured: <code>cosmic-settings</code> '
                 '1.12.0~1798041764~26.04~93fdf5e from the release archive beside '
                 '1.12.0~1798469446~26.04~081599f from <code>testing-cosmic-settings-pr2378</code>).</p>')
    parts.append('<p class=note>Left blank, the version and held-package slots work exactly as before.  A side may '
                 'declare both; the version wins, because a declared version is a claim about one specific build and '
                 'is checked against the box the same way.</p>')
    return "".join(parts)


def _code_identity(meta: dict) -> dict:
    """Which of this repo's code the run was produced by, read out of the deploy step the hub itself ran.

    The run page used to say "code on the box: not recorded" for runs whose deploy step had printed the digest
    (`scripts/deploy.sh` compares `harness.artifacts.code_digest.summary_line` on both sides and refuses a
    mismatch), because that value lives in the step's recorded tail, not in `versions.txt` - which is
    `apt-cache policy` output and names only the packages under test.  A verdict whose code identity is unknown
    cannot be put in a build column, so this parses what the hub already stored rather than leaving the cell
    blank: the tail is verbatim text the hub wrote, and the digest format is `deploy.sh`'s own
    `"<file count> <sha>"` summary line.
    """
    out: dict = {}
    for step in meta.get("steps") or []:
        if not str(step.get("step", "")).startswith("deploy"):
            continue
        tail = str(step.get("tail") or "")
        found = re.findall(r"box code:\s*(\d+)\s+([0-9a-f]{6,})", tail)
        if found:
            files, digest = found[-1]
            out.update({"digest": digest, "files": int(files), "step": step.get("step")})
        if "code matches" in tail:
            out["agrees"] = True
        elif "MISMATCH" in tail:
            out["agrees"] = False
        local = re.findall(r"local code:\s*(\d+)\s+([0-9a-f]{6,})", tail)
        if local:
            out["hub_digest"] = local[-1][1]
    return out


def _code_cell(meta: dict) -> str:
    """The cell that answers "which of this harness's code produced these verdicts".

    Only one source can answer that: the deploy step's recorded output.  `versions.txt` is `apt-cache policy`
    output - the packages under test - and an earlier version of this cell looked for a `code_digest` key in it,
    a key nothing ever wrote, which is why the cell read "not recorded" for runs that had a digest in their own
    step list.  When no deploy step carries a digest the cell says so and says what is missing, rather than
    borrowing a number from a file that measures something else.
    """
    identity = _code_identity(meta)
    if not identity.get("digest"):
        return ('<code>not recorded</code> <span class=note>no deploy step in this run\'s record carried a '
                'code digest, so these verdicts cannot be tied to a checkout</span>')
    note = ("the deploy step compared this digest on the hub and the box, and they agreed"
            if identity.get("agrees") else
            "the deploy step reported a MISMATCH - a run on that box is not a run on the hub's tree"
            if identity.get("agrees") is False else "the deploy step did not record a comparison")
    return (f'<code>{esc(identity["files"])} files · {esc(identity["digest"])}</code>'
            f' <span class=note>{esc(note)}</span>')


def _checklist_cell(record: Any) -> str:
    """The checklist revision a run was measured against."""
    if not isinstance(record, dict) or not record:
        return '<span class=note>not recorded: this run predates the hub naming a checklist</span>'
    suites = record.get("suites") or {}
    if not suites:
        return (f'<code>{esc(record.get("digest") or "no digest")}</code> '
                f'<span class=note>{esc(record.get("note") or "no suite listed")}</span>')
    parts = ", ".join(f'{name} {spec.get("items", "?")}' for name, spec in suites.items())
    return f'<code>{esc(record.get("digest") or "no digest")}</code> <span class=note>{esc(parts)}</span>'


def _metric(value: Any, label: str) -> str:
    return f'<div class=card><div class=metric>{esc(value)}<small>{esc(label)}</small></div></div>'


def _host_names(document: dict[str, Any]) -> list[str]:
    from hub import config as hubconfig
    return hubconfig.host_names(document)


def _box_label(row: dict[str, Any]) -> str:
    """A box named as a person names it: the model it reported, its address as the link.

    `store.boxes()` carries `model` only when the box has been asked, and it says which ask the answer came from.
    A box that has never answered keeps its address as the headline rather than a blank cell - the address is a
    real identifier, it is just a worse one than a model.
    """
    host = str(row["host"])
    link = f'<a href="/box/{esc(host)}"><code>{esc(host)}</code></a>'
    if not row.get("model"):
        return link + ('<br><span class=note>model not recorded - add this box with the form below, or ask it '
                       'directly with <code>python3 -m hub identify &lt;address&gt;</code> on the hub</span>')
    return (f'<b>{esc(row["model"])}</b> {link}'
            + (f'<br><span class=note>{esc(row["product"])} · asked {esc(_when(row.get("machine_collected")))}'
               '</span>' if row.get("product") else ''))


def _measured_build(meta: dict[str, Any]) -> tuple[str, str, str, str]:
    """`(package, version, commit, why-not)` for the build one run was measured on.

    Read from what the **box** answered: the build check's `found` block first, then the run's own version block.
    Never from what this hub *declared* the build should be - a declared version the box did not confirm is a plan,
    and labelling a row with a plan is how a run starts to read as a claim about a build it never touched.  An
    empty version comes back with the sentence the caller prints, because "the box said nothing about this package"
    and "this package is not installed" are different facts and neither is a guess at a version.
    """
    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    versions = meta.get("versions") if isinstance(meta.get("versions"), dict) else {}
    found = build.get("found") if isinstance(build.get("found"), dict) else {}
    subject = str(build.get("subject") or "")
    if not subject:
        # No build block, or one that never named a subject: the box's own version block may still name exactly
        # one package, and that is the box's word, not a guess.  Two packages and no subject is a record that
        # cannot say which one its verdicts describe, and saying so beats picking one.
        named = [name for name, state in versions.items()
                 if isinstance(state, dict) and str(state.get("installed") or "")]
        if len(named) != 1:
            return "", "", "", ("this run recorded no version block at all" if not named else
                                f"this run's version block names {len(named)} packages and does not say which one "
                                "its verdicts are a claim about")
        subject = named[0]
    entry: dict[str, Any] = {}
    for source in (found.get(subject), versions.get(subject)):
        if isinstance(source, dict) and str(source.get("installed") or ""):
            entry = source
            break
    version = str(entry.get("installed") or "")
    if not version:
        return subject, "", "", f"the box's version block reports no installed {subject}"
    commit = str(entry.get("commit") or "") or str(parse_version_commit(version) or "")
    return subject, version, commit, ""


def _build_label_cell(meta: dict[str, Any], host: str, run_id: str) -> str:
    """Which build a run is a claim about, as the box named it, and that is the row's link.

    Asked on 2026-12-30 about the front page's run list:

        the most important thing is the version including the commit hash, that should be first, and then summary
        bundle isn't necessary at all if the version is a hyperlink

    so the version carries the version string with its commit tail spelled out, and the link goes to the run page -
    which is where the summary, the bundle archive and the individual results already live.  The bundle id stays
    visible underneath: it is the citation a person quotes, and the fallback link when no version was recorded.
    """
    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    subject, version, commit, why = _measured_build(meta)
    link = f'<a href="/run/{esc(host)}/{esc(run_id)}">'
    if version:
        head = f'{esc(subject)} <code>{esc(version)}</code>'
        tail = (f'commit <code>{esc(commit)}</code>' if commit
                else "no commit tail in this version, so the commit was never checked")
    else:
        head, tail = f'<code>{esc(run_id)}</code>', esc(why)
    return (f'{link}{head}</a><br><span class=note>{tail} · record <code>{esc(run_id)}</code></span>'
            f'<br>{_build_chip(build)}')


def _machine_cell(meta: dict[str, Any], *, known: dict[str, Any] | None = None) -> str:
    """Which machine a run came off: the model the box itself reported, address underneath.

    Asked on 2026-12-30 to show the machine type - `bonw16`, `oryp14` - rather than the IP.  Measured then: both
    lab boxes answer `hostname` with the same word `pop-os`, so an address is the only label that has ever told
    them apart, and it labels a cable, not a machine.

    Three states, three sentences.  This run asked: show its own answer.  A later ask for the same address exists:
    show it and say it did not come from this run, because a machine fact from a different run is that run's fact.
    Neither: show the address and say the model was never recorded.  Inferring a model from an address is not
    offered at all.

    The model is not a link, and neither is the address in this cell: on `/history` the row is already about one
    box, and a cell with three links in it reads as three different places to go.
    """
    host = str(meta.get("host") or "unknown")
    facts = meta.get("machine") if isinstance(meta.get("machine"), dict) else {}
    source = "this run"
    if not facts.get("model"):
        record = (known or {}).get(host) or {}
        if record.get("model"):
            facts, source = record, f"asked {_when(record.get('collected'))}, not by this run"
    if not facts.get("model"):
        return f'<code>{esc(host)}</code><br><span class=note>model not recorded for this box</span>'
    detail = " · ".join(part for part in (esc(str(facts.get("product") or "")),
                                          f'<code>{esc(host)}</code>') if part)
    return f'<b>{esc(str(facts["model"]))}</b><br><span class=note>{detail}<br>{esc(source)}</span>'


def _counts_cell(meta: dict[str, Any]) -> str:
    """Both of a run's honest counts, in one cell, each still labelled with what did the counting.

    One bundle carries two counts of the same run and neither replaces the other: the checklist counting items that
    got a verdict, and the harness counting its own tests.  They were two columns until 2026-12-30, when the front
    page was read back as ten numbers in a row; one cell with both labels kept says the same thing in half the
    width.  A run with no bundle shows no counts and says why, because an absent bundle is not a run that recorded
    nothing.
    """
    if not meta.get("has_bundle"):
        return '<span class=note>no bundle collected, so no item was counted</span>'
    summary = meta.get("summary") or {}
    per_item = meta.get("item_statuses") or {}
    out: list[str] = []
    extra: list[str] = []
    if per_item:
        total = sum(int(count or 0) for count in per_item.values())
        items = " ".join(f'<span class=n>{esc(int(per_item.get(key) or 0))}</span> {word}'
                         for key, word in (("passed", "passed"), ("failed", "failed"), ("error", "errors"),
                                           ("skipped", "skipped"), ("unknown", "not recorded")))
        out.append(f'<b>{esc(total)}</b> checklist items recorded<br><span class=note>{items}</span>')
        unresolved = total - sum(int(per_item.get(key) or 0) for key in ("passed", "failed"))
        if unresolved:
            kinds = ", ".join(f'{int(per_item.get(key) or 0)} {word}'
                              for key, word in (("error", "an error"), ("skipped", "skipped"),
                                                ("unknown", "no verdict")) if per_item.get(key))
            extra.append(f'{total} checklist items in the manifest, {unresolved} without a pass or a fail'
                         + (f' ({kinds})' if kinds else ''))
    else:
        out.append('<span class=note>this bundle recorded no checklist items</span>')
    tests = " ".join(f'<span class=n>{esc(int(summary.get(key) or 0))}</span> {word}'
                     for key, word in (("passed", "passed"), ("failed", "failed"),
                                       ("error", "errors"), ("skipped", "skipped")))
    out.append(f'<span class=note>harness counts: {tests}</span>')
    if per_item and not extra:
        counted = sum(int(per_item.get(key) or 0) for key in ("passed", "failed"))
        if int(summary.get("passed") or 0) + int(summary.get("failed") or 0) != counted:
            # The two counters disagree, which is normal (one checklist item can be settled by several tests) and
            # worth one sentence, because a reader who adds them up expects them to match.
            extra.append("the two counts count different things: a checklist item can be settled by more than one "
                         "test")
    not_run = int(summary.get("not_run") or 0)
    if not_run:
        extra.append(f'{not_run} collected but not run')
    deselected = int(summary.get("deselected") or 0)
    if deselected:
        extra.append(f'{deselected} outside this selection')
    if meta.get("bundle_partial"):
        extra.append("<b>the hub did not finish pulling this bundle</b>: these counts are what arrived")
    if meta.get("note"):
        extra.append(esc(str(meta["note"])[:180]))
    if meta.get("error"):
        extra.append(f'the hub\'s own step failed: {esc(str(meta["error"])[:180])}')
    return "<br>".join(out) + (f'<br><span class=note>{" · ".join(extra)}</span>' if extra else "")


def _selection_cell(meta: dict[str, Any]) -> str:
    """What was asked for on the box: the selection expression, with the suite named under it.

    The suite alone is not the run: two runs of `cosmic-settings` that differ only in `-k` tested different things,
    and a dashboard that showed only the suite would make them look like repeats.
    """
    selection = str(meta.get("selection") or "").strip()
    suite = str(meta.get("suite") or "").strip()
    if not selection:
        return f'<code>{esc(suite) or "?"}</code><br><span class=note>no selection recorded</span>'
    return f'<code>{esc(selection)}</code>' + (f'<br><span class=note>{esc(suite)}</span>' if suite else "")


def _started_cell(meta: dict[str, Any]) -> str:
    """When it started, and how long the record says it ran."""
    started, finished = str(meta.get("started") or ""), str(meta.get("finished") or "")
    text = _when(started)
    from datetime import datetime

    try:
        elapsed = (datetime.strptime(finished, "%Y-%m-%dT%H:%M:%S%z")
                   - datetime.strptime(started, "%Y-%m-%dT%H:%M:%S%z"))
    except ValueError:
        return text + ('<br><span class=note>no end recorded</span>' if not finished else "")
    minutes = elapsed.total_seconds() / 60
    return text + f'<br><span class=note>{minutes:.0f} min</span>' if minutes >= 1 else \
        text + f'<br><span class=note>{elapsed.total_seconds():.0f} s</span>'


def _duration_cell(meta: dict[str, Any]) -> str:
    """How long the record says this job took - and which window that is.

    Measured against the deployed store on 2026-12-29: a run's `meta.json` carries `started` and `finished`, and
    those are the **hub's job window** - deploy to the box, arm it, wait for the session, run the selection, pull
    the bundle.  The bundle's own `manifest.json` carries only `created`: no start, no end, no duration field.  So
    the hub can state the job window truthfully and cannot state "the tests took N minutes" without inventing a
    number; the column is labelled for the window it measures, and a missing end stamp is written as missing
    rather than guessed from the bundle's write time.
    """
    started, finished = str(meta.get("started") or ""), str(meta.get("finished") or "")
    if not started:
        return '<span class=note>no start recorded</span>'
    from datetime import datetime

    try:
        elapsed = (datetime.strptime(finished, "%Y-%m-%dT%H:%M:%S%z")
                   - datetime.strptime(started, "%Y-%m-%dT%H:%M:%S%z"))
    except ValueError:
        return ('<span class=note>no end recorded, so no duration</span>' if not finished
                else f'<span class=note>unreadable end stamp: {esc(finished)}</span>')
    if elapsed.total_seconds() < 0:
        # Two boxes' clocks, or a box that was rebooted mid-job.  Stating a negative duration would be worse than
        # saying the record disagrees with itself.
        return '<span class=note>the record\'s end precedes its start</span>'
    minutes = elapsed.total_seconds() / 60
    length = f'{minutes:.0f} min' if minutes >= 1 else f'{elapsed.total_seconds():.0f} s'
    return f'{esc(length)}<br><span class=note>deploy → collect</span>'


def _dashboard_run_rows(runs: list[dict[str, Any]], *, known_machines: dict[str, Any] | None = None) -> str:
    """The dashboard's run table, in the order a release call is actually made.

    Asked on 2026-12-29 what this row is for: "start time, duration, and what the run counted".  Asked on
    2026-12-30 what order it should be in, and the answer was the release-call order:

        the most important thing is the version including the commit hash, that should be first, and then summary
        bundle isn't necessary at all if the version is a hyperlink, the timestamp is only necessary at all to
        distinguish runs on the same machine of the same exact version, so should be package version machine then
        timestamp

    so: the build the box reported (its own version string and commit tail, linking to the run page that holds the
    summary and the bundle), which machine, when, what it counted, and the run's verdict.  Deliberately narrower
    than `_run_rows` on `/history`, which keeps the selection expression and the hub's own link - facts a reviewer
    of one run needs and a reader scanning twelve runs does not.
    """
    rows = []
    for meta in runs:
        host, run_id = str(meta.get("host")), str(meta.get("run_id"))
        started = (f'<a href="/run/{esc(host)}/{esc(run_id)}">{_when(meta.get("started"))}</a><br>'
                   f'<span class=note>{esc(str(meta.get("suite") or "suite not recorded"))}</span> '
                   f'{_duration_cell(meta)}')
        rows.append([_build_label_cell(meta, host, run_id), _machine_cell(meta, known=known_machines),
                     started, _counts_cell(meta), badge(_verdict_of(meta))])
    return table(["build the box reported", "machine", "started (job window)", "what it counted", "run verdict"],
                 rows, empty="no runs collected yet", compact=True)


def _run_rows(runs: list[dict[str, Any]], *, known_machines: dict[str, Any] | None = None) -> str:
    """One row per run: which build it is a claim about, which box, what was asked, what it counted.

    This is the level the hub is read at, and it leads with the build for the same reason the dashboard does: the
    version and its commit tail are what a verdict describes.  The item-by-item view of the same store is `/items`
    and the run page; listing every test of every run here buries the question a runs page gets asked.
    """
    rows = []
    for meta in runs:
        host, run_id = str(meta.get("host")), str(meta.get("run_id"))
        rows.append([_build_label_cell(meta, host, run_id),
                     _machine_cell(meta, known=known_machines),
                     _started_cell(meta),
                     _selection_cell(meta),
                     _counts_cell(meta),
                     badge(_verdict_of(meta)),
                     _link_cell(meta.get("link"))])
    return table(["build the box reported", "machine", "started", "what was run", "verdicts counted by the harness",
                  "run verdict", "hub link used"], rows, empty="no runs collected yet")


def _items_needing_attention(store: Store) -> list[tuple[str, dict[str, Any], str]]:
    """Items whose newest recorded verdict is not a pass, by :data:`NOT_A_PASS`.

    Deliberately not "items that are broken": the list is generated from the newest verdict in the store and
    nothing else, and the wording on the page says the same.  An item with no verdict at all is not here, because
    "no verdict" is not a verdict of "bad".  A `skipped` one is, because a declined measurement is a fact about
    the run that a reader deciding what to look at needs.

    Not capped: the dashboard quotes `len()` of this list as a count, and a capped list would make that number a
    statement about a page length rather than about the store.  Callers that show rows slice what they show.
    """
    out: list[tuple[str, dict[str, Any], str]] = []
    for name, entries in store.item_index().items():
        if not entries:
            continue
        latest = entries[0]
        verdict = str(latest.get("verdict") or "unknown")
        if verdict in NOT_A_PASS:
            out.append((name, latest, verdict))
    out.sort(key=lambda item: str(item[1].get("started") or ""), reverse=True)
    return out


def _evidence_links(entry: dict[str, Any]) -> str:
    """Direct links to the files behind one verdict, when the store's index knows them.

    Falls back to the item's evidence folder inside the bundle, and then to the run page.  All three say what
    they are linking to, because "files" without a count is a claim a reader cannot check.
    """
    root = _bundle_root(str(entry.get("host")), str(entry.get("run_id")))
    paths = entry.get("paths") or []
    if paths:
        return '<span class=evid>' + "".join(
            f'<a href="{root}/{esc(str(path))}">{esc(str(path).rsplit("/", 1)[-1])}</a>' for path in paths[:6]) + \
            (f'<span class=note>+{len(paths) - 6} more</span>' if len(paths) > 6 else "") + '</span>'
    return f'<a href="{root}/{esc(entry.get("folder") or "")}/">evidence folder</a>'


def _link_cell(link: Any) -> str:
    """One cell: the address the hub used and the interface the kernel named for it.

    Both, because they are different facts.  A run collected in nine seconds and one collected in forty read
    differently once the reader knows the traffic went out the wireless radio while the copper address was bound.
    """
    if not isinstance(link, dict) or not link:
        return '<span class=note>not recorded</span>'
    used = str(link.get("used") or "not recorded")
    device = str(link.get("device") or "")
    wanted = str(link.get("wanted") or "")
    text = f"<code>{esc(used)}</code>" + (f' <code>{esc(device)}</code>' if device else "")
    if wanted and wanted != used:
        text += f' <span class=note>(asked for {esc(wanted)})</span>'
    return text


def _submit_form(store: Store, boxes: list[dict[str, Any]]) -> str:
    """Ask for a run.  A box the hub has never seen is still allowed, because a new box has no runs yet - the
    note says what the hub will do with an unknown address rather than hiding the option."""
    hosts = "".join(f'<option value="{esc(row["host"])}">{esc(row["host"])}</option>' for row in boxes)
    return f"""<form class=inline method=post action=/submit>
<div><label for=host>box</label><input list=known-hosts id=host name=host required
  placeholder="10.17.90.120"><datalist id=known-hosts>{hosts}</datalist></div>
<div><label for=suite>suite</label><select id=suite name=suite>
  <option value=cosmic-settings>cosmic-settings</option>
  <option value=system76-power>system76-power</option></select></div>
<div><label for=tests>selection, passed verbatim to <span class=mono>pytest.sh</span></label><input id=tests name=tests size=28
  placeholder='-k "audio or sound"'>
  <span class=note>a <span class=mono>-k</span> expression must carry its own <span class=mono>-k</span> - a
  bare phrase reaches pytest as a path and matches nothing; the driver then says so
  (<span class=mono>NO TESTS COLLECTED</span>) and the hub files the run as unknown rather than collecting
  a stale bundle</span></div>
<div><label for=build>build this run is a claim about</label><select id=build name=build>
  <option value=candidate>B · candidate (the build under test)</option>
  <option value=baseline>A · baseline (the comparison it is measured against)</option></select></div>
<div><label for=pair>sides to run</label><select id=pair name=pair>
  <option value=one>this side only</option>
  <option value=both>both sides - this one, then the other as a second job</option></select></div>
<div><label class=note><input type=checkbox name=switch_build value=1> let the hub install the other build on
  this box (apt install, then a reboot)</label></div>
<div><label for=password>sudo password for that box</label><input id=password name=password type=password
  size=12 autocomplete=off placeholder="only for an install or reboot"></div>
<input type=submit value="Start run"></form>
<p class=note>A regression result is a pair.  The hub asks the box its own <code>apt-cache policy</code> answer and
compares it with the build declared for that side on the Settings page; when they disagree it refuses before the
box is armed, and names both versions.  Declare both sides, run the suite once on each, and an item with a verdict
on one side only shows up as what it is: one observation, not a comparison.</p>
<details><summary>what the hub will do to this box - the rungs, the restarts, and the ground rules</summary>
<p class=note>Ticking the box-switch authorises one specific thing: the hub moves that box onto the build this hub
declared for the side, proves the move from the box&#39;s own answer, and records every step&#39;s exit code in the
job.  For a side declared by <b>version</b> that is one command,
<code>apt-get install --allow-downgrades &lt;package&gt;=&lt;declared version&gt;</code>, plus whatever restart the
package needs.  For a side declared by <b>branch</b> it is five rungs, in this order:
<code>apt-get update &amp;&amp; apt-get full-upgrade -y</code>, reboot and wait for the session,
<code>apt-manage add -y popdev:&lt;branch&gt;</code>, <code>apt-get update</code> - without which the branch has no
versions to show - then install the version this box&#39;s own <code>apt-cache policy</code> answer says that branch
offers.  The upgrade comes first because a branch archive is pinned <i>above</i> the release archive: upgrading
afterwards would take branch builds of everything on the machine rather than of the package under test.  If the
archive does not carry that version, or the branch is not published for this release, the job stops and says so - a
side that cannot be installed is a fact about the lab, not a result.  Nothing is installed, upgraded, or added to a
box&#39;s package sources without that tick.</p>
<p class=note><b>What has to restart.</b> Installing a package and measuring it are two events, and how far apart
they are depends on the package.  Measured on the lab boxes: <code>cosmic-settings</code> ships no systemd unit and
the harness opens its own window, so the next launch is the new binary and nothing has to restart;
<code>system76-power</code> ships <code>com.system76.PowerDaemon.service</code> and its own postinst restarts it, so
the unit must come back before the daemon&#39;s answer means anything; <code>cosmic-settings-daemon</code> ships no
unit and is started by the session, so only a session restart replaces it; a kernel or nvidia driver package is
loaded at boot and nothing short of a reboot reaches it.  The hub plans the least restart that class asks for, and
then asks the box to <b>prove</b> the new build is the running one - <code>systemctl show</code> for a unit,
<code>stat -c %Y /proc/&lt;pid&gt;</code> for a process, compared with the moment the install finished.  A file&#39;s
mtime is never the proof: measured on 26.04, <code>/usr/bin/cosmic-settings</code> carries a December 23 mtime for a
package built later, because dpkg keeps the tarball&#39;s timestamps.  A package this project has not measured is
treated as needing a <b>reboot</b>, and the job record says it was an assumption - guessing &quot;no restart
needed&quot; is the mistake that measures the old binary and files the verdicts under the new one.</p>
<p class=note>A box that runs the immutable overlay scheme can be freshened by the hub, <b>if it says so</b>: the
hub asks the box (its mount, its kernel command line, its own <code>immutable</code> CLI), and only when that
answer offers the action does the box page put a reprovision form there.  The plan is built from the verbs that
box reports - not from a man page, since the installed CLI and the documented one spell them differently - and a
plan the box refuses (freshening the overlay it is standing in, or an unnamed source, which this CLI takes from
the running overlay) stops the job before it touches anything.  The job then runs each verb, reboots, waits for
the session, and <b>asks the box again</b>: what the job reports is the overlay and root subvolume the box
answered afterwards, not an exit code.  A run is still submitted separately, after that job lands; the run record
names the overlay its bundle came from.</p>
<p class=note><b>Nothing here assumes a lab image.</b> Today only the boxes set up that way run the scheme; a plain
install answers `plain` and gets no overlay control at all, and a box the hub has never asked is offered nothing.
When another machine adopts the scheme, the next question the hub asks it returns an overlay root and its verbs, and
the control appears on that box's page by itself - no code change, and no second private lab.</p>
</details>"""


# ---------------------------------------------------------------------------------
# running now: the list of suites in flight, and what the watcher last said
# ---------------------------------------------------------------------------------

#: Job states that mean "a box is doing something right now, or the hub is trying to make one".
def _elapsed_cell(job: dict[str, Any], *, now: float | None = None) -> str:
    """How long this job has been going, measured from the stamp the store actually holds.

    The store writes `claimed` when a worker takes a job and never writes `started`, so measuring from `started`
    would silently mean "from when it was queued" for a job that waited behind another one.  A queued job is
    measured from `created` and labelled as queued, because "waiting 9 minutes" and "running 9 minutes" are
    different facts.
    """
    import time as _time

    stamp, from_word = job.get("claimed"), "since a worker took it"
    if not stamp:
        stamp, from_word = job.get("created"), "since it was queued"
    text = str(stamp or "")
    if not text:
        return '<span class=note>no timestamp, so no elapsed time</span>'
    try:
        from datetime import datetime

        began = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S%z").timestamp()
    except ValueError:
        return f'<span class=note>unreadable stamp: {esc(text)}</span>'
    seconds = (_time.time() if now is None else now) - began
    if seconds < 0:
        return '<span class=note>the record\'s timestamp is in the future</span>'
    minutes = seconds / 60
    length = f'{minutes:.0f} min' if minutes >= 1 else f'{seconds:.0f} s'
    return f'{esc(length)}<br><span class=note>{esc(from_word)}</span>'


def _watcher_block(store: Store, jobs: list[dict[str, Any]]) -> str:
    """What the watcher has said about each in-flight job, copied and never interpreted.

    Live state lives on the campaign page and the box page, where the job belongs to the thing being read; there is
    no separate "running now" page.  The wording is unchanged from where it moved from, especially the part that
    says an empty output is legitimate early in a job: the watcher starts when the suite is launched, and a page
    that let "no lines yet" read as "the run died" would manufacture a fault about the software out of a fact
    about this hub's polling.
    """
    parts = []
    for job in jobs:
        if str(job.get("state") or "") not in LIVE_JOB_STATES:
            continue
        job_id = str(job.get("id") or "")
        live = store.read_live(job_id)
        block = [f'<details id="watcher-{esc(job_id)}" open><summary>watcher output · '
                 f'{esc(job.get("host") or "?")} · {esc(job.get("suite") or "?")} · {live["count"]} line(s)'
                 f'</summary>']
        if live["note"]:
            block.append(f'<p class=note>{esc(live["note"])} The hub had already deployed to this box and was '
                         'pushing its settings when this page was built; the watcher starts when the suite is '
                         'launched, so a job early in its life legitimately has no lines yet.</p>')
        else:
            block.append(f'<p class=note>Latest line read from the box at <b>{esc(live["updated"])}</b>. These '
                         'are <code>watch_run.sh</code>&#39;s own words, copied: the hub adds no interpretation '
                         'to them and never turns one into a verdict. A gap in this output means the watcher was '
                         'between polls or lost the box, which is not a result about the software under test.</p>')
        block.append(f'<pre>{esc(chr(10).join(live["lines"]))}</pre></details>')
        parts.append("".join(block))
    return "".join(parts)


def running(store: Store) -> str:
    """The suites running on machines right now, with the watcher's own lines beside each.

    Asked on 2026-12-29 what a QA engineer actually wants: *"setting up a specific test on a specific machine and
    easily being able to pick out the test they want from the list of running tests to monitor"*.  This is that
    list.  The unit is a **suite on a machine** - not a verdict, not a checklist line - and the row answers the
    two questions that matter while a run is going: is it still alive, and what is it doing.

    What the page can honestly say comes from `scripts/watch_run.sh`, which polls the box about every 30 seconds
    (a pytest process count, the resume unit's state, whether the run's pointer has moved, whether the report
    exists).  Those lines are copied, not interpreted: a suite whose last line is old is a suite whose watcher has
    not spoken recently, **not** a suite that failed, and the row says which of those it is.

    The page refreshes itself only while something is in flight, and the note says so - a self-refreshing page
    can otherwise make a stale snapshot look like a live feed, which is the one thing a page about liveness must
    not do.
    """
    jobs = [job for job in store.jobs() if str(job.get("state") or "") in LIVE_JOB_STATES]
    busy = sorted({str(job.get("host") or "") for job in jobs if job.get("host")})
    body: list[str] = [strip({}, extra={
        "in flight": len(jobs),
        "boxes busy": len(busy),
        "suites finished in this store": len(store.runs()),
    })]
    if not jobs:
        body.append(banner("Nothing is in flight",
                           "No job here is queued, deploying, running or recovering. That is a fact about this "
                           "hub's queue, not about the boxes: a suite someone started by hand on a box is "
                           "invisible here until the hub is asked to watch it "
                           "(<code>bash scripts/lab-run.sh &lt;box&gt; &lt;log-name&gt;</code> joins a run "
                           "already running). Everything the hub has finished is on "
                           "<a href=/history>Runs</a>, and what it was asked to do is on <a href=/jobs>Jobs</a>.",
                           info=True))
        return page("Running now", "\n".join(body), current="/running",
                    crumbs=_crumbs(("/", "Dashboard"), (None, "Running now")),
                    subtitle="Suites the hub has in flight on a box, and what its watcher last saw.")

    rows = []
    for job in jobs:
        live = store.read_live(str(job.get("id") or ""), tail=1)
        last = (live["lines"] or [""])[0]
        rows.append([badge(job.get("state")),
                     f'<code>{esc(job.get("host"))}</code>',
                     f'<b>{esc(job.get("suite"))}</b><br><span class=note>selection '
                     f'<code>{esc(job.get("tests") or "(whole suite)")}</code></span>',
                     _job_build_cell(job),
                     _when(job.get("claimed") or job.get("created")),
                     _elapsed_cell(job),
                     (f'<span class=note>last watcher line {esc(live["updated"])}</span>'
                      if live["updated"] else f'<span class=note>{esc(live["note"])}</span>'),
                     f'<span class=note>{esc(last[:160]) or "no watcher line yet"}</span>',
                     f'<a href="#{esc(str(job.get("id")))}">watcher output</a>'])
    body.append("<h2>In flight</h2>")
    body.append(table(["state", "box", "suite and what it was asked to run", "which build", "claimed",
                       "in flight for", "watcher last spoke", "its last line", ""], rows, compact=True))

    for job in jobs:
        job_id = str(job.get("id") or "")
        live = store.read_live(job_id)
        parts = [f'<details id="{esc(job_id)}" open><summary>watcher output · {esc(job.get("host") or "?")} · '
                 f'{esc(job.get("suite") or "?")} · {live["count"]} line(s)</summary>']
        if live["note"]:
            parts.append(f'<p class=note>{esc(live["note"])} The hub had already deployed to this box and was '
                         'pushing its settings when this page was built; the watcher starts when the suite is '
                         'launched, so a job early in its life legitimately has no lines yet.</p>')
        else:
            parts.append(f'<p class=note>Latest line read from the box at <b>{esc(live["updated"])}</b>. These '
                         'are <code>watch_run.sh</code>&#39;s own words, copied: the hub adds no interpretation '
                         'to them and never turns one into a verdict. A gap in this output means the watcher was '
                         'between polls or lost the box, which is not a result about the software under test.</p>')
        parts.append(f'<pre>{esc(chr(10).join(live["lines"]))}</pre></details>')
        body.append("".join(parts))

    body.append('<p class=note>This page refreshes every 30 seconds while something is in flight, because that is '
                'what a reader is here for. It is still a snapshot: the newest line was read from the box at the '
                'time stated above, not at the moment you read this. Nothing on this page talks to a box - the '
                'hub&#39;s worker does, and this page only reads what it wrote.</p>')
    return page("Running now", "\n".join(body), current="/running", refresh=30,
                crumbs=_crumbs(("/", "Dashboard"), (None, "Running now")),
                subtitle="Suites the hub has in flight on a box, and what its watcher last saw.")


# ---------------------------------------------------------------------------------
# history: every run, filterable
# ---------------------------------------------------------------------------------

def history(store: Store, *, query: str = "", host: str = "", verdict: str = "", campaign: str = "") -> str:
    """The runs, one row each, with the filters kept in the URL.

    Asked on 2026-12-29 to make this page mean its name: it used to carry the run table **and** an items block
    **and** the whole jobs table, which is three kinds of row on a page whose one job is "what ran".  Items have
    `/items`, jobs have `/jobs`; here there is one table and a link to each of those.

    Filtering is both a form and a URL, because a data store's history has to be shareable: the host and status
    links are real addresses a person can paste into a bug report.  Pagination is deliberately absent: the store
    is runs on disk, and a page that hides the older half of a lab's results is worse than a long table.
    """
    runs = store.runs()
    needle = (query or "").strip().lower()
    every = runs
    if host:
        runs = [meta for meta in runs if str(meta.get("host")) == host]
    if verdict:
        runs = [meta for meta in runs if _verdict_of(meta) == verdict]
    # A run belongs to a campaign when the campaign asked for it, which is recorded on the run at collection time.
    # Runs collected before campaigns existed, or started from a box page, carry nothing - and this filter says that
    # out loud rather than showing an empty table that reads as "this campaign did nothing".
    if campaign:
        runs = [meta for meta in runs if str(meta.get("campaign") or "") == campaign]
    shown = [meta for meta in runs
             if not needle or needle in " ".join(str(meta.get(key) or "") for key in
                                                 ("host", "run_id", "suite", "selection", "run_status")).lower()]

    # Counted over the whole store, before any filter: a strip that changed with the filter would make "3 runs
    # ended failed" mean "3 of the runs on this page", which is a different claim.
    counts = {key: sum(1 for meta in every if _verdict_of(meta) == key)
              for key in ("passed", "failed", "unknown")}
    body: list[str] = [strip({}, extra={
        "runs ended passed": counts["passed"],
        "runs ended failed": counts["failed"],
        "runs never finalised": counts["unknown"],
        "runs in the store": len(every),
    })]
    body.append(f"""<form class=inline method=get action=/history>
<div><label for=q>search</label><input id=q type=search name=query value="{esc(query)}"
  placeholder="host, bundle id, suite or selection"></div>
<div><label for=host>box</label><input id=host name=host value="{esc(host)}" size=14></div>
<div><label for=verdict>run status</label><select id=verdict name=verdict>
{''.join(f'<option value="{esc(value)}"{" selected" if verdict == value else ""}>{esc(value)}</option>'
         for value in ("", "passed", "failed", "unknown"))}</select></div>
<div><label for=campaign>campaign</label><input id=campaign name=campaign value="{esc(campaign)}"
  size=24 placeholder="campaign id, as the campaign page shows it"></div>
<input type=submit value=Filter><a class=quiet href=/history>clear</a></form>""")
    if campaign:
        body.append(banner(f"Filtered to one campaign: {esc(campaign)}",
                           f"{len(shown)} of {len(every)} runs in this store were asked for by that campaign.  "
                           "A run collected before campaigns existed, or started from a box page, carries no "
                           "campaign and never appears here - which is why the unfiltered count stays on the page."
                           f'  <a href="/campaigns/{esc(campaign)}">Back to the campaign</a>'))

    body.append('<p class=action><a class=button href="/compare">Compare two runs checkbox by checkbox</a> '
                '<span class=note>the same table a campaign page shows, for any two runs of one checklist this hub '
                'holds</span></p>')

    body.append("<h2>Runs</h2>")
    body.append(search_box(placeholder="narrow these rows as you type"))
    body.append(_run_rows(shown, known_machines=store.all_machines()))
    body.append(f'<p class=note>{len(shown)} of {len(every)} runs shown.  Every row starts with the build the box '
                'reported - the package, its version and the commit tail inside it - because that is what the '
                'row\'s verdicts describe.  "verdicts counted by the harness" '
                'is that run\'s own manifest summary: items it passed and failed, and separately what its selection '
                'left out of the run.  It sits beside the checklist\'s own count of the same run in one cell, and '
                'the two are never added or exchanged: an item can be settled by several tests.  A run with no '
                'bundle shows no counts because the hub has no manifest to '
                'read, and that is written on the row rather than left blank.  A row is a run: click it for the '
                'checkboxes it settled, and click again for the individual test results.</p>')
    hand_entries = store.manuals()
    body.append("<h2>Manual entries recorded outside a campaign</h2>")
    if hand_entries:
        body.append(table(["entry", "box", "operator", "started", "verdicts recorded", "state",
                           "what it can be evidence for"],
                          [[f'<a href="/history/manual/{esc(str(e.get("id")))}"><code>{esc(str(e.get("id")))}</code></a>',
                            esc(str(e.get("box") or "")), esc(str(e.get("operator") or "")),
                            _when(e.get("started")),
                            f'{sum(1 for item in entry_items(e) if item.get("verdict"))} of '
                            f'{len(entry_items(e))}',
                            badge(str(e.get("state") or "")),
                            ('the observation, and the versions its registration read off the box - but not any '
                             'particular build, so never proven on a comparison'
                             if e.get("versions") else
                             'the observation only: it records no versions at all')]
                           for e in hand_entries], compact=True))
        body.append('<p class=note>These entries predate manual sessions.  They stay readable here because the '
                    'observation is data, not a page: but a comparison never counts them toward proven, because '
                    'no run, package version or checklist revision is attached to them.  A manual session inside '
                    'a campaign inherits all three from the side it belongs to.</p>')
    else:
        body.append('<p class=note>No manual entry was ever recorded outside a campaign.</p>')
    body.append('<p class=note>Other questions have their own page, rather than more tables here: '
                '<a href=/items>items the store holds verdicts for</a> · '
                f'<a href=/jobs>the {len(store.jobs())} jobs the hub was asked to run</a> · '
                '<a href=/boxes>boxes</a>.</p>')
    return page("Runs", "\n".join(body), current="/history",
                crumbs=_crumbs(("/", "Dashboard"), ("/history", "Runs")),
                subtitle="One row per collected run. Filters are in the URL, so a filtered view is shareable.")


# ---------------------------------------------------------------------------------
# items: the store's other axis - a verdict per item per run
# ---------------------------------------------------------------------------------

def items(store: Store, *, query: str = "", host: str = "", verdict: str = "") -> str:
    """Every item the store has a verdict for, newest verdict first.

    This is the page that makes the store answer "has this ever failed", and it is where the item-level view of
    the store lives: the dashboard shows runs, and this page shows what each item's newest verdict was.  It reads
    the item index rather than the bundles, so it stays usable as the store grows; the index is rebuilt whenever a
    bundle on disk post-dates it, so a run that exists is never missing from this list.

    `verdict` filters on the item's <b>newest</b> verdict, and `not-passed` is a real option because that is the
    question the dashboard's count asks - an item that passed once and failed last is on that list.
    """
    index = store.item_index()
    needle = (query or "").strip().lower()
    rows = []
    for name in sorted(index):
        if needle and needle not in name.lower():
            continue
        entries = store.item_history(name, host=host or None)
        if host and not entries:
            continue
        latest = entries[0] if entries else {}
        latest_verdict = str(latest.get("verdict") or "unknown")
        if verdict == "not-passed" and latest_verdict not in NOT_A_PASS:
            continue
        if verdict and verdict != "not-passed" and latest_verdict != verdict:
            continue
        failures = sum(1 for entry in entries if str(entry.get("verdict")) == "failed")
        rows.append([dot(latest.get("verdict")),
                     f'<a href="/item?name={esc(name)}"><code>{esc(name)}</code></a>',
                     f'<span class=n>{esc(len(entries))} verdicts</span>',
                     badge(latest.get("verdict")),
                     f'<code>{esc(latest.get("host"))}</code>',
                     _when(latest.get("started")),
                     _build_claim(latest),
                     f'<span class=n>{esc(failures)} failed</span>',
                     _evidence_links(latest) if latest.get("has_evidence") or latest.get("paths")
                     else '<span class=note>no evidence files recorded</span>'])
    options = ("", "passed", "failed", "unknown", "not-passed")
    body: list[str] = [
        strip({}, extra={
            "items with a verdict": store.item_totals()["items"],
            "verdicts recorded": store.item_totals()["verdicts"],
            "item names shown": len(rows),
        }),
        f"""<form class=inline method=get action=/items>
<div><label for=q>item contains</label><input id=q name=q value="{esc(query)}" size=34></div>
<div><label for=host>box</label><input id=host name=host value="{esc(host)}" size=14></div>
<div><label for=verdict>latest verdict</label><select id=verdict name=verdict>
{''.join(f'<option value="{esc(value)}"{" selected" if verdict == value else ""}>'
         f'{esc(value or "any")}</option>' for value in options)}</select></div>
<input type=submit value=Filter><a class=quiet href=/items>clear</a></form>""",
        search_box(placeholder="narrow these rows as you type"),
        table(["", "item", "#verdicts", "latest verdict", "latest box", "latest run", "which build",
               "#failed", "evidence files"], rows, empty="no item name matches", compact=True),
        f'<p class=note>{len(rows)} of {len(index)} item names shown. A verdict count is the number of '
        'collected runs that recorded this item; a run that was never collected contributes nothing, and that is '
        'the run\'s record, not the item\'s.  Every evidence link here is a file inside the bundle that recorded '
        'the <b>latest</b> verdict, not the older ones.</p>']
    return page("Items", "\n".join(body), current="/items",
                subtitle="One row per item the harness has ever recorded a verdict for.")


def _claims_of_item(store: Store, name: str, checklists: Path | None = None) -> str:
    """Which checklist lines this item's verdicts are evidence for, in this hub's tree *as it is now*.

    Brought in by the touchpad decision of 2026-12-30.  Removing a test does not remove the verdicts it recorded:
    `/item?name=touchpad.settings_tap_to_click` still shows green rows from runs against an older tree, and a green
    row for an id no checkbox claims any more reads exactly like a live claim.  So the item page says what claims
    it - or says nothing does - and where the answer came from.

    The answer is read from the generated manifests, which are built from what the test tree declares today; the
    verdicts below stay what they were, collected against a tree that has since changed, and the page keeps both
    statements rather than merging them.
    """
    from hub import checklist

    directory = checklist_dir(store, checklists)
    suites = checklist_suites(directory)
    if not suites:
        return ('<p class=note>No checklist manifests in this hub&#39;s tree, so nothing here can be called '
                'evidence for a checkbox line. That is a fact about the hub&#39;s files, not about the verdicts '
                'below.</p>')
    rows: list[list[str]] = []
    for suite in suites:
        manifest = checklist.load_manifest(directory, suite)
        for entry in manifest.get("items") or []:
            number = entry.get("n")
            text = str(entry.get("checkbox") or "")
            link = f'<a href="/checklist/{esc(suite)}/{esc(number)}">{esc(text)}</a>'
            if name in [str(value) for value in entry.get("items") or []]:
                how = (f'automated: <code>{esc(entry.get("test") or "test not recorded")}</code>'
                       if entry.get("test") else "automated, test file not recorded")
                rows.append([link, how, badge(entry.get("mode"))])
            elif name in [str(value) for value in entry.get("manual_ids") or []]:
                rows.append([link, f'a check a person makes by hand; the join key is <code>{esc(name)}</code>, '
                                   'what the manual form is filled in with', badge(entry.get("mode"))])
    if not rows:
        return (f'<p class=note><b>No checklist line claims this id</b> in this hub&#39;s tree '
                f'({len(suites)} suite(s) read).  The verdicts below are what runs recorded, and they settle no '
                'checkbox: an id whose join has been removed stays in the store as history, not as coverage.</p>')
    return table(["this id is evidence for", "how that line is checked", "mode"], rows, compact=True)


def item(store: Store, name: str, *, host: str = "", checklists: Path | None = None) -> str:
    """One item, every verdict it has, each linked to the files that were its proof.

    The point of the hub is here: an item's history is the sequence of states a machine was in, and each entry
    links to the frames and witness text from that state.  Where a run recorded no evidence files for an item,
    that is written rather than left blank, because "no evidence recorded" and "no such file" are different
    statements and neither is a verdict.

    The page opens with what the id is evidence *for* - the checklist lines that claim it in this tree - because
    verdicts outlive the joins made for them, and a green row for an id nobody claims is read as coverage unless
    the page says otherwise.
    """
    entries = store.item_history(name, host=host or None)
    body: list[str] = []
    if not entries:
        anywhere = store.item_history(name)
        if anywhere:
            body.append(banner("Nothing recorded for this item on that box",
                               f"The store holds {len(anywhere)} verdict(s) for it from other boxes, and none "
                               f"from {host or '(no box selected)'}. That is a fact about which runs were "
                               "collected here, not about the item."))
        else:
            body.append(banner("No verdict recorded for this item",
                               "No collected bundle in this store has recorded this item id. That is not the "
                               "same as the item not existing, or not passing: the runs that ran it may never "
                               "have been collected, or the id may be spelled differently here."))
        body.append(f'<p class=note><a href=/items>every item</a> · <a href=/history>every run</a></p>')
        body.append("<h2>What this id is evidence for</h2>")
        body.append(_claims_of_item(store, name, checklists))
        return page(name, "\n".join(body), current="/items")

    body.append(strip({}, extra={
        "verdicts for this item": len(entries),
        "of them passed": sum(1 for e in entries if str(e.get("verdict")) == "passed"),
        "of them failed": sum(1 for e in entries if str(e.get("verdict")) == "failed"),
        "boxes reported it": len({e.get("host") for e in entries}),
    }))
    body.append("<h2>What this id is evidence for</h2>")
    body.append(_claims_of_item(store, name, checklists))
    if host:
        body.append(f'<p class=note>Filtered to <code>{esc(host)}</code>. '
                    f'<a href="/item?name={esc(name)}">all boxes</a></p>')

    body.append("<h2>Verdicts, newest first</h2>")
    rows = []
    for entry in entries:
        host_name, run_id = str(entry.get("host")), str(entry.get("run_id"))
        root = _bundle_root(host_name, run_id)
        # The index files an entry's files under "paths" - the manifest's `evidence` dicts are flattened when the
        # index is built.  Reading a key that does not exist here produced "no evidence files in this bundle" on
        # every item page, which is a claim about our index rather than about the run.
        evidence = entry.get("paths") or [str(item.get("path")) for item in (entry.get("evidence") or [])
                                          if isinstance(item, dict) and item.get("path")]
        rows.append([dot(entry.get("verdict")),
                     f'<a href="/run/{esc(host_name)}/{esc(run_id)}">{esc(run_id)}</a>',
                     f'<code>{esc(host_name)}</code>',
                     _when(entry.get("started")),
                     _build_claim(entry),
                     f'<span class=evid>' + ("".join(
                         f'<a href="{root}/{esc(str(path))}">{esc(str(path).rsplit("/", 1)[-1])}</a>'
                         for path in evidence[:8]) if evidence else
                         '<span class=note>no evidence files in this bundle</span>') + '</span>'])
    body.append(table(["", "run", "box", "started", "which build", "evidence recorded"], rows, compact=True))

    body.append("<h2>Same item, other boxes</h2>")
    per_host: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        per_host.setdefault(str(entry.get("host")), []).append(entry)
    rows = [[f'<code>{esc(host_name)}</code>', f'<span class=n>{esc(len(the))}</span>',
             badge(the[0].get("verdict")), _when(the[0].get("started")),
             f'<a href="/item?name={esc(name)}&amp;host={esc(host_name)}">this box only</a>']
            for host_name, the in sorted(per_host.items())]
    body.append(table(["box", "#verdicts", "latest", "latest run", "filter"], rows, compact=True))
    body.append('<p class=note>Two boxes disagreeing about the same item is the most useful thing in this store: '
                'it usually means the boxes are not in the same state, and the evidence links above are how that '
                'gets checked.</p>')
    return page(name, "\n".join(body), current="/items",
                subtitle="Every verdict this store holds for one item.")


# ---------------------------------------------------------------------------------
# one run: the record, and the files behind every verdict in it
# ---------------------------------------------------------------------------------

def run(store: Store, host: str, run_id: str) -> str:
    """One collected run.

    Ordered the way a reviewer reads it: the verdict and its counts, then what the run was asked to do and under
    what settings and over which wire, then the items with their evidence, then the hub's own steps.  The last
    block is deliberately the hub's and labelled as such - a failed deploy step or an undelivered settings push
    is a hub fault and must never look like a result about a product.
    """
    try:
        meta = store.read_meta(host, run_id)
    except Exception as error:  # a run directory that cannot be read is reported, not rendered as absent
        return page("run not readable", banner("This run's record could not be read",
                                               f"{type(error).__name__}: {error}") +
                    f'<p class=note><a href="/history">every run</a></p>', current="/history")
    manifest = store.read_manifest(host, run_id)
    report = store.read_report(host, run_id)
    root = _bundle_root(host, run_id)
    status = (manifest or {}).get("status") or meta.get("run_status") or "unknown"
    summary = (manifest or {}).get("summary") or meta.get("summary") or {}
    tests = (manifest or {}).get("tests") or []

    body: list[str] = []
    body.append(strip(summary, extra={"items in this bundle's manifest": len(tests), "run status": status}))
    if not manifest:
        body.append(banner("No manifest in this bundle",
                           "The hub has the run's own record, but the bundle has no manifest, so per-item "
                           "verdicts and evidence cannot be shown. This is a collection or bundle problem, not a "
                           "result about the software under test."))
    elif not tests:
        body.append('<p class=note>The manifest recorded no items: the selection matched nothing, or the run '
                    'stopped before recording. Neither is a pass.</p>')

    # ---- a bundle that did not arrive whole, said at the top where the artifact names are about to be read
    failed_pulls = [step for step in (meta.get("steps") or [])
                    if str(step.get("step", "")).startswith(("collect", "log")) and step.get("rc") != 0]
    if meta.get("bundle_partial") or failed_pulls:
        job = meta.get("submitted_by_job") or ""
        parts = ["the pull from the box did not finish",
                 f"{len(failed_pulls)} collect/log step(s) exited non-zero"
                 + (": " + ", ".join(f"{step.get('step')}=rc{step.get('rc')}" for step in failed_pulls)
                    if failed_pulls else "") +
                 ". The file names quoted from the box's own report may therefore have no bytes here, and a "
                 "claim about this run should be checked against the folder listing below, not against that "
                 "list. A cut collect is the hub losing evidence, never a result about the software under "
                 "test."]
        if job:
            parts.append(f'To try the pull again while the box still has the bundle, use the hub\'s recover '
                         f'action on <a href="/jobs/{esc(job)}"><code>{esc(job)}</code></a>.')
        body.append(banner("This bundle is incomplete in this store", " ".join(parts)))

    # ---- what was asked, and under what conditions
    link = meta.get("link") if isinstance(meta.get("link"), dict) else {}
    dut = meta.get("dut_config") if isinstance(meta.get("dut_config"), dict) else {}
    versions = meta.get("versions") if isinstance(meta.get("versions"), dict) else {}  # packages under test,
    # shown in the build cell below; the harness code identity comes from the deploy step, not from here
    profile = meta.get("profile") if isinstance(meta.get("profile"), dict) else {}
    body.append("<h2>How it was asked</h2>")
    body.append(facts([
        ("box", f'<code>{esc(host)}</code>'),
        ("suite", esc(meta.get("suite"))),
        ("selection", f'<code>{esc(meta.get("selection") or "(none - whole suite)")}</code>'),
        ("started / finished", f'{_when(meta.get("started"))} → {_when(meta.get("finished"))}'),
        ("run status", badge(status)),
        ("hub's link to this box", f'<code>{esc(link.get("used") or "not recorded")}</code>'
                                   + (f' via <code>{esc(link.get("device"))}</code>' if link.get("device") else "")
                                   + (f' <span class=note>(asked for <code>{esc(link.get("wanted"))}</code>)</span>'
                                      if link.get("wanted") and link.get("wanted") != link.get("used") else "")),
        ("code on the box", _code_cell(meta)),
        ("machine it ran on", _provisioning_cell(meta)),
        ("settings", f'<code>{esc(dut.get("sha256") or "not recorded")}</code>'
                     + (f' <span class=note>from host profile <code>{esc(profile.get("profile"))}</code></span>'
                        if profile.get("profile") else "")),
        ("vision model", esc(f'{dut.get("provider")} · {dut.get("address")}:{dut.get("port")} · '
                             f'{dut.get("model")}' if dut.get("provider") else "not recorded")),
        ("measured against", _checklist_cell(meta.get("checklist"))),
        ("this run's own QA export",
         f'<a href="/run/{esc(host)}/{esc(run_id)}/checklist.md">the checklist, marked from this bundle alone</a>'
         ' <span class=note>a checked box there means <b>this run</b> recorded a pass for that line; a release '
         'claim is the same checklist marked against both sides of a pair, which is the export on the campaign '
         'this run belongs to</span>'),
        ("build this run is a claim about", _build_cell(meta.get("build"))),
        ("sections the hub does not model",
         ", ".join(f'<code>{esc(section)}</code>' for section in (dut.get("box_sections_kept") or []))
         or '<span class=note>none recorded</span>'),
    ]))
    if link.get("note"):
        body.append(f'<p class=note>{esc(link["note"])}</p>')
    body.append(_build_block(store, meta.get("build") if isinstance(meta.get("build"), dict) else {}, meta))
    body.append(_machine_note(store, meta))
    if dut:
        if dut.get("pushed"):
            body.append(banner("Settings as delivered to the box by this hub", str(dut.get("note") or "pushed")))
        else:
            body.append(banner("The settings this box ran under are not the hub's",
                               str(dut.get("note") or "the hub has no delivery record for this run")))
            body.append('<p class=note>These settings are not the hub\'s: whatever vision endpoint that box used, '
                        'it is not what this hub\'s Settings page holds. Read this run\'s verdicts against the '
                        'box\'s own <code>config.json</code>, not against this page.</p>')
    if profile.get("host_overrides"):
        body.append(f'<p class=note>This box ran with settings of its own: '
                    + ", ".join(f'<code>{esc(path)}</code>' for path in profile["host_overrides"])
                    + '. Everything else came from the universal defaults.</p>')

    # ---- the package the verdicts describe, read out of the box's own version answer.  Asked on 2026-12-30 about
    # the raw `apt-cache policy` dump at the bottom of this page: "this really needs to show data for the package
    # actually being tested".  The dump stays verbatim - it is the evidence - and what the page now shows here is
    # the reading of it, with the subject first and the absences spelled out.
    body.append("<h2>The package these verdicts describe, on that box</h2>")
    body.append(_package_state(store, host, meta))

    # ---- items, each with its evidence one click away
    body.append("<h2>Items in this run</h2>")
    if tests:
        body.append(search_box(placeholder="filter by item name"))
        rows = []
        for test in tests:
            name = str(test.get("id") or "?")
            evidence = test.get("evidence") or []
            cells = "".join(
                f'<a href="{root}/{esc(str(item.get("path")))}" title="{esc(str(item.get("phase")))} '
                f'{esc(str(item.get("step") or ""))}">{esc(str(item.get("kind") or "file"))}: '
                f'{esc(str(item.get("path")).rsplit("/", 1)[-1])}</a>'
                for item in evidence[:8])
            cell_text = cells or '<span class=note>no files recorded</span>'
            status = str(test.get("status") or "")
            why = ""
            if status in ("failed", "error"):
                # The manifest records that this item failed and never why, so a harness crash and a control
                # that did not work look identical here.  The reason is taken from the collected log, in
                # pytest's own words, through the item -> test-function mapping the report itself prints.
                nodeids = (report.get("items") or {}).get(name) or []
                texts = [str((report.get("reasons") or {}).get(node) or "") for node in nodeids]
                why = "; ".join(text for text in texts if text)
            rows.append([dot(test.get("status")),
                         f'<code>{esc(name)}</code>',
                         badge(test.get("status")),
                         esc((test.get("summary") or "")[:180]),
                         esc(why[:300]) if why else '<span class=note>nothing in the log names this item</span>',
                         f'<span class=evid>{cell_text}</span>',
                         f'<a href="{root}/items/{esc(name)}/">item folder</a>'])
        body.append(table(["", "item", "verdict", "what the record says", "why pytest said", "evidence", ""],
                          rows, compact=True))
        body.append(f'<p class=note>{len(tests)} item(s) in this bundle. The evidence column lists the files the '
                    'harness recorded for that item, in the order it recorded them; "no files recorded" is what '
                    'the bundle says about that item, not that no file exists elsewhere in it. The "why" column '
                    'is copied out of the collected <code>run.log</code>, not written by this hub: a line like '
                    '<code>TypeError: int() argument … not &#39;dict&#39;</code> is a fault of the harness and '
                    'says nothing about the control being tested, and the page deliberately does not decide '
                    'that for you.</p>')

    # ---- evidence by kind: the same files, grouped, for when you want "show me every frame"
    files = _bundle_files(store, host, run_id)
    if files:
        body.append("<h2>Evidence in this bundle</h2>")
        by_kind: dict[str, list[str]] = {}
        for path in files:
            kind = path.split("/")[-2] if "/" in path else "bundle root"
            by_kind.setdefault(kind, []).append(path)
        rows = [[f'<code>{esc(kind)}</code>', f'<span class=n>{esc(len(paths))}</span>',
                 '<span class=evid>' + "".join(
                     f'<a href="{root}/{esc(path)}">{esc(path.rsplit("/", 1)[-1])}</a>' for path in paths[:12])
                 + (f'<span class=note>+{len(paths) - 12} more in this folder</span>'
                    if len(paths) > 12 else "") + "</span>"]
                for kind, paths in sorted(by_kind.items())]
        body.append(table(["folder", "#files", "files"], rows, compact=True))
        body.append(f'<p class=note>{len(files)} file(s) in the bundle, counted from the collected copy on the '
                    'hub. The bundle itself is the record: this hub serves it, and it is what a claim should be '
                    'checked against.</p>')

    # ---- the hub's own steps, kept separate and labelled as the hub's
    body.append("<h2>The hub's own steps</h2>")
    steps = meta.get("steps") or []
    rows = [[esc(step.get("step")), badge("done" if step.get("rc") == 0 else "failed"),
             esc(step.get("rc")), f'<span class=note>{esc(str(step.get("tail") or "")[-300:])}</span>']
            for step in steps]
    body.append(table(["step", "hub", "rc", "output tail"], rows, compact=True,
                      empty="this run's record has no steps: it was collected by hand, not driven by a hub job"))
    body.append('<p class=note>These are the hub\'s actions - deploy, launch, wait, collect. A failure here is a '
                'problem with the harness or the hub and is never a statement about the software under test.</p>')

    # ---- raw records, collapsed: they are the audit trail, not the reading order
    body.append("<h2>Raw records</h2>")
    body.append(_raw("Versions and package state on the box",
                     meta.get("versions_command"), meta.get("versions_raw"),
                     "collected from the box after the run, verbatim and in the order the box gave them; the "
                     "reading of it, with the package under test first, is in the section above"))
    body.append(_raw("Driver output", f'tail -f logs/{meta.get("run_name")}.log while it ran',
                     meta.get("driver_tail"),
                     "the launching driver's own output; a silent stretch is normal while a probe stream is "
                     "playing"))
    body.append(facts([("this run's record on the hub", f'<a href="{root}/meta.json"><code>meta.json</code></a>'),
                       ("the bundle's manifest", (f'<a href="{root}/manifest.json"><code>manifest.json</code></a>'
                                                  if manifest else
                                                  '<span class=note>not in the bundle</span>')),
                       ("collected file listing", f'<a href="{root}/">browse the bundle</a>')]))
    if meta.get("_unreadable"):
        body.append(banner("This run's record could not be read in full", str(meta.get("_unreadable"))))
    # The title names the thing, not the address (issue #1, criterion 8): a tab strip full of `20261230T211807Z-…`
    # and ip addresses is two runs of the same suite on two boxes with nothing to tell them apart.  The run id is the
    # citation for the proof and stays on the page and in the breadcrumbs; what the title carries is which suite, on
    # which machine, when.  A box the hub has never asked is named as that, because an address is not a machine type.
    model = str((store.machine(host) or {}).get("model") or "")
    machine = f'{esc(model)}' if model else "a box this hub has not asked"
    return page(f"run of {esc(str(meta.get('suite') or 'this suite'))} on {machine}", "\n".join(body),
                current="/history",
                subtitle=f"Collected {esc(_when(meta.get('finished') or meta.get('started')))}; the run id "
                         f"<code>{esc(run_id)}</code> is what the evidence folders are filed under.")


def _bundle_files(store: Store, host: str, run_id: str) -> list[str]:
    """Every file in the collected copy of a bundle, as paths relative to the bundle root.

    Read from disk each time rather than indexed: this is one page about one run, and a listing that could be out
    of date would be worse than a slow one.
    """
    directory = store.run_dir(host, run_id)
    if not directory.is_dir():
        return []
    out: list[str] = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.name not in ("meta.json", "manifest.json", "results.json"):
            out.append(str(path.relative_to(directory)))
    return out[:600]


def _raw(title: str, command: Any, text: Any, note: str) -> str:
    """A collapsed block of raw text.  Collapsed because it is long, present because it is the evidence a
    summary was written from."""
    if not text:
        return f'<details><summary>{esc(title)}</summary><p class=note>not recorded</p></details>'
    return f'<details><summary>{esc(title)}</summary><p class=note>{esc(note)}' \
           f'{f" · command: <span class=mono>{esc(command)}</span>" if command else ""}</p>' \
           f'<pre>{esc(text)}</pre></details>'


def _provisioning_block(store: Store, host: str) -> str:
    """How this machine is put together, in the box's own words, and what the hub may do about it.

    The hub does not classify a box itself: the box's deployed tree does that, and this page renders what came
    back, dated.  Three states matter and each is written differently:

    * an immutable overlay install with root available: the reprovision form is offered;
    * an immutable install the hub cannot act on (no non-interactive root, no readable verb): the reason, no form;
    * a plain install, or no record yet: the action is not offered at all, because offering it would be the hub
      assuming a lab owner's image design.
    """
    record = store.provisioning(host)
    if not record:
        return ('<p class=note><b>Not asked yet.</b> The hub has never asked this box how it is provisioned, so '
                'it offers nothing about overlays. The question is one read-only ssh away (the deployed tree\'s '
                '<code>probes/provisioning_state.py</code>); a job that collects a run asks it and fills this in.</p>')
    if record.get("_unreadable"):
        return (banner("The box did not answer the provisioning question", esc(record["_unreadable"]),
                       warn=True)
                + '<p class=note>Nothing is inferred from a missing answer: no reprovision control is offered for '
                  'a box the hub cannot ask.</p>')
    root = record.get("root") or {}
    cli = record.get("cli") or {}
    root_access = record.get("root_access") or {}
    root_note = esc(root_access.get("note") or "the hub has not asked this box how it grants root")
    facts_row = [
        ("install scheme", esc(record.get("scheme") or "unknown")),
        ("running overlay", esc(record.get("overlay") or "not named by the box")),
        ("root subvolume", f'<span class=mono>{esc(root.get("subvol") or "?")}</span>'
                           f' (id {esc(root.get("subvolid") or "?")}, '
                           f'{"read-only" if root.get("read_only") else "writable"})'),
        ("kernel rootflags", esc((record.get("cmdline") or {}).get("rootflags") or "not recorded")),
        ("pool", esc((record.get("status") or {}).get("pool") or "not recorded")),
        ("boot default", esc((record.get("status") or {}).get("boot_default") or "not recorded")),
        ("the box's own tool", esc(f'{cli.get("path") or "not installed"} {cli.get("version") or ""}')),
        ("verbs it offers", esc(", ".join(cli.get("verbs") or []) or "unreadable")),
        ("overlays on this box", esc(", ".join(record["overlays"]) if record.get("overlays")
                                     else f"not readable - {record.get('overlays_note') or 'no reason given'}"
                                          " (not the same as having none)")),
        ("root for its overlay verbs", f'{esc(root_access.get("mode") or "not asked")}'
                                       f'<br><span class=note>{root_note}</span>'),
        ("asked", _when(record.get("collected"))),
    ]
    out = [facts(facts_row)]
    if (record.get("overlays") is None and record.get("overlays_note")) or not root_access:
        out.append('<p class=note>The overlay inventory and the privileged verbs are the parts that need root. '
                   'A permission error here is the hub reporting what it could not read, never a claim that a box '
                   'has no overlays.</p>')
    possible = bool((record.get("reprovision") or {}).get("possible"))
    if not possible:
        reasons = (record.get("reprovision") or {}).get("reasons") or ["the box did not say it could do this"]
        out.append('<h3>Reprovision</h3><p class=note><b>Not offered for this box.</b> '
                   + esc("; ".join(reasons)) + '</p>')
        return "\n".join(out)
    options = "".join(f'<option value="{esc(kind)}">{esc(kind)}</option>' for kind in PROVISION_PLAN_KINDS)
    out.append(f"""<h3>Reprovision this box</h3>
<p class=note>These are the box's own verbs, run as recorded steps, followed by a reboot, a session wait and
<b>asking the box again</b>: the job's verdict is that the box reported the expected overlay afterwards, not that
the command exited 0. A plan the box's own grammar refuses (freshening the overlay the box is standing in, or an
unnamed source, which this CLI takes from the <i>running</i> overlay) stops the job before it changes anything.</p>
<form class=inline method=post action="/box/{esc(host)}/reprovision"
      onsubmit="return confirm('This replaces state on {esc(host)}. Continue?');">
<div><label for=plan>plan</label><select id=plan name=plan>{options}</select></div>
<div><label for=name>new overlay name</label><input id=name name=overlay required size=18
     placeholder="campaign-a"></div>
<div><label for=source>source (overlay name or @base)</label><input id=source name=source size=18
     placeholder="@base"></div>
<div><label for=confirm>type the overlay name back</label><input id=confirm name=confirm required
     autocomplete=off></div>
<div><label for=password>box passphrase (only if the box asks for one)</label><input id=password
     name=password type=password size=18 autocomplete=off></div>
<input type=submit value="Ask the box to freshen it"></form>
<p class=note>The passphrase goes to the box&#39;s stdin, the same route <code>scripts/reboot_box.sh --pass-stdin</code>
uses; it is never put in a command line, where it would sit in the box&#39;s process list for the whole plan. A job
that reaches a verb needing a passphrase without one stops and says so.</p>""")
    return "\n".join(out)


def box(store: Store, host: str) -> str:
    """One box: its runs, how it is put together, and the items it has recently not passed."""
    runs = store.runs(host)
    body: list[str] = [strip({}, extra={
        "runs collected from this box": len(runs),
        "ended passed": sum(1 for meta in runs if _verdict_of(meta) == "passed"),
        "ended failed": sum(1 for meta in runs if _verdict_of(meta) == "failed"),
    })]
    if not runs:
        body.append(banner("No runs collected from this box",
                           "The hub has no bundle from this address. That is not a statement about the box or "
                           "about any test: it means nothing has been collected here yet.", info=True))
    body.append("<h2>How this box is put together</h2>")
    body.append(_provisioning_block(store, host))
    body.append("<h2>Runs</h2>")
    body.append(_run_rows(runs, known_machines={host: store.machine(host)}))
    box_jobs = [job for job in store.jobs() if str(job.get("host") or "") == host]
    body.append("<h2>Requests for this box</h2>")
    if box_jobs:
        # Every job the hub was asked to do on this machine - suites and machine changes alike - in the same
        # rows the campaign page shows, so the recover control and the reprovision before/after subvolume
        # report exist on the page about the box they were run on.
        body.append(_job_rows(box_jobs))
        body.append(_watcher_block(store, box_jobs))
    else:
        body.append('<p class=note>The hub has never been asked to do anything on this box - no suite, no '
                    'machine change.</p>')
    body.append("<h2>Items with a non-pass here</h2>")
    attention = []
    for name in store.item_names():
        entries = store.item_history(name, host=host)
        if not entries:
            continue
        latest = entries[0]
        if str(latest.get("verdict")) in ("failed", "unknown", "error"):
            attention.append((name, latest, str(latest.get("verdict"))))
    rows = [[dot(verdict),
             f'<a href="/run/{esc(host)}/{esc(str(latest.get("run_id") or ""))}"><code>{esc(name)}</code></a>',
             badge(verdict), _when(latest.get("started")),
             f'<a href="{_bundle_root(host, str(latest.get("run_id") or ""))}/{esc(str(latest.get("folder") or ""))}/">'
             'evidence</a>'] for name, latest, verdict in attention[:40]]
    body.append(table(["", "item", "latest here", "when", "evidence"], rows, compact=True,
                      empty="every item this box has recorded most recently has a pass"))
    identity = store.machine(host)
    title = f'{identity["model"]} · {host}' if identity.get("model") else host
    return page(title, "\n".join(body), current="/boxes",
                refresh=30 if any(str(job.get("state") or "") in LIVE_JOB_STATES for job in box_jobs) else None,
                subtitle="Everything this store holds about one machine.")


def _box_state_cell(row: dict[str, Any]) -> str:
    """The box's state, in the glossary's words, or a note when it has no state to claim."""
    state = str(row.get("state") or "")
    if not state:
        return ('<span class=note>not added to this hub - it has only ever been collected from</span>')
    failure = row.get("failure") or {}
    cell = badge(state)
    if failure.get("kind"):
        cell += f'<br><span class=note>stopped at {esc(str(failure.get("step") or "?"))}: ' \
                f'{esc(str(failure.get("kind")))} - {esc(str(failure.get("next") or ""))}</span>'
    if state == words.BOX_PROVISIONING:
        cell += '<br><span class=note>the hub is working on this box now</span>'
    return cell


def _box_add_form() -> str:
    """The one form section 5.1 asked for: address, username, password, and nothing else.

    The password field says what happens to it, because asking for a machine's password without saying so is how a
    person ends up typing one they did not mean to give away.  Nothing here is a secret the hub keeps: the field is
    used once to install the hub's key, and the record that comes out the other side has no password in it.
    """
    return ('<details class=admin><summary>Add a box</summary>'
            '<p class=note>The hub needs three things to reach a machine: its address, the user to log in as, and a '
            'password for one session. That session puts the hub\'s public key in the box\'s '
            '<code>~/.ssh/authorized_keys</code>; after that the hub authenticates by key and the password is '
            'discarded - it is not written to the store, not shown on any page, and not put in a command line, where '
            'the box could read it off its own process list.</p>'
            '<form method=post action="/boxes/add" class=grid>'
            '<label>address <input name=host required placeholder="the address the hub dials">'
            '</label><label>username <input name=user required value=system76></label>'
            '<label>password (used once) <input name=password type=password required '
            'autocomplete=new-password></label>'
            '<button type=submit>Add the box</button></form>'
            '<p class=note>What happens next is recorded on the box\'s row: <code>provisioning</code> while the hub '
            'works, then <code>ready</code>, or the state that names what failed - unreachable, a refused login, a '
            'step that stopped - with the setup log attached.</p></details>')


def boxes(store: Store, *, checklists: Path | None = None) -> str:
    """Every box this hub knows about, by model, each with a state.

    Two kinds of row, and the page says which is which.  A box a person added has a state - what the hub last
    managed to do about it - whether or not it has ever run a suite; a box that has only ever been collected from
    (a run pulled by hand, or one added before this registry existed) is listed too, because the verdicts in this
    store came from it and pretending otherwise would lose them.

    Section 5.1's rule against a "boxes reporting" subset is the reason the counts say both numbers: a hub that
    shows three boxes and has four configured is a hub hiding a broken one.
    """
    from hub import campaigns as campaign_records

    every = store.boxes()
    # What a box "can run" is a claim about the hub as much as about the machine: the suites available are the ones
    # this hub holds a checklist for, and a box the hub has not confirmed ready has never been asked anything.
    suites = sorted({suite for suite in campaign_records.known_repos(checklists).values()})
    can_run = ", ".join(suites) if suites else "no checklist is installed on this hub"
    rows = []
    for row in every:
        ready = row.get("state") == words.BOX_READY
        rows.append([_box_label(row), _box_state_cell(row),
                     can_run if ready else (
                         '<span class=note>not confirmed ready, so not asked</span>' if row.get("configured")
                         else '<span class=note>not added to this hub</span>'),
                     f'<span class=n>{esc(row["runs"])}</span>',
                     badge(row.get("last_status")) if row.get("last_status")
                     else '<span class=note>never reported</span>',
                     _when(row.get("last")),
                     f'<span class=n>{esc(row.get("passed", 0))}</span>',
                     f'<span class=n>{esc(row.get("failed", 0))}</span>',
                     f'<span class=n>{esc(row.get("unknown", 0))}</span>',
                     (f'<span class=mono>{esc(row["overlay"])}</span>' if row.get("overlay")
                      else '<span class=note>not asked</span>'),
                     _box_actions(row)])
    configured = [row for row in every if row.get("configured")]
    reported = [row for row in every if int(row["runs"]) > 0]
    body = [strip({}, extra={
        "boxes configured": len(configured),
        "boxes that have reported": len(reported),
        "runs total": sum(int(row["runs"]) for row in every),
    }),
            _box_add_form(),
            search_box(placeholder="filter by model or address"),
            table(["box", "state", "what it can run", "#runs", "last run", "last run started", "#passed",
                   "#failed", "#not recorded", "overlay it was last seen in", ""],
                  rows, empty="no box has been added to this hub, and none has reported a run to it"),
            '<p class=note>A box is listed by the model it reported from '
            '<code>/sys/class/dmi/id/product_version</code> - <code>bonw16</code>, <code>oryp14</code> - because '
            'that is how a person names these machines. Both lab boxes call themselves <code>pop-os</code>, so the '
            'address is the only thing that has ever told them apart, and an address says nothing about which '
            'machine a verdict came off. A box whose firmware will not answer, or which has never been asked, shows '
            'its address and says so. To fill in a label without running a suite, add the box with the form above, '
            'or ask it directly on the hub with <code>python3 -m hub identify &lt;address&gt;</code>.</p>',
            '<p class=note>The two counts are different on purpose. Configured means somebody told the hub about '
            'the machine; reported means a run came back from it. A box in the first and not the second is idle or '
            'broken, and its state says which.</p>']
    return page("Boxes", "\n".join(body), current="/boxes",
                subtitle="Every box the hub has been told about, and every box that has reported to it.")


def _box_actions(row: dict[str, Any]) -> str:
    """What a person can do with this box from this row.

    The retry is on the row rather than on a page of its own because the failure is right there: the log that explains
    it, the state that names it and the action that follows it belong in one place.  A box the hub has never added
    gets no retry, because the hub does not know a user to dial.
    """
    host = str(row["host"])
    links = [f'<a href="/box/{esc(host)}">this box</a>', f'<a href="/items?host={esc(host)}">items recorded here</a>']
    if not row.get("configured"):
        return " · ".join(links) + '<br><span class=note>never added, so no state to retry - add it with the form ' \
                                   'above to give the hub a way in</span>'
    user = esc(str(row.get("user") or ""))
    log = str(row.get("setup_log") or "")
    if log:
        # Section 5.1.2: a failed box has its setup log attached.  Kept as the text that came back rather than a
        # summary, because the reason a setup failed is usually three lines into what the box printed.
        links.append('<details class=admin><summary>setup log</summary>'
                     f'<pre>{esc(log)}</pre></details>')
    links.append('<details class=admin><summary>retry setup</summary>'
                 '<p class=note>A box the hub can already reach on its key needs no password; a box that refused the '
                 'last time needs one again.</p>'
                 f'<form method=post action="/boxes/{esc(host)}/retry" class=grid>'
                 f'<input type=hidden name=user value="{user}">'
                 '<label>password (only if the key is not on the box) <input name=password type=password '
                 'autocomplete=new-password></label><button type=submit>Retry setup</button></form></details>')
    return " · ".join(links)


# ---------------------------------------------------------------------------------
# jobs: what the hub was asked to do
# ---------------------------------------------------------------------------------

def _job_build_cell(job: dict[str, Any]) -> str:
    """Which side of the A/B pair this job was asked for, and what the hub had to do about that.

    Three facts, kept apart because they are three different claims: `build` is the side a person chose when
    they submitted, `build_check` is what the box said about itself, and `build_switch` is what the hub did when
    the two disagreed.  A job's failure is usually explained by one of them, and a page that shows only the state
    word makes someone go and read the log to find out which.
    """
    from hub import builds

    if job.get("kind") == "reprovision":
        return '<span class=note>not a build claim: this job changes the machine underneath the builds</span>'
    side = str(job.get("build") or "")
    if side not in builds.SIDES:
        return '<span class=note>side not recorded</span>'
    out = [f'<span class="chip">{esc(builds.SIDE_LABEL[side])}</span>']
    check = job.get("build_check")
    if isinstance(check, dict) and check.get("verdict"):
        out.append(f' {badge(check["verdict"])}')
    move = job.get("build_switch")
    if isinstance(move, dict):
        out.append(f'<br><span class=note>box moved: {"yes" if move.get("ok") else "no"} (rc '
                   f'{esc(move.get("rc"))}) {esc(str(move.get("note") or ""))[:160]}</span>')
    if job.get("parent_job"):
        out.append(f'<br><span class=note>the other half of <code>{esc(job["parent_job"])}</code></span>')
    return "".join(out)


def _job_rows(jobs: list[dict[str, Any]]) -> str:
    rows = []
    for job in jobs:
        state = str(job.get("state"))
        run_id, host = job.get("run_id"), job.get("host")
        if run_id:
            link = f'<a href="/run/{esc(host)}/{esc(run_id)}">the run</a>'
        elif job.get("run_name"):
            # The job named a run on the box that this store never received, so a bundle may still be out there.
            # Asking the box for it is the hub's recover action - a POST - so the row carries the real control.
            # What this cell used to print was `<a href="/jobs">retry</a>`: the word "retry" pointing back at the
            # page it was on, which does nothing.  Measured on the deployed hub reading job
            # `job-20261229T150657Z` (abandoned when a redeploy restarted the hub mid-job): that fake word was
            # the only thing in the row that looked like an explanation, and it explained nothing.
            link = (f'<form method=post action="/jobs/{esc(job.get("id"))}/recover">'
                    f'<button type=submit>ask the box what this job launched</button></form>')
        else:
            link = '<span class=note>no bundle yet</span>'
        if job.get("kind") == "reprovision":
            # A machine change produces no bundle, so this cell reports the change instead: the subvolume id the
            # box reported before and after.  A reprovision that "succeeded" with the same subvolume id freshened
            # the box onto itself, and that difference belongs on the row.
            changed = job.get("provisioning_changed")
            link = '<span class=note>no run: this job changed the box</span>'
            if isinstance(changed, dict):
                link += (f'<br><span class=note>root subvolume {esc(changed.get("before_subvolid") or "?")} → '
                         f'{esc(changed.get("after_subvolid") or "?")}'
                         + ("" if changed.get("changed") else " (unchanged)") + "</span>")
        # Why this job is in the state it is.  `error` is where the store writes the reason - abandonment,
        # a refused pair, a failed collect - and the note column used to read only `note`, so every abandoned
        # job sat in the table with no reason beside it and a reader had to go find the code that said why.
        reason = str(job.get("error") or "").strip() or str(job.get("note") or "").strip()
        asked = (f'<b>reprovision {esc(str(job.get("plan") or ""))}</b><br><span class=note>overlay '
                 f'<code>{esc(job.get("overlay") or "(unnamed)")}</code>'
                 + (f' from <code>{esc(str(job["source"]))}</code>' if job.get("source") else "") + "</span>"
                 ) if job.get("kind") == "reprovision" else esc(job.get("suite"))
        selection = ('<span class=note>changes the machine, not a suite</span>'
                     if job.get("kind") == "reprovision" else f'<code>{esc(job.get("tests") or "")}</code>')
        rows.append([badge(state), f'<code>{esc(job.get("id"))}</code>', f'<code>{esc(host)}</code>',
                     asked, _job_build_cell(job), selection,
                     # A job records two times: when it was submitted and when a worker took it.  The column used to
                     # read `started or created`, and `started` is never written - the claim stamp is `claimed` - so a
                     # job that waited behind another one showed the moment it was queued as the moment it began.
                     _when(job.get("started") or job.get("claimed") or job.get("created")), link,
                     f'<span class=note>{esc(reason[:300])}</span>' if reason
                     else '<span class=note>no reason recorded</span>'])
    return table(["state", "job: when, what, which build", "box", "suite", "build", "selection",
                  "started (claimed)", "run", "note"], rows,
                 compact=True, empty="the hub has not been asked to run anything yet")


def jobs(store: Store) -> str:
    """The queue and its history.  Self-refreshing while something is genuinely in flight, with the stamp in the
    footer saying when each read happened - the page is a snapshot that reloads, not a claim to be live."""
    everything = store.jobs()
    live = [job for job in everything if str(job.get("state")) in LIVE_JOB_STATES]
    body: list[str] = [strip({}, extra={
        "jobs in the store": len(everything),
        "finished and collected": sum(1 for job in everything if str(job.get("state")) == "done"),
        "need the hub's attention": sum(1 for job in everything
                                        if str(job.get("state")) in ("failed", "abandoned", "recovering",
                                                                     "recover failed")),
    })]
    if live:
        body.append(banner(f"{len(live)} job(s) in flight",
                           "This page reloads while a job is running. A quiet stretch is not a dead run: a probe "
                           "stream plays for three minutes without writing anything.", info=True))
    body.append("<h2>In flight</h2>")
    body.append(_job_rows(live))
    body.append("<h2>Every job</h2>")
    body.append(search_box(placeholder="filter by job, box or selection"))
    body.append(_job_rows(everything))
    body.append('<p class=note>A job is a request the hub was sent; a run is the evidence that came back. A job '
                'with no run linked produced no bundle, and the reason column carries what the store wrote about '
                'why - an abandonment, a refused pair, a collect that failed. "abandoned" means the hub lost '
                'track of it, usually because the hub was restarted mid-job, and the button on such a row asks '
                'the box what that job launched rather than guessing at a verdict.</p>')
    body.append('<p class=note>A job id is read in three parts: <code>job-&lt;when&gt;-&lt;program&gt;-&lt;side&gt;-'
                '&lt;version&gt;</code>, as in <code>job-20261229T175422Z-cosmic-settings-candidate-1.12.0-93fdf5e</code>. '
                'The timestamp stays first because it is what orders the column and keeps two requests apart; the '
                'rest is the claim the job makes - which package, which side of the A/B pair, and the version this '
                'hub declared for that box. A job whose side has no declaration says <code>no-version-declared</code> '
                'in that slot: the hub does not name a build the Settings page never promised, and the job is '
                'refused at the install step for the same reason. Jobs submitted before this format keep their old '
                'ids - an identifier is a citation, and rewriting one would break the pages and notes that '
                'already quote it.</p>')
    return page("Jobs", "\n".join(body), current="/jobs", refresh=15 if live else None,
                subtitle="Deploy, launch, wait, collect - each step recorded with its exit code.")


def resources(store: Store) -> str:
    files = store.resources()
    rows = [[f'<a href="/resources/{esc(row["name"])}"><code>{esc(row["name"])}</code></a>',
             f'<span class=n>{esc(row.get("size"))}</span>', esc(row.get("sha256", "")[:16]),
             _when(row.get("modified"))] for row in files]
    from hub import config as hubconfig
    base = hubconfig.dig(store.load_config(), "resources.base_url")
    body = [strip({}, extra={"files published": len(files)}),
            facts([("served from", f'<code>{esc(store.resource_dir())}</code>'),
                   ("base URL boxes are told to use",
                    f'<code>{esc(base)}</code>' if base else
                    '<span class=note>not set on the Settings page: boxes fall back to their own copy</span>')]),
            table(["file", "bytes", "sha256 (first 16)", "on disk"], rows,
                  empty="no resource files are published yet"),
            '<p class=note>These are inputs the harness fetches on a box - probe audio, fixture images. Both '
            'boxes pulled the same bytes by sha256, which is the claim that matters: an input that differs '
            'between boxes makes a differing verdict meaningless.</p>']
    return page("Resources", "\n".join(body), current="/resources",
                subtitle="The inputs a box fetches, so a verdict does not depend on what happened to be on that box.")


# ---------------------------------------------------------------------------------
# manual entries: what a person observed
# ---------------------------------------------------------------------------------

def _verdict_strip(verdicts: list[str]) -> str:
    """A person's verdicts in a table cell, labelled as verdicts.

    Deliberately not the pytest-shaped `strip()`: that helper's labels are pytest's ("items passed"), and a
    manual entry is not a pytest run.  The colours match, because the claim about the machine is the same kind of
    claim; the words say who made it.
    """
    return strip({}, extra={
        "passed by the observer": verdicts.count("passed"),
        "failed for the observer": verdicts.count("failed"),
        "not run": verdicts.count("not_run"),
    })


def verdict_badge(verdict: Any) -> str:
    """A person's verdict, coloured with the same vocabulary as a harness verdict but labelled as theirs.

    The colour is shared deliberately - "the touchpad two-finger scroll worked" and "the sound test passed" are
    the same kind of claim about the same machine - and the page says in words that the observer is a person,
    because conflating the two would let a hand check be counted as an automated one.
    """
    return badge(verdict)


def manual_list(store: Store) -> str:
    entries = store.manuals()
    rows = []
    for entry in entries:
        items = entry_items(entry)
        verdicts = [str(item.get("verdict")) for item in items if item.get("verdict")]
        rows.append([f'<a href="/manual/{esc(entry.get("id"))}"><code>{esc(entry.get("id"))}</code></a>',
                     f'<code>{esc(entry.get("box"))}</code>', esc(entry.get("operator")),
                     _when(entry.get("started")), f'<span class=n>{esc(len(items))}</span>',
                     _verdict_strip(verdicts),
                     badge(entry.get("state"))])
    body = [strip({}, extra={
        "manual entries": len(entries),
        "left open": sum(1 for entry in entries if str(entry.get("state")) != "closed"),
    }),
            table(["entry", "box", "operator", "started", "#items", "verdicts recorded", "state"], rows,
                  empty="no manual observations recorded"),
            '<p class=note>A manual entry is for what the harness cannot settle from machine state - a touchpad '
            'gesture feeling right, a sound being audible. It is stored beside the automated verdicts and never '
            'merged into their counts.</p>',
            "<h2>Open an entry</h2>",
            f"""<form class=inline method=post action=/manual/register>
<div><label for=box>box</label><input id=box name=box required placeholder=10.17.90.120></div>
<div><label for=operator>who is observing</label><input id=operator name=operator required></div>
<div><label for=items>items</label><input id=items name=items size=40
  placeholder="touchpad.two_finger_scroll, touchpad.clickpad"></div>
<input type=submit value="Open entry"></form>"""]
    return page("Manual observations", "\n".join(body), current="/manual",
                subtitle="What a person checked, on which box, with what they saw.")


def entry_items(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """One shape for an entry's items, whichever shape the store holds.

    Registration stores items as **names** with `verdicts`/`notes`/`evidence` maps beside them; older and
    test entries carry dicts.  Rendering assumed dicts and crashed on the shape registration itself writes -
    the entry page for a real registration would not open.  Names join to the maps exactly, never by
    near-miss; a verdict recorded under a name the entry never declares is shown as its own row, because
    it is a fact about the store, and dropping it silently is how a typo'd record becomes invisible.
    """
    verdicts = entry.get("verdicts") or {}
    notes = entry.get("notes") or {}
    evidence = entry.get("evidence") or {}
    out: list[dict[str, Any]] = []
    declared: set[str] = set()
    for item in entry.get("items") or []:
        if isinstance(item, dict):
            out.append(item)
            declared.add(str(item.get("item")))
            continue
        name = str(item)
        declared.add(name)
        out.append({"item": name, "verdict": verdicts.get(name), "note": notes.get(name),
                    "evidence": evidence.get(name)})
    for name in sorted(set(verdicts) | set(notes) | set(evidence)):
        if name not in declared:
            out.append({"item": name, "verdict": verdicts.get(name), "note": notes.get(name),
                        "evidence": evidence.get(name)})
    return out


def manual_entry(store: Store, entry_id: str, *, notice: str = "", read_only: bool = False) -> str:
    entry = store.manual(entry_id)
    if entry.get("_unreadable"):
        return page("entry not readable", banner("This manual entry could not be read",
                                                 str(entry.get("_unreadable"))), current="/manual")
    items = entry_items(entry)
    rows = []
    for item in items:
        rows.append([f'<code>{esc(item.get("item"))}</code>', verdict_badge(item.get("verdict") or "not run"),
                     _when(item.get("recorded")), esc(item.get("note") or ""),
                     f'<a href="{esc(item.get("evidence"))}">file</a>' if item.get("evidence")
                     else '<span class=note>no file</span>'])
    body = [strip({}, extra={
        "items in this entry": len(items),
        "verdicts recorded": sum(1 for item in items if item.get("verdict")),
        "observed by": entry.get("operator"),
    }),
            banner("Recorded", notice) if notice else "",
            facts([("box", f'<code>{esc(entry.get("box"))}</code>'),
                   ("started", _when(entry.get("started"))), ("state", badge(entry.get("state"))),
                   ("evidence root", f'<code>{esc(entry.get("evidence_root"))}</code>'
                                     if entry.get("evidence_root") else "")])]

    # The machine evidence registration collected: the version block (whose apt version string embeds the
    # source commit, so it answers "which build was this observation made against") and the witness answers.
    # `start_manual_evidence` has collected these since it was written, and no page displayed them - a
    # collected fact nobody can read is one click away from being forgotten.
    versions = entry.get("versions") or {}
    witnesses = entry.get("witnesses") or {}
    if versions or witnesses or entry.get("versions_raw"):
        body.append("<h2>Machine evidence, taken at registration</h2>")
        if witnesses:
            body.append(table(["question", "the box answered"],
                              [[esc(name), esc(str(answer))] for name, answer in witnesses.items()],
                              compact=True))
        if versions:
            body.append(table(["package", "installed", "source commit"],
                              [[esc(name), esc(str(info.get("installed"))), esc(str(info.get("commit") or ""))]
                               for name, info in versions.items()], compact=True))
        if entry.get("versions_command"):
            body.append(f'<p class=note>Collected by <code>{esc(entry["versions_command"])}</code></p>')
        if entry.get("versions_raw"):
            body.append(f'<details><summary>verbatim output</summary><pre>{esc(entry["versions_raw"])}</pre></details>')
    elif str(entry.get("state")) == "open":
        body.append('<p class=note>No machine evidence recorded yet - registration collects it over ssh, '
                    'and a missing block is a collection gap, not a clean entry.</p>')

    body.append("<h2>Items</h2>")
    body.append(table(["item", "verdict", "recorded", "what was seen", "evidence"], rows, compact=True,
                      empty="nothing recorded for this entry yet"))
    if read_only:
        # Section 8: legacy manual entries are history, not an input surface.  Recording what a person saw now
        # happens in a session attached to a campaign side, so the observation inherits the box, the package
        # version and the checklist revision that side was measured on.  These entries have none of that, so
        # the page keeps them readable and says plainly that they can never count toward proven; a "Save
        # verdicts" button here would invite new unattributed observations into a store that must not treat them
        # as verdicts.
        body.append('<p class=note>This entry describes <b>no specific build</b>: it was recorded outside a '
                    'campaign, before sessions carried a side\'s box, version and checklist revision. It is kept '
                    'here so the observation is not lost, and it never counts toward proven on any comparison. '
                    'To record what you see, open a <b>manual session</b> from the campaign page, on the side '
                    'you are standing at.</p>')
        body.append('<p class=note><a href=/history>every run and entry</a></p>')
    elif str(entry.get("state")) != "closed":
        rows_html = "".join(
            f"""<tr><td><code>{esc(item.get("item"))}</code></td>
<td><select name="verdict:{esc(item.get("item"))}">{''.join(
    f'<option value="{esc(value)}"{" selected" if str(item.get("verdict")) == value else ""}>{esc(value)}</option>'
    for value in ("passed", "failed", "not_run"))}</select></td>
<td><input name="note:{esc(item.get("item"))}" size=42 value="{esc(item.get("note") or "")}"
     placeholder="what happened"></td>
<td><input name="evidence:{esc(item.get("item"))}" size=28 value="{esc(item.get("evidence") or "")}"
     placeholder="file on the box"></td></tr>""" for item in items)
        body.append(f"""<h2>Record what you saw</h2>
<form method=post action="/manual/{esc(entry_id)}/record"><table class=compact>
<thead><tr><th>item</th><th>verdict</th><th>what was seen</th><th>evidence file</th></tr></thead>
<tbody>{rows_html}</tbody></table>
<input type=submit value="Save verdicts"></form>
<form class=inline method=post action="/manual/{esc(entry_id)}/close">
<input type=hidden name=operator value="{esc(entry.get("operator"))}">
<input type=submit class=quiet value="Close this entry"></form>
<p class=note>A verdict here is what a person concluded, and the note column is where the difference between
"as expected" and "not as expected" is written down. The harness never fills this in.</p>""")
    return page(f"manual · {entry_id}", "\n".join(body), current="/manual")


def directory_listing(title: str, base_url: str, names: list[str]) -> str:
    """A directory inside a bundle, as links all the way down.

    The hrefs are absolute paths under this bundle's own root: a relative href resolves against whatever URL the
    browser is showing, and a listing whose links resolve to the wrong folder is how a reviewer ends up looking at
    a different run's frame and believing it is the one under discussion.
    """
    rows = []
    for name in names:
        target = f"{base_url}/{esc(name)}"
        rows.append([f'<a href="{target}"><code>{esc(name)}</code></a>',
                     "folder" if name.endswith("/") else "file"])
    return page(title, table(["name", "kind"], rows, empty="this folder is empty") +
                f'<p class=note>Served from the hub\'s copy of the bundle at <code>{esc(base_url)}</code>. The '
                'bundle is the record: this is the whole of it, and nothing outside it is reachable.</p>',
                current="/history")


# ---------------------------------------------------------------------------------
# settings: universal defaults, then the exceptions a machine needs
# ---------------------------------------------------------------------------------

#: Fields grouped by the provider they belong to, so the form can show one provider's rows at a time.  The value
#: is still submitted when hidden, which is what makes switching provider a one-field change instead of a
#: re-typing exercise - and what keeps a hidden field from being mistaken for a cleared one.
PROVIDER_SECTIONS = {"ollama": "llm.ollama.", "strata": "llm.strata."}


def _provider_of(path: str) -> str | None:
    for provider, prefix in PROVIDER_SECTIONS.items():
        if path.startswith(prefix):
            return provider
    return None


def _input_for(spec: dict[str, Any], current: Any, *, inherited: Any = None) -> str:
    """One field's control, plus what the universal defaults say when this is a host form."""
    path, kind = spec["path"], spec["kind"]
    value = "" if current is None else current
    note = ""
    if inherited is not None and not isinstance(inherited, dict):
        shown = "• kept as a secret on the hub" if kind == "secret" else inherited
        if str(inherited or "") == str(current or ""):
            note = f'<span class=note>default: {esc(shown)}</span>'
        else:
            note = f'<span class=note>overrides default {esc(shown)}</span>'
    label = f'{esc(spec["label"])}{f" {note}" if note else ""}'
    if kind in ("choice", "bool"):
        # A stored boolean is compared as its text form, and `False` is not treated as unset: the select has to
        # show "false" for a real false, or the page would read an explicit off as nobody having chosen.
        shown = "" if current is None else str(current).lower()
        options = "".join(f'<option value="{esc(choice)}"{" selected" if shown == str(choice).lower() else ""}'
                          f'>{esc(choice or "(unset)")}</option>' for choice in spec["choices"])
        return f'<div><label for="{esc(path)}">{label}</label><select id="{esc(path)}" name="{esc(path)}">' \
               f'{options}</select></div>'
    if kind == "secret":
        from hub import config as hubconfig
        if current:
            stored = (f'<span class=note>stored, fingerprint {esc(hubconfig.fingerprint(current))} - the value is '
                      'never shown on a page or in /config.json</span>')
            label = f'{esc(spec["label"])} {stored}'
        return f'<div><label for="{esc(path)}">{label}</label><input id="{esc(path)}" type=password ' \
               f'name="{esc(path)}" placeholder="unchanged - type to replace" ' \
               f'autocomplete=off><label class=note><input type=checkbox name="clear:{esc(path)}"> remove</label>' \
               f'</div>'
    attrs = 'type=int inputmode=numeric' if kind == "int" else "type=text"
    extra = ""
    if kind == "int":
        extra = f' min="{esc(spec.get("minimum"))}" max="{esc(spec.get("maximum"))}"'
    size = 40 if kind in ("text", "ip", "version", "commit") else 10
    return f'<div><label for="{esc(path)}">{label}</label><input id="{esc(path)}" {attrs} name="{esc(path)}" ' \
           f'size={size} value="{esc(value)}"{extra}></div>'


def _form_body(document: dict[str, Any], *, per_host: bool, effective: dict[str, Any],
               defaults: dict[str, Any]) -> str:
    """The fields, grouped so the vision-provider rows follow the dropdown.

    Only the selected provider's rows are shown: the other provider's fields stay in the document (and in the
    form, hidden), because a person switching from strata to ollama should not have to retype an address, and a
    hidden field must not read as a cleared one.
    """
    from hub import config as hubconfig

    provider = str(hubconfig.dig(document, "llm.provider") or "ollama")
    common: list[str] = []
    groups: dict[str, list[str]] = {name: [] for name in PROVIDER_SECTIONS}
    for spec in hubconfig.editable_fields(per_host=per_host):
        if spec.get("scope") == "target":
            # The declared builds have their own block on both the hub page and a box's page.  Rendering them
            # here too would put two inputs with the same name on one page, and since a blank submission removes
            # a setting, whichever form was submitted last would silently decide which build the hub believes a
            # box is on.
            continue
        if spec.get("scope") == "hub" and not per_host:
            # The hub's own socket has its own form, for the same reason.
            continue
        inherited = hubconfig.dig(defaults, spec["path"]) if per_host else None
        current = hubconfig.dig(effective, spec["path"])
        control = _input_for(spec, current, inherited=inherited)
        owner = _provider_of(spec["path"])
        if owner:
            groups[owner].append(control)
        else:
            common.append(control)
    parts = ['<div class=row>' + "".join(common) + '</div>']
    for name, controls in groups.items():
        hidden = "" if name == provider else " hidden"
        parts.append(f'<div class="row provider-fields"{hidden} data-provider={esc(name)}>'
                     f'<div class=row><b class=note>vision provider: {esc(name)}</b></div>' + "".join(controls) +
                     '</div>')
    return "".join(parts)


def config_page(store: Store, document: dict[str, Any], *, errors: list[str] | None = None,
                saved: bool = False, editing: str = "") -> str:
    """The settings page: defaults, the hub's own link, and one profile per box.

    Three separate forms, because the three things mean different things: a defaults change reaches every box
    that never overrode it; a host form records only that box's **differences**; and the hub's own source address
    never leaves the hub at all.  A host's form is pre-filled with what that box would actually receive - the
    defaults with its overrides on top - and each field says whether the value is inherited or an override,
    because "this box runs the default" is the answer a reviewer needs and it is invisible in a form that shows
    only exceptions.
    """
    from hub import config as hubconfig

    body: list[str] = []
    for error in errors or []:
        body.append(banner("Not saved", error))
    if saved:
        body.append(banner("Saved", "Every box that follows the defaults will use them on its next run; a box "
                                    "with an override of its own keeps that override.", ok=True))
    if document.get("_unreadable"):
        body.append(banner("The settings file could not be read",
                           f'{document["_unreadable"]} - the page shows nothing rather than showing an empty '
                           'settings form, because saving an empty form over an unreadable file would turn "we '
                           'cannot read this" into "nothing is configured".'))
        return page("Settings", "\n".join(body), current="/settings")

    defaults = hubconfig.defaults_of(document)
    host_names = hubconfig.host_names(document)
    body.append(strip({}, extra={
        "boxes with their own settings": len(host_names),
        "settings the hub knows": len(hubconfig.editable_fields()),
        "of them editable per box": len(hubconfig.editable_fields(per_host=True)),
    }))
    body.append('<p class=note>Settings are universal defaults plus a difference per box. Change a default and '
                'every box that never overrode it follows; a box that overrode it keeps its own value, and its '
                'run record names the override.</p>')

    # ---- per-box profiles
    body.append("<h2>Boxes with their own settings</h2>")
    rows = []
    for host in host_names:
        overrides = hubconfig.overrides_for(document, host)
        leaves = hubconfig.flatten_paths(overrides)
        effective = hubconfig.effective(document, host)
        rows.append([f'<code>{esc(host)}</code>',
                     ", ".join(f'<code>{esc(leaf)}</code>' for leaf in leaves) or "—",
                     f'<span class=note>model {esc(hubconfig.dig(effective, "llm.strata.model")
                                                   or hubconfig.dig(effective, "llm.ollama.model")
                                                   or "not set")}</span>',
                     f'<a href="/settings?host={esc(host)}">edit</a>',
                     ])
    body.append(table(["box", "its own settings", "vision model it will use", ""], rows, compact=True,
                      empty="no box has settings of its own - every box gets the defaults below"))
    body.append(f"""<form class=inline method=post action=/settings/host>
<div><label for=newhost>add a box (address or name)</label><input id=newhost name=host required
  placeholder="10.17.90.120"></div>
<input type=submit value="Edit that box"></form>
<p class=note>A box name is the same address a job is submitted for, so a profile cannot drift onto a machine
the hub never talks to. Names are checked against the shape the store accepts, and the hub still refuses to
touch a box it is not allowed to touch.</p>""")

    # ---- the builds a run is a claim about
    body.append("<h2>Builds under test (A/B)</h2>")
    body.append(_targets_form(document))

    # ---- the hub's own link
    body.append("<h2>The hub's own link</h2>")
    body.append('<p class=note>These are the hub\'s settings and are never sent to a box: they say which of the '
                'hub\'s own addresses its ssh and rsync use. It matters because this hub has a lab wire, a QA '
                'wire and Wi-Fi, and the kernel picks between two addresses on the same /22 by a tie-break that '
                'changed when an interface was bounced. A run\'s timings are only readable against a stated '
                'path.</p>')
    hub_fields = "".join(_input_for(spec, hubconfig.dig(document, spec["path"]))
                         for spec in hubconfig.FIELDS if spec.get("scope") == "hub")
    body.append(f'<form method=post action=/settings/hub><div class=row>{hub_fields}'
                '<input type=submit value="Save the hub link"></div></form>')

    # ---- the universal defaults
    body.append("<h2>Universal defaults</h2>")
    body.append('<form method=post action=/settings>' +
                _form_body(document, per_host=False, effective=defaults, defaults=defaults) +
                '<div class=row><input type=submit value="Save defaults">'
                '<a class=quiet href=/settings>reload</a></div></form>')
    body.append(_effective_json(defaults, defaults))
    body.append('<p class=note>The JSON below is what a box with no overrides receives, and the run record of '
                'every run names this document by hash. Secrets are stored on the hub and are never shown in a '
                'page or in <code>/config.json</code>; a run that used one records its fingerprint, not the '
                'value.</p>')
    # ---- one box's own settings, last, because it is the section that changes one machine and not the others
    if editing:
        effective = hubconfig.effective(document, editing)
        body.append(f"<h2>{esc(editing)} — its own settings</h2>")
        body.append(banner(f"Showing what {editing} would receive",
                           "Each field says whether the value comes from the defaults or from this box. Saving "
                           "writes only the differences; a field set back to the default value stops being an "
                           "override, so the box follows that default again from then on.", info=True))
        body.append(f'<form method=post action="/settings/host">'
                    f'<input type=hidden name=host value="{esc(editing)}">'
                    + _form_body(effective, per_host=True, effective=effective, defaults=defaults) +
                    '<div class=row><input type=submit value="Save this box">'
                    f'<a class=quiet href=/settings>back</a></div></form>')
        body.append(_effective_json(effective, defaults))
        body.append("<h3>The builds this box is expected to run</h3>")
        body.append(_targets_form(document, host=editing))
        body.append(f'<form class=inline method=post action=/settings/host/remove>'
                    f'<input type=hidden name=host value="{esc(editing)}">'
                    f'<input type=submit class=quiet value="Remove this box\'s settings"></form>')
    body.append(_resources_block(store))
    return page("Settings", "\n".join(body) + f"<script>{TOGGLE_JS}</script>", current="/settings",
                subtitle="Universal defaults, and the exceptions each machine needs.")


def _resources_block(store: Store) -> str:
    """The files a box fetches, listed with their hashes, on the page that configures the hub.

    Section 8 sends the Resources page here rather than keeping a nav entry for a file list: the mechanism is not
    inert - boxes pull probe audio and fixture images from the hub, and a held `.deb` is a candidate a job installs -
    but the list belongs beside the setting that points boxes at it (`resources.base_url`), not three clicks away.
    The hash column is the point of the listing: two boxes pulling different bytes make every differing verdict
    between them meaningless, and the sha256 is the claim someone can actually check.
    """
    from hub import config as hubconfig

    files = store.resources()
    rows = [[f'<a href="/resources/{esc(row["name"])}"><code>{esc(row["name"])}</code></a>',
             f'<span class=n>{esc(row.get("size"))}</span>', esc(row.get("sha256", "")[:16]),
             _when(row.get("modified"))] for row in files]
    base = hubconfig.dig(store.load_config(), "resources.base_url")
    return ("<h2>Files the boxes fetch</h2>"
            + facts([("served from", f'<code>{esc(store.resource_dir())}</code>'),
                     ("base URL boxes are told to use",
                      f'<code>{esc(base)}</code>' if base else
                      '<span class=note>not set on this page: boxes fall back to their own copy</span>')])
            + table(["file", "bytes", "sha256 (first 16)", "on disk"], rows, compact=True,
                    empty="no resource files are published yet")
            + '<p class=note>These are inputs the harness fetches on a box - probe audio, fixture images. Both '
              'boxes pulled the same bytes by sha256, which is the claim that matters: an input that differs '
              'between boxes makes a differing verdict meaningless.</p>')


def _effective_json(effective: dict[str, Any], defaults: dict[str, Any]) -> str:
    """The resolved document, redacted.  Shown because "what will this box actually get" should be readable
    somewhere other than by reasoning about which form wrote which key."""
    from hub import config as hubconfig

    return f'<details><summary>What a box receives (redacted JSON)</summary>' \
           f'<pre>{esc(hubconfig.dumps_redacted(effective))}</pre></details>'


def selected(value: Any, choice: Any) -> str:
    """Helper kept for the pins: the `selected` attribute when a value and a choice agree."""
    return " selected" if str(value or "") == str(choice or "") else ""


#: Provider-conditional visibility on the settings page.  The server renders the current provider's fields and
#: hides the other provider's; this makes switching in the dropdown reveal them without a page load.  Nothing is
#: removed from the form, so a hidden field is a hidden field, not a cleared one.
TOGGLE_JS = """
document.addEventListener('change', function (e) {
  if (!e.target.matches('select[name="llm.provider"]')) { return; }
  document.querySelectorAll('.provider-fields').forEach(function (group) {
    group.hidden = group.getAttribute('data-provider') !== e.target.value;
  });
});
"""


