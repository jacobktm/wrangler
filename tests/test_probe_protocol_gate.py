"""The probe-protocol gate, pinned from both directions.

Two failure classes, both real in this repo's history on 2026-12-29 while branch support was being added:

* a hub parser written against a box-side protocol the script does not actually print.  `parse_branch_probe` wanted
  `SOURCE` and `PIN` lines; the first draft of `apt_branch.sh probe` printed neither, and every symptom showed up
  much later as a wrong fact on a page.
* a shell quoting mistake that `bash -n` cannot see.  One echoed word in that same probe contained an apostrophe
  written as `\'`, which closes the quoted word and leaves the rest of the file inside a string: the script ran,
  exited 0, and skipped a whole block of its own output.

The gate must speak on each shape, and must stay silent on the tree as shipped.
"""
from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_probe_protocol",
                                              ROOT / "scripts" / "check_probe_protocol.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

#: The line that broke `apt_branch.sh probe`, kept verbatim so the pin is about the construct and not about a
#: paraphrase of it.  Bash parses this as valid script and runs something else.
SWALLOWING_LINE = ("""    echo "POPDEV-SHORTCUT $(ls /usr/lib/python3/dist-packages/repolib/shortcuts/popdev.py 2>/dev/null \\\n"""
                   """                              | head -1 || echo 'not in this box\\'s repolib')"\n"""
                   """    echo "-- configured popdev sources"\n""")


#: The partner pair, kept truthful so a test about one pair is not drowning in reports about the other.
PARTNER_SCRIPT = '#!/usr/bin/env bash\necho "MARK ok"\n'
PARTNER_READER = 'RESTART_KEYS = ("MARK",)\ndef parse_witness(t):\n    return {}\n'


def stub_tree(tmp_path: pathlib.Path, *, script_body: str, keys: str = '("UNIT",)') -> pathlib.Path:
    """A minimal complete pair: a script, a reader naming its keys, and a silent partner pair.

    `check` walks every declared pair, so a test that wants one pair to speak has to give the other pair something
    truthful to say as well - otherwise the run reports a missing file and the test ends up asserting about the
    wrong thing.
    """
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "hub").mkdir(exist_ok=True)
    (tmp_path / "scripts" / "apt_branch.sh").write_text(script_body, encoding="utf-8")
    (tmp_path / "scripts" / "restart_effect.sh").write_text(PARTNER_SCRIPT, encoding="utf-8")
    (tmp_path / "hub" / "store.py").write_text(f"BRANCH_PROBE_KEYS = {keys}\n"
                                               "def parse_branch_probe(t):\n    return {}\n", encoding="utf-8")
    (tmp_path / "hub" / "restarts.py").write_text(PARTNER_READER, encoding="utf-8")
    return tmp_path


class TestTheProtocolPairs:
    def test_the_shipped_tree_passes(self):
        """The check is not allowed to bless itself: it must be silent on the real files it is wired to."""
        assert checker.check(ROOT) == [], checker.check(ROOT)

    def test_a_key_the_reader_names_must_be_printed_by_the_producer(self, tmp_path, monkeypatch):
        """The defect that started this: a parser reading a key its script never emits."""
        tree = stub_tree(tmp_path, script_body='#!/usr/bin/env bash\necho "CODENAME jammy"\n',
                         keys='("CODENAME", "SOURCE")')
        monkeypatch.setattr(checker, "ROOT", tree)
        problems = [problem for problem in checker.check(tree) if "SOURCE" in problem]
        assert len(problems) == 1, checker.check(tree)
        assert "never prints 'SOURCE'" in problems[0] and "protocol gap" in problems[0]

    def test_a_reader_that_names_no_keys_is_itself_a_problem(self, tmp_path, monkeypatch):
        """An undeclared key list makes the pair unverifiable, which is the same mistake in a quieter form."""
        tree = stub_tree(tmp_path, script_body="#!/usr/bin/env bash\necho ok\n")
        (tree / "hub" / "store.py").write_text("def parse_branch_probe(t):\n    return {}\n", encoding="utf-8")
        (tree / "hub" / "restarts.py").write_text("def parse_witness(t):\n    return {}\n", encoding="utf-8")
        monkeypatch.setattr(checker, "ROOT", tree)
        problems = checker.check(tree)
        assert any("declares no BRANCH_PROBE_KEYS" in problem for problem in problems), problems
        assert any("declares no RESTART_KEYS" in problem for problem in problems), problems

    def test_indented_sub_keys_count_as_printed(self, tmp_path, monkeypatch):
        """This project's scripts indent sub-keys under a package line; the check reads them as emissions."""
        tree = stub_tree(tmp_path, script_body="#!/usr/bin/env bash\n  printf '  UNIT pkg=%s\\n' \"$pkg\"\n")
        monkeypatch.setattr(checker, "ROOT", tree)
        assert checker.check(tree) == [], checker.check(tree)

    def test_a_key_injected_by_sed_counts_as_printed(self, tmp_path, monkeypatch):
        """`apt-manage --help | sed 's/^/VERSION /'` really does emit the key, and the check has to know that."""
        tree = stub_tree(tmp_path, script_body="#!/usr/bin/env bash\napt-manage --help | sed 's/^/VERSION /'\n",
                         keys='("VERSION",)')
        monkeypatch.setattr(checker, "ROOT", tree)
        assert checker.check(tree) == [], checker.check(tree)


class TestTheQuotingGate:
    def test_the_line_that_swallowed_a_block_is_flagged(self):
        """Pinned against the real text: an apostrophe written `\'` inside single quotes ends the word early."""
        hits = checker.shell_quoting_risks(SWALLOWING_LINE)
        assert hits, "the construct that skipped the probe's own output must not pass silently"
        assert any("escaped apostrophe" in why for _line, why in hits), hits

    def test_an_apostrophe_in_a_double_quoted_word_is_left_alone(self):
        """The house style is fine: prose apostrophes inside double quotes are not quoting errors."""
        assert checker.shell_quoting_risks('echo "the box\'s own answer is the only authority"\n') == []

    def test_a_quoted_program_spanning_lines_is_allowed_for_awk_and_sed(self):
        """The repo writes awk inline across lines; flagging that would bury the signal in noise."""
        text = """awk -v b="$short" '
    /^ {5}[^ ]+ [0-9]+$/ { ver = $2; next }
' <<< "$policy"
"""
        assert checker.shell_quoting_risks(text) == []

    def test_a_string_spanning_lines_in_an_echoed_word_is_flagged_with_the_range(self):
        """The consequence is named: the lines between were part of a string, never commands."""
        text = ("echo \"value $(echo 'unterminated\n"
                "    echo \"-- sources\"\n"
                "    found=0\n"
                "' )\"\n")
        hits = checker.shell_quoting_risks(text)
        assert hits, "a single-quoted word that runs past its line is the whole bug"
        assert "did not close until line 4" in hits[0][1], hits

    def test_an_unclosed_quote_is_reported_once_at_where_it_opened(self):
        hits = checker.shell_quoting_risks('echo "a"\nprintf \'forever\n')
        assert hits and hits[-1][0] == 2 and "never closed" in hits[-1][1], hits
