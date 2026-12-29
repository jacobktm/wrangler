"""The Network & wireless page's own verbs, written refusal-first.

Separated from the 3,000-line settings workflow for one reason: this is the only code in the harness that clicks
something which can take the box off the network it is being driven over, and the rules that make that survivable
are easier to read in one file than scattered through a class.  Everything here returns a report; nothing raises
into a verdict.

The rules, and the measurement behind each:

* **OCR, never the vision model, in this path.**  The instruction is a click within about two seconds of finding
  the network in the list, and that is roughly the right budget - one colour-mark sheet pick measured **47-274 s**
  (`harness/gui/locate.py`, run records of 2026-12-23), which is fifty to a hundred times the budget.  Network names
  are words, and words are what tesseract is good at.
* **A fresh frame for every aim.**  The lab's own scan returned 11 BSSIDs on one call and 8 on the next, sorted by
  signal, with the lab's SSID appearing twice at different signal levels.  NetworkManager sorts by signal and the
  signal moves, so a position remembered from an earlier frame is a position that may now hold a different network.
* **Age is reported, not hidden.**  The click itself costs about 0.1 s (`mouseto` + `click`); the risk is that the
  frame is seconds old once OCR has finished.  Every report carries `frame_age_ms` (capture + OCR) and `aim_ms`
  (located -> click sent), so a reader can see whether an aim was fast or merely early.
* **Ambiguity is a refusal.**  If more than one row reads as the network name, nothing is clicked.  `System76` is a
  substring of `TestNetFront` flattened, and the lab's scan contains both: picking one would be a guess about
  which network the verdict is about.
* **The password dialog names nothing.**  The person driving the box reported that the dialog gives no indication of
  which network it belongs to, so both frames - the row that was clicked, and the dialog that followed - are archived
  as evidence, with the aim and the row's words in a detection record beside them.  That pair is the only record of
  what was clicked.
* **A secret is never in a report.**  `type_into` records the first word of what it typed as a witness, which is
  right for a hostname and wrong for a WPA key: a bundle is rsynced to the hub and browsed by people.  So
  :func:`type_secret` witnesses the keystrokes by the pixels they changed and nothing else.
* **Nothing is pressed blind.**  The Forget and Connect controls have never been measured on a lab screen, so those
  verbs look for a word that reads as them, and refuse with the dialog's words printed when they cannot find one.
"""
from __future__ import annotations

import time
from typing import Any

from harness.cosmic.network import row_reads_as, same_name
from harness.cosmic.rows import content_box, control_aim, effect_summary, looks_like_hover
from harness.dotool import key, type_text
from harness.gui.ocr import OcrUnavailable, words_in_region
from harness.workflows.base import WorkflowResult

#: From "the row was found" to "the click was sent".  Longer than a mouseto+click (about 0.15 s) and shorter than
#: the interval over which the list is measured to move.
AIM_BUDGET_S = 2.0
#: Each attempt re-reads the screen.  Three is enough to cover a list that reordered twice, and few enough that a
#: failing aim costs tens of seconds rather than minutes.
LOCATE_ATTEMPTS = 3
#: Words a dialog or a row shows as a control rather than as a name.  They matter because the aim here is the
#: **leftmost word of the row** - the network's own name - so a Forget or Connect button sitting at the row's right
#: edge is never what gets clicked.  `press_word` is the verb for the cases where the button is the target.
ACTION_WORDS = ("forget", "connect", "disconnect", "cancel", "hidden", "hotspot", "vpn")
#: How long the list is scrolled for when the network is not readable on the first read.  Eleven BSS on the lab's
#: scan, one screenful of rows, so a handful of notches is the measured shape of "below the fold" here.
MAX_SCROLLS = 6
SCROLL_NOTCHES = -3


