#!/usr/bin/env python3
"""The run row, read in the order a release call is made.

Asked on 2026-12-30 about the front page's run list, which had grown into a wall of numbers:

    the most important thing is the version including the commit hash, that should be first, and then summary
    bundle isn't necessary at all if the version is a hyperlink, the timestamp is only necessary at all to
    distinguish runs on the same machine of the same exact version, so should be package version machine then
    timestamp

and about the box column: "not so much the IP address as the machine type like bonw16 or oryp14".  Measured on the
lab boxes the same day, because an instruction about a machine deserves the machine's own answer: 10.17.90.120
reports `product_version=bonw16` and 10.17.91.235 reports `oryp14`, both world-readable with no password, and both
answer `hostname` with the same word `pop-os` - which is why the address has been the only label these pages had,
and why it is a poor one.

These pins hold four things: the row is ordered build, machine, timestamp; the build label is the version the box
reported and never the version the hub declared; the machine label is the model, and an address is never presented
as a model; and every absence - no version, no commit tail, no model - is a sentence rather than a blank or a guess.
"""
from __future__ import annotations

import json
import pathlib

from hub import render
from hub.store import (MACHINE_FACTS_COMMAND, MACHINE_KEYS, Store, parse_machine_facts)

BOX = "10.17.90.120"
RUN = "20261229T175933Z-5f1883"
VERSION = "1.12.0~1798469446~26.04~081599f"

FACTS = {"model": "bonw16", "product": "Bonobo WS", "vendor": "System76", "hostname": "pop-os",
         "os": "Pop!_OS 24.04 LTS noble"}

MANIFEST = {"run_id": RUN, "created": "2026-12-29T17:59:33.930115Z", "status": "passed",
            "summary": {"passed": 9, "failed": 0, "error": 0, "skipped": 0, "not_run": 0, "deselected": 808},
            "tests": [{"id": f"sound.item{number}", "status": "passed", "summary": "measured from machine state",
                       "evidence": []} for number in range(9)]}


def _store(tmp_path, *, build: dict | None = None, machine: dict | None = None,
           versions: dict | None = None, manifest: dict | None = MANIFEST) -> Store:
    """One box, one run, and only the blocks the caller names.

    Deliberately minimal on purpose: which blocks a run's meta holds is exactly what decides what the row is
    allowed to say, so every pin states the record it is testing.
    """
    store = Store(pathlib.Path(tmp_path) / "store")
    meta = {"host": BOX, "run_id": RUN, "suite": "cosmic-settings", "run_status": "passed",
            "started": "2026-12-29T17:54:33+0000", "finished": "2026-12-29T18:05:43+0000",
            "summary": (manifest or {}).get("summary") or {}, "versions": versions or {}, "item_statuses": {}}
    if build is not None:
        meta["build"] = build
    if machine is not None:
        meta["machine"] = machine
    store.save_run(BOX, RUN, meta)
    if manifest is not None:
        bundle = store.run_dir(BOX, RUN) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        store.save_run(BOX, RUN, meta)
    return store


def _build(version: str = VERSION, commit: str = "081599f", verdict: str = "matched",
           found_version: str | None = None) -> dict:
    installed = version if found_version is None else found_version
    return {"side": "candidate", "verdict": verdict, "subject": "cosmic-settings",
            "expected": {"version": version},
            "found": {"cosmic-settings": {"installed": installed, "commit": commit if installed else ""}}}


# ---------------------------------------------------------------- the order of a row

def test_a_row_leads_with_the_build_then_the_machine_then_the_time(tmp_path):
    """Version first, machine second, timestamp third - the order a release call is read in."""
    html = render.index(_store(tmp_path, build=_build(), machine=FACTS))
    at = {label: html.index(label) for label in (VERSION, "<b>bonw16</b>", "2026-12-29T17:54:33+0000")}
    assert at[VERSION] < at["<b>bonw16</b>"] < at["2026-12-29T17:54:33+0000"], \
        f"the row reads {sorted(at.items(), key=lambda pair: pair[1])}"
    assert "bonw16" in html and "Bonobo WS" in html, "the model the box reported, its product name beside it"
    assert "11 min" in html and "deploy → collect" in html, "the time keeps its label for which window it measures"


