"""What a run's report is allowed to claim, and what it must separate from what.

Harness self-tests: no desktop, no run directory outside `tmp_path`.  They exist because of the focused 26.04
run of 2026-12-26 (`./pytest.sh cosmic-settings -k "top_panel_clock or seconds_appear_in_the_top_panel or
amplification"`, bundle `20261226T052609Z-3978a9`), which ran four items cleanly and then reported:

    passed: 4
    not_run: 29
    total: 33
    Run status: unknown

Those 29 items were not un-run work.  The command line asked for a subset, and pytest deselected the rest at
collection time.  But `not_run` is the truncation signal - it is how a run cut short by a boot that never came
back is supposed to be spotted, which is exactly why it is also what makes a run non-passing (`_derive_status`
reads it as STATUS_UNKNOWN).  A focused run that cannot be told apart from a truncated one makes the one number
that matters - "nothing that was asked for failed to run" - useless in exactly the runs where someone is looking
at it closely.

So: the selection that will execute is what gets recorded, and a caller's filter is named as its own thing.
"""
from __future__ import annotations

from pathlib import Path
import sys
from types import SimpleNamespace

# `from conftest import ...` at module level is a name-collision gamble: whichever conftest.py
# got imported as plain `conftest` first wins the sys.modules cache, and on 26.04 (pytest 9)
# that turned out to be tests/cosmic-settings/conftest.py - no pytest_collection_finish there,
# ImportError, and pytest's default policy aborted the WHOLE selection (measured 2026-12-28:
# audio1 collected 30 and ran 0).  Load the root conftest by path, under a name that belongs to
# no conftest.
def _root_conftest():
    import importlib.util

    cached = sys.modules.get("_gui_testing_root_conftest")
    if cached is not None:
        return cached
    path = Path(__file__).resolve().parent.parent / "conftest.py"
    spec = importlib.util.spec_from_file_location("_gui_testing_root_conftest", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_gui_testing_root_conftest"] = module
    spec.loader.exec_module(module)
    return module


pytest_collection_finish = _root_conftest().pytest_collection_finish
from harness.artifacts.store import RunArtifacts
from harness.report.writer import ReportWriter


def _fake_session(collected: list[str], selected: list[str]):
    """A session whose collection finished with `selected`, the rest deselected by a filter.

    `option.collectonly` is True so the hook returns after recording: what is under test here is the
    selection bookkeeping, not the autologin and resume-budget code that follows it.
    """
    config = SimpleNamespace(
        option=SimpleNamespace(collectonly=True),
        _gui_collected_nodeids=list(collected),
        _gui_deselected_nodeids=[],
    )
    items = [SimpleNamespace(nodeid=nodeid) for nodeid in selected]
    return SimpleNamespace(config=config, items=items)


class TestTheRunAnnouncesItsOwnDirectory:
    """So a caller never has to guess the bundle from "the newest directory"."""

    def test_conftest_prints_the_run_dir_when_it_creates_one(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert 'print(f"GUI testing: RUN_DIR={run.run_dir}"' in source, (
            "the bundle's path has to be in the log in a greppable form: `ls -1dt | head -1` reads the PREVIOUS "
            "run's bundle when this one never created one, and on 2026-12-26 that made a refused run look like "
            "it had reported `passed: 4, not_run: 29`")

    def test_the_announcement_is_flushed(self):
        """A line that sits in a buffer when the caller is tailing a log is not an announcement."""
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        line = next(line for line in source.splitlines() if 'RUN_DIR=' in line)
        assert "flush=True" in line, line

    def test_the_pointer_survives_the_run_that_wrote_it(self, tmp_path, monkeypatch):
        """`last-run` holds the bundle path after the run is over - which is when it gets asked for.

        The run's last act is a reboot, and the ssh watching it dies there (rc=255); the log grep that follows
        returns nothing on both lab boxes, and an empty answer looks exactly like "the run made no bundle".
        """
        from harness.reboot import recovery

        monkeypatch.setattr(recovery.Path, "home", lambda: tmp_path)
        bundle = tmp_path / "artifacts" / "20261226T070000Z-abcdef"
        recovery.record_last_run(bundle)
        pointer = recovery.last_run_path()
        assert pointer.read_text().strip() == str(bundle), (
            f"{pointer} should name the bundle; it held {pointer.read_text()!r}")
        assert not pointer.with_suffix(".tmp").exists(), "the write is through a temp and a replace, not in place"

    def test_conftest_writes_the_pointer_for_every_run_it_creates(self):
        source = Path(__file__).resolve().parent.parent.joinpath("conftest.py").read_text()
        assert "record_last_run(run.run_dir)" in source, (
            "the log line and the pointer have to be written together, or a caller that misses the log line has "
            "nothing left but `ls -1dt`, which is the guess that reported someone else's bundle")


class TestSelectionIsWhatGetsRecorded:
    def test_a_filter_is_recorded_apart_from_the_shortfall(self):
        collected = ["tests/cosmic-settings/test_a.py::one", "tests/cosmic-settings/test_a.py::two",
                     "tests/cosmic-settings/test_b.py::three"]
        session = _fake_session(collected, selected=collected[:2])

        pytest_collection_finish(session)

        assert session.config._gui_collected_nodeids == collected[:2], (
            "what the report calls 'collected' has to be what will actually execute, or every item a `-k` "
            "filter removed shows up as a test that never ran")
        assert session.config._gui_deselected_nodeids == collected[2:]

    def test_a_run_that_wanted_everything_records_no_deselections(self):
        collected = ["tests/cosmic-settings/test_a.py::one", "tests/cosmic-settings/test_b.py::two"]
        session = _fake_session(collected, selected=collected)

        pytest_collection_finish(session)

        assert session.config._gui_deselected_nodeids == [], (
            "a whole-suite run must not gain a deselection line: `not_run: 0` is its claim, and this is the "
            "case that has to stay exactly as readable as it was")


class TestEvidenceIsAttributedToTheTestThatWroteIt:
    """Because an item with no test behind it can never be settled, and it reads like a result.

    Measured on 24.04, bundle `20261227T024546Z-2edb05` (the focused run that re-ran the seconds-preview item):
    `passed: 2, skipped: 1, not_run: 0` and `Run status: unknown`.  The two item ids holding it open were
    `time.twenty_four_hour_everywhere` and `time.seconds_in_preview_and_panel`, and both had `tests: None` -
    written by the `clock_page`/preview fixtures, never by a test body.  Neither was a product outcome; the run
    status was decided by a gap in the harness's own bookkeeping.
    """

    @staticmethod
    def _entry(item_id: str, *, tests: list[str] | None) -> dict:
        entry = {"id": item_id, "status": "unknown", "summary": "", "metadata": {}, "evidence": []}
        if tests is not None:
            entry["tests"] = list(tests)
        return entry

    def test_an_unattributed_entry_stays_unresolved_rather_than_inheriting_the_running_test(self):
        _resolve_item_statuses = _root_conftest()._resolve_item_statuses

        run = SimpleNamespace(manifest=SimpleNamespace(tests=[
            self._entry("time.twenty_four_hour_everywhere", tests=None),
            self._entry("sound.balance", tests=["tests/cosmic-settings/test_sound_balance.py::one"]),
        ]))
        results = {"tests/cosmic-settings/test_sound_balance.py::one": "passed"}

        unresolved = _resolve_item_statuses(run, results)

        assert run.manifest.tests[1]["status"] == "passed"
        assert run.manifest.tests[0]["status"] == "unknown", (
            "no test is recorded against this evidence, so no verdict can be inherited by it; making it `passed` "
            "would report as verified something nothing claimed")
        assert unresolved == ["time.twenty_four_hour_everywhere"]

    def test_the_report_names_the_two_kinds_apart(self, tmp_path):
        run = RunArtifacts.create(tmp_path, run_id="report-attribution-1")
        run.manifest.metadata["pytest_results"] = {"tests/cosmic-settings/test_a.py::one": "passed"}
        run.manifest.metadata["pytest_unresolved_items"] = ["sound.balance"]
        run.manifest.metadata["pytest_unattributed_items"] = ["time.twenty_four_hour_everywhere"]
        run.finalize(status="unknown", summary={"passed": 1, "total": 1})

        text = Path(ReportWriter(run).write_text()).read_text()

        assert "Evidence with no passing verdict behind it (1):" in text
        assert "Evidence recorded with no pytest item behind it (1)" in text, (
            "'a test wrote this and did not verify it' and 'nothing claims this' are different claims; the 24.04 "
            "focused run printed them under one heading and the difference is the whole finding")
        heading = text.split("Evidence recorded with no pytest item behind it")[1]
        assert "time.twenty_four_hour_everywhere" in heading
        assert "sound.balance" not in heading.split("Workflow item evidence")[0], (
            "the harness gap must not also appear under the heading that reads like a product result")
        assert "harness gap, not a product result" in text

    def test_a_run_created_by_the_first_test_adopts_that_test(self, tmp_path, monkeypatch):
        """The mechanism, not the wording: the store is created *during* a test's setup, too late for the hook.

        `pytest_runtest_setup` can only tell an existing store who is running.  The session-scoped `artifacts`
        fixture creates the store at the first GUI test's setup, so that test - and only that test - writes with
        `current_test` unset.  Which is why exactly one entry was unattributed in the 33-item run
        `20261226T063438Z-eaa5ff` (181 entries), and why it was one of the first test's ids.
        """
        from _pin_loaders import load_root_conftest
        conftest = load_root_conftest()
        from harness.reboot import recovery

        monkeypatch.setenv("GUI_TESTING_ARTIFACTS", str(tmp_path / "artifacts"))
        monkeypatch.setattr(recovery, "record_last_run", lambda path: None)
        config = SimpleNamespace(_gui_run=None, _gui_resume_dir=None,
                                 _gui_current_nodeid="tests/cosmic-settings/test_time_format.py::seconds")

        run = conftest._ensure_run(config)

        assert run.current_test == "tests/cosmic-settings/test_time_format.py::seconds", (
            f"a store created inside a test's setup has to know which test made it; got {run.current_test!r}, "
            "which leaves that test's fixture evidence unattributable and the run status unknown")

    def test_the_hook_records_the_node_id_even_when_no_store_exists_yet(self):
        from _pin_loaders import load_root_conftest
        conftest = load_root_conftest()

        config = SimpleNamespace(_gui_run=None)
        item = SimpleNamespace(config=config, nodeid="tests/cosmic-settings/test_sound_balance.py::balance")

        conftest.pytest_runtest_setup(item)

        assert config._gui_current_nodeid == item.nodeid, (
            "the hook runs before the store exists for the first test, so it has to keep the node id on the "
            "config for `_ensure_run` to adopt")

    def test_the_store_records_the_test_at_the_moment_evidence_is_written(self, tmp_path):
        """The rule everything else here depends on, pinned at the store rather than in prose."""
        run = RunArtifacts.create(tmp_path, run_id="attribution-store-1")
        run.current_test = "tests/cosmic-settings/test_a.py::one"
        run.save_detection("sound.balance", "verify", {"value": 41}, step="slider")
        entry = next(e for e in run.manifest.tests if e["id"] == "sound.balance")
        assert entry["tests"] == ["tests/cosmic-settings/test_a.py::one"]

        run.current_test = None
        run.save_detection("time.twenty_four_hour_everywhere", "verify", {"value": 41}, step="slider")
        bare = next(e for e in run.manifest.tests if e["id"] == "time.twenty_four_hour_everywhere")
        assert not bare.get("tests"), "an unattributed write must stay visibly unattributed"

        # And the entry created while unattributed is not retroactively settled by a later attributed write
        # under a *different* id - only writes under the same id can rescue it.
        run.current_test = "tests/cosmic-settings/test_a.py::two"
        run.save_detection("sound.balance", "verify", {"value": 42}, step="slider")
        assert not bare.get("tests")


class TestReportText:
    @staticmethod
    def _run(tmp_path: Path, *, results: dict[str, str], not_run: list[str], deselected: list[str]):
        run = RunArtifacts.create(tmp_path, run_id="report-selection-1")
        run.manifest.metadata["pytest_results"] = results
        run.manifest.metadata["pytest_not_run"] = not_run
        run.manifest.metadata["pytest_deselected"] = deselected
        summary = {"passed": sum(1 for v in results.values() if v == "passed"),
                   "not_run": len(not_run), "deselected": len(deselected),
                   "total": len(results) + len(not_run)}
        run.finalize(status="passed" if not not_run else "unknown", summary=summary)
        return run

    def test_a_focused_run_says_what_was_left_out_and_why(self, tmp_path):
        run = self._run(
            tmp_path,
            results={"tests/cosmic-settings/test_time_format.py::clock": "passed"},
            not_run=[],
            deselected=[f"tests/cosmic-settings/test_x.py::item{i}" for i in range(29)],
        )
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "not_run: 0" in text
        assert "deselected: 29" in text
        assert "not counted as not_run" in text, (
            "the number alone repeats the misreading: a reader has to be told which of the two counts is the "
            "bad one")
        assert "[NOT RUN]" not in text, (
            "deselected items must not be listed under the heading that means 'this run was cut short'")

    def test_a_truncated_run_still_says_so(self, tmp_path):
        """The other side of the same line: separating deselects must not hide a real hole."""
        run = self._run(
            tmp_path,
            results={"tests/system76-power/test_graphics.py::pre": "passed"},
            not_run=["tests/system76-power/test_graphics.py::post_reboot"],
            deselected=["tests/cosmic-settings/test_x.py::unrelated"],
        )
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "not_run: 1" in text
        assert "[NOT RUN] tests/system76-power/test_graphics.py::post_reboot" in text
        assert run.manifest.status == "unknown", (
            "an item that was selected and never reached a verdict keeps the run non-passing, no matter how "
            "many items the caller filtered out")

    def test_a_whole_suite_run_gains_no_new_line(self, tmp_path):
        run = self._run(tmp_path, results={"tests/system76-power/test_profile.py::get": "passed"},
                        not_run=[], deselected=[])
        text = Path(ReportWriter(run).write_text()).read_text()

        assert "deselected" not in text, (
            "the line exists to explain a filter; printing it for a whole-suite run would make the cleanest "
            "reports in the record look like they had a caveat")