def read_rows(workflow, *, item_id: str, ssid: str = "", region: list[int] | None = None,
              scroll: bool = True) -> dict[str, Any]:
    """Read the page as rows of words with their boxes, scrolling once if the name is below the fold.

    `content_words` throws coordinates away, which is the trap this page would fall into hardest: several rows carry
    the same word, and a name without a box is a name with no address.  So this reads with `words_in_region` and
    groups by y-centre - the same tolerance `find_phrase` uses.
    """
    frame, _ = workflow._shoot(item_id, "detect", "network-page")
    if frame is None or not workflow.window:
        return {"rows": [], "note": "no frame or no window: the page was not read, which is not the same as empty"}
    box = region or content_box(workflow.window)
    started = time.monotonic()
    try:
        words = words_in_region(frame, box)
    except OcrUnavailable as error:
        return {"rows": [], "note": f"cannot read the page: {error}", "box": box}
    ocr_ms = int((time.monotonic() - started) * 1000)
    rows = _group(words)
    scrolls = 0
    if scroll and ssid and not _matching(rows, ssid):
        hunt = workflow.reveal_word(ssid.split()[0], item_id=f"{item_id}.hunt", max_scrolls=MAX_SCROLLS,
                                   notches=SCROLL_NOTCHES) if hasattr(workflow, "reveal_word") else {}
        scrolls = int(hunt.get("scrolls") or hunt.get("max_scrolls") or 0)
        if hunt.get("found"):
            frame, _ = workflow._shoot(item_id, "detect", "network-page-scrolled")
            if frame is not None:
                try:
                    words = words_in_region(frame, box)
                except OcrUnavailable as error:
                    return {"rows": rows, "note": f"scrolled, then could not read: {error}", "box": box,
                            "scrolls": scrolls}
                rows = _group(words)
    return {"rows": rows, "box": box, "words": len(words), "ocr_ms": ocr_ms, "scrolls": scrolls,
            "text": " ".join(word.word for word in words)[:800]}


def find_rows(rows: list[dict], ssid: str) -> list[dict]:
    """The rows that read as this network name.  More than one is a refusal the caller has to handle."""
    return _matching(rows, ssid)


def aim_row(workflow, ssid: str, *, item_id: str, attempts: int = LOCATE_ATTEMPTS,
            budget_s: float = AIM_BUDGET_S, note: str = "network row") -> WorkflowResult:
    """Find the row for a network and click it within the budget of having found it, or refuse.

    Each attempt re-reads the page rather than reusing an aim, because the list reorders between reads.  The result's
    data always carries `rows_seen` and `attempts`, so a refusal says what the page actually showed - which is how a
    "the name was not there" answer can be told apart from "the name was there and the aim missed".
    """
    history: list[dict[str, Any]] = []
    for attempt in range(max(1, attempts)):
        read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=(attempt == 0))
        hits = find_rows(read["rows"], ssid)
        if not hits:
            history.append({"attempt": attempt, "located": False, "scrolls": read.get("scrolls", 0),
                            "rows_seen": [row["text"] for row in read["rows"]][:30], "note": read.get("note", "")})
            continue
        if len(hits) > 1:
            history.append({"attempt": attempt, "ambiguous": True,
                            "rows": [{"text": row["text"], "y": row["y"]} for row in hits]})
            continue
        row = hits[0]
        aim = control_aim(row["first"].box)
        located = time.monotonic()
        frame_age_ms = read.get("ocr_ms", 0)
        archived = workflow._shoot(item_id, "action", f"row-{attempt}", evidence=True)
        clicked = workflow._click_frame(aim[0], aim[1], note=f"{note} {ssid!r}", item_id=item_id)
        aim_ms = int((time.monotonic() - located) * 1000)
        after, _ = workflow._shoot(item_id, "verify", f"after-row-{attempt}", evidence=True)
        effect = effect_summary(archived[0], after, aim) if archived[0] is not None and after is not None else {}
        record = {"attempt": attempt, "located": True, "ambiguous": False, "aim": list(aim),
                  "row_words": row["text"], "row_y": row["y"], "aim_ms": aim_ms,
                  "row_carries_action": _carries_action(row),
                  "budget_s": budget_s, "within_budget": aim_ms <= budget_s * 1000,
                  "frame_age_ms": frame_age_ms, "scrolls": read.get("scrolls", 0),
                  "click": bool(clicked.get("commands")), "effect": effect,
                  "hover_only": looks_like_hover(effect)}
        if workflow.artifacts is not None:
            workflow.artifacts.save_detection(item_id, "action", record, step="aim-row")
        if not record["click"]:
            history.append(record)
            continue
        summary = (f"{ssid!r}: clicked row at {list(aim)} in {aim_ms}ms "
                   f"(frame was {frame_age_ms}ms old), {effect.get('changed_pixels', '?')} px changed")
        return WorkflowResult(True, item_id, summary, record)
    report = {"ssid": ssid, "attempts": history,
              "note": "no single row read as that network: nothing was clicked"}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "detect", report, step="aim-row-refused")
    return WorkflowResult(False, item_id, f"{ssid!r}: no unambiguous row on this page", report)


