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
* **Ambiguity is a refusal.**  If more than one row reads as the network name, nothing is clicked.  `TestNet` is a
  substring of `TestNetFront` flattened, and the lab's scan contains both: picking one would be a guess about
  which network the verdict is about.
* **A row's leftovers are checked against the box's own scan.**  Token-boundary matching cannot see that
  `TestNetFront Connect` - a scanned neighbour's name with a space OCR put inside it - is a different network:
  the wanted name is one whole token there, so the row matches perfectly.  Only the box knows what else is on its air,
  so `find_rows(..., neighbours=)` drops a row whose leftovers begin another listed name.  Measured reason,
  2026-12-30: a `Connect` aimed at the lab's `TestNet` joined `TestNetFront`, which is in that same scan at the
  same signal and takes the same passphrase, so the join *succeeded*.
* **The password dialog names nothing.**  The person driving the box reported that the dialog gives no indication of
  which network it belongs to, so both frames - the row that was clicked, and the dialog that followed - are archived
  as evidence, with the aim and the row's words in a detection record beside them.  That pair is the only record of
  what was clicked.
* **A secret is never in a report.**  `type_into` records the first word of what it typed as a witness, which is
  right for a hostname and wrong for a WPA key: a bundle is rsynced to the hub and browsed by people.  So
  :func:`type_secret` witnesses the keystrokes by the pixels they changed and nothing else.
* **Nothing is pressed blind.**  Those verbs look for a word that reads as them, and refuse with the words on screen
  printed when they cannot find one.
* **A destructive row-menu verb has a confirmation, and it is a second control.**  Measured on 10.17.91.235 on
  2026-12-29: `Forget this network` deletes nothing by itself.  It raises `Forget this Wi-Fi network?` with the body
  `You'll need to enter a password again to use this Wi-Fi network in the future.` and two buttons, `Cancel`
  [3536,570,42,11] and `Forget` [3620,569,40,14].  Pressing the menu item and then checking that the profile is gone -
  what the first attempt at checklist item 1 did - leaves the profile, the link and NetworkManager's journal exactly
  as they were, and that reads as a broken control when the tool stopped halfway.  `confirm_dialog` presses the
  second button, or presses nothing and says why.
