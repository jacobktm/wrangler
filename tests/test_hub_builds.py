"""The A/B pair: a run names the build it is a claim about, and the hub checks the box against that claim.

A regression checklist is a comparison.  These pins exist because the easy mistake in this feature is a confident
page: "matched" when nothing was declared, a single-sided item counted as a comparison, or a verdict collected
from a box that is on a different build than the one being reported.  Each of those is a wrong claim about the
software under test, which is exactly what this project is not allowed to produce.

The pages these claims are read off changed on 2026-12-31, with section 8 of the redesign.  A run's build is stated on
its own run page and in the run rows on History; the pair, checkbox by checkbox, is the campaign page's comparison
table; the side a run will be about is chosen on the campaign page's run form, whose handler is
`Handler._campaign_start`; the declared builds are on Settings.  `/start`, `/coverage`, `/items`, `/item/<name>` and
`/jobs` are gone, and a pin that lived on one of those names the page that says the same thing now, or says in a
comment what retired it.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from hub import builds
from hub import campaigns as campaign_records
from hub import checklist as hub_checklist
from hub.checklist import counts, paired, rows
from hub.render import box, campaign_page, checklist_item, config_page, glossary_page, run
from hub.serve import Handler, Hub
from hub.store import Store

#: The hub's own checklists: a campaign page compares against them, so the campaign pins hand them over the way
#: `hub.serve` does.
CHECKLISTS = pathlib.Path(__file__).resolve().parents[1] / "checklists"

DECLARED = {"defaults": {"targets": {"cosmic-settings": {
    "baseline": {"version": "1.12.0~1700000000~24.04~abcdef1", "commit": "abcdef1"},
    "candidate": {"version": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"}}}}}

BOX_ON_CANDIDATE = {"cosmic-settings": {"installed": "1.12.0~1795559883~24.04~33991c1",
                                        "candidate": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"},
                    "cosmic-settings-daemon": {"installed": "1.12.0~1795559883~24.04~33991c1",
                                               "candidate": "1.12.0~1795559883~24.04~33991c1",
                                               "commit": "33991c1"}}

SUBJECT = "cosmic-settings"
CONTEXT = ("cosmic-settings-daemon",)
#: Measured on the 24.04 lab box on 2026-12-28: the app and its daemon carry **different** build stamps.
BOX_ON_CANDIDATE_MIXED = {"cosmic-settings": {"installed": "1.12.0~1795559883~24.04~33991c1",
                                              "commit": "33991c1"},
                          "cosmic-settings-daemon": {"installed": "1.12.0~1797612346~24.04~966416c",
                                                     "commit": "966416c"}}


class TestTheComparison:
    def test_a_declared_commit_that_matches_is_the_strongest_answer(self):
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "candidate"),
                                BOX_ON_CANDIDATE, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "matched"
        assert "33991c1" in "; ".join(result["detail"])

    def test_a_different_commit_is_a_mismatch_and_names_both(self):
        collected = {"cosmic-settings": {"installed": "1.12.0~1700000000~24.04~abcdef1", "commit": "abcdef1"}}
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "candidate"),
                                collected, subject=SUBJECT)
        assert result["verdict"] == "mismatched"
        joined = "; ".join(result["detail"])
        assert "abcdef1" in joined and "33991c1" in joined, \
            "a refusal that does not name the version it wanted is a refusal nobody can act on"

    def test_a_companion_package_with_its_own_stamp_does_not_make_a_correct_box_wrong(self):
        """The stamp rule that makes this split necessary: the daemon is built from its own build.

        A comparator that judged every COSMIC package against the app's declaration would refuse a box that is
        exactly right, and a check that refuses correct runs is a check people stop believing.
        """
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "candidate"),
                                BOX_ON_CANDIDATE_MIXED, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "matched"
        joined = "; ".join(result["detail"])
        assert "966416c" in joined and "not judged" in joined, \
            "the companion is reported, so a reviewer sees what sat next to the subject, and it is called context"
        assert result["found"]["cosmic-settings-daemon"]["installed"].endswith("966416c")

    def test_a_version_match_without_a_declared_commit_says_the_commit_was_not_checked(self):
        expected = {"version": "1.12.0~1795559883~24.04~33991c1"}
        result = builds.compare(expected, BOX_ON_CANDIDATE, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "matched"
        assert "not checked" in "; ".join(result["detail"]), \
            "the record must not imply a commit was compared when none was declared"

    def test_a_subject_that_is_not_installed_is_not_a_match(self):
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "baseline"),
                                {"cosmic-settings": {"installed": "", "candidate": "1.12.0"}},
                                subject=SUBJECT)
        assert result["verdict"] == "mismatched" and "not installed" in "; ".join(result["detail"])

    def test_nothing_declared_is_reported_as_nothing_declared(self):
        result = builds.compare({}, BOX_ON_CANDIDATE, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "not declared", "an absent expectation is not a satisfied one"

    def test_a_box_that_said_nothing_about_the_subject_is_a_collection_gap(self):
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "candidate"),
                                {"gnome-shell": {"installed": "46.0"}}, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "not recorded" and "cannot be checked" in "; ".join(result["detail"])

    def test_a_build_with_no_commit_in_its_version_cannot_confirm_a_declared_commit(self):
        collected = {"cosmic-settings": {"installed": "1.12.0-1", "commit": None}}
        result = builds.compare({"commit": "33991c1"}, collected, subject=SUBJECT)
        assert result["verdict"] == "unverifiable", \
            "not a mismatch, not a match: the two sides have nothing in common to compare"

    def test_a_companion_the_box_never_reported_is_said_and_changes_nothing(self):
        result = builds.compare(builds.declared(DECLARED, "cosmic-settings", "candidate"),
                                {SUBJECT: BOX_ON_CANDIDATE[SUBJECT]}, subject=SUBJECT, context=CONTEXT)
        assert result["verdict"] == "matched"
        assert "cosmic-settings-daemon: not reported by the box" in "; ".join(result["detail"])

    def test_the_refusal_on_a_mismatched_build_cannot_be_switched_off_invisibly(self):
        """No hidden door: the only sanctioned override is the box-switch tick, which moves the machine.

        A `force_build` flag used to sit in this module with nothing in any form, page or document offering it.  A
        reviewer reading `if verdict == "mismatched"` was promised a refusal that one unadvertised key in a job file
        could undo, so the flag is gone and this pin keeps it gone.

        Comments are stripped before the search: the word appears in the code's own explanation of why it is gone,
        and a pin that fails because of a sentence teaches people to delete the sentence instead of the door.
        """
        source = (pathlib.Path(__file__).resolve().parent.parent / "hub" / "worker.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        assert "force_build" not in code, "an override nobody offers is back in the worker"
        assert 'if preflight["verdict"] == "mismatched":' in code, \
            "the refusal branch has to be unconditional; the only branch allowed to continue past a mismatch is " \
            "the box-switch branch above it, which moves the machine and records that it did"
        assert '"mismatched"' in code and "switch_build" in code, \
            "the refusal and the sanctioned alternative both have to be there for the first sentence to mean anything"

    def test_the_build_cell_reads_the_shape_a_run_record_gives_it(self):
        """A run record and an index entry are different shapes, and this module shadowed one over the other.

        Adding a per-item build cell under a name the run page already used silently replaced it: the run page lost its
        "this run predates the hub naming a build" sentence and its verdict badges, and nothing else complained.  The
        other half of that pin read the per-item renderer, `_build_claim`; section 8 retired `/items` and
        `/item/<name>`, and the page that lists an item's verdicts now reads its build column off `entry["side"]` - a
        key the store never writes, so it prints "no build attributed" whatever the index holds.  `_build_claim` is
        still in `hub/render.py` with nothing calling it, and its three sentences reach no page: that half of the pin
        is gone with the claim, not bent into a test of dead code.
        """
        from hub.render import _build_cell

        assert "predates the hub naming a build" in _build_cell({}), "the run page's sentence"
        assert "candidate" in _build_cell({"side": "candidate", "verdict": "matched"})

    @pytest.mark.parametrize("verdict", builds.VERDICTS)
    def test_every_verdict_the_comparator_can_return_is_rendered_in_words(self, verdict):
        """A closed set, and every member of it has a sentence - so no result reaches a page unnamed."""
        meta = {"suite": "cosmic-settings", "build": {"side": "candidate", "verdict": verdict,
                                                      "detail": ["d"], "expected": {}, "found": {}}}
        assert verdict in {"matched", "mismatched", "not declared", "not recorded", "unverifiable"}
        from hub.render import _build_cell

        assert verdict in _build_cell(meta["build"])


class Asked(Handler):
    """A handler with its transport stubbed out, because these pins want the records a form-post writes.

    `Handler.__init__` binds a socket, and `_send`/`_redirect` answer a connection.  Neither is needed to see what
    lands in a job record or a campaign record, so both are replaced here and no socket is opened.
    """

    def __init__(self, hub):
        self.hub = hub
        self.sent = []
        self.redirects = []

    def _send(self, status, body, content_type="text/html; charset=utf-8"):
        self.sent.append(status)

    def _redirect(self, location):
        self.redirects.append(location)


class TestSidesAndDeclarations:
    def test_a_run_that_does_not_say_which_side_is_about_the_candidate(self):
        assert builds.side_of({}) == "candidate"
        assert builds.side_of({"build": "baseline"}) == "baseline"
        assert builds.side_of({"build": "nonsense"}) == "candidate", \
            "an unusable value falls back to the documented default rather than becoming a third side"

    def test_a_declaration_can_be_per_box(self):
        document = {"defaults": {"targets": {"cosmic-settings": {"candidate": {"version": "1.0"}}}},
                    "hosts": {"10.17.91.235": {"targets": {"cosmic-settings":
                                                           {"candidate": {"version": "2.0"}}}}}}
        from hub import config as hubconfig

        assert builds.declared(hubconfig.effective(document, "10.17.90.120"),
                               "cosmic-settings", "candidate") == {"version": "1.0"}
        assert builds.declared(hubconfig.effective(document, "10.17.91.235"),
                               "cosmic-settings", "candidate") == {"version": "2.0"}, \
            "a 24.04 box and a 26.04 box genuinely run different builds"

    def test_a_box_never_receives_the_hub_s_expectation(self):
        from hub import config as hubconfig

        assert "targets" not in hubconfig.for_box(DECLARED), \
            "which build we believe a machine is on is not a setting a suite on it reads"
        assert hubconfig.merge_config(DECLARED, {"bluetooth": {"peer": "pi"}})["bluetooth"] == {"peer": "pi"}

    def test_a_version_or_commit_that_is_not_one_is_refused(self):
        from hub import config as hubconfig

        _, errors = hubconfig.save_defaults({}, {"targets.cosmic-settings.candidate.version": "1.12.0 $x"})
        assert errors and "package version" in errors[0]
        _, errors = hubconfig.save_defaults({}, {"targets.cosmic-settings.candidate.commit": "zzzzzzz"})
        assert errors and "git commit" in errors[0]
        saved, errors = hubconfig.save_defaults({}, {"targets.cosmic-settings.candidate.version":
                                                     "1.12.0~1795559883~24.04~33991c1",
                                                     "targets.cosmic-settings.candidate.commit": "33991c1"})
        assert not errors, saved


class TestThePair:
    def index(self) -> dict:
        return {"sound.volume": [
            {"run_id": "r2", "host": "h", "started": "2026-12-28T21:00:00Z", "verdict": "passed",
             "build": "candidate", "build_verdict": "matched", "suite": "cosmic-settings", "paths": []},
            {"run_id": "r1", "host": "h", "started": "2026-12-27T21:00:00Z", "verdict": "failed",
             "build": "baseline", "build_verdict": "matched", "suite": "cosmic-settings", "paths": []}],
            "time.seconds": [
                {"run_id": "r2", "host": "h", "started": "2026-12-28T21:00:00Z", "verdict": "passed",
                 "build": "candidate", "build_verdict": "matched", "suite": "cosmic-settings", "paths": []}]}

    def test_a_verdict_is_filed_on_a_side_only_when_its_build_was_verified(self):
        """The overclaim this rule exists to stop.

        An index entry from a run that never proved its build - collected before the hub asked, on a side nobody
        declared, or on a box that would not answer `apt-cache policy` - used to default to the candidate side.  The
        dashboard would then have shown today's observation as a claim about the build under test.
        """
        unproven = {"sound.volume": [
            {"run_id": "r9", "host": "h", "started": "2026-12-28T22:00:00Z", "verdict": "passed",
             "build": "candidate", "build_verdict": "not declared", "suite": "cosmic-settings", "paths": []},
            {"run_id": "r8", "host": "h", "started": "2026-12-28T20:00:00Z", "verdict": "passed",
             "suite": "cosmic-settings", "paths": []}]}
        pairs = builds.pair_state(unproven, suite="cosmic-settings")
        assert pairs["sound.volume"]["candidate"] is None and pairs["sound.volume"]["baseline"] is None
        assert pairs["sound.volume"]["unattributed"]["run_id"] == "r9", \
            "the newest unverified verdict is kept, so the page can say a verdict exists and where it stands"
        manifest = {"items": [{"n": 1, "checkbox": "volume", "mode": "automated", "items": ["sound.volume"],
                               "test": "tests/t.py"}]}
        tally = counts(paired(rows(manifest, unproven), unproven, suite="cosmic-settings"))
        assert tally["candidate (B) only"] == 0 and tally["paired on both builds"] == 0
        assert tally["not attributed to a build"] == 1, \
            "counted as its own fact, not folded into a side and not left out"

    def test_an_item_with_one_side_only_is_reported_as_one_side_only(self):
        pairs = builds.pair_state(self.index(), suite="cosmic-settings")
        assert pairs["sound.volume"]["baseline"] and pairs["sound.volume"]["candidate"]
        assert pairs["time.seconds"]["baseline"] is None
        manifest = {"items": [{"n": 1, "checkbox": "volume", "mode": "automated", "items": ["sound.volume"],
                               "test": "tests/t.py"},
                              {"n": 2, "checkbox": "seconds", "mode": "automated", "items": ["time.seconds"],
                               "test": "tests/t.py"}]}
        tally = counts(paired(rows(manifest, self.index()), self.index(), suite="cosmic-settings"))
        assert tally["paired on both builds"] == 1
        assert tally["candidate (B) only"] == 1 and tally["baseline (A) only"] == 0
        assert tally["paired on both builds"] + tally["candidate (B) only"] == 2, \
            "a one-sided item is counted, and counted as one-sided: never folded into the paired total"

    def test_a_checklist_row_carries_both_sides(self):
        manifest = {"items": [{"n": 32, "checkbox": "seconds in the panel", "mode": "automated",
                              "items": ["time.seconds"], "test": "tests/t.py"}]}
        joined = paired(rows(manifest, self.index()), self.index(), suite="cosmic-settings")
        assert joined[0]["sides"]["candidate"]["verdict"] == "passed"
        assert joined[0]["sides"]["baseline"] is None
        assert counts(joined)["candidate (B) only"] == 1


class TestThePages:
    @pytest.fixture
    def store(self, tmp_path):
        return Store(tmp_path / "store")

    def save(self, store: Store, build: dict, *, run_id: str = "r1") -> None:
        store.save_run("10.17.90.120", run_id, {"host": "10.17.90.120", "run_id": run_id,
                                                "suite": "cosmic-settings", "run_status": "passed",
                                                "versions": {}, "build": build})

    def test_a_mismatch_is_said_in_full_on_the_run_page(self, store):
        self.save(store, {"side": "candidate", "verdict": "mismatched",
                          "detail": ["cosmic-settings: commit abcdef1, declared 33991c1 (installed "
                                     "1.12.0~1700000000~24.04~abcdef1)"],
                          "expected": {"version": "1.12.0~1795559883~24.04~33991c1", "commit": "33991c1"},
                          "found": {"cosmic-settings": {"installed": "1.12.0~1700000000~24.04~abcdef1",
                                                        "commit": "abcdef1"}}})
        html = run(store, "10.17.90.120", "r1")
        assert "ran a different build than the one this side declares" in html, \
            "the run page's sentence is `hub.builds.build_claim`'s, the same one the campaign page and both exports " \
            "print - this page used to keep its own wording for the same five facts"
        assert "abcdef1" in html and "33991c1" in html
        assert "B · candidate" in html

    def test_an_undeclared_side_is_stated_rather_than_implied_verified(self, store):
        self.save(store, {"side": "baseline", "verdict": "not declared", "detail": ["nothing is declared"],
                          "expected": {}, "found": {}})
        html = run(store, "10.17.90.120", "r1")
        assert "nothing declares a build for this side" in html
        assert "single observations" in html, "the page has to say what a one-sided run cannot prove"

    def test_an_older_run_says_the_build_was_never_recorded(self, store):
        self.save(store, {})
        assert "predates the hub naming a build" in run(store, "10.17.90.120", "r1")

    def test_each_run_says_what_build_its_verdicts_are_a_claim_about(self, store):
        """Two runs of one item, and the sentence each one owes about its own build.

        The newer run is verified as the baseline build; the older one predates the hub recording builds at all.
        Neither label is inferred: each page prints the record's own answer for the run it is standing on.
        """
        store.save_config(DECLARED)
        for run_id, build, created in (("r2", {"side": "baseline", "verdict": "matched"}, "2026-12-29T00:00:00Z"),
                                       ("r1", {}, "2026-12-20T00:00:00Z")):
            store.save_run("h", run_id, {"host": "h", "run_id": run_id, "suite": "cosmic-settings",
                                         "run_status": "passed", "versions": {}, "build": build})
            directory = store.run_dir("h", run_id) / "bundle"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "manifest.json").write_text(json.dumps(
                {"run_id": run_id, "created": created, "status": "passed", "summary": {},
                 "tests": [{"id": "sound.volume", "status": "passed", "evidence": []}]}), encoding="utf-8")
        assert "A · baseline" in run(store, "h", "r2"), "a verified run names the side its verdicts belong to"
        assert "predates the hub naming a build" in run(store, "h", "r1"), \
            "an unrecorded one says it was never recorded, rather than reading as the default side"
        # What this pin used to assert as well - that the **item** page spelled those two states out verdict by
        # verdict - has no page behind it any more.  `/items` and `/item/<name>` are retired, and the page that shows
        # an item's verdicts now (`/checklists/<suite>/<n>`) reads its build column from `entry["side"]`, a key the
        # store never writes: the index entry's key is `build`.  So every verdict there reads "no build attributed",
        # proved or not, and `render._build_claim`, which wrote the three states, is called by no page.  That is a
        # gap in what the redesign moved, not a claim to bend into passing.

    def test_a_run_that_never_verified_its_build_is_counted_on_neither_side(self, store):
        """The same rule, checked on the page a person actually reads.

        One run, its build check answered `not declared`, two items with verdicts.  Before the fix the store filed
        that run's verdicts under the candidate side by default, and `/coverage` counted them as claims about the build
        under test.  That page said it in a cell of its own - `<span class=note>no verified build</span>`, twice per
        item - and those cells went with the page; the run page's pair note carries the sentence now.
        """
        manifest = {"items": [{"n": 1, "checkbox": "volume", "mode": "automated", "items": ["sound.volume"],
                               "test": "tests/t.py"},
                              {"n": 2, "checkbox": "brightness", "mode": "automated", "items": ["display.brightness"],
                               "test": "tests/t2.py"}]}
        checklists = store.root / "checklists"
        checklists.mkdir(parents=True, exist_ok=True)
        (checklists / "cosmic-settings.json").write_text(json.dumps(manifest), encoding="utf-8")
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "suite": "cosmic-settings", "run_status": "passed",
                                   "versions": {}, "build": {"side": "candidate", "verdict": "not declared"}})
        directory = store.run_dir("h", "r1") / "bundle"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "manifest.json").write_text(json.dumps(
            {"run_id": "r1", "created": "2026-12-29T00:00:00Z", "status": "passed", "summary": {},
             "tests": [{"id": "sound.volume", "status": "passed", "evidence": []},
                       {"id": "display.brightness", "status": "failed", "evidence": []}]}), encoding="utf-8")
        html = run(store, "h", "r1")
        assert "nothing declares a build for this side" in html, "the run says nothing validated it"
        assert "2 item(s) have a verdict whose run never proved which build it was taken on" in html
        assert "not counted on either side of the pair" in html, \
            "the verdicts are kept and labelled as unattributed, not filed on a side and not left out"

    def test_an_index_written_by_the_old_attribution_rule_is_not_answered_from(self, store):
        """A cache is only safe while its entries mean what the reader thinks they mean.

        The index's freshness check compares directory mtimes, which notices a new run and nothing else.  So a store
        upgraded across the attribution fix would keep serving entries the old rule wrote - verdicts defaulted to the
        candidate side - and the overclaim would outlive the code that removed it.  The marker is what makes the
        upgrade actually take effect.
        """
        import time

        from hub.store import INDEX_RULE

        self.save(store, {})
        (store.root / "runs" / "10.17.90.120" / "r1" / "bundle").mkdir(parents=True, exist_ok=True)
        (store.root / "runs" / "10.17.90.120" / "r1" / "bundle" / "manifest.json").write_text(json.dumps(
            {"run_id": "r1", "created": "2026-12-28T00:00:00Z", "status": "passed", "summary": {},
             "tests": [{"id": "sound.volume", "status": "passed", "evidence": []}]}), encoding="utf-8")

        # 1. The rule marker, and nothing else, is what forces the rebuild: this file is stamped clearly after every
        #    bundle on disk, so the mtime check alone calls it fresh.
        fresh = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + 10))
        stale = {"indexed": fresh,
                 "items": {"sound.volume": [{"run_id": "r1", "host": "10.17.90.120", "build": "candidate",
                                             "build_verdict": "", "verdict": "passed", "started": "2026-12-28T00:00:00Z",
                                             "suite": "cosmic-settings", "paths": [], "has_evidence": False,
                                             "folder": "items/sound.volume", "summary": ""}]}}
        (store.root / "runs" / "items.json").write_text(json.dumps(stale), encoding="utf-8")
        entries = store.item_index()["sound.volume"]
        assert entries[0]["build"] == "", \
            "an entry the old rule defaulted to the candidate side must not be answered from"
        assert json.loads((store.root / "runs" / "items.json").read_text())["rule"] == INDEX_RULE, \
            "and the rebuilt index carries the rule it was built with, so the next reader can tell"

        # 2. The marker must not turn the cache off: an index at the current rule is used as written.  The stamp has
        #    to post-date every bundle on disk - `st_mtime` carries sub-second precision while the stamp is
        #    truncated to the second, so a stamp taken in the same second as the bundle reads as stale, and this
        #    half would prove nothing about the cache.
        cached = json.loads((store.root / "runs" / "items.json").read_text())
        cached["indexed"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + 10))
        cached["items"]["sound.volume"][0]["summary"] = "served from the cache"
        (store.root / "runs" / "items.json").write_text(json.dumps(cached), encoding="utf-8")
        assert store.item_index()["sound.volume"][0]["summary"] == "served from the cache", \
            "a current-rule index is still a cache; rebuilding every page would trade one bug for a slow one"

    def test_the_settings_page_declares_both_sides_of_the_pair(self, store):
        store.save_config(DECLARED)
        html = config_page(store, store.load_config())
        assert "Builds under test (A/B)" in html
        for path in ("targets.cosmic-settings.baseline.version", "targets.cosmic-settings.candidate.commit",
                     "targets.system76-power.baseline.version"):
            assert f'name="{path}"' in html, path
        assert "33991c1" in html and "abcdef1" in html, "the declared values are shown, not blanked"

    def test_the_run_form_on_a_campaign_asks_which_side_the_run_is_about(self, store):
        """`/start` is retired: a run is asked for from the campaign that is going to compare it.

        The side is still a choice a person makes and the hub records.  What moved is where the suite comes from -
        the campaign's, not the form's - and the section 8 note in `serve.py` says why.
        """
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        html = campaign_page(store, ident)
        assert 'action="/campaigns/pop-os_cosmic-settings-pr-2378/start"' in html, "the form belongs to the campaign"
        assert "option value=candidate" in html and "option value=baseline" in html, \
            "both sides are offered, so the page still asks which one this run is a claim about"
        assert "name=side" in html and "name=build" not in html, \
            "the choice is a side of the pair, never a build string someone can type in"
        assert "name=suite" not in html, \
            "the suite comes from the campaign: a run whose suite was chosen in a form can be compared against the " \
            "wrong checklist"

    def test_the_campaign_start_handler_records_the_side_and_keeps_the_campaign_s_suite(self, store):
        """The handler behind that form, driven directly: no socket, no ssh, the records it would write.

        `Handler.__init__` binds a socket, so the transport methods are stubbed on a subclass.  What is being pinned is
        what lands in the job record and the campaign record, and neither of those needs a connection or a box.
        """
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]

        hub = Hub(pathlib.Path(__file__).resolve().parents[1], store)
        Asked(hub)._campaign_start(ident, {"host": "10.17.90.120", "user": "system76", "password": "hunter2",
                                           "suite": "system76-power", "side": "baseline",
                                           "tests": '-k "sound_applications"', "switch_build": "1"})
        queued = store.jobs()
        assert len(queued) == 1, queued
        job = queued[0]
        assert job["suite"] == "cosmic-settings", \
            "the suite the form posted is dropped: the campaign's own suite is the one its checklist can answer"
        assert job["build"] == "baseline", "the side chosen on the form is the build this run is a claim about"
        assert job["tests"] == '-k "sound_applications"', "the selection reaches the job exactly as it was typed"
        assert job["campaign"] == ident, "an unclaimed job is a run no campaign will ever compare"
        assert job["pair"] == "" and job["switch_build"] is True, \
            "unticked, a campaign asks for one side, and the box-switch the person made is carried through to it"
        assert store.campaign(ident)["requested_runs"][0]["side"] == "baseline", \
            "the campaign knows which side is in flight, so its page can say so while it is"

    def test_the_pair_tick_reaches_the_job_because_the_worker_still_queues_the_other_side(self, store):
        """Both sides on one box is still available, so the control that asks for it is on the campaign form.

        Measured while retiring the switch page: `hub.worker.queue_follow_up` still builds the second job, the run page
        still tells a reader how to close a one-sided gap, and `Handler._enqueue` still settles the field - but the
        only field named `pair` was on the retired page, so the path had been left reachable from a hand-written job
        record and from no form.  §5.2.4 says the same box or different boxes is the person's call, so the tick moved
        with the form rather than being deleted along with the page.
        """
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        hub = Hub(pathlib.Path(__file__).resolve().parents[1], store)
        Asked(hub)._campaign_start(ident, {"host": "10.17.90.120", "user": "system76", "side": "candidate",
                                           "switch_build": "1"})
        first = store.jobs()[0]
        assert first["pair"] == "", "unticked stays one side per run, which is what the campaign page recommends"
        store.update_job(str(first["id"]), state="done")
        Asked(hub)._campaign_start(ident, {"host": "10.17.90.120", "user": "system76", "side": "candidate",
                                           "switch_build": "1", "pair": "both"})
        second = store.jobs()[-1]
        assert second["pair"] == "other-side", \
            "ticked, the worker's follow-up job is what measures both sides on one box, and it is asked for here"
        assert second["switch_build"] is True, \
            "the follow-up carries the box-switch, because a box left on one side's build is not on the other's"

    def test_a_campaign_page_shows_an_item_s_verdict_on_each_side(self, store, tmp_path):
        """The checkbox-by-checkbox A/B matrix, now on the campaign that measured it.

        `/coverage` said the same thing in a table of its own and is retired.  Its two tally labels - `paired on both
        builds` and `one build only` - are still what `hub.checklist.counts` produces, but no page prints those
        sentences; the campaign's comparison column prints the verdict words instead, which is what is pinned here.
        """
        manifest = {"suite": "cosmic-settings", "source": "example/TESTING.md", "parsed_from": "docs/x.md",
                    "items": [{"n": 1, "checkbox": "volume", "mode": "automated",
                               "items": ["sound.volume"], "test": "tests/t.py"},
                              {"n": 2, "checkbox": "seconds", "mode": "automated",
                               "items": ["time.seconds"], "test": "tests/t2.py"}]}
        checklists = tmp_path / "checklists"
        checklists.mkdir()
        (checklists / "cosmic-settings.json").write_text(json.dumps(manifest), encoding="utf-8")
        digest = hub_checklist.digest(checklists)
        runs = {"r1": [{"id": "sound.volume", "status": "passed", "evidence": []}],
                "r2": [{"id": "sound.volume", "status": "passed", "evidence": []},
                       {"id": "time.seconds", "status": "failed", "evidence": []}]}
        sides = {"r1": {"side": "baseline", "verdict": "matched"},
                 "r2": {"side": "candidate", "verdict": "matched"}}
        for run_id, tests in runs.items():
            store.save_run("h", run_id, {"host": "h", "run_id": run_id, "suite": "cosmic-settings",
                                         "run_status": "passed", "versions": {}, "build": sides[run_id],
                                         "checklist": {"digest": digest,
                                                       "suites": {"cosmic-settings": {"items": 2}}}})
            directory = store.run_dir("h", run_id) / "bundle"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "manifest.json").write_text(json.dumps(
                {"run_id": run_id, "created": run_id, "status": "passed", "summary": {}, "tests": tests}),
                encoding="utf-8")
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        assert campaign_records.choose_baseline(store, ident, host="h", run_id="r1", current_digest=digest)["ok"]
        assert campaign_records.add_candidate(store, ident, host="h", run_id="r2")["ok"]
        html = campaign_page(store, ident, checklists=checklists)
        assert "baseline (A)" in html and "candidate (B)" in html, "the table says which column is which side"
        assert "passed on both sides" in html, "the checkbox both sides recorded is a comparison, not two facts"
        assert "candidate only" in html and "the baseline side recorded nothing" in html, \
            "the item with a verdict on one side is still listed, and named as one-sided rather than as a pass"


    def test_an_item_page_names_the_side_of_every_verdict_it_lists(self, store, tmp_path):
        """Criterion 8, on the page that lists verdicts one at a time instead of counting them.

        Measured while retargeting the retired `/item` pins: that row read `entry.get("side")`, a key this store has
        never written - the item index carries `build` and `build_verdict` - so every verdict row on an item page read
        "no build attributed", whether the run had proved its build or not, and a reviewer could not tell a proved
        verdict from an unproved one anywhere but on a campaign page.  The renderer that reads the right keys
        (`_build_claim`) was sitting in `hub/render.py` with no caller at all.
        """
        manifest = {"suite": "cosmic-settings", "source": "example/TESTING.md", "parsed_from": "docs/x.md",
                    "items": [{"n": 1, "checkbox": "volume", "mode": "automated",
                               "items": ["sound.volume"], "test": "tests/t.py"}]}
        checklists = tmp_path / "checklists"
        checklists.mkdir()
        (checklists / "cosmic-settings.json").write_text(json.dumps(manifest), encoding="utf-8")
        for run_id, build in (("r-proved", {"side": "baseline", "verdict": "matched"}),
                              ("r-unproved", {"side": "candidate", "verdict": "unverifiable"}),
                              ("r-old", {})):
            store.save_run("h", run_id, {"host": "h", "run_id": run_id, "suite": "cosmic-settings",
                                         "run_status": "passed", "versions": {}, "build": build})
            directory = store.run_dir("h", run_id) / "bundle"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "manifest.json").write_text(json.dumps(
                {"run_id": run_id, "created": run_id, "status": "passed", "summary": {},
                 "tests": [{"id": "sound.volume", "status": "passed", "evidence": []}]}), encoding="utf-8")
        html = checklist_item(store, "cosmic-settings", "1", checklists=checklists)
        assert "A · baseline" in html, \
            "the run whose box confirmed the declared build is named as that side, on the row that recorded it"
        assert "B · candidate" in html and "unverifiable" in html, \
            "a side named but never proved says it was never proved: the side is not the same claim as the proof"
        assert "build not recorded" in html, \
            "a run collected before the hub asked a box what it was running keeps that fact on its row"
        assert "no build attributed" not in html, \
            "the sentence the broken row printed for all three cases; it is not a state this hub records"


class TestWhichSideTheBoxIsOn:
    def test_a_box_on_one_declared_side_is_named(self):
        assert builds.which_side(DECLARED, "cosmic-settings", BOX_ON_CANDIDATE) == "candidate"

    def test_a_box_on_neither_side_is_not_guessed(self):
        other = {"cosmic-settings": {"installed": "1.12.0~1600000000~24.04~0000000", "commit": "0000000"}}
        assert builds.which_side(DECLARED, "cosmic-settings", other) == "", \
            "naming a side the box is not on would put a run's verdicts under the wrong build"

    def test_two_identical_declarations_cannot_be_told_apart(self):
        same = {"defaults": {"targets": {"cosmic-settings": {
            "baseline": {"commit": "33991c1"}, "candidate": {"commit": "33991c1"}}}}}
        assert builds.which_side(same, "cosmic-settings", BOX_ON_CANDIDATE) == "", \
            "if A and B are declared the same build, nothing on the box can tell them: that is a settings fault " \
            "and the page has to be able to say so"

    def test_nothing_collected_is_not_a_side(self):
        assert builds.which_side(DECLARED, "cosmic-settings", None) == ""


class TestThePairJobs:
    @pytest.fixture
    def store(self, tmp_path):
        store = Store(tmp_path / "store")
        store.save_config(DECLARED)
        return store

    def job(self, **changes):
        base = {"id": "job-a", "host": "10.17.90.120", "user": "system76", "suite": "cosmic-settings",
                "tests": "audio or sound", "build": "candidate", "pair": "other-side", "switch_build": True}
        base.update(changes)
        return base

    def test_a_pair_job_queues_the_other_side_as_its_own_job(self, store):
        from hub.worker import queue_follow_up

        follow = queue_follow_up(store, self.job(), {"run_id": "20261228T211506Z-bcc05f"})
        assert follow and follow["build"] == "baseline"
        assert follow["parent_job"] == "job-a" and follow["switch_build"] is True
        assert store.job(follow["id"])["state"] == "queued", \
            "the second side has to be a job the store can see, not a promise inside a finished one"

    def test_a_run_that_produced_no_bundle_does_not_queue_a_comparison(self, store):
        from hub.worker import queue_follow_up

        assert queue_follow_up(store, self.job(), {"run_id": None}) is None, \
            "a run that never launched says nothing about a build: switching the machine to compare against it " \
            "would hide the reason it failed"

    def test_a_single_sided_job_queues_nothing(self, store):
        from hub.worker import queue_follow_up

        assert queue_follow_up(store, self.job(pair=""), {"run_id": "x"}) is None

    def test_a_pair_without_the_switch_tick_says_who_moves_the_box(self, store):
        from hub.worker import queue_follow_up

        follow = queue_follow_up(store, self.job(switch_build=False), {"run_id": "x"})
        assert "by hand" in follow["note"], \
            "the job record has to say that nobody authorised the hub to touch this machine's packages"

    def test_the_hub_refuses_to_install_a_build_nobody_declared(self, store):
        from hub.worker import install_build

        record = install_build(store, self.job(), host="10.17.90.120", user="system76",
                               suite="system76-power", to_side="baseline")
        assert record["ok"] is False and record["rc"] == 2
        assert "no version is declared" in record["note"] and "system76-power" in record["note"], \
            "an install the hub could not justify is refused before any ssh, and the reason names the package"

    def test_a_box_that_will_not_take_the_install_is_reported_and_never_rebooted(self, store):
        """Drives the real ssh path against a host that refuses, so the failure path is executed, not imagined.

        Same approach as the settings-push pin: a function whose tests all return early is untested whatever the
        coverage number says.  What matters here is that a failed install stops - the box is not rebooted, and the
        run does not proceed on a build nobody declared.
        """
        from hub.worker import install_build

        record = install_build(store, self.job(), host="127.0.0.1", user="nobody-not-this-box",
                               suite="cosmic-settings", to_side="baseline")
        assert record["ok"] is False and record["rc"] != 0
        assert "reboot" not in record, "a box that was not moved must not be rebooted"
        assert record["wanted"] == "1.12.0~1700000000~24.04~abcdef1"

    def with_held_package(self, store, name: str = "", *, publish: bool = True) -> str:
        """Declare a held `.deb` for the baseline side, and publish it under Settings' 'Files the boxes fetch' only
        when asked."""
        document = json.loads(json.dumps(DECLARED))
        leaf = document["defaults"]["targets"]["cosmic-settings"]["baseline"]
        if name and publish:
            (store.resource_dir() / name).write_bytes("not really a package".encode())
        leaf["deb"] = name
        store.save_config(document)
        return name

    def test_a_held_package_that_was_never_published_stops_the_pair_with_that_sentence(self, store):
        """The measured lab limit, made into a sentence instead of an apt error.

        `apt-cache madison` on the 24.04 box lists one version of each package, so the only way an A side exists is
        a file somebody kept.  If the Settings page names one the hub has not published, the answer is "publish it
        first" - not an install of something adjacent, and not an ssh to the box to find out.
        """
        from hub.worker import install_build

        self.with_held_package(store, "cosmic-settings_1.12.0~1700000000~24.04~abcdef1_amd64.deb",
                               publish=False)
        record = install_build(store, self.job(), host="10.17.90.120", user="system76",
                               suite="cosmic-settings", to_side="baseline")
        assert record["ok"] is False and record["rc"] == 12
        assert "does not hold" in record["note"] and "Settings page" in record["note"], \
            "the refusal names the page a person has to act on - the switch page and the Resources page are both gone"
        note_section = "Files the boxes fetch"
        assert note_section in record["note"], "the note quotes the section it means"
        assert note_section in config_page(store, store.load_config()), \
            "and that section is a heading the Settings page really prints: a refusal that sends a reader to a page " \
            "this hub retired is an instruction they cannot follow"

    def test_a_published_held_package_is_carried_to_the_box_before_anything_is_installed(self, store):
        from hub.worker import install_build

        name = self.with_held_package(store, "cosmic-settings_1.12.0~1700000000~24.04~abcdef1_amd64.deb")
        record = install_build(store, self.job(), host="127.0.0.1", user="nobody-not-this-box",
                               suite="cosmic-settings", to_side="baseline")
        assert record["held"] == name and record["ok"] is False
        assert "could not copy" in record["note"], \
            "the file goes over first, so a box is never told to install a path that is not there"
        assert "reboot" not in record

    def test_a_held_package_name_is_a_file_and_never_a_path(self):
        from hub import config as hubconfig

        saved, errors = hubconfig.save_defaults({}, {"targets.cosmic-settings.baseline.deb":
                                                     "cosmic-settings_1.12.0~1795559883~24.04~33991c1_amd64.deb"})
        assert not errors, saved
        for bad in ("../../etc/passwd", "/home/system76/x.deb", "cosmic-settings.deb; rm -rf /", "not-a-package"):
            saved, errors = hubconfig.save_defaults({}, {"targets.cosmic-settings.baseline.deb": bad})
            assert errors, f"{bad!r} must not be storable as a package name"

    def test_the_page_names_the_held_file_rather_than_an_apt_command_that_cannot_work(self, store):
        from hub import builds

        name = "cosmic-settings_1.12.0~1795559883~24.04~33991c1_amd64.deb"
        assert builds.install_hint("cosmic-settings", "1.12.0~1795559883~24.04~33991c1", held=name) \
            == f"sudo dpkg -i {name}"
        assert "apt install" in builds.install_hint("cosmic-settings", "1.12.0~1795559883~24.04~33991c1"), \
            "with no held package declared, the archive command is still what a person would run"

    def test_rsync_without_stated_options_still_uses_the_hub_s_own_link(self):
        """A crash in a helper is a lab job lost halfway, so the default is pinned.

        `install_build` calls the transport with the job's options; a caller that passes nothing must get the hub's
        defaults (including its stated source address), not a TypeError inside an ssh job.
        """
        from hub.worker import rsync_transport, ssh_options

        assert rsync_transport(None) == "ssh " + " ".join(ssh_options())
        assert rsync_transport(["-b", "10.17.90.225"]) == "ssh -b 10.17.90.225"


    def test_a_run_page_points_at_a_page_that_exists_when_it_says_how_to_close_a_gap(self, store):
        """The gap sentence is an instruction, so it has to name a page a reader can actually open.

        The retired wording sent a person to "the submit form", which answers 410 with a reason now.  The replacement
        quotes the campaign block in the words that block prints - and a run no campaign owns is told that plainly,
        because pointing at a campaign that does not exist would be the same mistake in the other direction.
        """
        store.save_config(DECLARED)
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "versions": {},
                                              "build": {"side": "candidate", "verdict": "matched", "detail": [],
                                                        "expected": {}, "found": {}}})
        html = run(store, "10.17.90.120", "r1")
        assert "To close a gap, this box has to be on" in html
        for retired in ("submit form", "Resources page", "/start", "/submit"):
            assert retired not in html, f"the page tells a reader to use {retired}, which this hub retired"
        assert "No campaign owns this run" in html, \
            "and the run is told what it actually is: a run outside a campaign has nothing to ask"

    def test_a_campaign_s_own_run_is_sent_to_the_block_that_asks_for_a_run(self, store):
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        store.save_run("10.17.90.120", "r1", {"host": "10.17.90.120", "run_id": "r1", "suite": "cosmic-settings",
                                              "run_status": "passed", "versions": {}, "campaign": ident,
                                              "build": {"side": "candidate", "verdict": "matched", "detail": [],
                                                        "expected": {}, "found": {}}})
        html = run(store, "10.17.90.120", "r1")
        assert "Ask the campaign this run belongs to" in html and "Start a run from this campaign" in html, \
            "the instruction names the block by the words the campaign page prints, not by a route"
        assert "No campaign owns this run" not in html, "a run that has an owner is not told it does not"


class TestThePagesSayTheSide:
    @pytest.fixture
    def store(self, tmp_path):
        return Store(tmp_path / "store")

    def test_the_campaign_run_form_names_the_switch_and_the_password_it_asks_for(self, store):
        """The tick that lets the hub touch a box's software is still an explicit, described choice.

        Section 8 retired `/start`, which is where these controls were typed.  The campaign page's run form carries the
        switch and the password, and says what ticking the switch authorises.
        """
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        html = campaign_page(store, ident)
        assert "name=switch_build" in html and "name=password" in html and "name=tests" in html
        assert "is the only way the hub changes a box" in html, \
            "the page says what ticking the box actually authorises"
        assert "refused before anything is armed" in html and "move the box by hand" in html, \
            "and what happens when the box is not on the declared build and nobody ticked it"
        assert "not something this hub does yet" not in html, \
            "the sentence that said the hub cannot freshen an overlay must not outlive the feature"
        # One half of this pin has no control behind it any more: the form no longer spells out the
        # `apt-get install --allow-downgrades` command.  `builds.install_hint` still writes it, and it reaches the job
        # record and the run page's gap sentence rather than a form.  The reprovision sentence `/start` carried ("if it
        # says so") now belongs to the box page, which `tests/test_hub_provisioning.py` pins.

    def test_the_run_form_carries_both_ticks_the_switch_page_used_to_offer(self, store):
        """Two controls came here with the form, and both are pinned because deleting a page loses its controls quietly.

        `pair` - one job, then its other side on the same box - is what §5.2.4's "same box or different boxes" means in
        practice, and the worker still queues that second job; if the form did not offer it, the path would live only in
        a hand-written job record.  The selection warning is here for the same reason: the hub passes `-k ...` through
        untouched, and a form that hides that turns a typo into a run with nothing to report.
        """
        store.save_config(DECLARED)
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        html = campaign_page(store, ident)
        assert "name=pair" in html and "then the other side, on this same" in html, \
            "the pair tick is on the only form that asks for a run"
        assert "its own job after" in html and "which job it was started" in html, \
            "and the page says the second side is a second job, attributed to the one that asked for it"
        assert "handed to the harness" in html and "as written" in html, \
            "the selection is passed through verbatim, and the form says so where it is typed"

    def test_the_run_page_says_which_build_it_left_the_box_on(self, store):
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "suite": "cosmic-settings",
                                   "run_status": "passed", "versions": {}, "left_on": "baseline",
                                   "build": {"side": "baseline", "verdict": "matched",
                                             "subject": "cosmic-settings", "detail": ["d"],
                                             "expected": {}, "found": {}}})
        html = run(store, "h", "r1")
        assert "After this run the box is on" in html and "A · baseline" in html

    def test_an_unidentifiable_left_build_is_said_as_unidentifiable(self, store):
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "suite": "cosmic-settings",
                                   "run_status": "passed", "versions": {}, "left_on": "",
                                   "build": {"side": "candidate", "verdict": "matched", "detail": [],
                                             "expected": {}, "found": {}}})
        assert "matches neither declared side" in run(store, "h", "r1")

    def test_an_older_run_says_its_left_build_was_never_recorded(self, store):
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "suite": "cosmic-settings",
                                   "run_status": "passed", "versions": {},
                                   "build": {"side": "candidate", "verdict": "matched", "detail": [],
                                             "expected": {}, "found": {}}})
        assert "was not recorded for this run" in run(store, "h", "r1")

    def test_a_box_page_shows_the_side_and_the_refused_switch(self, store):
        """A switch the hub tried, and the box refused, is reported on the page about that box.

        This job arrived through no campaign, so it is the box's request to carry - and the failure is a fact about
        that machine's packages.
        """
        store.create_job({"id": "job-b", "state": "failed", "host": "10.17.90.120", "suite": "cosmic-settings",
                          "build": "baseline",
                          "build_switch": {"ok": False, "rc": 12, "subject": "cosmic-settings",
                                           "wanted": "1.12.0~1700000000~24.04~abcdef1",
                                           "note": "the archive does not carry cosmic-settings="
                                                   "1.12.0~1700000000~24.04~abcdef1: that side cannot be "
                                                   "installed on this box"}})
        html = box(store, "10.17.90.120")
        assert "A · baseline" in html
        assert "the archive does not carry" in html, \
            "a side that cannot be obtained is a lab fact, and it belongs on the page rather than in a log"


class TestWhatASurfaceSaysAboutARunsBuild:
    """One wording for what a run proved about its own build, on the page and in both documents.

    A build claim is not a verdict: it is what the hub can say about the machine a verdict was measured on.  That is
    why these sentences live in `hub.builds` next to the function that produces the word, and why the criterion-5 badge
    gate does not cover them - a page prints the word as `<code>`, a machine fact, with the sentence beside it.
    """

    @pytest.fixture
    def store(self, tmp_path):
        return Store(tmp_path / "store")

    def campaign_with(self, store, verdict: str) -> str:
        """A campaign whose candidate side carries this build answer, written as the record layer writes it."""
        ident = campaign_records.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378",
                                              suite="cosmic-settings")["id"]
        record = store.campaign(ident)
        brief = {"host": "10.17.90.120", "run_id": "run-a", "suite": "cosmic-settings",
                 "started": "2026-12-31T09:00:00+0000", "version": "1.12.0~1798041764~24.04~93fdf5e",
                 "build_verdict": "matched", "checklist_digest": "abc", "has_bundle": True, "source": "picked"}
        record["baseline"] = brief
        record["candidate_runs"] = [{**brief, "host": "10.17.91.235", "run_id": "run-b", "build_verdict": verdict}]
        store.save_campaign(record)
        return ident

    def test_every_build_answer_this_hub_writes_has_a_sentence(self):
        """No build word the checker can return is allowed to print nothing.

        `compare_build` answers with one of five words; a sixth would be a bug in this pin's own list, which is why the
        lookup falls back to a sentence rather than to an empty string.
        """
        written = ("matched", "mismatched", "unverifiable", "not recorded", "not declared", "")
        assert set(written) == set(builds.BUILD_SENTENCE), \
            "the table of sentences and the words the checker emits have to be the same set"
        for word in written:
            assert builds.build_claim(word).strip(), f"{word!r} would print nothing"
        assert len({builds.build_claim(word) for word in written}) == len(written), \
            "five different facts about a box, five different sentences: one wording for several of them loses which " \
            "one happened"
        assert "does not recognise" in builds.build_claim("mismatch"), \
            "a record this code cannot read is a fact worth saying, not a silence"

    def test_the_campaign_page_says_what_a_side_proved_about_its_build(self, store):
        """The affirmative is printed too: the absence of a warning is not how a reader learns a build was verified."""
        html = campaign_page(store, self.campaign_with(store, "matched"))
        assert "build claim <code>matched</code>: this run proved it ran the build this side declares" in html

    def test_the_campaign_page_names_the_kind_of_build_absence(self, store):
        """Each absence is a different fact about the box, and the page says which one it is holding."""
        for word, phrase in (("mismatched", "ran a different build"),
                             ("unverifiable", "could not tell which build"),
                             ("not recorded", "never answered the version question"),
                             ("not declared", "nothing declares a build"),
                             ("", "never recorded a build verdict")):
            html = campaign_page(store, self.campaign_with(store, word))
            assert f"build claim <code>{word or 'none in this record'}</code>" in html, word
            assert phrase in html, (word, phrase)
            assert f'class="badge b-{word}"' not in html, \
                "a build claim is not a verdict, so it may not join the glossary's badge vocabulary either"


    def test_the_glossary_defines_every_build_answer_a_page_can_print(self):
        """A word three surfaces print has a definition a reader can find - kept apart from the badge vocabulary.

        Criterion 9 makes the glossary the only status vocabulary on the site, and these words are deliberately not
        part of it.  They still appear on a campaign page, a run page and in both exports, so they need a place where
        their meaning is written down and where the difference from a verdict is said out loud.
        """
        page = glossary_page()
        assert "What the hub can say about a run's build" in page
        assert "not verdicts and never appear in a badge" in page
        for word in builds.BUILD_SENTENCE:
            assert f"<code>{word or 'none in this record'}</code>" in page, word
            assert f'class="badge b-{word}"' not in page, \
                "defined here as a machine fact, never as a status badge"


class TestTheRunIdIsTheNewRun:
    """A pointer that did not move is not a run.

    Measured 2026-12-29, job-20261229T072509Z: a bare `touchpad` selection reached pytest as a path, matched
    nothing, and lab-run.sh said `NO TESTS COLLECTED` in words - but its own pointer-before line carried an
    old bundle id, and taking the last id in the output collected that stale bundle as if it were the new run
    (which then surfaced on /coverage with hits nobody earned).
    """

    POINTER = "/home/system76/gui-testing/artifacts/20261229T072116Z-1020c6"

    def test_a_pointer_that_did_not_move_is_not_a_run(self):
        from hub.worker import new_run_id
        out = (f"### pointer before this run: {self.POINTER}\n"
               "VERDICT: NO TESTS COLLECTED - the selection matched nothing, so no bundle exists. "
               "Selection was: touchpad\n")
        assert new_run_id(out, self.POINTER) is None, ("the only id in the output is the pointer the job "
                                                       "started from - collecting it files yesterday's "
                                                       "evidence under today's job")

    def test_a_new_bundle_named_after_the_pointer_is_the_run(self):
        from hub.worker import new_run_id
        out = (f"### pointer before this run: {self.POINTER}\n"
               "watcher: run finished /home/system76/gui-testing/artifacts/20261229T073500Z-ab12cd\n")
        assert new_run_id(out, self.POINTER) == "20261229T073500Z-ab12cd"

    def test_no_id_anywhere_is_no_run(self):
        from hub.worker import new_run_id
        assert new_run_id("Connection to 10.17.90.120 closed by remote host.", None) is None


class TestTheSelectionFieldMeansWhatTheWorkerDoes:
    """The selection is forwarded as typed, and the record and the page print what was typed.

    The old placeholder showed a bare `audio or sound` under a label naming -k, and the field is forwarded
    verbatim - the bare phrase became a pytest path, matched nothing, and is what produced the incident
    `TestTheRunIdIsTheNewRun` pins.
    """

    def test_the_worker_passes_the_selection_through_and_records_that_same_string(self):
        """No quoting and no rewriting: what the field held is the argument the box gets, and the record's answer."""
        repo = pathlib.Path(__file__).resolve().parents[1]
        source = (repo / "hub" / "worker.py").read_text()
        assert '"scripts/lab-run.sh", target, run_name, tests]' in source, \
            "the selection goes over as one argument, so a -k expression arrives as a -k expression and not as a path"
        assert '"selection": tests or None' in source, \
            "the run record stores that same string: a page that showed only the suite would make a -k run and a " \
            "whole-suite run of the same suite look like repeats of each other"

    def test_a_run_page_prints_the_selection_it_was_given(self, store):
        """The surviving half of the old warning, on the page that has to be readable years later.

        `/start` carried a sentence saying its selection field was passed verbatim.  No page says that sentence now,
        so it is not pinned; what is pinned is the fact the sentence existed to protect - that a run says which tests
        it ran.  The quotes arrive as `&quot;` because this is element text, the opposite of the placeholder attribute
        the retired pin had to leave unquoted (measured at the deploy gate, 2026-12-29).
        """
        store.save_run("h", "r1", {"host": "h", "run_id": "r1", "suite": "cosmic-settings",
                                   "run_status": "passed", "versions": {}, "selection": '-k "audio or sound"'})
        html = run(store, "h", "r1")
        assert '-k &quot;audio or sound&quot;' in html, \
            "the selection reaches the page character for character, quoting and all"
        assert "no selection recorded" not in html, \
            "a run that says what it was asked for must not also say it was asked for nothing"