def test_the_version_is_the_link_and_the_row_links_to_the_bundle_nowhere(tmp_path):
    """One link per row, from the version, to the run page - the summary and bundle live there.

    Asked: "summary bundle isn't necessary at all if the version is a hyperlink".  Two links to the same place in
    one row was the clutter, so the row links once; what must not regress is that the link points at the record.
    """
    html = render.index(_store(tmp_path, build=_build(), machine=FACTS))
    assert f'<a href="/run/{BOX}/{RUN}">cosmic-settings <code>{VERSION}</code></a>' in html
    assert ">summary</a>" not in html and ">bundle</a>" not in html
    assert f"/bundle/{BOX}/{RUN}/" not in html
    assert RUN in html, "the bundle id stays on the row: it is the citation a person quotes"


def test_the_runs_page_orders_the_same_way_and_keeps_its_extra_facts(tmp_path):
    """/history shares the row's order, because two tables that disagree about what identifies a run is worse."""
    store = _store(tmp_path, build=_build(), machine=FACTS)
    html = render.history(store)
    for header in ("build the box reported", "machine", "started", "what was run"):
        assert header in html, f"/history lost its {header} column"
    assert VERSION in html and "bonw16" in html
    assert html.index(VERSION) < html.index("<b>bonw16</b>")


# ---------------------------------------------------------------- what the label is allowed to be

def test_the_label_is_the_version_the_box_reported_not_the_one_the_hub_declared(tmp_path):
    """A declared version is a plan.  Labelling a row with it is how a run starts to claim a build it never touched.

    The declaration says `081599f`; the box says `93fdf5e` and the verdict is `mismatched`.  Compared inside the
    build cell, because the front page also carries a strip of what this hub has *declared* for the pair - that
    strip is a plan, it is labelled as one, and it must not be confused with what a run's row reports.
    """
    declared, measured = "1.12.0~1798469446~26.04~081599f", "1.12.0~1798041764~26.04~93fdf5e"
    store = _store(tmp_path, build=_build(version=declared, found_version=measured, commit="93fdf5e",
                                         verdict="mismatched"),
                   machine=FACTS)
    store.save_config({"defaults": {"targets": {"cosmic-settings": {"candidate": {"package": "cosmic-settings",
                                                                                 "version": declared}}}}})
    html = render.index(store)
    start = html.index(f"<code>{measured}</code>")
    cell = html[start:html.index("</td>", start)]
    assert measured in cell and declared not in cell, f"the row shows {cell}"
    assert "commit <code>93fdf5e</code>" in cell, "the commit the box named, not the one someone hoped for"
    assert "mismatched" in html, "and says the measurement disagrees with the declaration"


def test_a_run_with_no_version_block_says_which_kind_of_absence_it_is(tmp_path):
    """No build block and no version block: the row falls back to the bundle id and says what is missing.

    Three different absences, and the row must not blur them: this run recorded nothing about its build, that run
    asked about two packages without naming its subject, and a third installed nothing.  The first of those is here;
    the others are pinned beside it because a single "unknown" would be one word for three facts.
    """
    store = _store(tmp_path)
    html = render.index(store)
    assert "this run recorded no version block at all" in html
    assert RUN in html, "with no version to show, the bundle id carries the link"

    two = _store(tmp_path, versions={"cosmic-settings": {"installed": "1.0~26.04~aaaaaaa"},
                                     "gnome-shell": {"installed": "47~26.04~bbbbbbb"}})
    assert "names 2 packages and does not say which one" in render.index(two)

    missing = _store(tmp_path, build=_build(found_version=""), versions={"cosmic-settings": {"installed": ""}})
    assert "version block reports no installed cosmic-settings" in render.index(missing)


def test_a_version_with_no_commit_tail_says_the_commit_was_never_checked(tmp_path):
    """A version string with no commit-shaped tail is not a build whose commit was verified.

    `1.12.0~1798469446~26.04` is a real Pop!_OS version.  Dropping the tail, or showing a dash, would read as a
    build identified more exactly than it is.
    """
    tailless = "1.12.0~1798469446~26.04"
    html = render.index(_store(tmp_path, build=_build(version=tailless, commit=""), machine=FACTS))
    assert tailless in html
    assert "no commit tail in this version, so the commit was never checked" in html
    assert "commit <code>" not in html, "the row invents no commit"


