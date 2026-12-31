"""Starting a campaign, and what a started campaign knows about itself.

Issue #1, section 5.1: the hub's entry point is "name a pull request".  Two answers are the person's - the repository
and the branch - and everything else follows from the hub's own checklists.  These pins hold that derivation, and the
refusals that come before it, because a campaign started against the wrong package is a comparison that answers a
question nobody asked.

No box and no network.  The serve handlers are exercised through the same functions they call, with a store built
here; nothing sshes.
"""
from __future__ import annotations

import pathlib

from hub import campaigns, render
from hub import vocabulary as words
from hub.store import Store

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"


def store_at(tmp_path) -> Store:
    return Store(pathlib.Path(tmp_path) / "store")


class TestWhatACampaignIsAllowedToBe:
    def test_the_checklist_follows_from_the_repository(self, tmp_path):
        """Nobody chooses a suite.  The repository decides it, because the checklist comes from the package."""
        store = store_at(tmp_path)
        outcome = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                           checklists=CHECKLISTS)
        assert outcome["ok"] and outcome["suite"] == "cosmic-settings", outcome
        record = store.campaign(outcome["id"])
        assert record["suite"] == "cosmic-settings"
        assert record["repo"] == "pop-os/cosmic-settings" and record["branch"] == "pr-2378"

    def test_a_repository_with_no_checklist_is_refused_with_the_alternatives(self, tmp_path):
        """The hub cannot ask a question it does not have, and a refusal has to say what it does have.

        This is the decision in section 11.8: one repo, one regression checklist.  A campaign for a package with no
        checklist would be a page of `no test yet` lines presented as if it were a test plan.
        """
        store = store_at(tmp_path)
        outcome = campaigns.create_campaign(store, repo="pop-os/cosmic-applets", branch="pr-1", checklists=CHECKLISTS)
        assert not outcome["ok"], outcome
        reason = outcome["reason"]
        assert "cosmic-applets" in reason and "cosmic-settings" in reason and "system76-power" in reason, reason

    def test_a_branch_that_already_has_a_campaign_is_the_same_campaign(self, tmp_path):
        """Returning to a pull request adds a run to it; it does not start a rival record.

        This is why the campaign is keyed by the branch and not by a build version: the PR outlives every run on it.
        """
        store = store_at(tmp_path)
        first = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                          checklists=CHECKLISTS)
        second = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                           checklists=CHECKLISTS)
        assert not second["ok"], second
        assert "already exists" in second["reason"], second["reason"]
        assert second["campaign"]["id"] == first["id"]
        assert len(store.campaigns()) == 1, store.campaigns()

    def test_a_branch_name_that_could_be_a_path_is_refused(self, tmp_path):
        """Branch names end up in directory names and in file names, so the shape is checked before anything is stored."""
        store = store_at(tmp_path)
        for branch in ("", " ", "..", "../elsewhere", "/absolute", "../../escape", "-rf", " branch with spaces"):
            outcome = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch=branch,
                                                checklists=CHECKLISTS)
            assert not outcome["ok"], (branch, outcome)
            assert "branch" in outcome["reason"], (branch, outcome["reason"])
        assert store.campaigns() == [], "a refused campaign leaves nothing behind"

    def test_a_real_branch_name_is_accepted(self, tmp_path):
        """The shapes people actually use, accepted - including a slash, which is common and harmless."""
        store = store_at(tmp_path)
        for index, branch in enumerate(("pr-2378", "testing-cosmic-settings-pr2378", "feature/dark-mode",
                                        "jacob/fix-panel-hide", "v1.12.0")):
            outcome = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch=branch,
                                                checklists=CHECKLISTS)
            assert outcome["ok"], (index, branch, outcome)
        assert len(store.campaigns()) == 5, store.campaigns()

    def test_the_repos_the_hub_knows_are_read_from_the_checklists(self):
        """No hand-kept table: adding a checklist adds a repository, and forgetting to update a list cannot desync it."""
        known = campaigns.known_repos(CHECKLISTS)
        assert known.get("pop-os/cosmic-settings") == "cosmic-settings", known
        assert any(suite == "system76-power" for suite in known.values()), known
        assert campaigns.known_repos(None) == {}


