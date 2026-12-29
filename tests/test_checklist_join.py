"""How coverage joins to a checkbox, and everything that makes such a join wrong.

This suite replaced one that pinned `scripts/checklist_map.py`, a hand-kept table keyed by **row position**.  That
design produced two faults in this repository, both measured on 2026-12-29, and both are pinned here in their new
form:

* **under-claiming** - checkboxes 23, 24 and 25 were wired for days (`tests/cosmic-settings/test_sound_applications.py`,
  ids `added.sound_apps_*`) while the coverage page counted them as uncovered, because the table never gained their
  rows;
* **inventing and drifting** - checkboxes 27, 28 and 30 were credited to files and ids that **have never existed
  here**, and the position-based join slid real coverage onto the wrong claims: `test_display_rearrange.py` (a
  monitor-dragging test) was attached to the two Dock lines "Changing position on screen works." and "All Style
  settings take effect as expected.", while the Displays line it covers had none; `test_dock_autohide.py` was
  attached to the two Panel lines, leaving the Dock lines uncovered, while `test_panel_autohide.py` existed the whole
  time and was joined to nothing.

The rules these pins hold:

* the checklist is the upstream document, verbatim - headings, nesting, wording, and the count upstream has;
* a join is a **quotation**: the covering test names the upstream line in `CHECKLIST`, or quotes it in its
  docstring. Similar wording is not a join, and no position is ever a join;
* `CHECKLIST_OBSERVED` means "looked at the area, settles nothing", and an observed-only line can never be proven;
* a stale or impossible join is refused at generation time rather than rendered;
* an uncovered checkbox must say why, in a person's words.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("checklist_join", REPO / "scripts" / "checklist_join.py")
checklist_join = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(checklist_join)

from hub import checklist_doc  # noqa: E402


def parse(document: str) -> list[checklist_doc.Line]:
    return checklist_doc.parse(document)


class TestTheDocumentIsTheChecklist:
    """The upstream files, faithfully - because an export that rewords a checkbox is a different contract."""

    def test_upstream_line_counts_are_what_upstream_says(self):
        for suite, expected in (("cosmic-settings", 36), ("system76-power", 37)):
            _document, lines = checklist_doc.load(suite, REPO)
            assert len(lines) == expected, (suite, len(lines))

    def test_nesting_survives_the_parse(self):
        """system76-power nests 13 claims under each `- [ ] Laptop with switchable graphics:` parent.

        The old parse flattened them, which lost two checkbox lines and shifted every later number - the shift that
        made the positional joins wrong.
        """
        _document, lines = checklist_doc.load("system76-power", REPO)
        nested = [line for line in lines if line.parent]
        assert len(nested) == 27, len(nested)   # 14 under `### CLI`, 13 under `### GNOME Shell`
        assert {line.parent for line in nested} == {"Laptop with switchable graphics:"}
        assert all(line.depth == 1 for line in nested)

    def test_two_headings_with_the_same_text_stay_two_headings(self):
        """`Laptop with switchable graphics:` heads both the CLI list and the GNOME Shell list.

        Merging them by text would put a CLI decision on a shell checkbox, which is the same fault the positional
        join had, one level up.
        """
        _document, lines = checklist_doc.load("system76-power", REPO)
        parents = [line for line in lines if line.text == "Laptop with switchable graphics:"]
        assert len(parents) == 2 and parents[0].section != parents[1].section

    def test_the_two_heading_levels_upstream_uses_are_kept_apart(self):
        """cosmic-settings writes `### Desktop` and `#### Dock`: a reader needs both to find a line again."""
        _document, lines = checklist_doc.load("cosmic-settings", REPO)
        dock = [line for line in lines if line.subsection == "Dock"]
        assert [line.text for line in dock] == [
            'Enable tiling. "Automatically hide dock" takes effect immediately.',
            'Disable tiling; maximize a window. "Automatically hide dock" takes effect immediately.',
            "Changing position on screen works.",
            "All Style settings take effect as expected."]
        assert {line.section for line in dock} == {"Desktop"}

    def test_an_export_with_no_states_returns_the_document_byte_for_byte(self):
        """The exporter must not rewrite the checklist it is reporting on."""
        for suite in checklist_doc.UPSTREAM:
            document, _lines = checklist_doc.load(suite, REPO)
            assert checklist_doc.reemit(document, {}) == document

    def test_marking_one_line_touches_only_that_line_and_keeps_its_indent(self):
        document, lines = checklist_doc.load("system76-power", REPO)
        target = next(line for line in lines if line.parent)
        marked = checklist_doc.reemit(document, {target.slug: ("x", " — proven")})
        changed = [(before, after) for before, after in zip(document.splitlines(), marked.splitlines())
                   if before != after]
        assert len(changed) == 1, changed
        assert changed[0][0].startswith("    - [ ] "), repr(changed[0][0])
        assert changed[0][1].startswith("    - [x] "), repr(changed[0][1])

    def test_a_reworded_line_changes_its_key_so_its_join_becomes_a_visible_gap(self):
        """Keys come from upstream's words, so an upstream edit cannot silently keep an old join."""
        before = checklist_doc.slugify("Switching from Integrated to NVIDIA")
        after = checklist_doc.slugify("Switching from Integrated graphics to NVIDIA graphics")
        assert before != after
        assert before == checklist_doc.slugify("Switching from Integrated to NVIDIA")

    def test_upstream_s_typo_is_carried_rather_than_corrected(self):
        """Upstream writes "Closing an playback stream…". Fixing it in an export would break the match upstream reads."""
        _document, lines = checklist_doc.load("cosmic-settings", REPO)
        assert any(line.text.startswith("Closing an playback stream") for line in lines)


