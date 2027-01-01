"""Two marked checklists, two claims: a campaign's pair export, and one bundle's own export.

The hub writes the upstream checklist out twice, marked in two different ways, and these pins hold the two apart.

**The campaign's pair export** (`hub.campaign_export`, served at `/campaigns/<id>/checklist.md`) is the release
claim.  A box is checked because the pair rule settled it - `proven` or `fixed` - and every other line is left
unchecked with its reason beside it, because a release call is made of two runs that each proved which build they
were on.  The campaign page renders the same rows, so the export cannot check something the page does not call
proven.  `TestTheMarkingRule`, `TestUpstreamStructureSurvives`, `TestABuildIsItsVersion`, `TestTheEvidenceLinks`
and `TestTheHubSurface` are pins over that artifact.

**One bundle's own export** (`hub.qareport.run_export`, served at `/run/<box>/<id>/checklist.md`) is the weaker
claim: a box is checked because *this run* recorded a passing verdict for it, on one build, and the document says so
above the marks.  `TestThePerBundleExport` holds that, including the half that keeps it weak: a line this bundle
passed stays unchecked in the pair export.

Issue #1 section 8 retired QA exports as a page - "QA exports `/export`" became "export action on a campaign" - and
`qareport.export`, `qareport.decide`, `qareport.summary`, `qareport.line_state`, `qareport.side_label`,
`qareport.campaign_side_facts` and `hub.campaigns`'s derived suite-pairing went with it.  The pins that used to hold
that artifact have been moved onto the machinery that makes the same claims now, at the same strength.  Where
`tests/test_campaign_export.py` already pins a claim, the copy here is gone and a comment says where it lives.

Every store here is synthetic and lives in a temp directory; the checklists are the hub's real ones, so an id that
never joined a line shows up as a gap instead of passing a fixture that invented it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from hub import builds, campaign_export, campaigns, checklist, checklist_doc, qareport, render
from hub import vocabulary as words
from hub.store import Store

REPO = Path(__file__).resolve().parents[1]
CHECKLISTS = REPO / "checklists"
SUITE = "cosmic-settings"
POWER = "system76-power"

#: The campaign the pair export is opened for, and the staging branch the two runs declare they were built from.
#: The branch is provenance: it names where a build was expected, never which bytes it was.
REPO_NAME = "pop-os/cosmic-settings"
BRANCH = "testing-cosmic-settings-pr2378"

HOST_A, HOST_B = "10.17.91.235", "10.17.90.120"
RUN_A, RUN_B = "20261229T170000Z-aaaaaa", "20261229T175933Z-5f1883"
HOST_OF = {RUN_A: HOST_A, RUN_B: HOST_B}

#: Two builds, spelled as Pop!_OS spells them, commit tail last.  The tail is what the export must show.
BASELINE = "1.12.0~1798041764~26.04~93fdf5e"
CANDIDATE = "1.12.0~1798469446~26.04~081599f"
POWER_BASELINE = "1.2.8~1797592678~26.04~03dd74e"
POWER_CANDIDATE = "1.2.8~1798100000~26.04~1111111"

#: The hub's own address, passed to the export so a reviewer's links resolve somewhere they can click.
BASE = "http://10.17.89.81:8080"

#: The checklist revision these runs were measured against - read from the hub's tree, never typed in, so a run
#: that answered a different document would be refused rather than compared.
CHECKLIST_DIGEST = checklist.digest(CHECKLISTS)


# --- fixtures --------------------------------------------------------------------------------------------

def make_store(tmp_path: Path, verdicts: dict[str, tuple[str | None, str | None]], *,
               suite: str = SUITE, build_verdict: str = "matched",
               baseline: str = BASELINE, candidate: str = CANDIDATE) -> Store:
    """One measured run per side, each on its own box, carrying these verdicts.

    `verdicts` maps a bundle id to its verdict on the baseline and on the candidate.  `None` means that run never
    recorded the item at all - a different absence from `unknown`, which means the harness measured and could not
    tell.  `build_verdict` is what the run's own `apt-cache policy` answer produced: anything but `matched` means the
    run never proved which build it was taken on.  The old fixture also wrote the A/B declaration into the hub's
    settings; that went with the store-wide export, which labelled its sides from settings, and a campaign names its
    sides now.  Only `resources.base_url` is left, because the run page's export asks for it.
    """
    store = Store(tmp_path / "store")
    for side, host, run_id, version, started in (("baseline", HOST_A, RUN_A, baseline, "2026-12-29T17:00:00+0000"),
                                                 ("candidate", HOST_B, RUN_B, candidate,
                                                  "2026-12-29T18:00:00+0000")):
        store.save_run(host, run_id, {
            "host": host, "run_id": run_id, "suite": suite, "selection": "-k 'the whole checklist'",
            "run_status": "passed", "started": started,
            "checklist": {"digest": CHECKLIST_DIGEST},
            "build": {"side": side, "verdict": build_verdict, "subject": suite,
                      "expected": {"version": version, "branch": BRANCH},
                      "found": {suite: {"installed": version, "commit": version.split("~")[-1]}}},
        })
        index = 0 if side == "baseline" else 1
        bundle = store.run_dir(host, run_id) / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps({
            "created": started,
            "tests": [{"id": name, "status": pair[index], "summary": ""}
                      for name, pair in verdicts.items() if pair[index]]}), encoding="utf-8")
        store.save_machine(host, {"host": host, "model": "bonw16" if host == HOST_A else "oryp14",
                                  "product": "", "vendor": "System76", "hostname": "lab", "os": "Pop!_OS",
                                  "collected": started})
    store.save_config({"resources": {"base_url": BASE}})
    return store


def pair_campaign(store: Store, *, suite: str = SUITE, repo: str = REPO_NAME, branch: str = BRANCH) -> str:
    """Open the campaign these runs belong to and choose the pair, the way `/campaigns/<id>` does.

    The choice goes through `campaigns.choose_baseline` and `campaigns.add_candidate` rather than a hand-written
    record, because the export is only as honest as the record layer that decided which two runs it is about.
    """
    record = campaigns.new_campaign(store, repo=repo, branch=branch, suite=suite)
    chosen = campaigns.choose_baseline(store, record["id"], host=HOST_A, run_id=RUN_A,
                                       current_digest=CHECKLIST_DIGEST)
    assert chosen.get("ok"), chosen
    added = campaigns.add_candidate(store, record["id"], host=HOST_B, run_id=RUN_B)
    assert added.get("ok"), added
    return record["id"]


def pair(store: Store, campaign_ident: str, *, suite: str = SUITE) -> dict:
    """The campaign's answer: the one comparison table both the page and the export are made of."""
    return campaigns.campaign_comparison(store, campaign_ident, committed_manifest(suite))


def pair_export(store: Store, campaign_ident: str, *, base: str = BASE) -> str:
    """The campaign's markdown, through the render seam the route uses, so the pins read what a reviewer gets."""
    document = render.campaign_export_markdown(store, campaign_ident, CHECKLISTS, base=base)
    assert document is not None, "the campaign and its checklist are here, so there is no reason for no export"
    return document


def pair_fixture(tmp_path: Path, verdicts: dict[str, tuple[str | None, str | None]], *,
                 suite: str = SUITE, **kwargs) -> tuple[Store, str]:
    """A store and its campaign in one call, since a pair export means nothing without both."""
    store = make_store(tmp_path, verdicts, suite=suite, **kwargs)
    return store, pair_campaign(store, suite=suite,
                                repo=REPO_NAME if suite == SUITE else "pop-os/system76-power",
                                branch=BRANCH if suite == SUITE else "pr-99")


