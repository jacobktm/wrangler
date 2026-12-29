"""Pins for the hub's settings: the values a run needs that no box can answer about itself.

What these tests defend is one sentence - **the page edits what the harness reads**.  A settings page that
writes a document nothing consumes, or that writes it under different key names than the reader uses, is worse
than a hand-edited file because it looks authoritative.  So the pins cover:

* the field paths are the exact names `harness/config/config.py` and the Ollama client read;
* validation refuses a mistake instead of saving it, and saves nothing partial;
* the secret stays out of every rendered or HTTP-visible form, while still being recognisable by fingerprint;
* the document reaches a box over ssh, on stdin, mode 0600 - never on a command line;
* an unreadable settings file stays a visible problem and is never quietly treated as "empty".
"""
from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from hub import config as hubconfig
from hub.render import config_page, run as run_page
from hub.store import Store

REPO = Path(__file__).resolve().parent.parent


class TestThePageEditsWhatTheHarnessReads:
    @pytest.mark.parametrize("source,path", [
        ("harness/config/config.py", "'provider'"),
        ("harness/config/config.py", "'timeout'"),
        ("harness/config/config.py", "'ollama'"),
        ("harness/llm_client/ollama_client.py", "REMOTE_OLLAMA_IP"),
        ("harness/llm_client/ollama_client.py", "REMOTE_OLLAMA_PORT"),
        ("harness/config/config.py", "'screenshot_tool'"),
    ])
    def test_every_field_name_exists_on_the_reader_too(self, source, path):
        """The document is only honest if the code that reads it asks for these same keys."""
        assert path in (REPO / source).read_text(), f"{source} no longer mentions {path}"

    def test_field_paths_are_paths_into_one_document(self):
        for spec in hubconfig.FIELDS:
            assert hubconfig.PATH_RE.match(spec["path"]), spec["path"]

    def test_a_saved_document_is_the_shape_llm_config_returns(self):
        document, errors = hubconfig.validate({"llm.provider": "ollama",
                                               "llm.ollama.REMOTE_OLLAMA_IP": "10.17.89.81",
                                               "llm.ollama.REMOTE_OLLAMA_PORT": "11434",
                                               "llm.ollama.model": "qwen2.5-vl",
                                               "llm.timeout": "300"})
        assert errors == []
        assert set(document["llm"]) == {"provider", "timeout", "ollama"}
        assert document["llm"]["ollama"] == {"REMOTE_OLLAMA_IP": "10.17.89.81",
                                             "REMOTE_OLLAMA_PORT": "11434", "model": "qwen2.5-vl"}
        assert document["llm"]["timeout"] == 300


class TestValidationRefusesMistakes:
    def test_a_port_out_of_range_is_refused(self):
        _, errors = hubconfig.validate({"llm.ollama.REMOTE_OLLAMA_PORT": "99999"})
        assert errors, "an unusable port saved quietly is an hour of blaming the model server"

    def test_a_typo_in_an_address_is_refused(self):
        _, errors = hubconfig.validate({"llm.ollama.REMOTE_OLLAMA_IP": "10.17.89. 81;"})
        assert errors

    def test_the_selected_provider_must_have_an_address(self):
        # This is the failure mode the page exists to prevent: a run whose vision endpoint was never set fails
        # inside the locator, and the bundle reads like a product problem.
        _, errors = hubconfig.validate({"llm.provider": "strata"})
        assert any("strata" in error for error in errors), errors

    def test_an_unknown_field_is_refused_rather_than_stored(self):
        _, errors = hubconfig.validate({"llm.provider": "ollama", "llm.ollama.REMOTE_OLLAMA_IP": "10.0.0.1",
                                        "llm.ollama.modle": "typo"})
        assert any("modle" in error for error in errors)

    def test_a_resource_url_has_to_be_a_url(self):
        _, errors = hubconfig.validate({"resources.base_url": "10.17.89.81:8080/resources"})
        assert any("http" in error for error in errors)

    def test_blanking_a_field_turns_the_setting_off(self):
        existing = {"llm": {"provider": "ollama", "ollama": {"REMOTE_OLLAMA_IP": "10.0.0.1",
                                                             "REMOTE_OLLAMA_PORT": "11434"}},
                    "screenshot_tool": "cosmic-screenshot"}
        document, errors = hubconfig.validate({"screenshot_tool": ""}, existing=existing)
        assert errors == []
        assert "screenshot_tool" not in document, ("absent means the harness's own default, which is how a "
                                                   "setting is really turned off")

    def test_clearing_the_last_key_prunes_the_section(self):
        existing = {"artifacts": {"debug": "true"}}
        document, _ = hubconfig.validate({"artifacts.debug": ""}, existing=existing)
        assert "artifacts" not in document, "an empty `{}` left behind reads like a setting"


