"""Per-host settings: universal defaults, stored differences, and what a box actually receives.

These tests exist because the settings model changed on 2026-12-28 from one document to defaults plus a
difference per box, and that change is where a silent wrong answer would be most expensive: a run whose box had
settings nobody can name is a run whose results cannot be compared with another box's, and a redaction written
for the flat shape would publish a per-box API key from the store's own HTTP endpoint.
"""
from __future__ import annotations

from hub import config as hubconfig

FLAT = {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90", "port": 8002,
                                                  "model": "qwen3.6-35b"}},
        "resources": {"base_url": "http://10.17.90.225:8080/resources"}}

PROFILED = {"defaults": dict(FLAT, hub_ignore=None) | {},
            "hosts": {"10.17.90.120": {"llm": {"strata": {"model": "box-model"}}}}}


class TestDefaultsAndDifferences:
    def test_a_file_written_before_profiles_is_still_the_defaults(self):
        assert not hubconfig.is_profiled(FLAT)
        assert hubconfig.defaults_of(FLAT) == FLAT
        assert hubconfig.host_names(FLAT) == []
        assert hubconfig.effective(FLAT, "anyone") == FLAT

    def test_a_host_gets_the_defaults_with_its_own_leaves_on_top(self):
        document = {"defaults": {"llm": {"provider": "strata",
                                         "strata": {"host": "10.17.89.90", "port": 8002, "model": "shared"}}},
                    "hosts": {"10.17.90.120": {"llm": {"strata": {"model": "box-model"}}}}}
        effective = hubconfig.effective(document, "10.17.90.120")
        assert effective["llm"]["strata"] == {"host": "10.17.89.90", "port": 8002, "model": "box-model"}
        assert hubconfig.effective(document, "10.17.91.235")["llm"]["strata"]["model"] == "shared"

    def test_a_null_in_a_host_removes_a_default_rather_than_setting_it_empty(self):
        document = {"defaults": {"artifacts": {"debug": "true"}}, "hosts": {"box": {"artifacts": {"debug": None}}}}
        assert "artifacts" not in hubconfig.effective(document, "box")
        assert hubconfig.effective(document, "other") == {"artifacts": {"debug": "true"}}

    def test_a_default_change_reaches_every_box_that_never_overrode_it(self):
        document = {"defaults": {"llm": {"timeout": "300"}}, "hosts": {"a": {}, "b": {"llm": {"timeout": "900"}}}}
        moved, errors = hubconfig.save_defaults(document, {"llm.timeout": "120"})
        assert not errors
        # `llm.timeout` is an int field: the harness reads it as a number, so the validator stores it as one and
        # `tests/test_hub_config.py` pins that.  The host's value below was written by hand and never validated,
        # so it stays the string it was stored as - which is why the settings page shows resolved values instead
        # of assuming types.
        assert hubconfig.effective(moved, "a")["llm"]["timeout"] == 120
        assert hubconfig.effective(moved, "b")["llm"]["timeout"] == "900", \
            "a box that stated its own value keeps it: silently re-inheriting is its own surprise"

    def test_stored_overrides_are_the_difference_and_nothing_else(self):
        document = {"defaults": {"llm": {"provider": "strata",
                                         "strata": {"host": "10.17.89.90", "port": 8002, "model": "shared"}},
                                 "screenshot_tool": "cosmic-screenshot"},
                    "hosts": {}}
        saved, errors = hubconfig.validate_host(document, "10.17.90.120",
                                                {"llm.strata.model": "box-model",
                                                 "llm.provider": "strata",
                                                 "llm.strata.host": "10.17.89.90",
                                                 "llm.strata.port": "8002",
                                                 "screenshot_tool": "cosmic-screenshot"})
        assert not errors
        assert hubconfig.overrides_for(saved, "10.17.90.120") == {"llm": {"strata": {"model": "box-model"}}}, \
            "a field set to the default value stops being an override, so the box follows that default again"

    def test_the_form_may_name_the_box_it_is_editing(self):
        """Measured on 2026-12-29 by posting the settings form's own shape: it was refused.

        A profile form carries a hidden `host` field so the hub knows which machine the values belong to
        (`hub/render.py`), and the unknown-key scan read that name as a setting attempt.  Every save of a box's
        own settings answered "not a setting this hub knows: host", so the page could open a profile and never
        write one - which is how this item's per-box Wi-Fi interface got stuck.  Pins that only pass clean field
        names cannot see it, so this one passes the field the form actually posts.
        """
        document = {"defaults": {"network": {"ssid": "TestNet", "psk": "not-a-real-key"}}, "hosts": {}}
        saved, errors = hubconfig.validate_host(document, "10.17.91.235",
                                                {"host": "10.17.91.235", "network.ssid": "TestNet",
                                                 "network.psk": "not-a-real-key", "network.interface": "wlp192s0"})
        assert not errors, errors
        assert hubconfig.overrides_for(saved, "10.17.91.235") == {"network": {"interface": "wlp192s0"}}, saved

    def test_a_key_that_is_not_a_setting_is_still_refused(self):
        """The fix drops the form's own carrier field, not the guard that catches a mistyped setting name."""
        document = {"defaults": {"llm": {"timeout": "300"}}, "hosts": {}}
        _, errors = hubconfig.validate_host(document, "10.17.91.235", {"network.ssidn": "TestNet"})
        assert errors and "not a setting this hub knows" in errors[0], errors

    def test_an_override_removed_from_a_host_makes_it_follow_the_default_again(self):
        document = {"defaults": {"llm": {"timeout": "300"}}, "hosts": {"a": {"llm": {"timeout": "900"}}}}
        saved, errors = hubconfig.validate_host(document, "a", {"llm.timeout": "300"})
        assert not errors and "a" not in hubconfig.host_names(saved)
        saved, errors = hubconfig.remove_host(document, "a")
        assert not errors and hubconfig.effective(saved, "a") == {"llm": {"timeout": "300"}}
        saved, errors = hubconfig.remove_host(document, "nosuchbox")
        assert errors, "removing a box that has no overrides is a mistake worth reporting"