def committed_manifest(suite: str = SUITE) -> dict:
    """The manifest the hub actually serves - because a pin about an export should read the real checklist."""
    return json.loads((CHECKLISTS / f"{suite}.json").read_text(encoding="utf-8"))


def boxes(document: str) -> list[str]:
    """Every checkbox line of an export, upstream's and ours, in document order."""
    return [line for line in document.splitlines() if line.lstrip().startswith("- [")]


def box(document: str, needle: str) -> str:
    """The one checkbox line that names `needle`.

    Exactly one is part of the claim: an export that printed that line twice, or not at all, has stopped being the
    contract.  `cosmic-settings` has no two lines sharing a text, which is what makes a line matchable to a row.
    """
    found = [line for line in boxes(document) if needle in line]
    assert len(found) == 1, [line[:120] for line in found]
    return found[0]


def result_line(document: str) -> str:
    """The header's `Result:` line, whole, so a pin can quote the sentence the export chose."""
    return next(line for line in document.splitlines() if line.startswith("Result:"))


def checkbox_texts(part: str) -> list[str]:
    """The upstream text of every box line in a section, with the export's own suffix cut off.

    A mark's sentence and its links follow the text behind `  — ` and ` · `, and no upstream line contains either.
    Both separators have to be cut: a line the pair rule settled with two tests owes no sentence at all, so cutting
    only at `  — ` would sweep its evidence links into the text and fail the fidelity check on exactly the line that
    earned its mark.
    """
    out = []
    for line in part.splitlines():
        match = re.match(r"^- \[( |x)\] (.*)$", line)
        if match:
            out.append(match.group(2).split("  —")[0].split(" · ")[0].strip())
    return out


def result_counts(document: str) -> dict[str, int]:
    """The header's counts as data.

    The *agreement* between these numbers and the campaign page's is pinned once, in
    `tests/test_campaign_export.py::test_the_export_and_the_campaign_page_state_identical_counts`.  This helper
    exists here so the pins below can do arithmetic on which classes are answers and which are absences.
    """
    line = result_line(document)
    found = dict((label, int(number)) for number, label in re.findall(
        r"(\d+) (proven|regression\(s\)|fixed|failing both|candidate only|baseline only|no verdict)", line))
    return {"proven": found["proven"], "regression": found["regression(s)"], "fixed": found["fixed"],
            "failing both": found["failing both"], "candidate only": found["candidate only"],
            "baseline only": found["baseline only"], "no verdict": found["no verdict"]}


def answer_counts(answer: dict) -> dict[str, int]:
    """The counts the table itself produced, which are what the header is required to repeat."""
    return dict(answer["headline"]["counts"])


# --- the marking rule, one pin per branch ----------------------------------------------------------------

class TestTheMarkingRule:
    """The pair rule as the release document applies it, branch by branch.

    These used to be pins over `qareport.export` and the copy of the pair words it kept.  That copy is gone: the marks
    come from `hub.vocabulary.compare` through `hub.comparison.table`, and `hub.campaign_export` renders them.  The
    class is kept because the rule is still the same rule; only the machinery under it moved.

    Four of the old pins are not repeated here, because `tests/test_campaign_export.py` already pins them in the same
    words on the same artifact, and a claim pinned twice is a claim that can rot twice:

    * `proven` and `fixed` get `[x]`, and `regression`, `failing both`, `candidate only` and `baseline only` stay
      unchecked with their own sentence - `test_each_class_earns_its_own_mark_and_its_own_sentence`;
    * a verdict on one side only proves nothing about the pair - same pin, the `candidate only` and `baseline only`
      boxes;
    * an unchecked line is never a bare box, and the four absences keep four sentences -
      `test_an_absence_is_never_a_bare_unchecked_box` and
      `test_the_four_absences_each_have_their_own_sentence_and_no_absence_lacks_one`;
    * a checkbox settled by hand on both sides exports as checked and links both sessions -
      `test_a_hand_checked_line_exports_checked_and_links_the_sessions_behind_it`.

    Two more old pins are gone because no product code makes their claim any more.  "A manual verdict is evidence that
    proves no build, so its box stays empty" was retired by section 5.4: a manual session belongs to a campaign side,
    its verdicts carry the same build attribution as a test's, and such a line can be `proven` - pinned in
    `tests/test_campaign_export.py::test_a_hand_checked_line_exports_checked_and_links_the_sessions_behind_it`, with
    the older entries that never had attribution pinned as history that says what it cannot prove, in
    `tests/test_hub_render.py::TestTheRestOfTheHub`.  And "a run that never proved its build is counted as unverified,
    not hidden" now belongs to the record layer, which refuses such a run as a side of a pair -
    `tests/test_hub_campaigns_record.py::test_a_run_that_never_proved_its_build_cannot_be_a_side_of_a_pair` - with its
    export half pinned below in `TestABuildIsItsVersion`.

    Three more moved sideways rather than away: a line no test covers, coverage that only *observed* an area, and a
    line a person decided stays manual.  Their words are the per-bundle document's words now, so they are pinned in
    `TestThePerBundleExport`; the campaign-shaped half of the first and third is in the absence sentences
    `tests/test_campaign_export.py` holds.
    """

    def test_only_the_lines_the_pair_rule_settled_are_checked(self, tmp_path):
        """Every row of the table, in both directions: checked if and only if the class is an answer.

        This is the whole rule at once, and it is the claim the retired store-wide export pinned line by line.  A
        `no verdict`, `candidate only` or `failing both` line that reached `[x]` would be a release claim the pair
        never made, and a `proven` line left empty would be a fix hidden from the reviewer.
        """
        store, ident = pair_fixture(tmp_path, {
            "bluetooth.pairing": ("passed", "passed"),
            "desktop.panel_autohide_immediate": ("failed", "passed"),
            "network.disconnect_is_witnessed": ("passed", "failed"),
            "displays.rearrange_by_dragging": (None, "passed"),
        })
        document, answer = pair_export(store, ident), pair(store, ident)
        checked = [line for line in boxes(document) if line.lstrip().startswith("- [x]")]
        assert checked, "an export with nothing checked has proved nothing about the marks"
        for row in answer["rows"]:
            line = box(document, str(row["checkbox"]))
            is_answer = str(row["comparison"]) in (words.PROVEN, words.FIXED)
            assert line.lstrip().startswith("- [x]") == is_answer, (row["n"], row["comparison"], line[:140])

    def test_a_regression_is_named_at_the_top_of_the_document_as_well_as_on_its_line(self, tmp_path):
        """The line a reviewer opens the document for is stated twice: in the header, and where it belongs."""
        store, ident = pair_fixture(tmp_path, {"network.disconnect_is_witnessed": ("passed", "failed")})
        document = pair_export(store, ident)
        head, body = document.split("# Testing", 1)
        assert "**Regressions** - passed on the baseline, failed on the candidate:" in head, head[:900]
        assert "- line 1: Able to disconnect from and connect to a network." in head, head[:900]
        line = box(document, "Able to disconnect from and connect to a network.")
        assert line.lstrip().startswith("- [ ]"), line[:140]
        assert "**REGRESSION**: passed on the baseline, failed on the candidate" in line, line[:200]

    def test_an_unsettled_verdict_is_a_gap_and_never_a_regression(self, tmp_path):
        """`unknown` settled nothing, so the pair has no answer - and a tooling gap never becomes a product finding.

        A `skipped` side is the other unsettled case and is pinned in `tests/test_campaign_export.py`, whose
        fixture makes a skipped line `baseline only`.  `error` is listed here because the harness's own word is not
        the site's: `hub.vocabulary.verdict_of` folds it into `unknown`, and the export must print the folded word
        rather than the harness's.  The header's `**Regressions**` section exists only when the pair rule found one,
        which is why its absence here is the claim and not a silence about nothing.
        """
        for status in ("unknown", "error"):
            store, ident = pair_fixture(tmp_path / status, {"system.hostname_changes": ("passed", status)})
            document = pair_export(store, ident)
            line = box(document, "Changing hostname works (check terminal prompt).")
            assert line.lstrip().startswith("- [ ]"), (status, line[:140])
            assert "baseline passed, candidate unknown" in line, (status, line[:220])
            assert "REGRESSION" not in line and "**Regressions**" not in document, (status, document[:600])
            assert answer_counts(pair(store, ident))[words.REGRESSION] == 0, status

    def test_a_line_whose_test_joined_it_is_proven_and_stops_reading_as_a_gap(self, tmp_path):
        """Coverage is read from the committed manifest, so the export moves when a test joins a line.

        Item 1 - "Able to disconnect from and connect to a network." - sat in `join_gaps` for a year with a parking
        note.  `tests/cosmic-settings/test_network_disconnect_rejoin.py` joins it by quotation, and this is the
        export half of that: the line's two ids are the join, both sides passing makes it `proven`, and the old
        excuse about nobody having written a test is gone from its line.
        """
        both = {"network.disconnect_is_witnessed": ("passed", "passed"),
                "network.forget_and_join_again": ("passed", "passed")}
        store, ident = pair_fixture(tmp_path, both)
        row = next(item for item in pair(store, ident)["rows"]
                   if item["checkbox"] == "Able to disconnect from and connect to a network.")
        assert set(row["coverage"]) == set(both), row["coverage"]
        line = box(pair_export(store, ident), str(row["checkbox"]))
        assert line.lstrip().startswith("- [x]"), line[:140]
        assert "no test in this project covers this line yet" not in line, line[:220]
        assert f"/checklist/{SUITE}/{row['n']}" in line, line[:220]

    def test_the_header_counts_answers_and_keeps_upstream_lines_apart_from_ours(self, tmp_path):
        """An absence never counts as an answer, and the 36 lines upstream wrote are never ours to claim.

        The retired export had `qareport.summary` for this, and it counted the same four settled classes.  Here the
        claim is read back out of the sentence the export prints, because a count that agreed with the table but was
        phrased as a pass would still mislead the person pasting the file into a pull request.
        """
        store, ident = pair_fixture(tmp_path, {
            "bluetooth.pairing": ("passed", "passed"),
            "desktop.panel_autohide_immediate": ("failed", "passed"),
            "desktop.dock_autohide_immediate": ("failed", "failed"),
            "network.disconnect_is_witnessed": ("passed", "failed"),
            "displays.rearrange_by_dragging": (None, "passed"),
            "time.twenty_four_hour_everywhere": ("passed", "skipped"),
        })
        document = pair_export(store, ident)
        counts = result_counts(document)
        answers = counts["proven"] + counts["regression"] + counts["fixed"] + counts["failing both"]
        absences = counts["candidate only"] + counts["baseline only"] + counts["no verdict"]
        assert answers == 6 and absences == 34 and answers + absences == 40, counts
        line = result_line(document)
        assert f"{answers} of {answers + absences} claims this checklist makes have a comparison that is an answer" \
            in line, line
        assert f"- of {answers + absences} claims this checklist makes (36 upstream, 4 this project added)" in line, line
        assert "sub-item line(s) under a heading are not counted here" not in line, \
            "this checklist has no nesting, so the export must not invent a sentence about sub-items"
        assert answer_counts(pair(store, ident))[words.NO_VERDICT] == counts["no verdict"], line


