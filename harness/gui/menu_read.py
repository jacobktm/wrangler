"""Which row of an open menu carries the mark - measured from ink, not read by a model.

Why this exists is a false failure.  Bundle `20261227T103944Z-b44cf9` on 26.04:
`test_cli_profile_reflected[battery_to_performance]` failed because the vision model answered `battery` for a battery
applet menu whose check mark sits on **High Performance**.  `battery` is in that flavor's expected set, so attempt 0
was accepted as the read, and a correct product state was reported as a product failure.  The frame the model was
asked about is the whole 2560x1440 desktop, in which the applet's own header reads "Battery 100%" - precisely the
lure that makes one free-text answer a weak witness for "the applet reflects this change".

What is strong is the mark itself.  Measured in that bundle's archived frame, the menu's row labels ink at these
y ranges: Battery `141-171`, Balanced `194-225`, High Performance `248-279`; the mark column holds ink at `258-265`,
inside the third row, and nowhere else in the three rows.  That measurement does not depend on what the menu says or
on which word a model picks, and it is reproducible from the same pixels.

Two claims stay separate here, as everywhere in this harness: a row can be **unreadable** (`note` says so, and the
caller must not call that "not marked"), and no row can be marked if the menu was never open (the caller's menu box
came from a frame diff, so a box that is not menu-shaped is refused upstream).
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

#: Ink brighter than this is text or a glyph on the dark COSMIC panel.  Measured on the 26.04 applet menu: labels and
#: the check mark are near-white (~230) on a ~28 background, so 170 sits far from both.
INK_THRESHOLD = 170

#: Two ink bands closer than this belong to one menu entry (a label and its description are 7 px apart on 26.04);
#: further apart means a new entry (the entries are 23 px apart).
ENTRY_GAP_PX = 12

#: How much of a menu box's right edge is searched for a check mark.  Measured: on a 400 px wide menu the mark sits
#: at x 2505-2545, i.e. the last ~10%; the slider value text shares that column but sits below the profile rows, and
#: row bands exclude it.
MARK_RIGHT_FRACTION = 0.16

#: A menu entry has to be tall enough to be one.  Measured on the 26.04 applet: the three profile entries ink at 31,
#: 32 and 32 px (a label plus its description), while the slider row below them - icon, track and the value text,
#: whose "10%" reaches into the mark column - is 12 px.  Without this floor that value row is read as a fourth entry,
#: its digits as mark ink inside it, and `10%` becomes the selected profile.  A pin caught exactly that.
MIN_ENTRY_HEIGHT_PX = 20


def _gray(frame: Any) -> np.ndarray:
    """Single-channel view of a frame, which may be HxW or HxWx3."""
    array = np.asarray(frame)
    if array.ndim == 3:
        array = array[..., :3].astype(np.float32).mean(axis=2)
    return array


def _band_run(mask: np.ndarray, offset: int, min_pixels: int) -> list[tuple[int, int]]:
    """Contiguous runs of a boolean column mask, as `(start, end)` inclusive frame coordinates."""
    out: list[tuple[int, int]] = []
    start: int | None = None
    for index, value in enumerate(mask):
        if value and start is None:
            start = index
        elif not value and start is not None:
            if index - start >= min_pixels:
                out.append((offset + start, offset + index - 1))
            start = None
    if start is not None and len(mask) - start >= min_pixels:
        out.append((offset + start, offset + len(mask) - 1))
    return out


def ink_bands(frame: Any, x0: int, x1: int, y0: int, y1: int, *,
              threshold: int = INK_THRESHOLD, min_pixels: int = 1) -> list[tuple[int, int]]:
    """Row bands containing ink in the column strip `[x0, x1)`, as frame `(y_start, y_end)` inclusive.

    Measured form of "there is text here", with no assumption about what it spells.
    """
    gray = _gray(frame)
    height, width = gray.shape[:2]
    x0, x1 = max(0, int(x0)), min(width, int(x1))
    y0, y1 = max(0, int(y0)), min(height, int(y1))
    if x1 <= x0 or y1 <= y0:
        return []
    strip = gray[y0:y1, x0:x1] > threshold
    return _band_run(strip.any(axis=1), y0, min_pixels)


def group_rows(bands: Sequence[tuple[int, int]], *, gap: int = ENTRY_GAP_PX,
               min_height: int = MIN_ENTRY_HEIGHT_PX) -> list[list[int]]:
    """Merge ink bands into menu entries: a label and its description are one entry.

    Measured on 26.04: bands `141-153, 160-171, 194-204, 214-225, 248-261, 268-279` are three entries, because the
    within-entry gap is 7-9 px and the between-entry gap is 23 px.

    Bands shorter than `min_height` after merging are not entries.  That floor is what keeps the slider row's `10%`
    (12 px) from becoming a fourth entry, which is how a first version of this read reported the *value text* as the
    selected profile.
    """
    rows: list[list[int]] = []
    for start, end in bands:
        if rows and start - rows[-1][1] <= gap:
            rows[-1][1] = max(rows[-1][1], end)
        else:
            rows.append([start, end])
    return [row for row in rows if row[1] - row[0] + 1 >= min_height]


def read_marked_row(frame: Any, menu_box: Sequence[int], *,
                    threshold: int = INK_THRESHOLD,
                    mark_right_fraction: float = MARK_RIGHT_FRACTION,
                    min_entry_height: int = MIN_ENTRY_HEIGHT_PX,
                    label_reader: Any = None,
                    known_labels: Sequence[str] | None = None) -> dict[str, Any]:
    """Find which menu entry carries the mark, from a frame and the menu's box.

    `menu_box` is `[x, y, w, h]` in frame pixels.  With `label_reader` and `known_labels` given, an entry is a
    *selection row* when its label reads as one of `known_labels`, and only those rows may own a mark.  Without them,
    every tall region is treated as a candidate - which is measurably wrong on a real applet: the 26.04 menu's tall
    regions are the header, the three profile rows, two slider rows, a GPU notice and a settings row, and the mark
    column holds ink for the check mark, `10%`, `0%`, the notice's expander and a settings affordance too.  Position
    cannot tell those apart; what they say can.

    `label_reader(frame, row_box)` returns the entry's label, already normalized, or "" when it does not read.
    """
    x, y, w, h = (int(value) for value in menu_box)
    if w <= 0 or h <= 0:
        return {"rows": [], "mark_bands": [], "marked": None, "row_crop": None,
                "note": f"menu box is not a region: {menu_box}"}

    gray = _gray(frame)
    label_x0, label_x1 = x, x + max(1, int(w * (1.0 - mark_right_fraction)))
    mark_x0, mark_x1 = label_x1, x + w
    bands = ink_bands(gray, label_x0, label_x1, y, y + h, threshold=threshold)
    rows = group_rows(bands, min_height=min_entry_height)
    marks = ink_bands(gray, mark_x0, mark_x1, y, y + h, threshold=threshold)

    def owns_mark(row_start: int, row_end: int) -> bool:
        return any(row_start - 4 <= band_start and band_end <= row_end + 4
                   for band_start, band_end in marks)

    entries: list[dict[str, Any]] = []
    for row_start, row_end in rows:
        crop = [label_x0, max(0, row_start - 6), label_x1 - label_x0, (row_end - row_start) + 12]
        label, read_note = "", None
        if label_reader is not None:
            try:
                label = (label_reader(frame, crop) or "").strip()
            except Exception as error:  # a failed read is a read that returned nothing, not an absence
                label, read_note = "", f"label read failed: {type(error).__name__}: {error}"
        entries.append({"band": [row_start, row_end], "crop": crop, "label": label,
                        "has_mark": owns_mark(row_start, row_end), "note": read_note})

    known = {str(item).lower() for item in (known_labels or [])}
    candidates = [entry for entry in entries
                  if not known or (entry["label"] and entry["label"] in known)]
    marked_entries = [entry for entry in candidates if entry["has_mark"]]

    marked: int | None = None
    row_crop = None
    note = None
    if len(marked_entries) == 1:
        marked = entries.index(marked_entries[0])
        row_crop = marked_entries[0]["crop"]
    elif len(marked_entries) > 1:
        note = (f"{len(marked_entries)} selection rows carry mark ink "
                f"{[entry['label'] for entry in marked_entries]}: a menu with two marks is not a selection")
    elif candidates:
        note = (f"none of the {len(candidates)} selection rows "
                f"{[entry['label'] for entry in candidates]} carries mark ink")
    else:
        note = ("no entry read as one of the expected labels" if known
                else "no mark ink in the mark column")

    return {"rows": [entry["band"] for entry in entries], "entries": entries,
            "mark_bands": [list(band) for band in marks],
            "marked": marked, "mark_x": [mark_x0, mark_x1], "row_crop": row_crop,
            "label_column": [label_x0, label_x1], "note": note}