class TestAJoinIsAQuotation:
    """Only a test that names a line can settle it."""

    def test_a_docstring_that_quotes_the_line_joins_it(self, tmp_path, monkeypatch):
        source = ('"""Sound: Output balance slider works & doesn\'t get reset by volume slider."""\n'
                  'ITEM = "added.sound_balance_works"\n')
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source))
        joined = checklist_join._declared_by_suite("cosmic-settings")
        entry = joined["added.sound_balance_works"]
        assert entry["settles"] is True
        assert "Output balance slider works & doesn't get reset by volume slider" in entry["lines"]
        assert entry["tests"] == {"tests/cosmic-settings/test_fixture.py"}, "a join has to name its own file"

    def test_a_docstring_that_paraphrases_joins_nothing(self, tmp_path, monkeypatch):
        """"the balance control keeps its value" is not the checklist's sentence, so it proves nothing here.

        Similar wording is where a join goes quietly wrong: on 2026-12-29 the paraphrased manifests matched 3 of 36
        upstream lines, and the joins followed the paraphrase rather than the contract.
        """
        source = ('"""The balance control keeps its value when the volume slider moves."""\n'
                  'ITEM = "added.sound_balance_works"\n')
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source))
        assert checklist_join._declared_by_suite("cosmic-settings") == {}

    def test_a_declaration_joins_even_with_no_docstring(self, tmp_path, monkeypatch):
        source = ('CHECKLIST = {"Switching from Integrated to NVIDIA":'
                  ' ["cli.graphics_transition.integrated_to_nvidia"]}\n')
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source, suite="system76-power"))
        entry = checklist_join._declared_by_suite("system76-power")["cli.graphics_transition.integrated_to_nvidia"]
        assert entry["lines"] == {"Switching from Integrated to NVIDIA"} and entry["settles"] is True

    def test_a_declaration_and_a_docstring_do_not_double_count(self, tmp_path, monkeypatch):
        """A module that declares answers the question; its docstring is not mined for more joins after that."""
        source = ('"""Changing hostname works (check terminal prompt)."""\n'
                  'CHECKLIST = {"Changing the accent color works.": ["appearance.accent"]}\n')
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source))
        joined = checklist_join._declared_by_suite("cosmic-settings")
        assert set(joined) == {"appearance.accent"}, "the docstring joined a line the author did not claim"

    def test_observed_only_coverage_never_settles_a_line(self, tmp_path, monkeypatch):
        """An affordance being present is not a device reconnecting."""
        source = ('CHECKLIST = {}\n'
                  'CHECKLIST_OBSERVED = {"Paired device can be forgotten & connecting again works.":'
                  ' ["bluetooth.affordances"]}\n')
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source))
        assert checklist_join._declared_by_suite("cosmic-settings")["bluetooth.affordances"]["settles"] is False

    def test_a_declaration_naming_a_line_upstream_does_not_have_is_refused(self, tmp_path, monkeypatch):
        """Not a warning: this is the exact failure the rebuild exists to stop, and a manifest would hide it."""
        source = 'CHECKLIST = {"Every display sings": ["displays.mirroring"]}\n'
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, source))
        refused(lambda: checklist_join.join("cosmic-settings"), "Every display sings")

    def test_setup_ids_are_never_coverage(self):
        """`setup.*` names the harness's own preparation; a setup failure cascades, and that is not a claim."""
        assert checklist_join._item_ids('ITEM = "setup.sound_page"') == set()
        assert checklist_join._item_ids('ITEM = "added.sound_balance_works"') == {"added.sound_balance_works"}

    def test_config_and_dbus_names_are_never_coverage(self):
        source = ('KEY = "com.system76.CosmicPanel.Dock/v1/autohide"\n'
                  'ITEM = "desktop.dock_autohide_immediate"\n')
        assert checklist_join._item_ids(source) == {"desktop.dock_autohide_immediate"}