# --- upstream's structure, kept --------------------------------------------------------------------------

class TestUpstreamStructureSurvives:
    """The export *is* the contract, so the contract has to come back out unchanged but for its marks.

    These pins were written against the store-wide export and the shape it shared with it; `hub.campaign_export`
    and `hub.qareport._marked_documents` still share that shape through `hub.checklist_doc.reemit`, so the pins
    moved rather than went.  What is not repeated here is the additions section - `tests/test_campaign_export.py`
    pins that our lines land in their own section, marked as ours.
    """

    def test_an_export_with_nothing_recorded_checks_no_box_and_counts_zero(self, tmp_path):
        """Zero evidence still makes an honest document: 40 empty boxes and a header that says none are answers.

        This is the state the hub is in today for most of the checklist, and the state most likely to be misread as
        "the build failed".  That every empty box carries a sentence is pinned once, in
        `tests/test_campaign_export.py::test_an_absence_is_never_a_bare_unchecked_box`; what is pinned here is the
        other half - nothing is checked, and the totals stay at zero instead of reading as a clean pair.
        """
        store, ident = pair_fixture(tmp_path, {})
        document = pair_export(store, ident)
        assert "- [x]" not in document, "an export with no evidence has no right to check a box"
        assert len(boxes(document)) == 40, len(boxes(document))
        counts = result_counts(document)
        assert all(count == 0 for key, count in counts.items() if key != "no verdict"), counts
        assert counts["no verdict"] == 40, counts
        assert "(36 upstream, 4 this project added)" in result_line(document), result_line(document)

    def test_headings_and_subsections_survive_into_the_export(self, tmp_path):
        """`### Desktop` and `#### Dock` are how a reader finds a line again; flattening them loses the map."""
        document = pair_export(*pair_fixture(tmp_path, {}))
        for heading in ("## Checklist", "### Network & Wireless", "#### Wi-Fi", "#### Bluetooth", "#### Wallpaper",
                        "#### Appearance", "#### Panel", "#### Dock", "### Displays", "### Sound",
                        "### Power & Battery", "### Input Devices", "#### Touchpad", "### Applications",
                        "#### Default Applications", "#### X11 Applications Compatibility", "### Time & Language",
                        "### System & Accounts", "#### About"):
            assert heading in document, heading

    def test_the_checkboxes_are_upstream_words_in_upstream_order(self, tmp_path):
        """Word for word, number for number - the fidelity claim of the whole export, checked on the export.

        The check is done separately on upstream's part and on the section this project added: splicing our four
        lines into upstream's document would break this, and so would losing one of theirs.
        """
        document = pair_export(*pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")}))
        _upstream_document, upstream = checklist_doc.load(SUITE, REPO)
        _additions_document, ours = checklist_doc.load_additions(SUITE, REPO)
        body = document.split("# Testing", 1)[1]
        upstream_part, added_part = body.split("## Additions this project makes", 1)
        marks_out = checkbox_texts(upstream_part)
        assert len(marks_out) == len(upstream), (len(marks_out), len(upstream))
        assert marks_out == [item.text for item in upstream]
        assert checkbox_texts(added_part) == [item.text for item in ours]

    def test_nesting_survives(self, tmp_path):
        """system76-power indents 13 claims under each switchable-graphics parent; the export keeps the indent."""
        store, ident = pair_fixture(tmp_path, {}, suite=POWER, baseline=POWER_BASELINE, candidate=POWER_CANDIDATE)
        body = pair_export(store, ident, base="").split("# Testing", 1)[1]
        nested = [line for line in body.splitlines() if line.startswith("    - [ ] ")]
        assert len(nested) == 27, len(nested)
        assert all("Switching from" in line or "graphics" in line for line in nested), nested[:3]

    def test_a_parent_line_is_marked_from_its_sub_items_and_names_that_as_its_rule(self, tmp_path):
        """Upstream made a heading a checkbox too; no test settles a heading, so its children decide it.

        The comparison table's half of this rule - a parent row carries its children and says how many are proven -
        is pinned in `tests/test_campaign_export.py::test_a_parent_line_is_still_decided_by_its_sub_items`.  Pinned
        here is the export's own answer, the three-part mark the document renders from, and the label that tells a
        reader this box was not earned by a test.
        """
        manifest = committed_manifest(POWER)
        parents = [item for item in manifest["items"] if item["checkbox"] == "Laptop with switchable graphics:"]
        assert len(parents) == 2, [item["section"] for item in parents]
        verdicts = {item["items"][0]: ("passed", "passed") for item in manifest["items"]
                    if item["depth"] == 1 and item["items"]}
        store, ident = pair_fixture(tmp_path, verdicts, suite=POWER, baseline=POWER_BASELINE,
                                    candidate=POWER_CANDIDATE)
        states = campaign_export.states(pair(store, ident, suite=POWER))
        for parent in parents:
            mark, note, rule = states[int(parent["n"])]
            assert (mark, rule) == ("x", "a parent line, decided by its sub-items"), states[parent["n"]]
            assert re.fullmatch(r"\d+ of \d+ sub-items proven", note), note
        document = pair_export(store, ident, base="")
        checked = [line for line in boxes(document) if line.startswith("- [x] Laptop with switchable graphics:")]
        assert len(checked) == 2 and all("*a parent line, decided by its sub-items*" in line for line in checked), \
            [line[:120] for line in checked]

    def test_a_parent_line_is_checked_only_when_every_sub_item_is(self, tmp_path):
        """All sub-items proven is the only road to a heading's box, and partial proof is counted in words."""
        manifest = committed_manifest(POWER)
        children = [item for item in manifest["items"] if item["depth"] == 1 and item["section"] == "CLI"]
        assert len(children) == 14, len(children)
        parent_n = int(next(item["n"] for item in manifest["items"]
                            if item["checkbox"] == "Laptop with switchable graphics:" and item["section"] == "CLI"))
        verdicts = {item["items"][0]: ("passed", "passed") for item in children}
        store, ident = pair_fixture(tmp_path, verdicts, suite=POWER, baseline=POWER_BASELINE,
                                    candidate=POWER_CANDIDATE)
        states = campaign_export.states(pair(store, ident, suite=POWER))
        assert states[parent_n] == ("x", f"{len(children)} of {len(children)} sub-items proven",
                                    "a parent line, decided by its sub-items"), states[parent_n]

        broken = dict(verdicts)
        broken[children[0]["items"][0]] = ("passed", "failed")
        store, ident = pair_fixture(tmp_path / "broken", broken, suite=POWER, baseline=POWER_BASELINE,
                                    candidate=POWER_CANDIDATE)
        states = campaign_export.states(pair(store, ident, suite=POWER))
        assert states[parent_n][0] == " ", states[parent_n]
        # Issue #3: a heading whose children are all answered but one regressed used to read "13 of 14 sub-items
        # proven", which left the regression out of the sentence entirely.  The count is of answers and the classes
        # are named, so the document says what the heading's unchecked box means.
        assert states[parent_n][1] == f"{len(children)} of {len(children)} sub-items answered " \
                                      f"(1 regression, {len(children) - 1} proven)", states[parent_n]
        assert states[int(children[0]["n"])][0] == " ", states[int(children[0]["n"])]

    def test_two_upstream_lines_that_share_a_text_keep_two_answers(self, tmp_path):
        """system76-power writes "Switching from Integrated to NVIDIA" twice, under `CLI` and under `GNOME Shell`.

        Matching by text would merge them in the join: a `system76-powerctl` proof would check a desktop-app checkbox.
        The join keeps them apart - each row has its own coverage and its own class - and so does the document now:
        `hub.checklist_doc.reemit` keys its marks by a line's position in the document, which is the only key that
        cannot collide inside one document.  It used to key them by the slugified text, and both occurrences then
        printed whichever state was written last: the export checking a box its own table had left unsettled.
        """
        verdicts = {"cli.graphics_transition.integrated_to_nvidia": ("passed", "passed")}
        store, ident = pair_fixture(tmp_path, verdicts, suite=POWER, baseline=POWER_BASELINE,
                                    candidate=POWER_CANDIDATE)
        answer = pair(store, ident, suite=POWER)
        rows = [row for row in answer["rows"] if row["checkbox"] == "Switching from Integrated to NVIDIA"]
        assert len(rows) == 2, rows
        assert {str(row["section"]) for row in rows} == {"CLI", "GNOME Shell"}
        assert rows[0]["coverage"] != rows[1]["coverage"], "different code, different ids"
        assert sorted(str(row["comparison"]) for row in rows) == sorted([words.PROVEN, words.NO_VERDICT]), \
            [(row["n"], row["comparison"]) for row in rows]
        document = campaign_export.marked_documents(answer, POWER, campaign_export.states(answer))
        occurrences = [line for line in document.splitlines()
                       if line.lstrip().startswith("- [") and "Switching from Integrated to NVIDIA" in line]
        assert len(occurrences) == 2, occurrences
        assert sum(1 for line in occurrences if line.lstrip().startswith("- [x]")) == 1, occurrences
        assert sum(1 for line in occurrences if line.lstrip().startswith("- [ ]")) == 1, occurrences
        settled = [line for line in occurrences if line.lstrip().startswith("- [x]")]
        gap = [line for line in occurrences if line.lstrip().startswith("- [ ]")]
        assert "neither run selected it" in gap[0] and "neither run selected it" not in settled[0], \
            "each occurrence carries its own state and its own sentence: the document a reviewer pastes into a pull " \
            "request says what the table says, rather than one state for both lines"


    def test_the_rule_label_never_denies_the_sentence_printed_next_to_it(self, tmp_path):
        """The italic rule label says which rule produced a mark; it may not argue with the row's own sentence.

        Measured on a fixture where the baseline passed and the candidate answered `unknown`: the row's own reason
        named both halves ("baseline passed, candidate unknown"), and the fixed label beside it said *no verdict on
        either side*.  One run's table and one document were stating different facts about the same line, which is the
        fault criterion 7 exists to prevent.
        """
        verdicts = {"cli.graphics_transition.integrated_to_nvidia": ("passed", "unknown")}
        store, ident = pair_fixture(tmp_path, verdicts, suite=POWER, baseline=POWER_BASELINE,
                                    candidate=POWER_CANDIDATE)
        answer = pair(store, ident, suite=POWER)
        row = next(r for r in answer["rows"] if r["checkbox"] == "Switching from Integrated to NVIDIA"
                   and r["candidate"] == "unknown")
        assert "baseline passed, candidate unknown" in str(row["reason"]), row
        document = campaign_export.marked_documents(answer, POWER, campaign_export.states(answer))
        lines = [line for line in document.splitlines()
                 if line.lstrip().startswith("- [") and "Switching from Integrated to NVIDIA" in line]
        target = [line for line in lines if "baseline passed, candidate unknown" in line]
        assert target, lines
        assert "no verdict on either side" not in target[0], target[0][:300]


# --- a build is its version, not its branch -------------------------------------------------------------

class TestABuildIsItsVersion:
    """The identity question, answered 2026-12-29: the version string, and the commit tail inside it.

    `tests/test_campaign_export.py::test_both_sides_are_named_by_package_version_commit_and_box` pins that both
    sides are named by version, commit tail and box, with the branch beside them as provenance, so that pin is not
    repeated here.  What is pinned below is the rest of the rule: the tail itself, what happens when a version has
    no tail, what a side that was never measured looks like, which of a branch's runs an export is a claim about,
    and the one thing a run that never proved its build may never do.
    """

    def test_the_commit_tail_of_a_pop_os_version(self):
        assert qareport.commit_of(CANDIDATE) == "081599f"
        assert qareport.commit_of(POWER_BASELINE) == "03dd74e"

    def test_a_version_with_no_commit_shaped_tail_returns_nothing_rather_than_a_guess(self):
        assert qareport.commit_of("1.12.0-1") == ""
        assert qareport.commit_of("") == ""

    def test_a_branch_name_never_names_a_side_of_the_pair(self, tmp_path):
        """The branch is where the hub expected the build to come from; the label is what the box ran.

        `testing-cosmic-settings-pr2378` gets repushed, retired or reused, so it names nothing in the side table.
        The old pin asserted the branch appeared nowhere in the document; that is retired on purpose - a campaign
        export that never said which pull request it was answering could not be pasted into one, so the header
        states the branch as provenance and this pin guards the narrower, still-true claim: the branch never
        stands in a build column.
        """
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        document = pair_export(store, ident)
        sides = [line for line in document.splitlines() if line.startswith("| baseline (A)")
                 or line.startswith("| candidate (B)")]
        assert len(sides) == 2, sides
        assert all(BRANCH not in line for line in sides), sides
        assert f"`{BASELINE}` (commit 93fdf5e)" in sides[0], sides[0]
        assert f"`{CANDIDATE}` (commit 081599f)" in sides[1], sides[1]

    def test_a_side_that_was_declared_but_never_measured_is_said_to_be_unmeasured(self, tmp_path):
        """`not measured` is a fact about the lab, printed instead of a version and never as a clean result.

        The old pin also asserted the label carried the declared version and branch - "declared as a plan, labelled
        as a plan".  No product code prints a version for a side nothing measured: `campaign_export.side_line`
        writes `not measured` and says whether a run was asked for, and the declared version lives on the campaign
        page's forms.  The absence is deliberate here - a version nobody measured is not evidence - and the change
        is reported rather than pinned away.
        """
        store = make_store(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        record = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
        campaigns.request_baseline(store, record["id"])
        campaigns.add_candidate(store, record["id"], host=HOST_B, run_id=RUN_B)
        document = pair_export(store, record["id"])
        baseline_row = next(line for line in document.splitlines() if line.startswith("| baseline (A)"))
        assert "not measured (a fresh run was requested and has not been measured)" in baseline_row, baseline_row
        assert BASELINE not in baseline_row and "—" in baseline_row, baseline_row
        assert "**No comparison yet**: both sides need a measured run of this checklist" in document, document[:900]
        assert "- [x]" not in document, "an unmeasured side cannot settle a single line"

    def test_the_export_names_the_one_run_on_each_side_even_when_the_branch_has_several(self, tmp_path):
        """A PR outlives its runs, so the export has to say which run *this* document is a claim about.

        The retired export labelled a side with every verified build it had for that suite, because nothing had
        decided which two runs were the pair.  A campaign decides that, keeps the older candidate in its history,
        and the export is the newest pair - so the older build is not folded into the build column.  The older run
        stays reachable as history and as a viewing, which is pinned in `tests/test_hub_routes.py`.
        """
        store = make_store(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        newer = "1.12.0~1798700000~26.04~abcd123"
        store.save_run(HOST_B, "20261230T090000Z-cccccc", {
            "host": HOST_B, "run_id": "20261230T090000Z-cccccc", "suite": SUITE,
            "started": "2026-12-30T09:00:00+0000", "checklist": {"digest": CHECKLIST_DIGEST},
            "build": {"side": "candidate", "verdict": "matched", "subject": SUITE,
                      "found": {SUITE: {"installed": newer, "commit": "abcd123"}}}})
        bundle = store.run_dir(HOST_B, "20261230T090000Z-cccccc") / "bundle"
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / "manifest.json").write_text(json.dumps(
            {"created": "2026-12-30T09:00:00+0000", "tests": [{"id": "bluetooth.pairing", "status": "passed"}]}),
            encoding="utf-8")
        ident = pair_campaign(store)
        campaigns.add_candidate(store, ident, host=HOST_B, run_id="20261230T090000Z-cccccc")
        sides = campaigns.sides(store, ident)
        assert [run["run_id"] for run in sides["history"]] == [RUN_B], sides["history"]
        document = pair_export(store, ident)
        candidate_row = next(line for line in document.splitlines() if line.startswith("| candidate (B)"))
        assert f"`{newer}` (commit abcd123)" in candidate_row, candidate_row
        assert CANDIDATE not in candidate_row, candidate_row

    def test_a_version_with_no_commit_tail_says_which_half_of_the_build_claim_was_checked(self, tmp_path):
        """A version that carries no commit is printed as it is, and the two checks are kept apart.

        The version string and the build verdict are different claims: a side declared by **version** can match while
        carrying no commit tail, in which case the version was checked and the commit was not.  Saying "the build is
        not proved" about that side threw both facts together and contradicted the verdict sentence printed beside it.
        """
        version = "1.12.0~1798000000~26.04"
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")}, baseline=version)
        document = pair_export(store, ident)
        baseline_row = next(line for line in document.splitlines() if line.startswith("| baseline (A)"))
        assert f"`{version}` (no commit tail in this version, so the commit was never checked)" in baseline_row, \
            baseline_row
        assert "this run proved it ran the build this side declares" in baseline_row, baseline_row
        assert "the build is not proved" not in baseline_row, \
            "one check did not happen; the sentence about the check that did is not the same fact"

    def test_a_run_that_never_proved_its_build_never_marks_a_line(self, tmp_path):
        """`build.verdict == matched` is what joins a verdict to a side, and the export inherits that.

        The record-layer refusal - `campaigns.choose_baseline` will not take such a run - is pinned in
        `tests/test_hub_campaigns_record.py`.  This is the export half, which is the half a reviewer reads: the side
        is reported unmeasured, the document says no comparison exists, and not one box is checked by the verdicts
        that run recorded.  The second half is what the campaign page does with the same run once it is on a side the
        record layer did not refuse: it states the side's build verdict, because the hub losing a build claim is the
        hub's problem to state and not a result about the software.
        """
        store = make_store(tmp_path, {"bluetooth.pairing": ("passed", "passed")}, build_verdict="mismatched")
        record = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
        refused = campaigns.choose_baseline(store, record["id"], host=HOST_A, run_id=RUN_A,
                                            current_digest=CHECKLIST_DIGEST)
        assert not refused.get("ok") and "never proved which build it ran on" in refused["reason"], refused
        added = campaigns.add_candidate(store, record["id"], host=HOST_B, run_id=RUN_B)
        assert added.get("ok"), added
        document = pair_export(store, record["id"])
        baseline_row = next(line for line in document.splitlines() if line.startswith("| baseline (A)"))
        assert baseline_row == "| baseline (A) | not measured | — | — |", baseline_row
        assert "**No comparison yet**" in document and "- [x]" not in document, document[:900]
        # The half that used to be missing: a candidate the record layer accepted prints its version and a commit and
        # nothing else, so a reviewer reading only this document was never told the run did not prove its build.
        candidate_row = next(line for line in document.splitlines() if line.startswith("| candidate (B)"))
        assert "this run ran a different build than the one this side declares" in candidate_row, candidate_row
        page = render.campaign_page(store, record["id"], checklists=CHECKLISTS)
        assert "this run ran a different build than the one this side declares" in page, \
            f"the page has to say which kind of absence a measured side is; the export row: {candidate_row}"
        assert "build claim <code>mismatched</code>" in page, \
            "and it names the recorded word as a machine fact, not as a badge: a build claim is not a verdict"

    def unverified_candidate_campaign(self, tmp_path, verdicts):
        """A campaign with a baseline that proved its build and a candidate that did not.

        Built by rewriting the candidate run's own build answer after the run is stored: this is the shape a real
        collection produces when the box never installed the branch, and it is the only shape the record layer lets
        through, because `choose_baseline` refuses such a run on the baseline side.
        """
        store = make_store(tmp_path, verdicts)
        record = campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)
        campaigns.choose_baseline(store, record["id"], host=HOST_A, run_id=RUN_A, current_digest=CHECKLIST_DIGEST)
        meta = store.read_meta(HOST_B, RUN_B)
        meta["build"]["verdict"] = "mismatched"
        store.save_run(HOST_B, RUN_B, meta)
        added = campaigns.add_candidate(store, record["id"], host=HOST_B, run_id=RUN_B)
        assert added.get("ok") and added["run"]["build_verdict"] == "mismatched", added
        return store, record["id"]

    def test_a_campaign_whose_candidate_never_proved_its_build_says_its_counts_are_not_a_release_answer(self, tmp_path):
        """The counts stay, the claim comes off them, and the page and the document say so in the same words.

        This is the case the record layer's asymmetry lets happen: an unverified baseline is refused because choosing it
        is a person's decision, while a candidate arrives on its own when a PR is updated.  Measured before the fix:
        such a campaign reported `1 proven, 1 regression` and the state word `waiting on manual`, as if the only work
        left were a person's verdict.
        """
        store, ident = self.unverified_candidate_campaign(
            tmp_path, {"bluetooth.pairing": ("passed", "passed"),
                       "displays.rearrange_by_dragging": ("passed", "failed")})
        answer = pair(store, ident)
        assert answer["state"] == words.CAMPAIGN_DRAFT, answer["state"]
        assert answer["unverified_builds"] == [{"side": "candidate", "run_id": RUN_B, "verdict": "mismatched",
                                                "claim": builds.build_claim("mismatched")}], answer["unverified_builds"]
        assert "this campaign has no measured build on that side, so its counts are not a release answer" \
            in answer["status_note"], answer["status_note"]
        assert f"run `{RUN_B}`" in answer["status_note"], "the sentence names the run a person has to re-run"

        page = render.campaign_page(store, ident, checklists=CHECKLISTS)
        assert "this campaign has no measured build on that side, so its counts are not a release answer" in page, \
            "the caveat is on the page, in the banner above the counts it qualifies"
        assert f"run `{RUN_B}`" in page and "B · candidate" in page, "and it names the side and the run"
        assert '<div class="banner ok">' not in page, \
            "the banner may not be green for a campaign with no measured build on one side"

        document = pair_export(store, ident)
        assert "Campaign state: **draft**" in document, document[:1200]
        assert answer["status_note"] in document, \
            "criterion 7: the document carries the same sentence as the page, not a weaker one"
        assert "- [x]" in document, \
            "the run's own verdicts are still printed - hiding them would lose the fact that has to be fixed"


# --- every claim is one click from its evidence ---------------------------------------------------------

class TestTheEvidenceLinks:
    """A reviewer must be able to check any box without asking anyone where it came from.

    Acceptance criterion 6, on the document a reviewer pastes into a pull request.  The links a person's hand
    verdicts carry - the sessions they were recorded in, and what was captured while they were recorded - are pinned
    in `tests/test_campaign_export.py::test_a_hand_checked_line_exports_checked_and_links_the_sessions_behind_it`
    and in `tests/test_hub_routes.py`, so they are not repeated here.
    """

    def test_a_marked_line_links_its_checkbox_page_both_runs_and_the_ids_that_settled_it(self, tmp_path):
        """Both sides, named as A and B, each with the folder that recorded its verdict."""
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        row = next(item for item in pair(store, ident)["rows"]
                   if item["checkbox"] == "Bluetooth device connects.")
        line = box(pair_export(store, ident), str(row["checkbox"]))
        assert f"{BASE}/checklist/{SUITE}/{row['n']}" in line, line[:220]
        assert f"[A run `{RUN_A}`]({BASE}/runs/{RUN_A})" in line, line[:400]
        assert f"[B run `{RUN_B}`]({BASE}/runs/{RUN_B})" in line, line[:400]
        assert (f"[`bluetooth.pairing` A evidence]({BASE}/bundle/{HOST_A}/{RUN_A}/items/bluetooth.pairing)" in line
                and f"[`bluetooth.pairing` B evidence]({BASE}/bundle/{HOST_B}/{RUN_B}/items/bluetooth.pairing)"
                in line), "a verdict that takes two clicks to check is a verdict nobody checks"

    def test_an_unmarked_line_still_links_its_checkbox_page(self, tmp_path):
        """The reader of an empty box needs to see what would settle it, so the line is still a way in."""
        document = pair_export(*pair_fixture(tmp_path, {}))
        assert f"{BASE}/checklist/{SUITE}/1" in box(document, "Able to disconnect from and connect to a network.")

    def test_links_are_relative_until_the_export_is_asked_for_a_base(self, tmp_path):
        """No invented host, and no dead relative link in a pull request either.

        The retired export had two renderings - a page whose links were relative and a file whose links were
        absolute.  There is one document now, and the base is a decision of the caller: the hub serves it
        hub-relative, and a reviewer who wants links a pull request can resolve asks for them.  Asked for none, the
        export says so on its first lines rather than guessing an address nobody declared.
        """
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        relative = pair_export(store, ident, base="")
        assert "Links are hub-relative" in relative, relative.splitlines()[:10]
        assert "http://" not in relative.split("# Testing", 1)[1], "relative links, no invented host"
        absolute = pair_export(store, ident, base=BASE)
        assert f"{BASE}/checklist/{SUITE}/2" in box(absolute, "Bluetooth device connects.")

    def test_the_export_links_only_routes_the_hub_serves(self, tmp_path):
        """A dead link in an export is worse than no link: someone clicks it while making a release decision.

        Hub links have to be routes `hub.serve` answers, and the only outside links allowed are the upstream ones
        the manifest itself names.  A new route means updating both this pin and the router.
        """
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed"),
                                               "network.disconnect_is_witnessed": ("passed", "passed")})
        served = ("/checklist/", "/runs/", "/bundle/", "/sessions/", "/campaigns/")
        hub_links, outside = 0, []
        for target in re.findall(r"\]\((https?://[^)\s]+)\)", pair_export(store, ident)):
            if target.startswith(BASE):
                hub_links += 1
                assert target[len(BASE):].startswith(served), f"the export links {target}, which no route serves"
            else:
                outside.append(target)
        assert hub_links >= 4, hub_links
        assert all(target.startswith("https://github.com/pop-os/") for target in outside), outside

    def test_the_upstream_document_itself_is_linked(self, tmp_path):
        """The reader needs the contract next to the marks, and the digest of the revision measured against."""
        manifest = committed_manifest()
        document = pair_export(*pair_fixture(tmp_path, {}))
        assert qareport.blob(manifest) in document, \
            "the checklist is cited at the page a reviewer can read, not the raw endpoint a script fetches"
        assert f"document sha256 `{manifest['document_sha256']}`" in document, \
            "the checklist revision, so a report names what it was measured against"
        assert f"<https://github.com/{qareport.repository(manifest)}>" in document, \
            "and where a commit tail can be looked up"

    def test_a_source_this_file_cannot_parse_is_still_cited_verbatim(self):
        """Rewriting a URL that does not match the known shapes would be inventing a citation."""
        assert qareport.blob({"source": "https://example.org/testing.md"}) == "https://example.org/testing.md"
        assert qareport.blob({}) == ""


