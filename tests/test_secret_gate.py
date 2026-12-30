"""Pins for the gate that refuses secrets and network names in this repository's history.

Why the gate needs its own pins: the same mistake was made three times on 2026-12-30, in three costumes, and each time
the written rule was correct while the file enforcing it had a hole.

* a docstring quoting the passphrase to explain why not to ship it - caught by comparing against the values the hub
  holds, not by shape: prose can hold a secret with no field name beside it, and no shape rule can see that;
* a sha256 prefix of that passphrase written into a docs table as evidence;
* a denylist of the forbidden names and digests, checked into the script meant to catch them - the leak wearing a
  detector's costume, and the reason `scripts/check_staged_secrets.py` keeps no value it looks for and instead asks
  the hub for the ones configured now.

Every costume is a case here, along with what must **not** be a finding: the vendor's own words, a fixture that admits
it is a fixture, and prose that merely says "forced rescan".  The needles below are invented for the pin; the hub's
real values never come near this file.

 hygiene: allow - granted for this file as a whole, because its subject is the forbidden shapes: it quotes a key that
does not announce itself, a hex run the length of a sha256 prefix, and an `nmcli … --rescan yes` command, in order to
prove each is refused.  A file that tests a detector has to hold what the detector rejects, so the exemption is written
here where a reader sees it rather than scattered over the lines.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_staged_secrets", REPO / "scripts" / "check_staged_secrets.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
#: The other half of the same rule, loaded once: the offline whole-tree gate.  Loaded at import because the offline pin
#: runner calls a test method directly, with no `setup_method` in between.
_tree_spec = importlib.util.spec_from_file_location("check_network_names", REPO / "scripts" / "check_network_names.py")
TREE_GATE = importlib.util.module_from_spec(_tree_spec)
_tree_spec.loader.exec_module(TREE_GATE)

#: Invented for this pin, and exempt from the gate's own rule because they say what they are.  Nothing here is a name
#: or a key this lab uses: the gate's needles are fetched from the hub at check time and kept in memory only.
NAME_NEEDLE = "example-net-one"
KEY_NEEDLE = "sample-needle-1234"
NEEDLES = {"defaults.network.ssid": NAME_NEEDLE, "defaults.network.psk": KEY_NEEDLE}


def hits(text: str, suffix: str = ".py", needles: dict[str, str] | None = None) -> list[tuple[str, str]]:
    return gate.check_text(f"sample{suffix}", text, NEEDLES if needles is None else needles)


def messages(result: list[tuple[str, str]]) -> list[str]:
    return [message for _, message in result]


def blocked(result: list[tuple[str, str]]) -> list[str]:
    return [message for kind, message in result if kind == "block"]


def asked(result: list[tuple[str, str]]) -> list[str]:
    return [message for kind, message in result if kind == "ask"]


class TestTheGateSeesTheCostumesThatHappened:
    def test_a_prose_sentence_that_quotes_the_hubs_key(self):
        """The first costume: the passphrase typed into a docstring "to explain why not to ship it"."""
        result = hits(f'"""The box holds {KEY_NEEDLE}, which is why this refuses to print lengths."""\n')
        assert any("key from defaults.network.psk" in message for message in blocked(result)), result

    def test_a_prose_sentence_that_names_the_network(self):
        result = hits(f"| the target | {NAME_NEEDLE} | the hub's own setting |\n", suffix=".md")
        assert any("network name" in message for message in blocked(result)), result

    def test_a_credential_shaped_literal_that_does_not_declare_itself(self):
        """A key we have never seen is still a key: the shape rule catches it and demands it say it is a fixture."""
        result = hits('setup({"psk": "wired-down-the-line-key"})\n')  # hygiene: allow - the costume under test
        assert any("does not say it is a fixture" in message for message in blocked(result)), result

    def test_a_key_hidden_by_the_way_python_joins_two_strings(self):
        # hygiene: allow - the costume under test: this pin feeds the gate the joined-string shape on purpose
        """The costume the first version missed, taken from the file as it stood: `"…psk:"` joined to `"s3cr3t-…"`."""
        text = ('stdout=(\n    "802-11-wireless-security.key-mgmt:wpa-psk\\n802-11-wireless-security.psk:"\n'
                '    "wired-down-the-line-key\\nipv4.method:auto\\n"), stderr=""\n')  # hygiene: allow - the costume
        assert any("does not say it is a fixture" in message for message in messages(hits(text))), messages(hits(text))

    def test_a_digest_of_a_short_key_written_as_evidence(self):
        """Sixteen hex characters is a sha256 prefix, and a prefix of a ten-character key is that key for a guesser."""
        result = hits("| the box's key | 0123456789abcdef |\n", suffix=".md")
        assert any("hex run" in message for message in blocked(result)), result

    def test_a_forced_scan_in_a_command(self):
        result = hits('run("nmcli dev wifi list --rescan yes")\n')
        assert any("forced radio scan" in message for message in blocked(result)), result


class TestTheGateDoesNotInventFindings:
    def test_a_fixture_that_says_it_is_a_fixture(self):
        """The whole trick of the rule: without keeping the real key, a placeholder is told from a leak by itself."""
        for value in ("not-a-real-key", "fake-key-1", "a-test-key-8", "not-a-real-key-one"):
            result = hits(f'setup({{"psk": "{value}"}})\n')
            assert not any("credential" in message for message in messages(result)), (value, result)

    def test_prose_about_a_forced_scan_is_not_a_command(self):
        result = hits("# Nothing here issues a forced rescan: the card fills in by itself.\n")
        assert not any("forced radio scan" in message for message in messages(result)), result

    def test_a_build_id_is_not_a_digest(self):
        result = hits("| bundle | 20261230T160450Z-1a7525 | the run |\n", suffix=".md")
        assert not any("hex run" in message for message in messages(result)), result

    def test_a_line_may_opt_out_only_by_saying_so_on_that_line(self):
        marked = 'setup({"psk": "wired-down-the-line-key"})  # hygiene: allow - length-boundary fixture, not a key\n'
        assert not any("credential" in message for message in messages(hits(marked)))
        #: Without the marker the same value is a finding again: deleting an allowance is never silent.
        assert any("credential" in message for message in messages(hits(marked.split("  #")[0] + "\n")))


class TestANameIsMatchedAsAName:
    def test_the_same_name_spelled_every_way_a_scan_or_an_ocr_spells_it(self):
        """A scan says `ExampleNet-One`, a card reads `ExampleNet One`, a docstring writes `example.net.one`."""
        for spelling in (NAME_NEEDLE, "ExampleNet One", "examplenet_one", "ExampleNet.One", "EXAMPLE NET ONE"):
            result = hits(f"row = {spelling!r}\n")
            assert any("network name" in message for message in blocked(result)), spelling

    def test_a_longer_word_that_contains_the_name_is_not_the_name(self):
        """Otherwise the vendor's own vocabulary becomes a finding, and the gate gets switched off."""
        for spelling in ("ExampleNetwork", "notExampleNetOne", "example-net-one-official"):
            assert not any("network name" in message for message in blocked(hits(f"x = {spelling!r}\n"))), spelling

    def test_a_key_is_refused_even_when_it_looks_like_a_product_word(self):
        result = hits("psk = System76\n", needles={"defaults.network.psk": "System76"})
        assert any("key from defaults.network.psk" in message for message in blocked(result)), result


