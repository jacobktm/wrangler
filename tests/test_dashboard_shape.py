#!/usr/bin/env python3
"""A dashboard stays a dashboard as the store grows, and the switch is one page with one way in.

Asked on 2026-12-30, in the same breath as the run row:

    starting a run either deserves its own page with a link to it higher up so it doesn't need to be scrolled for,
    or the form needs to be above the run history and the whole checklist section needs to not be on the dashboard
    like that, it's fine at the start where we've so far only got 2 but what about when there are 20 or more?

Two rules come out of that, and both are about a shape that only breaks once the store is bigger than the lab today.
Measured, because "it's fine now" is not evidence about 20: 15 runs, 2 checklists, 5 jobs.

* **The front page caps what it lists and says what it left out.**  A page that grows with the store stops being a
  summary; a capped page that stays silent about the cut is worse, because it reads as the whole store.  The
  checklist block is not capped, it is gone: the nav bar reaches `/checklist` from every page, so a copy here would
  only ever add height.
* **Exactly one page can queue a job, and every page can reach it.**  The form went to `/start` and the nav bar
  carries the way there.  What is pinned is not "the form is on /start" - that would be re-futable by the next
  rearrangement - but the two invariants the complaint was really about: no page you are reading has a control that
  starts a run, and the way to the control is one click from everywhere, so no page requires scrolling for it.
"""
from __future__ import annotations

import json
import pathlib

from hub import campaigns, render
from hub.store import Store

BOX = "10.17.90.120"
OTHER = "10.17.91.235"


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


def _pages(store: Store) -> dict[str, str]:
    """Every page a person might be reading when they decide to start a run."""
    checklists = pathlib.Path(__file__).resolve().parents[1] / "checklists"
    campaign = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                      suite="cosmic-settings")
    return {
        "index": render.index(store, checklists=checklists),
        "campaigns": render.campaigns_home(store, checklists=checklists),
        "campaign": render.campaign_page(store, campaign["id"], checklists=checklists),
        "glossary": render.glossary_page(),
        "history": render.history(store),
        "running": render.running(store),
        "items": render.items(store),
        "jobs": render.jobs(store),
        "boxes": render.boxes(store),
        "box": render.box(store, BOX),
        "checklist": render.checklist_page(store, checklists=checklists),
        "checklist-suite": render.checklist_page(store, checklists=checklists, suite="cosmic-settings"),
        "coverage": render.coverage(store, checklists=checklists),
        "settings": render.config_page(store, store.load_config()),
        "start": render.start(store),
    }


# ---------------------------------------------------------------- a page that caps, and says so

def test_the_front_page_lists_the_newest_runs_and_names_the_rest(tmp_path):
    """15 runs in the store, 12 rows on the dashboard, and a sentence that says 3 are not shown.

    The number 15 is the whole point: at 2 runs the old page was fine, and the request was about the day it is not.
    A cap that does not announce itself is a lie by layout - the reader cannot tell "these are all the runs" from
    "these are the twelve newest".
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 15)
    html = render.index(store, checklists=pathlib.Path(__file__).resolve().parents[1] / "checklists")
    assert "Showing the newest 12 of 15 collected runs" in html, \
        "the page says how much of the store it left out"
    assert html.count('<a href="/run/') >= 12, "twelve rows are actually rendered"
    newest = store.runs()[0]["run_id"]
    oldest = store.runs()[-1]["run_id"]
    assert newest in html, "the newest run is on the front page"
    assert f'/run/{BOX}/{oldest}' not in html, \
        "and the oldest is not: the cap is real, which is what makes the sentence about it necessary"


def test_the_front_page_still_says_what_a_capped_list_cannot_settle(tmp_path):
    """The cap has to come with the way to the rest, or the summary has lost information rather than hidden it."""
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 15)
    html = render.index(store, checklists=pathlib.Path(__file__).resolve().parents[1] / "checklists")
    assert 'href="/history' in html, "the page that lists every run, filterable"
    assert "filterable on the runs page" in html


def test_the_dashboard_carries_no_copy_of_the_checklist(tmp_path):
    """Asked directly: "the checklist block just doesn't belong on the dashboard, we have a checklist link in the
    navigation menu at the top".

    Pinned here rather than only in the checklist tests because the reason is the shape of the dashboard: two
    suites fit and twenty would not, and the nav bar already reaches the page from everywhere.  The counts survive -
    a number is not a block - so this asserts the absence of the block and the presence of the numbers it replaced.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    html = render.index(store, checklists=pathlib.Path(__file__).resolve().parents[1] / "checklists")
    assert "<h2>The checklist</h2>" not in html
    assert "checklist items with a verdict" in html, "the contract is still the first number on the page"
    assert 'href=/checklist' in html