def type_secret(workflow, text: str, *, item_id: str, submit: str = "enter") -> WorkflowResult:
    """Type whatever has focus, and witness it with pixels only.

    Deliberately not `type_into`: that verb anchors on the text it typed and records its first word, which for a WPA
    key would copy half the secret into a bundle that the hub pulls and people browse.  The witness here is that the
    field's band changed - enough to say "the keystrokes reached something", not enough to say what was typed.
    """
    if not text:
        return WorkflowResult(False, item_id, "nothing to type")
    before, _ = workflow._shoot(item_id, "action", "secret-before", evidence=True)
    type_text(text, delay=0.05)
    time.sleep(0.6)
    after, _ = workflow._shoot(item_id, "verify", "secret-after", evidence=True)
    if submit == "enter":
        key("enter")
        time.sleep(0.8)
    changed_pixels = 0
    if before is not None and after is not None and workflow.window:
        effect = effect_summary(before, after, (0, 0))
        changed_pixels = int(effect.get("changed_pixels") or 0)
    record = {"typed_characters": len(text), "changed_pixels": changed_pixels,
              "submit": submit,
              "note": "the text itself is deliberately not recorded: this is a network key"}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "action", record, step="type-secret")
    return WorkflowResult(changed_pixels > 0, item_id,
                          f"typed {len(text)} characters, {changed_pixels} px changed", record)


def press_word(workflow, word: str, *, item_id: str) -> WorkflowResult:
    """Click a single readable word on the current page - a dialog's Connect, a row's Forget.

    Refuses when the word is not readable, and when it appears more than once.  The Forget and Connect controls have
    never been measured on a lab screen, so this is how those steps are reached: look for the word, and if the page
    does not show it, print what it does show instead of pressing a remembered coordinate.
    """
    read = read_rows(workflow, item_id=item_id, scroll=False)
    matches = [row for row in read["rows"] if word.lower() in row["text"].lower()]
    if not matches:
        return WorkflowResult(False, item_id, f"{word!r} is not readable on this page",
                              {"words": read.get("text", ""), "note": "nothing was clicked"})
    if len(matches) > 1:
        return WorkflowResult(False, item_id, f"{word!r} appears on {len(matches)} rows: which one is a guess",
                              {"rows": [row["text"] for row in matches], "note": "nothing was clicked"})
    row = matches[0]
    aim = control_aim(row["first"].box)
    clicked = workflow._click_frame(aim[0], aim[1], note=f"word {word!r}", item_id=item_id)
    return WorkflowResult(bool(clicked.get("commands")), item_id, f"clicked {word!r} at {list(aim)}",
                          {"aim": list(aim), "row": row["text"]})


def dialog_names(read: dict[str, Any], ssid: str) -> tuple[bool, str]:
    """Whether a dialog's words name the network.  Measured answer to the reason the frames are archived.

    Expected to be False - the dialog gives no indication of which network it belongs to, which is why the row frame
    and the dialog frame are both saved.  If it ever becomes True, that is worth knowing too, and this is where the
    harness would notice.
    """
    text = str(read.get("text") or "")
    for candidate in text.split():
        if same_name(candidate, ssid):
            return True, candidate
    return False, ""


def _group(words) -> list[dict[str, Any]]:
    """Words into rows by vertical centre, each row carrying its leftmost word as the aim anchor."""
    rows: list[dict[str, Any]] = []
    for entry in words:
        centre = entry.box[1] + entry.box[3] // 2
        placed = False
        for row in rows:
            if abs(row["y"] - centre) <= 12:
                row["words"].append(entry)
                row["y"] = sum(item.box[1] + item.box[3] // 2 for item in row["words"]) // len(row["words"])
                placed = True
                break
        if not placed:
            rows.append({"y": centre, "words": [entry]})
    for row in rows:
        row["words"].sort(key=lambda item: item.box[0])
        row["first"] = row["words"][0]
        row["text"] = " ".join(item.word for item in row["words"])
    return sorted(rows, key=lambda row: row["y"])


def _matching(rows: list[dict[str, Any]], ssid: str) -> list[dict[str, Any]]:
    """Rows whose text reads as this network name.

    No filter for rows that also carry a button: the aim is the row's leftmost word, the name, so a `Forget` at the
    row's right edge is not what is clicked.  What *is* recorded is that the row carries one, because on this page a
    row with a button on it is the network that is currently connected - a fact the caller should see.
    """
    return [row for row in rows if row_reads_as(row["text"], ssid)]


def _carries_action(row: dict[str, Any]) -> str:
    """Which control word this row shows, if any: usually the mark of the connected network's row."""
    tokens = [token.lower() for token in row["text"].lower().split()]
    return next((word for word in ACTION_WORDS if word in tokens), "")