"""
from __future__ import annotations

import time
from typing import Any

from harness.cosmic.network import name_spill, row_match_kind, row_reads_as, same_name, visible

#: How long a neighbour-name scan stays usable.  Names are not signal readings: what the box can hear changes on
#: the scale of minutes, while a page action needs it two or three times inside a second.
SCAN_CACHE_S = 5.0
_SCAN_CACHE: dict[str, tuple[float, list[str]]] = {}
from harness.cosmic.rows import content_box, control_aim, effect_summary, looks_like_hover
from harness.cosmic.state import active_page
from harness.dotool import key, type_text
from harness.gui.ocr import OcrUnavailable, read_words, words_in_region
from harness.workflows.base import WorkflowResult

#: How the access-point list is reached, measured on 10.17.91.235 (26.04) on 2026-12-30: the sidebar row
#: `Wi-Fi` inside the `Network & wireless` page, and the id `active_page` stores once it is clicked.  The id is
#: not added to `harness.cosmic.state.PAGE_IDS`, because that table is sidebar labels and this is a content row -
#: `go_to_page("wifi")` would look for a sidebar word that does not exist.
WIFI_CARD_LABEL = "Wi-Fi"
WIFI_PAGE_ID = "wifi"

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
#: How many times the card is re-read, and how long between reads, when the network this item names is **not on it**.
#: The rule is the lab's: wait 5 seconds and retry at least 12 times before concluding the network is absent.  That is
#: not caution for its own sake - the two measurements that make it necessary are that `Visible networks` is sometimes
#: empty for minutes while the radio stays connected and refills by itself, and that the join half of checklist item 1
#: asks for a network that was **just forgotten**, so its row is legitimately missing for a while after the forget.
#: A single read that misses it is the harness being impatient, and reporting that as the product not showing a
#: network is the mistake this budget exists to prevent.
NOT_FOUND_READS = 12
NOT_FOUND_WAIT_S = 5.0
#: The ceiling on the same wait: 12 reads at 5 s is the **floor**, and the caller's decision is that up to five
#: minutes may be spent detecting the network at all.  Both numbers matter and neither is the other: 12 reads is what
#: a fast answer must not shortcut, and 300 s is what a hopeless one must not exceed, so the hunt runs until it has
#: read at least `NOT_FOUND_READS` times **and** the budget has run out.  A 60-second hunt that reported "the network
#: is not there" on a card that was still scanning would be the harness being impatient; a hunt with no ceiling would
#: turn a missing network into a hung run, and a hung run reports nothing at all.
DETECT_BUDGET_S = 300.0
#: How long to wait for the card to **stop reordering** before a click is aimed at it, and how much a row may move
#: between two reads for the pair to count as agreement.  The numbers come from the join that went wrong on
#: 10.17.90.120 on 2026-12-30 (bundle `20261230T205852Z-39b4e8`): consecutive reads a second apart put different
#: networks in the same slot, and the aimed-at row had moved 147 px, so a re-read taken seconds before the click was
#: already stale.  `SETTLE_TOLERANCE_PX` sits above the 1-2 px OCR box jitter of an unchanged card and far below the
#: ~24 px row pitch that means a row changed place.
SETTLE_WAIT_S = 3.0
SETTLE_BUDGET_S = 18.0
SETTLE_TOLERANCE_PX = 4
#: The blank-card wait is the same rule, because an empty list is the extreme case of the network not being there.
#: (These two pairs are separate names on purpose: the numbers agree today, and "the whole card is empty" and "the
#: card has rows but not this one" are still different findings in a report.)
#: How long the list is scrolled for when the network is not readable on the first read.  Eleven BSS on the lab's
#: scan, one screenful of rows, so a handful of notches is the measured shape of "below the fold" here.
MAX_SCROLLS = 6
SCROLL_NOTCHES = -3

# --------------------------------------------------------------------------------------------- the row menu

#: **Only the controls on this card answer a click.**  Measured on 10.17.91.235 (26.04) on 2026-12-29 with the same
#: click verb: a click on a network's *name* changed 124 px (nothing happened); a click on the connected row's kebab
#: changed 23,971 px (the row's menu opened); a click on that menu's `Settings` item changed 379,179 px (the
#: connection's edit page opened).  So a name identifies a row and is never the thing clicked, and `aim_row` above is
#: a locate probe, not the way an action is taken.
ROW_MENU_ITEMS = ("Disconnect", "Settings", "Share network", "Forget this network")
#: Those four, read off the connected row's menu on the same box and date, left-aligned in the card's right column and
#: below the row: `Disconnect` [3736,438,71,11], `Settings` [3735,468,51,14], `Share network` [3735,496],
#: `Forget this network` [3736,526,40,14].  They do not exist on screen until the kebab is open, which is why
#: `open_row_menu` is a separate step from `press_row_item`.
#: The kebab sits 26 px right of the row's own `Connected` word, at that word's height (measured: `Connected`
#: [3757,400,69,11], the kebab click that opened the menu was at [3852,405]).
#: Which row-menu verbs are answered by a confirmation dialog, and the word their positive button is labelled with.
#: Measured on 10.17.91.235 on 2026-12-29: `Forget this network` raises `Forget this Wi-Fi network?` - `You'll need to
#: enter a password again to use this Wi-Fi network in the future.` - with `Cancel` [3536,570,42,11] and `Forget`
#: [3620,569,40,14].  A frame of that dialog is archived as `items/<id>/action/NNN-dialog.png` by
#: :func:`read_dialog_buttons`, because the dialog names no network: the row record beside it is what says which one.
ROW_MENU_CONFIRMS = {"Forget this network": "forget"}

#: The negative button's spellings, because tesseract loses its last letter at low scale: the same button read as
#: `cance` at scale 3 and `Cancel` at scale 4 on the same frame.
DIALOG_NEGATIVES = ("cancel", "cance", "cancelled", "no")

#: The button row, measured around the negative button's own box: the two buttons are 84 px apart at the same height,
#: and the crop that makes the positive legible stops well short of the page content behind the dialog.
DIALOG_BAND_LEFT_PX, DIALOG_BAND_UP_PX = 260, 12
DIALOG_BAND_RIGHT_PX, DIALOG_BAND_HEIGHT_PX = 320, 38

#: `(scale, psm)` pairs for reading that crop.  A page-sized read at scale 3 loses the positive button completely;
#: every one of these settings returns it.
DIALOG_READS = ((4, 7), (4, 11), (6, 7), (6, 11))

#: Two readings of one button agree to within this many pixels (`Cancel` came back at y 567-574 across readings).
DIALOG_SAME_BUTTON_PX = 8

#: A button is on the same row as the negative if their centres are this close (measured: 1 px apart).
DIALOG_BUTTON_ROW_PX = 16

#: ... and this far from it horizontally.  Measured: the dialog's two buttons are 84 px apart at their left edges,
#: while the control belonging to the page *behind* the dialog (`Connect` [3796,568]) is 260 px away.  Same row,
#: different animal, and only one of them belongs to the dialog being answered.
DIALOG_BUTTON_APART_MAX_PX = 200

KEBAB_RIGHT_OF_STATUS_PX = 26
#: Fallback for a known row that is **not** connected, where no `Connected` word exists to measure from: the control
#: column sits 130 px in from the content box's right edge (content box [3151,200,831,722], kebab column measured at
#: x=3852).  Used only when no single status word is readable, and stated in the record either way.
KEBAB_FROM_CONTENT_RIGHT_PX = 130
#: A menu that will not be read is re-read before it is re-opened: one measured run of 2026-12-29 read zero words as
#: `Disconnect` from a card whose menu had in fact opened, and clicking the kebab again on that assumption would have
#: toggled an open menu shut.  So reads outnumber clicks.
MENU_READS = 4
MENU_CLICKS = 2
#: The words only a row menu shows.  `Settings` is excluded: it appears in window titles and elsewhere, so counting it
#: as a menu marker would report a menu that is not there.
MENU_MARKER_WORDS = frozenset({"disconnect", "forget", "share"})
#: How clear of every readable word a spot must be before it counts as empty enough to dismiss a menu with.  Half a
#: row pitch (rows are measured 49 px apart) and less than a word's own width, so a spot this clear cannot be on a row.
EMPTY_RADIUS_PX = 60

# --------------------------------------------------------------------------------------------- the blank list

#: The words COSMIC's Wi-Fi card uses for its network list: `Visible networks`, `Hidden`, `Add network`.  A read that
#: finds these and **no network rows** is a card that has not finished scanning, not a card with no networks.
NETWORK_SCAN_WORDS = ("networks", "hidden", "add network")

#: How many times a blank list is re-read, and how long between reads.  Reported by the people driving the boxes and
#: seen in the bundles: `Visible networks` is sometimes empty for minutes while the radio stays connected, and the
#: list comes back by itself.  This is why a refusal on a blank card must never be reported as the product failing to
#: show a network - and why waiting is the fix, with no rescanning trigger invented (none is measured).
BLANK_REREADS = NOT_FOUND_READS
BLANK_WAIT_S = NOT_FOUND_WAIT_S


def list_is_blank(rows: list[dict[str, Any]], *, networks: tuple[str, ...] = NETWORK_SCAN_WORDS) -> tuple[bool, str]:
    """Whether a read of the card is the blank-list state, plus what it saw.

    Blank means the card's own scan headings are on screen and **no row reads as a network** - a row carrying a control
    word, since every scanned network gets one (measured: every scan row ends in `Connect`/`Connected`, including the
    active one).  A read with neither heading nor network rows is not blank: it is a page this harness is not looking
    at, and saying so keeps `cannot read it` distinct from `not there`.
    """
    headings = [row["text"] for row in rows if any(word in row["text"].lower() for word in networks)]
    scanned = [row for row in rows if _carries_action(row)]
    if not headings:
        return False, f"no {list(networks)} heading on screen at all ({len(rows)} rows read)"
    if scanned:
        return False, f"{len(scanned)} network rows under {headings[0]!r}"
    return True, f"{headings[0]!r} is on screen with no network rows under it"


# --------------------------------------------------------------------------------------------- the card's two lists

#: The card's lists, named, with the measurement that says why the naming has to be read rather than assumed.  Measured
#: on 10.17.90.120 (24.04) on 2026-12-30, bundle `20261230T201421Z-2cc0cf`: the card draws the switch row at y 332, the
#: heading `Known networks` at y 398 and one network row at y 441 - and **no `Visible networks` heading**, with the
#: box's own witness explaining it: every name in this box's scan already has a profile here.  So the visible list is
#: not "empty" on that page; its heading is not drawn.  A test that conflates those two states either invents a product
#: fault or hides one, which is why this distinguishes them.
KNOWN_HEADING_WORDS = ("known networks",)
VISIBLE_HEADING_WORDS = ("visible networks", "available networks")
SECTION_HEADING_WORDS = KNOWN_HEADING_WORDS + VISIBLE_HEADING_WORDS


def heading_kind(row: dict[str, Any]) -> str:
    """`known` or `visible` when this row **is** one of the card's list headings, else `""`.

    Phrase-matched, not word-matched.  The card's title row is read by tesseract as `Wi-Fi Add network A`, which
    contains `network`; matching on that word calls the title a heading and then every row above the real heading -
    including the switch row - is filed under it.  The measured page has both, 131 px apart.
    """
    text = " ".join(row["text"].lower().split())
    for words, kind in ((KNOWN_HEADING_WORDS, "known"), (VISIBLE_HEADING_WORDS, "visible")):
        if any(phrase in text for phrase in words):
            return kind
    return ""


def sections(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The card's rows filed under the heading **above** them, so each list can be read on its own.

    The rule is geometric, from the same measurement: a row belongs to the nearest heading with a smaller y, and a row
    above every heading is unsectioned.  That last bucket is where the switch row lives (y 332, above `Known networks`
    at 398), and it is why a network count taken over all rows is wrong: the switch row's `Wi-Fi` is not a network, and
    a row under `Known networks` is a saved profile, not something to connect to.

    Returns `lists` with a bucket per heading kind that is present - **absent means absent**, recorded in `missing`,
    not represented as an empty list, because "no `Visible networks` heading on the page" and "a `Visible networks`
    heading with nothing under it" are different observations and the second one is the card mid-scan.
    """
    headings = [{"text": row["text"], "y": row["y"], "kind": heading_kind(row)} for row in rows if heading_kind(row)]
    lists: dict[str, list[dict[str, Any]]] = {}
    unsectioned: list[dict[str, Any]] = []
    for row in rows:
        if heading_kind(row):
            continue
        above = [heading for heading in headings if heading["y"] < row["y"]]
        if not above:
            unsectioned.append(row)
            continue
        lists.setdefault(max(above, key=lambda heading: heading["y"])["kind"], []).append(row)
    present = {heading["kind"] for heading in headings}
    return {"headings": headings, "lists": lists, "unsectioned": unsectioned,
            "missing": sorted(set(("known", "visible")) - present),
            #: Counted from the headings that are **drawn**, not from the buckets that happen to have rows: a heading
            #: with nothing under it is the mid-scan card and has to show up in the note as `0 row(s)`.
            "note": "; ".join(f"{kind}: {len(lists.get(kind, []))} row(s)" for kind in sorted(present))
                      or "no list heading on this page"}


def list_state(rows: list[dict[str, Any]], kind: str) -> tuple[str, str]:
    """One of `absent`, `blank`, `filled` for one of the card's lists, plus what was seen.

    Split out so a caller cannot report "no visible networks" from a page that never drew the heading.  `blank` is the
    mid-scan state the people driving these boxes described and the bundles show: the heading is there, its rows are
    not, and waiting is the only measured response.
    """
    read = sections(rows)
    headings = [heading for heading in read["headings"] if heading["kind"] == kind]
    if not headings:
        return "absent", f"no {kind} networks heading on the page ({len(read['headings'])} heading(s) read: " \
                         f"{[heading['text'] for heading in read['headings']]})"
    under = read["lists"].get(kind, [])
    networks = [row for row in under if _carries_action(row)]
    if not networks:
        return "blank", f"{headings[0]['text']!r} is on screen at y {headings[0]['y']} with no network rows under it"
    return "filled", f"{len(networks)} network row(s) under {headings[0]['text']!r}"


