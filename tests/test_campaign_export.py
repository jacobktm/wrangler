"""The campaign export: one comparison table, rendered twice - once as a page, once as markdown.

Acceptance criterion 7 is the pin this whole module is built around: *the markdown export and the campaign page show
identical counts and classes for the same campaign*.  The only honest way to hold that is for both to read
`hub.comparison.table`, so these pins assert the agreement from the outside - numbers pulled out of the rendered page
and out of the rendered markdown - rather than trusting that they were given the same function.

The other pins are the rules each comparison class earns (decision 11.6), because an unchecked box with no sentence is
the failure mode this hub keeps being built to prevent:

* `proven` and `fixed` get `[x]`;
* `regression`, `failing both`, `candidate only`, `baseline only` and `no verdict` get `[ ]` **with their reason**, and
  each reason is different;
* the four absences keep four different sentences;
* hub-added lines land in their own section, labelled as ours;
* a parent line is still decided by its sub-items.

No box, no network: the store is built here, the checklists are the hub's real ones, and the fixture spellings are this
repository's own.
"""
from __future__ import annotations

import json
import pathlib
import re

from hub import campaigns
from hub import render
from hub import vocabulary as words
from hub.store import Store

REPO = pathlib.Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
SUITE = "cosmic-settings"
HOST_A = "10.17.91.235"
HOST_B = "10.17.90.120"
CURRENT_DIGEST = "e384a4b3a81e"

#: Verdicts chosen so every comparison class exists in one campaign.  The coverage ids are real ones from
#: `checklists/cosmic-settings.json`: a fixture that invented ids would test the fixture.
BASELINE = {
    "bluetooth.pairing": "passed",
    "network.disconnect_is_witnessed": "passed", "network.forget_and_join_again": "passed",
    "desktop.panel_autohide_immediate": "failed",
    "desktop.dock_autohide_immediate": "failed",
    "time.twenty_four_hour_everywhere": "passed",
    "added.network_wifi_switch": "passed",
}
CANDIDATE = {
    "bluetooth.pairing": "passed",
    "network.disconnect_is_witnessed": "failed", "network.forget_and_join_again": "passed",
    "desktop.panel_autohide_immediate": "passed",
    "desktop.dock_autohide_immediate": "failed",
    "time.twenty_four_hour_everywhere": "skipped",
    "displays.rearrange_by_dragging": "passed",
    "added.network_wifi_switch": "passed",
}

#: The build each side measured, and the answer this fixture's boxes give when the hub asks what they are running.
#: They match because a manual session is only meant to open on a box that is on the build its side measured;
#: `tests/test_session_build_gate.py` pins what happens when they do not.
BUILD_FOR_SIDE = {"baseline": "1.12.0~1798469446~24.04~081599f", "candidate": "1.12.0~1798900000~24.04~93fdf5e"}


def box_on(side: str) -> dict:
    """The box's own current-build answer, in `worker.session_build`'s shape."""
    return {"command": "apt-cache policy cosmic-settings", "subject": SUITE,
            "installed": BUILD_FOR_SIDE[side], "offered": []}

EXPECTED = {
    words.PROVEN: 2, words.REGRESSION: 1, words.FIXED: 2, words.FAILING_BOTH: 2,
    words.CANDIDATE_ONLY: 1, words.BASELINE_ONLY: 1,
}

#: The checkbox texts, as upstream wrote them.  Lines 11/12 and 13/14 are pairs sharing one coverage id - enabling and
#: disabling the same behaviour - so each of those ids settles two lines, which is what the counts above record.
LINES = {
    "proven": "Bluetooth device connects.",
    "regression": "Able to disconnect from and connect to a network.",
    "fixed": 'Enable tiling. "Automatically hide panel" takes effect immediately.',
    "failing both": 'Enable tiling. "Automatically hide dock" takes effect immediately.',
    "candidate only": "Plug in a second display. Displays can be rearranged via dragging.",
    "baseline only": "Toggling 24-hour time takes effect in Settings preview, on top panel, and on the lock screen.",
    "added": "Able to turn the Wi-Fi radio off and back on.",
}


