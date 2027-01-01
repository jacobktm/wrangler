"""The page-claims gate, pinned from both directions.

A hub page stops saying something important and stays perfectly renderable, which is why this needs pins of its
own.  The three sentences that motivated it, all added on 2026-12-29: the paragraph about what has to restart after
an install, the branch rung list whose last rung is `apt-get update`, and the job table's header that says the start
column is the **claim** stamp.  A reviewer who misses any of the three can read a green run as a comparison of two
builds.

Section 8 of issue #1 moved all three, and these pins moved with them rather than shrinking: the restart prose is
inside the campaign page's "Start a run from this campaign" block (`render._restart_note`), the branch rungs are on
the declared-builds block on Settings (`render._targets_form`), and the job rows - with their headers - are the box
page's "Requests for this box" and the campaign page's Activity.  Each pin names the page that makes the claim now,
so a sentence that goes quiet is still a named failure on a named page.

Pinned like the other gates: it must speak on each bad shape, and it must stay silent on the tree as shipped.
"""
from __future__ import annotations

import copy
import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_page_claims", ROOT / "scripts" / "check_page_claims.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


def pages() -> dict[str, str]:
    return checker.offline_pages()


def both_tables() -> list[dict]:
    """Static copy plus the state-dependent copy: the claims an offline render can check, all of them."""
    return checker.STATIC_CLAIMS + checker.OFFLINE_ONLY_CLAIMS


