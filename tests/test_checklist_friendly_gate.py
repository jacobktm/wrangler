"""The readable-checklist gate, pinned from both directions.

The checklist is the hub's primary view of results, so the failure this prevents is quiet rather than loud: an item
added with a checkbox fragment and an id, or an `added.*` test this project wrote with no sentence saying what it
checks.  Nothing else in the toolchain notices - the manifest is valid JSON, the mode is legal, the ids resolve - and
a row nobody can read is a row nobody reviews.

Pinned like the other gates: it must speak on each bad shape, and it must stay silent on the shipped manifests
rather than blessing whatever it is handed.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_checklist_friendly",
                                              ROOT / "scripts" / "check_checklist_friendly.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

GOOD = "Balance moving left and right, and surviving a volume change."
GOOD_COVERAGE = ("Our test presses the balance row by a fraction of its own track because it prints no number, "
                 "then reads the sound server's two channel percentages and its balance line.")


def manifest_tree(items: list[dict], tmp: pathlib.Path, suite: str = "cosmic-settings") -> pathlib.Path:
    directory = tmp / "checklists"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{suite}.json").write_text(json.dumps({"suite": suite, "items": items}), encoding="utf-8")
    return directory


def item(**changes) -> dict:
    base = {"n": 1, "section": "Sound", "checkbox": "output balance works and not reset by the volume slider",
            "mode": "automated", "items": [], "test": "", "manual_ids": [], "friendly": GOOD}
    base.update(changes)
    return base


class TestTheReadableChecklistGate:
    def test_the_shipped_manifests_are_readable(self):
        total, problems = checker.check(ROOT / "checklists")
        assert not problems, "\n".join(problems)
        assert total >= 70, f"the gate examined {total} items; both suites hold 71, so it is not reading them"

    def test_an_item_with_no_friendly_line_is_named_by_number(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(friendly="")], pathlib.Path(raw))
            total, problems = checker.check(directory)
            assert total == 1
            assert len(problems) == 1 and "item 1" in problems[0] and "no `friendly`" in problems[0]

    def test_a_fragment_is_not_a_sentence(self):
        for bad in ("balance", "balance works", "balance works and"):
            with tempfile.TemporaryDirectory() as raw:
                directory = manifest_tree([item(friendly=bad)], pathlib.Path(raw))
                _, problems = checker.check(directory)
                assert problems, f"{bad!r} passed as a friendly line"

    def test_the_friendly_line_may_not_be_the_checkbox_copied(self):
        """Translation is the requirement; a copy of the cell is what a reviewer already had."""
        checkbox = "output balance works and not reset by the volume slider"
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(checkbox=checkbox, friendly=checkbox.capitalize())], pathlib.Path(raw))
            _, problems = checker.check(directory)
            assert any("copying, not translating" in problem for problem in problems), problems

    def test_an_item_id_in_the_friendly_line_is_refused(self):
        """The line exists for a reader who does not know the ids; the ids are one click away."""
        for bad in ("Our test checks added.sound_balance_works and its witness.",
                    "The sound.balance setting applies as labelled, measured out of band.",
                    "Balance moves, per `pactl`, and survives a volume press."):
            with tempfile.TemporaryDirectory() as raw:
                directory = manifest_tree([item(friendly=bad)], pathlib.Path(raw))
                _, problems = checker.check(directory)
                assert any("code identifiers" in problem for problem in problems), f"{bad!r}: {problems}"

    def test_a_too_long_friendly_line_is_pushed_back_into_the_prose_fields(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(friendly=(GOOD + " ") * 12)], pathlib.Path(raw))
            _, problems = checker.check(directory)
            assert any("240 maximum" in problem for problem in problems), problems

    def test_an_added_test_without_a_written_up_description_is_refused(self):
        """The ask in code form: a test we added gets a friendly checklist item of its own."""
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(items=["added.sound_balance_works"])], pathlib.Path(raw))
            _, problems = checker.check(directory)
            assert any("added.sound_balance_works" in problem and "coverage_friendly" in problem
                       for problem in problems), problems

    def test_a_one_line_description_of_our_test_is_not_enough(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(items=["added.sound_apps_streams_visible"],
                                            coverage_friendly="It checks the streams show up.")],
                                      pathlib.Path(raw))
            _, problems = checker.check(directory)
            assert any("60 minimum" in problem for problem in problems), problems

    def test_the_good_shape_passes_and_is_counted(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = manifest_tree([item(items=["added.sound_balance_works"],
                                            coverage_friendly=GOOD_COVERAGE)], pathlib.Path(raw))
            total, problems = checker.check(directory)
            assert total == 1 and not problems, problems

    def test_an_unreadable_manifest_is_a_finding_not_a_silence(self):
        with tempfile.TemporaryDirectory() as raw:
            directory = pathlib.Path(raw) / "checklists"
            directory.mkdir(parents=True)
            (directory / "cosmic-settings.json").write_text("{not json", encoding="utf-8")
            assert checker.main(["checker", str(pathlib.Path(raw))]) == 1

    def test_a_directory_with_no_manifests_fails_loudly(self):
        with tempfile.TemporaryDirectory() as raw:
            (pathlib.Path(raw) / "checklists").mkdir()
            assert checker.main(["checker", raw]) == 1, "an empty checklist directory is not a green gate"


class TestAnAddedTestCannotStayInvisibleToTheChecklist:
    """Every id our own code emits is either a checkbox's coverage or a declared exception.

    The first run of this rule over the real tree found fifteen `added.*` ids in tests and probes that joined to
    nothing: two panel sliders and a display-gap measurement whose tests exist, passed, and are written up in the
    coverage document, and a set of page dumps and evidence suffixes that assert nothing.  The first kind is work
    missing from the project's picture of itself; the second would look like missing coverage if it were not named.
    """

    def code_tree(self, tmp_path: pathlib.Path, *ids: str) -> pathlib.Path:
        directory = pathlib.Path(tmp_path)
        # Under `tests/<suite>/`, because that is where the scan looks: the harness's own unit tests talk about
        # ids (this file fabricates bad ones on purpose) and are not places a bundle id is emitted.
        (directory / "tests" / "new-suite").mkdir(parents=True, exist_ok=True)
        (directory / "tests" / "new-suite" / "test_new.py").write_text(
            "\n".join(f'ITEM = "{name}"' for name in ids) + "\n", encoding="utf-8")
        return directory

    def test_an_id_no_checkbox_claims_is_named_with_both_ways_to_fix_it(self, tmp_path):
        directory = manifest_tree([item()], pathlib.Path(tmp_path))
        self.code_tree(pathlib.Path(tmp_path), "added.thing_nobody_wired")
        _, problems = checker.check(directory, root=pathlib.Path(tmp_path))
        assert len(problems) == 1, problems
        assert "added.thing_nobody_wired" in problems[0]
        assert "beyond-checklist.json" in problems[0] and "CHECKLIST" in problems[0], \
            "the finding has to say which of the two honest fixes applies"

    def test_declaring_it_beyond_the_checklist_silences_the_gate(self, tmp_path):
        directory = manifest_tree([item()], pathlib.Path(tmp_path))
        self.code_tree(pathlib.Path(tmp_path), "added.panel_size_slider")
        (directory / "beyond-checklist.json").write_text(json.dumps({
            "added.panel_size_slider": "the panel's size slider, which the upstream checklist never asks about"}),
            encoding="utf-8")
        _, problems = checker.check(directory, root=pathlib.Path(tmp_path))
        assert not problems, problems

    def test_a_declaration_that_does_not_explain_anything_is_a_finding(self, tmp_path):
        directory = manifest_tree([item()], pathlib.Path(tmp_path))
        self.code_tree(pathlib.Path(tmp_path), "added.mystery")
        (directory / "beyond-checklist.json").write_text(json.dumps({"added.mystery": "n/a"}), encoding="utf-8")
        _, problems = checker.check(directory, root=pathlib.Path(tmp_path))
        assert len(problems) == 1 and "40 minimum" in problems[0], problems

    def test_a_stale_declaration_that_hides_a_real_join_is_refused(self, tmp_path):
        directory = manifest_tree([item(items=["added.sound_balance_works"], coverage_friendly=GOOD_COVERAGE)],
                                  pathlib.Path(tmp_path))
        (directory / "beyond-checklist.json").write_text(json.dumps({
            "added.sound_balance_works": "declared before the join existed, and never removed"}), encoding="utf-8")
        _, problems = checker.check(directory, root=pathlib.Path(tmp_path))
        assert len(problems) == 1 and "stale" in problems[0], problems

    def test_the_real_tree_claims_or_declares_every_id_its_code_emits(self):
        """Not a fixture: the actual manifests against the actual tests, drivers and probes."""
        found = checker.added_ids_in_code(ROOT)
        assert len(found) >= 15, f"the scan found {len(found)} ids; it is not reading the suite tests, drivers and probes"
        declared = checker.declared_beyond(ROOT / "checklists")
        total, problems = checker.check(ROOT / "checklists")
        assert not problems, "\n".join(problems)
        assert total >= 70
        for name in ("added.panel_size_slider", "added.panel_opacity_slider", "added.display_overlap_gap",
                     "added.network_wifi_switch"):
            assert name in found and name not in declared, (
                f"{name} settles its own added line in docs/additions/ now; a beyond-declaration would hide the join")
        for name in ("added.window_placement", "added.sound_rows"):
            assert name in found and name in declared, f"{name} is evidence, not a claim: it owes a declaration"
        for name in ("added.sound_output_volume", "added.sound_amplification_switch"):
            assert name in found and name not in declared, \
                f"{name} answers a checkbox (items 19 and 21) and must not be parked as beyond the checklist"