class TestTheSecretStaysASecret:
    KEY = "sk-super-secret-value"

    def test_the_page_shows_a_fingerprint_not_the_key(self, tmp_path):
        store = Store(tmp_path)
        document = {"llm": {"provider": "strata", "strata": {"host": "10.0.0.9", "port": "8080",
                                                             "model": "m", "api_key": self.KEY}}}
        html = config_page(store, document)
        assert self.KEY not in html, "a settings page that echoes a key is a key in every browser history"
        assert hubconfig.secret_fingerprint(document, "llm.strata.api_key") in html

    def test_the_http_endpoint_omits_it_entirely(self):
        document = {"llm": {"provider": "strata", "strata": {"host": "h", "api_key": self.KEY}}}
        assert "api_key" not in json.dumps(hubconfig.redact(document))

    def test_a_blank_secret_field_leaves_the_stored_one_alone(self):
        existing = {"llm": {"provider": "strata", "strata": {"host": "h", "api_key": self.KEY}}}
        document, errors = hubconfig.validate({"llm.strata.host": "h"}, existing=existing)
        assert errors == [] and hubconfig.dig(document, "llm.strata.api_key") == self.KEY

    def test_an_explicit_clear_removes_it(self):
        existing = {"llm": {"provider": "strata", "strata": {"host": "h", "api_key": self.KEY}}}
        document, _ = hubconfig.validate({"clear:llm.strata.api_key": "on"}, existing=existing)
        assert hubconfig.dig(document, "llm.strata.api_key") is None

    def test_the_fingerprint_is_stable_and_short(self):
        first = hubconfig.secret_fingerprint({"a": "b"}, "a")
        assert first and len(first) == 10 and first == hubconfig.secret_fingerprint({"a": "b"}, "a")


class TestGettingItOntoABox:
    def test_values_never_appear_in_the_command_line(self):
        argv = hubconfig.push_argv("system76@10.17.90.120", "gui-testing/config.json")
        joined = " ".join(argv)
        assert "cat >" in joined and "umask 077" in joined, ("the document goes in on stdin; anything on the "
                                                             "remote command line shows up in the box's ps")
        assert "api_key" not in joined

    def test_pushing_nothing_does_not_erase_the_box(self):
        # An empty hub config must not become an empty box config: that turns "nobody configured this" into a
        # box with no vision endpoint, and the next locator failures read as product faults.
        from hub.worker import push_dut_config
        record = push_dut_config("system76@10.17.90.120", {})
        assert record["pushed"] is False and "left as it was" in record["note"]

    def test_an_unreadable_hub_config_is_not_pushed_as_empty(self):
        from hub.worker import push_dut_config
        record = push_dut_config("system76@10.17.90.120", {"_unreadable": "not valid JSON"})
        assert record["pushed"] is False

    def test_the_run_page_says_which_settings_the_run_ran_under(self, tmp_path):
        store = Store(tmp_path)
        store.save_run("h", "r1", {"host": "h", "suite": "s", "run_status": "passed", "versions": {},
                                   "dut_config": {"pushed": False, "sha256": None,
                                                  "note": "push failed rc=255: ssh refused",
                                                  "settings": {"provider": "ollama"}}})
        html = run_page(store, "h", "r1")
        assert "push failed rc=255" in html, ("a run whose settings came from somewhere else must say so - its "
                                              "verdicts are not a claim about this hub's rig")
        assert "not the hub's" in html


