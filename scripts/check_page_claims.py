#!/usr/bin/env python3
"""Hold the hub's pages to the sentences this project means them to carry.

A hub of verdicts fails quietly in one direction: a page stops saying something important and nobody notices,
because the page still renders and the number still appears.  Three cases from 2026-12-29 make the risk concrete -
the paragraph explaining what has to restart after an install, the branch rung list that ends with `apt-get
update`, and the jobs table's claim-stamp column.  A reviewer who never reads those three sentences can misread a
green run as a comparison of two builds.

So the claims are written down, and checked two ways:

* **offline**, by rendering the pages in-process from a fresh store and the repo's own checklists
  (`tests/test_page_claims.py`, and `scripts/check_page_claims.py` with no arguments);
* **live**, by fetching the deployed pages (`--base http://127.0.0.1:8080`, run on the hub over ssh).

Three rules keep the check honest, and all three were earned the day it was written:

1. **Every needle is text lifted out of a source file**, and `ungrounded_needles` proves that mechanically.  Needles
   written from memory invented phrases the pages never had, and a check that fails on its own invention teaches
   people to ignore checks.
2. **An incomplete fetch is a fetch failure, never a missing claim.**  The front page's last block is the submit
   form, so a curl that stops early deletes exactly the block under test; the live path refuses to judge a page
   that did not arrive with a closing `</html>`.
3. **State-dependent claims are marked live-only.**  Asserting the contents of a running lab's store in a pin would
   fail the moment the lab moves, and a check that fails for an unrelated reason is a check nobody trusts.

Usage: scripts/check_page_claims.py [--base URL] [--route NAME=PATH ...]
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: What to fetch, in the live check.  Every route here is one whose claims are copy; the deployed store's own
#: contents (a particular run's error text, a particular job's id) are deliberately not asserted, so a page like
#: `/run/<host>/<id>` is fetched only when someone adds a route for it.
#:
#: The campaign route is built from `hub.campaigns.campaign_id`, because a claim about a campaign page is a claim
#: about whatever URL a campaign actually lives at: a hand-written id here would silently start pointing at the
#: "campaign not found" page the day the naming changed, and every claim would then be checked against a page whose
#: whole content is an apology.
from hub import campaigns as _campaigns

ROUTES: dict[str, str] = {
    "campaigns": "/campaigns",
    "campaign": f"/campaigns/{_campaigns.campaign_id('pop-os/cosmic-settings', 'pr-2378')}",
    "glossary": "/glossary",
    "coverage": "/coverage",
    "history": "/history",
    "running": "/running",
    "start": "/start",
    "items": "/items",
    "jobs": "/jobs",
    "settings": "/settings",
    "boxsettings": "/settings?host=10.17.90.120",
    "checklist": "/checklist",
    "checklist-suite": "/checklist/cosmic-settings",
    "item24": "/checklist/cosmic-settings/24",
    "item23": "/checklist/system76-power/23",
    "noitem": "/checklist/system76-power/999",
    # The QA export: the release-call screen, and one suite's marked checklist.  Its copy is the part worth
    # holding - the sentences that explain what an empty box means, and what the two build columns name.
    "export": "/export",
    "export-suite": "/export/cosmic-settings",
    "box": "/box/10.17.90.120",
    "boxes": "/boxes",
    "compare": "/compare",
}

#: Copy this project owns: it must be on these pages whether the store is empty or full, so it is checkable
#: offline as well as live.  `source` is the file the sentence is written in, and the pins require the needle (or
#: its `stem`, for text assembled at render time) to appear there verbatim - a needle nobody can find in the
#: source is an invented needle, and invented needles are how a check starts lying.
STATIC_CLAIMS: list[dict[str, Any]] = [
    # Asked on 2026-12-30: a control that needs scrolling for is a control people stop using.  The word moved out of
    # the nav bar when the hub was reorganized around campaigns (issue #1, section 4): the nav now carries the four
    # destinations and the settings, and the way to start a run is the campaign you are looking at.  What is claimed
    # here is the nav's own vocabulary on every served page, which is what keeps a reader oriented.
    {"needle": "Campaigns", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "Checklists", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "Boxes", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "History", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    # The front door states the two numbers a reviewer acts on, and says what the other classes are without
    # reproducing them - the shape section 7 asked for.
    {"needle": "proven / regression", "routes": ("campaigns",), "source": "hub/render.py"},
    {"needle": "Latest campaign", "routes": ("campaigns",), "source": "hub/render.py"},
    # A campaign page states both sides, and offers its own export and its own run, in one click each.
    {"needle": "The two sides", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Copy the marked checklist", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Start a run from this campaign", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Every checkbox", "routes": ("campaign",), "source": "hub/render.py"},
    # The manual half of a campaign page (acceptance criterion 4).  Claimed here because the section is the only place
    # a person learns which lines are theirs, what the hub watches while they check them, and why a side cannot hold a
    # session yet - and all three sentences are copy, so the offline render can check them.
    {"needle": "Manual checkboxes", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "captured while it is checked", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "no run on that side yet", "routes": ("campaign",), "source": "hub/manual.py"},
    # The glossary is one page, and the footer of every page points at it: a word a reader can look up is the
    # difference between a status vocabulary and a set of coloured blobs.
    {"needle": "what each status word means", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "no verdict", "routes": ("glossary",), "source": "hub/vocabulary.py"},
    {"needle": "no verdict recorded", "routes": ("checklist-suite",), "source": "hub/render.py"},
    # The run table's honest absences, on the page that lists runs.
    {"needle": "no bundle collected, so no item was counted", "routes": ("history",),
     "source": "hub/render.py"},
    # The switch: one page, with the reference prose that belongs with the decision it asks for.  It left the nav bar
    # when the hub was reorganized around campaigns (issue #1, section 4 and 8): a run is started from the campaign
    # it belongs to, and `/start` stays for starting one outside a campaign.
    {"needle": "Start a run", "routes": ("start",), "source": "hub/render.py"},
    # the restart prose: what has to restart, what proves it, and what class the unmeasured fall into.  It used to
    # sit collapsed on the dashboard, which the request of 2026-12-29 called clutter and 2026-12-30 called
    # unfindable; it is now on the page where the box-switch tick is offered, and still claimed.
    {"needle": "What has to restart", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "ships no systemd unit", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "stat -c %Y /proc", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "what the hub will do to this box", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "apt-manage add -y popdev:", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "versions to show", "routes": ("start",), "source": "hub/render.py"},
    {"needle": "how it checks it", "routes": ("checklist-suite",), "source": "hub/render.py"},
    {"needle": "One row per checklist", "routes": ("checklist",), "source": "hub/render.py"},
    {"needle": "What our test does", "routes": ("item24",), "source": "hub/render.py"},
    {"needle": "Verdicts the harness recorded for it", "routes": ("item24",), "source": "hub/render.py"},
    {"needle": "No item 999", "routes": ("noitem",), "source": "hub/render.py", "stem": "No item "},
    # The jobs table's own column headers.  They are claimed against `/jobs` only: `/history` used to carry a copy
    # of the jobs table and no longer does, which is the change that made these two claims fail rather than a
    # sentence being dropped - `/history` has its own headers, asserted below.
    {"needle": "when, what, which build", "routes": ("jobs",), "source": "hub/render.py"},
    {"needle": "started (claimed)", "routes": ("jobs",), "source": "hub/render.py"},
    {"needle": "verdicts counted by the harness", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "build the box reported", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "no commit tail in this version", "routes": ("history",), "source": "hub/render.py",
     "note": "the sentence for a version string that carries no commit: the commit was not checked, and the row "
             "says so rather than showing a shorter guess"},
    {"needle": "model not recorded", "routes": ("history",), "source": "hub/render.py",
     "note": "a box the hub has never asked shows its address and says the model is unknown; an address is never "
             "presented as a machine type"},
    {"needle": "/sys/class/dmi/id/product_version", "routes": ("boxes",), "source": "hub/store.py",
     "note": "where a machine label comes from, stated on the page that shows machine labels"},
    # Section 5.1's one form.  The copy about the password is the user's consent and the hub's promise, so it is
    # claimed on the page that asks for it: a form that stopped saying what it does with a password is a defect.
    {"needle": "Add a box", "routes": ("boxes",), "source": "hub/render.py"},
    {"needle": "the password is discarded", "routes": ("boxes",), "source": "hub/render.py",
     "stem": "the password is ",
     "note": "the sentence is wrapped across two literals in `_box_add_form`; the page carries it whole"},
    {"needle": "authorized_keys", "routes": ("boxes",), "source": "hub/render.py",
     "note": "where the hub's key ends up, said out loud next to the field that asks for a password"},
    {"needle": "boxes configured", "routes": ("boxes",), "source": "hub/render.py",
     "note": "section 5.1.4: the page counts configured boxes, not only reporting ones, or a broken box is hidden"},
    # Criterion 5's page: any two runs of one checklist, and the page that asks says what a comparison requires
    # before it will make one.
    {"needle": "A comparison is two runs of", "routes": ("compare",), "source": "hub/render.py"},
    {"needle": "Compare two runs checkbox by checkbox", "routes": ("history",), "source": "hub/render.py",
     "note": "the way into the ad hoc comparison is the page that lists runs"},
    {"needle": "A row is a run", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "Nothing is in flight", "routes": ("running",), "source": "hub/render.py"},
    # The sentence is wrapped across two string literals in render.py, so the grounding probe is the first half and
    # the page still gets the whole sentence checked.
    {"needle": "a suite someone started by hand on a box is invisible here", "routes": ("running",),
     "source": "hub/render.py", "stem": "a suite someone started by hand on a box is"},
    {"needle": "Other questions have their own page", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "does not name a build the Settings page never promised", "routes": ("jobs",),
     "source": "hub/render.py"},
    {"needle": "Builds under test (A/B)", "routes": ("settings",), "source": "hub/render.py"},
    {"needle": "candidate cosmic-settings branch", "routes": ("settings", "boxsettings"),
     "source": "hub/config.py"},
    {"needle": "baseline cosmic-settings branch", "routes": ("settings", "boxsettings"),
     "source": "hub/config.py"},
    {"needle": "The builds this box is expected to run", "routes": ("boxsettings",), "source": "hub/render.py"},
    # The QA export's own sentences: what the counts mean, what an empty box means, and what the build columns name.
    # These are the sentences a release decision is made on, so they are the ones least allowed to go quiet.
    {"needle": "checkboxes are proven on this pair", "routes": ("export-suite",), "source": "hub/render.py"},
    {"needle": "An empty box always says why", "routes": ("export-suite",), "source": "hub/render.py"},
    {"needle": "A parent line is marked from its sub-items, and the", "routes": ("export-suite",),
     "source": "hub/render.py"},
    {"needle": "carries no build attribution", "routes": ("export-suite",), "source": "hub/render.py"},
    {"needle": "uses absolute links, because a pull request is not", "routes": ("export-suite",),
     "source": "hub/render.py"},
    {"needle": "version the box reported", "routes": ("export",), "source": "hub/render.py"},
    # Wrapped across two string literals in render.py, so the probe is the first part and the page gets the whole
    # sentence checked.
    {"needle": "an unchecked box is not necessarily a failure", "routes": ("export",), "source": "hub/render.py",
     "stem": "an unchecked box is not necessarily a"},
    # Where the retired pages' content now lives (section 8): the sentences have to be on the pages that received
    # them, or the migration is a deletion wearing a migration's clothes.
    {"needle": "Manual entries recorded outside a campaign", "routes": ("history",), "source": "hub/render.py",
     "note": "legacy manual entries stay readable in history, marked unattributed"},
    {"needle": "never counts them toward proven", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "Requests for this box", "routes": ("box",), "source": "hub/render.py",
     "note": "the jobs page's rows live on the box they were run on"},
    {"needle": "Files the boxes fetch", "routes": ("settings",), "source": "hub/render.py",
     "note": "the resource list moved under the page that sets the base URL it names"},
]

#: Copy this project owns, but on a page whose content depends on what the store knows about a machine.  Checked
#: offline, where the fixture store has a defined shape, and never live: the deployed 10.17.90.120 has been asked
#: how it is provisioned, so its page carries the box's answer rather than the "not asked" sentence.  Measured
#: 2026-12-29, when this claim was first put in the live table and correctly failed there.
OFFLINE_ONLY_CLAIMS: list[dict[str, Any]] = [
    {"needle": "Not asked yet.", "routes": ("box",), "source": "hub/render.py",
     "note": "the freshness rule's honest answer for a box the hub has never asked"},
    # The front door's `no campaign claimed` banner is deliberately NOT here.  It is true only while some run is in
    # flight, and the shared store that makes the `running` page's copy checkable is a store with nothing in flight;
    # seeding a live job to satisfy this one would break those.  It is pinned instead in
    # tests/test_hub_campaign_flow.py, against a store built to have exactly one unclaimed run.
]

#: Copy that must NOT appear on a page.  Item ids and harness vocabulary belong on item pages; a job id belongs on
#: the campaign's own activity table or on `/jobs`.  A **run** id is deliberately on the front door's campaign rows:
#: it is the citation for the proof.
STATIC_ABSENT: list[dict[str, str]] = [
    {"needle": "sound.balance", "route": "campaigns", "why": "an item id, which belongs on the item's page"},
    {"needle": "added.sound_apps_streams_visible", "route": "campaigns", "why": "the harness's join key"},
    {"needle": "cosmic_apps_audio_tab", "route": "campaigns", "why": "a driver's internal name"},
    {"needle": "added.sound_amplification_switch", "route": "campaigns", "why": "the harness's join key"},
    {"needle": "job-2026", "route": "campaigns", "why": "a job id, which belongs on the campaign that started it"},
    # The campaign route has to resolve to a campaign.  Without this, a mismatch between how a campaign is named and
    # the URL in ROUTES would turn every claim about the campaign page into a check of the "not found" page, which is
    # a page that says almost nothing and therefore satisfies almost no claim loudly.
    {"needle": "campaign not found", "route": "campaign", "why": "the route is built from the campaign's own id"},
    {"needle": "how it checks it", "route": "campaigns",
     "why": "the checkbox-by-checkbox rundown, which belongs on /checklists/<suite>"},
    {"needle": "how it checks it", "route": "checklist",
     "why": "/checklists is the list of checklists; the lines are one click away"},
    # A block that left the front door has to be pinned as gone, or the next person who thinks a front door wants a
    # checklist puts it back and nothing complains.
    {"needle": "<h2>The checklist</h2>", "route": "campaigns",
     "why": "the checklist is not a block on the front door: the nav bar links the page from everywhere, and a copy "
            "here would grow with the tree"},
    # Where a run may be started from (issue #1, 5.3 and 11.1): a campaign queues a run for one of its own sides, and
    # `/start` queues one that belongs to no campaign.  No other page is a switch, and the rule has to be pinned on
    # the pages that are records - or a form reappears somewhere a person clicks by accident.
    {"needle": "action=/submit", "route": "campaigns",
     "why": "the campaigns home lists campaigns; a run is started from the campaign it belongs to"},
    {"needle": "action=/submit", "route": "campaign",
     "why": "a campaign's own form posts to that campaign, so a hub-wide switch form here would be a second way to "
            "queue a run that no campaign owns"},
    {"needle": "action=/submit", "route": "history",
     "why": "/history is the record, not the switch"},
    # The legacy manual entry under history is readable history, not an input surface: a verdict form there would
    # invite new observations that carry no build attribution, which is exactly what section 8 says must not grow.
    {"needle": 'name="verdict:', "route": "history",
     "why": "recording what a person saw happens in a session attached to a campaign side, where the attribution "
            "comes from the run"},
    # The compare page asks before it answers.  Rendering counts for a pair nobody named would be the hub answering
    # a question that was not asked, which is the defect class this whole page exists to avoid.
    {"needle": "checkboxes have a comparison that is an answer", "route": "compare",
     "why": "no pair has been named, so there is nothing to count"},
    {"needle": "action=/submit", "route": "checklist-suite",
     "why": "a checkbox page explains a claim; the decision to measure it is made on a campaign"},
    # The export cites the checklist at the page a person can read, not the endpoint a script fetched, and its
    # index stays in the reader's vocabulary: suites and builds, not the harness's join keys.
    {"needle": "raw.githubusercontent.com", "route": "export-suite",
     "why": "the fetch URL; a reader gets the blob page with line numbers and history"},
    {"needle": "bluetooth.pairing", "route": "export", "why": "an item id, which belongs on a line or an item page"},
    # A manual session hangs off a measured run (issue #1, 5.4.3), so a campaign with nothing measured on either side
    # has nothing for a session's verdicts to belong to.  The page explains that; it must not also offer the button,
    # which would be a control that cannot work - the class of defect this hub keeps finding in itself.
    {"needle": "Start a manual session for this side", "route": "campaign",
     "why": "this campaign has no run on either side, so no run exists for a session to carry its verdicts on"},
]

#: What the deployed store happens to make true today.  Checked live only, and never offline, because a pin that
#: asserts the contents of a running lab's store would fail the moment the lab moves.
LIVE_ONLY_CLAIMS: list[dict[str, Any]] = [
    {"needle": "no-version-declared", "routes": ("jobs",), "source": "hub/builds.py",
     "note": "a side nobody has declared a version for"},
    {"needle": "Pointing the machine at NVIDIA graphics from Integrated", "routes": ("item23",),
     "source": "checklists/decisions.json", "note": "the manifest's own words for item 23"},
]
LIVE_ONLY_ABSENT: list[dict[str, str]] = []


def check_pages(pages: dict[str, str], *, claims: list[dict[str, Any]],
                absent: list[dict[str, str]]) -> list[str]:
    """The table, applied to whatever pages were supplied.

    A route in the table that was not supplied is reported rather than skipped: a claim quietly dropped because a
    page was never rendered is the same silence this check exists to end.
    """
    problems: list[str] = []
    for claim in claims:
        for route in claim["routes"]:
            if route not in pages:
                problems.append(f"{route}: not rendered, so the claim {claim['needle']!r} was never checked")
                continue
            if claim["needle"] not in pages[route]:
                problems.append(f"{route}: does not say {claim['needle']!r}")
    for entry in absent:
        if entry["route"] in pages and entry["needle"] in pages[entry["route"]]:
            problems.append(f"{entry['route']}: says {entry['needle']!r}, which belongs elsewhere "
                            f"({entry['why']})")
    return problems


def ungrounded_needles(claims: list[dict[str, Any]]) -> list[str]:
    """Needles that cannot be found in the file they claim to come from.

    The failure this prevents is the one this project refuses everywhere else: a check written against an
    imagined output.  Every needle here was copied off a page, and a copied sentence that no source file contains
    has usually been retyped from memory - which is how a check starts failing for no reason, and how checks get
    ignored.
    """
    missing: list[str] = []
    for claim in claims:
        path = ROOT / claim["source"]
        if not path.is_file():
            missing.append(f"{claim['needle']!r} claims to come from {claim['source']}, which is not a file")
            continue
        probe = claim.get("stem") or claim["needle"]
        if probe not in path.read_text(encoding="utf-8"):
            missing.append(f"{claim['needle']!r} claims to come from {claim['source']}, which does not contain "
                           f"{probe!r}")
    return missing


def offline_pages() -> dict[str, str]:
    """Render the checkable pages from a fresh store and the repo's own checklists.

    The store is otherwise empty: the sentences this table asserts are copy, not state, and a store full of
    fixture runs would make a claim pass for a reason unrelated to the sentence being checked.  Two things are
    seeded on purpose:

    * two finished job records, because the jobs table's header - "job: when, what, which build", "started (claimed)" -
      exists only when there is a table, so a claim about a column header needs a row.  One carries a version in
      its id and the other carries `no-version-declared`, the label the hub writes instead of inventing a build;
    * one job in flight with no campaign, because the front door's `no campaign claimed` banner is a claim about a
      state, and checking it against a quiet store would check nothing;
    * one campaign with no runs measured on either side, which is the state a campaign starts in and the state whose
      copy ("no comparison yet") is the easiest to lose by accident.
    """
    from hub import render
    from hub.store import Store

    store = Store(Path(tempfile.mkdtemp(prefix="hub-claims-")) / "store")
    store.create_job({"id": "job-20261229T175422Z-cosmic-settings-candidate-1.12.0-93fdf5e",
                      "host": "10.17.90.120", "suite": "cosmic-settings", "tests": '-k "sound"',
                      "state": "done", "created": "2026-12-29T17:54:22+0000",
                      "claimed": "2026-12-29T17:55:01+0000", "build": "candidate"})
    store.create_job({"id": "job-20261229T180000Z-system76-power-baseline-no-version-declared",
                      "host": "10.17.91.235", "suite": "system76-power", "tests": '-k "power"',
                      "state": "done", "created": "2026-12-29T18:00:00+0000",
                      "claimed": "2026-12-29T18:00:04+0000", "build": "baseline"})
    # A collected run, because the dashboard's subject is runs and the claims below are about its table: the start
    # cell, the job window, and the two count columns.  The stamps match the shape the deployed store writes -
    # `started`/`finished` in meta, and a manifest whose only timestamp is `created`.
    store.save_run("10.17.90.120", "20261229T175933Z-5f1883",
                   {"host": "10.17.90.120", "run_id": "20261229T175933Z-5f1883", "suite": "cosmic-settings",
                    "selection": '-k "time_format or sound_applications"', "run_status": "passed",
                    "started": "2026-12-29T17:54:33+0000", "finished": "2026-12-29T18:05:43+0000",
                    "summary": {"passed": 9, "failed": 0, "error": 0, "skipped": 0, "deselected": 808}})
    bundle = store.run_dir("10.17.90.120", "20261229T175933Z-5f1883") / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps(
        {"run_id": "20261229T175933Z-5f1883", "created": "2026-12-29T17:59:33.930115Z", "status": "passed",
         "summary": {"passed": 9, "failed": 0, "error": 0, "skipped": 0, "not_run": 0, "deselected": 808},
         "tests": [{"id": f"sound.item{number}", "status": "passed" if number < 8 else "skipped",
                    "summary": "measured from machine state", "evidence": []} for number in range(9)]}),
        encoding="utf-8")
    # A run whose bundle never arrived, which the deployed store also holds: its row must say there are no counts
    # rather than show zeros.
    store.save_run("10.17.91.235", "20261229T150657Z-9c0ffee",
                   {"host": "10.17.91.235", "run_id": "20261229T150657Z-9c0ffee", "suite": "system76-power",
                    "selection": '-k "power"', "started": "2026-12-29T15:06:57+0000", "run_status": "unknown"})
    # A build block and a machine block on the first run, because the run table now leads with both and its two
    # honest absences ("no commit tail in this version", "model not recorded") have to be checkable offline.  The
    # version here deliberately carries no commit: seeding one would make the sentence about a missing commit
    # untestable, and the second run deliberately has neither block, which is the state of every run collected
    # before the hub started asking.
    first = store.read_meta("10.17.90.120", "20261229T175933Z-5f1883")
    first["build"] = {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
                      "expected": {"version": "1.12.0~1798469446~26.04"},
                      "found": {"cosmic-settings": {"installed": "1.12.0~1798469446~26.04", "commit": ""}}}
    first["machine"] = {"model": "bonw16", "product": "Bonobo WS", "vendor": "System76",
                        "hostname": "pop-os", "os": "Pop!_OS 24.04 LTS noble"}
    store.save_run("10.17.90.120", "20261229T175933Z-5f1883", first)
    checklists = ROOT / "checklists"
    # A campaign, because the campaigns pages are the hub's front door now and a claim about them has to be checked
    # against a campaign that exists.  Named by `hub.campaigns`, and the route below is built from the same id, so a
    # change to how a campaign is named cannot silently turn the claim into a check of a "not found" page.
    from hub import campaigns as campaign_records

    fixture_campaign = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                                    suite="cosmic-settings", created="2026-12-29T17:40:00+0000")
    # A legacy manual entry and a finished job for the first box, because the history page's manual-entry section,
    # the box page's request rows and the settings page's resource list are all conditional on the store holding
    # one.  A claim about a section the offline fixture never fills would be checked against an absence.
    store.create_manual({"id": "man-20261228-scroll", "box": "10.17.90.120", "operator": "jacob",
                         "state": "closed",
                         "items": [{"item": "touchpad.two_finger_scroll", "verdict": "passed",
                                    "note": "as expected"}]})
    store.create_job({"id": "job-20261229T150657Z-cosmic-settings-candidate-1.12.0-93fdf5e",
                      "host": "10.17.90.120", "suite": "cosmic-settings", "state": "done"})
    (store.resource_dir() / "probe-noise-a.mp3").write_bytes(b"offline probe audio")
    document = store.load_config()
    # A declared pair, because the export's build columns and its count claims only exist when the hub has been
    # told what the two sides are; without this the page renders its "not declared" sentence and the claims below
    # would be checked against an absence.
    store.save_config({"defaults": {"targets": {
        "cosmic-settings": {
            "baseline": {"package": "cosmic-settings", "version": "1.12.0~1798041764~26.04~93fdf5e"},
            "candidate": {"package": "cosmic-settings", "version": "1.12.0~1798469446~26.04~081599f",
                          "branch": "testing-cosmic-settings-pr2378"}}}}})
    return {
        "campaigns": render.campaigns_home(store, checklists=checklists),
        "campaign": render.campaign_page(store, fixture_campaign["id"], checklists=checklists),
        "glossary": render.glossary_page(),
        "running": render.running(store),
        "history": render.history(store),
        "jobs": render.jobs(store),
        "settings": render.config_page(store, store.load_config()),
        "boxsettings": render.config_page(store, store.load_config(), editing="10.17.90.120"),
        # `/coverage` and `/items` were in the route table but never rendered offline, so a claim about them was
        # silently unchecked ("not rendered, so the claim was never checked").  The nav-bar claim below covers every
        # page, which is only honest if every page in the table is actually rendered.
        "coverage": render.coverage(store, checklists=checklists),
        "items": render.items(store),
        "checklist": render.checklist_page(store, checklists=checklists),
        "checklist-suite": render.checklist_page(store, checklists=checklists, suite="cosmic-settings"),
        "item24": render.checklist_item(store, "cosmic-settings", "24", checklists=checklists),
        "item23": render.checklist_item(store, "system76-power", "23", checklists=checklists),
        "noitem": render.checklist_item(store, "system76-power", "999", checklists=checklists),
        "export": render.export_index(store, checklists=checklists),
        "export-suite": render.export_page(store, "cosmic-settings", checklists=checklists),
        "box": render.box(store, "10.17.90.120"),
        "boxes": render.boxes(store, checklists=checklists),
        "compare": render.compare_page(store, checklists=checklists),
        "start": render.start(store),
    }


def live_pages(base: str, routes: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Fetch each route, and refuse to report anything about a page that arrived incomplete."""
    pages: dict[str, str] = {}
    problems: list[str] = []
    for name, path in routes.items():
        url = base.rstrip("/") + path
        try:
            with urllib.request.urlopen(url, timeout=25) as response:  # noqa: S310 - a lab hub on a private net
                body = response.read().decode("utf-8", "replace")
        except Exception as error:                            # noqa: BLE001 - reported as a fetch failure
            problems.append(f"{name}: could not fetch {url}: {error}")
            continue
        if not re.search(r"</html>\s*$", body):
            problems.append(f"{name}: {url} arrived without a closing </html> - a truncated fetch would turn into "
                            "a false claim failure, so this page is not judged")
            continue
        pages[name] = body
    return pages, problems