def test_a_matched_build_still_names_its_commit(tmp_path):
    """The positive case, so the sentence above cannot quietly become the only one rendered."""
    html = render.index(_store(tmp_path, build=_build(), machine=FACTS))
    assert f"commit <code>081599f</code>" in html


# ---------------------------------------------------------------- the machine cell

def test_the_machine_is_named_by_the_model_the_box_reported(tmp_path):
    """"not so much the IP address as the machine type like bonw16 or oryp14".

    Both lab boxes answer `hostname` with `pop-os` (measured 2026-12-30), so the address has been the only thing
    that told them apart, and it names a cable rather than a machine.  Compared inside the cell: the address also
    appears in the build cell's URL, and a whole-page comparison would pass for a reason unrelated to the label.
    """
    html = render.index(_store(tmp_path, build=_build(), machine=FACTS))
    assert "<b>bonw16</b>" in html
    start = html.index("<b>bonw16</b>")
    cell = html[start:html.index("</td>", start)]
    assert BOX in cell, "the address is still on the row, under the model that names the machine"
    assert "Bonobo WS" in cell


def test_a_box_the_hub_asked_later_shows_that_ask_and_says_it_was_not_this_run(tmp_path):
    """A machine fact from a different run is that run's fact.

    Useful - the store's runs predate the ask - and honest only with the date and the caveat attached.
    """
    store = _store(tmp_path)
    store.save_machine(BOX, {"host": BOX, **FACTS, "collected": "2026-12-30T09:00:00+0000"})
    html = render.index(store)
    assert "<b>bonw16</b>" in html
    assert "not by this run" in html and "2026-12-30" in html


def test_a_box_that_was_never_asked_shows_its_address_and_says_so(tmp_path):
    """Never infer a model from an address: there is no table of addresses to machines, and no guess is offered."""
    html = render.index(_store(tmp_path))
    assert f"<code>{BOX}</code>" in html
    assert "model not recorded for this box" in html
    for model in ("bonw16", "oryp14"):
        assert model not in html, f"{model} appeared on a row for a box that never reported it"


def test_the_boxes_page_labels_machines_by_model_and_says_how_to_ask(tmp_path):
    """The page that lists machines should read as machines, and should say how a missing label gets filled in."""
    store = _store(tmp_path, build=_build(), machine=FACTS)
    store.save_machine(BOX, {"host": BOX, **FACTS, "collected": "2026-12-30T09:00:00+0000"})
    html = render.boxes(store)
    assert "<b>bonw16</b>" in html and "Bonobo WS" in html
    assert "python3 -m hub identify" in html, "a missing machine label has a named way to fix it"
    assert "Add a box" in html, "and so does a box the hub has no way into yet"
    assert "/sys/class/dmi/id/product_version" in html, "and the page says where a model comes from"


def test_a_box_with_no_identity_record_is_still_listed_by_address(tmp_path):
    store = _store(tmp_path)
    html = render.boxes(store)
    assert f"<code>{BOX}</code>" in html and "model not recorded" in html


def test_the_box_page_is_titled_by_the_machine_it_is(tmp_path):
    store = _store(tmp_path, build=_build(), machine=FACTS)
    store.save_machine(BOX, {"host": BOX, **FACTS, "collected": "2026-12-30T09:00:00+0000"})
    assert f"bonw16 · {BOX}" in render.box(store, BOX)


# ---------------------------------------------------------------- the machine facts themselves

def test_the_command_asks_for_exactly_the_fields_the_parser_keeps():
    """The command and the field list cannot drift: a field asked for and not parsed is thrown away, and the
    reverse is a key that can never be filled."""
    for key in MACHINE_KEYS:
        assert f'echo "{key}=' in MACHINE_FACTS_COMMAND, f"{key} is a field the hub reads but never asks for"


def test_a_box_that_hides_its_dmi_comes_back_without_a_model():
    """`/sys/class/dmi/id` is root-only on some firmware.  An empty answer is an empty record, not a blank label."""
    assert parse_machine_facts('model=\nproduct=\nvendor=\nhostname=pop-os\nos=Pop!_OS 24.04 LTS noble') \
        == {"hostname": "pop-os", "os": "Pop!_OS 24.04 LTS noble"}
    assert parse_machine_facts("") == {}
    assert parse_machine_facts("ssh: connect to host port 22: Connection refused") == {}


