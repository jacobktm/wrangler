#!/usr/bin/env python3
"""The campaigns home stays a home page as the store grows, and a run is only ever queued from a campaign.

Asked on 2026-12-30, in the same breath as the run row:

    starting a run either deserves its own page with a link to it higher up so it doesn't need to be scrolled for,
    or the form needs to be above the run history and the whole checklist section needs to not be on the dashboard
    like that, it's fine at the start where we've so far only got 2 but what about when there are 20 or more?

Two rules come out of that, and both are about a shape that only breaks once the store is bigger than the lab today.
Measured, because "it's fine now" is not evidence about 20: 15 runs, 3 campaigns, one job in flight.

The page these were first pinned on - the dashboard at `/` - is retired (issue #1, section 8).  The front door is
`render.campaigns_home`, asking for a run is an action on a campaign rather than a page of its own, and the run and
job rows the dashboard used to copy are drawn once and shown on the pages that own their object: History for runs,
a campaign page's Activity block and a box page's "Requests for this box" for jobs.  So the rules are retargeted
onto those pages rather than dropped, because they were never about which page carried the form:

* **A list either caps, or says what it left out.**  A page that grows with the store stops being a summary; a capped
  page that stays silent about the cut is worse, because it reads as the whole store.  The front door's answer to
  "what about 20" is now that it lists campaigns - one row each, with the count over the table - and keeps run rows
  off it entirely; the bulk run list the hub still renders to someone choosing is a campaign's baseline picker,
  which caps at twelve and prints the whole number in its heading.  The checklist block is not capped, it is gone:
  the nav bar reaches `/checklists` from every page, and the contract's numbers are stated there.
* **Exactly one kind of control can queue a run, and it names the campaign it is for.**  The hub-wide switch went
  with `/start` and POST /submit was retired, so a run that belongs to no campaign has no way in.  What is pinned is
  not "the form is on the campaign page" - that would be re-futable by the next rearrangement - but the two
  invariants the complaint was really about: no page you are reading queues a run for nothing, and the destinations
  are one click from everywhere, so no page requires scrolling for them.
"""
from __future__ import annotations

import json
import pathlib

from hub import campaigns, render
from hub.store import Store

BOX = "10.17.90.120"
OTHER = "10.17.91.235"
CHECKLISTS = pathlib.Path(__file__).resolve().parents[1] / "checklists"
CAMPAIGNS = (("pop-os/cosmic-settings", "pr-2378"), ("pop-os/cosmic-settings", "pr-2402"),
             ("system76/system76-power", "main"))


def _runs(store: Store, count: int) -> None:
    """`count` collected runs on one box, each with a manifest, so they are runs and not stubs.

    Written with a bundle manifest rather than only `run_status` in meta because `store.runs()` derives the item
    counts and the run verdict from the manifest: a pin about how many runs a page lists has to make runs the store
    will count as runs.
    """
    for number in range(count):
        run_id = f"20261230T{12 + number // 60:02d}{number % 60:02d}00Z-{number:06x}"
        meta = {"host": BOX, "run_id": run_id, "suite": "cosmic-settings", "run_status": "passed",
                "started": f"2026-12-30T{12 + number // 60:02d}:{number % 60:02d}:00+0000",
                "finished": f"2026-12-30T{12 + number // 60:02d}:{number % 60:02d}:30+0000",
                "summary": {"passed": 1, "failed": 0}}
        store.save_run(BOX, run_id, meta)
        bundle = store.run_dir(BOX, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps(
            {"run_id": run_id, "created": f"2026-12-30T12:00:00Z", "status": "passed",
             "summary": {"passed": 1, "failed": 0, "error": 0, "skipped": 0, "not_run": 0, "deselected": 0},
             "tests": [{"id": f"sound.item{number}", "status": "passed", "summary": "measured", "evidence": []}]}),
            encoding="utf-8")
        store.save_run(BOX, run_id, meta)


def _campaigns(store: Store) -> list[str]:
    """Three campaigns, so "one row per campaign" can be told apart from "one row per thing"."""
    for repo, branch in CAMPAIGNS:
        campaigns.new_campaign(store, repo=repo, branch=branch,
                               suite="system76-power" if repo.startswith("system76/") else "cosmic-settings")
    return [campaigns.campaign_id(repo, branch) for repo, branch in CAMPAIGNS]


