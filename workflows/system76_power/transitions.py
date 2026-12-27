"""Unified transition workflows.

Single workflow for the repetitive power-profile transitions. All UI
validation goes through UIWorkflow to ensure clicks always happen before
screenshots. (Graphics transitions live in ``graphics_transitions.py`` — a
single phase machine shared by the CLI and GUI drivers.)
"""

from __future__ import annotations

from harness.workflows.base import Workflow, WorkflowResult, rotate_circuit
from harness.workflows.ui_workflow import UIWorkflow
from harness.gui.coords import adjust_coords, get_display_resolution
from harness.platform import get_flavor_for_os_id

#: Closed circuit over the three system76-power performance profiles: all six
#: ordered pairs exactly once, last target == first source, so the walk can
#: be rotated to start from the profile the machine is actually in (no
#: priming ``transition_to_performance`` test needed).
PERF_PROFILE_CIRCUIT: list[tuple[str, str]] = [
    ("performance", "balanced"),
    ("balanced", "battery"),
    ("battery", "performance"),
    ("performance", "battery"),
    ("battery", "balanced"),
    ("balanced", "performance"),
]


def get_perf_profile_chain() -> list[tuple[str, str]]:
    """Profile transition chain rotated to start at the current profile.

    Profile switches are instant (no reboot), so this is recomputed every
    collection — no persisted chain like the graphics one.  A source/current
    mismatch mid-run is harmless: every transition sets and verifies its
    *target*; the source is recorded for reporting only.
    """
    from handlers.system76_power import System76Power

    profile: str | None = None
    try:
        profile = System76Power().get_perf_profile()
    except Exception:
        pass
    return rotate_circuit(PERF_PROFILE_CIRCUIT, profile)


class ProfileTransitionWorkflow(Workflow):
    """UI validation of power profiles (clicks -> screenshot -> LLM)."""

    def __init__(self, artifacts=None):
        super().__init__(artifacts=artifacts)
        self.ui = UIWorkflow(artifacts=artifacts)
        from .gui import System76PowerGUIWorkflow
        self.gui_wf = System76PowerGUIWorkflow(artifacts=artifacts)

    def _get_open_clicks(self, os_id: str) -> list[tuple[float, float]]:
        flavor = get_flavor_for_os_id(os_id)
        src = flavor.get_coord_source()
        dst = get_display_resolution()
        clicks = [adjust_coords(c, src, dst) for c in flavor.get_open_clicks()]
        clicks.extend(adjust_coords(c, src, dst) for c in flavor.get_extra_clicks())
        return clicks

    def validate_profile(self, target: str, os_id: str = None, item_id: str = "profile.validate") -> WorkflowResult:
        """Validate power profile via UI - clicks to open, takes screenshot, queries LLM."""
        if os_id is None:
            from harness.platform import detect_platform

            os_id = detect_platform().os_id
        try:
            clicks = self._get_open_clicks(os_id)
        except Exception as exc:
            return WorkflowResult(
                success=False,
                item_id=item_id,
                summary=f"display geometry unknown: {exc}",
            )
        flavor = get_flavor_for_os_id(os_id)
        expected = flavor.get_profile_expected()
        prompt = flavor.get_profile_prompt()

        res = self.ui.detect_from_ui(
            clicks=clicks,
            prompt=prompt,
            expected=expected,
            os_id=os_id,
            delay_between_clicks=flavor.get_click_delay(),
            wait_after_clicks=flavor.get_wait_after_clicks(),
            item_id=item_id,
            max_attempts=5,
            # App-specific: two center clicks before every open attempt so a
            # lingering open panel can never turn an open click into a close.
            pre_open=self.gui_wf.pre_open_clear,
        )
        
        if not res.success:
            return res

        value = (res.data or {}).get("value", "")
        value = flavor.normalize_profile(value)

        # The measured mark is asked in every case, not only on disagreement.  One model word is a weak witness in
        # both directions: measured on 26.04 (bundle `20261227T103944Z-b44cf9`) it failed a correct product state -
        # the CLI set `performance` with rc=0, the mark sits on High Performance, the model answered `battery` - and
        # the same kind of answer could pass an incorrect one.  Priority: the mark's position decides when it can be
        # measured; the model's word only carries the item when it cannot.
        measured = self.gui_wf.read_menu_selection(os_id, item_id=f"{item_id}.menu-mark")
        mdata = measured.data or {}
        mark_value = mdata.get("selected")
        print(f"  [profile] model read {value!r}, measured menu mark {mark_value!r} "
              f"(marked row {mdata.get('marked')}, note {mdata.get('note')!r})", flush=True)

        if mark_value is not None:
            if mark_value == target.lower():
                return WorkflowResult(
                    success=True,
                    item_id=item_id,
                    summary=f"detected={value} target={target} verified=True (the measured mark says {mark_value}"
                            + ("; the model read disagrees)" if value != target.lower() else ")"),
                    data={"value": value, "target": target, "verified": True,
                          "measured": mdata, "witness": "measured check mark",
                          "model_disagreed": value != target.lower()},
                )
            # The mark sits on a different profile than the CLI set: that is a real divergence, whatever the model said.
            return WorkflowResult(
                success=False,
                item_id=item_id,
                summary=f"detected={value} target={target} measured={mark_value} verified=False",
                data={"value": value, "target": target, "verified": False, "measured": mdata,
                      "witness": "measured check mark"},
            )

        if value == target.lower():
            # No mark measurable, but the model saw the target: pass, and say plainly that the only witness was the
            # model's word over a desktop frame.
            return WorkflowResult(
                success=True,
                item_id=item_id,
                summary=f"detected={value} target={target} verified=True (mark unmeasurable: {mdata.get('note')}; "
                        f"witness is the model's word alone)",
                data={"value": value, "target": target, "verified": True, "measured": mdata,
                      "witness": "model word only"},
            )

        # Cannot read it is not the same claim as it is wrong: neither witness settles it, so the item has no verdict.
        return WorkflowResult(
            success=True,
            item_id=item_id,
            summary=f"the applet's mark could not be measured ({mdata.get('note')}), and the model read "
                    f"{value!r} for target {target!r}: no witness, so no verdict",
            data={"value": value, "target": target, "verified": None, "measured": mdata,
                  "skipped": True},
        )
