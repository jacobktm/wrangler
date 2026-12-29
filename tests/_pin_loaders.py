"""Load the repo-root `conftest.py` by path, for the pins that test its hooks.

`import conftest` is ambiguous in this tree and the ambiguity is not harmless: pytest imports a conftest per
directory, so `conftest` names whichever one was imported first.  Measured 2026-12-29 running the whole
offline selection on a lab box - five tests failed, four of them (`test_local_guard.py` twice,
`test_run_report.py` twice) with

    AttributeError: module 'conftest' has no attribute 'pytest_runtest_setup'

because the name had bound `tests/cosmic-settings/conftest.py`, which defines `pytest_runtest_makereport` and
no configure/setup hooks at all.  The hooks under test are in the **root** conftest.  Loading it by path makes
the pin test the file it means, whatever order pytest happened to import conftests in - the same reason the
picker pins load their box-only module by path instead of by name.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_NAME = "root_conftest_under_test"


def load_root_conftest():
    """The repo-root `conftest.py` as a module, by path - not by the ambiguous name `conftest`."""
    if MODULE_NAME in sys.modules:
        return sys.modules[MODULE_NAME]
    path = ROOT / "conftest.py"
    spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE_NAME] = module
    spec.loader.exec_module(module)
    return module