# --- where the export lives -----------------------------------------------------------------------------

class TestTheHubSurface:
    """The export is a campaign's file, and the campaign page is the thing that offers it.

    Section 8 retired QA exports as a page, and with it `render.export_page`, `render.report_markdown` and
    `render.export_index`: the pins that asserted anchors on an export page, three tiers of type on it, and one row
    per suite in its index went with those functions, because there is no page left to render them.  What survives
    is the same set of facts about the artifact that replaced them: the document is a campaign's, it starts with the
    header that names the pair, and its checks agree with the page's classes.
    """

    def test_the_markdown_starts_at_the_header_and_ends_with_the_contract_then_our_lines(self, tmp_path):
        """It is a file someone pastes: the header that names the pair, then the checklist, nothing else.

        "Nothing else" includes not burying our own lines in the contract: upstream's document ends where upstream
        wrote it, and the lines this project added follow it in their own section - which section, and that it says
        the lines are not the vendor's, is pinned in `tests/test_campaign_export.py`.
        """
        document = pair_export(*pair_fixture(tmp_path, {}))
        assert document.startswith(f"# Regression checklist: {REPO_NAME} {BRANCH}"), document.splitlines()[0]
        upstream_part = document.split("## Additions this project makes", 1)[0]
        contract = [item for item in committed_manifest()["items"] if item.get("upstream", True)][-1]
        final_of_upstream = upstream_part.rstrip().splitlines()[-1]
        assert contract["checkbox"] in final_of_upstream, final_of_upstream[:140]
        assert f"/checklist/{SUITE}/{contract['n']}" in final_of_upstream, \
            "the last line of the contract is still linked"
        final = document.rstrip().splitlines()[-1]
        assert "Displays cannot be made to overlap" in final, final[:140]

    def test_the_boxes_the_file_checks_are_the_classes_the_page_calls_proven_or_fixed(self, tmp_path):
        """Criterion 7's mark half: the page calls two classes answers, and exactly those lines are checked.

        `tests/test_campaign_export.py` pins that the page and the export state identical class counts; this pins
        the consequence a reader acts on, which is that the checked boxes in the file are the same lines the page
        badges `proven` or `fixed` - no more, because a box checked on an absence class would be a release claim
        nothing settled, and no fewer, because a proven fix hidden behind an empty box is a fix nobody ships.
        """
        store, ident = pair_fixture(tmp_path, {
            "bluetooth.pairing": ("passed", "passed"),
            "desktop.panel_autohide_immediate": ("failed", "passed"),
            "network.disconnect_is_witnessed": ("passed", "failed"),
        })
        html = render.campaign_page(store, ident, checklists=CHECKLISTS)
        document = pair_export(store, ident, base="")
        page = {term: int(number) for term, number in
                re.findall(r'<span class="badge [^"]+">([^<]+)</span> <b class=mono>(\d+)</b>', html)}
        assert page[words.PROVEN] + page[words.FIXED] == document.count("- [x]"), (page, document.count("- [x]"))
        assert document.count("- [x]") and document.count("- [ ]"), document[:600]

    def test_the_export_is_an_action_on_a_campaign_not_a_page_in_the_nav(self, tmp_path):
        """The export belongs to a campaign, and a nav that offered a suite-wide one would compete with it.

        This pin used to assert `/export` was in the nav, which was the page-shaped answer.  The question it is
        really guarding is still answered here, and answered harder: an export nobody can click is an export nobody
        reads, so what must exist is a link from the campaign to its own marked checklist - saying it is the same
        table - and a nav that no longer offers a store-wide export page.
        """
        from hub.theme import NAV

        assert ("/export", "QA exports") not in NAV, \
            "a suite-wide export page in the nav states a headline the campaign page already states"
        store, ident = pair_fixture(tmp_path, {"bluetooth.pairing": ("passed", "passed")})
        html = render.campaign_page(store, ident, checklists=CHECKLISTS)
        assert f'href="/campaigns/{ident}/checklist.md"' in html, "the campaign page has to offer its own export"
        assert "the same comparison table this page shows" in html, \
            "and say what the file is, so no reader takes it for a second opinion"

    def test_a_campaign_whose_checklist_is_not_here_exports_nothing_and_says_which_file(self, tmp_path):
        """Not an empty checklist: a statement about the hub's own files, in both renderings.

        The retired `report_markdown` answered `None` and the old export page named the missing file.  A campaign
        whose manifest cannot be read still answers `None` at the route, and the campaign page carries the statement -
        which suite, and that nothing on it can be called proven until that document is here.
        """
        store, ident = pair_fixture(tmp_path, {})
        missing = tmp_path / "no-checklists"
        assert render.campaign_export_markdown(store, ident, missing) is None
        html = render.campaign_page(store, ident, checklists=missing)
        assert "has no checklist for the package this campaign tests" in html, html[:900]
        assert f"<code>{SUITE}</code>" in html, "the page has to name the document it is missing"