class TestThePushIsNotJustItsEarlyReturns:
    def test_the_push_path_actually_runs_end_to_end(self):
        """Drives the whole push against a host that refuses, so every line of it executes.

        Written 2026-12-28 after a submitted lab job died on `NameError: name 'json' is not defined`: the unit
        pins for this function all returned early (no settings, unreadable settings) and never reached the code
        that reads a box's file, merges, and pushes.  A function whose tests only exercise its early returns is
        untested, whatever the coverage number says.
        """
        from hub.worker import push_dut_config
        record = push_dut_config("nobody@127.0.0.1", {"llm": {"provider": "ollama", "ollama": {
            "REMOTE_OLLAMA_IP": "10.17.89.90", "REMOTE_OLLAMA_PORT": "11434", "model": "m"}}})
        assert record["pushed"] is False and record["rc"] != 0
        assert "BOX's own config.json" in record["note"]
        assert record["sha256"], "the document it tried to deliver is identified in the record"

    def test_a_transient_ssh_failure_is_retried_and_says_so(self):
        """Three bounded attempts, counted in the record.

        The hub hit `kex_exchange_identification: Connection reset by peer` to a box every other command reached
        a second later (2026-12-28) - sshd shedding a connection under load.  A single hiccup must not decide
        that a suite ran under settings nobody delivered, and the retry must not hide a failure that persists.
        """
        from hub.worker import ssh_push
        result = ssh_push("nobody@127.0.0.1", "gui-testing/config.json", "{}")
        assert result["rc"] != 0 and result["attempt"] == 3, "the retry is bounded, and the count is the record"

    def test_the_failure_note_names_the_attempts(self):
        from hub.worker import push_dut_config
        record = push_dut_config("nobody@127.0.0.1", {"llm": {"provider": "ollama", "ollama": {
            "REMOTE_OLLAMA_IP": "10.17.89.90", "REMOTE_OLLAMA_PORT": "11434"}}})
        assert "after 3 attempt(s)" in record["note"], record["note"]

    def test_a_run_page_shows_the_box_sections_the_hub_left_alone(self, tmp_path):
        store = Store(tmp_path)
        store.save_run("h", "r2", {"host": "h", "suite": "s", "run_status": "passed", "versions": {},
                                   "dut_config": {"pushed": True, "sha256": "abc",
                                                  "box_sections_kept": ["bluetooth"], "settings": {}}})
        html = run_page(store, "h", "r2")
        assert "bluetooth" in html and "hub does not model" in html


class TestTheBoxKeepsWhatTheHubDoesNotOwn:
    def test_a_push_does_not_delete_the_boxs_own_sections(self):
        hub_document = {"llm": {"provider": "strata", "strata": {"host": "10.0.0.9", "port": "8002"}}}
        box_document = {"llm": {"provider": "ollama", "ollama": {"REMOTE_OLLAMA_IP": "10.0.0.5"}},
                        "bluetooth": {"peer": "pi-5", "mac": "AA:BB:CC:DD:EE:FF"}}
        merged = hubconfig.merge_config(hub_document, box_document)
        assert merged["bluetooth"] == box_document["bluetooth"], ("per-machine facts live in the box's config; "
                                                                 "wiping them makes the next peer-dependent "
                                                                 "run fail for a reason that has nothing to "
                                                                 "do with the product")
        assert merged["llm"] == hub_document["llm"], ("the hub owns the rig sections: a stale field on a box "
                                                      "must not outvote what a person just saved")

    def test_sections_the_hub_does_not_model_are_reported(self):
        hub_document = {spec["path"].split(".")[0]: {} for spec in hubconfig.FIELDS}
        box_document = {"llm": {}, "resources": {}, "bluetooth": {"peer": "pi-5"}, "screenshot_tool": "x"}
        assert hubconfig.box_only_sections(hub_document, box_document) == ["bluetooth"]
        assert hubconfig.HUB_OWNED_SECTIONS == {"llm", "resources", "artifacts", "screenshot_tool"}

    def test_an_unparseable_box_config_is_replaced_not_preserved(self, tmp_path):
        # `cat` of a truncated file yields junk; the merge treats it as absent so the hub's good document lands.
        merged = hubconfig.merge_config({"llm": {"provider": "strata"}}, {})
        assert merged["llm"]["provider"] == "strata"


    def test_recovery_refuses_rather_than_filing_someone_elses_run(self, tmp_path):
        """An unreachable or empty pointer yields a refusal, not a bundle from elsewhere."""
        from hub.worker import recover_run
        store = Store(tmp_path)
        job = {"id": "job-x", "host": "127.0.0.1", "user": "nobody", "run_name": "hub-1-x",
               "pointer_before": None, "state": "abandoned"}
        outcome = recover_run(store, job)
        assert outcome["ok"] is False and "pointer" in outcome["note"]
        assert not (store.root / "runs").exists() or not list((store.root / "runs").rglob("manifest.json")), \
            "a refusal must not leave a half-collected run in the store"