# ---------------------------------------------------------------- one switch, reachable from anywhere

def test_only_the_switch_and_a_campaign_can_start_a_run(tmp_path):
    """`action=/submit` is the control that queues a job for no campaign, and it belongs on exactly one page.

    Pinned as an absence on the pages a person reads, not as a fact about `/start`, because the arrangement may move
    again and this rule will not: a page that is both a record and a switch is how a run gets started while someone
    means to read a result.  A campaign page may also queue a run - that is what issue #1, 5.3 asks for - but only for
    itself, by posting to its own id, which is what keeps the run's side and suite from being chosen in a form.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    _runs(store, 2)
    pages = _pages(store)
    for name, markup in pages.items():
        if name == "start":
            assert "action=/submit" in markup, "the switch is on /start"
        else:
            assert "action=/submit" not in markup, f"{name} offers to start a run; one page may"
    assert 'action="/campaigns/pop-os_cosmic-settings-pr-2378/start"' in pages["campaign"], \
        "a campaign may queue a run, and the action names the campaign it is for"
    assert 'action="/campaigns/new"' in pages["campaigns"], "the campaigns home may start a campaign, not a run"


def test_every_page_carries_the_destinations_of_the_new_site(tmp_path):
    """The complaint was a scroll, so the pin is about the nav bar rather than about one page's layout.

    It used to assert that `/start` was in the nav of every page.  The hub is organized around campaigns now (issue
    #1, section 4), so what has to be one click from everywhere is the four destinations - the campaigns, the
    checklists, the boxes and the history - plus the settings.  The way to start a run is not in the nav at all: it
    is the campaign you are already looking at, and the campaign page carries that form itself.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    pages = _pages(store)
    # `/` redirects to `/campaigns` now, and `/start` is reached by URL only, so the two pages that used to carry the
    # switch link are excluded: `render.index` is a page this hub no longer routes to, and `render.start` is the
    # switch.  Every page the nav can actually land on is checked.
    served = {name: markup for name, markup in pages.items() if name not in ("index", "start")}
    for name, markup in served.items():
        for href in ("/campaigns", "/checklists", "/boxes", "/history"):
            assert f'href="{href}"' in markup, f"{name} cannot reach {href} without scrolling"
        assert 'href="/start"' not in markup, \
            f"{name}'s nav still offers the hub-wide switch, which would be a second way to start a run that no " \
            "campaign owns"


def test_the_switch_says_which_box_is_busy_before_a_job_is_queued(tmp_path):
    """Moving the form to its own page only helps if the page answers the question asked at the moment of typing.

    Measured behaviour, not invention: a box already running a suite answers `busy` to `deploy.sh` and the hub files
    that as a failed job, so the common way to waste ten minutes is starting a second suite on a busy box.  The
    page names the box and says what will happen.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    empty = render.start(store)
    assert "Nothing is in flight" in empty, "an idle lab is stated, not left to be inferred from an empty table"

    store.create_job({"id": "job-20261230T120000Z-cosmic-settings-candidate", "host": BOX,
                      "suite": "cosmic-settings", "tests": '-k "sound"', "state": "running",
                      "created": "2026-12-30T12:00:00+0000", "claimed": "2026-12-30T12:00:04+0000"})
    busy = render.start(store)
    assert BOX in busy and "already running a suite refuses a new" in busy
    assert "start a second suite on a <b>different box</b>" in busy, "the way to avoid the failed job"
    assert "action=/submit" in busy, "and the form is still there - the warning is not a wall"


def test_the_start_page_carries_the_reference_prose_the_form_needs(tmp_path):
    """The rungs, the restart classes and the witness commands describe what the box-switch tick authorises.

    They used to sit collapsed on the dashboard, which the same reader called clutter on 2026-12-29 and unfindable
    on 2026-12-30.  They are the material for the decision the form asks for, so they travel with the form.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    html = render.start(store)
    for needle in ("What has to restart", "apt-manage add -y popdev:", "versions to show", "stat -c %Y /proc"):
        assert needle in html, f"{needle!r} explains a step the form can trigger"
    index_html = render.index(store)
    for needle in ("apt-manage add -y popdev:", "What has to restart"):
        assert needle not in index_html, "and it is not on the page that only reports"
