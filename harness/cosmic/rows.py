"""Where a COSMIC Settings control actually is, given where its words are.

Three measurements, all made on the 24.04 box and all of them contradicting the obvious guess:

1. **A control's indicator sits left of its label.**  The `Balanced` word was at x~2790 while the
   radio ring that visibly changed was at x 2720..2736 (runs/ctl3).  Comparing a repaint with the word
   box alone reports "nothing changed at that control" for every radio, checkbox and switch.
   `row_band()` widens a word box by four line-heights to the left and half a line-height up and down.
2. **A section heading is not a row.**  The bold `Keyboard shortcuts` heading is a label, and the row
   is `View and customize shortcuts`; clicking the heading produced a 116 px hover highlight and no
   state change.  Nothing here claims to classify headings from geometry — on one measured pair, the
   heading and the row differ only in text — so the check is on the **effect**: `looks_like_hover()`
   reports the hover signature and the witness decides.
3. **Aim at the middle of the row, not the first word.**  Rows are laid out with their label left and
   their indicator right; the middle of the row band is the point that is inside the row for every
   control kind measured (radio, switch, button).

Nothing here caches the window or the layout: the Displays items change both by dragging and by
changing modes, so geometry is re-read on every call.
"""
from __future__ import annotations

from typing import Any, Sequence

from ..gui.framediff import changed, contains, overlaps

__all__ = ["content_box", "row_band", "control_aim", "looks_like_hover", "effect_summary",
           "HOVER_MAX_PIXELS"]

#: a change under this many pixels is a hover highlight, not an effect.  Measured: a heading click
#: changed 116 px; a radio repaint changed 416 px; a switch changed ~736 px of accent bar.
HOVER_MAX_PIXELS = 200

#: fraction of a settings window's width taken by the sidebar.  Measured from the window the launch
#: changed: the sidebar's right edge sat at 0.24 of the window width on both COSMIC boxes.
SIDEBAR_FRACTION = 0.24

#: the window's header band, in pixels: the title and the back/quit buttons above the page content.
HEADER_BAND = 70


def content_box(window: Sequence[int]) -> list[int]:
    """The page's content area: the window minus the sidebar and the header band.

    Reading words from this box instead of the whole frame is what stops a page read picking up the
    wallpaper or the sidebar, both of which produced candidate matches in runs/ctl1.  A content box
    that does not end at the window's right edge reads wallpaper to the right of the window, and that
    is how a probe found words that were not in the window at all.
    """
    x, y, width, height = (int(value) for value in window)
    sidebar = int(SIDEBAR_FRACTION * width)
    return [x + sidebar, y + HEADER_BAND, width - sidebar, max(60, height - HEADER_BAND)]


def crop_box(frame, box: Sequence[int]):
    """Crop a frame to [x, y, width, height], clamped to the frame.

    Boxes in this harness come from measurements that can be a pixel or two off the frame's edge - a
    maximized window reported at the full output size, an output at the right of a multi-monitor frame -
    and numpy turns a slice that runs past the end into an empty array, which then fails somewhere far
    away as a shape error or an all-black OCR read.  So the clamp happens here, once, and a box that is
    entirely outside the frame returns None rather than an empty crop.
    """
    if frame is None or len(box) != 4:
        return None
    x, y, width, height = (int(value) for value in box)
    frame_height, frame_width = frame.shape[:2]
    left, top = max(0, x), max(0, y)
    right, bottom = min(frame_width, x + width), min(frame_height, y + height)
    if right - left < 1 or bottom - top < 1:
        return None
    return frame[top:bottom, left:right]