class TestTheShippedPages:
    def test_every_static_claim_is_on_its_page(self):
        """The gate may not bless itself: it has to pass against the pages as this checkout renders them."""
        rendered = pages()
        assert checker.check_pages(rendered, claims=checker.STATIC_CLAIMS, absent=checker.STATIC_ABSENT) == []
        assert checker.check_pages(rendered, claims=checker.OFFLINE_ONLY_CLAIMS, absent=[]) == []

    def test_a_claim_about_machines_state_is_never_asserted_against_the_live_hub(self):
        """Pinned after the live run caught it: the deployed 10.17.90.120 has been asked how it is provisioned.

        "Not asked yet." is real copy and the freshness rule's honest answer, but it belongs on a page for a box
        the hub has never asked.  Asserting it against today's hub made a correct page read as a failure, which
        is how a gate gets distrusted - so state-dependent claims live in their own table and say why.
        """
        static = {(claim["needle"], route) for claim in checker.STATIC_CLAIMS for route in claim["routes"]}
        for claim in checker.OFFLINE_ONLY_CLAIMS + checker.LIVE_ONLY_CLAIMS:
            for route in claim["routes"]:
                assert (claim["needle"], route) not in static, f"{claim['needle']!r} is in two tables"
            assert "note" in claim, f"{claim['needle']!r} is state-dependent but says why it is"
        assert not any(claim["needle"] == "Not asked yet." for claim in checker.STATIC_CLAIMS)

    def test_every_needle_exists_in_the_file_it_claims_to_come_from(self):
        """A needle is a quotation, not a paraphrase.  All three tables are held to it."""
        assert checker.ungrounded_needles(both_tables() + checker.LIVE_ONLY_CLAIMS) == []

    def test_the_settings_page_carries_the_branch_rungs_in_the_order_that_works(self):
        """The sequence the user corrected: add the branch, then `apt-get update`, or the branch looks empty.

        Section 8 retired `/start` and the page that printed the rung list with it, so the ordering is measured
        against the copy that survived the move: the paragraph on the declared-builds block where a side may be a
        branch instead of a remembered version (`render._targets_form`), which says the version is read from the box
        only after the source is added **and** `apt-get update` has read it.  Add-before-read is the whole claim, so
        it fails if the two are swapped or if the update is dropped.
        """
        settings = pages()["settings"]
        assert "apt-manage add -y popdev:" in settings
        assert settings.index("apt-manage add -y popdev:") < settings.index("<code>apt-get update</code> has read it")

    def test_the_restart_prose_names_the_witness_and_not_a_file_mtime(self):
        """What has to restart, and what would prove it - on the campaign page, where a run is now asked for.

        The witness *command* (`stat -c %Y /proc/<pid>`) is no longer printed on a page: it lives in
        `scripts/restart_effect.sh`, and the campaign page names that script and the readings it takes.  What is
        still claimable, and claimed, is that the page says an mtime proves nothing and quotes the measured reason
        for the package class.
        """
        campaign = pages()["campaign"]
        assert "a file mtime is never taken as proof" in campaign, "the page has to say why an mtime is not proof"
        assert "scripts/restart_effect.sh" in campaign, "and name what it reads instead"
        assert "ships no systemd unit" in campaign, "and quote the measurement behind the class it plans"

    def test_the_record_page_carries_no_form_to_start_a_run(self):
        """The record pages are records; a run is started from the campaign it belongs to (issue #1, 5.3).

        Pinned because a docstring once claimed the form was nowhere but the front page and the deployed page
        disagreed, and again on 2026-12-30 when the form moved.  What survives any rearrangement is the shape: a page
        that lists what happened never carries the control that makes something happen, and the campaigns home -
        which is a list - offers a campaign to start, not a run.  Stronger now that `POST /submit` answers 410: no
        page anywhere may point at it.
        """
        rendered = pages()
        assert "action=/submit" not in rendered["history"], "the runs page is a record, not a switch"
        assert "action=/submit" not in rendered["campaigns"], "nor is the campaigns home"
        assert f'action="{checker.ROUTES["campaign"]}/start"' in rendered["campaign"], \
            "the way to start a run is the campaign you are already looking at"
        assert 'action="/campaigns/new"' in rendered["campaigns"], \
            "and the way to start a campaign is the page that lists campaigns"
        pointing = sorted(name for name, html in rendered.items() if "action=/submit" in html)
        assert not pointing, f"POST /submit answers 410; {pointing} still point at it"

    def test_no_page_offers_to_record_a_free_standing_manual_entry(self):
        """The manual write routes (`POST /manual/register`, `/manual/<id>/record`, `/manual/<id>/close`) are 410.

        Section 8 keeps the entries that exist as readable history and moves recording into a session attached to a
        campaign side, where the side's run supplies the build attribution.  So the pages this gate renders must
        carry no verdict field and no post to a retired manual route: a form on a record page would be the hub
        inviting exactly the unattributed observations the migration closed.  The one page that does carry a verdict
        form is a session page, addressed by a session id, and it is not in this table.
        """
        rendered = pages()
        forms = sorted(name for name, html in rendered.items() if 'name="verdict:' in html)
        assert not forms, f"these pages offer a verdict form: {forms}"
        posts = sorted(name for name, html in rendered.items()
                       if 'action="/manual' in html or "action=/manual" in html)
        assert not posts, f"these pages post to a retired manual route: {posts}"

    def test_the_run_row_names_its_window_and_both_counts(self):
        """A run's row is about runs: what got counted, in two vocabularies, and what the duration measures.

        The two count columns are on the page that lists runs.  The `deploy → collect` label travels with them:
        `/history` carries the job-window column, so the page that lists runs is the page that has to name which
        window its number measures - and the column header itself says the window is the hub's, because a bundle
        manifest records no start and no end, and "the tests took N minutes" would be an invented number.
        """
        history = pages()["history"]
        assert "checklist items recorded" in history and "harness counts" in history, \
            "a run has two honest counts: checklist items and pytest tests"
        assert "verdicts counted by the harness" in history, "the harness's column says it is the harness's count"
        assert "how long the hub&#x27;s job window was" in history, "the column names whose window it is"
        assert "deploy → collect" in history, "a duration is labelled with the window it measures"
        assert "no end recorded, so no duration" in history, \
            "a run with a start and no end says so instead of guessing an end from the bundle's write time"

    def test_a_checklist_line_that_leaked_back_onto_the_front_door_is_reported(self):
        """The other half of the same request: the rundown stays a click away, not on the front page."""
        rendered = pages()
        leaked = rendered["campaigns"] + "<span>how it checks it</span>"
        problems = checker.check_pages({**rendered, "campaigns": leaked}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("how it checks it" in problem for problem in problems), problems

    def test_the_checklist_index_is_a_list_of_checklists_and_says_so(self):
        """Asked on 2026-12-29: `/checklist` laid every suite's lines end to end; it should list the checklists."""
        rendered = pages()
        assert "One row per checklist" in rendered["checklist"]
        assert "how it checks it" not in rendered["checklist"], "the lines belong on /checklists/<suite>"
        leaked = rendered["checklist"] + "<span>how it checks it</span>"
        problems = checker.check_pages({**rendered, "checklist": leaked}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("checklist: says 'how it checks it'" in problem for problem in problems), problems


class TestTheGateSpeaks:
    def test_a_sentence_that_stopped_being_said_is_named_with_its_page(self):
        rendered = pages()
        stripped = rendered["campaign"].replace("What has to restart", "Things to do", 1)
        problems = checker.check_pages({**rendered, "campaign": stripped}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("campaign" in problem and "What has to restart" in problem for problem in problems), problems

    def test_a_column_header_that_reverted_is_caught(self):
        """The claim-stamp header: the old header said "started" and showed the queued time under it.

        The rows moved off `/jobs` onto the box page, so the header that has to stay honest is the one on the box's
        request table - which is why this claim sits in the state-dependent table: a table needs a row.
        """
        rendered = pages()
        reverted = rendered["box"].replace("started (claimed)", "started", 1)
        problems = checker.check_pages({**rendered, "box": reverted}, claims=both_tables(),
                                       absent=checker.STATIC_ABSENT)
        assert any("started (claimed)" in problem for problem in problems), problems

    def test_a_route_that_was_never_rendered_is_reported_instead_of_skipped(self):
        rendered = copy.deepcopy(pages())
        del rendered["boxsettings"]
        problems = checker.check_pages(rendered, claims=checker.STATIC_CLAIMS, absent=checker.STATIC_ABSENT)
        assert any("boxsettings: not rendered" in problem for problem in problems), problems

    def test_a_retired_route_does_not_stay_in_the_live_fetch_table(self):
        """A route kept in `ROUTES` after its page was retired would be a fetch failure, and a claim kept against a
        page nobody serves would be a failure nobody can fix.  Section 8 retired `/`, `/coverage`, `/items`,
        `/start`, `/running`, `/jobs`, `/manual` and `/export`; the table says so."""
        rendered = pages()
        served = set(checker.ROUTES.values())
        for retired in ("/", "/coverage", "/items", "/start", "/running", "/jobs", "/jobs/x", "/manual",
                        "/export", "/export/cosmic-settings"):
            assert retired not in served, f"{retired} is retired; its claims have to move with it"
        for claims in (checker.STATIC_CLAIMS, checker.OFFLINE_ONLY_CLAIMS, checker.LIVE_ONLY_CLAIMS):
            for claim in claims:
                for route in claim["routes"]:
                    assert route in rendered, f"{claim['needle']!r} claims against {route!r}, which is never rendered"

    def test_harness_vocabulary_that_moved_onto_the_front_page_is_reported_with_the_reason(self):
        rendered = pages()
        leaked = rendered["campaigns"] + "<p>sound.balance</p>"
        problems = checker.check_pages({**rendered, "campaigns": leaked}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("sound.balance" in problem and "item id" in problem for problem in problems), problems

    def test_an_invented_needle_is_refused_at_the_source(self, monkeypatch, tmp_path):
        """The check about the check: a quotation nobody can find in the source is not a quotation."""
        (tmp_path / "hub").mkdir()
        (tmp_path / "hub" / "render.py").write_text("nothing like that here\n", encoding="utf-8")
        monkeypatch.setattr(checker, "ROOT", tmp_path)
        problems = checker.ungrounded_needles([{"needle": "the hub promises things it never says",
                                                "routes": ("campaign",), "source": "hub/render.py"}])
        assert problems and "does not contain" in problems[0], problems