class TestTheHumanLayer:
    """Mode, plain language and manual join keys come from `checklists/decisions.json`, keyed by upstream's words."""

    def test_a_decision_naming_a_line_that_is_not_upstream_is_refused(self, tmp_path, monkeypatch):
        decisions = {"cosmic-settings": [{"n": 1, "section": "Network & Wireless", "checkbox": "Not a checkbox",
                                          "mode": "manual"}]}
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, "", decisions=decisions))
        refused(lambda: checklist_join._decisions("cosmic-settings"), "not a line")

    def test_a_decision_whose_number_points_elsewhere_is_refused(self, tmp_path, monkeypatch):
        """`n` is a cross-check, not the key: a stale number means the entry drifted from the document."""
        decisions = {"cosmic-settings": [{"n": 2, "section": "Desktop",
                                          "checkbox": "Changing the accent color works.", "mode": "manual"}]}
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, "", decisions=decisions))
        refused(lambda: checklist_join._decisions("cosmic-settings"), "says line 2")

    def test_a_mode_outside_the_closed_set_is_refused(self, tmp_path, monkeypatch):
        decisions = {"cosmic-settings": [{"n": 8, "section": "Desktop",
                                          "checkbox": "Changing the accent color works.",
                                          "mode": "sort-of-automated"}]}
        monkeypatch.setattr(checklist_join, "ROOT", fixture_repo(tmp_path, "", decisions=decisions))
        refused(lambda: checklist_join._decisions("cosmic-settings"), "sort-of-automated")

    def test_a_duplicate_decision_for_one_line_is_refused(self, tmp_path, monkeypatch):
        entry = {"n": 8, "section": "Desktop", "checkbox": "Changing the accent color works.", "mode": "manual"}
        monkeypatch.setattr(checklist_join, "ROOT",
                            fixture_repo(tmp_path, "", decisions={"cosmic-settings": [entry, dict(entry)]}))
        refused(lambda: checklist_join._decisions("cosmic-settings"), "two decisions")

    def test_the_two_headings_that_share_a_text_get_their_own_decision(self, tmp_path, monkeypatch):
        """system76-power lists "Switching from Integrated to NVIDIA" twice; section says which one."""
        decisions = {"system76-power": [
            {"n": 4, "section": "CLI", "checkbox": "Switching from Integrated to NVIDIA",
             "friendly": "From the command line."},
            {"n": 25, "section": "GNOME Shell", "checkbox": "Switching from Integrated to NVIDIA",
             "friendly": "From the desktop app."}]}
        root = fixture_repo(tmp_path, "", suite="system76-power", decisions=decisions)
        monkeypatch.setattr(checklist_join, "ROOT", root)
        decided = checklist_join._decisions("system76-power")
        assert decided[("CLI", "Switching from Integrated to NVIDIA")]["friendly"] == "From the command line."
        assert decided[("GNOME Shell", "Switching from Integrated to NVIDIA")]["friendly"] == "From the desktop app."

    def test_a_line_with_no_decision_still_gets_a_mode_that_says_where_it_came_from(self):
        """Coverage decides the mode when nobody has, and `mode_source` says so; a decision always wins."""
        manifest = checklist_join.join("cosmic-settings")
        by_text = {item["checkbox"]: item for item in manifest["items"]}
        assert by_text["Display mirroring works."]["mode"] == "not-automated"
        assert by_text["Display mirroring works."]["mode_source"] == "derived from coverage"
        touchpad = by_text["All click behavior settings work as expected."]
        assert touchpad["items"] == [], \
            "no automated half, by decision of 2026-12-30: a control writing a stored key is not this checkbox's " \
            "claim, and this line says what it means rather than hiding behind a joined test"
        assert touchpad["mode"] == "manual" and touchpad["mode_source"] == "decided", \
            "manual by decision: the 'as expected' half needs a person's fingers"
        assert "2026-12-30" in touchpad["decision"], "and the decision is dated in the manifest, not only in git"

    def test_a_line_nobody_covers_owes_a_reason(self):
        """An empty box with no reason is a gap nobody can act on, so the committed manifests carry none."""
        for suite in checklist_doc.UPSTREAM:
            manifest = checklist_join.join(suite)
            assert not manifest["join_gaps"]["unexplained"], manifest["join_gaps"]["unexplained"]


