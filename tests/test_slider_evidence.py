"""A slider that will not land is a finding, and a finding has to be in the bundle.

Harness self-tests, headless.  They stub the actuation and the artifacts store, so nothing is clicked and no run
directory is created.

The gap they close is from 24.04 bundle `20261226T063438Z-eaa5ff`: the added balance-after-volume item skipped with

    the volume drag did not land (target 94, channels {'front-left': 49, 'front-right': 41})

and that bundle holds nothing about the drag but screenshots - `volume.aim0`…`aim3`, `volume.step0`…`step2`.  The
per-step report (what was pressed, what the row read afterwards, why the loop stopped) was **returned and dropped**,
because whether it got saved was each test's decision.  So the skip was honest and still undebuggable without
re-running the box.
"""
from __future__ import annotations

from workflows.cosmic_settings.settings import CosmicSettingsWorkflow


class FakeArtifacts:
    """Only the one call these tests care about; anything else the workflow tries is a defect in itself."""

    def __init__(self):
        self.saved: list[tuple[str, str]] = []

    def save_detection(self, item_id: str, phase: str, payload, *, step: str | None = None) -> None:
        self.saved.append((item_id, str(step)))


class TestTheWorkflowOwnsTheSliderEvidence:
    def test_a_failed_slider_attempt_is_saved_even_when_the_test_never_mentions_it(self):
        saved = FakeArtifacts()
        workflow = CosmicSettingsWorkflow(artifacts=saved)
        report = {"control": "Volume", "target": 94, "reached": False, "value": 41,
                  "steps": [{"press_at": [1805, 361], "value": 41}],
                  "note": "the drag did not land"}

        def stub(label, **kwargs):
            return report

        workflow._set_slider_value = stub
        out = workflow.set_slider_value("Volume", target=94, item_id="added.sound_balance_after_volume.volume")

        assert out["reached"] is False, "the wrapper must not change the verdict, only record it"
        assert saved.saved == [("added.sound_balance_after_volume.volume", "slider")], (
            f"the attempt has to be recorded where a reader will find it; saved {saved.saved}.  The 24.04 volume "
            "skip is the case this pins: a returned-but-unsaved report is indistinguishable from a drag that was "
            "never attempted")

    def test_evidence_is_recorded_on_the_success_path_too(self):
        """A slider that worked is how the next failure gets a comparison, so it is recorded the same way."""
        saved = FakeArtifacts()
        workflow = CosmicSettingsWorkflow(artifacts=saved)
        workflow._set_slider_value = lambda label, **kw: {"control": label, "target": 60, "reached": True,
                                                          "value": 60, "steps": [{"value": 60}]}
        out = workflow.set_slider_value("Output volume", target=60, item_id="sound.volume")
        assert out["reached"] is True
        assert saved.saved == [("sound.volume", "slider")]

    def test_a_workflow_with_no_artifacts_store_still_returns_the_report(self):
        """Self-tests and probes run without a bundle; recording is a side effect, not a precondition."""
        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow._set_slider_value = lambda label, **kw: {"control": label, "reached": False, "steps": []}
        out = workflow.set_slider_value("Balance", target=50, item_id="sound.balance")
        assert out["reached"] is False

    def test_actuation_lives_in_one_method_so_no_caller_can_skip_the_recording(self):
        """The public name is a thin wrapper; if actuation moves back into it, the evidence is optional again."""
        from pathlib import Path

        source = (Path(__file__).resolve().parent.parent / "workflows" / "cosmic_settings"
                  / "settings.py").read_text()
        assert "def _set_slider_value(" in source, "actuation must be behind the recording wrapper"
        wrapper = source.split("def set_slider_value(")[1].split("def _set_slider_value(")[0]
        assert 'save_detection(item_id, "verify", report, step="slider")' in wrapper, (
            "the wrapper's whole job is the save")
        assert "self._set_slider_value(" in wrapper
