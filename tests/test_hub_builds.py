"""The A/B pair: a run names the build it is a claim about, and the hub checks the box against that claim.

A regression checklist is a comparison.  These pins exist because the easy mistake in this feature is a confident
page: "matched" when nothing was declared, a single-sided item counted as a comparison, or a verdict collected
from a box that is on a different build than the one being reported.  Each of those is a wrong claim about the
software under test, which is exactly what this project is not allowed to produce.
"""
from __future__ import annotations

import json

import pytest

from hub import builds
from hub.checklist import counts, paired, rows
from hub.render import config_page, coverage, item, items, jobs, run, start
from hub.store import Store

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
        import pathlib

        source = (pathlib.Path(__file__).resolve().parent.parent / "hub" / "worker.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#"))
        assert "force_build" not in code, "an override nobody offers is back in the worker"
        assert 'if preflight["verdict"] == "mismatched":' in code, \
            "the refusal branch has to be unconditional; the only branch allowed to continue past a mismatch is " \
            "the box-switch branch above it, which moves the machine and records that it did"
        assert '"mismatched"' in code and "switch_build" in code, \
            "the refusal and the sanctioned alternative both have to be there for the first sentence to mean anything"

    def test_the_two_build_renderers_read_the_two_shapes_they_are_given(self):
        """A run record and an index entry are different facts, and this module shadowed one over the other.

        Adding a per-item build cell under a name the run page already used silently replaced it: the run page lost
        its "this run predates the hub naming a build" sentence and its verdict badges, and nothing else complained.
        """
        from hub.render import _build_cell, _build_claim

        assert "predates the hub naming a build" in _build_cell({}), "the run page's sentence"
        assert "candidate" in _build_cell({"side": "candidate", "verdict": "matched"})
        assert _build_claim({"build": "candidate", "build_verdict": "matched"}).count("candidate") == 1
        assert "build not recorded" in _build_claim({}), "an index entry with no build says so"
        assert "not declared" in _build_claim({"build": "baseline", "build_verdict": "not declared"}), \
            "a named side that was never verified is shown as named and unverified"

    @pytest.mark.parametrize("verdict", builds.VERDICTS)
    def test_every_verdict_the_comparator_can_return_is_rendered_in_words(self, verdict):
        """A closed set, and every member of it has a sentence - so no result reaches a page unnamed."""
        meta = {"suite": "cosmic-settings", "build": {"side": "candidate", "verdict": verdict,
                                                      "detail": ["d"], "expected": {}, "found": {}}}
        assert verdict in {"matched", "mismatched", "not declared", "not recorded", "unverifiable"}
        from hub.render import _build_cell

        assert verdict in _build_cell(meta["build"])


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
        assert "not on the build this run was supposed to be about" in html
        assert "abcdef1" in html and "33991c1" in html
        assert "B · candidate" in html

    def test_an_undeclared_side_is_stated_rather_than_implied_verified(self, store):
        self.save(store, {"side": "baseline", "verdict": "not declared", "detail": ["nothing is declared"],
                          "expected": {}, "found": {}})
        html = run(store, "10.17.90.120", "r1")
        assert "No build is declared for this side" in html
        assert "single observations" in html, "the page has to say what a one-sided run cannot prove"

    def test_an_older_run_says_the_build_was_never_recorded(self, store):
        self.save(store, {})
        assert "predates the hub naming a build" in run(store, "10.17.90.120", "r1")

    def test_an_item_page_names_the_build_behind_each_verdict(self, store):
        """The item axis reads verdicts one at a time, so it has to say what each was a claim about.

        Two runs for one item: the newer one verified as the baseline build, the older one from before the hub
        recorded builds.  Neither label is inferred.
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
        detail = item(store, "sound.volume")
        assert "A · baseline" in detail and "build not recorded" in detail
        assert "which build" in detail and "which build" in items(store)

    def test_the_coverage_page_never_files_an_unverified_run_on_a_build(self, store):
        """The same rule, checked on the page a person actually reads.

        One run, its build check answered `not declared`, two items with verdicts.  Before the fix the store filed
        that run's verdicts under the candidate side by default, and `/coverage` counted them as claims about the
        build under test.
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
        html = coverage(store, checklists=checklists)
        assert "not attributed to a build" in html
        cells = html.count("<span class=note>no verified build</span>")
        assert cells == 4, \
            "both side cells of both items say the verdict has no build behind it, rather than reading as unrun"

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

    def test_the_submit_form_asks_which_side_a_run_is_about(self, store):
        html = start(store)
        assert 'name=build' in html and "A · baseline" in html and "B · candidate" in html

    def test_the_coverage_page_shows_an_item_s_verdict_on_each_side(self, store, tmp_path):
        manifest = {"suite": "suite", "source": "example/TESTING.md", "parsed_from": "docs/x.md",
                    "items": [{"n": 1, "checkbox": "volume", "mode": "automated",
                               "items": ["sound.volume"], "test": "tests/t.py"},
                              {"n": 2, "checkbox": "seconds", "mode": "automated",
                               "items": ["time.seconds"], "test": "tests/t2.py"}]}
        checklists = tmp_path / "checklists"
        checklists.mkdir()
        (checklists / "cosmic-settings.json").write_text(json.dumps(manifest), encoding="utf-8")
        runs = {"r1": [{"id": "sound.volume", "status": "passed", "evidence": []}],
                "r2": [{"id": "sound.volume", "status": "passed", "evidence": []},
                       {"id": "time.seconds", "status": "failed", "evidence": []}]}
        sides = {"r1": {"side": "baseline", "verdict": "matched"},
                 "r2": {"side": "candidate", "verdict": "matched"}}
        for run_id, tests in runs.items():
            store.save_run("h", run_id, {"host": "h", "run_id": run_id, "suite": "cosmic-settings",
                                         "run_status": "passed", "versions": {}, "build": sides[run_id]})
            directory = store.run_dir("h", run_id) / "bundle"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "manifest.json").write_text(json.dumps(
                {"run_id": run_id, "created": run_id, "status": "passed", "summary": {}, "tests": tests}),
                encoding="utf-8")
        html = coverage(store, checklists=checklists)
        assert "A · baseline" in html and "B · candidate" in html
        assert "paired on both builds" in html and "one build only" in html
        assert "seconds" in html, "the item with a verdict on one side only is still listed, as one-sided"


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
        """Declare a held `.deb` for the baseline side, and publish it on the Resources page only when asked."""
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
        assert "does not hold" in record["note"] and "Resources page" in record["note"]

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