def _pages(store: Store, ident: str) -> dict[str, str]:
    """Every page a person might be reading when they decide to start a run.

    The dashboard, `/start`, `/running`, `/jobs`, `/items` and `/coverage` are absent because section 8 retired them:
    the pages here are the ones the nav can land on plus the detail pages under them, which is what "every page you
    are reading" means now.  One legacy manual entry is written here rather than by the caller, because the retired
    manual silo has to be checked at its surviving page: a free-standing entry is history now, and the page that
    shows it must not carry the form that used to record one.
    """
    store.create_manual({"id": "entry-20261229-touchpad", "box": BOX, "operator": "jacob", "state": "closed",
                         "started": "2026-12-29T18:20:00+0000", "items": ["touchpad.two_finger_scroll"],
                         "verdicts": {"touchpad.two_finger_scroll": "passed"}})
    return {
        "campaigns": render.campaigns_home(store, checklists=CHECKLISTS),
        "campaign": render.campaign_page(store, ident, checklists=CHECKLISTS),
        "compare": render.compare_page(store, checklists=CHECKLISTS),
        "glossary": render.glossary_page(),
        "history": render.history(store),
        "boxes": render.boxes(store, checklists=CHECKLISTS),
        "box": render.box(store, BOX),
        "run": render.run(store, BOX, store.runs()[0]["run_id"]),
        "checklists": render.checklist_page(store, checklists=CHECKLISTS),
        "checklist-suite": render.checklist_page(store, checklists=CHECKLISTS, suite="cosmic-settings"),
        "checklist-item": render.checklist_item(store, "cosmic-settings", "1", checklists=CHECKLISTS),
        "manual-entry": render.manual_entry(store, "entry-20261229-touchpad"),
        "settings": render.config_page(store, store.load_config()),
    }


# ---------------------------------------------------------------- a page that caps, and says so

def test_the_front_door_stays_one_row_per_campaign_as_the_runs_pile_up(tmp_path):
    """15 collected runs in the store, and the home page still lists campaigns - not runs.

    The number 15 is the whole point: at 2 runs the old page was fine, and the request was about the day it is not.
    The old answer was a capped run table with a sentence naming the cut ("Showing the newest 12 of 15 collected
    runs"); section 8 retired the run table from the front door instead, so the page cannot grow with the store in
    the first place.  Pinned as the absence of the run row's own cells and the presence of one row per campaign, so
    a page cannot buy the pin by listing nothing at all.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 15)
    idents = _campaigns(store)
    html = render.campaigns_home(store, checklists=CHECKLISTS)
    assert f"All campaigns ({len(idents)})" in html, "the table names how many campaigns it is listing"
    for repo, branch in CAMPAIGNS:
        assert f"{repo} · {branch}" in html, f"{repo} · {branch} has no row on the page about campaigns"
    assert "build the box reported" not in html, \
        "the run table's header word: the home page carries no copy of another page's table"
    assert '<a href="/run/' not in html, "and no run row is linked off it either"
    # Not pinned: the address those rows point at.  `campaigns_home` builds the link from `answer["id"]`, and the
    # answer dict `hub.campaigns.campaign_comparison` returns carries no `id`, so every campaign row on the front
    # door currently reads `href="/campaigns/—"` - a click that lands on nothing, on the page whose job is to hand
    # a person to the campaign.  Pinned once the row carries its campaign, not before: pinning it now would pin a
    # broken link.  Reported as a bug alongside this change.


def test_the_run_list_a_campaign_offers_is_capped_and_says_the_whole_number(tmp_path):
    """15 runs of the campaign's suite in the store, twelve offered as a baseline, and the heading says 15.

    The cap the front door gave up, the picker kept: `render._baseline_choices` lists the suite's other runs in
    batches of twelve under a heading that counts all of them.  A cap that does not announce itself is a lie by
    layout - the reader cannot tell "these are all the runs" from "these are the twelve newest" - so the number of
    controls, the number in the heading, and the absence of the thirteenth run are all pinned: the absence is what
    makes the heading necessary.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 15)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    page = render.campaign_page(store, ident, checklists=CHECKLISTS)
    every = store.runs()
    assert len(every) == 15, "the store really holds fifteen: the cap only means anything against a full page"
    assert f"Other runs of cosmic-settings in this store ({len(every)})" in page, \
        "the heading states the whole count, not the shown count"
    assert page.count(f'action="/campaigns/{ident}/baseline"') == 12, "twelve choices are offered"
    assert every[0]["run_id"] in page, "the newest run is on the page"
    for cut in every[12:]:
        assert cut["run_id"] not in page, f"{cut['run_id']} is one of the three the cap leaves out"


