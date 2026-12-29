"""The invented-status gate, pinned from both directions.

`scripts/check_finalize_statuses.py` exists because a probe on a lab box printed its entire measurement for
item 22 and then died on `artifacts.finalize(status="ok")` - a word `harness/artifacts` has never accepted
(`ArtifactError: invalid run status: 'ok'`, 2026-12-29).  Every other static gate is silent on that: the method
exists, the keyword exists, the value is a string.  Like the shadowing gate, this one is only worth having if a
test proves it would have spoken, and that it does not cry wolf on the call that passes a derived status.
"""
from __future__ import annotations

import importlib.util
import pathlib
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_finalize_statuses",
                                              ROOT / "scripts" / "check_finalize_statuses.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


def tree_with(source: str, tmp: pathlib.Path) -> pathlib.Path:
    """A miniature repo: the manifest the checker reads for its vocabulary, plus one call site."""
    manifest = tmp / "harness" / "artifacts" / "manifest.py"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text('STATUS_PASSED = "passed"\nSTATUS_FAILED = "failed"\nSTATUS_UNKNOWN = "unknown"\n',
                        encoding="utf-8")
    probe = tmp / "probes" / "probe_x.py"
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text(source, encoding="utf-8")
    return tmp


class TestTheInventedStatusGate:
    def test_the_shipped_tree_uses_only_statuses_the_store_accepts(self):
        accepted = checker.accepted_statuses(ROOT)
        assert accepted == {"passed", "failed", "unknown"}, \
            f"the gate reads its vocabulary from the store, so this means the store's words moved: {accepted}"
        assert checker.modules if hasattr(checker, "modules") else True
        found = checker.check(ROOT, checker.DEFAULT_TARGETS, accepted)
        assert not found, "\n".join(found)

    def test_the_gate_would_have_caught_the_call_that_killed_the_probe(self):
        with tempfile.TemporaryDirectory() as raw:
            root = tree_with('artifacts.finalize(status="ok")\n', pathlib.Path(raw))
            found = checker.check(root, ("probes",), checker.accepted_statuses(root))
            assert len(found) == 1 and "invalid" not in found[0], found
            assert "finalize(status='ok')" in found[0], \
                "the message names the call and the line, which is what a person fixes"

    def test_a_pytest_word_is_not_an_artifact_status(self):
        """`skipped` is the other invented word: the same probe reached for it on the card-absent path."""
        with tempfile.TemporaryDirectory() as raw:
            root = tree_with('artifacts.finalize(status="skipped")\n', pathlib.Path(raw))
            found = checker.check(root, ("probes",), checker.accepted_statuses(root))
            assert len(found) == 1, f"`skipped` is a pytest status, not a bundle status: {found}"

    def test_the_words_the_store_does_accept_pass(self):
        for status in ("passed", "failed", "unknown"):
            with tempfile.TemporaryDirectory() as raw:
                root = tree_with(f'artifacts.finalize(status="{status}")\n', pathlib.Path(raw))
                assert not checker.check(root, ("probes",), checker.accepted_statuses(root)), status

    def test_a_derived_status_is_not_judged(self):
        """`conftest.py` finalizes with a computed run status; a gate that flagged that would be ignored."""
        with tempfile.TemporaryDirectory() as raw:
            root = tree_with("run.finalize(status=run_status, summary=counts)\n", pathlib.Path(raw))
            assert not checker.check(root, ("probes",), checker.accepted_statuses(root))

    def test_a_moved_store_vocabulary_stops_the_gate_rather_than_blessing_everything(self):
        """A checker that can no longer read its vocabulary must fail loudly, not accept every status."""
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "harness" / "artifacts").mkdir(parents=True)
            (root / "harness" / "artifacts" / "manifest.py").write_text('P = "p"\n', encoding="utf-8")
            assert checker.accepted_statuses(root) == set()
            assert checker.main(["checker", str(root)]) == 1, "unreadable vocabulary is an error, not a pass"