class TestTheHubSectionStaysHome:
    def test_hub_scoped_fields_are_derived_not_hand_typed(self):
        assert hubconfig.LOCAL_ONLY_SECTIONS == frozenset({"hub"})
        assert hubconfig.editable_fields(per_host=True) != hubconfig.editable_fields()
        assert not [spec for spec in hubconfig.editable_fields(per_host=True)
                    if spec["path"].startswith("hub.")]

    def test_saving_the_hub_form_touches_only_the_hub_section(self):
        document = {"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                    "hosts": {"a": {"llm": {"timeout": "600"}}}}
        saved, errors = hubconfig.save_hub(document, {"hub.bind_address": "10.17.90.225"})
        assert not errors
        assert hubconfig.dig(saved, "hub.bind_address") == "10.17.90.225"
        assert saved["hosts"] == document["hosts"] and saved["defaults"] == document["defaults"]

    def test_the_served_document_hides_secrets_at_every_depth(self):
        document = {"defaults": {"llm": {"provider": "strata",
                                         "strata": {"host": "10.17.89.90", "api_key": "super-secret"}}},
                    "hosts": {"10.17.90.120": {"llm": {"strata": {"api_key": "box-secret"}}}},
                    "hub": {"bind_address": "10.17.90.225"}}
        served = hubconfig.redact(document)
        assert "super-secret" not in str(served) and "box-secret" not in str(served), \
            "a per-box key must not be publishable from the store's own endpoint"
        assert served["hosts"]["10.17.90.120"] == {}

    def test_the_settings_identity_a_run_records_ignores_the_hub_s_own_link(self):
        base = {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}}
        assert hubconfig.document_sha256(base) == hubconfig.document_sha256(
            dict(base, hub={"bind_address": "10.17.90.225"}))
        assert hubconfig.summary(dict(base, hub={"bind_address": "10.17.90.225"}))["bind_address"] == "10.17.90.225"

    def test_an_address_field_is_validated_as_an_address(self):
        _, errors = hubconfig.save_hub({}, {"hub.bind_address": "10.17.90"})
        assert errors and "not an IPv4 or IPv6 address" in errors[0]
        saved, errors = hubconfig.save_hub({}, {"hub.bind_address": "10.17.90.225"})
        assert not errors and hubconfig.dig(saved, "hub.bind_address") == "10.17.90.225"
        saved, errors = hubconfig.save_hub({"hub": {"bind_address": "10.17.90.225"}}, {"hub.bind_address": ""})
        assert not errors and not hubconfig.dig(saved, "hub.bind_address"), "blank lets the kernel route"


class TestTheUnreadableFileIsNeverSilentlyRewritten:
    def test_an_unprofiled_file_with_a_junk_key_still_round_trips(self):
        document = {"llm": {"provider": "ollama", "ollama": {"REMOTE_OLLAMA_IP": "10.17.89.90",
                                                             "REMOTE_OLLAMA_PORT": 11434}}}
        saved, errors = hubconfig.save_defaults(document, {})
        assert not errors and hubconfig.defaults_of(saved) == document

    def test_a_profiled_document_survives_a_defaults_edit_without_losing_hosts(self):
        document = {"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}}},
                    "hosts": {"a": {"llm": {"timeout": "600"}}}}
        saved, errors = hubconfig.save_defaults(document, {"llm.provider": "ollama",
                                                           "llm.ollama.REMOTE_OLLAMA_IP": "10.17.89.90",
                                                           "llm.ollama.REMOTE_OLLAMA_PORT": "11434"})
        assert not errors
        assert saved["hosts"] == document["hosts"]
        assert hubconfig.dig(saved, "defaults.llm.provider") == "ollama"

    def test_a_selected_provider_with_no_address_is_refused_in_either_form(self):
        _, errors = hubconfig.save_defaults({"llm": {"provider": "strata"}}, {})
        assert errors and "address is empty" in errors[0]
        _, errors = hubconfig.validate_host({"defaults": {"llm": {"provider": "strata"}}, "hosts": {}},
                                            "box", {})
        assert errors and "address is empty" in errors[0], \
            "the per-box form resolves to a document too, so the same rule applies there"