def test_a_capped_list_comes_with_the_way_to_the_rest(tmp_path):
    """The cap has to come with the way to the rest, or the summary has lost information rather than hidden it.

    A campaign page cuts its baseline picker at twelve, so it must - and does - carry the address of the page that
    lists every run, and that page has to say what it is showing.  `/history` states its own denominator and keeps
    its filters in the URL, which is what makes "these are twelve of them" a view rather than a verdict.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 15)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    page = render.campaign_page(store, ident, checklists=CHECKLISTS)
    assert f'href="/history?campaign={ident}"' in page, "the page that lists every run this campaign asked for"
    assert "Every run this campaign asked for" in page, "and the link says so in words"
    history = render.history(store)
    assert "15 of 15 runs shown" in history, "the run page names its own denominator"
    assert "method=get action=/history" in history, "and its filters are part of the address, so a view is shareable"


def test_the_front_door_carries_no_copy_of_the_checklist(tmp_path):
    """Asked directly: "the checklist block just doesn't belong on the dashboard, we have a checklist link in the
    navigation menu at the top".

    Pinned here rather than only in the checklist tests because the reason is the shape of the front door: two
    suites fit and twenty would not, and the nav bar already reaches the page from everywhere.  Section 8 moves the
    contract and its coverage decisions to `/checklists`, so the counts that used to be the block's replacement on
    the dashboard are pinned where they now live - the checklist index and one suite - and the front door is pinned
    to have neither the block nor a checkbox's sentence.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    home = render.campaigns_home(store, checklists=CHECKLISTS)
    assert "<h2>The checklist</h2>" not in home
    assert "Balance moving left and right, and surviving a volume change." not in home, \
        "a checkbox line is a click away, not a block on the front door"
    index = render.checklist_page(store, checklists=CHECKLISTS)
    for column in ("checkboxes", "with a verdict", "no verdict", "needs a person"):
        assert column in index, f"the checklist index lost its {column!r} count"
    suite = render.checklist_page(store, checklists=CHECKLISTS, suite="cosmic-settings")
    for card in ("checkboxes in this suite", "with a recorded verdict", "of those, not a pass",
                 "no test covers them yet"):
        assert card in suite, f"the suite page lost the count labelled {card!r}"
    assert 'href="/checklists"' in home, "and the nav reaches it from the front door without scrolling"


# ---------------------------------------------------------------- one switch, reachable from anywhere

def test_only_a_campaign_can_queue_a_run(tmp_path):
    """Every control that arms a box names the campaign the run belongs to, and it lives on that campaign's page.

    This pin used to be "`action=/submit` appears on exactly one page".  Section 8 retired the hub-wide switch - the
    route answers 410 now - so the invariant it stood for is pinned directly: no page offers a run that belongs to
    nothing, one page offers the runs of one campaign by posting to that campaign's id, and the campaigns home may
    create a campaign without creating a run.  Posting to a campaign's own address is what keeps the side, the
    suite and the checklist from being chosen in a form, which is what the old hub-wide switch got wrong.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 2)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    pages = _pages(store, ident)
    for name, markup in pages.items():
        assert "action=/submit" not in markup and 'action="/submit"' not in markup, \
            f"{name} still offers the hub-wide switch the hub no longer answers"
        assert 'action="/manual' not in markup, \
            f"{name} still offers to record or close a free-standing manual entry"
        if name == "campaign":
            assert markup.count(f'action="/campaigns/{ident}/start"') == 1, \
                "one campaign page, one way to ask that campaign for a run"
        else:
            assert f'/campaigns/{ident}/start' not in markup, \
                f"{name} offers to start a run for a campaign it is not"
    assert 'action="/campaigns/new"' in pages["campaigns"], "the campaigns home may start a campaign, not a run"
    created = sum(markup.count('action="/campaigns/new"') for markup in pages.values())
    assert created == 1, "and a campaign is created from one page, not from everywhere"


def test_every_page_carries_the_destinations_of_the_new_site(tmp_path):
    """The complaint was a scroll, so the pin is about the nav bar rather than about one page's layout.

    It used to assert that `/start` was in the nav of every page.  The hub is organized around campaigns now (issue
    #1, section 4), so what has to be one click from everywhere is the four work destinations - campaigns,
    checklists, boxes, history - plus settings and the glossary every footer links.  The way to start a run is not
    in the nav at all: it is the campaign you are already looking at, and that page carries the form itself.  The
    addresses section 8 retired are checked in the same breath, because a page that still links one offers a second
    way into something that now only redirects.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 2)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    retired = ("/start", "/running", "/jobs", "/items", "/manual", "/coverage", "/export", "/resources",
               "/checklist\"")  # the last one is the old singular `/checklist`; `/checklists` is the live page
    for name, markup in _pages(store, ident).items():
        for href in ("/campaigns", "/checklists", "/boxes", "/history", "/settings"):
            assert f'href="{href}"' in markup, f"{name} cannot reach {href} without scrolling"
        assert "/glossary" in markup, f"{name} cannot reach the one status vocabulary"
        for href in retired:
            assert f'href="{href}' not in markup, f"{name} still links the retired {href}"