def test_the_two_lab_machines_parse_from_what_they_actually_answer():
    """Verbatim output measured over ssh on 2026-12-30, so the parser is pinned against the real thing."""
    for text, model in (
            ('model=bonw16\nproduct=Bonobo WS\nvendor=System76\nhostname=pop-os\n'
             'os=Pop!_OS 24.04 LTS noble\n', "bonw16"),
            ('model=oryp14\nproduct=Oryx Pro\nvendor=System76\nhostname=pop-os\n'
             'os=Pop!_OS 26.04 LTS resolute\n', "oryp14")):
        assert parse_machine_facts(text)["model"] == model


def test_an_identity_record_is_kept_with_the_time_it_was_asked(tmp_path):
    """An undated machine fact is a claim: lab boxes get replaced, and the hub's label must age visibly."""
    store = Store(pathlib.Path(tmp_path) / "store")
    store.save_machine(BOX, {"host": BOX, **FACTS, "collected": "2026-12-30T09:00:00+0000",
                             "command": MACHINE_FACTS_COMMAND})
    record = store.machine(BOX)
    assert record["model"] == "bonw16" and record["collected"] == "2026-12-30T09:00:00+0000"
    assert store.machine("10.17.99.1") == {}, "a box never asked is an empty record, not a row of blanks"
    assert store.all_machines()[BOX]["model"] == "bonw16"


# ---------------------------------------------------------------- two counts, one cell

def test_a_run_shows_both_of_its_counts_in_one_cell_each_still_labelled(tmp_path):
    """The checklist's count and the harness's count of the same run, in one cell, never merged.

    They were two columns until 2026-12-30; the page read as ten numbers in a row.  Folding the columns is a
    layout change only if both labels survive - a single number would be a claim about a unit nobody chose.
    """
    html = render.index(_store(tmp_path, build=_build(), machine=FACTS))
    assert "checklist items recorded" in html, "the checklist's own count, labelled"
    assert "harness counts:" in html, "the harness's count of its own tests, labelled"
    assert "808 outside this selection" in html, "deselected is a fact about the selection, never a result"


def test_an_item_that_never_got_a_verdict_is_stated_even_though_the_tests_all_passed(tmp_path):
    """The crash-in-the-middle case: a test-level summary of eight passes can hide an unfinished item.

    The manifest's own item entries are where that shows up, so the fixture is a manifest with one item that
    came back `unknown`, which is what a reboot or a crash mid-run leaves behind.
    """
    manifest = json.loads(json.dumps(MANIFEST))
    manifest["tests"][8]["status"] = "unknown"
    manifest["summary"]["passed"] = 8
    store = _store(tmp_path, build=_build(), machine=FACTS, manifest=manifest)
    html = render.index(store)
    assert "9 checklist items in the manifest, 1 without a pass or a fail" in html, html[html.find("<b>9</b>"):]
    assert "not recorded" in html


def test_the_two_counts_say_why_they_do_not_add_up(tmp_path):
    """9 tests, 38 items: normal, and worth one sentence, because a reader who adds them expects a match.

    A checklist item is settled by whatever tests cover it, so the item count is routinely larger than the test
    count - the deployed store's newest run is 38 items from 9 tests.
    """
    manifest = json.loads(json.dumps(MANIFEST))
    manifest["tests"] = [{"id": f"sound.item{number}", "status": "passed", "summary": "measured from machine state",
                          "evidence": []} for number in range(38)]
    store = _store(tmp_path, build=_build(), machine=FACTS, manifest=manifest)
    html = render.index(store)
    assert "38</b> checklist items recorded" in html
    assert "a checklist item can be settled by more than one test" in html


def test_a_run_whose_bundle_never_arrived_still_counts_nothing_and_says_so(tmp_path):
    """The rule the old two-column layout carried, kept after the merge: zeros would be a lie."""
    html = render.index(_store(tmp_path, manifest=None))
    assert "no bundle collected, so no item was counted" in html
    assert "0</span> passed" not in html