def _refusal_note(ssid: str, history: list[dict[str, Any]]) -> str:
    """One sentence saying **which** refusal this was, from the reads that produced it.

    Four different states end up here and a reader must not have to reconstruct which one from a list of attempts:
    the page could not be read at all, the card was blank, rows read as the name but each completed a neighbour's
    name, or the name was simply not on the card after the whole wait.  The first three are findings about the rig or
    about a name collision; only the last is a statement about the network, and even that one is only safe because the
    wait happened first.
    """
    unread = [entry for entry in history if entry.get("unreadable")]
    if unread:
        return (f"{ssid!r}: the page could not be read ({unread[0].get('note') or 'no frame'}); nothing is concluded "
                "about the network, because an unreadable page is not an empty one")
    hunts = [entry for entry in history if entry.get("hunt")]
    last = hunts[-1] if hunts else {}
    reads, waited = last.get("reads", 0), last.get("waited_s", 0.0)
    if last.get("blank_list"):
        return (f"{ssid!r}: `Visible networks` was blank over {reads} reads and {waited}s of waiting, which is a card "
                "that has not filled in yet and not a network that is absent")
    declined = [row for entry in hunts for row in (entry.get("spilled") or [])]
    if declined and not any(entry.get("found") for entry in hunts):
        names = ", ".join(sorted({row["is"] for row in declined}))
        return (f"{ssid!r}: the {len(declined)} row(s) that read as it each complete another name in this box's scan "
                f"({names}), so the card is showing those networks rather than this one")
    return (f"{ssid!r}: not readable on this card after {reads} reads over {waited}s of waiting")