class TestTheCommittedManifests:
    """Not fixtures: the files the hub actually serves, right now."""

    def test_every_class_of_gap_is_empty(self):
        for name in checklist_doc.UPSTREAM:
            manifest = json.loads((REPO / "checklists" / f"{name}.json").read_text(encoding="utf-8"))
            gaps = manifest["join_gaps"]
            for key in ("unexplained", "ids_not_attributed", "tests_joining_nothing", "lines_without_decision"):
                assert not gaps[key], f"{name}: {key} -> {gaps[key]}"

    def test_every_line_has_its_plain_language_sentence(self):
        for name in checklist_doc.UPSTREAM:
            manifest = json.loads((REPO / "checklists" / f"{name}.json").read_text(encoding="utf-8"))
            assert all(item["friendly"] for item in manifest["items"]), name

    def test_every_suite_test_answers_the_join_question(self):
        """The gate that would have caught the drift: a test whose verdicts reach the store and never a checkbox.

        A module may answer "nothing on the checklist" - `test_display_overlap_gap.py` reproduces a compositor bug
        and its ids are registered in `checklists/beyond-checklist.json` - but it has to answer.
        """
        for suite in checklist_doc.UPSTREAM:
            manifest = checklist_join.join(suite)
            assert not manifest["join_gaps"]["tests_joining_nothing"], manifest["join_gaps"]["tests_joining_nothing"]

    def test_a_committed_join_names_a_test_file_that_carries_the_id(self):
        """The same rule the old table needed, from the other side: an id is credited to a file that contains it.

        Checked per id, against the file that declared *that* id: one checkbox can be settled by ids from two test
        files (`Test that any power profile change from the CLI is reflected in the extension` is witnessed from the
        CLI side and read back in the shell), and checking every id against every file would fail a join that is
        correct.
        """
        for suite in checklist_doc.UPSTREAM:
            manifest = json.loads((REPO / "checklists" / f"{suite}.json").read_text(encoding="utf-8"))
            for item in manifest["items"]:
                for ident, files in (item.get("join_by") or {}).items():
                    assert files, f"{suite} #{item['n']}: {ident} is joined with no test file to answer for it"
                    for test in files:
                        path = REPO / test
                        assert path.is_file(), f"{suite} #{item['n']}: {test} is not in the tree"
                        body = path.read_text(encoding="utf-8")
                        leaf = ident.rsplit(".", 1)[-1]
                        assert ident in body or leaf in body, (
                            f"{suite} #{item['n']}: {ident} is credited to {test}, which contains neither the id "
                            f"nor its last component")

    def test_the_generator_in_check_mode_is_green(self):
        done = subprocess.run([sys.executable, str(REPO / "scripts" / "checklist_join.py"), "--check"],
                              capture_output=True, text=True, timeout=180)
        assert done.returncode == 0, done.stdout + done.stderr

    def test_the_upstream_copies_are_what_upstream_says(self):
        """Drift guard against the real documents, run over the network on purpose and skippable when offline.

        Vendored copies are checked in so a run can name the checklist revision it was measured against offline;
        this is the half that notices upstream moved.  It reports rather than adopting: a checklist changing under
        an existing report is a fact a person should see, not one a build absorbs.
        """
        import urllib.request

        for suite, meta in checklist_doc.UPSTREAM.items():
            try:
                live = urllib.request.urlopen(meta["url"], timeout=25).read().decode()  # noqa: S310 - a public raw URL
            except Exception as error:                                    # noqa: BLE001 - offline is a state
                print(f"{suite}: upstream not reachable ({error}); the vendored copy stands")
                continue
            copy = (REPO / meta["copy"]).read_text(encoding="utf-8")
            assert live == copy, (f"{suite}: {meta['copy']} is not what upstream says. Upstream moved; regenerate "
                                  f"the copy and re-review every report that cites the old checklist.")


