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
        # `network` joined this set on 2026-12-30 with the Network & wireless item, and `login` on the same day with
        # the keyring prompt that gates COSMIC's Wi-Fi page.  That is the pin working as intended: adding a field
        # cannot add a section a reviewer has not agreed the hub owns.  `network` belongs here because neither half
        # of it is answerable on the box - forgetting a network deletes the profile that held its key, so the
        # password only exists on the hub.  `login` belongs here for the same reason in a sharper form: the box
        # cannot state its own login keyring password at all, because with autologin nothing ever typed one and
        # `pam_gnome_keyring` left the collection locked; the value is the one a person uses to ssh in and sudo, so
        # it is the hub's to hold and hand over, and a networking item refuses to run without it.  `bluetooth`
        # stays out because a peer and its MAC are facts about the machine the cable is plugged into.
        assert hubconfig.HUB_OWNED_SECTIONS == {"llm", "resources", "artifacts", "screenshot_tool", "network",
                                                "login"}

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

    def test_an_unrelated_defaults_save_does_not_swallow_the_hub_section(self):
        """Measured on 2026-12-29 in the live store: `defaults.hub.bind_address`.

        Saving the hub's link and then saving an ordinary default produced a document where the hub's socket choice
        lived **inside** `defaults` - a section that is delivered to every box - and the top-level `hub` section
        that the hub itself reads was gone.  Two forms, one document, and one of them quietly reorganised the
        other's work; the page said "saved" both times.
        """
        document, errors = hubconfig.save_hub({}, {"hub.bind_address": "10.17.90.225"})
        assert not errors and hubconfig.dig(document, "hub.bind_address") == "10.17.90.225"
        # A default that validates on its own: `llm.provider` without an address is refused by the cross-field check,
        # which is correct and would hide what this test is about.
        document, errors = hubconfig.save_defaults(document,
                                                   {"resources.base_url": "http://10.17.90.225:8080/resources"})
        assert not errors, errors
        assert hubconfig.dig(document, "hub.bind_address") == "10.17.90.225", \
            "a defaults save that does not edit the hub section must not lose it either"
        assert not hubconfig.dig(document, "defaults.hub"), \
            "and it must not copy it into the section that travels to every box"

    def test_the_undelivered_sections_are_stripped_at_every_depth(self):
        """A top-level blocklist is not a boundary when the sections legitimately nest.

        `targets.*` is stored under `defaults` (a hub-wide declaration) and under `hosts.<box>` (a per-box one) so
        that `builds.declared` can resolve them; `hub` can end up under `defaults` by accident, as above.  Dropping
        only the top-level copies left every nested one riding along with a section that is delivered.
        """
        document = {"defaults": {"llm": {"provider": "strata", "strata": {"host": "10.17.89.90"}},
                                 "hub": {"bind_address": "10.17.90.225"},
                                 "targets": {"cosmic-settings": {"candidate": {"version": "1.12.0~x"}}}},
                    "hosts": {"10.17.90.120": {"targets": {"cosmic-settings": {"baseline": {"version": "1.0"}}}}},
                    "hub": {"bind_address": "10.17.90.225"}}
        delivered = json.dumps(hubconfig.for_box(document), sort_keys=True)
        assert "bind_address" not in delivered and '"targets"' not in delivered, \
            "neither the hub's socket nor the lab's build belief may ride inside `defaults`"
        assert "hosts" not in hubconfig.for_box(document), \
            "another box's differences have no reader here, and one of them could hold an API key"
        merged = hubconfig.merge_config(document, {"bluetooth": {"peer": "pi"}}, host="10.17.90.120")
        assert "bind_address" not in json.dumps(merged) and '"targets"' not in json.dumps(merged)
        assert merged["bluetooth"] == {"peer": "pi"} and merged["llm"]["provider"] == "strata"

    def test_a_box_receives_its_own_difference_rather_than_an_inert_blob(self):
        """The per-host feature has to cross the wire, or the page is showing a setting the box never got.

        A box's harness reads a flat document: delivering `defaults` plus a `hosts` map means the map is never read,
        so a difference somebody set for that machine applies nowhere except on the Settings page.
        """
        document = {"defaults": {"llm": {"provider": "ollama"}},
                    "hosts": {"10.17.90.120": {"llm": {"provider": "strata"}}}}
        merged = hubconfig.merge_config(document, {}, host="10.17.90.120")
        assert merged["llm"]["provider"] == "strata", "this box's difference, resolved by the hub"
        assert "hosts" not in merged
        other = hubconfig.merge_config(document, {}, host="10.17.91.235")
        assert other["llm"]["provider"] == "ollama", "another box follows the default, as the profiles promise"

    def test_the_run_record_summarises_what_the_box_is_actually_given(self):
        """`settings` in a run record names the rig that produced every verdict on the page.

        Read off the unresolved document, a profiled hub reports the default provider with an empty address - a
        claim about the rig that is simply false, and the kind that survives for months because nothing else breaks.
        """
        from hub.worker import push_dut_config

        document = {"defaults": {"llm": {"provider": "ollama", "ollama": {"REMOTE_OLLAMA_IP": "10.0.0.5"}}},
                    "hosts": {"10.17.90.120": {"llm": {"provider": "strata",
                                                       "strata": {"host": "10.17.89.90", "port": "8002"}}}},
                    "hub": {"bind_address": "10.17.90.225"}}
        record = push_dut_config("nobody@127.0.0.1", document, host="10.17.90.120")
        assert record["settings"]["provider"] == "strata"
        assert record["settings"]["address"] == "10.17.89.90", \
            "the record has to name the model endpoint this box ran against, not the default one"
        assert record["settings"]["bind_address"] == "10.17.90.225", \
            "and the source address it was called from: a resolver that dropped the hub section would report unset"

    def test_a_boolean_setting_is_stored_as_a_boolean_not_as_its_text(self):
        """The box asks `bool(value)`, and `bool("false")` is True.

        A hub form submits text, so a settings page that says "Archive every frame: false" and stores the string
        `"false"` delivers a truthy value to every box it pushes to: the flag switches on, bundles grow to 400
        frames, and nothing on the page says so.  Measured in review on 2026-12-29, in the field spec itself.
        """
        document, errors = hubconfig.save_defaults({}, {"artifacts.debug": "false"})
        assert not errors, errors
        # `save_defaults` returns a **stored** document, so the value lives under `defaults`; `dig` is literal-path
        # on purpose, and a pin that asked it to resolve profiles would pass for the wrong reason.
        assert hubconfig.dig(document, "defaults.artifacts.debug") is False, "a real JSON false, not the word"
        document, errors = hubconfig.save_defaults({}, {"artifacts.debug": "true"})
        assert not errors and hubconfig.dig(document, "defaults.artifacts.debug") is True
        document, errors = hubconfig.save_defaults({}, {"artifacts.debug": "maybe"})
        assert errors and "is not true or false" in errors[0]
        assert hubconfig.dig(document, "defaults.artifacts.debug") is None, "a refused value is not stored"

    def test_the_settings_page_marks_the_stored_boolean_rather_than_showing_unset(self, tmp_path):
        """A `False` in the store is an explicit "off"; the form must not render it as nobody having chosen."""
        store = Store(tmp_path / "store")
        html = config_page(store, {"defaults": {"artifacts": {"debug": False}}})
        assert 'value="false" selected' in html
        html = config_page(store, {"defaults": {"artifacts": {"debug": True}}})
        assert 'value="true" selected' in html

    def test_a_host_profile_never_records_the_hubs_own_socket_as_an_override(self):
        """Resolving a document carries the hub's section along; differencing must not turn that into a claim.

        Once `effective()` includes `hub.*` (so a resolved view is truthful), a naive diff of a host's resolved
        values against the defaults files the hub's socket as that box's override - and the Settings page then
        advertises an override which, because it is stripped before delivery, changes nothing on the machine.
        """
        document, _ = hubconfig.save_hub({}, {"hub.bind_address": "10.17.90.225"})
        document, _ = hubconfig.save_defaults(document, {"llm.provider": "ollama"})
        document, errors = hubconfig.validate_host(document, "10.17.90.120",
                                                   {"llm.provider": "strata", "llm.strata.host": "10.17.89.90"})
        assert not errors, errors
        assert "hub" not in (document.get("hosts") or {}).get("10.17.90.120", {}), \
            "a hub-scoped field is not a box's difference"
        assert hubconfig.dig(document, "hub.bind_address") == "10.17.90.225", "and editing a box must not lose it"

    def test_a_job_pushes_the_document_resolved_for_its_own_box(self):
        """The seam, pinned: a job that forgets `host=` silently loses every per-box setting."""
        import inspect

        from hub import worker

        source = inspect.getsource(worker.process_job)
        assert "push_dut_config(target, store.load_config(), host=host" in source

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


