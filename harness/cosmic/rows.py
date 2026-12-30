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
           "toggle_pills", "toggle_aim_for", "toggle_state_at", "HOVER_MAX_PIXELS"]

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


#: The COSMIC accent colour, measured 2026-12-30 on 10.17.90.120 (24.04) from the Wi-Fi card's radio toggle: its
#: pixels read (98, 201, 215), (100, 213, 228), (95, 197, 213) across the same shape - green and blue high, red
#: clearly below them.  Thresholds rather than an equality because the pill's own pixels move by ~15 per channel.
ACCENT_MIN_GREEN = 150
ACCENT_MIN_BLUE = 150
ACCENT_MAX_RED = 150
ACCENT_MIN_SPREAD = 50
#: Toggle geometry, from that same control: the radio switch is `[3280, 315, 48, 24]`.  The bounds carry slack, and
#: they are not decorative - the window draws its own accent border a few pixels further right, and a rule that let a
#: 2 px-wide vertical line count as a toggle would aim at the window frame.
TOGGLE_MIN_WIDTH, TOGGLE_MAX_WIDTH = 28, 90
TOGGLE_MIN_HEIGHT, TOGGLE_MAX_HEIGHT = 14, 40


#: The same control with the radio **off**, measured in the same session from the frame archived after the press that
#: turned it off (bundle `20261230T201506Z-9db575`): the pill's bounding box is **the same** `[3280, 315, 48, 24]`, and
#: the 692 pixels that were accent are neutral grey - track outline and knob read (141, 141, 141) with the interior left
#: at the page's own (22, 22, 22).  Counts across that box, measured: on = 692 accent / 0 grey, off = 2 accent (the
#: knob's anti-aliased edge) / 692 grey.  One geometry therefore serves both states and the colour **is** the state.
TRACK_MIN_VALUE, TRACK_MAX_VALUE = 120, 170
TRACK_MAX_SPREAD = 8
#: A grey region has to be about as wide as the measured pill is tall-ratio-wise (48x24 ≈ 2:1), because neutral grey is
#: also how this theme draws text and icons: without the aspect rule a signal icon reads as a switch.
TRACK_MIN_RATIO, TRACK_MAX_RATIO = 1.5, 2.6


def _frame_size(image) -> tuple[int, int]:
    """A frame's width and height, for either kind this module is handed."""
    if hasattr(image, "shape"):
        return int(image.shape[1]), int(image.shape[0])
    return int(image.width), int(image.height)


def _mask_runs(image, x0: int, y0: int, x1: int, y1: int, *, kind: str):
    """Per-row runs of one kind of pixel - `accent` (a switch drawn on) or `track` (a switch drawn off) - as (y, start, end).

    Frames reach this module as **BGR numpy arrays** from `cv2.imread` (`workflows/cosmic_settings/settings.py:270`),
    and the pins pass PIL images because this workstation has no numpy.  Both are handled here rather than in the
    caller, so the caller cannot get the channel order wrong - which is the mistake that would make a cyan toggle look
    like a red one and the rule silently find nothing.
    """
    if hasattr(image, "shape"):
        try:
            import numpy
        except ImportError:
            return
        array = image
        if array.ndim != 3 or array.shape[2] < 3:
            return
        #: Cast before subtracting: these are uint8, and `high - low` on uint8 wraps, which would turn a dark pixel's
        #: spread into a huge one and make the grey rule match the page's background.
        blue, green, red = (array[..., index].astype(int) for index in (0, 1, 2))
        low = numpy.minimum(numpy.minimum(red, green), blue)
        high = numpy.maximum(numpy.maximum(red, green), blue)
        if kind == "accent":
            mask = ((green >= ACCENT_MIN_GREEN) & (blue >= ACCENT_MIN_BLUE) & (red <= ACCENT_MAX_RED)
                    & (high - low >= ACCENT_MIN_SPREAD))
        else:
            mask = ((low >= TRACK_MIN_VALUE) & (high <= TRACK_MAX_VALUE) & (high - low <= TRACK_MAX_SPREAD))
        for offset, row in enumerate(mask[y0:y1, x0:x1]):
            filled = numpy.flatnonzero(row)
            if not filled.size:
                continue
            breaks = numpy.flatnonzero(numpy.diff(filled) > 1)
            starts = numpy.concatenate((filled[:1], filled[breaks + 1]))
            ends = numpy.concatenate((filled[breaks], filled[-1:]))
            for start, end in zip(starts, ends):
                yield y0 + offset, x0 + int(start), x0 + int(end)
        return
    pixels = image.convert("RGB").load()
    for y in range(y0, y1):
        start = None
        for x in range(x0, x1):
            red, green, blue = pixels[x, y][0], pixels[x, y][1], pixels[x, y][2]
            low, high = min(red, green, blue), max(red, green, blue)
            if kind == "accent":
                hit = (green >= ACCENT_MIN_GREEN and blue >= ACCENT_MIN_BLUE and red <= ACCENT_MAX_RED
                       and high - low >= ACCENT_MIN_SPREAD)
            else:
                hit = TRACK_MIN_VALUE <= low and high <= TRACK_MAX_VALUE and high - low <= TRACK_MAX_SPREAD
            if hit:
                if start is None:
                    start = x
            elif start is not None:
                yield y, start, x - 1
                start = None
        if start is not None:
            yield y, start, x1 - 1


