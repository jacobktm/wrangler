"""Pins for the mutation harness itself, offline.

The harness exists to answer one question - would these pins notice if the rule were broken? - and on 2026-12-30 it
answered that question wrongly twice in one run.  A pin module was added to its set that opens
`probes/window_placement.py`, the scratch copy included only `harness`, `hub`, `tests` and `workflows`, and two
mutations were reported **CAUGHT** whose output was a `FileNotFoundError`: the tree had not been broken in the way the
mutation claimed, the copy had simply been incomplete.  The comparison meant to notice was comparing one total number
across runs, and the total also moved for an unrelated reason - pins were being added to the working tree while the
run was going.

So the guards are pinned here, in the sweep, where they fail the day they drift rather than an hour into a mutation
run.  **This module is deliberately not in the harness's own pin set**: it reads `scripts/`, which the harness does not
copy, and a pin that errors inside a mutation copy would poison the very comparison that keeps the harness honest.

Nothing here names a network or a key; the fixture spellings are this repository's own.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import pathlib
import re
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
HARNESS = REPO / "scripts" / "mutate_network_witness_pins.py"


def _harness():
    """Load the mutation harness by path: `scripts/` is a directory of scripts, not a package."""
    spec = importlib.util.spec_from_file_location("mutate_harness_under_test", HARNESS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestEveryMutationCanStillBeApplied:
    """A mutation whose target text has drifted does not test anything; it aborts, late."""

    def test_each_mutations_target_still_exists_in_the_file_it_names(self):
        harness = _harness()
        drifted = []
        for ident, rel, old, new, _consequence in harness.MUTATIONS:
            source = REPO / rel
            if not source.exists():
                drifted.append(f"{ident}: no such file {rel}")
            elif old not in source.read_text(encoding="utf-8"):
                drifted.append(f"{ident}: {rel} no longer holds {old[:60]!r}")
        assert not drifted, "\n".join(drifted)

    def test_no_mutation_is_a_no_op(self):
        """old and new have to differ, or the run measures the unmutated tree twice."""
        harness = _harness()
        same = [ident for ident, _rel, old, new, _c in harness.MUTATIONS if old == new]
        assert not same, f"these mutations change nothing: {same}"

    def test_the_ids_are_unique_and_say_what_breaks(self):
        harness = _harness()
        ids = [entry[0] for entry in harness.MUTATIONS]
        dupes = sorted({name for name in ids if ids.count(name) > 1})
        assert not dupes, f"duplicate mutation ids: {dupes}"
        for name in ids:
            assert re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), (
                f"{name!r}: an id is printed on its own line and grepped by eye, so it is one hyphenated phrase")
            assert len(name) > 12, f"{name!r} is too short to say what breaks"

    def test_every_mutation_says_what_it_would_hide(self):
        """The consequence column is the point of the table: it is what a survivor means."""
        harness = _harness()
        thin = [entry[0] for entry in harness.MUTATIONS if len(entry[4]) < 30]
        assert not thin, f"these mutations do not state a consequence: {thin}"


class TestTheCopyHoldsWhatThePinsOpen:
    """The scratch tree has to contain every file a pin opens, or a crash masquerades as a caught mutation."""

    #: How a pin reaches outside its own file.  Every spelling used in this tree is checked, and only the **first**
    #: path segment matters: `REPO / "harness/cosmic/network.py"` reaches `harness`, and so does
    #: `parent.parent / "probes" / "window_placement.py"`.
    OPENS = re.compile(r'(?:REPO|ROOT|parents\[\d+\]|parent\.parent)\s*/\s*"([^"/]+)')

    def test_every_pin_module_is_a_real_test_file(self):
        harness = _harness()
        missing = [name for name in harness.PIN_MODULES if not (REPO / f"{name.replace('.', '/')}.py").exists()]
        assert not missing, f"the pin set names modules that are not there: {missing}"

    def test_no_pin_module_opens_a_file_outside_the_copied_packages(self):
        """The exact mistake of 2026-12-30, pinned.

        `tests/test_display_randr.py` loads `probes/window_placement.py`.  With `probes` absent from the copy, the
        run went red for a missing file and the harness called two mutations caught.  Either the package is copied or
        the module is not in the set - what is not allowed is finding this out from a mutation run's output.
        """
        harness = _harness()
        #: Both collections count.  A pin may open a root-level file - `tests/test_network_item.py` reads `pytest.sh`,
        #: the box's entry point - and a root file that is copied is as available in the scratch tree as a package is.
        #: What stays forbidden is opening anything the copy does not carry, which is the 2026-12-30 shape.
        carried = set(harness.COPIED_PACKAGES) | set(getattr(harness, "COPIED_FILES", ()))
        offenders = {}
        for name in harness.PIN_MODULES:
            source = (REPO / f"{name.replace('.', '/')}.py").read_text(encoding="utf-8")
            opened = {group for match in self.OPENS.finditer(source) for group in match.groups() if group}
            outside = sorted(item for item in opened
                             if not item.endswith(".py") and item not in carried)
            if outside:
                offenders[name] = outside
        assert not offenders, (
            f"these pin modules read files the scratch tree does not contain: {offenders}; "
            f"copied: {sorted(carried)}")

    def test_the_copied_packages_are_packages_of_this_repository(self):
        harness = _harness()
        absent = [name for name in harness.COPIED_PACKAGES if not (REPO / name).is_dir()]
        assert not absent, f"the copy list names directories that do not exist: {absent}"

    def test_the_copy_actually_carries_the_root_files_it_lists(self):
        """A file in `COPIED_FILES` that is not copied is the same bug as a missing package, one level up.

        `tests/test_network_item.py` reads `pytest.sh`; when that file was added to the copy list this was the check
        that would have caught a copy that listed a file and forgot to carry it.
        """
        harness = _harness()
        names = list(harness.COPIED_FILES)
        absent = [name for name in names if not (REPO / name).is_file()]
        assert not absent, f"the copy list names files that do not exist: {absent}"
        with tempfile.TemporaryDirectory(prefix="mutate-copy-") as tmp:
            tree = pathlib.Path(tmp) / "tree"
            tree.mkdir()
            harness._copy_tree(tree)
            missing = [name for name in names if not (tree / name).is_file()]
            assert not missing, f"the scratch copy does not carry: {missing}"


class TestTheFilterStillRefusesToCheckNothing:
    """Running one mutation is a convenience; a typo in the filter must not look like a clean verdict."""

    def test_a_filter_matching_no_mutation_aborts_rather_than_running_the_baseline_alone(self):
        harness = _harness()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = harness.main(["this-id-does-not-exist"])
        text = out.getvalue()
        assert code == 2, text
        assert "no mutation id contains" in text, text
        assert "known ids" in text, "the abort has to say what could be asked for, or it is a dead end"


class TestTheHonestyGuardsAreStillThere:
    """The two checks that turned two false CAUGHTs into an ABORT, read off the source."""

    def test_the_harness_compares_pin_counts_per_module_not_as_one_total(self):
        text = HARNESS.read_text(encoding="utf-8")
        assert "MODULE_SUMMARY" in text, (
            "the comparison has to be per module: one total can stay equal while a module loses its pins")
        assert "ran_now != ran_baseline" in text, (
            "the comparison is **how many pins each module ran**, not the passed/failed split: a mutation's whole "
            "job is to move pins from passed to failed")

    def test_the_pin_tally_does_not_count_the_summary_line_twice(self):
        """The count this harness prints has to be the number of pins.

        An earlier version summed every `N passed` in the output, which includes the runner's own `TOTAL` line: the
        13-mutation run of 2026-12-30 reported "each against 110 pin(s)" for a set of 55.  The verdicts were real -
        the exit codes were - the number printed beside them was twice the truth.
        """
        harness = _harness()
        per_module = harness.MODULE_SUMMARY.match("tests.test_network_item: 19 passed, 0 failed, 2 skipped")
        assert per_module and per_module.group(1) == "tests.test_network_item"
        assert harness.MODULE_SUMMARY.match("TOTAL 92 passed, 1 failed, 54 skipped (parametrized pins)") is None, (
            "the total line is a summary of the modules, and counting it doubles the tally")

    def test_the_baseline_is_an_unmutated_copy(self):
        """Measuring the baseline from the first mutation lets a mutation set its own baseline."""
        text = HARNESS.read_text(encoding="utf-8")
        assert "_copy_tree(tree)" in text and "mutate-baseline-" in text, (
            "the baseline must come from a clean copy of the same tree, run the same way")

    def test_a_run_that_needs_a_file_it_did_not_copy_cannot_be_reported_caught(self):
        """The regression, costumed: an incomplete copy must abort, never report a verdict."""
        harness = _harness()
        text = HARNESS.read_text(encoding="utf-8")
        assert '"probes"' in harness.COPIED_PACKAGES or "probes" in harness.COPIED_PACKAGES, (
            "the module that loads a probe is in the pin set, so probes has to be copied")
        assert "not finished" in text, (
            "a run that never printed its total stopped before deciding anything: it is not a verdict")