def build_store(tmp_path: pathlib.Path) -> Store:
    """A campaign with a baseline run, a candidate run, and one evidence folder per recorded id."""
    store = Store(pathlib.Path(tmp_path) / "store")
    campaign = campaigns.new_campaign(store, repo="pop-os/cosmic-settings", branch="pr-2378", suite=SUITE)
    for side, host, run_id, verdicts, started in (
            ("baseline", HOST_A, "20261230T211807Z-baseaaaa", BASELINE, "2026-12-30T21:18:07+0000"),
            ("candidate", HOST_B, "20261231T090000Z-candbbbb", CANDIDATE, "2026-12-31T09:00:00+0000")):
        version = BUILD_FOR_SIDE[side]
        store.save_run(host, run_id, {
            "host": host, "run_id": run_id, "suite": SUITE, "started": started, "run_status": "finished",
            "build": {"side": side, "verdict": "matched",
                      "found": {SUITE: {"installed": version}}},
            "checklist": {"digest": CURRENT_DIGEST, "suites": {SUITE: {"items": 40, "added": 4}}},
        })
        bundle = store.run_dir(host, run_id) / "bundle"
        for name in verdicts:
            (bundle / "items" / name).mkdir(parents=True, exist_ok=True)
            (bundle / "items" / name / "run.log").write_text("witness said so\n", encoding="utf-8")
        (bundle / "manifest.json").write_text(json.dumps(
            {"created": started, "status": "finished",
             "tests": [{"id": name, "status": status} for name, status in verdicts.items()]}), encoding="utf-8")
        store.save_machine(host, {"host": host, "model": "bonw16" if host == HOST_A else "oryp14",
                                  "product": "", "vendor": "System76", "hostname": "lab", "os": "Pop!_OS",
                                  "collected": started})
    campaigns.choose_baseline(store, campaign["id"], host=HOST_A, run_id="20261230T211807Z-baseaaaa",
                              current_digest=CURRENT_DIGEST)
    campaigns.add_candidate(store, campaign["id"], host=HOST_B, run_id="20261231T090000Z-candbbbb")
    return store


def answer(store) -> dict:
    from hub import checklist

    return campaigns.campaign_comparison(store, campaigns.campaign_id("pop-os/cosmic-settings", "pr-2378"),
                                         checklist.load_manifest(CHECKLISTS, SUITE))


def markdown(store) -> str:
    return render.campaign_export_markdown(store, campaigns.campaign_id("pop-os/cosmic-settings", "pr-2378"),
                                           CHECKLISTS)


def marked_lines(text: str) -> dict[str, str]:
    """`{checkbox text: mark}` for every checkbox line in the export, upstream's and ours.

    A marked line is `- [x] <upstream text>  — <sentences> · <links>`, so the text is what comes before the first
    marker or the first link, whichever arrives first.
    """
    out = {}
    for line in text.splitlines():
        match = re.match(r"^- \[( |x)\] (.*)$", line)
        if not match:
            continue
        text_part = match.group(2).split("  —")[0].split(" · ")[0].strip()
        out[text_part] = match.group(1)
    return out


def export_counts(text: str) -> dict[str, int]:
    """The counts the export states in its own header, as data."""
    line = next(line for line in text.splitlines() if line.startswith("Result:"))
    found = dict((word, int(number)) for number, word in
                 re.findall(r"(\d+) (proven|regression\(s\)|fixed|failing both|candidate only|baseline only|"
                            r"no verdict)", line))
    return {"proven": found["proven"], "regression": found["regression(s)"], "fixed": found["fixed"],
            "failing both": found["failing both"], "candidate only": found["candidate only"],
            "baseline only": found["baseline only"], "no verdict": found["no verdict"]}


def page_counts(html: str) -> dict[str, int]:
    """The same counts as the campaign page renders them - which is the whole point of the pin below."""
    return {term: int(number) for term, number in
            re.findall(r'<span class="badge [^"]+">([^<]+)</span> <b class=mono>(\d+)</b>', html)}