class TestTheManualJoinStillWorks:
    """A human verdict reaches its checkbox through `manual_ids` - or it lands nowhere."""

    def test_a_recorded_verdict_reaches_its_manual_checkbox(self):
        from hub.checklist import rows

        manifest = {"items": [{"n": 28, "mode": "manual", "items": [], "depth": 0,
                               "manual_ids": ["touchpad.two_finger_scroll"],
                               "checkbox": "All scrolling settings work as expected."}]}
        manuals = [{"id": "man-x", "operator": "jacob", "started": "2026-12-29T05:00:00+0000",
                    "items": ["touchpad.two_finger_scroll"],
                    "verdicts": {"touchpad.two_finger_scroll": "passed"},
                    "notes": {"touchpad.two_finger_scroll": "two fingers, both directions"}}]
        joined = rows(manifest, {}, manuals)
        assert len(joined) == 1 and joined[0]["manual"], joined


# --- helpers ---------------------------------------------------------------------------------------------

def fixture_repo(tmp_path: Path, source: str, *, suite: str = "cosmic-settings",
                 decisions: dict | None = None) -> Path:
    """A throwaway repo: the upstream copies, one test module, and optionally a decisions file.

    The joiner is pointed at this tree rather than at this repository, so the refusal pins can create a bad join
    without editing anything real - and the upstream copies are the real ones, so a fixture's join is checked
    against the actual checklist.
    """
    import shutil

    for meta in checklist_doc.UPSTREAM.values():
        target = tmp_path / meta["copy"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / meta["copy"], target)
    directory = tmp_path / "tests" / suite
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "test_fixture.py").write_text(source, encoding="utf-8")
    if decisions is not None:
        (tmp_path / "checklists").mkdir(parents=True, exist_ok=True)
        (tmp_path / "checklists" / "decisions.json").write_text(json.dumps(decisions), encoding="utf-8")
    return tmp_path


def refused(call, phrase: str) -> None:
    """Assert the joiner stopped, and said why, in words a person could act on."""
    try:
        call()
    except SystemExit as error:
        assert phrase in str(error), f"refused for the wrong reason: {error}"
        return
    raise AssertionError(f"expected a refusal mentioning {phrase!r}")
