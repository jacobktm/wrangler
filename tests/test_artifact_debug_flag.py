"""The "archive every frame" flag, read as the value it is rather than as Python truthiness.

Two pages and one config file can say this flag is off while the harness archives 400 frames per run, because
`bool("false")` is `True` in Python and the value travels as JSON from a hub form that submits text.  A bundle with
400 frames and a bundle with 12 are different kinds of run - different bundle size, different time on the box, and a
reviewer reading one against the other learns the wrong thing - so the reading rule is pinned here from both sides:
a real boolean, and text that says no.
"""

from __future__ import annotations

import json

import pytest

from harness.config.config import debug_artifacts


def point_at(tmp_path, monkeypatch, payload: dict) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.delenv("GUI_TESTING_DEBUG_ARTIFACTS", raising=False)
    monkeypatch.setattr("harness.config.config._config_path", lambda: path)


class TestTheDebugFlagIsReadAsWhatItSays:
    @pytest.mark.parametrize("payload,expected", [
        ({"artifacts": {"debug": True}}, True),
        ({"artifacts": {"debug": False}}, False),
        ({"artifacts": {"debug": "true"}}, True),
        # The one that would have bitten: a hub settings page stores the text "false", and `bool("false")` is True.
        ({"artifacts": {"debug": "false"}}, False),
        ({"artifacts": {"debug": "0"}}, False),
        ({"artifacts": {"debug": "1"}}, True),
        ({"artifacts": {}}, False),
        ({}, False),
    ])
    def test_a_config_value_is_read_as_its_own_words(self, tmp_path, monkeypatch, payload, expected):
        point_at(tmp_path, monkeypatch, payload)
        assert debug_artifacts() is expected

    def test_an_absent_config_file_means_off(self, tmp_path, monkeypatch):
        monkeypatch.delenv("GUI_TESTING_DEBUG_ARTIFACTS", raising=False)
        monkeypatch.setattr("harness.config.config._config_path", lambda: tmp_path / "missing.json")
        assert debug_artifacts() is False

    def test_the_environment_variable_still_overrides_the_file(self, tmp_path, monkeypatch):
        """The per-run switch stays the sharper tool: tuning a perception loop should not need a file edited."""
        point_at(tmp_path, monkeypatch, {"artifacts": {"debug": False}})
        monkeypatch.setenv("GUI_TESTING_DEBUG_ARTIFACTS", "1")
        assert debug_artifacts() is True
        point_at(tmp_path, monkeypatch, {"artifacts": {"debug": True}})
        monkeypatch.setenv("GUI_TESTING_DEBUG_ARTIFACTS", "0")
        assert debug_artifacts() is False

    def test_an_unparseable_config_file_does_not_raise(self, tmp_path, monkeypatch):
        path = tmp_path / "config.json"
        path.write_text("{not json", encoding="utf-8")
        monkeypatch.delenv("GUI_TESTING_DEBUG_ARTIFACTS", raising=False)
        monkeypatch.setattr("harness.config.config._config_path", lambda: path)
        assert debug_artifacts() is False, "a broken rig file is a missing setting, not a crashed suite"