def _clusters(runs) -> list[dict[str, Any]]:
    """Runs of pixels into boxes, joining a run that touches the previous row's box."""
    clusters: list[dict[str, Any]] = []
    for y, start, end in runs:
        if end - start < 4:
            continue
        for cluster in clusters:
            if cluster["y1"] + 2 >= y and start <= cluster["x1"] and end >= cluster["x0"]:
                cluster["x0"] = min(cluster["x0"], start)
                cluster["x1"] = max(cluster["x1"], end)
                cluster["y1"] = y
                cluster["pixels"] += end - start + 1
                break
        else:
            clusters.append({"x0": start, "x1": end, "y0": y, "y1": y, "pixels": end - start + 1})
    return clusters


def toggle_pills(image, box: Sequence[int]) -> list[dict[str, Any]]:
    """Toggle switches in a region, found by their **pixels**, each labelled `on` or `off`.

    The reason this exists at all: the word-based rule above needs OCR to emit something for the control, and on the
    Wi-Fi card (measured 2026-12-30, 10.17.90.120) tesseract reads **no word at all** where the toggle is, while on the
    `Date & time applet` page the same kind of control reads as `Ol`.  A rule keyed to how OCR spells a picture breaks
    the day it spells it differently, and here it broke the day it said nothing.  The pill itself is unambiguous in the
    frame, so this looks at the frame.

    The state comes from colour, from the pair of frames measured before and after a real press: the same
    `[3280, 315, 48, 24]` box holds 692 accent pixels with the radio on and 692 grey pixels with it off.  A pill is
    called `on` when more of its pixels are accent than grey and `off` the other way round; a tie, or a region where
    neither kind was found, is reported as **no pill** rather than as an off switch, because an unread control and a
    switched-off control are different claims.

    Each candidate carries its box, its centre as an aim, the two pixel counts and how full its bounding box is, so a
    wrong guess is visible in the record rather than silently aimed at.
    """
    if image is None or not box:
        return []
    x0, y0, width, height = (int(value) for value in box)
    #: Clamped to the frame, because a maximised window's content box can extend past it and a page read must come back
    #: with "nothing found here" rather than an IndexError - a probe that crashes claims the desktop from the next run.
    limit_x, limit_y = _frame_size(image)
    x1, y1 = min(x0 + width, limit_x), min(y0 + height, limit_y)
    merged: list[dict[str, Any]] = []
    for kind, field in (("accent", "accent_px"), ("track", "track_px")):
        for cluster in _clusters(_mask_runs(image, x0, y0, x1, y1, kind=kind)):
            pill_width, pill_height = cluster["x1"] - cluster["x0"] + 1, cluster["y1"] - cluster["y0"] + 1
            if not (TOGGLE_MIN_WIDTH <= pill_width <= TOGGLE_MAX_WIDTH
                    and TOGGLE_MIN_HEIGHT <= pill_height <= TOGGLE_MAX_HEIGHT):
                continue
            if kind == "track" and not TRACK_MIN_RATIO <= pill_width / pill_height <= TRACK_MAX_RATIO:
                continue
            #: The on and off drawings of one control share its box, so they join here: the measured pair is centred
            #: 3 px apart in x, and a wider gap would mean two different controls.
            partner = next((entry for entry in merged
                            if abs((entry["x0"] + entry["x1"] - cluster["x0"] - cluster["x1"]) / 2) <= 6
                            and abs((entry["y0"] + entry["y1"] - cluster["y0"] - cluster["y1"]) / 2) <= 6), None)
            if partner is not None:
                partner[field] += cluster["pixels"]
                continue
            merged.append({"x0": cluster["x0"], "x1": cluster["x1"], "y0": cluster["y0"], "y1": cluster["y1"],
                           field: cluster["pixels"],
                           "accent_px": 0 if field == "track_px" else cluster["pixels"],
                           "track_px": cluster["pixels"] if field == "track_px" else 0})
    found = []
    for entry in merged:
        pill_width, pill_height = entry["x1"] - entry["x0"] + 1, entry["y1"] - entry["y0"] + 1
        accent_px, track_px = entry["accent_px"], entry["track_px"]
        state = "on" if accent_px > track_px else ("off" if track_px > accent_px else "unknown")
        found.append({"box": [entry["x0"], entry["y0"], pill_width, pill_height],
                      "aim": [entry["x0"] + pill_width // 2, entry["y0"] + pill_height // 2],
                      "state": state, "accent_px": accent_px, "track_px": track_px,
                      "pixels": accent_px + track_px,
                      "fill": round((accent_px + track_px) / float(pill_width * pill_height), 2)})
    return sorted(found, key=lambda pill: pill["aim"][1])


def toggle_state_at(image, box: Sequence[int]) -> tuple[str, str]:
    """The state of the toggle drawn inside `box`, and the counts that decided it.

    This is the witness for a press: the switch stays where it was, so the same box is read before and after, and the
    claim under test is that the **state** changed.  `unknown` is returned when the region holds no pill or more than
    one, either of which means the region is not describing one control - and it is deliberately not called `off`,
    because a page this rule could not read is not a page that showed a switch in the off position.
    """
    pills = [pill for pill in toggle_pills(image, box) if box and _drawn_inside(pill["box"], box)]
    if not pills:
        return "unknown", (f"no toggle drawn in {list(box)} - the control was not found there, which is not the same "
                           "claim as the switch being off")
    if len(pills) > 1:
        return "unknown", (f"{len(pills)} toggles drawn in {list(box)}: {[pill['box'] for pill in pills]}, and this "
                           "region does not describe one control")
    pill = pills[0]
    return pill["state"], (f"{pill['box']} reads {pill['accent_px']} accent px and {pill['track_px']} grey px "
                           f"(fill {pill['fill']}) -> {pill['state']}")


def _drawn_inside(pill_box: Sequence[int], region: Sequence[int]) -> bool:
    """Whether a pill's box lies inside a region - `region` being [x, y, w, h] like every other box here."""
    rx, ry, rw, rh = (int(value) for value in region)
    return rx <= pill_box[0] and pill_box[0] + pill_box[2] <= rx + rw and ry <= pill_box[1] \
        and pill_box[1] + pill_box[3] <= ry + rh


def toggle_aim_for(image, words: Sequence[Any], label: str, *, box: Sequence[int]) -> tuple[list[int] | None, str]:
    """The toggle on the row labelled `label`, or the reason there is no such aim.

    Pairing is by row, the same way `switch_aim_for` pairs: the pill nearest the label word's vertical centre, within
    one row pitch.  The cap matters on the measured card - the page has two `Wi-Fi` words, the card title at y 267 and
    the switch row's label at y 332, and the pill's centre (y 326) is 6 px from the row label and 59 px from the title.
    A pairing without a cap would aim at whichever word happened to sort first.
    """
    pills = toggle_pills(image, box)
    hits = []
    for word in words or []:
        text, word_box = _word_parts(word)
        if label.lower() in text.lower() and len(word_box) == 4:
            hits.append((word_box, text))
    if not hits:
        return None, f"no word matching {label!r} on this page, and no aim is taken at an unknown label"
    if not pills:
        return None, (f"{len(hits)} word(s) matching {label!r} with no toggle drawn anywhere in the content box - the "
                      "page did not show a switch, which is not the same claim as the switch being off")
    for word_box, text in sorted(hits, key=lambda entry: entry[0][1]):
        centre_y = word_box[1] + word_box[3] // 2
        ranked = sorted(((abs(pill["aim"][1] - centre_y), pill) for pill in pills), key=lambda pair: pair[0])
        distance, pill = ranked[0]
        if distance <= 50:
            return pill["aim"], (f"{text!r} read at {word_box}, toggle pill {pill['box']} {distance} px away, reads "
                                 f"{pill['state']} ({pill['accent_px']} accent px, {pill['track_px']} grey px, "
                                 f"fill {pill['fill']}) - aim {pill['aim']}")
    nearest = min(abs(pill["aim"][1] - (hits[0][0][1] + hits[0][0][3] // 2)) for pill in pills)
    return None, (f"{label!r} read at {hits[0][0]} with the nearest toggle pill {nearest} px away, beyond one row "
                  "pitch - that pill belongs to another row, and aiming at it would press the wrong control")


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