def wait_for_row(workflow, ssid: str, *, item_id: str, neighbours: list[str] | None = None,
                 tries: int = NOT_FOUND_READS, wait_s: float = NOT_FOUND_WAIT_S,
                 budget_s: float = DETECT_BUDGET_S, clock=time.monotonic,
                 history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Re-read the card until the named network appears on it, touching nothing, within the lab's budget.

    The only action is reading.  That is the measurement: this card fills in and rescans by itself, and every way of
    hurryng it that was tried - scrolling a half-drawn card, clicking a kebab that may already be open - risks a
    control rather than producing a network.  The wait is between reads, never after the last one, so the budget is
    `tries` reads and `tries - 1` waits.

    A row is only "found" if it survives the neighbour rule, and rows declined for naming a neighbour are reported:
    "the card shows a network with a similar name" and "the card shows nothing like it" lead to different next steps.
    """
    #: The number of reads is the larger of the floor and whatever fits the budget: 12 at 5 s is a minute, and the
    #: caller allows five, so a hunt that finds nothing runs to the budget rather than to the floor.
    attempts = max(tries, int(budget_s // max(wait_s, 0.001)) + 1)
    started = clock()
    seen: dict[str, Any] = {"reads": 0, "waited_s": 0.0, "found": False, "spilled": [], "rows": [],
                            "budget_s": budget_s, "floor_reads": tries}
    for attempt in range(attempts):
        read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
        if read.get("readable") is False:
            #: Not "the network is missing" and not "the list is blank": the page itself could not be read, and no
            #: amount of re-reading within the budget is evidence about the network.  Stopping here and saying so is
            #: the honest answer; spending five minutes producing nothing but a slower refusal is not.
            seen.update({"unreadable": True, "reads": attempt + 1, "state": read.get("note", "")})
            if history is not None:
                history.append({"attempt": attempt, "hunt": True, "located": False, "unreadable": True,
                                "rows_seen": [], "spilled": [], "blank_list": "",
                                "note": read.get("note", "the page was not read"),
                                "reads": seen["reads"], "waited_s": seen["waited_s"]})
            return seen
        listed = scan_neighbours() if neighbours is None else neighbours
        hits = find_rows(read["rows"], ssid, neighbours=listed)
        declined = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
        blank, why = list_is_blank(read["rows"])
        seen.update({"reads": attempt + 1, "spilled": declined, "rows": [row["text"] for row in read["rows"]][:12],
                     "blank": blank, "state": why, "scan_neighbours": len(listed)})
        if history is not None:
            #: The same evidence keys the caller's own attempt entries use (`attempt`, `rows_seen`, `note`), so a
            #: reader of a refusal does not have to know which lines came from the hunt and which from the aim: every
            #: line says what was on the card and what was made of it.
            history.append({"attempt": attempt, "hunt": True, "located": False,
                            "rows_seen": seen["rows"], "spilled": seen["spilled"],
                            "scan_neighbours": seen["scan_neighbours"], "blank_list": why,
                            "note": read.get("note", "") or (f"{ssid!r} not readable on this card"),
                            "reads": seen["reads"], "waited_s": seen["waited_s"]})
        if hits:
            seen["found"] = True
            seen["read"] = read
            return seen
        #: Wait while either rule still holds: fewer than the minimum reads, or the budget not yet spent.  Both spent
        #: ends the hunt, so the floor cannot be padded out with reads fired back-to-back against OCR - the budget is
        #: the ceiling on the wait, and the floor is the minimum number of **separated** reads.
        #: Two properties, and one condition gives both.  `attempt + 1 < attempts` keeps the wait from following the
        #: last read - there is no read after it, so the run would just sit for five seconds.  The floor-or-budget test
        #: keeps it from firing reads back-to-back once the budget is spent: the floor is a minimum of **separated**
        #: reads, and a busy loop against OCR is patience pretending.
        if attempt + 1 < attempts and (attempt + 1 < tries or clock() - started < budget_s):
            time.sleep(wait_s)
            seen["waited_s"] = round(seen["waited_s"] + wait_s, 1)
        else:
            seen["stopped_by"] = "budget" if attempt + 1 >= tries and clock() - started >= budget_s else (
                "read-bound" if attempt + 1 >= attempts else "floor")
            break
    seen["read"] = None
    seen["elapsed_s"] = round(clock() - started, 1)
    seen["reads"] = attempt + 1
    return seen


def wait_for_network_list(workflow, *, item_id: str, tries: int = BLANK_REREADS,
                          wait_s: float = BLANK_WAIT_S, budget_s: float = DETECT_BUDGET_S,
                          clock=time.monotonic, reads: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Wait for `Visible networks` to fill in, without touching anything.

    The only action is reading, which is what the measurement says is enough: the list returns on its own.  Scrolling
    or clicking would risk a control on a half-drawn card, and no rescan trigger has been measured on this page.
    Each read is kept in `reads` (a caller's list) so a bundle shows the blank spell's length rather than its
    existence being argued about afterwards.
    """
    attempts = max(tries, int(budget_s // max(wait_s, 0.001)) + 1)
    started = clock()
    seen: dict[str, Any] = {"blank_reads": 0, "waited_s": 0.0, "state": "", "budget_s": budget_s,
                            "floor_reads": tries}
    for attempt in range(attempts):
        read = read_rows(workflow, item_id=item_id, scroll=False)
        if read.get("readable") is False:
            #: Same rule as :func:`wait_for_row`: an unreadable page is not a blank list, and waiting on it is not
            #: evidence about the networks.
            seen.update({"unreadable": True, "blank_reads": attempt + 1, "state": read.get("note", ""),
                         "filled": False})
            if reads is not None:
                reads.append({"attempt": attempt, "hunt": True, "unreadable": True,
                              "note": read.get("note", ""), "blank_reads": attempt + 1})
            return seen
        blank, why = list_is_blank(read["rows"])
        seen.update({"blank_reads": attempt + 1, "state": why})
        if reads is not None:
            reads.append({"attempt": attempt, "hunt": True, "blank": blank, "state": why,
                          "box": read.get("box"), "blank_reads": attempt + 1,
                          "rows_seen": [row["text"] for row in read["rows"]][:12], "note": read.get("note", "")})
        if not blank:
            seen["filled"] = True
            return seen
        seen["filled"] = False
        if attempt + 1 < attempts and (attempt + 1 < tries or clock() - started < budget_s):
            time.sleep(wait_s)
            seen["waited_s"] = round(seen["waited_s"] + wait_s, 1)
        else:
            seen["stopped_by"] = ("budget" if attempt + 1 >= tries else "floor")
            break
    seen["elapsed_s"] = round(clock() - started, 1)
    seen["blank_reads"] = attempt + 1
    return seen


def open_row_menu(workflow, ssid: str, *, item_id: str) -> WorkflowResult:
    """Open a network's row menu and read its items, or refuse without clicking.

    The row is identified by its name (matched at word boundaries, `harness.cosmic.network.row_match_kind`) and aimed
    at by its control column, never by the name: clicking a name does nothing on this card.  Ambiguity refuses,
    because the wrong row here means disconnecting or forgetting a network nobody agreed to break - the lab's own
    card carries `TestNet` and `TestNet Other`, and an OCR slip that drops `QA` makes one read as the other.

    `reads` outnumbers `clicks` on purpose.  The first run of 2026-12-29 clicked the kebab and then read zero control
    words and refused, while a second run read all four from the same card: the menu had opened, the read had missed.
    Re-reading cannot make that worse; clicking the kebab again can, so the extra clicks come last.
    """
    history: list[dict[str, Any]] = []
    blank_waits: list[dict[str, Any]] = []
    for attempt in range(MENU_CLICKS):
        read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=(attempt == 0))
        neighbours = scan_neighbours()
        hits = find_rows(read["rows"], ssid, neighbours=neighbours)
        blank, why = list_is_blank(read["rows"])
        if blank:
            #: Nothing is clicked into a card that has not finished scanning: the kebab column of a row that is not
            #: drawn is a guess, and this card's rows shift as they appear.
            waited = wait_for_network_list(workflow, item_id=item_id, reads=blank_waits)
            history.append({"attempt": attempt, "blank_list": why, "wait": waited,
                            "note": f"the scan list was blank: {why}; waited {waited['waited_s']}s over "
                                    f"{waited['blank_reads']} reads and it is still blank" if not waited["filled"]
                                    else "the scan list filled in while waiting"})
            if not waited["filled"]:
                continue
            read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
            hits = find_rows(read["rows"], ssid, neighbours=scan_neighbours())
        if not hits and not blank:
            #: Same rule as `aim_row`: a name missing from this card is waited for, not concluded on.  No kebab is
            #: clicked while doing it - the clicks in this loop come only once a row has been identified.
            waited = wait_for_row(workflow, ssid, item_id=item_id, neighbours=neighbours, history=history)
            if waited["found"]:
                read = waited["read"]
                hits = find_rows(read["rows"], ssid, neighbours=neighbours)
        if len(hits) != 1:
            #: Read off the rows, not off the hits: `_matching` leaves a declined row out of its answer but marks it,
            #: and "0 rows read as X" about a card that showed one and declined it is the kind of sentence that sends
            #: a reader chasing the wrong thing.
            declined = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
            history.append({"attempt": attempt, "rows": [{"text": row["text"], "y": row["y"]} for row in hits],
                            "spilled": declined, "scan_neighbours": len(neighbours),
                            "note": (f"{len(hits)} rows read as {ssid!r}"
                                     + (f", and {len(declined)} more read as it but complete another name in this box's "
                                        f"scan ({', '.join(sorted({row['is'] for row in declined}))}), so they are "
                                        "those networks" if declined else ""))})
            continue
        row = hits[0]
        x, how = kebab_column(read["rows"], workflow.window)
        if x is None:
            history.append({"attempt": attempt, "note": how})
            continue
        y = row["y"]
        clicked = workflow._click_frame(x, y, note=f"the kebab of the row {row['text']!r}", item_id=item_id)
        items: dict[str, list[dict[str, Any]]] = {}
        for _ in range(MENU_READS - attempt):
            time.sleep(0.8 + 0.4 * attempt)
            again = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
            items = menu_items(again["rows"])
            if items:
                break
        record = {"attempt": attempt, "row": row["text"], "row_y": y, "kebab": [x, y], "kebab_from": how,
                  "clicked": bool(clicked.get("commands")),
                  "items": {word: list(entry.box) for word, entry in items.items()}}
        if workflow.artifacts is not None:
            workflow.artifacts.save_detection(item_id, "action", record, step="row-menu")
        history.append(record)
        if items:
            summary = (f"{ssid!r}'s row menu: {', '.join(sorted(items))} (kebab at {[x, y]}, from {how})")
            return WorkflowResult(True, item_id, summary, record)
    report = {"ssid": ssid, "attempts": history, "blank_waits": blank_waits,
              "note": (_refusal_note(ssid, history) + ": no item is clickable, and nothing was pressed.  If any "
                       "attempt says `blank_list`, the card had no networks on it - the list is often empty for a "
                       "while and fills in by itself, which is not the network being absent.")}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "detect", report, step="row-menu-refused")
    return WorkflowResult(False, item_id, f"{ssid!r}: its row menu could not be read", report)


def dismiss_row_menu(workflow, *, item_id: str) -> WorkflowResult:
    """Close an open row menu by clicking a spot that reads as empty, and verify it closed.

    Measured on 10.17.91.235 (26.04) on 2026-12-29, with the menu open and the screen read after each candidate:
    moving the pointer away left all three marker words on screen, and so did Escape - twice, in two separate runs,
    with the menu still open a minute later.  A click in an empty band of the card (`[3541, 347]`) closed it.  So
    Escape, which is the reflex this harness uses for dialogs, is wrong here, and the consequence of not closing it
    is real: the menu sits over the rows below it, so every later read is of a card with a menu on it, and the next
    aim could land on an item nobody chose.

    "Empty" is read, not assumed.  A point is only clickable when no word at all lies within `EMPTY_RADIUS_PX` of it,
    which keeps the click out of the network rows, the control column and the menu itself; the point with the greatest
    clearance is used.  When no such point exists - a card packed with words - this refuses and says so rather than
    clicking somewhere plausible.
    """
    read = read_rows(workflow, item_id=item_id, scroll=False)
    if not read["rows"]:
        return WorkflowResult(False, item_id, read.get("note", "the page was not read"), {"clicked": False})
    markers = menu_markers(read["rows"])
    if not markers:
        return WorkflowResult(True, item_id, "no row menu is open: nothing to dismiss", {"clicked": False,
                                                                                        "markers": []})
    box = read.get("box") or content_box(workflow.window or [0, 0, 0, 0])
    words = [(entry.word, entry.box) for row in read["rows"] for entry in row["words"]]
    best, clearance = None, 0
    for x in range(box[0] + 20, box[0] + box[2] - 20, 40):
        for y in range(box[1] + 20, box[1] + box[3] - 20, 40):
            near = min((abs(entry_box[0] + entry_box[2] // 2 - x) + abs(entry_box[1] + entry_box[3] // 2 - y)
                        for _word, entry_box in words), default=10_000)
            if near > clearance:
                best, clearance = [x, y], near
    if best is None or clearance < EMPTY_RADIUS_PX:
        record = {"clicked": False, "clearance_px": clearance, "markers": markers,
                  "note": f"no spot in the card is {EMPTY_RADIUS_PX}px clear of every word: clicking somewhere "
                          f"plausible could land on a row or a control, so the menu is left alone"}
        if workflow.artifacts is not None:
            workflow.artifacts.save_detection(item_id, "detect", record, step="dismiss-refused")
        return WorkflowResult(False, item_id, "the menu cannot be dismissed without risking a click on something",
                              record)
    clicked = workflow._click_frame(best[0], best[1], note="empty part of the card, to dismiss the menu",
                                    item_id=item_id)
    time.sleep(0.8)
    after = read_rows(workflow, item_id=item_id, scroll=False)
    still = menu_markers(after["rows"])
    record = {"clicked": bool(clicked.get("commands")), "point": best, "clearance_px": clearance,
              "markers_before": markers, "markers_after": still}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "action", record, step="dismiss")
    return WorkflowResult(not still, item_id,
                          (f"menu dismissed by a click at {best} ({clearance}px clear of every word)" if not still
                           else f"the menu is still open after a click at {best}: {still}"), record)


def menu_markers(rows: list[dict[str, Any]]) -> list[str]:
    """The words only a row menu shows.  `Settings` is excluded on purpose: it is too ordinary a word to mark a menu."""
    words = {entry.word.lower() for row in rows for entry in row["words"]}
    return sorted(words & MENU_MARKER_WORDS)


def press_row_item(workflow, item: str, *, item_id: str) -> WorkflowResult:
    """Click one word of an open row menu at that word's own box.  Refuses if the word is absent or doubled.

    `item` is one of `ROW_MENU_ITEMS`; only its first word is looked for, because `Share network` and `Forget this
    network` are read by tesseract as separate words on one row.  The measured proof that this lands is `Settings`:
    clicking its box centre opened the connection's edit page (379,179 px, `Connection`, `General`, `Security`,
    `IPv4`, `IPv6`, `Cancel` all read), on the same card and menu where `Disconnect` was also clicked.
    """
    wanted = item.strip().lower().split()[0]
    if wanted not in [entry.strip().lower().split()[0] for entry in ROW_MENU_ITEMS]:
        return WorkflowResult(False, item_id, f"{item!r} is not one of {ROW_MENU_ITEMS}", {"item": item})
    for attempt in range(MENU_READS):
        read = read_rows(workflow, item_id=item_id, scroll=False)
        hits = [entry for row in read["rows"] for entry in row["words"] if entry.word.lower() == wanted]
        if len(hits) == 1:
            box = hits[0].box
            aim = control_aim(box)
            clicked = workflow._click_frame(aim[0], aim[1], note=item, item_id=item_id)
            record = {"item": item, "word": hits[0].word, "box": list(box), "aim": list(aim),
                      "attempt": attempt, "clicked": bool(clicked.get("commands"))}
            if workflow.artifacts is not None:
                workflow.artifacts.save_detection(item_id, "action", record, step="row-item")
            if record["clicked"]:
                return WorkflowResult(True, item_id, f"{item!r}: clicked {hits[0].word!r} at {list(aim)}", record)
        elif len(hits) > 1:
            record = {"item": item, "ambiguous": [entry.box for entry in hits], "attempt": attempt}
            if workflow.artifacts is not None:
                workflow.artifacts.save_detection(item_id, "detect", record, step="row-item-refused")
            return WorkflowResult(False, item_id, f"{item!r}: {len(hits)} words read as {wanted!r}, nothing clicked",
                                  record)
    report = {"item": item, "note": f"{wanted!r} was never readable: the menu is not open, so nothing was pressed"}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "detect", report, step="row-item-refused")
    return WorkflowResult(False, item_id, f"{item!r}: no such control on screen", report)


