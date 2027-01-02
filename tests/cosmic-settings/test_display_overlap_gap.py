"""Overlap and gap: arrangements the compositor should not accept, reproduced on purpose.

Measured 2026-12-28 on 26.04, and the overlap was **the harness's own doing**: a disabled head keeps
its `Position` (the disabled HDMI-A-1 sat holding (0,0) while the enabled eDP-1 was moved to 0,0 to
repair a geometry read), and re-enabling the first head - which the enable-display workflow does by
design - landed two enabled outputs on the same origin.  The compositor accepted it; the physical
displays overlapped.  That is a product finding worth pinning precisely, and it needs two things:

* a **page item**: dragging one tile on top of another in the Displays page must not stack the
  outputs - if the page can build an overlap, the arrangement editor is missing its guard;
* a **reproduction item**: the exact CLI steps of the incident, so a fix anywhere in the stack is
  *seen* by the next run and a regression is *caught* by it.  A pass here means "we reproduced and
  witnessed the overlap and restored the box", not "stacking heads is fine": the product claim is
  the recorded state, the verdicts here are about reproduction and witness.

Everything restores; a capability that changes the desktop carries the residue duty (the incident
itself is the proof).

Run: ``./pytest.sh -k display_overlap_gap``.
"""
from __future__ import annotations

import pytest

from harness.cosmic.displays import (
    detected_states, layout_report_boxes, positions, set_enabled, set_positions, tile_slots,
)
from harness.cosmic.rows import content_box
from harness.gui.locate import locate
from harness.gui.ocr import OcrUnavailable, words_in_region

#: Which checklist lines this file settles, written verbatim - upstream's text for an upstream line, this
#: project's own additions document for ours.
#:
#: `scripts/checklist_join.py` joins coverage to a checkbox only through a declaration like this one or an exact
#: quote in the docstring - never by row position.  A positional join is what once put
#: `displays.rearrange_by_dragging` (a monitor-dragging test) on the Dock checkboxes "Changing position on screen
#: works." and "All Style settings take effect as expected.", and put `test_dock_autohide.py` on the Panel lines.
#:
#: `CHECKLIST` means the listed ids' verdicts settle the line.  `CHECKLIST_OBSERVED` means they looked at the
#: area and settle nothing - an affordance being present is not a device reconnecting - and only `CHECKLIST`
#: entries can mark a checkbox proven in the QA export.
CHECKLIST = {"Displays cannot be made to overlap by dragging one onto another.": ["added.display_overlap_gap"]}

CHECKLIST_OBSERVED = {}

pytestmark = [pytest.mark.cosmic, pytest.mark.destructive]

ITEM = "added.display_overlap_gap"

TILE_PROMPT = ("one of the display **pictures** in the drag-to-rearrange area - the drawn monitor "
               "tiles, not the text labels under them")
TILE_CONTEXT = ("The tiles are the pictures above the display labels; aim the centre of one picture.")


def _enabled_two(settings):
    before = positions()
    if len(before) < 2:
        candidates = settings.disabled_outputs()
        if candidates:
            settings.enable_display(candidates[0], item_id=f"{ITEM}.enable")
            before = positions()
    if len(before) < 2:
        pytest.skip(f"needs two enabled outputs; detected: {detected_states()}")
    return before


def _pack_side_by_side(boxes: dict[str, tuple[int, int, int, int]]) -> dict[str, tuple[int, int]]:
    """A layout that cannot overlap or gap: side by side, touching, in current left-to-right order."""
    wanted, x = {}, 0
    for name in sorted(boxes, key=lambda k: (boxes[k][0], boxes[k][1])):
        wanted[name] = (x, 0)
        x += boxes[name][2]
    return wanted


@pytest.fixture
def sane_layout(settings):
    """Start from a witnessed-CONTIGUOUS arrangement, and leave in one."""
    report = layout_report_boxes()
    if report["class"] != "CONTIGUOUS" and not set_positions(_pack_side_by_side(report["outputs"]))["restored"]:
        pytest.skip(f"could not normalize the starting arrangement: {report}")
    # The starting arrangement is an OBSERVATION, not a verdict: the artifact store admits only
    # real statuses (passed/failed/skipped/unknown), and inventing one for an intermediate
    # witness is how a test crashes instead of reporting (measured 2026-12-28, close4:
    # `status="info"` raised ArtifactError and turned both items into ERRORs).  It rides the log
    # here and lands in each item's final record.
    print(f"[displays] starting arrangement: {report['class']} {report['outputs']}", flush=True)
    yield report
    back = set_positions(_pack_side_by_side(layout_report_boxes()["outputs"]))
    if not back["restored"]:
        print(f"[displays] WARNING: leaving a non-normalized arrangement: {back}", flush=True)