def row_band(box: Sequence[int], indicator: int = 4) -> list[int]:
    """A control's row, widened for the indicator that sits before its label.

    `indicator` is in line-heights: four to the left covers the 70 px gap measured between the
    `Balanced` word and its radio ring at this UI scale.
    """
    x, y, width, height = (int(value) for value in box)
    return [x - indicator * height, y - height // 2, width + indicator * height, height * 2]


def control_aim(box: Sequence[int]) -> tuple[int, int]:
    """The point to click for a control whose words are in `box`: the row's horizontal middle."""
    x, y, width, height = (int(value) for value in box)
    return (x + width // 2, y + height // 2)


def _word_parts(word: Any) -> tuple[str, list[int]]:
    """An OCR word as text+box, whether it arrives as an object or as a dict."""
    if isinstance(word, dict):
        return str(word.get("word", "")), [int(value) for value in word.get("box", [])]
    return str(getattr(word, "word", "")), [int(value) for value in getattr(word, "box", [])]


def switch_shapes(box: Sequence[int], words: Sequence[Any], *, margin: int = 140,
                  min_height: int = 16, min_width: int = 20) -> list[dict]:
    """The toggle shapes on a page, from their measured geometry rather than their spelling.

    Measured 2026-12-29 on the `Date & time applet` page: every switch there draws as one shape OCR reads
    as `Ol` - `[3302, 364, 36, 22]` and `[3302, 413, 36, 22]` - while the words on the same rows are 7-14 px
    tall.  So the control is recognised by **being at the right edge and being tall**, not by matching the
    glyph OCR happened to print.  That is the same lesson the Sound mute and the Applications rows taught:
    an icon is not a word, and a rule keyed to OCR's spelling of a picture breaks when OCR spells it
    differently on another day.

    `margin` is how far inside the content box's right edge a shape may start.  On the measured page the
    content region ends at x 3362 (the band right edge in the Sound survey's rows), the switch's box began
    at 3302 - 60 px inside - and the nearest label word ended 162 px before the switch began, so a 140 px
    margin separates the two with room to spare.  If a future page draws a switch further in, the aim
    report names the shape it chose and where, so a wrong margin is visible rather than silent.
    """
    if not box or not words:
        return []
    right = int(box[0]) + int(box[2])
    found = []
    for word in words:
        text, word_box = _word_parts(word)
        if len(word_box) != 4:
            continue
        x, y, width, height = word_box
        if height >= min_height and width >= min_width and x > right - margin:
            found.append({"word": text, "box": word_box, "aim": [x + width // 2, y + height // 2]})
    return sorted(found, key=lambda row: row["aim"][1])


def switch_aim_for(box: Sequence[int], words: Sequence[Any], label: str, *,
                   max_distance: int = 50) -> tuple[list[int] | None, str]:
    """The switch nearest to `label`'s row, or the reason there is no such aim.

    Returning a reason matters as much as returning a point: a row with no tall shape near it may be a
    dropdown or a button, and "this row is not a switch" is a fact the caller can print, while "None" invites
    a guess about coordinates.

    The pairing is by **nearest vertical distance, capped at about one row pitch** rather than by an
    exact-band test, because the measured page wraps: the applet's two toggle shapes are at y 364 and
    y 413 - a 49 px row pitch - and a `Date` row read at y 321 pairs with the upper shape, while `Seconds`
    at [3062, 419, 53, 10] sits level with its own shape at [3302, 413, 36, 22].  A strict same-band rule
    would call the first row switch-less.  So the cap is one measured row pitch (50 px), and the distance
    is printed with the aim: a pairing that leans is visible rather than silent, and a row whose nearest
    shape is 196 px away (`First`, measured against these two shapes) is refused rather than aimed at the
    next row's toggle.
    """
    shapes = switch_shapes(box, words)
    hits = []
    for word in words or []:
        text, word_box = _word_parts(word)
        if label.lower() in text.lower() and len(word_box) == 4:
            hits.append((word_box, text))
    if not hits:
        return None, (f"no word matching {label!r} on this page - the aim is unknown, and an unknown aim "
                      "is not clicked")
    for word_box, text in sorted(hits, key=lambda entry: entry[0][1]):
        centre_y = word_box[1] + word_box[3] // 2
        ranked = sorted(((abs(row["aim"][1] - centre_y), row) for row in shapes), key=lambda pair: pair[0])
        if ranked and ranked[0][0] <= max_distance:
            distance, shape = ranked[0]
            return shape["aim"], (f"{text!r} read at {word_box}, switch shape {shape['box']} "
                                  f"(OCR read that picture as {shape['word']!r}) {distance} px away, "
                                  f"aim {shape['aim']}")
    nearest = f", nearest shape {ranked[0][0]} px away" if ranked else ", no switch shape on the page at all"
    hit_boxes = [word_box for word_box, _ in hits]
    extra = f" (+{len(hit_boxes) - 1} more)" if len(hit_boxes) > 1 else ""
    return None, (f"{label!r} read at {hit_boxes[0]}{extra} with no switch shape within {max_distance} px"
                  f"{nearest} - the row may be a dropdown or a button, which is a different control")


def looks_like_hover(effect: dict[str, Any]) -> bool:
    """Whether a click's only effect was a hover highlight.

    Measured on Input devices > Keyboard shortcuts: clicking the bold `Keyboard shortcuts` **heading**
    (which is a label, not a control - the row is `View and customize shortcuts`) changed 116 px and
    no state.  A click that changes under ~200 px with no witness movement is the signature of aiming
    at a heading, a divider or a scroll area, and the workflow says so instead of reporting a step
    that appears to have worked.
    """
    pixels = effect.get("changed_pixels", 0)
    return 0 < pixels < HOVER_MAX_PIXELS and not effect.get("changed_at_other_control")


#: the fixed-shape answers the dock-presence question demands; see `classify_dock_answer`.
DOCK_ANSWER_MARKERS = {"yes": "DOCK: YES", "no": "DOCK: NO", "unclear": "DOCK: UNCLEAR"}


def classify_dock_answer(reply: str | None, text: str | None) -> tuple[bool | None, list[str]]:
    """What a dock-presence answer claims, as three states plus the icons named.

    A dock holds **icons**, which OCR cannot read - the measured bottom strip of a docked desktop OCRed
    to '' - so presence is asked of the model.  That makes the model a gate on *whether to measure*,
    never the verdict itself: the caller must abstain (skip) whenever this returns ``None``, and only
    ``True`` licenses a pixel measurement whose verdict comes from the strip diff.  A single free reply
    therefore colors nothing.

    The question (see `dock_present` in the settings workflow) demands the reply begin with exactly one
    of `DOCK: YES`, `DOCK: NO`, `DOCK: UNCLEAR` and then enumerate the icons seen.  Rules:

    * ``True``  - the YES marker, and at least one icon token enumerated after it: a claim with content;
    * ``False`` - the NO marker alone;
    * ``None``  - everything else, including both markers (contradiction), no marker, YES with no icon
      token, or no answer at all: the harness cannot see, which is not the same claim as "not there".

    Returns ``(seen, icons)``; icons are best-effort words from the enumeration line.
    """
    blob = " ".join(part for part in (reply, text) if part).upper()
    if not blob:
        return None, []
    yes, no, unclear = (m in blob for m in (DOCK_ANSWER_MARKERS["yes"], DOCK_ANSWER_MARKERS["no"],
                                            DOCK_ANSWER_MARKERS["unclear"]))
    if sum((yes, no, unclear)) != 1:
        return None, []
    icons: list[str] = []
    after = blob.split(DOCK_ANSWER_MARKERS["yes"], 1)[1] if yes else ""
    for token in after.replace(",", " ").split():
        word = token.strip(".:;").lower()
        if len(word) >= 3 and word.isalpha():
            icons.append(word)
    if yes:
        return (True if icons else None), icons
    return (False if no else None), icons


def effect_summary(before, after, aim: Sequence[int],
                   group_boxes: Sequence[tuple[str, Sequence[int]]] = ()) -> dict[str, Any]:
    """Where a click's change appeared, and whether that is the kind of change to expect.

    For a radio group the visible repaint is at the control that was **previously** selected (416 px
    at the `Balanced` ring when `High performance` was clicked), so `changed_at_aim: false` is not
    evidence of a missed click.  The witness commands decide the verdict; this records what the pixels
    did so that a reviewer can see the repaint and its location.
    """
    total, boxes = changed(before, after)
    at_aim = [box for box in boxes if contains(box, int(aim[0]), int(aim[1]))]
    at_other = []
    for label, box in group_boxes:
        if not box:
            continue
        band = row_band(box)
        if any(overlaps(band, change) for change in boxes):
            at_other.append(label)
    return {"changed_pixels": total, "boxes": boxes[:4], "changed_at_aim": bool(at_aim),
            "changed_at_other_control": at_other,
            "note": "for radio groups the repaint is at the previously selected control; the "
                    "witness commands are the verdict"}
