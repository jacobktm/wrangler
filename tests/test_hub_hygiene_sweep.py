"""Pins on the hub-side hygiene sweep, driven offline with a scripted needles file and a scripted checkout.

`scripts/hub_check_repo_hygiene.py` is the one gate that runs where the secrets are kept - on the hub, reading its own
settings - which also made it the one gate with no pins at all: nothing on this workstation could exercise it, so its
verdict went unread by anyone who was not standing on the hub.  Measured there on 2027-01-02 (issue #7), that verdict
was wrong in a way only the summary line showed.  This lab's `defaults.network.ssid` is 8 characters long and is the
vendor's own name, and the checkout carries that exact string 149 times in 42 files - in import lines, class names and
page copy.  The sweep printed 146 findings, which is not a security result but noise, and noise teaches a person to
skim the sweep.  The fix these pins hold: a name the repository would write on purpose is declared once, as a
collision, and the sweep says it was blind rather than reporting findings it cannot stand behind.

Everything here is a scripted fixture: the needles are handed in through `--needles-file` (the same interface the hub
uses) and the checkout is a directory of text files in `tmp_path`.  No hub settings are read, and the fixture values
say they are fixtures, because a gate that protects a secret has to be testable without the secret.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "hub_check_repo_hygiene.py"


def _load_sweep():
    """The sweep module, taken by path: `scripts/` is a folder of entry points, not a package."""
    spec = importlib.util.spec_from_file_location("hub_check_repo_hygiene", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: Self-declaring fixtures.  The name gate's own rule is that a written-down credential has to say it is not real,
#: and this file would be a hypocrite if it broke that rule about the thing it tests.
NAME = "not-a-real-ssid-zephyr"
KEY = "not-a-real-key-placeholder"
VENDOR = "System76"


def run(tmp_path: pathlib.Path, needles: dict[str, str] | None, *, repo: pathlib.Path,
        write_file: bool = True) -> subprocess.CompletedProcess:
    """Runs the sweep against a scripted needles file and a scripted checkout."""
    held = tmp_path / "needles.json"
    if write_file:
        held.write_text(json.dumps(needles if needles is not None else {}), encoding="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), "--needles-file", str(held), "--repo", str(repo)],
                          capture_output=True, text=True, timeout=180)


def checkout(tmp_path: pathlib.Path, files: dict[str, str]) -> pathlib.Path:
    repo = tmp_path / "checkout"
    for name, body in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return repo


class TestTheSweepReportsWhatItFound:
    def test_a_name_that_appears_in_the_checkout_is_reported_with_file_and_line(self, tmp_path):
        repo = checkout(tmp_path, {"hub/settings.py": f'SSID = "{NAME}"\nX = 1\n'})
        done = run(tmp_path, {"defaults.network.ssid": NAME}, repo=repo)
        assert done.returncode == 1, done.stdout
        assert "FIND  hub/settings.py:1" in done.stdout, done.stdout

    def test_the_excerpt_never_carries_the_value_it_matched(self, tmp_path):
        """The script promises to print no value and no digest; the matched line used to be printed whole.

        A sweep for a ten-character passphrase that quotes the line it matched prints the passphrase - in the
        terminal, in the transcript, and in anything that records either.  The finding is the file and the line.
        """
        repo = checkout(tmp_path, {"box/setup.sh": f'sudo nmcli dev wifi con "{KEY}"\n'})
        done = run(tmp_path, {"defaults.network.psk": KEY}, repo=repo)
        assert done.returncode == 1, done.stdout
        assert "FIND  box/setup.sh:1" in done.stdout and "key" in done.stdout, done.stdout
        assert KEY not in done.stdout + done.stderr, "the sweep printed the key it was looking for"
        assert "[value hidden]" in done.stdout, done.stdout

    def test_a_key_is_swept_for_even_when_the_checkout_is_full_of_vendor_words(self, tmp_path):
        repo = checkout(tmp_path, {"a.py": f"from handlers.{VENDOR.lower()}_power import {VENDOR}Power\n"
                                           f'WIFI = "{KEY}"\n', "b.md": f"# {VENDOR} testing hub\n"})
        done = run(tmp_path, {"defaults.network.psk": KEY, "defaults.network.ssid": VENDOR}, repo=repo)
        assert "1 match(es)" in done.stdout, done.stdout
        assert "FIND  a.py:2" in done.stdout, done.stdout


class TestTheSweepSaysWhenItIsBlind:
    def test_a_name_the_checkout_writes_on_purpose_is_declared_once_not_once_per_line(self, tmp_path):
        repo = checkout(tmp_path, {f"{n}.py": f"from handlers.{VENDOR.lower()}_power import {VENDOR}Power\n"
                                   f"h = {VENDOR}()\n"
                                   for n in ("a", "b", "c")})
        done = run(tmp_path, {"defaults.network.ssid": VENDOR}, repo=repo)
        assert done.returncode == 3, f"a blind sweep is neither clean (0) nor a leak (1): {done.stdout}"
        declared = [line for line in done.stdout.splitlines() if line.startswith("COLLIDE")]
        assert len(declared) == 1, f"the collision is declared once, not once per line or twice per run: {declared}"
        assert "0 match(es)" in done.stdout and "FIND" not in done.stdout, \
            f"six vendor mentions are not six findings: {done.stdout}"
        assert "6 occurrence(s) in 3 file(s)" in declared[0], \
            "the collision still says how big the blind spot is: " + declared[0]

    def test_the_blind_verdict_names_the_change_that_would_help_and_where_it_belongs(self, tmp_path):
        repo = checkout(tmp_path, {"a.py": f"class {VENDOR}Power:\n    pass\n"})
        done = run(tmp_path, {"defaults.network.ssid": VENDOR}, repo=repo)
        assert "named something this checkout would never write" in done.stdout, done.stdout
        assert "a change to the network, not to the checkout" in done.stdout, \
            "the remedy must not read as 'delete the vendor names from the repository'"

    def test_a_key_built_out_of_an_ordinary_word_is_named_as_a_weak_key_and_still_a_finding(self, tmp_path):
        """Keys are never excused by the vocabulary rule: containment there is a fault, not an ambiguity.

        The value here is `not-a-real-system76-lab` - a fixture, but shaped like the mistake: a passphrase a person
        could actually type, built from a word this lab already writes everywhere.
        """
        weak = f"not-a-real-{VENDOR.lower()}-lab"
        repo = checkout(tmp_path, {"setup.sh": f'psk="{weak}"\n'})
        done = run(tmp_path, {"defaults.network.psk": weak}, repo=repo)
        assert "FIND  setup.sh:1" in done.stdout, done.stdout
        assert "WEAK" in done.stdout and "system76" in done.stdout, \
            f"a key made of an ordinary word is worth saying out loud, without printing it: {done.stdout}"
        assert weak not in done.stdout, done.stdout
        assert done.returncode == 1, done.stdout

    def test_the_rule_that_decides_this_is_blunt_on_purpose(self):
        sweep = _load_sweep()
        assert sweep.indistinguishable(VENDOR.lower()) == "system76"
        assert sweep.indistinguishable(f"{VENDOR.lower()}-lab") == "system76", \
            "a name built out of the vendor word is just as unsweepable"
        assert sweep.indistinguishable(NAME) is None
        assert sweep.indistinguishable("7") is None, "a single character is not a value worth a collision verdict"


class TestAnUnreadSweepIsNeverClean:
    def test_the_store_root_is_refused_by_name_not_by_an_exception(self, tmp_path):
        """Pointing at the folder instead of the settings file is a usage mistake, and it was made twice.

        Measured on the hub 2027-01-02: `--store=/srv/hub-store/wrangler` (the store root) answered
        `could not read the hub's settings: IsADirectoryError`.  The exit code was right and the sentence was not: a
        reader cannot tell from an exception class which path to pass, and a hygiene gate whose failure reads as
        bad luck gets re-run until it appears to pass.
        """
        root = tmp_path / "store"
        (root / "runs").mkdir(parents=True)
        done = subprocess.run([sys.executable, str(SCRIPT), "--store", str(root),
                               "--repo", str(tmp_path / "checkout")],
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 2, done.stdout
        assert "is a folder, not the settings document" in done.stdout, done.stdout
        assert "config.json" in done.stdout, "the sentence has to name what to point at: " + done.stdout
        assert "0 match" not in done.stdout, "a sweep that read nothing must not print a tally: " + done.stdout

    def test_a_missing_needles_file_stops_the_sweep_rather_than_passing_it(self, tmp_path):
        repo = checkout(tmp_path, {"a.py": "x = 1\n"})
        done = run(tmp_path, None, repo=repo, write_file=False)
        assert done.returncode == 2, done.stdout
        assert "nothing was compared" in done.stdout, done.stdout

    def test_a_hub_that_handed_over_no_values_gives_an_empty_question_not_a_pass(self, tmp_path):
        repo = checkout(tmp_path, {"a.py": "x = 1\n"})
        done = run(tmp_path, {}, repo=repo)
        assert done.returncode == 0 and "empty question" in done.stdout, done.stdout

    def test_the_directories_a_checkout_keeps_for_itself_are_not_swept(self, tmp_path):
        repo = checkout(tmp_path, {"__pycache__/a.cpython-312.pyc": f"compiled {NAME}\n", "keep.py": f"{NAME}\n"})
        done = run(tmp_path, {"defaults.network.ssid": NAME}, repo=repo)
        assert done.stdout.count("FIND") == 1, done.stdout
        assert "__pycache__" not in done.stdout, done.stdout