def _dedupe_buttons(entries: list[dict[str, Any]], *, limit: int = DIALOG_SAME_BUTTON_PX) -> list[dict[str, Any]]:
    """Collapse readings of the same word at (almost) the same place into one candidate button."""
    kept: list[dict[str, Any]] = []
    for entry in entries:
        if not any(entry["word"].lower() == other["word"].lower()
                   and abs(entry["box"][0] - other["box"][0]) <= limit
                   and abs(entry["box"][1] - other["box"][1]) <= limit for other in kept):
            kept.append(entry)
    return kept


def read_dialog_buttons(workflow, *, item_id: str) -> dict[str, Any]:
    """The buttons of an on-screen dialog, read from its **button row** rather than from the whole page.

    The crop is not a refinement, it is the difference between seeing the control and not: on the measured frame,
    a page-sized read returned `cance` and no positive button at all, while the button row cropped and read at
    scale 4 or 6 returned `Cancel` and `Forget` in every setting tried.  Both polarities are read because the
    positive button is drawn light-on-dark, which is where the page-sized read lost it.

    The negative is the anchor, because it is the control this harness must never press and so the one worth
    locating precisely.  Without a readable negative there is no dialog to locate, and the answer says so rather
    than returning an empty button list a caller might read as "no confirmation was needed".
    """
    import cv2

    frame, _ = workflow._shoot(item_id, "action", "dialog")
    if frame is None or not workflow.window:
        return {"buttons": [], "note": "no frame or no window: the dialog was not read, which is not the same "
                                       "as a dialog with no buttons"}
    try:
        page = read_words(frame)
    except OcrUnavailable as error:
        return {"buttons": [], "note": f"cannot read the dialog: {error}"}

    negatives = _dedupe_buttons([{"word": entry.word, "box": list(entry.box)} for entry in page
                                 if entry.word.lower() in DIALOG_NEGATIVES])
    if not negatives:
        return {"buttons": [], "words": len(page),
                "note": "no `Cancel`-shaped word anywhere on screen: there is no confirmation dialog to answer, "
                        "which is not the same as one with no buttons"}
    if len(negatives) > 1:
        return {"buttons": [], "negatives": negatives,
                "note": f"{len(negatives)} negative buttons in different places: which dialog this belongs to is "
                        "not knowable, so nothing is pressed"}

    negative = negatives[0]
    x, y, width, height = negative["box"]
    left = max(0, x - DIALOG_BAND_LEFT_PX)
    top = max(0, y - DIALOG_BAND_UP_PX)
    right = min(frame.shape[1], x + DIALOG_BAND_RIGHT_PX)
    bottom = min(frame.shape[0], top + DIALOG_BAND_HEIGHT_PX)
    band = [left, top, right - left, bottom - top]
    crop = frame[top:bottom, left:right]

    found: list[dict[str, Any]] = []
    for image in (crop, cv2.bitwise_not(crop)):
        for scale, psm in DIALOG_READS:
            for entry in read_words(image, scale=scale, psm=psm, min_conf=20.0):
                found.append({"word": entry.word,
                              "box": [entry.box[0] + left, entry.box[1] + top, entry.box[2], entry.box[3]]})
    buttons = _dedupe_buttons(found)
    return {"buttons": buttons, "band": band, "negative": negative, "words": len(page),
            "note": "" if buttons else "the button row was cropped and read and gave back nothing legible"}