class TestStartingARunFromACampaign:
    def test_the_job_carries_the_campaign_and_the_side_it_claims(self, tmp_path):
        """A run asked for by a campaign is visible to the campaign before any bundle exists.

        Acceptance criterion 3: the campaign page shows live state.  That is only possible if the tie is recorded at
        submission - a campaign that learns about a run when the bundle lands is a page that says "nothing in flight"
        while a box is busy.
        """
        store = store_at(tmp_path)
        campaign = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                             checklists=CHECKLISTS)
        store.create_job({"id": "job-20261231T100000Z-cosmic-candidate", "state": "queued", "host": "10.17.91.235",
                          "suite": "cosmic-settings", "build": "candidate", "campaign": campaign["id"],
                          "created": "2026-12-31T10:00:00+0000"})
        campaigns.started_run(store, campaign["id"], job_id="job-20261231T100000Z-cosmic-candidate",
                              side="candidate", host="10.17.91.235")
        assert [job["id"] for job in store.jobs_for(campaign["id"])] == ["job-20261231T100000Z-cosmic-candidate"]
        record = store.campaign(campaign["id"])
        assert record["requested_runs"][0]["side"] == "candidate"
        assert any("candidate run was started" in str(event["text"]) for event in record["events"]), record["events"]

    def test_a_campaign_with_a_queued_run_is_running_not_draft(self, tmp_path):
        """The state machine's `running` comes from a live job, so a queued run has to reach it."""
        store = store_at(tmp_path)
        campaign = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                             checklists=CHECKLISTS)
        store.create_job({"id": "job-queued", "state": "queued", "host": "10.17.91.235",
                          "campaign": campaign["id"], "created": "2026-12-31T10:00:00+0000"})
        html = render.campaign_page(store, campaign["id"], checklists=CHECKLISTS)
        assert words.CAMPAIGN_RUNNING in html, "a campaign with a run in flight is `running`"
        assert "job-queued" in html, "the campaign page names the run it started"

    def test_a_run_no_campaign_claimed_is_said_on_the_front_door(self, tmp_path):
        """A run started from a box page has no side and no comparison, and the campaigns home admits it.

        Without this, the redesign's front door would go quiet about real work happening on a box, and "nothing is
        listed" would read as "nothing is running".
        """
        store = store_at(tmp_path)
        store.create_job({"id": "job-loose", "state": "running", "host": "10.17.90.120",
                          "created": "2026-12-31T10:00:00+0000"})
        html = render.campaigns_home(store, checklists=CHECKLISTS)
        assert "no campaign claimed" in html, html[:400]

    def test_the_campaign_page_offers_a_run_and_the_form_asks_for_a_box(self, tmp_path):
        """Section 5.3: a campaign missing a side offers to start one, from the campaign, not somewhere else."""
        store = store_at(tmp_path)
        campaign = campaigns.create_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                             checklists=CHECKLISTS)
        html = render.campaign_page(store, campaign["id"], checklists=CHECKLISTS)
        assert f'action="/campaigns/{campaign["id"]}/start"' in html
        assert 'name=host' in html and 'name=side' in html
        assert 'type=password' in html, "the sudo password is posted, and only for this job"
        assert 'name=suite' not in html, \
            "the suite is the campaign's, not the form's: a form that picked a suite could compare against the " \
            "wrong checklist"


class TestTheFormOnTheFrontDoor:
    def test_the_new_campaign_form_offers_only_repositories_the_hub_can_test(self, tmp_path):
        """The select is built from the checklists, so the impossible option is not offered at all."""
        store = store_at(tmp_path)
        html = render.campaigns_home(store, checklists=CHECKLISTS)
        assert 'action="/campaigns/new"' in html
        assert "pop-os/cosmic-settings" in html
        assert 'name=branch' in html
        assert 'name=suite' not in html, "the suite is derived, never asked"

    def test_the_form_is_offered_even_when_there_are_no_campaigns(self, tmp_path):
        """An empty page with no way forward is how a redesign stays unused."""
        store = store_at(tmp_path)
        html = render.campaigns_home(store, checklists=CHECKLISTS)
        assert "No campaigns yet" in html and 'action="/campaigns/new"' in html

    def test_a_refused_campaign_says_why_and_points_at_the_alternative(self, tmp_path):
        """The refusal page is the hub's answer to a mistake, so it has to be readable and has to stay in place."""
        store = store_at(tmp_path)
        outcome = campaigns.create_campaign(store, repo="pop-os/no-such-package", branch="pr-1",
                                            checklists=CHECKLISTS)
        html = render.page("campaign not started",
                           f"<div class=banner>{outcome['reason']}</div>",
                           current="/campaigns", crumbs=(("/campaigns", "Campaigns"), (None, "new campaign")))
        assert "no checklist for" in html and "/campaigns" in html