def test_every_comparison_class_is_present_and_counted_once(tmp_path):
    """The fixture is only useful if it really produced one of each class."""
    result = answer(build_store(tmp_path))
    counts = result["headline"]["counts"]
    for cls, expected in EXPECTED.items():
        assert counts[cls] == expected, (cls, counts)
    assert counts[words.NO_VERDICT] == 40 - sum(EXPECTED.values()), counts


def test_the_export_and_the_campaign_page_state_identical_counts(tmp_path):
    """Acceptance criterion 7, read off what each surface actually prints.

    Parsed from the rendered markdown header and the rendered page's counts line, because a pin that called the same
    function twice would prove only that a function returns the same value twice.
    """
    store = build_store(tmp_path)
    ident = campaigns.campaign_id("pop-os/cosmic-settings", "pr-2378")
    from hub import checklist

    text = markdown(store)
    html = render.campaign_page(store, ident, checklists=CHECKLISTS)
    assert page_counts(html) == export_counts(text), (page_counts(html), export_counts(text))
    assert export_counts(text)["regression"] == 1
    # And they are the same numbers the table was built from, not two agreeing mistakes.
    assert export_counts(text) == answer(store)["headline"]["counts"]


def test_each_class_earns_its_own_mark_and_its_own_sentence(tmp_path):
    """Nothing is a silently unchecked box, and no class borrows another class's sentence."""
    text = markdown(build_store(tmp_path))
    marks = marked_lines(text)
    assert marks[LINES["proven"]] == "x", "proven: passed on both sides"
    assert marks[LINES["fixed"]] == "x", \
        "fixed: failed on the baseline and passing on the candidate is still a working candidate"
    # The checklist itself, not the header's summary of it: the header names the same lines, and a pin that matched
    # there would pass on a document whose boxes said nothing.
    boxes = [line for line in text.splitlines() if line.startswith("- [")]

    def box(which):
        return next(line for line in boxes if LINES[which] in line)

    regression = box("regression")
    assert "[ ]" in regression and "REGRESSION" in regression, regression
    both = box("failing both")
    assert "[ ]" in both and "not this change" in both, both
    candidate_only = box("candidate only")
    assert "[ ]" in candidate_only and "only the candidate side" in candidate_only, candidate_only
    baseline_only = box("baseline only")
    assert "[ ]" in baseline_only and "only the baseline side" in baseline_only, baseline_only
    assert "passed on both sides" not in box("proven"), \
        "a proven line owes no sentence; the mark and the class say it"


def test_an_absence_is_never_a_bare_unchecked_box(tmp_path):
    """Every unchecked line says which kind of absence it is - no test, manual, needs a stand-in, or deselected.

    A line that reached `[ ]` without a sentence is the shape a reviewer misreads as a failure of the software rather
    than a gap in this lab, so this pin checks the shape first and then the words themselves.
    """
    text = markdown(build_store(tmp_path))
    bare = [line for line in text.splitlines()
            if line.startswith("- [ ]") and "—" not in line and "---" not in line]
    assert not bare, f"unchecked lines with no sentence: {bare[:3]}"
    for sentence in ("a check a person makes by hand",
                     "this lab cannot provide what this check needs",
                     "neither run selected it"):
        assert sentence in text, sentence