class TestTheAskListIsTheSuitesOwn:
    """Which packages a run record asks `apt-cache policy` about, and the one package list a suite may claim.

    Asked on 2026-12-30, from a deployed cosmic-settings run page that listed `cosmic-panel` and `system76-power`
    among the run's packages: "this is the cosmic-settings tests so it should not be mentioning cosmic-panel or
    system76-power".  The hub had asked every run the same global list, so the page was reporting a collection
    choice as if it were the run's subject.  Fixing only the page would have left new records wrong, so the fix is
    in what gets asked - which is why this pin reads the collect sources, not just the table.
    """

    def test_a_cosmic_settings_run_asks_its_subject_and_its_daemon(self):
        assert builds.subject_for("cosmic-settings") == "cosmic-settings"
        assert builds.context_for("cosmic-settings") == CONTEXT, \
            "the daemon is the one package with a measured reason to be beside the settings app"
        assert builds.packages_for("cosmic-settings") == ("cosmic-settings", "cosmic-settings-daemon")

    def test_a_power_run_asks_only_about_power(self):
        assert builds.packages_for("system76-power") == ("system76-power",)

    def test_an_unknown_suite_asks_the_general_list_rather_than_a_guess(self):
        """`packages_for` guesses for an unknown suite; a collect must not write that guess into a record."""
        assert builds.collect_packages("cosmic-settings") == builds.packages_for("cosmic-settings")
        assert builds.collect_packages("bluetooth") is None, \
            "None means the store's general list: a record naming guessed packages would present a guess as an ask"

    def test_the_collects_ask_the_suites_packages_and_record_that_command(self):
        """Both places a run record's version block comes from, and the hand-run collect."""
        from pathlib import Path
        repo = Path(__file__).resolve().parents[1]
        for name in ("hub/worker.py", "hub/cli.py"):
            source = (repo / name).read_text()
            assert "collect_packages" in source, f"{name} builds a run record without scoping the ask to its suite"
            assert "version_evidence(host, user, options=options)" not in source \
                and "version_evidence(host, user)" not in source, \
                f"{name} still has a collect that asks the global list for a suite run"
            assert "version_evidence_text(packages) if packages" in source, \
                "the command recorded is the command run, not the hub's default one"