class TestANameThatIsAlsoAProductWordIsReportedNotRefused:
    """This hub names its network with the manufacturer's own word, and product names are public.

    Refusing every appearance of that word would refuse `system76-power`, the suite under test, the login user and the
    machine's brand - a gate that cries wolf is a gate that gets disabled.  So those matches are printed for a human
    to read, with the reason, instead of being dropped.
    """

    VENDOR_NEEDLES = {"defaults.network.ssid": "System76"}

    def test_the_match_is_reported_rather_than_silently_ignored(self):
        """A bare appearance of the word is reported for a human, because a string cannot tell brand from network."""
        result = hits("the machine is a System76 laptop\n", needles=self.VENDOR_NEEDLES)
        assert asked(result), "a product-word match vanished instead of being reported"
        assert "also this product" in asked(result)[0], asked(result)
        #: And the words built from it are not appearances of the name at all: `system76-power` is a suite and
        #: `System76Power` is a class, and refusing them would make the gate something people switch off.
        assert not hits("handler = System76Power()\n", needles=self.VENDOR_NEEDLES)
        assert not hits("the suite is system76-power\n", needles=self.VENDOR_NEEDLES)

    def test_the_same_word_used_as_a_network_is_still_only_asked(self):
        """Honest about the limit: string matching cannot tell `System76` the network from `System76` the brand."""
        result = hits("ssid = System76\n", needles=self.VENDOR_NEEDLES)
        assert asked(result) and not blocked(result), result

    def test_a_name_that_is_not_a_product_word_is_refused(self):
        result = hits("ssid = ExampleNet One\n")
        assert blocked(result) and not asked(result), result


