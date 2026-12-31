"""The page-claims gate, pinned from both directions.

A hub page stops saying something important and stays perfectly renderable, which is why this needs pins of its
own.  The three sentences that motivated it, all added on 2026-12-29: the paragraph about what has to restart
after an install, the branch rung list whose last rung is `apt-get update`, and the jobs table's header that says
the start column is the **claim** stamp.  A reviewer who misses any of the three can read a green run as a
comparison of two builds.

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
        assert checker.ungrounded_needles(
            checker.STATIC_CLAIMS + checker.OFFLINE_ONLY_CLAIMS + checker.LIVE_ONLY_CLAIMS) == []

    def test_the_start_page_carries_the_branch_rungs_in_the_order_that_works(self):
        """The sequence the user corrected: add the branch, then `apt-get update`, or the branch looks empty.

        It is claimed against `/start` since 2026-12-30, when the form and this prose became one page: the rungs
        are what the box-switch tick authorises, so they belong where the tick is offered and nowhere else.
        """
        start = pages()["start"]
        assert "apt-manage add -y popdev:" in start
        assert start.index("apt-manage add -y popdev:") < start.index("versions to show")

    def test_the_restart_prose_names_the_witness_and_not_a_file_mtime(self):
        start = pages()["start"]
        assert "stat -c %Y /proc" in start
        assert "mtime" in start, "the page has to say why an mtime is not proof"

    def test_the_record_page_carries_no_form_to_start_a_run(self):
        """The record pages are records; a run is started from the campaign it belongs to (issue #1, 5.3).

        Pinned because a docstring once claimed the form was nowhere but the front page and the deployed page
        disagreed, and again on 2026-12-30 when the form moved.  What survives any rearrangement is the shape: a page
        that lists what happened never carries the control that makes something happen, and the campaigns home -
        which is a list - offers a campaign to start, not a run.
        """
        rendered = pages()
        assert "action=/submit" not in rendered["history"], "the runs page is a record, not a switch"
        assert "action=/submit" not in rendered["campaigns"], "nor is the campaigns home"
        assert "action=/submit" in rendered["start"]
        assert f'action="{checker.ROUTES["campaign"]}/start"' in rendered["campaign"], \
            "the way to start a run is the campaign you are already looking at"
        assert 'action="/campaigns/new"' in rendered["campaigns"], \
            "and the way to start a campaign is the page that lists campaigns"


    def test_the_run_row_names_its_window_and_both_counts(self):
        """A run's row is about runs: what got counted, in two vocabularies, and what the duration measures.

        The two count columns are on the page that lists runs.  The `deploy → collect` label is on the rows that
        carry a job window - the dashboard's run table and a run's own page - and is asserted there by
        tests/test_dashboard_shape.py rather than here, because a page that lists runs without a job window has no
        duration to name and asserting the label here would be asserting a sentence the page has no reason to say.
        """
        history = pages()["history"]
        assert "checklist items recorded" in history and "harness counts" in history, \
            "a run has two honest counts: checklist items and pytest tests"
        assert "verdicts counted by the harness" in history, "the harness's column says it is the harness's count"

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
        assert "how it checks it" not in rendered["checklist"], "the lines belong on /checklist/<suite>"
        leaked = rendered["checklist"] + "<span>how it checks it</span>"
        problems = checker.check_pages({**rendered, "checklist": leaked}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("checklist: says 'how it checks it'" in problem for problem in problems), problems


class TestTheGateSpeaks:
    def test_a_sentence_that_stopped_being_said_is_named_with_its_page(self):
        rendered = pages()
        stripped = rendered["start"].replace("What has to restart", "Things to do", 1)
        problems = checker.check_pages({**rendered, "start": stripped}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("start" in problem and "What has to restart" in problem for problem in problems), problems

    def test_a_column_header_that_reverted_is_caught(self):
        """The claim-stamp header: the old header said "started" and showed the queued time under it."""
        rendered = pages()
        reverted = rendered["jobs"].replace("started (claimed)", "started", 1)
        problems = checker.check_pages({**rendered, "jobs": reverted}, claims=checker.STATIC_CLAIMS,
                                       absent=checker.STATIC_ABSENT)
        assert any("started (claimed)" in problem for problem in problems), problems

    def test_a_route_that_was_never_rendered_is_reported_instead_of_skipped(self):
        rendered = copy.deepcopy(pages())
        del rendered["boxsettings"]
        problems = checker.check_pages(rendered, claims=checker.STATIC_CLAIMS, absent=checker.STATIC_ABSENT)
        assert any("boxsettings: not rendered" in problem for problem in problems), problems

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
                                                "routes": ("index",), "source": "hub/render.py"}])
        assert problems and "does not contain" in problems[0], problems