def test_a_hand_checked_line_exports_checked_and_links_the_sessions_behind_it(tmp_path):
    """Acceptance criterion 4 in the document a reviewer pastes into a pull request.

    "A manual checkbox completed in a session on both sides exports as checked and proven" - so the mark has to be
    `[x]`, the sentence has to say a person made it rather than a test, and each of the two sessions has to be one
    click away.  The line is upstream's own touchpad checkbox, the join key is the checklist's own, and both runs are
    the ones this fixture already measured: the only thing added here is a person checking the box on each side.
    """
    from hub import checklist
    from hub import manual as sessions

    store = build_store(tmp_path)
    ident = campaigns.campaign_id("pop-os/cosmic-settings", "pr-2378")
    manifest = checklist.load_manifest(CHECKLISTS, SUITE)
    for side in ("baseline", "candidate"):
        opened = sessions.start(store, campaign_ident=ident, side=side, manifest=manifest,
                                live_build=box_on(side))
        assert opened["ok"], opened
        sessions.record(store, opened["session"]["id"], {"verdict:touchpad.click_behaviour": words.PASSED})
        assert sessions.seal(store, opened["session"]["id"])["ok"]

    text = markdown(store)
    boxes = [line for line in text.splitlines() if line.startswith("- [")]
    line = next(row for row in boxes if "All click behavior settings work as expected." in row)
    assert "[x]" in line, f"completed on both sides, so the box is checked: {line}"
    assert "recorded by hand on both sides" in line, line
    assert line.count("/sessions/manual-") == 2, f"both sessions are linked, not mentioned: {line}"


def test_the_four_absences_each_have_their_own_sentence_and_no_absence_lacks_one():
    """The absence sentences are a closed set, one per vocabulary absence.

    `cosmic-settings` has no line whose reason is `no test yet`, so the pin over the table is the one that holds all
    four rather than pretending this checklist produced them.
    """
    from hub import campaign_export

    assert set(campaign_export.ABSENCE_SENTENCE) == set(words.ABSENCE_REASONS), \
        "an absence reason with no sentence becomes a silently unchecked box"
    assert len(set(campaign_export.ABSENCE_SENTENCE.values())) == len(words.ABSENCE_REASONS), \
        "two absences sharing a sentence is the sixteen-spellings defect arriving from the other direction"


def test_both_sides_are_named_by_package_version_commit_and_box(tmp_path):
    """Section 5.6: baseline and candidate versions, box models, branch and date, stated at the top."""
    text = markdown(build_store(tmp_path))
    head = "\n".join(text.splitlines()[:30])
    assert "081599f" in head and "93fdf5e" in head, "the commit tails are what name a build"
    assert "bonw16" in head and "oryp14" in head, "which machine each side was measured on"
    assert "pr-2378" in head, "the branch, as provenance and not as a build name"
    assert "| baseline (A) |" in head and "| candidate (B) |" in head


def test_hub_added_lines_export_in_their_own_section_marked_as_ours(tmp_path):
    """A reviewer must never read one of our claims as a box the vendor wrote."""
    text = markdown(build_store(tmp_path))
    assert "## Additions this project makes" in text
    ours, added = text.split("## Additions this project makes", 1)
    assert LINES["added"] not in ours, "our line does not appear among upstream's"
    assert LINES["added"] in added
    assert "not upstream" in added


def test_a_run_that_failed_to_collect_is_stated_in_the_export(tmp_path):
    """Section 5.3: a failed collection is a campaign event, and an export that hides it would overstate the pair."""
    store = build_store(tmp_path)
    ident = campaigns.campaign_id("pop-os/cosmic-settings", "pr-2378")
    campaigns.record_failure(store, ident, host=HOST_A, reason="the box never reported a bundle")
    text = markdown(store)
    assert "Runs that failed to collect" in text
    assert "the box never reported a bundle" in text


def test_a_parent_line_is_still_decided_by_its_sub_items(tmp_path):
    """The system76-power checklist nests; the campaign export keeps that rule rather than flattening it."""
    from hub import checklist
    from hub import comparison

    manifest = checklist.load_manifest(CHECKLISTS, "system76-power")
    rows = comparison.table(manifest, {}, {})
    parents = [row for row in rows if row.get("children")]
    assert parents, "this checklist has parent lines, or the rule has nothing to be true of"
    for row in parents:
        assert row["comparison"] == words.NO_VERDICT
        # Issue #3 changed this sentence from "0 of N sub-items proven" to one that counts answers and names the
        # classes, because the old wording made an answered child look unproven.  A parent whose every child is a
        # `no verdict` is the case where the two wordings agree, so the shape is pinned rather than the old text.
        assert re.fullmatch(r"0 of \d+ sub-items answered \(\d+ no verdict\)", str(row["reason"])), row["reason"]
