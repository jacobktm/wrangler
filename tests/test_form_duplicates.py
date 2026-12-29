"""The deploy-time form checker, pinned from both directions.

`scripts/check_form_duplicates.py` exists because `apply_fields` treats a present-and-blank submission as *remove
this setting*, so a setting offered by two forms that write the same document can be deleted by whichever form is
submitted last.  The offline pin in `tests/test_hub_render.py` proves the pages do not do that; this file proves
the checker would have **said** so, because a gate that stays silent on the bug it was written for is worse than
no gate - it advertises safety it does not provide.
"""

import importlib.util
import pathlib

import pytest

from hub.render import config_page
from hub.store import Store

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_form_duplicates",
                                              ROOT / "scripts" / "check_form_duplicates.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "store")


class TestTheCheckerItself:
    def test_it_reports_a_setting_two_forms_send_to_the_same_document(self):
        html = ('<form method=post action=/settings><input name="targets.cosmic-settings.candidate.version">'
                '</form><form method=post action=/settings>'
                '<input name="targets.cosmic-settings.candidate.version"></form>')
        found = checker.collisions(html)
        assert found == {"/settings::-": ["targets.cosmic-settings.candidate.version"]}, \
            "this is the exact shape of the 2026-12-29 bug: the A/B block and the defaults form, one destination"

    def test_it_lets_a_box_form_share_a_name_with_the_defaults_form(self):
        html = ('<form method=post action=/settings><input name="llm.timeout"></form>'
                '<form method=post action=/settings/host><input type=hidden name=host value="10.17.90.120">'
                '<input name="llm.timeout"></form>')
        assert checker.collisions(html) == {}, \
            "one writes the defaults and the other writes hosts.<box>: the same name, different documents"

    def test_it_says_what_it_checked(self):
        html = '<form method=post action=/settings/hub><input name="hub.bind_address"></form>'
        assert list(checker.destinations(html)) == ["/settings/hub::-"]

    def test_the_deployed_shape_of_both_settings_pages_is_clean(self, store):
        """The real pages, through the real checker."""
        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90",
                                                                                 "port": 8002}}},
                           "hosts": {"10.17.90.120": {"llm": {"timeout": "600"}}}})
        for html in (config_page(store, store.load_config()),
                     config_page(store, store.load_config(), editing="10.17.90.120")):
            assert checker.collisions(html) == {}

    def test_the_bug_it_was_written_for_would_be_caught_on_a_real_page(self, store):
        """Same page, with the A/B inputs put back into the defaults form, as they were on 2026-12-29."""
        store.save_config({"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                           "hosts": {}})
        html = config_page(store, store.load_config())
        # The real shape: the A/B block has the field, and the defaults form - same action, no host - carries a
        # second copy of it.  Duplicating it inside the A/B form's own markup would not be the bug.
        duplicated = html.replace('<input type=submit value="Save defaults">',
                                  '<input name="targets.cosmic-settings.candidate.version">'
                                  '<input type=submit value="Save defaults">')
        assert duplicated != html, "the fixture must actually duplicate a field into the other form"
        found = checker.collisions(duplicated)
        assert found.get("/settings::-") == ["targets.cosmic-settings.candidate.version"], \
            "the checker would have refused this deploy"