class TestTheSavedProfileNameIsASetting:
    """Which connection gets copied aside is something a person sets, not something the code guesses.

    A profile's name is usually the network's name - it was on both lab boxes - but a connection can be saved under a
    name of its own, and the copy that matters is the profile's.  Asking the hub keeps that a setting, and the field's
    shape is the SSID rule because the name is used to build a filename on the box.
    """

    def test_a_profile_name_is_accepted_and_reaches_the_document(self):
        document, errors = hubconfig.validate({"network.ssid": "TestNet", "network.psk": "not-a-real-key",
                                              "network.profile": "TestNet"})
        assert errors == [], errors
        assert document["network"]["profile"] == "TestNet", document

    def test_leaving_it_blank_is_fine_because_the_network_name_is_the_fallback(self):
        document, errors = hubconfig.validate({"network.ssid": "TestNet", "network.psk": "not-a-real-key",
                                              "network.profile": ""})
        assert errors == [], errors
        assert not document.get("network", {}).get("profile"), document

    def test_a_name_that_could_become_a_path_is_refused(self):
        """This one is not decoration: the name builds a filename inside a root-owned helper.

        The page's `text` rule is what bites first here, and it is a different rule from the helper's - which is fine
        as long as it is not **looser**, and `tests/test_network_item.py` pins that both validators refuse the same
        names.  A connection name with a space in it would be refused by the page today; nothing in the lab has one,
        and loosening this field is a decision to make knowingly, not by accident.
        """
        for name in ("../../etc/shadow", "a/b", "sys tem", "$HOME"):
            _, errors = hubconfig.validate({"network.ssid": "TestNet", "network.psk": "not-a-real-key",
                                            "network.profile": name})
            assert errors, (name, errors)
        document, errors = hubconfig.validate({"network.ssid": "TestNet", "network.psk": "not-a-real-key",
                                               "network.profile": "TestNet"})
        assert errors == [], errors