# ---------------------------------------------------------------- live state, on the pages that own it

def test_the_page_that_asks_for_a_run_says_what_is_already_in_flight(tmp_path):
    """Moving the switch onto the campaign only helps if the page answers the question asked at the moment of typing.

    Measured behaviour, not invention: a box already running a suite answers `busy` to `deploy.sh`, and the hub
    files that refusal as a failed job, so the common way to waste ten minutes is asking for a second suite on a
    box that is taken.  The answer now sits beside the form: a campaign with nothing in flight says so in words
    rather than leaving an empty table to be inferred, and a campaign with a job in flight shows that job's state,
    its box and the moment a worker took it in its Activity block - the same rows the box page shows, because a
    person choosing a box is asking about the box too.

    `hub.render._elapsed_cell` went with the dashboard and `/running`, and its wording with it: a job row prints
    its submitted and claimed stamps through `_when` rather than a ticking countdown, so the old claims about "no
    timestamp" and "unreadable stamp" have nothing left to be said about.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 2)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    empty = render.campaign_page(store, ident, checklists=CHECKLISTS)
    assert "No run has been started from this campaign, so there is nothing in flight." in empty, \
        "an idle campaign is stated, not left to be inferred from an empty table"
    assert "never been asked to do anything on this box" in render.box(store, BOX), \
        "and so is an idle box, on the page about that box"

    store.create_job({"id": "job-20261230T120000Z-cosmic-settings-candidate", "host": BOX,
                      "suite": "cosmic-settings", "tests": '-k "sound"', "state": "running",
                      "created": "2026-12-30T12:00:00+0000", "claimed": "2026-12-30T12:00:04+0000",
                      "campaign": ident, "build": "candidate"})
    page = render.campaign_page(store, ident, checklists=CHECKLISTS)
    assert "job-20261230T120000Z-cosmic-settings-candidate" in page, "the in-flight job is on the campaign page"
    activity = page.split("<h2>Activity</h2>")[1].split("<details")[0]
    assert ">running<" in activity, "its state is in the Activity table, where the form's reader looks"
    assert BOX in activity, "and so is the box it is running on, which is the thing being chosen below it"
    assert "2026-12-30T12:00:04+0000" in activity, "the moment a worker took the job, not a countdown"
    assert "Start the run" in page, "and the form is still there - the state is not a wall"
    box_page = render.box(store, BOX)
    assert "Requests for this box" in box_page and "job-20261230T120000Z-cosmic-settings-candidate" in box_page, \
        "the same rows reach the page about the box"
    assert "job-20261230T120000Z-cosmic-settings-candidate" not in render.box(store, OTHER), (
        "and they reach the box that is taken, not every box: the same job listed on every box page is the job "
        "table section 3 retired, spelled differently")
    # Retired with `/start`, and no page says it now: the sentence that named this failure mode out loud - a box
    # already running a suite refuses a new deploy, so start the second suite on a different box or wait.  The
    # campaign page shows which boxes are taken but never says what happens if you pick one, and the run-request
    # form asks for a box address as free text.  Left unpinned rather than pinned to what the page does not say.


def test_the_page_that_asks_for_a_run_carries_the_reference_prose_the_form_needs(tmp_path):
    """The restart classes and the witness describe what asking for a run authorises the hub to do to a box.

    They used to sit collapsed on the dashboard, which the same reader called clutter on 2026-12-29 and unfindable
    on 2026-12-30, so they moved with the form - first to `/start`, and now to the campaign, because the campaign is
    where a person chooses the box and the side.  Two needles in the old pin were the `/start` page's own wording of
    the branch rungs and of the witness commands ("versions to show", `stat -c %Y /proc`); that prose is not printed
    anywhere now, so what is pinned is the claim it carried - that the hub witnesses a restart from the running
    unit and process rather than from a file's mtime - in the words the campaign page actually prints, plus the
    branch-source prose that moved to the page where a build is declared.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 2)
    ident = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                   suite="cosmic-settings")["id"]
    page = render.campaign_page(store, ident, checklists=CHECKLISTS)
    for needle in ("What has to restart", "restart_effect.sh", "mtime is never taken as proof", "what proves it"):
        assert needle in page, f"{needle!r} explains a step the form can trigger"
    home = render.campaigns_home(store, checklists=CHECKLISTS)
    assert "What has to restart" not in home, "and it is not on the page that only reports"
    settings = render.config_page(store, store.load_config())
    assert "apt-manage add -y popdev:" in settings, \
        "the branch-source prose travels with the page that declares a side by branch"