class TestThePerBundleExport:
    """One bundle's own QA export: the contract marked from that bundle alone, and every gap given a reason.

    The pair export answers "can this build go out?", and only the pair rule can answer that.  A person holding one
    bundle is asking a different question - *which lines did this run settle, and which did it leave unspoken* - and
    reusing the pair-rule file for that gets the wrong answer twice over: with one side measured nothing is checked,
    so the report reads like a wall of failures, and if a mark were loosened instead, one run would be making a
    release claim.  So the per-bundle file earns its marks from the bundle, and names the weaker rule above them.

    It exists because the hub had no answer at all for the second question: a run page showed its own verdicts, and
    the only checklist-shaped artifact was the pair export, which showed nothing settled for a run that had just
    settled three things on one build.  Three claims that used to be pinned against the store-wide export are pinned
    here as well, because this is the artifact that makes them now: an id that only *observed* an area, a line a
    person decided stays manual, and a line no test covers at all.
    """

    def run_export(self, tmp_path, verdicts, run_id, **kwargs):
        store = make_store(tmp_path, verdicts, **kwargs)
        return store, qareport.run_export(store, HOST_OF[run_id], run_id, SUITE, committed_manifest(),
                                          base=BASE, root=REPO)

    def test_a_bundle_checks_what_it_recorded_and_the_file_names_the_weaker_rule(self, tmp_path):
        """The line this run passed is checked here and unchecked in the pair export, and both say why."""
        store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")}, RUN_B)
        marked = [line for line in text.splitlines() if line.startswith("- [x]")]
        assert len(marked) == 1 and "Plug in a second display" in marked[0], marked
        assert "this run recorded passed" in marked[0]
        assert "*this bundle's own verdicts, one build*" in marked[0], "the rule that earned the mark is named"
        assert ("not a release claim" in text
                and "pair rule on the export of the campaign this run belongs to" in text), text[:900]
        ident = pair_campaign(store)
        pair_line = box(pair_export(store, ident),
                        "Plug in a second display. Displays can be rearranged via dragging.")
        assert not pair_line.lstrip().startswith("- [x]"), \
            "the pair export must not check what one side measured, even though this bundle's file can"

    def test_every_line_this_bundle_left_unspoken_is_listed_with_its_reason(self, tmp_path):
        """Four absences, four sentences, none of them silent.

        This is the point of a per-run report: a run that selected three tests and passed one has still said nothing
        about 37 lines, and a reviewer has to be able to tell *not selected* from *no test covers it* from *skipped*.

        The store-wide export's pin over "a line no test covers says no test covers this line" is here too, because
        this is the only document that still says it: no line of `cosmic-settings` has `no test yet` as its *pair*
        reason - its absences are `deselected`, `needs stand-in` and `manual pending`, pinned at the table by
        `tests/test_campaign_export.py` - but twelve lines have no coverage ids at all, and against one bundle they
        read as exactly that.
        """
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed"),
                                                  "network.disconnect_is_witnessed": (None, "skipped"),
                                                  "added.sound_output_volume": (None, "failed")}, RUN_B)
        body = text.split("# Testing", 1)[1]
        found = [line for line in body.splitlines() if line.lstrip().startswith("- [")]
        assert len(found) == 40, len(found)
        unchecked = [line for line in found if not line.lstrip().startswith("- [x]")]
        silent = [line[:90] for line in unchecked if "  — " not in line]
        assert not silent, f"empty boxes with no reason beside them: {silent[:3]}"
        joined = "\n".join(found)
        assert "this run skipped it" in joined, "a skip is a precondition not met - not a pass, not a gap"
        assert "this run recorded **failed**" in joined
        assert "nothing in this bundle recorded a verdict for this line" in joined
        assert "no test covers this line" in joined
        assert "Result: 1 of 40 lines settled by this bundle (36 upstream, 4 this project added)" in text, text[:900]

    def test_a_manual_line_says_a_person_owes_it_rather_than_an_unwritten_test(self, tmp_path):
        """A missing test and an unmade human check are different work, and a bundle export has to tell them apart.

        The line used to read "no test covers this line", which is true of a manual checkbox in the way it is true of
        the moon - and it hid the one fact a release call needs, that this is a human check with nothing recorded.
        The campaign export's half of this rule - `manual pending`, with its own sentence - is pinned in
        `tests/test_campaign_export.py`; this is the bundle's wording, and the reason a run cannot settle the line.
        """
        _store, text = self.run_export(tmp_path, {}, RUN_B)
        for needle in ("All click behavior settings work as expected.", "All scrolling settings work as expected."):
            line = box(text, needle)
            assert line.startswith("- [ ]"), "nothing recorded means nothing ticked, whichever kind of absence it is"
            assert "a check a person makes by hand, by decision - a run cannot settle it" in line, line[:220]
            assert "no test covers this line" not in line, "a manual checkbox is not an unwritten test"

    def test_coverage_that_only_observed_the_area_is_named_and_said_to_settle_nothing(self, tmp_path):
        """An affordance being present is not a device reconnecting: that id ran, and it proves nothing here.

        The ids are printed, not hidden: a reviewer deciding whether to write the real test needs to know that
        `bluetooth.affordances` already opens the page and still answers nothing.
        """
        _store, text = self.run_export(tmp_path, {"bluetooth.affordances": (None, "passed")}, RUN_B)
        line = box(text, "Paired device can be disconnected & reconnected.")
        assert line.startswith("- [ ]"), line[:140]
        assert "no test settles this line" in line and "settle nothing" in line, line[:240]
        assert "`bluetooth.affordances`" in line, line[:240]

    def test_a_bundle_line_links_its_checkbox_page_and_the_evidence_that_recorded_it(self, tmp_path):
        """A link behind every claim, in the weaker document too - which is what the module promises.

        The per-bundle export used to name an id and stop there: `run_rows_for` never attached the row's `sides`, so
        `evidence_links` had no run to build a link from even though it says it builds one.  Criterion 6 asks for the
        evidence one click from the claim, and in a markdown document that a reviewer opens in an editor, a bare id is
        not a click at all - it is a instruction to go and find the folder by hand.
        """
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")}, RUN_B)
        line = box(text, "Plug in a second display. Displays can be rearranged via dragging.")
        assert f"{BASE}/checklist/{SUITE}/17" in line, line[:240]
        assert f"/bundle/{HOST_B}/{RUN_B}/items/displays.rearrange_by_dragging/" in line, line[:300]
        assert f"]({BASE}/run/{HOST_B}/{RUN_B})" in line, line[:300]
        assert "`displays.rearrange_by_dragging`" in line, line[:240]

    def test_another_bundle_s_verdict_does_not_reach_this_bundle_s_marks(self, tmp_path):
        """Scoping is the claim: a pass filed by a different bundle cannot colour this file."""
        verdicts = {"displays.rearrange_by_dragging": ("passed", "failed")}
        _store, text = self.run_export(tmp_path, verdicts, RUN_B)
        line = next(line for line in text.splitlines() if "Plug in a second display" in line
                    and line.lstrip().startswith("- ["))
        assert line.startswith("- [ ]"), line[:120]
        assert "this run recorded **failed**" in line, line[:180]
        _store, baseline = self.run_export(tmp_path / "baseline", verdicts, RUN_A)
        line = next(line for line in baseline.splitlines() if "Plug in a second display" in line
                    and line.lstrip().startswith("- ["))
        assert line.startswith("- [x]"), "the same line, the opposite answer, from the bundle that measured it"

    def test_a_build_this_run_never_proved_is_stated_at_the_top(self, tmp_path):
        """Marks stay, claims do not: an unverified run reports its own verdicts and says what they attach to."""
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")},
                                       RUN_B, build_verdict="mismatched")
        assert "not proven" in text and "mismatched" in text, text[:900]
        assert "this run ran a different build than the one this side declares" in text, \
            "the same sentence the campaign page and the campaign export print, so one run is not described three ways"
        assert "- [x]" in text, "the bundle's own pass is still a fact about the bundle"

    def test_a_build_answer_this_code_cannot_read_is_said_out_loud(self, tmp_path):
        """A record with a build word outside `hub.builds` gets a sentence, not silence.

        `compare_build` returns five words, so this is reached only by a run collected by an older hub or edited by
        hand.  Printing nothing there would make an unreadable record look like a side with nothing to warn about.
        """
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")},
                                       RUN_B, build_verdict="mismatch")
        assert "a build answer this code does not recognise" in text, text[:900]
        assert "- [x]" in text, "the bundle's own pass is still a fact about the bundle, unreadable record or not"

    def test_the_per_bundle_file_keeps_upstream_s_words_and_ours_apart(self, tmp_path):
        """Same fidelity rule as the pair export: upstream's document, then our section, neither spliced."""
        _store, text = self.run_export(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")}, RUN_B)
        _upstream_document, upstream = checklist_doc.load(SUITE, REPO)
        _additions_document, ours = checklist_doc.load_additions(SUITE, REPO)
        upstream_part, added_part = text.split("# Testing", 1)[1].split("## Additions this project makes", 1)
        marks_out = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", upstream_part, flags=re.MULTILINE)
        assert [text for _mark, text in marks_out] == [item.text for item in upstream]
        added_marks = re.findall(r"^- \[( |x)\] (.+?)(?:  —|$)", added_part, flags=re.MULTILINE)
        assert [text for _mark, text in added_marks] == [item.text for item in ours]

    def test_the_route_exists_because_the_ladder_promises_it(self):
        """A documented route that the handler does not serve is the defect this hub had with its search box."""
        from hub import serve
        from hub.render import LADDER

        source = Path(serve.__file__).read_text(encoding="utf-8")
        assert 'parts[3] == "checklist.md"' in source, "the ladder promises `/run/<box>/<id>/checklist.md`"
        assert any(href.endswith("/checklist.md") for href, _clause in LADDER), \
            "the ladder has to name it, or a reader cannot find it from anywhere"

    def test_a_bundle_that_names_no_suite_gives_a_reason_rather_than_an_empty_file(self, tmp_path):
        from hub.render import run_report_markdown

        store = Store(tmp_path / "store")
        store.save_run(HOST_A, "run-no-suite", {"host": HOST_A, "run_id": "run-no-suite", "suite": ""})
        assert run_report_markdown(store, HOST_A, "run-no-suite", checklists=CHECKLISTS) is None, \
            "no suite means no checklist to mark; the route turns `None` into the run page, which says which"

    def test_the_run_page_links_its_own_export_and_says_what_a_mark_there_means(self, tmp_path):
        from hub.render import run

        store = make_store(tmp_path, {"displays.rearrange_by_dragging": (None, "passed")})
        html = run(store, HOST_B, RUN_B)
        assert f'href="/run/{HOST_B}/{RUN_B}/checklist.md"' in html, "the export is one click from the run"
        assert "this run" in html and "pair" in html, "the link cannot promise a release claim"
