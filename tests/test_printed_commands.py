"""Every command the hub tells a person to run, run.

Found while wiring issue #5: the boxes page and the CLI's own tell both said `python3 -m hub identify <address>`, and
that command does not exist.  `hub` is a package with no `__main__`, so it fails before doing anything - "hub is a
package and cannot be directly executed".  The sentence had been on the page for weeks, in a note whose whole purpose
is to tell someone how to fill in a missing machine label, and nobody had tried it.  A page that prints a command is
making a claim about what the hub can do, and criterion 10's rule applies to it: the claim has to be checked against
the thing, not against the sentence.

So these pins collect every `python3 -m <module>` the code and the design doc print, and run each one with `--help`.
`--help` is the narrowest way to prove a command exists: it imports the module, builds the argument parser and exits
before any ssh, any store write or any network - which is what makes it safe to run here.
"""
from __future__ import annotations

import ast
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: `python3 -m <dotted module>` - the module is what has to exist, whatever arguments follow it in prose.
COMMAND = re.compile(r"python3 -m ([a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+)")

#: Printed text worth checking: the hub's own sources (every page string, every startup tell, every CLI message) and
#: the design document a person reads before touching a hub.
SOURCES = ("hub", )
DOCS = ("docs/hub-design.md", )


def commands_in_sources():
    """Every `python3 -m X` that appears in a string literal in `hub/`, keyed by where it was found.

    Reading string literals rather than rendered pages is deliberate: an error branch and a startup tell are both
    things a person ends up reading, and neither needs a fixture store to be checked for a command that exists.
    """
    found: dict[str, list[str]] = {}
    for directory in SOURCES:
        for path in sorted((ROOT / directory).glob("*.py")):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as error:  # a file that does not parse cannot be searched; say so as a finding
                found.setdefault(str(path), []).append(f"<unparseable: {error}>")
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for module in COMMAND.findall(node.value):
                        found.setdefault(str(path), []).append(module)
    return found


def commands_in_docs():
    found: dict[str, list[str]] = {}
    for name in DOCS:
        path = ROOT / name
        for module in COMMAND.findall(path.read_text(encoding="utf-8")):
            found.setdefault(name, []).append(module)
    return found


def test_the_hub_sources_mention_commands_at_all():
    """A gate that searches nothing looks identical to a gate that found nothing."""
    found = commands_in_sources()
    modules = {module for names in found.values() for module in names}
    assert modules, "no `python3 -m` command found in hub/ - either the paths moved or the pages stopped naming commands"
    assert "hub.cli" in modules, "the boxes page tells people to run the hub CLI; that should be in this set"


def test_every_module_a_page_or_message_names_can_be_executed():
    """The whole point: run the command the hub printed, and require it to exist."""
    problems = []
    for path, modules in sorted(commands_in_sources().items()):
        for module in sorted(set(modules)):
            if module.startswith("<"):
                problems.append(f"{path}: {module}")
                continue
            result = subprocess.run([sys.executable, "-m", module, "--help"], cwd=str(ROOT),
                                    capture_output=True, text=True, timeout=120)
            if result.returncode != 0:
                problems.append(f"{path}: `python3 -m {module} --help` exited {result.returncode}: "
                                f"{(result.stderr or result.stdout).strip()[:200]}")
    assert not problems, "\n".join(problems)


def test_the_design_document_names_commands_that_work():
    """A doc is a claim about the product, and this one tells people what to type on a hub."""
    problems = []
    for name, modules in sorted(commands_in_docs().items()):
        for module in sorted(set(modules)):
            result = subprocess.run([sys.executable, "-m", module, "--help"], cwd=str(ROOT),
                                    capture_output=True, text=True, timeout=120)
            if result.returncode != 0:
                problems.append(f"{name}: `python3 -m {module} --help` exited {result.returncode}: "
                                f"{(result.stderr or result.stdout).strip()[:200]}")
    assert not problems, "\n".join(problems)
    names = {module for modules in commands_in_docs().values() for module in modules}
    assert {"hub.serve", "hub.cli"} <= names, \
        f"the doc is supposed to say how to run the hub and its CLI, and names {names}"


def test_the_migration_tells_a_person_a_command_they_can_actually_run(tmp_path):
    """The CLI's own output is a claim too.

    This runs the migration the way a hub operator would - a store whose boxes live in `config.json`, no registry -
    then takes the command out of what the tool printed and runs that.
    """
    import json

    from hub.store import Store
    store = Store(tmp_path)
    store.save_config({"hosts": {"10.17.90.120": {"network": {"interface": "wlp131s0f0"}}}})
    (store.root / "provisioning").mkdir()
    (store.root / "provisioning" / "10.17.90.120.json").write_text(json.dumps({"status": "ok"}), encoding="utf-8")

    env = dict(os.environ, GUI_TESTING_HUB_ROOT=str(tmp_path))
    run = subprocess.run([sys.executable, "-m", "hub.cli", "migrate-boxes"], cwd=str(ROOT), env=env,
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
    assert "10.17.90.120" in run.stdout, run.stdout
    named = COMMAND.findall(run.stdout)
    assert named, f"the migration's tell names no command: {run.stdout}"
    for module in set(named):
        again = subprocess.run([sys.executable, "-m", module, "--help"], cwd=str(ROOT), env=env,
                               capture_output=True, text=True, timeout=120)
        assert again.returncode == 0, f"`python3 -m {module} --help` failed: {again.stderr[:200]}"
