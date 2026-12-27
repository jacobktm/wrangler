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


class TestTheAttemptIsRecordedEnoughToBeUnderstood:
    """A skipped slider probe should not need a second run of the box to explain itself.

    Reconstructed from 24.04 bundle `20261227T024546Z-2edb05`: the saved report said

        stopped at 59, wanted 94, after 3 step(s) - the row's range and step size are unknown to this harness

    and nothing else about which tier ran or where the pointer went.  The reason the *accurate* tier (an absolute press
    at the fraction the scale implies) was never used had been computed - the track was not measured complete - and
    then **overwritten** by the drag tier's closing note.  Getting it back meant reading a sibling `press-track`
    detection by hand, which is not what a report is for.
    """

    @staticmethod
    def _workflow(values, *, track_complete: bool, attempts: list[dict]) -> CosmicSettingsWorkflow:
        workflow = CosmicSettingsWorkflow(artifacts=None)
        workflow._slider_band = lambda label, item_id: {"found": True, "band": [100, 200, 400, 30]}
        workflow.slider_read = lambda label, *, item_id, band=None: {
            "track": None, "groove": [110, 210, 180, 20], "track_complete": track_complete,
            "groove_note": "the groove was joined from the accent fill alone"}
        remaining = list(values)
        workflow.slider_value = lambda label, *, item_id, band=None: {
            "value": remaining.pop(0) if remaining else None, "by": "model"}
        workflow.slide = lambda label, *, dx, item_id, methods=None: {
            "worked": "drag", "aim": [300, 215], "attempts": attempts}
        return workflow

    def test_a_refused_press_tier_stays_in_the_report(self):
        workflow = self._workflow([84, 60, 85], track_complete=False,
                                  attempts=[{"method": "drag", "aim": [300, 215], "dx": 22, "moved": True,
                                             "frame_changed_px": 900}])
        report = workflow._set_slider_value("Output volume", target=94, item_id="sound.volume",
                                            scale=(0, 100), max_steps=2)

        assert report.get("press_refused"), (
            "the report has to say that the accurate tier was refused and why; the 24.04 volume report said only "
            "'stopped at 59, wanted 94', and the refusal reason had been overwritten by the drag note")
        assert "not both ends" in report["press_refused"] or "span" in report["press_refused"], (
            f"the refusal must name the span problem: {report['press_refused']!r}")
        assert "the press tier was refused first" in report["note"], (
            "a reader of the closing line should not have to know that another tier existed")
        assert report["track_read"]["complete"] is False

    def test_every_drag_step_records_where_the_pointer_went(self):
        """dx alone cannot separate 'the press landed beside the handle and jumped the value' from 'it moved wrong'."""
        workflow = self._workflow([84, 60, 85], track_complete=False,
                                  attempts=[{"method": "drag", "aim": [300, 215], "dx": 22, "moved": True,
                                             "focus_click_dx": -40, "frame_changed_px": 900}])
        report = workflow._set_slider_value("Output volume", target=94, item_id="sound.volume",
                                            scale=(0, 100), max_steps=2)

        drags = [s for s in report["steps"] if "dx" in s]
        assert drags, "the drag steps should be in the report at all"
        for step in drags:
            assert step["aim"] == [300, 215], f"the aim used is missing from {step}"
            assert step["attempts"], f"the per-method account is missing from {step}"
            assert step["attempts"][0]["focus_click_dx"] == -40, (
                "on these controls a press jumps the value, so the click that opens a drag is itself a set - "
                "the number that distinguishes the two mechanisms has to be recorded")

    def test_a_landing_press_is_still_recorded_with_its_aim(self):
        """The success path keeps its numbers too, so a later failure has something to be compared against."""
        workflow = self._workflow([84], track_complete=True,
                                  attempts=[{"method": "drag", "aim": [300, 215], "dx": 10, "moved": True}])
        workflow._click_frame = lambda x, y, note=None, item_id=None: None
        landed = {"value": 94, "by": "model"}
        workflow.slider_value = lambda label, *, item_id, band=None: dict(landed)
        report = workflow._set_slider_value("Output volume", target=94, item_id="sound.volume",
                                            scale=(0, 100), max_steps=2)

        assert report["reached"] is True
        press = [s for s in report["steps"] if "press_at" in s]
        assert press, f"the press tier ran, so its aim belongs in the report: {report['steps']}"
        assert press[0]["track"], "and the span it was aimed along"
