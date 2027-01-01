#!/usr/bin/env python3
"""Hold the hub's pages to the sentences this project means them to carry.

A hub of verdicts fails quietly in one direction: a page stops saying something important and nobody notices,
because the page still renders and the number still appears.  Three cases from 2026-12-29 make the risk concrete -
the paragraph explaining what has to restart after an install, the branch rung list that ends with `apt-get
update`, and the job table's claim-stamp column.  A reviewer who never reads those three sentences can misread a
green run as a comparison of two builds.

So the claims are written down, and checked two ways:

* **offline**, by rendering the pages in-process from a fresh store and the repo's own checklists
  (`tests/test_page_claims.py`, and `scripts/check_page_claims.py` with no arguments);
* **live**, by fetching the deployed pages (`--base http://127.0.0.1:8080`, run on the hub over ssh).

Three rules keep the check honest, and all three were earned the day it was written:

1. **Every needle is text lifted out of a source file**, and `ungrounded_needles` proves that mechanically.  Needles
   written from memory invented phrases the pages never had, and a check that fails on its own invention teaches
   people to ignore checks.  For a sentence assembled at render time out of a data structure, the source is the
   module that holds the data - the restart prose's "why" column, for example, is quoted from `hub/restarts.py`.
2. **An incomplete fetch is a fetch failure, never a missing claim.**  The live path refuses to judge a page that
   did not arrive with a closing `</html>`.
3. **State-dependent claims are marked offline-only.**  Asserting the contents of a running lab's store in a pin
   would fail the moment the lab moves, and a check that fails for an unrelated reason is a check nobody trusts.

Section 8 of issue #1 retired the dashboard, coverage, items, start, running, jobs, manual-list and export pages.
Their sentences are not all still being said, and this table says which of them are: each one is claimed against the
page that received it (the campaign page, the checklist pages, the settings page, the history page, a box page, one
run's page, and one legacy manual entry), and the ones nobody says any more are recorded here as dropped, with the
reason.  The QA export is markdown rather than a page now - `/run/<box>/<run>/checklist.md` and
`/campaigns/<campaign>/checklist.md` - so its sentences are held by `tests/test_qareport.py` and
`tests/test_campaign_export.py`, not here: an HTML page check cannot assert a markdown document.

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

#: What to fetch, in the live check.  Every route here is one whose claims are copy, and every route here is a page
#: the deployed hub serves at a fixed address: the campaign route is built from `hub.campaigns.campaign_id`, because
#: a claim about a campaign page is a claim about whatever URL a campaign actually lives at, and a hand-written id
#: would silently start pointing at the "campaign not found" page the day the naming changed.
#:
#: Two pages this check renders offline are deliberately **not** in this table: one run's page and one legacy manual
#: entry.  Both are addressed by store state - a run id, an entry id - and an id invented here would be fetched from
#: a live hub that has never heard of it, turning a fetch failure into a fake claim failure.  Their claims therefore
#: live in `OFFLINE_ONLY_CLAIMS`, where they are checked against the fixture store that defines them and never live.
from hub import campaigns as _campaigns

ROUTES: dict[str, str] = {
    "campaigns": "/campaigns",
    "campaign": f"/campaigns/{_campaigns.campaign_id('pop-os/cosmic-settings', 'pr-2378')}",
    "glossary": "/glossary",
    "history": "/history",
    "settings": "/settings",
    "boxsettings": "/settings?host=10.17.90.120",
    "checklist": "/checklists",
    "checklist-suite": "/checklists/cosmic-settings",
    "item24": "/checklists/cosmic-settings/24",
    "item23": "/checklists/system76-power/23",
    "noitem": "/checklists/system76-power/999",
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
    # here is the nav's own vocabulary on every served page, which is what keeps a reader oriented - and every label
    # matches its URL, which is criterion 8's first half.
    {"needle": "Campaigns", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "Checklists", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "Boxes", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "History", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    {"needle": "Settings", "routes": tuple(ROUTES), "source": "hub/theme.py"},
    # The front door states the two numbers a reviewer acts on, and says what the other classes are without
    # reproducing them - the shape section 7 asked for.
    {"needle": "proven / regression", "routes": ("campaigns",), "source": "hub/render.py"},
    {"needle": "Latest campaign", "routes": ("campaigns",), "source": "hub/render.py"},
    # A campaign page states both sides, and offers its own export and its own run, in one click each.  The export
    # claim is the HTML half of criterion 7: the button that reaches the markdown a reviewer pastes.
    {"needle": "The two sides", "routes": ("campaign",), "source": "hub/render.py"},
    # Section 8 retired `/start` and `/running`, and what they carried moved with them rather than going quiet: the
    # tick that asks for a campaign's other side on the same box, and the sentence saying what an empty in-flight list
    # cannot mean.  A retired page takes its controls with it unless someone pins the new home.
    {"needle": "then the other side, on this same", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Only work this hub was asked for appears here", "routes": ("campaign", "box"),
     "source": "hub/render.py"},
    {"needle": "Copy the marked checklist", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Start a run from this campaign", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Every checkbox", "routes": ("campaign",), "source": "hub/render.py"},
    # The restart prose, which used to be on `/start` and moved with the run-request form into the campaign's own
    # start-a-run block (`render._restart_note`).  Section 8 folded asking for a run into the campaign, and this is
    # the proof the prose came with the form rather than being dropped: the class, the witness and the "why" column
    # all come out of `hub/restarts.py`, which was measured on the lab boxes.
    {"needle": "What has to restart", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "Installing a build and measuring it are two events", "routes": ("campaign",),
     "source": "hub/render.py"},
    {"needle": "a file mtime is never taken as proof", "routes": ("campaign",), "source": "hub/render.py"},
    {"needle": "ships no systemd unit", "routes": ("campaign",), "source": "hub/restarts.py",
     "note": "the table's why column quotes the measurement, so the source is the module holding it"},
    # The branch rungs, which also left `/start`: the hub's own copy of "add the branch, then read the lists, or the
    # branch looks empty" is on the block that declares a side as a branch - Settings, and a box's own settings.
    {"needle": "apt-manage add -y popdev:", "routes": ("settings", "boxsettings"), "source": "hub/render.py"},
    {"needle": "the hub never installs a number it made up", "routes": ("settings", "boxsettings"),
     "source": "hub/render.py",
     "note": "the sentence that closes the branch paragraph: a branch version is read from the box"},
    # Acceptance criterion 11's promise, claimed because it is the whole point of the create form and the easiest part
    # of it to lose: a person names a branch and points at a box, and no control on the form takes a version.  The
    # sentence is on the campaign page too, because that page embeds the same form.
    {"needle": "You type no version anywhere on this form", "routes": ("campaigns",),
     "source": "hub/render.py"},
    {"needle": "The release decides which package lists the hub reads", "routes": ("campaigns",),
     "source": "hub/render.py",
     "note": "why the form asks for a box rather than a release: the two archives are chosen by the release the box runs"},
    # Criterion 11's far end: the add-a-box form promises what the campaign form then depends on.  Claimed on `/boxes`
    # because the form is unconditional there, and because a box the hub never asked is the one state where the
    # campaign form's release field cannot be answered.
    {"needle": "not written to the store", "routes": ("boxes",), "source": "hub/render.py",
     "note": "what happens to the password the form asks for - the answer has to be on the page that asks"},
    {"needle": "no campaign can promise a version to", "routes": ("boxes",), "source": "hub/render.py"},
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
    # A campaign page, a run page and both exports print a run's build answer (`matched`, `mismatched`, and three kinds
    # of not-knowing).  Those words are not in the status vocabulary, so the glossary has to define them somewhere the
    # reader can find, and say why they are kept out of the badges.
    {"needle": "What the hub can say about a run's build", "routes": ("glossary",), "source": "hub/render.py"},
    {"needle": "not verdicts and never appear in a badge", "routes": ("glossary",), "source": "hub/render.py"},
    # Criterion 6's second half is a definition, so it belongs on the page that defines words: the campaign counts say
    # what they counted, and this is where a reader learns that a sub-item is not a second claim.
    {"needle": "A count counts claims, not fragments", "routes": ("glossary",), "source": "hub/render.py",
     "note": "the fixture campaigns' checklist has no nesting, so the sub-item sentence is not on their counts lines; "
             "the checklist that does nest is pinned in tests/test_hub_vocabulary.py instead"},
    # A box state the store can genuinely be in, added for the migration in issue #5: the hub has a row for a machine
    # and has asked it nothing since.  Criterion 9 makes this page the only place a state word is explained, so a new
    # state has to be defined here or it is not allowed to exist.
    {"needle": "not checked", "routes": ("glossary",), "source": "hub/vocabulary.py",
     "note": "the box state a migrated row carries; `tests/test_box_migration.py` pins that the glossary defines it"},
    # Coverage (the retired `/coverage` page) split in two: the decisions and the per-checkbox states are on the
    # checklist pages, and the pair matrix is the campaign comparison above.  This is the half that says an item with
    # a test and no reading is neither a pass nor a failure.
    {"needle": "no verdict recorded", "routes": ("checklist-suite",), "source": "hub/render.py"},
    {"needle": "how it checks it", "routes": ("checklist-suite",), "source": "hub/render.py"},
    # Issue #2 wired the A/B tallies onto this page, and criterion 9's rule applies to the sentence that came with
    # them: a count printed on a page has to be a claim the page can back up, and this one can be confused with a
    # campaign's count.  So the claim here is both halves - the count, and the sentence that says what it counts.
    {"needle": "where this store has measured them", "routes": ("checklist-suite",), "source": "hub/render.py",
     "note": "checkboxes measured on both builds / one side / neither, computed by `hub/checklist.counts` and printed "
             "by `hub/render._sides_sentence`; `tests/test_hub_checklist.py` pins the arithmetic"},
    {"needle": "not the claims of a campaign comparison", "routes": ("checklist-suite",), "source": "hub/render.py",
     "note": "the unit of a checklist count is a checkbox line, not a campaign claim - criterion 6's distinction, "
             "said on the page that could otherwise be misread"},
    {"needle": "One row per checklist", "routes": ("checklist",), "source": "hub/render.py"},
    # What a `/checklists/<suite>/<n>` page adds over the listing: the added test's own description, and the table of
    # verdicts recorded for the ids that checkbox is settled by.
    {"needle": "What our test does", "routes": ("item24",), "source": "hub/render.py"},
    {"needle": "Verdicts the harness recorded for it", "routes": ("item24",), "source": "hub/render.py"},
    {"needle": "No item 999", "routes": ("noitem",), "source": "hub/render.py", "stem": "No item "},
    # The run table's own headers and honest absences, on the page that lists runs.  `/history` used to carry a copy
    # of the jobs table and no longer does, so the job headers are claimed where the job rows now live.  The headers
    # are copy: a runs table is drawn with its columns even when the store holds no run.
    {"needle": "verdicts counted by the harness", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "build the box reported", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "how long the hub&#x27;s job window was", "routes": ("history",), "source": "hub/render.py",
     "stem": "how long the hub",
     "note": "the column is labelled for the hub's window, not for the tests: a bundle manifest records no start "
             "and no end, so the hub may state this window and may not state how long the tests took; the needle is "
             "the header as it arrives through `esc()`"},
    {"needle": "A row is a run", "routes": ("history",), "source": "hub/render.py"},
    {"needle": "Compare two runs checkbox by checkbox", "routes": ("history",), "source": "hub/render.py",
     "note": "the way into the ad hoc comparison is the page that lists runs"},
    {"needle": "Other questions have their own page", "routes": ("history",), "source": "hub/render.py"},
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
    {"needle": "/sys/class/dmi/id/product_version", "routes": ("boxes",), "source": "hub/store.py",
     "note": "where a machine label comes from, stated on the page that shows machine labels"},
    # Criterion 5's page: any two runs of one checklist, and the page that asks says what a comparison requires
    # before it will make one.
    {"needle": "A comparison is two runs of", "routes": ("compare",), "source": "hub/render.py"},
    # The declared-build block: the hub's A/B declaration, and the same block drawn for one box.
    {"needle": "Builds under test (A/B)", "routes": ("settings",), "source": "hub/render.py"},
    {"needle": "candidate cosmic-settings branch", "routes": ("settings", "boxsettings"),
     "source": "hub/config.py"},
    {"needle": "baseline cosmic-settings branch", "routes": ("settings", "boxsettings"),
     "source": "hub/config.py"},
    {"needle": "The builds this box is expected to run", "routes": ("boxsettings",), "source": "hub/render.py"},
    # Where three retired pages' content now lives (section 8): the sentences have to be on the pages that received
    # them, or the migration is a deletion wearing a migration's clothes.  `/manual`'s list is the history page's
    # manual-entries section, and the section heading is drawn whether or not the store holds an entry.
    {"needle": "Manual entries recorded outside a campaign", "routes": ("history",), "source": "hub/render.py",
     "note": "legacy manual entries stay readable in history, marked unattributed"},
    # `/jobs` is gone: its rows are the campaign page's Activity and the box page's requests.  This heading is drawn
    # on every box page, with or without a request, so it is copy rather than state.
    {"needle": "Requests for this box", "routes": ("box",), "source": "hub/render.py",
     "note": "the jobs page's rows live on the box they were run on"},
    # `/resources` is gone: the list sits under the page that sets the base URL it names.  The heading is drawn even
    # when no file is published.
    {"needle": "Files the boxes fetch", "routes": ("settings",), "source": "hub/render.py",
     "note": "the resource list moved under the page that sets the base URL it names"},
    # Dropped, and said so here rather than silently deleted, so the next person can tell a lost sentence from a
    # completed migration:
    # * "Start a run", "what the hub will do to this box" and "stat -c %Y /proc" were `/start` copy.  The first two
    #   are now the campaign page's own ("Start a run from this campaign", and the plan sentence claimed above); the
    #   witness command is no longer printed on any page - `render._restart_note` names the script and the four
    #   readings it takes, and the command itself lives in `scripts/restart_effect.sh`.
    # * "versions to show" was the rung list `/start` printed from `hub/builds.branch_hint`.  No page prints that
    #   list any more; the ordering is still pinned, in `tests/test_page_claims.py`, against the branch paragraph
    #   this table does claim.
    # * "Nothing is in flight" and "a suite someone started by hand on a box is invisible here" were the `/running`
    #   page's empty state.  The first survives per-campaign, in the state-dependent table below; the second is
    #   dropped because no page says it - see the note in that table.
    # * "does not name a build the Settings page never promised" was the `/jobs` page's explanation of a
    #   no-declaration job id.  The label itself is still written (`hub/builds.py`) and the sentence is now only a
    #   comment in `hub/serve.py`, so it is not a page claim.
    # * the `/export` and `/export/<suite>` sentences ("checkboxes are proven on this pair", "An empty box always
    #   says why", "A parent line is marked from its sub-items", "carries no build attribution", "uses absolute
    #   links", "an unchecked box is not necessarily a failure", "version the box reported") belonged to an HTML
    #   page that no longer exists.  Their replacements are markdown documents with their own pins.
]

#: Copy this project owns, but only on a page whose content depends on what the store holds.  Checked offline, where
#: the fixture store has a defined shape, and never live: the deployed store's runs, requests and entries are not
#: this file's to assume.  Measured 2026-12-29, when a state-dependent claim first went into the live table and
#: correctly failed there.
OFFLINE_ONLY_CLAIMS: list[dict[str, Any]] = [
    {"needle": "Not asked yet.", "routes": ("box",), "source": "hub/render.py",
     "note": "the freshness rule's honest answer for a box the hub has never asked"},
    # The two honest absences a run row writes when the record is thin.  They need a run with a version that carries
    # no commit tail and a box the hub has never asked, which is what the fixture store holds; a live hub's newest
    # runs may all have both, and then the sentence is simply not on the page.
    {"needle": "no commit tail in this version", "routes": ("history",), "source": "hub/render.py",
     "note": "the commit was not checked, and the row says so rather than showing a shorter guess"},
    # Criterion 11, stated as an absence: the fixture campaign was started without naming a box, so its page has to say
    # there is no archive answer rather than leave the two side cells to imply one.  Offline only, because a live hub's
    # campaigns may each name a box and then print the versions instead.
    {"needle": "No versions were read from the archives for this campaign", "routes": ("campaign",),
     "source": "hub/render.py",
     "note": "the absence is on the page a run would be started from, next to the sentence saying what such a run is "
             "judged against instead"},
    {"needle": "judged against the build this hub declares for that suite and side", "routes": ("campaign",),
     "source": "hub/render.py",
     "note": "the second half of that absence: a campaign with no archive answer still judges its runs against "
             "something, and the page names it"},
    # Criterion 11 on the surfaces that print a stored resolution.  Offline only: which campaigns have an archive
    # answer is store state, and every campaign the deployed hub holds today was opened before the rule existed.
    {"needle": "run from this campaign will be asked to install", "routes": ("campaign-resolved",),
     "source": "hub/render.py",
     "note": "the resolution is labelled a proposal - a run still has to prove it ran the version the archives named"},
    {"needle": "a run from this campaign would be asked to install", "routes": ("campaign-resolved",),
     "source": "hub/render.py",
     "note": "an unmeasured side names the build it is waiting for, from the same stored resolution"},
    # A campaign's versions go stale while the campaign is still the campaign for that branch, so the page has to offer
    # the refresh and say what a refresh does to the past.
    {"needle": "Read the two versions again", "routes": ("campaign-resolved",), "source": "hub/render.py",
     "note": "the control only exists on a campaign that has an archive answer, so it is state-dependent; a campaign "
             "with no box is refused and offers nothing"},
    {"needle": "its previous answer is kept", "routes": ("campaign-resolved",), "source": "hub/render.py",
     "note": "the fixture's candidate carries a warning, which is what a failed re-read looks like: the old version "
             "survives and the page says so"},
    {"needle": "read from the archives when the campaign was named", "routes": ("run",),
     "source": "hub/builds.py",
     "note": "where a run's expectation came from: the sentence is `hub.builds.EXPECTED_FROM`'s, quoted by the run "
             "page's build block, so a `mismatched` verdict says which promise was broken"},
    {"needle": "model not recorded", "routes": ("history",), "source": "hub/render.py",
     "note": "a box the hub has never asked shows its address and says the model is unknown; an address is never "
             "presented as a machine type"},
    # The three absences a thin run row writes.  Each needs a run in a particular state - no bundle, no end stamp -
    # and the fixture store deliberately holds one of each, because these are the sentences easiest to lose by
    # accident when a table is edited.
    {"needle": "no bundle collected, so no item was counted", "routes": ("history",), "source": "hub/render.py",
     "note": "a run whose bundle never arrived shows no counts rather than zeros"},
    {"needle": "no end recorded, so no duration", "routes": ("history",), "source": "hub/render.py",
     "note": "the record has a start and no end; the hub does not guess an end from the bundle's write time"},
    {"needle": "deploy → collect", "routes": ("history",), "source": "hub/render.py",
     "note": "the label beside a duration, naming which window it measures; it appears only for a run whose record "
             "has both stamps"},
    # The job rows left `/jobs` for the box page (and the campaign page's Activity).  A column header exists only
    # while a table does, and a table exists only while the box has been asked for something.
    {"needle": "when, what, which build", "routes": ("box",), "source": "hub/render.py",
     "note": "the job id names its own slots, and the header that explains them needs a request on this box"},
    {"needle": "started (claimed)", "routes": ("box",), "source": "hub/render.py",
     "note": "the column is the claim stamp, not the queue stamp - the header that used to say `started` showed the "
             "moment a job waited as the moment it began"},
    # What one run's page says about its own items: this is where `/items`' evidence-one-click claim lives now, and a
    # run page is addressed by a run id, so it is the fixture store's to check.
    {"needle": "Items in this run", "routes": ("run",), "source": "hub/render.py",
     "note": "a run's own verdicts and evidence, one click from the run"},
    {"needle": "no files recorded", "routes": ("run",), "source": "hub/render.py",
     "note": "an item the bundle recorded no files for says so, instead of leaving a blank a reader fills in"},
    {"needle": "own QA export", "routes": ("run",), "source": "hub/render.py",
     "note": "the per-run export link: `/run/<box>/<run>/checklist.md` replaced the `/export` page"},
    # The legacy manual entry, reachable at `/history/manual/<id>`: readable history that says what it cannot prove.
    {"needle": "never counts toward proven", "routes": ("manual-entry",), "source": "hub/render.py",
     "note": "the entry names the rule that keeps it out of a comparison, and the surface that replaced it"},
    {"needle": "no specific build", "routes": ("manual-entry",), "source": "hub/render.py",
     "note": "why it cannot be proven: no run, package version or checklist revision is attached to it"},
    # Live state has no page of its own (section 8): it is the campaign's Activity and the box's requests.  This is
    # the quiet case stated out loud, which only a campaign with nothing asked for has a reason to say.
    {"needle": "No run has been started from this campaign, so there is nothing in flight",
     "routes": ("campaign",), "source": "hub/render.py",
     "note": "the retired `/running` page's empty state, now stated per campaign; the fixture campaign has asked "
             "for nothing"},
    # Dropped from `/running`: "a suite someone started by hand on a box is invisible here".  Nothing on the new
    # front door says that any more - the campaigns home warns about a run in flight that no campaign claimed, and
    # stays silent when there is none - so there is no page left to claim it against.
    # The front door's `no campaign claimed` banner is deliberately NOT here.  It is true only while some run is in
    # flight, and the shared store that makes the campaign page's copy checkable is a store with nothing in flight;
    # seeding a live job to satisfy this one would break those.  It is pinned instead in
    # tests/test_hub_campaign_flow.py, against a store built to have exactly one unclaimed run.
]

#: Copy that must NOT appear on a page.  Item ids and harness vocabulary belong on the checklist's item pages; a job
#: id belongs on the campaign's own activity table or on the box it ran on.  A **run** id is deliberately on the
#: front door's campaign rows: it is the citation for the proof.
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
    # A build answer (`matched`, `mismatched`, ...) is a fact about the box, not a status of a checkbox, so it prints as
    # `<code>` everywhere and is defined apart from the badge vocabulary.  Badging it would let a reader weigh "the box
    # ran the wrong build" as if it were a test result - and would silently add six words to criterion 9's vocabulary.
    {"needle": 'class="badge b-mismatched"', "route": "glossary",
     "why": "the build answers are defined in their own table, not folded into the status vocabulary"},
    # Section 8's redirects mean an old address still arrives, but no page may tell a reader to *use* a retired one.
    # A run page's sentence about closing a one-sided gap is an instruction, and an instruction that names a page this
    # hub retired is one nobody can follow.
    {"needle": "submit form", "route": "run",
     "why": "the switch page is retired; the other side is asked for on a campaign page"},
    {"needle": "Resources page", "route": "run", "why": "the published-files block lives on Settings now"},
    {"needle": "Resources page", "route": "settings", "why": "this page calls itself Settings"},
    {"needle": "how it checks it", "route": "campaigns",
     "why": "the checkbox-by-checkbox rundown, which belongs on /checklists/<suite>"},
    {"needle": "how it checks it", "route": "checklist",
     "why": "/checklists is the list of checklists; the lines are one click away"},
    # A block that left the front door has to be pinned as gone, or the next person who thinks a front door wants a
    # checklist puts it back and nothing complains.  The front door is `/campaigns` now, and it carries no checklist
    # block at all: the nav bar reaches the checklist from every page.
    {"needle": "<h2>The checklist</h2>", "route": "campaigns",
     "why": "the checklist is not a block on the front door: the nav bar links the page from everywhere, and a copy "
            "here would grow with the tree"},
    # Where a run may be started from (issue #1, 5.3 and 11.1): a campaign queues a run for one of its own sides, and
    # nothing queues one that belongs to no campaign - `POST /submit` answers 410 now.  The rule has to be pinned on
    # the pages that are records, or a form reappears somewhere a person clicks by accident.
    {"needle": "action=/submit", "route": "campaigns",
     "why": "the campaigns home lists campaigns; a run is started from the campaign it belongs to"},
    {"needle": "action=/submit", "route": "campaign",
     "why": "a campaign's own form posts to that campaign, so a hub-wide switch form here would be a second way to "
            "queue a run that no campaign owns"},
    {"needle": "action=/submit", "route": "history",
     "why": "/history is the record, not the switch"},
    {"needle": "action=/submit", "route": "checklist-suite",
     "why": "a checkbox page explains a claim; the decision to measure it is made on a campaign"},
    # The legacy manual entry under history is readable history, not an input surface: a verdict form there would
    # invite new observations that carry no build attribution, which is exactly what section 8 says must not grow.
    {"needle": 'name="verdict:', "route": "history",
     "why": "recording what a person saw happens in a session attached to a campaign side, where the attribution "
            "comes from the run"},
    # A manual session hangs off a measured run (issue #1, 5.4.3), so a campaign with nothing measured on either side
    # has nothing for a session's verdicts to belong to.  The page explains that; it must not also offer the button,
    # which would be a control that cannot work - the class of defect this hub keeps finding in itself.
    {"needle": "Start a manual session for this side", "route": "campaign",
     "why": "this campaign has no run on either side, so no run exists for a session to carry its verdicts on"},
    # The compare page asks before it answers.  Rendering counts for a pair nobody named would be the hub answering
    # a question that was not asked, which is the defect class this whole page exists to avoid.
    {"needle": "claims this checklist makes have a comparison", "route": "compare",
     "why": "no pair has been named, so there is nothing to count"},
    # The shipped manifests' joins are accounted for - `scripts/checklist_join.py --check` refuses to write a
    # manifest it cannot account for - so a page that shouted "not accountable" about this tree would be a false
    # alarm about the hub's own files.  Pinned as absent so the banner can only appear when there is a fault.
    {"needle": "coverage join is not accountable", "route": "checklist-suite",
     "why": "the committed manifests are checkable; this banner is for a manifest nobody can vouch for"},
    {"needle": "coverage join nobody can vouch for", "route": "checklist",
     "why": "same rule on the page that lists the checklists"},
    # The checklists cite the document a person can read, not the endpoint a script fetched: a reader gets the blob
    # page with line numbers and history.  This was the export index's rule; the checklist pages cite upstream now.
    {"needle": "raw.githubusercontent.com", "route": "checklist",
     "why": "the fetch URL; a reader gets the blob page, where the same text has line numbers and history"},
    {"needle": "bluetooth.pairing", "route": "checklist",
     "why": "an item id, which belongs on the item's page, not on the list of checklists"},
    # Dropped with the pages that carried them: `raw.githubusercontent.com` and `bluetooth.pairing` were absent-from-
    # `/export` and `/export/<suite>` rules, and those pages no longer exist.  The first is restated above against
    # the page that cites upstream now; the second stays as an item-id rule for the front door and the checklists.
]

#: What the deployed store happens to make true today.  Checked live only, and never offline, because a pin that
#: asserts the contents of a running lab's store would fail the moment the lab moves.
LIVE_ONLY_CLAIMS: list[dict[str, Any]] = [
    {"needle": "no-version-declared", "routes": ("box",), "source": "hub/builds.py",
     "note": "a side nobody has declared a version for; the label is part of a job id, and the job rows live on the "
             "box page and the campaign page now that `/jobs` is retired"},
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
    fixture runs would make a claim pass for a reason unrelated to the sentence being checked.  What is seeded, and
    why each one has to be there:

    * two finished job records, because a claim about a job column header needs a table, and a table needs a row.
      One carries a version in its id and the other carries `no-version-declared`, the label the hub writes instead
      of inventing a build;
    * two collected runs, because the history page's claims are about its run rows: the build cell, the job window,
      and the two count columns.  The stamps match the shape the deployed store writes - `started`/`finished` in
      meta, and a manifest whose only timestamp is `created`.  One run has no bundle at all and the other has no
      end stamp, which are the two states whose sentences ("no bundle collected, so no item was counted", "no end
      recorded, so no duration") are the easiest to lose by accident;
    * a build block whose version carries no commit tail, and a box the hub has never asked, because those are the
      two honest absences a run row writes;
    * one campaign with no runs measured on either side, which is the state a campaign starts in and the state whose
      copy ("no comparison yet", "nothing in flight", the refusal to start a session) is the easiest to lose;
    * one legacy manual entry, because the history page's manual-entries section and the entry page under it are
      both about an entry that has to exist to be read;
    * one published resource file, because the settings page's hash column needs a file to hash.

    Two pages are rendered that are not in `ROUTES`: one run's page and one manual entry.  They are addressed by
    fixture ids, so they are never fetched live, and the claims about them sit in `OFFLINE_ONLY_CLAIMS`.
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
    # A collected run, because the history page's subject is runs and the claims about it are about its table: the
    # build cell, the job window, and the two count columns.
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
    checklists = ROOT / "checklists"
    # A campaign, because the campaigns pages are the hub's front door now and a claim about them has to be checked
    # against a campaign that exists.  Named by `hub.campaigns`, and the route above is built from the same id, so a
    # change to how a campaign is named cannot silently turn the claim into a check of a "not found" page.
    from hub import campaigns as campaign_records

    fixture_campaign = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                                    suite="cosmic-settings", created="2026-12-29T17:40:00+0000")
    # A second campaign, in the shape criterion 11 creates: both versions read out of the archives before anything was
    # stored.  The answer is written here rather than fetched - this script never dials anyone, offline or live - and
    # both halves of the rule are worth holding: a campaign with no archive answer says so (the campaign above), and
    # one with an answer shows the versions with the stamp they were read at, and names the build its unmeasured side
    # is waiting for.
    resolved_campaign = campaign_records.new_campaign(
        store, repo="pop-os/cosmic-settings", branch="pr-2401", suite="cosmic-settings",
        created="2026-12-31T09:00:00+0000",
        expectation={"box": "10.17.91.235", "suite": "cosmic-settings", "branch": "pr-2401",
                     "at": "2026-12-31T09:00:00+0000",
                     "baseline": {"ok": True, "archive": "release", "codename": "noble",
                                  "package": "cosmic-settings", "version": "1.12.0~1798041764~26.04~93fdf5e",
                                  "commit": "93fdf5e", "age": 120},
                     "candidate": {"ok": True, "archive": "staging", "branch": "pr-2401", "codename": "noble",
                                   "package": "cosmic-settings", "version": "1.12.0~1798469446~26.04~081599f",
                                   "commit": "081599f", "age": 60,
                                   "warning": "the archive did not answer when the versions were read again"}})
    # A build block and a machine block on the first run, because the run table now leads with both and its two
    # honest absences ("no commit tail in this version", "model not recorded") have to be checkable offline.  The
    # version here deliberately carries no commit: seeding one would make the sentence about a missing commit
    # untestable, and the second run deliberately has neither block, which is the state of every run collected
    # before the hub started asking.  It belongs to the resolved campaign, because its build block says where its
    # expectation came from and that answer only means something on a campaign that read the archives.
    first = store.read_meta("10.17.90.120", "20261229T175933Z-5f1883")
    first["campaign"] = resolved_campaign["id"]
    first["build"] = {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
                      "expected": {"version": "1.12.0~1798469446~26.04"}, "expected_from": "archives",
                      "found": {"cosmic-settings": {"installed": "1.12.0~1798469446~26.04", "commit": ""}}}
    first["machine"] = {"model": "bonw16", "product": "Bonobo WS", "vendor": "System76",
                        "hostname": "pop-os", "os": "Pop!_OS 24.04 LTS noble"}
    store.save_run("10.17.90.120", "20261229T175933Z-5f1883", first)
    # A legacy manual entry and a finished job for the first box, because the history page's manual-entry section,
    # the entry page under it and the box page's request rows are all conditional on the store holding one.  A claim
    # about a section the offline fixture never fills would be checked against an absence.
    store.create_manual({"id": "man-20261228-scroll", "box": "10.17.90.120", "operator": "jacob",
                         "state": "closed",
                         "items": [{"item": "touchpad.two_finger_scroll", "verdict": "passed",
                                    "note": "as expected"}]})
    store.create_job({"id": "job-20261229T150657Z-cosmic-settings-candidate-1.12.0-93fdf5e",
                      "host": "10.17.90.120", "suite": "cosmic-settings", "state": "done"})
    (store.resource_dir() / "probe-noise-a.mp3").write_bytes(b"offline probe audio")
    # A declared pair, because the settings page's declared-build block and a run page's pair note are about what the
    # hub has been told the two sides are; without this those blocks render their "not declared" sentence and the
    # claims below would be checked against an absence.
    store.save_config({"defaults": {"targets": {
        "cosmic-settings": {
            "baseline": {"package": "cosmic-settings", "version": "1.12.0~1798041764~26.04~93fdf5e"},
            "candidate": {"package": "cosmic-settings", "version": "1.12.0~1798469446~26.04~081599f",
                          "branch": "testing-cosmic-settings-pr2378"}}}}})
    return {
        "campaigns": render.campaigns_home(store, checklists=checklists),
        "campaign": render.campaign_page(store, fixture_campaign["id"], checklists=checklists),
        # The campaign criterion 11 creates, rendered offline only: it has no live URL this script may fetch, because
        # the deployed store's campaigns are not this file's to assume.
        "campaign-resolved": render.campaign_page(store, resolved_campaign["id"], checklists=checklists),
        "glossary": render.glossary_page(),
        "history": render.history(store),
        "settings": render.config_page(store, store.load_config()),
        "boxsettings": render.config_page(store, store.load_config(), editing="10.17.90.120"),
        # Every route in `ROUTES` is rendered here, and every claim table names only these names.  The nav-bar claim
        # covers every page, which is only honest if every page in the table is actually rendered: a route that was
        # never rendered is reported ("not rendered, so the claim was never checked"), never skipped.
        "checklist": render.checklist_page(store, checklists=checklists),
        "checklist-suite": render.checklist_page(store, checklists=checklists, suite="cosmic-settings"),
        "item24": render.checklist_item(store, "cosmic-settings", "24", checklists=checklists),
        "item23": render.checklist_item(store, "system76-power", "23", checklists=checklists),
        "noitem": render.checklist_item(store, "system76-power", "999", checklists=checklists),
        "box": render.box(store, "10.17.90.120"),
        "boxes": render.boxes(store, checklists=checklists),
        "compare": render.compare_page(store, checklists=checklists),
        # The two store-addressed pages, rendered offline only.  `/items` used to answer "what has this item ever
        # done" and `/manual` used to list entries; a run's own page and the entry page under history answer that
        # now, so their sentences are claimed here.
        "run": render.run(store, "10.17.90.120", "20261229T175933Z-5f1883"),
        "manual-entry": render.manual_entry(store, "man-20261228-scroll"),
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