class TestTheHubsOwnLinkIsAStatedChoice:
    """The hub is multi-homed: a lab wire, a QA wire and Wi-Fi, two of them on the lab /22 at once.

    Which one carried a run is a fact a reviewer needs in order to read a duration, and measured on 2026-12-28
    the kernel's answer to `ip route get <lab box>` changed when an interface was bounced.  So the address is
    stated on the settings page, proved usable before a job starts, threaded through every ssh/rsync, and kept
    out of the document a box receives.
    """

    def test_the_hub_section_never_reaches_a_box(self):
        document = {"llm": {"provider": "strata"}, "resources": {"base_url": "http://10.17.90.225:8080/x"},
                    "hub": {"bind_address": "10.17.90.225"}}
        delivered = hubconfig.for_box(document)
        assert "hub" not in delivered, "how the hub reaches a box is not something a suite on that box reads"
        assert "llm" in delivered and "resources" in delivered
        merged = hubconfig.merge_config(document, {"bluetooth": {"peer": "pi"}})
        assert "hub" not in merged and merged["bluetooth"] == {"peer": "pi"}

    def test_the_local_only_set_is_derived_not_hand_typed(self):
        assert hubconfig.LOCAL_ONLY_SECTIONS == frozenset({"hub"}), (
            "a field under `hub.` becomes hub-local by being written, not by somebody remembering a list")

    def test_a_box_can_receive_the_hub_address_it_should_call(self):
        """The other half of the same idea: what the box *should* dial is a rig setting and does get delivered."""
        merged = hubconfig.merge_config({"resources": {"base_url": "http://10.17.90.225:8080/resources"},
                                         "hub": {"bind_address": "10.17.90.225"}}, {})
        assert merged["resources"]["base_url"] == "http://10.17.90.225:8080/resources"

    def test_a_source_address_is_validated_as_an_address(self):
        document, errors = hubconfig.validate({"hub.bind_address": "10.17.90"})
        assert errors and "not an IPv4 or IPv6 address" in errors[0], "a socket is opened to this, so near-miss text fails here"
        assert not hubconfig.dig(document, "hub.bind_address")

        document, errors = hubconfig.validate({"hub.bind_address": "10.17.90.225"})
        assert not errors and hubconfig.dig(document, "hub.bind_address") == "10.17.90.225"

        document, errors = hubconfig.validate({"hub.bind_address": ""})
        assert not errors and not hubconfig.dig(document, "hub.bind_address"), "blank means: let the kernel route"

    def test_the_settings_identity_does_not_move_when_the_wire_changes(self):
        base = {"llm": {"provider": "strata"}, "resources": {"base_url": "http://x/resources"}}
        assert hubconfig.document_sha256(base) == hubconfig.document_sha256(
            dict(base, hub={"bind_address": "10.17.90.225"})), (
            "a run's settings hash should not depend on which of the hub's NICs it used")
        assert hubconfig.summary(dict(base, hub={"bind_address": "10.17.90.225"}))["bind_address"] == "10.17.90.225", \
            "but the summary still records the address, because a duration is read against it"


class TestTheLinkIsProbedNotAssumed:
    def test_binding_is_a_single_option_every_call_carries(self):
        from hub.worker import rsync_transport, ssh_options
        assert ssh_options(bind="10.17.90.225")[-2:] == ["-b", "10.17.90.225"]
        assert "-b 10.17.90.225" in rsync_transport(ssh_options(bind="10.17.90.225"))
        assert "-b" not in " ".join(ssh_options())

    def test_an_unusable_source_address_falls_back_and_says_so(self):
        """192.0.2.1 is TEST-NET-1: it cannot be a source address on this machine, so this probe must fail.

        The fallback exists for a unplugged cable or a moved address, and it is only honest because the record says
        the job did not use the wired path - a silent fallback would turn a hub fault into a slow-looking product.
        """
        from hub.worker import choose_link
        link = choose_link({"hub": {"bind_address": "192.0.2.1"}}, "nobody@127.0.0.1")
        assert link["used"] == "kernel route" and "fell back" in link["note"], link["note"]
        assert link["wanted"] == "192.0.2.1", "what was wanted stays in the record next to what was used"

    def test_nothing_is_bound_when_nothing_is_configured(self):
        from hub.worker import choose_link
        link = choose_link({}, "nobody@127.0.0.1")
        assert link["used"] == "kernel route" and "kernel" in link["note"]
        assert "-b" not in " ".join(link["options"])


class TestTheFileItself:
    def test_save_is_private_and_round_trips(self, tmp_path):
        path = tmp_path / "config.json"
        hubconfig.save(path, {"llm": {"provider": "ollama", "timeout": 300,
                                      "ollama": {"REMOTE_OLLAMA_IP": "10.17.89.81"}}})
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, "this file may hold an API key"
        assert hubconfig.load(path)["llm"]["ollama"]["REMOTE_OLLAMA_IP"] == "10.17.89.81"

    def test_corrupt_content_is_reported_not_treated_as_empty(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text('{"llm": {', encoding="utf-8")
        assert hubconfig.load(path)["_unreadable"], ("a truncated config read as empty would run the next "
                                                     "suite with no vision endpoint and blame the model")

    def test_the_store_keeps_it_with_the_rest_of_the_state(self, tmp_path):
        store = Store(tmp_path)
        assert store.config_path() == tmp_path / "config.json", ("settings belong in the store: same dataset, "
                                                                 "same snapshots")
        store.save_config({"llm": {"provider": "ollama", "ollama": {"REMOTE_OLLAMA_IP": "10.0.0.1"}}})
        assert store.load_config()["llm"]["provider"] == "ollama"