def main(argv: list[str]) -> int:
    base = ""
    routes = dict(ROUTES)
    arguments = iter(argv[1:])
    for argument in arguments:
        if argument == "--base":
            base = next(arguments, "")
        elif argument == "--route":
            name, _, path = next(arguments, "").partition("=")
            if not name or not path:
                print("--route wants NAME=PATH")
                return 2
            routes[name] = path
        else:
            print(f"unrecognised argument: {argument}")
            return 2

    problems = ungrounded_needles(STATIC_CLAIMS + OFFLINE_ONLY_CLAIMS + LIVE_ONLY_CLAIMS)
    for problem in problems:
        print(f"  UNGROUNDED {problem}")

    pages = offline_pages()
    offline_problems = check_pages(pages, claims=STATIC_CLAIMS + OFFLINE_ONLY_CLAIMS, absent=STATIC_ABSENT)
    print(f"offline: {len(pages)} page(s) rendered, {len(STATIC_CLAIMS + OFFLINE_ONLY_CLAIMS)} claim(s), "
          f"{len(STATIC_ABSENT)} absence(s)")
    for problem in offline_problems:
        print(f"  OFFLINE {problem}")
    problems += offline_problems

    if base:
        pages, fetch_problems = live_pages(base, routes)
        print(f"live: {len(pages)}/{len(routes)} page(s) arrived complete from {base}")
        for problem in fetch_problems:
            print(f"  FETCH {problem}")
        problems += fetch_problems
        live_problems = check_pages(pages, claims=STATIC_CLAIMS + LIVE_ONLY_CLAIMS,
                                    absent=STATIC_ABSENT + LIVE_ONLY_ABSENT)
        for problem in live_problems:
            print(f"  LIVE {problem}")
        problems += [problem for problem in live_problems if problem not in offline_problems]
    else:
        print(f"live-only claims not checked (pass --base URL): {len(LIVE_ONLY_CLAIMS)}")

    if problems:
        print(f"page claims: {len(problems)} problem(s)")
        return 1
    print("page claims: every claimed sentence is on its page, and nothing moved that should not have")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