def test_dragging_one_tile_onto_another_does_not_stack_the_outputs(settings, sane_layout):
    """The page claim: the arrangement editor must not let two tiles occupy the same origin."""
    nav = settings.go_to_page("displays", item_id=ITEM)
    if not nav.success:
        pytest.skip(f"Displays page unreachable: {nav.summary}")
    frame, shot = settings._shoot(ITEM, "verify", "displays-page")
    if frame is None:
        pytest.skip("no frame to read the Displays page from")
    region = content_box(settings.window) if settings.window else None
    try:
        words = words_in_region(frame, region)
    except OcrUnavailable as error:
        pytest.skip(f"OCR unavailable, so the arrangement area cannot be bounded: {error}")
    band, slots = tile_slots(words)
    if not band or len(slots) < 2:
        pytest.skip(f"the arrangement area could not be bounded (locator gap, not a product claim): "
                    f"band={band}, label columns={len(slots)}")

    outcome: dict = {}

    def attempt(x: int, y: int):
        start = positions()
        home = min(slots, key=lambda s: abs(s["x"] - x))
        other = max(slots, key=lambda s: abs(s["x"] - home["x"]))
        record = settings.drag((home["x"], home["y"]), (other["x"], other["y"]), item_id=ITEM)
        after = layout_report_boxes()
        outcome.update({"drag": record, "before": start, "after_boxes": after["outputs"],
                        "after_class": after["class"], "overlap_px": after["overlap_px"]})
        settings._shoot(ITEM, "verify", "arrangement-after-stack-drag")
        if after["class"] != "CONTIGUOUS":
            set_positions(start)   # witness first, then restore - the next start must be clean
            outcome["restored"] = layout_report_boxes()["class"]
        return positions() != start or after["class"] != "CONTIGUOUS", {
            "drag": record, "before": start, "after_boxes": after["outputs"],
            "after_class": after["class"], "overlap_px": after["overlap_px"],
            "note": ("the drag moved something or left the arrangement non-contiguous"
                     if positions() != start or after["class"] != "CONTIGUOUS"
                     else "the drag was refused and the arrangement stayed contiguous")}

    found = locate(frame, getattr(shot, "path", shot), TILE_PROMPT, region=band, verify=attempt,
                   artifacts=settings.artifacts, item_id=ITEM, step="stack-drag",
                   extra_context=TILE_CONTEXT)
    if not found.get("aim"):
        # Said with the locator's own sentence, because the two gaps are different and only one of them is about
        # the page: `locate` now reports a caller that broke its contract as `harness_fault`, and folding that into
        # "could not be aimed" would blame the Displays page for a mistake in this file.  Measured 2027-01-02, run
        # 20270102T003052Z-27c654: this callback returned a bare bool, and the item's recorded failure was
        # `TypeError: cannot unpack non-iterable bool object` on a candidate build.
        pytest.skip(f"no tile could be aimed (locator gap, never a statement about the page): {found.get('note')}")

    assert outcome.get("after_class") != "OVERLAP", (
        f"the Displays page accepted a tile stacked on another: {outcome}")
    settings.artifacts.record_item(
        ITEM, status="passed",
        summary=f"a drag that ended on the other tile left the arrangement "
                f"{outcome.get('after_class')} ({outcome.get('after_boxes')})")


def test_the_incident_overlap_is_reproducible_and_witnessed(settings, sane_layout):
    """The exact 2026-12-28 steps, re-run: disable the head at the origin, move the panel onto it,
    re-enable - and see what the compositor says when the second head lands.

    PASS = reproduced, witnessed, restored.  The product finding is the recorded witness: the
    compositor accepts two enabled heads on one origin when the arrangement is built through its own
    verbs.
    """
    boxes = layout_report_boxes()["outputs"]
    names = sorted(boxes)
    at_origin = [name for name in names if boxes[name][:2] == (0, 0)]
    other = [name for name in names if name not in at_origin]
    if not at_origin or not other:
        pytest.skip(f"the incident needs one head at (0,0) and another elsewhere: {boxes}")
    a, b = other[0], at_origin[0]
    start = positions()
    try:
        off = set_enabled(b, False)
        assert off["done"], f"could not disable {b}: {off['calls']}"
        moved = set_positions({a: (0, 0)})
        assert moved["restored"], f"could not move {a} onto the origin: {moved}"
        back_on = set_enabled(b, True)
        assert back_on["done"], f"could not re-enable {b}: {back_on['calls']}"
        witness = layout_report_boxes()
        assert witness["class"] == "OVERLAP", (
            f"the incident did NOT reproduce - the compositor answered {witness['class']} where "
            f"2026-12-28 measured OVERLAP: {witness} - that is the finding of a fix landing "
            f"somewhere in the stack, and this item's own claim (reproducible) fails honestly")
        settings.artifacts.record_item(
            ITEM, status="passed",
            summary=f"reproduction witnessed: disabled {b} (held (0,0)), moved {a} to (0,0), "
                    f"enabled {b} -> compositor accepted {witness['class']}: {witness['outputs']}. "
                    f"The product finding is this recorded witness; the verdict is that the "
                    f"incident is reproducible and the box was restored")
    finally:
        fixed = set_positions(_pack_side_by_side(layout_report_boxes()["outputs"]))
        if not fixed["restored"]:
            print(f"[displays] WARNING: could not restore a sane arrangement after the "
                  f"reproduction: {fixed}", flush=True)