def choose_dialog_button(buttons: list[dict[str, Any]], negative: dict[str, Any] | None,
                         wanted: str) -> tuple[dict[str, Any] | None, str]:
    """Which read button is a dialog's positive, or the reason nothing may be pressed.

    The candidate has to read as `wanted` **and** sit on the negative's row.  The row test is not decoration: the
    measured dialog is drawn on top of the network list, and its crop contains `Connect` at [3796,568] - a control
    belonging to the page behind.  A word alone would let a page control be pressed as if it were the dialog's.
    A second candidate is a refusal: two buttons reading the same word means this harness does not know which one
    confirms, and the action behind it deletes the profile that holds the network's password.
    """
    if not buttons:
        return None, ""
    if not wanted or negative is None:
        return None, (f"no button word is measured for {wanted!r}" if not wanted
                      else "no negative button was located, so the dialog's row is unknown")
    row_y = negative["box"][1] + negative["box"][3] // 2
    column_x = negative["box"][0]
    matches = [button for button in buttons
               if button["word"].lower() == wanted.lower()
               and abs((button["box"][1] + button["box"][3] // 2) - row_y) <= DIALOG_BUTTON_ROW_PX
               and abs(button["box"][0] - column_x) <= DIALOG_BUTTON_APART_MAX_PX]
    if not matches:
        return None, (f"no {wanted!r} button on the dialog's button row; buttons read: "
                      f"{[button['word'] for button in buttons][:12]}")
    if len(matches) > 1:
        return None, (f"{len(matches)} buttons read as {wanted!r} on that row: which one is the dialog's is not "
                      f"knowable, so nothing was pressed {[button['box'] for button in matches]}")
    return matches[0], ""


def confirm_dialog(workflow, *, item: str, item_id: str) -> dict[str, Any]:
    """Press the positive button of the confirmation a row-menu verb raises - or press nothing and say why.

    `item` is the row-menu verb whose confirmation is being answered, and the button word comes from
    :data:`ROW_MENU_CONFIRMS`, never from a guess at the moment of clicking.  The button must be a **single**
    candidate and must sit on the same row as the negative, because on this page the dialog is drawn over a list of
    networks that each carry a `Connect` of their own - measured: `Connect` at [3796,568] inside the same crop.  A
    second matching button is a refusal, not a coin toss.

    Nothing about this is asserted about the product: whether the confirmation did anything is settled afterwards by
    NetworkManager's own account (the journal and `nmcli connection show`), which is the only place a delete is
    recorded.
    """
    wanted = ROW_MENU_CONFIRMS.get(item.strip().lower(), "") or ROW_MENU_CONFIRMS.get(item, "")
    if not wanted:
        return {"clicked": False, "item": item,
                "note": f"{item!r} has no measured confirmation dialog, so nothing was pressed: answering an "
                        "unmeasured dialog is pressing a blind button"}

    read = read_dialog_buttons(workflow, item_id=item_id)
    record: dict[str, Any] = {"item": item, "wanted": wanted, "buttons": read["buttons"][:12]}
    button, why = choose_dialog_button(read.get("buttons", []), read.get("negative"), wanted)

    if button is None:
        record.update({"clicked": False, "note": why or read["note"]})
    else:
        aim = control_aim(button["box"])
        clicked = workflow._click_frame(aim[0], aim[1], note=f"{item} confirm", item_id=item_id)
        record.update({"positive": button, "negative": read["negative"], "aim": list(aim),
                       "clicked": bool(clicked.get("commands"))})
        if not record["clicked"]:
            record["note"] = "the click was never sent"
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "action", record, step="row-confirm")
    return record


def kebab_column(rows: list[dict[str, Any]], window: list[int] | None) -> tuple[int | None, str]:
    """Where a row's kebab is, and what that was measured from.

    Prefers the row's own `Connected` word (the measurement `KEBAB_RIGHT_OF_STATUS_PX` came from).  Falls back to the
    content box's right edge for a known row with no status word.  Refuses when neither is available rather than
    inventing a column, because a click in the wrong column on this page lands on a different network's row.
    """
    words = [entry for row in rows for entry in row["words"]]
    statuses = [entry for entry in words if entry.word.lower() == "connected"]
    if len(statuses) == 1:
        box = statuses[0].box
        return box[0] + box[2] + KEBAB_RIGHT_OF_STATUS_PX, f"the single `Connected` word at {list(box)}"
    if not window:
        return None, (f"{len(statuses)} `Connected` words and no window box: the control column cannot be placed")
    right = window[0] + window[2] - KEBAB_FROM_CONTENT_RIGHT_PX
    return right, (f"{len(statuses)} `Connected` words, so the window's right edge minus "
                   f"{KEBAB_FROM_CONTENT_RIGHT_PX}px")


def menu_items(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The row menu's items that are readable on this frame, keyed by the item's first word.

    Any doubled word is dropped rather than guessed at: two `Settings` words means two menus open, or a header, and
    the click would be a coin flip.
    """
    words = [entry for row in rows for entry in row["words"]]
    found: dict[str, dict[str, Any]] = {}
    for item in ROW_MENU_ITEMS:
        wanted = item.lower().split()[0]
        hits = [entry for entry in words if entry.word.lower() == wanted]
        if len(hits) == 1:
            found[wanted] = hits[0]
    return found


def open_wifi_page(workflow, *, item_id: str) -> WorkflowResult:
    """Go to the access-point list, and witness it - the sidebar page does not hold the networks.

    Measured on 10.17.91.235 (26.04) on 2026-12-30, by clicking and reading the state file:
    `go_to_page("network")` reaches `active_page='network-and-wireless'`, whose rows are `Wi-Fi Connected >`,
    `Wired Cable unplugged >` and `VPN`.  The networks are one click deeper, on the card whose stored id is
    `wifi`.  A first attempt at this item read the sidebar page, matched **0 of 21** SSIDs from the scan, and
    the only honest verdict for that is "the harness was not looking at the list".

    The card also opens under the login-keyring dialog on a box armed for autologin -
    `Authentication required / The login keyring did not get unlocked when you logged into your computer`, a
    `Password:` field and `Cancel`/`Unlock` - and its words land in every read of the page.  The harness's own
    cancel is sent: Escape is that dialog's Cancel, it leaves the keyring locked, and no password is typed.
    Whether a network secret entered through the GUI survives a locked keyring is a question this item has to
    answer, so the dialog's presence is reported rather than tidied away.
    """
    cancelled_before = workflow.dismiss_blocking_dialogs(item_id=item_id)
    nav = workflow.go_to_page("network", item_id=item_id)
    if not nav.success:
        return WorkflowResult(False, item_id, f"the Network & wireless page did not open: {nav.summary}",
                              {"stage": "network page", "dialogs": cancelled_before, "navigate": nav.data})
    #: The card row is clicked only when the card is not already open, and the state file is what says so.  This is
    #: not an optimisation: the card page itself draws a row labelled `Wi-Fi` - the radio's own switch row - so a
    #: second `open_subpage("Wi-Fi")` on an open card aims at **the toggle** and would turn the radio off in the act
    #: of opening the page.  `active_page` is the daemon's own statement of the deepest page open, so asking it costs
    #: one file read and removes a click that has no safe target.
    already_open = active_page() == WIFI_PAGE_ID
    if already_open:
        card = WorkflowResult(True, item_id, "the Wi-Fi card is already open: no click was sent",
                              {"already_open": True, "note": "clicking the card's own `Wi-Fi` row would press the "
                                                             "radio switch, so the state file decides this step"})
    else:
        card = workflow.open_subpage(WIFI_CARD_LABEL, item_id=item_id)
    page_id = active_page()
    watched = workflow._keyring_watch(item_id)
    reached = bool(card.success and page_id == WIFI_PAGE_ID)
    record = {"stage": "wifi card", "active_page": page_id, "expected": WIFI_PAGE_ID,
              #: Three ways to be on the card, and they are not the same observation: this click opened it, it was
              #: already open (so nothing was clicked), or it is not open at all.
              "how": ("already open: no click sent" if already_open else
                      ("opened by this click" if reached else "not open")),
              "card": card.summary, "card_data": card.data,
              "keyring": watched,
              "keyring_dialog_dismissed": bool(cancelled_before.get("keys"))}
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "verify", record, step="open-wifi-page")
    return WorkflowResult(reached, item_id,
                          f"active_page={page_id!r} expected {WIFI_PAGE_ID!r}, {card.summary}", record)


def read_rows(workflow, *, item_id: str, ssid: str = "", region: list[int] | None = None,
              scroll: bool = True) -> dict[str, Any]:
    """Read the page as rows of words with their boxes, scrolling once if the name is below the fold.

    `content_words` throws coordinates away, which is the trap this page would fall into hardest: several rows carry
    the same word, and a name without a box is a name with no address.  So this reads with `words_in_region` and
    groups by y-centre - the same tolerance `find_phrase` uses.
    """
    frame, _ = workflow._shoot(item_id, "detect", "network-page")
    if frame is None or not workflow.window:
        #: `readable` is the flag the waiting rules read: a page that could not be captured must not be re-read a
        #: hundred times as if it were a list still filling in.  "I could not read it" and "there is nothing here" are
        #: different sentences, and the difference decides whether waiting can help.
        return {"rows": [], "readable": False,
                "note": "no frame or no window: the page was not read, which is not the same as empty"}
    box = region or content_box(workflow.window)
    started = time.monotonic()
    try:
        words = words_in_region(frame, box)
    except OcrUnavailable as error:
        return {"rows": [], "readable": False, "note": f"cannot read the page: {error}", "box": box}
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
            "readable": True, "text": " ".join(word.word for word in words)[:800]}


def find_rows(rows: list[dict], ssid: str, *, neighbours: list[str] | None = None) -> list[dict]:
    """The rows that read as this network name.  More than one is a refusal the caller has to handle."""
    return _matching(rows, ssid, neighbours=neighbours)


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
        neighbours = scan_neighbours()
        hits = find_rows(read["rows"], ssid, neighbours=neighbours)
        #: Rows that read as the name and were dropped for completing another scanned name.  Recorded rather than
        #: discarded, because "the name is not on this card" and "the card shows a network with a similar name" are
        #: different findings, and only the second one tells a reader the item is worth running again.
        spilled = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
        if not hits:
            #: Not on the card.  Before anything is concluded, this is waited for: the list is measured to fill in and
            #: rescan by itself, so a row missing from one read says nothing about the network.  The hunt does the
            #: waiting and the re-reading; it does not click, because no rescan trigger has been measured here and a
            #: click on a half-drawn card is a guess at a control.
            waited = wait_for_row(workflow, ssid, item_id=item_id, neighbours=neighbours, history=history)
            if waited["found"]:
                read, neighbours = waited["read"], (neighbours or scan_neighbours())
                hits = find_rows(read["rows"], ssid, neighbours=neighbours)
                spilled = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
            else:
                history.append({"attempt": attempt, "located": False, "scrolls": read.get("scrolls", 0),
                                "spilled": waited["spilled"] or spilled, "scan_neighbours": len(neighbours),
                                "waited_reads": waited["reads"], "waited_s": waited["waited_s"],
                                "rows_seen": waited["rows"] or [row["text"] for row in read["rows"]][:30],
                                "note": read.get("note", "") or (
                                    f"the {len(spilled)} row(s) reading as {ssid!r} each complete another name in this "
                                    f"box's scan ({', '.join(sorted({row['is'] for row in spilled}))}), so they are "
                                    "those networks and not this one" if spilled else
                                    f"{ssid!r} was not on the card after {waited['reads']} reads over "
                                    f"{waited['waited_s']}s of waiting")})
                break
        if not hits:
            continue
        if len(hits) > 1:
            history.append({"attempt": attempt, "ambiguous": True, "spilled": spilled,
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
                  #: How much waiting this aim stands on.  A success that hides a five-minute hunt is a success whose
                  #: evidence is a card read five minutes after the run asked for it, and the reader of the bundle has
                  #: to be able to see that - it is also what tells them the row arrived late rather than instantly.
                  "hunt_reads": sum(1 for entry in history if entry.get("hunt")),
                  #: `max`, not `sum`: each hunt entry carries the wait spent **so far** in that hunt, so adding them
                  #: would report minutes of waiting for a hunt that waited seconds.
                  "waited_s": round(max((entry.get("waited_s", 0.0) for entry in history if entry.get("hunt")),
                                        default=0.0), 1),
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
    #: The summary is what the hub's run page shows, so it has to carry which refusal this was: "no unambiguous row"
    #: reads as a card problem either way, while the note says whether the page was unread, the card was blank, the
    #: rows were neighbours, or the name outlasted the whole wait.
    return WorkflowResult(False, item_id, _refusal_note(ssid, history), report)


def _connect_links(rows: list[dict[str, Any]], ssid: str,
                   neighbours: list[str] | None = None) -> list[dict[str, Any]]:
    """Every `Connect` word sitting in a row that reads as this network - rows that name a neighbour dropped.

    Both halves of :func:`reconnect_row` need this, and they must be the **same** rule: a link found by the first read
    and clicked by the second was aimed by whichever filter each one happened to apply.
    """
    return [{"row": row["text"], "link": list(entry.box), "spill": row.get("spills", "")}
            for row in _matching(rows, ssid, neighbours=neighbours)
            for entry in row["words"] if entry.word.lower() == "connect"]


def list_signature(rows: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """The card as `(row text, y)` pairs, sorted: a shape that changes when the list reorders."""
    return sorted((str(row.get("text", "")), int(row.get("y", 0))) for row in rows)


def row_shift(previous: list[dict[str, Any]], current: list[dict[str, Any]]) -> tuple[int, bool]:
    """How far rows moved between two reads, and whether the same rows are present.

    Rows are matched by their text, because the text is what a row's identity is to the reader of this page.  The
    second answer matters as much as the first: a network appearing or vanishing means the **scan** changed, and a
    card whose scan is changing is not a card whose coordinates can be trusted, however little the survivors moved.
    """
    before = {str(row.get("text", "")): int(row.get("y", 0)) for row in previous}
    after = {str(row.get("text", "")): int(row.get("y", 0)) for row in current}
    shared = set(before) & set(after)
    shift = max((abs(before[key] - after[key]) for key in shared), default=0)
    return shift, set(before) == set(after)


def wait_for_settled_list(workflow, *, item_id: str, wait_s: float = SETTLE_WAIT_S,
                          budget_s: float = SETTLE_BUDGET_S) -> dict[str, Any]:
    """Read the card until two consecutive reads agree, or the budget runs out.  Sends no input.

    This is the rule the join of 2026-12-30 was missing.  The same bundle's two frames
    `items/network.forget_and_join_again/debug/009-…` and `010-…`, about a second apart, show the **same slot** holding
    different networks: the row drawn at y 425 was one network in the first read and a different one in the next, and
    the network being aimed at had moved 147 px between those reads; the aim that followed was re-based by 294 px and
    still landed on another network's `Connect`.  A re-read before the click cannot fix that, because the list moves
    again inside the time a re-read takes.  What the card can be asked is whether it has stopped moving, and the
    answer is two reads that agree.

    The tolerance is not a guess at COSMIC's layout: `SETTLE_TOLERANCE_PX` is room for the OCR box jitter measured
    between reads of an unchanged card (1-2 px), and far below the 24 px row pitch that means a row changed place.
    """
    started = time.monotonic()
    history: list[dict[str, Any]] = []
    previous = read_rows(workflow, item_id=item_id, scroll=False)
    reads = 1
    while time.monotonic() - started < budget_s:
        time.sleep(wait_s)
        current = read_rows(workflow, item_id=item_id, scroll=False)
        reads += 1
        shift, same = row_shift(previous.get("rows", []), current.get("rows", []))
        history.append({"read": reads, "shift_px": shift, "same_rows": same})
        if same and shift <= SETTLE_TOLERANCE_PX:
            return {"settled": True, "reads": reads, "waited_s": round(time.monotonic() - started, 1),
                    "max_shift_px": shift, "history": history[-4:], "read": current}
        previous = current
    return {"settled": False, "reads": reads, "waited_s": round(time.monotonic() - started, 1),
            "max_shift_px": max((entry["shift_px"] for entry in history), default=0), "history": history[-4:],
            "note": (f"the card was still reordering after {reads} reads over "
                     f"{round(time.monotonic() - started, 1)}s")}


def reconnect_row(workflow, ssid: str, psk: str, *, item_id: str) -> dict[str, Any]:
    """Click the `Connect` that belongs to one named network's own row, and offer the key if the page asks.

    This is the second half of "Able to disconnect from and connect to a network", and it is the half that decides
    whether a Wi-Fi-only box comes back.  Three rules, each of them a refusal:

    * the row must read as the network the hub named - `row_reads_as`, the token-boundary test, so `TestNet` never
      selects the neighbour `TestNet Other`;
    * exactly one `Connect` link may be among **that row's own words**.  Every visible row on the lab's card carries
      its own `Connect` at x≈3797, so "the nearest Connect to the name" is not a rule - the link has to be in the
      row.  Which words belong to which row is decided once, by `_group`, which places a word within 12 px of a
      row's centre: measured rows sit 49-50 px apart, so a link cannot land in a neighbour's words.  (A second,
      tighter band check was written here and then removed: no pin could fail with it taken out, which is how it
      was shown to guard nothing.)
    * the click is aimed at the control's own box, through `workflow._click_frame` - the verb that maps the point
      through the output under it and runs the keyring watch, because COSMIC's password prompt for a protected
      network arrives after this click.

    The key goes to `type_secret`, which witnesses the keystrokes by the pixels they changed: a WPA key must not
    end up in a detection record that the hub pulls and people browse.
    """
    blank_waits: list[dict[str, Any]] = []
    read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
    blank, why = list_is_blank(read["rows"])
    if blank:
        #: This is the moment the list is most likely to be blank: the profile was just deleted, so the card is
        #: rebuilding its list.  The network we are looking for is the one we just forgot, and it will come back -
        #: measured, the scan refills by itself - so waiting is what separates "the list is blank" from "the network
        #: we want is gone", which are different claims about the product.
        waited = wait_for_network_list(workflow, item_id=item_id, reads=blank_waits)
        if waited["filled"]:
            read = read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
    #: The names on this box's air, read right after the page was read.  This is the only thing that can tell a
    #: decoration from a second half of a network name, and the join is the one click on this page whose wrong target
    #: is not merely the wrong verdict but a new saved profile on a network nobody named.
    neighbours = scan_neighbours()
    #: Every row that reads as the name, **before** the neighbour check, so a refusal can say which of the two
    #: happenings this is: the name is not on the card at all, or it is there and was declined for naming a neighbour.
    named = _matching(read["rows"], ssid, neighbours=neighbours)
    refused = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
    candidates = [{"row": row["text"], "link": list(entry.box)}
                  for row in named for entry in row["words"] if entry.word.lower() == "connect"]
    #: Carried into the success report too: what the rule declined on the way to the click that did happen.
    spilled_from_first = refused
    if not named and not refused:
        #: The join half asks for the network this run **just forgot**, so its row being absent is expected for a
        #: while, and waiting is the only honest response: the card rescans by itself.  `NOT_FOUND_READS` reads,
        #: `NOT_FOUND_WAIT_S` apart, and no click while waiting.
        hunted = wait_for_row(workflow, ssid, item_id=item_id, neighbours=neighbours, history=blank_waits)
        if hunted["found"]:
            read = hunted["read"]
            named = _matching(read["rows"], ssid, neighbours=neighbours)
            refused = [{"row": row["text"], "is": row["spills"]} for row in read["rows"] if row.get("spills")]
            candidates = [{"row": row["text"], "link": list(entry.box)}
                          for row in named for entry in row["words"] if entry.word.lower() == "connect"]
        if not named and not refused:
            return {"clicked": False, "blank_list": blank, "blank_waits": blank_waits, "spilled_rows": refused,
                    "scan_neighbours": len(neighbours),
                    "note": ((f"no row on this page reads as {ssid!r} after {hunted['reads']} reads over "
                              f"{hunted['waited_s']}s of waiting") if not blank else
                             f"the scan list is blank ({why}) and stayed blank after {hunted['reads']} reads over "
                             f"{hunted['waited_s']}s: the network may well be there, the card simply is not showing "
                             "anything yet"),
                    "rows": [row["text"] for row in read["rows"]][:12]}
    if not named:
        #: Nothing kept, but rows *did* read as the name: they were declined for spelling a neighbour.  That is a
        #: different sentence from "the name is not on this card", and the difference is what the reader acts on.
        return {"clicked": False, "blank_list": blank, "blank_waits": blank_waits, "spilled_rows": refused,
                "scan_neighbours": len(neighbours),
                "note": f"{len(refused)} row(s) read as {ssid!r} but each also begins another name in this box's scan "
                        f"({', '.join(sorted({row['is'] for row in refused}))}): clicking one would join that network",
                "rows": [row["text"] for row in read["rows"]][:12]}
    if len(candidates) != 1:
        #: Zero here means the name is on the card and no `Connect` sits in its row - the connected network, or a
        #: control the card has not drawn yet - which this sentence has always had to say.  Two or more is the
        #: ambiguity the rule refuses outright.
        return {"clicked": False, "candidates": candidates, "spilled_rows": refused,
                "scan_neighbours": len(neighbours),
                "note": f"{len(candidates)} `Connect` links share a row with {ssid!r}: clicking one would be a "
                        "guess about which network to join"}

    aim = control_aim(candidates[0]["link"])
    #: A row on this card can move between the read that produced these coordinates and the click.  Measured on
    #: 10.17.91.235 (26.04) on 2026-12-30: the visible list reordered before the click landed, the pointer's point was
    #: another network's `Connect`, and the box joined that one - several networks in this lab take the same
    #: passphrase, so the join succeeded.  A remembered coordinate on a moving list is a guess about which network to
    #: join, so the list is read again here and the click uses the fresh coordinates.  If the fresh read no longer
    #: shows exactly one `Connect` in this network's own row, nothing is clicked: the row is not where it was.
    #: (`network.ensure_expected_network` catches the case that still slips through, and repairs it.)
    #:
    #: **A re-read is not enough on its own, and the run of 2026-12-30 is the proof.**  Its frames, a second apart,
    #: put different networks in the same slot and moved the target row 147 px; the fresh coordinates were re-based by
    #: 294 px and the click still joined another network, because the list moved again inside the time the re-read
    #: takes.  So the card is first asked to stop moving: two reads that agree, or no click at all.
    settled = wait_for_settled_list(workflow, item_id=item_id)
    if not settled["settled"]:
        return {"clicked": False, "settling": {key: settled[key] for key in ("reads", "waited_s", "max_shift_px")},
                "settling_history": settled["history"], "spilled_rows": spilled_from_first,
                "scan_neighbours": len(neighbours),
                "note": (f"the card was still reordering after {settled['reads']} reads over {settled['waited_s']}s "
                         f"(largest row shift {settled['max_shift_px']} px): no click was sent, because which network "
                         "sits at these coordinates is not knowable while the list is moving")}
    #: The read that proved the card had settled is the freshest one there is, so it is also the one the coordinates
    #: come from: reading again would only make them older before the click.
    fresh = settled.get("read") or read_rows(workflow, item_id=item_id, ssid=ssid, scroll=False)
    fresh_neighbours = scan_neighbours()
    #: Kept for the record: the rows that read as the name and were dropped for naming a neighbour, from **this**
    #: read.  `_matching` marks a dropped row on the row itself and leaves it out of its answer, so the mark is read
    #: back off the rows, not off the hits: a refusal that hides which row it declined leaves the reader to guess
    #: whether the wanted network is on the page at all.
    again = _connect_links(fresh["rows"], ssid, fresh_neighbours)
    spilled = [{"row": row["text"], "is": row["spills"]} for row in fresh["rows"] if row.get("spills")]
    shift: list[dict[str, Any]] = []
    if len(again) != 1:
        return {"clicked": False, "re_read": [row["text"] for row in fresh["rows"]][:12],
                "spilled_rows": spilled,
                "note": (f"the fresh read shows {len(again)} `Connect` links in {ssid!r}'s row, not one: the list "
                         "moved under the first read, so clicking the remembered point would join whatever row "
                         "sits there now")}
    moved = again[0]["link"] != candidates[0]["link"]
    if moved:
        shift.append({"from": candidates[0]["link"], "to": again[0]["link"], "row": again[0]["row"]})
        candidates = [{"row": again[0]["row"], "link": again[0]["link"]}]
    aim = control_aim(candidates[0]["link"])
    clicked = workflow._click_frame(aim[0], aim[1], note=f"Connect on the row {candidates[0]['row']!r}",
                                    item_id=item_id)
    report = {"clicked": bool(clicked.get("commands")), "aim": list(aim), "row": candidates[0]["row"],
              "list_moved_before_click": moved, "re_aim": shift, "click": clicked,
              #: How much waiting this click stands on: a click aimed at coordinates from a card that had just been
              #: read twice in agreement is a different claim from one aimed at a single read.
              "settling": {key: settled[key] for key in ("reads", "waited_s", "max_shift_px")},
              "scan_neighbours": len(neighbours), "spilled_rows": spilled_from_first}
    if not neighbours:
        #: Its own field, not the `note`: this report's note belongs to the typing step, and a statement that the guard
        #: had nothing to check against must not be overwritten by a sentence about keystrokes.  A scan that named
        #: nothing while the card shows networks is a scan that **failed**, not a page with no neighbours - so the
        #: reader of this bundle has to be able to see that the neighbour check was unavailable, not that it passed.
        report["unverified_join"] = ("the box's scan named no networks, so no row could be checked against its "
                                     "neighbours: which network this joined is unverified")
    if not psk:
        report["note"] = ("no key is held for this network, so nothing was typed: the guard refuses the item "
                          "without one because forgetting a network deletes the profile that held its secret")
        return report
    time.sleep(1.2)
    secret = type_secret(workflow, psk, item_id=item_id)
    report["secret"] = secret.data
    report["note"] = secret.summary
    if workflow.artifacts is not None:
        workflow.artifacts.save_detection(item_id, "action", report, step="reconnect-row")
    return report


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


def _matching(rows: list[dict[str, Any]], ssid: str, *, neighbours: list[str] | None = None) -> list[dict[str, Any]]:
    """Rows whose text reads as this network name.

    No filter for rows that also carry a button: the aim is the row's leftmost word, the name, so a `Forget` at the
    row's right edge is not what is clicked.  What *is* recorded is that the row carries one, because on this page a
    row with a button on it is the network that is currently connected - a fact the caller should see.

    `neighbours` is this box's scan (the names NetworkManager can see).  Given, it also drops a row whose leftovers
    spell **another** network's name - the OCR-split `TestNetFront Connect`, which matches the wanted name
    perfectly token-for-token and is a neighbour in that scan.  That is not an abundance of caution: a `Connect`
    there joins a different network, and in this lab a different network takes the same passphrase, so it succeeds.
    Omitted, the rule is not applied and the caller is matching on the page alone; `scan_ssids()` is how to have it.
    """
    hits = []
    for row in rows:
        #: The kind is recorded, not just used: a row matched by `fused` (an icon fused onto the name) is a different
        #: statement in a bundle from a row whose name was read cleanly, and the difference is what a later reader
        #: needs when a click landed somewhere unexpected.
        kind = row_match_kind(row["text"], ssid)
        if kind:
            row["match"] = kind
            if neighbours:
                #: Recorded even for a row that is kept, so a bundle shows what the row was checked against.
                row["neighbours"] = len(neighbours)
                spilled = name_spill(row["text"], ssid, neighbours)
                if spilled:
                    row["spills"] = spilled
                    continue
            hits.append(row)
    return hits


def scan_neighbours(*, device: str = "", max_age_s: float = SCAN_CACHE_S) -> list[str]:
    """This box's own list of the names on its air, for the row rule to check leftovers against.

    Kept as its own function so a page read that cannot scan is visible in the report rather than silently matching on
    OCR alone: a missing scan is no evidence about neighbours, and it is never evidence that there are none.

    Briefly cached, because a page action reads the card two or three times and each scan is an `nmcli` round trip.
    The cache is for **neighbour names** only, which change on the scale of minutes; anything that needs the current
    signal ordering asks :func:`harness.cosmic.network.visible` directly, and the aim rules there still demand a fresh
    screen.  An empty answer is never cached: the next caller should get another chance to ask.
    """
    key = device or "*"
    now = time.monotonic()
    stamp, names = _SCAN_CACHE.get(key, (0.0, []))
    if names and now - stamp < max_age_s:
        return names
    names = [row["ssid"] for row in visible(device=device)["networks"]]
    if names:
        _SCAN_CACHE[key] = (now, names)
    return names


def _carries_action(row: dict[str, Any]) -> str:
    """Which control word this row shows, if any: usually the mark of the connected network's row."""
    tokens = [token.lower() for token in row["text"].lower().split()]
    return next((word for word in ACTION_WORDS if word in tokens), "")