class TestTheTreeWideGateAgreesWithTheCommitGate:
    """`scripts/check_network_names.py` runs on the whole tree and must not disagree with the commit gate.

    Two gates over the same rule drift: this one kept three hex fragments in its allow-list as literals, which is the
    denylist-in-a-detector mistake it exists to catch, and it invented a second opt-out marker (`check-network-names:
    allow`) so a line could be exempt from one check and guilty of the other.  Both were fixed on 2026-12-30 by matching
    **shapes** - a UUID's 12-character last segment, a decimal run with no letter in it - and by sharing one marker.
    These pins hold both directions: the leak shapes still fire, and the measurement shapes stay quiet.
    """

    def verdict(self, line: str) -> str:
        tree = TREE_GATE
        if tree.SCAN_FLAGS.search(tree.CODE_PROSE.sub("", line)):
            return "scan"
        literal = tree.CREDENTIAL_LITERAL.search(line)
        if literal and not tree.SELF_DECLARING.search(literal.group(1)):
            return "credential"
        inside = {run for match in tree.UUID_SHAPE.finditer(line) for run in tree.HEX_RUN.findall(match.group())}
        for run in tree.HEX_RUN.findall(line):
            if re.search(r"[a-f]", run) and not tree.HEX_ALLOW.search(line) and run not in inside:
                return "hex"
        return "clean"

    def test_a_key_written_as_a_literal_still_fires(self):
        for line in ('psk = "hunterhunter"', 'network.psk: "correct horse battery staple"'):
            assert self.verdict(line) == "credential", line

    def test_a_forced_scan_still_fires_in_both_spellings(self):
        for line in ('run("nmcli dev wifi list --rescan yes")', "nmcli dev wifi rescan"):
            assert self.verdict(line) == "scan", line

    def test_a_digest_shaped_run_still_fires(self):
        assert self.verdict("| the box key | 0123456789abcdef0123456789abcdef |") == "hex"

    def test_prose_that_names_a_flag_is_not_a_command(self):
        """The rule, stated, must not read as the rule broken."""
        assert self.verdict("# the harness never issues ``--rescan``: the card fills in by itself") == "clean"
        assert self.verdict("waiting is the answer to a blank list, not a forced rescan") == "clean"

    def test_a_uuid_and_a_gpt_guid_are_not_digests(self):
        """Both are measured command output the tests quote verbatim, and a UUID's tail is 12 hex characters."""
        assert self.verdict('uuid="bb40a6c3-9edf-494c-b194-27fff9ce64a0"') == "clean"
        assert self.verdict('if lsblk | grep -qi "0fc63daf-8483-477e-8483-94b31f06657b"') == "clean"

    def test_a_run_of_digits_is_a_number(self):
        """`Unrecognized(72057594037927951)` is a keysym mask from a measured reply, and a recorded number."""
        assert self.verdict("x = 72057594037927951  # Unrecognized keysym mask") == "clean"

    def test_both_gates_honour_one_opt_out_marker(self):
        commit_gate = (REPO / "scripts" / "check_staged_secrets.py").read_text()
        tree_gate = (REPO / "scripts" / "check_network_names.py").read_text()
        marker = 'ALLOW = "hygiene: allow"'
        assert marker in commit_gate and marker in tree_gate, "the two gates disagree about how to opt out"

    def test_the_tree_gate_holds_no_hex_fragment_of_its_own(self):
        """The exact regression: the detector remembering three values instead of matching their shape."""
        source = (REPO / "scripts" / "check_network_names.py").read_text()
        for match in re.finditer(r"\b[0-9a-f]{8,}\b", source):
            assert not re.search(r"[a-f]", match.group()), (
                f"the tree gate carries a hex fragment: {match.group()}")


class TestTheGateJudgesTheCommitNotTheWorkingTree:
    # hygiene: allow - this whole file is the gate's own test bench: it feeds the detector the forbidden shapes (a key
    # that does not announce itself, a digest the length of a sha256 prefix, `nmcli ... --rescan yes`) to prove they are
    # refused.  The opt-out is written in this file's docstring, where a reader sees it.
    def test_the_bytes_it_reads_are_the_staged_ones(self):
        """A commit can hold content the working tree no longer has, so the gate reads the staged blob."""
        source = (REPO / "scripts" / "check_staged_secrets.py").read_text()
        assert 'git", "show", f":{path}"' in source, "the gate stopped reading staged bytes"
        assert "worktree_text if args.all else staged_text" in source, "the gate stopped choosing staged over tree"

    def test_the_gate_holds_no_secret_of_its_own(self):
        """The mistake to forbid above all others: a denylist inside the script that looks for denylist entries."""
        source = (REPO / "scripts" / "check_staged_secrets.py").read_text()
        for name, needle in NEEDLES.items():
            assert needle not in source, f"{name} would be copied into the gate itself"
        #: No digest-shaped run.  "Digest-shaped" means hex **with a letter in it**, which is the gate's own definition
        #: and is pinned here so the two agree: without the letter, `Unrecognized(72057594037927951)` - a keysym mask
        #: quoted from a measured X11 reply, and one of the numbers a later run is compared against - fails this pin.
        #: Truncating a recorded measurement to satisfy a rule is not a fix, so the rule is what gets sharpened.
        for match in re.finditer(r"\b[0-9a-f]{12,}\b", source):
            assert not re.search(r"[a-f]", match.group()), (
                f"the gate carries a hex run the length of a digest: {match.group()}")

    def test_the_live_comparison_is_reported_when_it_did_not_happen(self):
        """An unread check must not read as clean: that is the difference between a gate and a ritual."""
        source = (REPO / "scripts" / "check_staged_secrets.py").read_text()
        assert "NO live values compared" in source, "a run without the hub's values would not say so"
        assert "--no-hub given" in source, "the flag that skips the comparison would pass silently"
