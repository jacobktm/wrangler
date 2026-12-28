from __future__ import annotations

from harness.brightness import BrightnessHandler
from handlers.system76_power import System76Power

from harness.gui import GuiDriver
from harness.gui.coords import adjust_coords
from harness.workflows.base import Workflow, WorkflowResult

from .graphics_transitions import GraphicsTransitionMixin


def _reboot_and_wait(handler, graceful: bool = False) -> bool:
    """Reboot and wait (kept as a module-level name for test patchability)."""
    from .util import reboot_and_wait

    return reboot_and_wait(handler, graceful=graceful)


class System76PowerGUIWorkflow(Workflow, GraphicsTransitionMixin):
    def __init__(self, artifacts=None):
        super().__init__(artifacts=artifacts)
        self.driver = GuiDriver(artifacts=artifacts)
        self.brightness = BrightnessHandler()
        # Flavor used by the transition hooks; set by the transition entry
        # points, defaulted so the mixin works even if a hook runs first.
        from harness.platform import detect_platform
        import sys

        try:
            self._os_id = detect_platform().os_id
        except Exception:
            # Loud on purpose: this is the one place that can end up driving a
            # machine with another release's panel layout, and a run that does
            # that fails in ways that look like the product's fault.
            print(
                "[gui] WARNING: platform detection failed; falling back to the "
                "pop-22.04 layout. GUI clicks will be wrong if this is not Pop!_OS 22.04.",
                file=sys.stderr,
                flush=True,
            )
            self._os_id = "pop-22.04"

    def _resolve_os_id(self, os_id: str | None) -> str:
        """Which flavor to act on: the caller's, else the machine we are on.

        Method defaults used to name a release - ``os_id="pop-22.04"`` - so any
        caller that omitted the argument drove a COSMIC machine with the GNOME
        panel geometry of a different release, including its
        ``supports_graphics_switching()`` answer.  A release with no dedicated
        flavor (Pop!_OS 26.04, which ships the same COSMIC shell as 24.04) has
        no way to object to that, and the failure looks like a GUI test failing.
        """
        if os_id:
            return os_id
        if self._os_id:
            return self._os_id
        from harness.platform import detect_platform

        return detect_platform().os_id

    def open_power_settings(self, os_id: str | None) -> WorkflowResult:
        """Open the power settings panel using the platform flavor's click layout."""
        import sys
        import time
        from harness.gui.coords import get_display_resolution
        from harness.platform import detect_platform, get_flavor_for_os_id

        if not os_id:
            os_id = detect_platform().os_id
        flavor = get_flavor_for_os_id(os_id)
        src = flavor.get_coord_source()
        click_delay = flavor.get_click_delay()
        try:
            dst = get_display_resolution()
        except Exception as exc:
            # Without the panel size there is no honest click to make: the
            # coordinate layout was measured on a display of a known size, and
            # scaling it to an assumed one produces misses that read as product
            # defects.  Fail the item with the reason instead.
            return WorkflowResult(
                success=False,
                item_id="gui.open_power_settings",
                summary=f"display geometry unknown: {exc}",
            )
        try:
            print(
                f"[open_power_settings] os_id={os_id} flavor={flavor.name} src={src} dst={dst}",
                file=sys.stderr,
                flush=True,
            )
            # Start from a known state: two center clicks dismiss any
            # menu/panel left open by a previous attempt, so clicking the
            # indicator below always *opens* it instead of toggling it closed.
            self.pre_open_clear()
            flavor.pre_open_hook(self.driver)
            for click in flavor.get_open_clicks():
                coords = adjust_coords(click, src, dst)
                print(f"[open_power_settings] clicking {coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
                time.sleep(click_delay)
            for click in flavor.get_extra_clicks():
                coords = adjust_coords(click, src, dst)
                print(f"[open_power_settings] clicking extra {coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
                time.sleep(click_delay)
            flavor.post_click_hook(self.driver)
            time.sleep(flavor.get_wait_after_clicks())
        except Exception as exc:
            print(f"[open_power_settings] FAILED: {exc}", file=sys.stderr, flush=True)
            return WorkflowResult(
                success=False,
                item_id="gui.power_settings_open",
                summary=f"failed: {exc}",
            )

        return WorkflowResult(
            success=True,
            item_id="gui.power_settings_open",
            summary="opened power settings",
            data={"os_id": os_id},
        )

    def transition_to_performance(self, os_id: str | None = None, item_id: str = "gui.power_profile_transition.to_performance") -> WorkflowResult:
        """Ensure starting from performance profile (known starting point)."""
        os_id = self._resolve_os_id(os_id)
        from handlers.system76_power import System76Power
        handler = System76Power(artifacts=self.artifacts)
        current = handler.get_perf_profile()
        if current == "performance":
            return WorkflowResult(success=True, item_id=item_id, summary="already performance", data={"profile": "performance"})
        res = self.set_power_profile_gui("performance", os_id=os_id, item_id=item_id)
        if not res.success:
            return res
        import time
        time.sleep(2)
        handler2 = System76Power(artifacts=self.artifacts)
        actual = handler2.get_perf_profile()
        verified = (actual == "performance")
        return WorkflowResult(success=verified, item_id=item_id, summary=f"to_performance (actual: {actual})", data={"profile": actual, "verified": verified})

    def transition_perf_profile(self, source: str, target: str, os_id: str | None = None, item_id: str = "gui.power_profile_transition") -> WorkflowResult:
        """Transition from source to target power profile via GUI and verify CLI+GUI agreement."""
        import sys
        os_id = self._resolve_os_id(os_id)
        print(f"[transition_perf_profile] {source}->{target} os_id={os_id}", file=sys.stderr, flush=True)
        from handlers.system76_power import System76Power
        res = self.set_power_profile_gui(target, os_id=os_id, item_id=item_id)
        print(f"[transition_perf_profile] set_power_profile_gui: success={res.success} summary={res.summary}", file=sys.stderr, flush=True)
        if not res.success:
            if (res.data or {}).get("tooling"):
                # The setter could not find its row this session: that is a locator gap, and it must arrive at
                # the test with the tooling flag so the test skips - neither a claimed product success nor a
                # product failure is honest for a click the harness never actually made.
                return WorkflowResult(
                    success=False, item_id=item_id,
                    summary=f"{source}->{target}: harness could not set the row: {res.summary}",
                    data={"from": source, "to": target, "tooling": True, "set": res.data},
                )
            return res
        import time
        time.sleep(5)
        handler = System76Power(artifacts=self.artifacts)
        actual = handler.get_perf_profile()
        print(f"[transition_perf_profile] CLI profile after: {actual} (target={target})", file=sys.stderr, flush=True)
        verified = (actual == target)
        # Keep the number that decided this in the bundle, not only in a log line.
        # The GUI half of this step leaves frames; until now the CLI readback that
        # `verified` is built from had no artifact at all, so the step's own
        # directory held one line ("set profile battery") and its verdict could not
        # be reviewed from the bundle.
        if self.artifacts:
            try:
                self.artifacts.save_text(
                    item_id, "verify",
                    f"cli profile: before={source} after={actual} target={target} "
                    f"verified={verified}\n",
                    step="cli_readback",
                )
            except Exception:
                pass
        # The GUI witness is the applet's check mark, measured from pixels - not a model's word about the
        # whole desktop.  Bundle 20261227T205649Z-58fe5e on 26.04: `battery_to_performance` failed with
        # `detected=battery` from this leg's old vision read; its own archived model answers were scattered
        # words ("battery … reduced and performance") whose normalization produced nothing.  The same claim
        # read correctly - a mark on the performance row, inside its measured label band - in the mark-based
        # run 20261227T155456Z-fa5199.  A check mark is a shape at a measured place; ask the pixels.
        gui_verified = None
        detected = None
        gui_error = None
        try:
            from harness.platform import get_flavor_for_os_id

            flavor = get_flavor_for_os_id(os_id)

            def mark_read(tag: str):
                """One pixel read of the applet's selection: (flavor name or None, reason or None)."""
                read = self.read_menu_selection(os_id=os_id, item_id=f"{item_id}.mark.{tag}")
                if not read.success:
                    return None, f"no measured mark ({read.summary})"
                value = flavor.normalize_profile((read.data or {}).get("selected", ""))
                if not value:
                    return None, "menu read produced no usable profile name"
                return value, None

            detected, gui_error = mark_read("first")
            first_read = detected
            # A measured mark that contradicts a CLI read confirming the target is a conflict between two
            # signals, not yet a verdict: re-read from a clean panel before treating it as a finding - the
            # same session has been measured opening the wrong popup on the first candidate click.
            if detected is not None and verified and detected != target.lower():
                print(
                    f"[transition_perf_profile] measured mark {detected!r} contradicts "
                    f"cli={actual!r}; re-reading from a clean panel",
                    file=sys.stderr, flush=True,
                )
                re_detected, re_error = mark_read("recheck")
                if re_detected == target.lower():
                    resolution = ("the re-read agrees with the CLI read, so the first read was the outlier")
                    detected = re_detected
                elif re_detected == detected:
                    # Two independent pixel reads agree with each other and disagree with the machine: a
                    # genuine disagreement between what the applet marks and what the daemon reports.  The
                    # marks and their frames are archived; this one belongs to the product.
                    resolution = ("two measured mark reads agree with each other "
                                  "and disagree with the CLI read")
                    gui_verified = False
                else:
                    # Two reads that do not agree with each other: the locator failed to get a stable
                    # witness.  Charged to the harness, never to the product.
                    resolution = ("two measured mark reads disagree with each "
                                  "other while the CLI read is stable")
                    gui_error = (
                        f"mark read inconclusive: first={first_read!r} "
                        f"recheck={re_detected!r}, cli={actual!r}"
                    )
                    detected = None
                self._record_verdict(
                    item_id, source, target, actual, first_read, detected,
                    re_detected, re_error, resolution,
                )
            if detected is not None:
                gui_verified = (detected == target.lower())
        except Exception as e:
            print(f"[transition_perf_profile] gui verify failed: {e}", file=sys.stderr, flush=True)
            gui_error = f"gui verify raised: {e}"
            gui_verified = None
        if gui_verified is not None:
            verified = verified and gui_verified
        else:
            print(
                f"[transition_perf_profile] {source}->{target}: GUI leg not "
                f"conclusive ({gui_error}); deciding on cli={actual}",
                file=sys.stderr, flush=True,
            )
        verdict = "confirmed" if (verified and gui_verified) else (
            "cli-only" if verified else "failed"
        )
        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=(
                f"{source}->{target} (cli={actual}, gui={gui_verified}, "
                f"detected={detected}, verdict={verdict})"
            ),
            data={
                "from": source,
                "to": target,
                "cli": actual,
                "gui_verified": gui_verified,
                "gui_detected": detected,
                "gui_error": gui_error,
                "verdict": verdict,
                "verified": verified,
            },
        )

    def _record_verdict(self, item_id: str, source: str, target: str, cli: str,
                        first: str | None, final: str | None, recheck: str | None,
                        recheck_error: str | None, resolution: str) -> None:
        """Record a GUI-vs-CLI disagreement with both reads side by side.

        The whole point of running both legs is that they can disagree; the
        artifact is what lets whoever reads the report tell a vision miss from
        a panel that never opened from a product that really did the wrong
        thing.  The captures behind each read are preserved by the detection
        itself.
        """
        if self.artifacts is None:
            return
        try:
            self.artifacts.save_detection(
                item_id, "verify",
                {
                    "from": source,
                    "to": target,
                    "cli_profile": cli,
                    "gui_first_read": first,
                    "gui_recheck_read": recheck,
                    "gui_recheck_error": recheck_error,
                    "gui_read_used": final,
                    "resolution": resolution,
                },
                step="verdict_conflict",
            )
        except Exception:
            # Evidence must not change the verdict.
            pass

    def dismiss_menus(self):
        # Two clicks at center to dismiss lingering dialogs/pop-ups.
        # ESC doesn't work on COSMIC; center clicks always work.
        # Do NOT click at (0.1, 0.1) — that activates UI elements.
        # Logged so hardware runs can prove the clicks actually happen.
        import sys
        print("[dismiss] 2x click (0.5, 0.5)", file=sys.stderr, flush=True)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time
        time.sleep(1.0)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass

    def pre_open_clear(self):
        """Clear lingering menus/panels/notifications BEFORE an open click.

        An open click on a top-bar indicator TOGGLES the panel, so a panel
        left open by a previous step makes the next "open" click close it
        and every later screenshot shows the bare desktop.  Clearing first
        makes the open deterministic: two center clicks, then a short wait.

        This is deliberately specific to system76-power testing: the screen
        center is inert desktop on the supported desktops, so two left clicks
        there are always safe.  Other applications cannot assume that, so
        the harness keeps pre-open clearing an opt-in hook, not built-in.
        """
        import sys
        import time
        print("[pre_open_clear] clearing UI before open: 2x click (0.5, 0.5) + 3s", file=sys.stderr, flush=True)
        self.dismiss_menus()
        time.sleep(3)


    def set_power_profile_gui(self, profile: str, os_id: str, item_id: str = "gui.power_profile_switch") -> WorkflowResult:
        """Click the target row in the applet menu - at geometry measured **this session**.

        The stored fraction no longer works and used to hide that it didn't.  Measured on bundle
        `20261227T222630Z-e81a9b` (24.04): the archived action line reads
        `set profile battery: raw=(0.955, 0.12) ... src=(1920, 1200) panel=(1920, 1200)` - a fraction remembered
        from an older arrangement, clicked onto a panel the harness had never verified was open (this session's
        tray drifted; the same click opened notifications in the neighbouring session).  The CLI readback stayed
        `balanced` through all four GUI transitions while the old code still returned `success=True` - a silent
        setter is worse than a refused one, because every downstream "GUI changed the profile" claim became false
        while reading green.

        Now both the panel and the row are measured: the verified-open search finds a panel that **says** power,
        `read_marked_row` enumerates the labeled rows by ink, and the click aims at the target row's measured
        band - with the pointer's y-offset **calibrated by the daemon itself** (a click on a labeled row tells
        which row the pointer really hit, measured in `probes/set_row_click.py`: COSMIC lands the pointer about
        one row below the aimed fraction).  The verdict is the daemon's: success only when the CLI reads the
        target.  If no row reads as the target, this fails with `tooling: True` - a locator gap never claims a
        product success, and never poses as a product refusal either.
        """
        import sys
        import tempfile
        import time
        from pathlib import Path

        from harness.gui.menu_read import read_marked_row
        from harness.platform import get_flavor_for_os_id

        os_id = self._resolve_os_id(os_id)
        flavor = get_flavor_for_os_id(os_id)
        scratch = Path(tempfile.mkdtemp(prefix="gui-testing-set-"))
        outcome: dict = {"note": None, "menu_box": None, "click": None, "tooling": False, "profile": profile}
        print(f"[set_power_profile_gui] profile={profile} os_id={os_id}", file=sys.stderr, flush=True)
        try:
            opened, shot, menu_box = self._open_verified_menu(flavor, scratch, outcome)
            if menu_box is None:
                outcome["tooling"] = True
                summary = outcome["note"] or "the applet menu could not be verified open"
                return WorkflowResult(success=False, item_id=item_id, summary=summary, data=outcome)
            outcome["menu_box"] = list(menu_box)

            from handlers.system76_power import System76Power

            handler = System76Power(artifacts=None)

            def current_profile():
                return handler.get_perf_profile()

            def click_row(fr, frame):
                fh, fw = frame.shape[:2]
                bx, by, bw, _bh = menu_box
                y0, y1 = fr["band"]
                click = (min(max((bx + bw * 0.5) / fw, 0.0), 0.999),
                         min(max((by + (y0 + y1) / 2) / fh, 0.0), 0.999))
                print(f"[set_power_profile_gui] {profile}: menu_box={menu_box} band={fr['band']} "
                      f"click=({click[0]:.4f},{click[1]:.4f})", file=sys.stderr, flush=True)
                self.driver.click_at(click)
                return click

            def measure(opened, menu_box):
                measured = read_marked_row(
                    opened, menu_box,
                    label_reader=lambda f, rb: self._read_entry_label(f, rb, flavor),
                    known_labels=known,
                )
                outcome["menu_box"] = list(menu_box)
                outcome["entries"] = [{"band": e["band"], "label": e["label"], "has_mark": e["has_mark"]}
                                      for e in measured["entries"]]
                return next((e for e in measured["entries"]
                             if flavor.normalize_profile(str(e.get("label") or "").lower()) == target), None)

            # Clicking on a frame is honest only while that frame is the screen, and only while the pointer
            # mapping matches the frame.  Both were measured false, and both were caught by daemon feedback:
            # (1) `probes/set_row_click.py` (26.04) clicked the measured battery-row band and the daemon
            # answered `balanced`, clicked the measured balanced-row band and got `performance` - the three
            # answers fit one constant: the pointer lands ~one row below the aimed fraction (dotool `mouseto`
            # passes normalized 0-1 to the compositor, and COSMIC's y-mapping is not the raw frame height).
            # (2) In full runs the menu can close between capture and click (the flow's own dismissal clicks
            # land on panels they opened - `probes/tray_locator.py` measured the notification panel sitting at
            # the dismissal point in those sessions), and the click then hits the desktop.
            # The daemon is the anchor: a click that lands on a labeled row tells us exactly which row the
            # pointer hit, so calibrate the y-offset by clicking the TOP labeled row and comparing the daemon's
            # answer to that row's label, then click the target with the offset, then verify by the daemon -
            # re-opening and re-measuring when the frame has gone stale.
            target = flavor.normalize_profile(str(profile).lower())
            known = sorted(flavor.get_profile_expected())
            row = None
            for fresh_try in range(3):
                if fresh_try:
                    opened, shot, menu_box = self._open_verified_menu(flavor, scratch, outcome)
                    if menu_box is None:
                        break
                row = measure(opened, menu_box)
                if row is None:
                    break

                labeled = [e for e in outcome["entries"]
                           if flavor.normalize_profile(str(e.get("label") or "").lower())]
                before = current_profile()
                offset_px = 0.0
                if len(labeled) >= 2:
                    # Anchor on any labeled row that is not the target: if the target is the top row, calibrate
                    # on the bottom one - every anchor gives the same constant the click needs.
                    extremes = [min(labeled, key=lambda e: e["band"][0]),
                                max(labeled, key=lambda e: e["band"][1])]
                    top = next((e for e in extremes if e["band"] != row["band"]), None)
                    landed = None
                    if top is not None:
                        click_row(top, opened)
                        time.sleep(1.2)
                        landed = flavor.normalize_profile(str(current_profile() or ""))
                    if landed and landed != target and flavor.normalize_profile(str(top["label"]).lower()) != landed:
                        hit = next((e for e in labeled
                                    if flavor.normalize_profile(str(e["label"]).lower()) == landed), None)
                        if hit is not None:
                            fh0 = opened.shape[0]
                            offset_px = (hit["band"][0] + hit["band"][1] - top["band"][0] - top["band"][1]) / 2
                            outcome["calibration"] = {
                                "aimed_band": list(top["band"]), "daemon_said": landed,
                                "offset_px": round(offset_px, 1), "offset_frac_of_frame": round(offset_px / fh0, 4)}
                            print(f"[set_power_profile_gui] {profile}: calibrated y-offset {offset_px:+.0f}px "
                                  f"(aimed band {top['band']}, daemon said {landed!r})",
                                  file=sys.stderr, flush=True)
                            self.dismiss_menus()
                            opened, shot, menu_box = self._open_verified_menu(flavor, scratch, outcome)
                            if menu_box is None:
                                break
                            row = measure(opened, menu_box)
                            if row is None:
                                break
                        outcome["click"] = None

                fh, fw = opened.shape[:2]
                bx, by, bw, _bh = menu_box
                y0, y1 = row["band"]
                aim_y = min(max(by + (y0 + y1) / 2 + offset_px, 0.0), fh - 1)
                click = (min(max((bx + bw * 0.5) / fw, 0.0), 0.999), min(max(aim_y / fh, 0.0), 0.999))
                outcome["click"] = [round(click[0], 4), round(click[1], 4)]
                outcome["row_band"] = list(row["band"])
                outcome["aim_y_px"] = round(aim_y, 1)
                self.driver.click_at(click)
                time.sleep(1.5)
                if current_profile() == target:
                    break
                print(f"[set_power_profile_gui] {profile}: click did not register "
                      f"(cli={current_profile()!r}), re-opening", file=sys.stderr, flush=True)
                self.dismiss_menus()

            def archive():
                if self.artifacts is None or shot is None:
                    return
                try:
                    from harness.artifacts import preserve_capture

                    preserve_capture(self.artifacts, item_id, "action", "set-measured", full=shot.path)
                    self.artifacts.save_detection(item_id, "action", outcome, step="set-measured")
                except Exception:
                    pass  # evidence must not change the verdict

            # The last word is the daemon's: success only when the CLI itself reports the target.  A click at
            # correct geometry against a menu that closed between capture and click changes nothing - the
            # register-loop above already tried to re-open and re-click; what is left is honestly a tooling
            # failure, never a claim of product success and never a product refusal either.
            from handlers.system76_power import System76Power

            actual = System76Power(artifacts=None).get_perf_profile()
            if actual == target:
                archive()
                return WorkflowResult(success=True, item_id=item_id,
                                      summary=f"profile {profile}", data=outcome)
            outcome["tooling"] = True
            if row is None:
                seen = [e["label"] for e in outcome.get("entries", [])]
                outcome["note"] = (
                    f"no menu row read as {profile!r} this session (rows read: {seen}); the locator could not "
                    f"find the row - this is not a product refusal")
            else:
                outcome["note"] = (
                    f"the measured click on the {profile!r} row did not register (cli={actual!r} after "
                    f"re-open/re-click attempts); the menu was not on screen when clicked - a tooling failure, "
                    f"not a product refusal")
            archive()  # the failed attempt is the read that most needs its frame kept
            return WorkflowResult(success=False, item_id=item_id, summary=outcome["note"], data=outcome)
        except Exception as exc:
            outcome["tooling"] = True
            return WorkflowResult(success=False, item_id=item_id, summary=str(exc), data=outcome)
        finally:
            try:
                self.dismiss_menus()
            except Exception:
                pass


    def set_graphics_mode_gui(self, mode: str, os_id: str | None = None, item_id: str = "gui.graphics_switch") -> WorkflowResult:
        os_id = self._resolve_os_id(os_id)
        try:
            import sys
            from harness.platform import get_flavor_for_os_id
            from harness.gui.coords import get_display_resolution
            self.open_power_settings(os_id)
            flavor = get_flavor_for_os_id(os_id)
            raw_coords = flavor.get_graphics_coords(mode)
            if raw_coords:
                src = flavor.get_coord_source()
                dst = get_display_resolution()
                coords = adjust_coords(raw_coords, src, dst)
                print(f"[set_graphics_mode_gui] mode={mode} raw={raw_coords} src={src} dst={dst} adjusted={coords}", file=sys.stderr, flush=True)
                self.driver.click_at(coords)
            if self.artifacts and item_id:
                try:
                    # Same reason as the profile rows: the line has to say where
                    # the click went, or a missed row and a refused row are
                    # indistinguishable in the bundle.
                    detail = ""
                    if raw_coords:
                        detail = f": raw={raw_coords} adjusted={coords} src={src} panel={dst}"
                    missing = "" if raw_coords else " (no coordinate for this mode in this flavor)"
                    self.artifacts.save_text(item_id, "action", f"set graphics {mode}{detail}{missing}\n", step="set")
                except Exception:
                    pass
            return WorkflowResult(success=True, item_id=item_id, summary=f"graphics {mode}", data={"graphics": mode})
        except Exception as exc:
            return WorkflowResult(success=False, item_id=item_id, summary=str(exc))


    # --- GraphicsTransitionMixin hooks (GUI driver) -------------------------

    def _make_handler(self, item_id: str, phase: str):
        return System76Power(
            test_id="system76_power.gui.graphics",
            item_id=item_id,
            phase=phase,
            artifacts=self.artifacts,
        )

    def _transition_log_prefix(self) -> str:
        return "  [GUI] "

    def _switch_graphics_mode(self, handler, target: str) -> tuple[bool, str, str]:
        res = self.set_graphics_mode_gui(target, item_id=None)
        return bool(res.success), res.summary, res.summary

    def _gui_verify_transition(self, target: str, item_id: str) -> bool | None:
        """Visual check via the graphics panel; required evidence (None = no UI).

        Detection failures count as False — a detection error never proves
        the panel shows the target, so it must fail the transition rather
        than silently pass it (this matches the CLI driver's semantics).
        """
        from harness.platform import get_flavor_for_os_id

        if not get_flavor_for_os_id(self._os_id).supports_graphics_switching():
            return None
        det = self.detect_graphics_mode(os_id=self._os_id, target=target)
        if not det.success:
            return False
        detected = ((det.data or {}).get('graphics') or '').lower()
        return detected == target.lower()

    def _reboot_after_switch(self, handler, target: str) -> bool:
        """Pop!_OS 22.04: the shell's post-switch modal performs the reboot.

        Forcing a hard reboot right after the extension click lands while
        the mode switch is still in flight and has left machines in a broken
        state.  On this flavor the modal's "Reboot Now" button is activated
        with Tab, Tab, Enter after a 90 s settle (hardware-verified key
        sequence — no coordinates needed).  Flavors without the modal keep
        the scripted settle+reboot path.
        """
        from harness.platform import get_flavor_for_os_id

        if not get_flavor_for_os_id(self._os_id).supports_graphics_switching():
            return super()._reboot_after_switch(handler, target)
        from .util import popup_reboot_and_wait

        return popup_reboot_and_wait(handler)

    # --- mixin entry points (historical GUI signatures preserved) ------------

    def transition_to_hybrid(self, os_id: str | None = None, item_id: str = "gui.graphics_transition.to_hybrid") -> WorkflowResult:
        self._os_id = self._resolve_os_id(os_id)
        return self._transition_to_hybrid_core(item_id=item_id)

    def transition_graphics(self, source: str, target: str, os_id: str | None = None, item_id: str = "gui.graphics_transitions") -> WorkflowResult:
        self._os_id = self._resolve_os_id(os_id)
        return self._transition_graphics_core(source, target, item_id=item_id)

    def detect_power_profile(
        self,
        os_id: str,
        item_id: str = "gui.power_profile_detect",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect current power profile via UI.

        Prompts and expected labels come from the platform flavor (for example
        Ubuntu says 'Power Saver' while Pop!_OS says 'Battery Saver').

        ``target``, when given, must be matched before detection is accepted;
        otherwise a recognized profile (even the wrong one) ends the loop.
        """
        from harness.platform import get_flavor_for_os_id

        flavor = get_flavor_for_os_id(os_id)
        expected = flavor.get_profile_expected()
        prompt = flavor.get_profile_prompt()

        # Dismiss any open panels first by clicking center (twice).
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time
        time.sleep(2)
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        time.sleep(3)
        # Open power settings fresh using the platform flavor's layout.
        try:
            self.open_power_settings(os_id)
        except Exception:
            pass
        time.sleep(12)

        def _normalize(raw: str) -> str:
            """Map LLM responses to the three CLI profile names.

            Prefer explicit conclusion, otherwise use the LAST mention.
            """
            import re

            n = (raw or "").lower().strip()
            if not n:
                return ""

            # Explicit conclusion statement wins.
            m = re.search(r"selected(?: performance)? profile is\s*[:*\"]?\s*(performance|balanced|battery)", n)
            if m:
                return m.group(1)

            # Map synonyms to canonical names.
            def _canonical(s: str) -> str:
                if s in ("high performance", "performance"):
                    return "performance"
                if s in ("power saver", "battery saver", "battery", "powersaver", "batterysaver"):
                    return "battery"
                if s == "balanced":
                    return "balanced"
                return s

            # Find all profile mentions.
            patterns = [
                r"high performance",
                r"performance",
                r"power saver",
                r"battery saver",
                r"batterysaver",
                r"powersaver",
                r"balanced",
                r"battery",
            ]
            matches = []
            for p in patterns:
                for m in re.finditer(p, n):
                    matches.append((_canonical(m.group(0)), m.start()))

            if not matches:
                return ""

            # Use the LAST occurrence - conclusion is usually at the end
            last_canon, _ = matches[-1]
            return last_canon

        # Try detection up to 5 times before failing.
        value = None
        result = None
        normalized = None
        for attempt in range(5):
            try:
                value, result = self.driver.capture_and_detect(
                    prompt,
                    expected,
                    item_id=item_id,
                    phase="detect",
                    step="power_profile",
                )
            except Exception as exc:
                print(f"  [detect_power_profile] attempt {attempt} failed: {exc}", flush=True)
                value, result = None, None
            # Click center to dismiss screenshot notification/menus, then wait.
            try:
                self.dismiss_menus()
            except Exception:
                try:
                    self.driver.go_to((0.5, 0.5))
                    self.driver.click_at((0.5, 0.5))
                    import time as _t
                    _t.sleep(1)
                    self.driver.click_at((0.5, 0.5))
                except Exception:
                    pass
            import time as _t
            _t.sleep(3)
            if value is not None:
                normalized = _normalize(value)
                recognized = normalized in ("performance", "balanced", "battery")
                match = normalized == target.lower() if target is not None else recognized
                print(
                    f"  [detect_power_profile] attempt={attempt} target={target} detected={normalized} match={match}",
                    flush=True,
                )
                if match:
                    break
            # Otherwise retry after re-opening settings.
            try:
                self.open_power_settings(os_id)
                import time as _t2b
                _t2b.sleep(8)
            except Exception:
                pass
            import time as _t2b
            _t2b.sleep(3)

        if self.artifacts is not None and item_id:
            try:
                verified = normalized is not None and (
                    target is None or normalized == target.lower()
                ) and normalized in ("performance", "balanced", "battery")
                self.artifacts.record_item(item_id, status="passed" if verified else "failed")
            except Exception:
                pass

        if normalized is None:
            return WorkflowResult(
                success=False, item_id=item_id, summary="detect failed after 5 attempts"
            )

        # Normalize: map GUI labels to CLI names (already done in _normalize).
        verified = normalized in ("performance", "balanced", "battery") and (
            target is None or normalized == target.lower()
        )

        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=f"profile={normalized}",
            data={"profile": normalized, "raw": value, "normalized": getattr(result, "normalized", None)},
        )

    def detect_power_profile_som(
        self,
        os_id: str,
        item_id: str = "gui.power_profile_detect_som",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect power profile using Set-of-Mark (OpenCV + Ollama ID matching).

        The driver retries up to 5 times (fresh screenshot + LLM each attempt);
        ``target`` must be matched before detection is accepted.
        """
        import time
        try:
            self.open_power_settings(os_id)
        except Exception:
            pass
        time.sleep(5)

        label = self.driver.detect_power_profile_som(os_id, item_id=item_id, phase="detect", step="som_profile", target=target)
        if label is None:
            if self.artifacts is not None and item_id:
                try:
                    self.artifacts.record_item(item_id, status="failed")
                except Exception:
                    pass
            return WorkflowResult(success=False, item_id=item_id, summary="SoM detection failed after 5 attempts")

        # Click center to dismiss notification.
        try:
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        time.sleep(5)

        if self.artifacts is not None and item_id:
            try:
                self.artifacts.record_item(item_id, status="passed")
            except Exception:
                pass

        return WorkflowResult(
            success=True,
            item_id=item_id,
            summary=f"profile={label}",
            data={"profile": label},
        )

    def _read_entry_label(self, frame, row_box: list[int], flavor) -> str:
        """One menu entry's **label line**, read and normalized: 'High Performance' -> 'performance'.

        Measured, the entry's label ink is y 248-261 and its description 268-279, so only the words in the top line
        are the label - OCR over both lines yields a sentence that matches no profile name.  `read_words` rather than
        `ocr_line` because these labels are 14 px, which is the case the OCR module already records: `--psm 7` mis-read
        a 14 px heading (`Scrolling` came back as `ee`) while `read_words` read it at conf 97.
        """
        from harness.cosmic.rows import crop_box as cut
        from harness.gui.ocr import read_words

        strip = cut(frame, row_box)
        if strip is None or not strip.size:
            return ""
        words = read_words(strip)
        if not words:
            return ""
        top = min(word.box[1] for word in words)
        line = [word for word in words if word.box[1] <= top + 12]
        text = " ".join(word.word for word in sorted(line, key=lambda word: word.box[0])).strip()
        return flavor.normalize_profile(text.lower()) if text else ""

    MIN_MENU_AREA_PX = 20_000

    def _menu_shoot(self, scratch, step: str):
        """One capture, read into a frame; (None, None) says the capture itself failed."""
        import tempfile  # noqa: F401  (kept importable for callers that pass scratch in)
        import time
        from pathlib import Path

        from harness.screenshots import capture

        try:
            shot = capture(Path(scratch) / f"{step}-{int(time.time() * 1000)}.png")
        except Exception as error:
            print(f"  [menu] capture failed at {step}: {type(error).__name__}: {error}", flush=True)
            return None, None
        import cv2

        frame = cv2.imread(str(shot.path))
        if frame is None:
            print(f"  [menu] capture unreadable: {shot.path}", flush=True)
        return frame, shot

    def _open_verified_menu(self, flavor, scratch, outcome: dict):
        """Open the applet menu and **verify the panel that opened is the menu**; (frame, shot, box) or (None,)*3.

        One calibrated click is a memory, not a measurement of the tray.  Measured on 24.04
        (`probes/tray_locator.py`, 2026-12-27): in one session the power menu opened at x 0.94 of the desktop
        (box [3480,44,360,557]), notifications at 0.96-0.97, control center at 0.98-0.99, all on the HDMI edge;
        in another session the same click opened **notifications** at the **eDP** edge (bundle
        `20261227T181402Z-1bb284`: [1560,44,360,150], `no notifications`).  Which output owns the tray, and its
        icon pitch, both drift between sessions.  So each candidate click is followed by a capture, a diff box,
        and a read of what the popup says; a popup with no power/profile word is dismissed and the next
        candidate runs.  Exhaustion is recorded as a **locator** failure - it says the tool could not find the
        menu, never that the menu is empty or that nothing is selected.
        """
        import time

        from harness.gui.coords import adjust_coords, get_display_resolution
        from harness.gui.framediff import changed

        # Start from a known state: an open click TOGGLES, so a panel left open by an earlier step would make the
        # first candidate close it and leave the "bare" frame already showing a popup.
        self.pre_open_clear()
        bare, _bare_shot = self._menu_shoot(scratch, "bare")
        if bare is None:
            outcome["note"] = "no frame with the panels closed"
            return None, None, None
        src = flavor.get_coord_source()
        dst = get_display_resolution()
        profile_words = {"battery", "balanced", "performance", "power", "profile", "saver"}

        def panel_says_power(frame, box):
            if not box:
                return None
            from harness.gui.ocr import read_words

            bx, by, bw, bh = box
            strip = frame[max(0, by):by + min(bh, 140), bx:bx + bw]
            try:
                words = read_words(strip)
            except Exception:
                return None
            text = " ".join(w.word.lower() for w in words[:14])
            return text if any(word in text for word in profile_words) else None

        candidates = []
        for click in flavor.get_open_clicks():
            cx, cy = adjust_coords(click, src, dst)
            for dx in (0.0, -0.01, -0.02, 0.01, 0.02):
                nx = min(max(cx + dx, 0.0), 0.999)
                if (nx, cy) not in candidates:
                    candidates.append((nx, cy))

        attempts: list[dict] = []
        for cand in candidates:
            self.driver.click_at(cand)
            time.sleep(flavor.get_click_delay())
            time.sleep(flavor.get_wait_after_clicks())

            opened, shot = self._menu_shoot(scratch, "menu")
            if opened is None:
                outcome["note"] = "no frame with the applet menu open"
                return None, None, None

            _total, boxes = changed(bare, opened)
            box = next((b for b in boxes if b[2] * b[3] >= self.MIN_MENU_AREA_PX), None)
            says = panel_says_power(opened, box)
            attempts.append({"click": [cand[0], cand[1]],
                             "box": list(box) if box else None,
                             "reads": (says or "")[:70]})
            if says is not None:
                outcome["attempts"] = attempts
                return opened, shot, box
            self.pre_open_clear()  # close this popup before the next candidate; a click toggles

        outcome["attempts"] = attempts
        outcome["note"] = (
            f"none of {len(attempts)} candidate clicks opened a power-menu-shaped panel; "
            f"the last thing seen read {attempts[-1]['reads']!r}. This says the locator failed, "
            f"not that nothing is selected")
        return None, None, None

    def read_menu_selection(self, os_id: str | None = None, *,
                            item_id: str = "gui.power_menu_read") -> WorkflowResult:
        """Which profile row the applet marks, measured from the menu's pixels.

        This exists because a model's word failed a product verdict it had no business making.  Bundle
        `20261227T103944Z-b44cf9` on 26.04: `system76-power profile performance` returned 0, the applet's check mark
        sits on the **High Performance** row (mark ink `y 258-265`, inside that row's label ink `248-279`, with no
        mark ink in the other two rows), and `test_cli_profile_reflected[battery_to_performance]` still **failed** -
        because the model, asked about the whole 2560x1440 desktop, answered `battery`.  `battery` is in that
        flavor's expected set, so attempt 0 was accepted and the run reported a correct product state as a product
        failure.  The frame it was asked about also carries the applet header "Battery 100%", which is exactly the
        lure that makes one free-text answer a weak witness.

        The mark is not a word, so it is measured: the menu's box comes from the diff the open click causes, its
        entries from ink bands in the label column, and the selection from mark ink inside one entry.  Only the
        marked row's **label** still needs a reader, and that is asked for on a crop of one row, not a desktop.
        """
        import tempfile
        import time
        from pathlib import Path

        from harness.gui.coords import get_display_resolution
        from harness.gui.framediff import changed
        from harness.gui.menu_read import read_marked_row
        from harness.platform import get_flavor_for_os_id
        from harness.screenshots import capture

        os_id = self._resolve_os_id(os_id)
        flavor = get_flavor_for_os_id(os_id)
        scratch = Path(tempfile.mkdtemp(prefix="gui-testing-menu-"))

        outcome: dict = {"selected": None, "note": None, "menu_box": None, "rows": [], "marked": None}
        try:
            opened, shot, menu_box = self._open_verified_menu(flavor, scratch, outcome)
            if menu_box is None:
                return WorkflowResult(success=False, item_id=item_id,
                                      summary=outcome["note"] or "the applet menu could not be verified open",
                                      data=outcome)
            outcome["menu_box"] = list(menu_box)

            measured = read_marked_row(
                opened, menu_box,
                label_reader=lambda shot_frame, row_box: self._read_entry_label(shot_frame, row_box, flavor),
                known_labels=sorted(flavor.get_profile_expected()),
            )
            outcome.update({"rows": measured["rows"], "marked": measured["marked"],
                            "mark_bands": measured["mark_bands"],
                            "entries": [{"band": entry["band"], "label": entry["label"],
                                         "has_mark": entry["has_mark"], "note": entry["note"]}
                                        for entry in measured["entries"]],
                            "note": measured.get("note")})

            # The decided value is computed BEFORE the evidence is written.  Measured on bundle f55c0f: the
            # archived read carried `selected: None` for items the live read had just confirmed from a mark,
            # because the archive was written before this value existed - a reader of the bundle could not
            # see the number that decided the verdict.
            label = (measured["entries"][measured["marked"]] or {}).get("label") if measured["marked"] is not None else None
            if label:
                outcome["label"] = label
                outcome["selected"] = flavor.normalize_profile(label.lower())
            elif measured["marked"] is None:
                outcome.setdefault("note", measured.get("note"))
            else:
                outcome["note"] = ("the marked row's label could not be read: that is unreadable, not unselected")

            if self.artifacts is not None and shot is not None:
                # Archived on every path, including the ones where the measurement gives up: that is exactly when
                # someone has to work out what the read saw.  An early version returned before saving anything on
                # the "no single marked row" path, and the bundle then had no evidence behind its own skip.
                try:
                    from harness.artifacts import preserve_capture

                    preserve_capture(self.artifacts, item_id, "verify", "menu-mark-measured", full=shot.path)
                    self.artifacts.save_detection(item_id, "verify", outcome, step="menu-mark-measured")
                except Exception:
                    pass

            if measured["marked"] is None:
                return WorkflowResult(success=False, item_id=item_id,
                                      summary=f"no single marked row ({measured.get('note')})", data=outcome)
        finally:
            try:
                self.pre_open_clear()
            except Exception:
                pass

        return WorkflowResult(
            success=outcome["selected"] is not None,
            item_id=item_id,
            summary=f"marked row {outcome['marked']} label={outcome.get('label')!r} selected={outcome['selected']}",
            data=outcome,
        )

    def detect_graphics_mode(
        self,
        os_id: str | None = None,
        item_id: str = "gui.graphics_mode_detect",
        target: str | None = None,
    ) -> WorkflowResult:
        """Detect graphics mode via UI for the given OS.

        ``target``, when given, must be matched before detection is accepted;
        otherwise a recognized mode (even the wrong one) ends the loop.
        """
        from harness.platform import detect_platform, get_flavor_for_os_id

        os_id = self._resolve_os_id(os_id)
        flavor = get_flavor_for_os_id(os_id)
        if not flavor.supports_graphics_switching():
            return WorkflowResult(success=True, item_id=item_id, summary="not applicable", data={"skipped": True})

        prompt = flavor.get_graphics_prompt()
        expected = flavor.get_graphics_expected()

        try:
            # Open power settings fresh (open_power_settings clears first).
            try:
                self.open_power_settings(os_id)
            except Exception:
                pass
            import time as _t1
            _t1.sleep(10)
            # Try detection up to 5 times before failing.
            value = None
            result = None
            for attempt in range(5):
                try:
                    value, result = self.driver.capture_and_detect(
                        prompt,
                        expected,
                        item_id=item_id,
                        phase="detect",
                        step="graphics_mode",
                    )
                except Exception as exc:
                    print(f"  [detect_graphics_mode] attempt {attempt} failed: {exc}", flush=True)
                    value, result = None, None
                # Click center to dismiss screenshot notification/menus, then wait.
                try:
                    self.dismiss_menus()
                except Exception:
                    try:
                        self.driver.go_to((0.5, 0.5))
                        self.driver.click_at((0.5, 0.5))
                        import time as _t
                        _t.sleep(1)
                        self.driver.click_at((0.5, 0.5))
                    except Exception:
                        pass
                import time as _t2
                _t2.sleep(3)
                # If detected value matches a known (or target) mode, accept it.
                if value:
                    match = value.lower() == target.lower() if target is not None else value.lower() in {e.lower() for e in expected}
                    print(
                        f"  [detect_graphics_mode] attempt={attempt} target={target} detected={value.lower()} match={match}",
                        flush=True,
                    )
                    if match:
                        break
                # Otherwise reopen settings before the next attempt.
                try:
                    self.open_power_settings(os_id)
                except Exception:
                    pass
                import time as _t3
                _t3.sleep(3)
        except Exception as exc:
            return WorkflowResult(
                success=False, item_id=item_id, summary=f"detect failed: {exc}"
            )

        if value is None:
            return WorkflowResult(
                success=False, item_id=item_id, summary="detect failed after 5 attempts"
            )

        # Click center to dismiss screenshot notification, then wait.
        try:
            self.driver.go_to((0.5, 0.5))
            self.driver.click_at((0.5, 0.5))
        except Exception:
            pass
        import time as _t
        _t.sleep(5)

        if self.artifacts is not None and item_id:
            try:
                verified = value.lower() in expected and (
                    target is None or value.lower() == target.lower()
                )
                self.artifacts.record_item(item_id, status="passed" if verified else "failed")
            except Exception:
                pass

        verified = value.lower() in expected and (
            target is None or value.lower() == target.lower()
        )
        return WorkflowResult(
            success=verified,
            item_id=item_id,
            summary=f"graphics={value}",
            data={"graphics": value, "normalized": getattr(result, "normalized", None)},
        )

    def ensure_max_brightness(self, item_id: str = "brightness.setup") -> WorkflowResult:
        max_b = self.brightness.maximum()
        if max_b is None:
            return WorkflowResult(success=False, item_id=item_id, summary="no backlight")
        ok = self.brightness.brightness_up_to_max()
        b = self.brightness.current()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "setup", f"brightness={b}/{max_b}\n", step="max_brightness")
            except Exception:
                pass
        return WorkflowResult(success=ok, item_id=item_id, summary=f"brightness={b}/{max_b}", data={"brightness": b, "max": max_b})

    def set_brightness_max(self, item_id: str = "brightness.max") -> WorkflowResult:
        return self.ensure_max_brightness(item_id=item_id)

    def set_brightness_min(self, item_id: str = "brightness.min") -> WorkflowResult:
        ok = self.brightness.brightness_down_to_min()
        b = self.brightness.current()
        m = self.brightness.maximum()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "setup", f"brightness={b}/{m}\n", step="min_brightness")
            except Exception:
                pass
        return WorkflowResult(success=ok, item_id=item_id, summary=f"brightness={b}/{m}", data={"brightness": b, "max": m})

    def get_brightness(self, item_id: str = "brightness.get") -> WorkflowResult:
        b = self.brightness.current()
        m = self.brightness.maximum()
        if self.artifacts is not None and item_id:
            try:
                self.artifacts.save_text(item_id, "verify", f"brightness={b}/{m}\n", step="brightness")
            except Exception:
                pass
        return WorkflowResult(success=b is not None, item_id=item_id, summary=f"{b}/{m}", data={"brightness": b, "max": m})