class TestThePagesSayTheSide:
    @pytest.fixture
    def store(self, tmp_path):
        return Store(tmp_path / "store")

    def test_the_submit_form_asks_for_both_sides_and_names_the_switch(self, store):
        html = start(store)
        assert "name=pair" in html and "name=switch_build" in html and "name=password" in html
        assert "apt-get install --allow-downgrades" in html, \
            "the page says what ticking the box actually authorises"
        assert "reprovision" in html and "if it says so" in html, \
            "the page says the overlay action exists and that it depends on what the box reports"
        assert "not something this hub does yet" not in html, \
            "the sentence that said the hub cannot freshen an overlay must not outlive the feature"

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

    def test_the_jobs_page_shows_the_side_and_the_switch_result(self, store):
        store.create_job({"id": "job-b", "state": "failed", "host": "10.17.90.120", "suite": "cosmic-settings",
                          "build": "baseline",
                          "build_switch": {"ok": False, "rc": 12, "subject": "cosmic-settings",
                                           "wanted": "1.12.0~1700000000~24.04~abcdef1",
                                           "note": "the archive does not carry cosmic-settings="
                                                   "1.12.0~1700000000~24.04~abcdef1: that side cannot be "
                                                   "installed on this box"}})
        html = jobs(store)
        assert "A · baseline" in html
        assert "the archive does not carry" in html, \
            "a side that cannot be obtained is a lab fact, and it belongs on the page rather than in a log"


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
    """The form must describe the field as the worker passes it: verbatim, -k included.

    The old placeholder showed a bare `audio or sound` under a label naming -k, and the field is forwarded
    verbatim - the bare phrase became a pytest path, matched nothing, and is what produced the incident
    `TestTheRunIdIsTheNewRun` pins.
    """

    def test_the_start_page_shows_the_verbatim_shape(self, tmp_path):
        """The selection field's warning lives where the selection is typed - on `/start` since 2026-12-30."""
        from hub.render import start
        from hub.store import Store
        html = start(Store(tmp_path / "store"))
        assert "passed verbatim" in html
        assert '-k "audio or sound"' in html, ("the placeholder is the real working value, quoting and all - "
                                               "the attribute is single-quoted in the source, so demanding "
                                               "&quot; here pinned my own assumption about escaping, not what "
                                               "the code emits (measured at the deploy gate, 2026-12-29)")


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
