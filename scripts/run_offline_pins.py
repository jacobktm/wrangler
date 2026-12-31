"""Run the hub's render/store pins without pytest: pure logic, temp dirs, no box.

A stand-in for the handful of fixtures these suites use (`store`, `tmp_path`, `monkeypatch`, `no_commands`).  It is
not a test runner and not a substitute for the real pytest run on the lab box - it exists so a page or parser
change is checked against its own assertions before it costs a box window.
"""
import importlib
import inspect
import os
import pathlib
import shutil
import sys
import tempfile
import traceback
import types

#: The repository, taken from where this file sits rather than from a path written into it: a tool that hardcodes one
#: checkout cannot run from a copy, and the mutation harness runs it from a copy on purpose.
REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))


def stub_missing_third_party():
    """A stand-in for a package this workstation does not have, and only when it is genuinely absent.

    `harness.cosmic.*` imports `harness.gui`, which imports `harness.llm_client`, which imports `ollama` at module
    level.  The boxes have that package; this machine does not, so a pin about parsing an `nmcli` line fails to
    import for a reason that has nothing to do with the code under test.  A pin that needed the real client would
    be lying here, so this stub is deliberately empty: it makes the import work and nothing else.
    """
    for name, attrs in (("ollama", {"Client": type("Client", (), {"__init__": lambda self, **kwargs: None})}),):
        try:
            importlib.import_module(name)
        except ModuleNotFoundError:
            module = types.ModuleType(name)
            for attribute, value in attrs.items():
                setattr(module, attribute, value)
            sys.modules[name] = module
            print(f"shim: {name!r} is not installed here, so an empty stand-in was put in its place")


stub_missing_third_party()


_UNSET = object()


class MonkeyPatch:
    """The pytest forms a pin here actually uses, and nothing more.

    `setattr(obj, "name", value)`, the dotted form `setattr("pkg.mod.name", value)`, and `setenv`/`delenv` for the
    environment pins.  Anything else a pin asks for raises rather than being quietly ignored, because a shim that
    does nothing makes a pin pass for the wrong reason.
    """

    def __init__(self):
        self.saved = []
        self.environ_saved = {}

    @staticmethod
    def _resolve_dotted(dotted):
        """The longest importable prefix, then attribute walking - the way pytest does it.

        `harness.cosmic.state.subprocess.run` is an attribute chain, not a module path: `subprocess` is a name
        inside a module.  Importing the whole prefix fails ("is not a package"), which is a shim bug and once
        looked like a pin failure.
        """
        parts = dotted.split(".")
        for cut in range(len(parts) - 1, 0, -1):
            try:
                owner = importlib.import_module(".".join(parts[:cut]))
            except (ImportError, ModuleNotFoundError):
                continue
            for attribute in parts[cut:-1]:
                owner = getattr(owner, attribute)
            return owner, parts[-1]
        raise AssertionError(f"cannot resolve {dotted!r} to an owner and an attribute")

    def setattr(self, target, name=None, value=_UNSET, raising=True):
        if isinstance(target, str):
            # `setattr("pkg.mod.thing", value)`: the owner and the attribute come from the string, and the value is
            # in `name` because pytest allows the two-argument dotted form.  Reading the value out of the wrong
            # slot is how this shim once set an attribute to None and reported a TypeError as a pin failure.
            target, attribute = self._resolve_dotted(target)
            value = name if value is _UNSET else value
            name = attribute
        elif name is None or value is _UNSET:
            raise AssertionError('setattr needs (target, name, value) or ("dotted.name", value)')
        self.saved.append((target, name, getattr(target, name, None)))
        setattr(target, name, value)

    def setenv(self, name, value):
        self.environ_saved.setdefault(name, os.environ.get(name))
        os.environ[name] = value

    def delenv(self, name, raising=True):
        self.environ_saved.setdefault(name, os.environ.get(name))
        os.environ.pop(name, None)

    def undo(self):
        for target, name, value in reversed(self.saved):
            setattr(target, name, value)
        self.saved = []
        for name, value in reversed(list(self.environ_saved.items())):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self.environ_saved = {}


def build_kwargs(fn, tmp, patch, cls=None):
    need = set(inspect.signature(fn).parameters) - {"self"}
    kwargs = {}
    if "tmp_path" in need:
        kwargs["tmp_path"] = pathlib.Path(tmp)
    if "store" in need:
        # A class may declare its own `store` fixture - usually one that seeds a config, as TestThePairJobs does.
        # Calling the plain Store constructor instead hands the test an empty store, and the failure that produces
        # is a shim artifact, not a finding: it once showed up as KeyError 'wanted' in an install record that was
        # only missing because the declaration the fixture saves was never there.
        fixture = getattr(cls, "store", None) if cls is not None else None
        # pytest 9 hands back a FixtureFunctionDefinition (`_fixture_function_marker`, `__wrapped__`); older pytest
        # attached `_pytestfixturefunction`.  Recognising only the old name made this shim fall back to a bare
        # Store and report a KeyError that was its own doing.
        if callable(fixture) and (hasattr(fixture, "_fixture_function_marker")
                                  or hasattr(fixture, "_pytestfixturefunction")):
            inner = getattr(fixture, "__wrapped__", None) or getattr(fixture, "_fixture_function", fixture)
            kwargs["store"] = inner(cls(), **build_kwargs(inner, tmp, patch)[0])
        else:
            kwargs["store"] = importlib.import_module("hub.store").Store(pathlib.Path(tmp) / "store")
    if "monkeypatch" in need:
        kwargs["monkeypatch"] = patch
    if "no_commands" in need:
        worker = importlib.import_module("hub.worker")

        def boom(*a, **k):
            raise AssertionError("a reprovision reached a command: the gate let something through")

        for attr in ("run_command", "remote_value", "reboot_box", "wait_for_ssh", "wait_for_session"):
            patch.setattr(worker, attr, boom)
        kwargs["no_commands"] = None
    #: A parameter this shim cannot supply is reported, not guessed at: these are real pytest fixtures - a session
    #: config, captured stdout, a module-scoped box of synthetic frames - and a stand-in for one would make the pin
    #: assert against something its author never intended.
    return kwargs, sorted(need - set(kwargs))


BOX_ONLY_MODULES = {"cv2", "numpy"}


#: Pins that shell out to a tool this workstation does not have (`pytest` on the box, `ollama`, `cv2`).  Named
#: individually, and printed as a skip with this reason, so the count does not quietly drop a pin.
BOX_ONLY_PINS = {
    "TestSuiteRunningGuard.test_a_bare_pytest_cannot_arm_the_reboot_machinery":
        "the pin runs `python3 -m pytest`, and this workstation has no pytest installed",
}


def _box_only(error: ModuleNotFoundError) -> bool:
    """A pin that needs cv2 or numpy needs a box: this workstation has neither.

    Counted as skipped rather than failed on purpose - a known-absent dependency repeated 40 times a run buries the
    one failure that matters, and `pytest.sh` on a lab box does run these pins.
    """
    return error.name in BOX_ONLY_MODULES


def run_module(name: str) -> tuple[int, int, int]:
    """Every test in one module, and how each turned out: passed, failed, or skipped by this shim.

    A parametrized test is reported as skipped rather than failed, because this shim supplies no parameters - and
    counting one as a failure would train whoever reads the output to ignore it.
    """
    try:
        mod = importlib.import_module(name)
    except ModuleNotFoundError as error:
        # The module itself imports something this workstation has not got (numpy, cv2).  Reported as one skip with
        # the reason and its pin count unknown, rather than as a crash: the failure is in this shim's environment,
        # and on a lab box `pytest.sh` imports and runs the file.  A missing module that is *not* one of those is a
        # real problem, so it is still counted as a failure.
        if _box_only(error):
            print(f"SKIP {name}: the module imports {error.name}, which is not installed here")
            return 0, 0, 1
        raise
    passed = failed = skipped = 0
    for cls_name in sorted(dir(mod)):
        cls = getattr(mod, cls_name)
        if not (inspect.isclass(cls) and cls_name.startswith("Test")):
            continue
        for test_name in sorted(vars(cls)):
            if not test_name.startswith("test_"):
                continue
            fn = getattr(cls, test_name)
            if any(getattr(mark, "name", "") == "parametrize" for mark in getattr(fn, "pytestmark", [])):
                skipped += 1
                print(f"SKIP {cls_name}.{test_name}: parametrized, and this shim supplies no parameters")
                continue
            tmp = tempfile.mkdtemp(prefix="pinrun-")
            patch = MonkeyPatch()
            kwargs, missing = build_kwargs(fn, tmp, patch, cls)
            if missing:
                skipped += 1
                print(f"SKIP {cls_name}.{test_name}: needs the real pytest fixture(s) {', '.join(missing)}")
                patch.undo()
                shutil.rmtree(tmp, ignore_errors=True)
                continue
            key = f"{cls_name}.{test_name}"
            if key in BOX_ONLY_PINS:
                skipped += 1
                print(f"SKIP {key}: {BOX_ONLY_PINS[key]}")
                patch.undo()
                shutil.rmtree(tmp, ignore_errors=True)
                continue
            try:
                fn(cls(), **kwargs)
                passed += 1
            except ModuleNotFoundError as error:
                if _box_only(error):
                    skipped += 1
                    print(f"SKIP {cls_name}.{test_name}: needs a box ({error.name} is not installed here)")
                else:
                    failed += 1
                    print(f"FAIL {cls_name}.{test_name}")
                    traceback.print_exc()
            except Exception:
                failed += 1
                print(f"FAIL {cls_name}.{test_name}")
                traceback.print_exc()
            finally:
                patch.undo()
                shutil.rmtree(tmp, ignore_errors=True)
    # Module-level test functions too.
    for test_name in sorted(dir(mod)):
        if not test_name.startswith("test_"):
            continue
        fn = getattr(mod, test_name)
        if not callable(fn):
            continue
        if any(getattr(mark, "name", "") == "parametrize" for mark in getattr(fn, "pytestmark", [])):
            skipped += 1
            print(f"SKIP {name}.{test_name}: parametrized, and this shim supplies no parameters")
            continue
        tmp = tempfile.mkdtemp(prefix="pinrun-")
        patch = MonkeyPatch()
        kwargs, missing = build_kwargs(fn, tmp, patch)
        if missing:
            skipped += 1
            print(f"SKIP {name}.{test_name}: needs the real pytest fixture(s) {', '.join(missing)}")
            patch.undo()
            shutil.rmtree(tmp, ignore_errors=True)
            continue
        try:
            fn(**kwargs)
            passed += 1
        except ModuleNotFoundError as error:
            if _box_only(error):
                skipped += 1
                print(f"SKIP {name}.{test_name}: needs a box ({error.name} is not installed here)")
            else:
                failed += 1
                print(f"FAIL {name}.{test_name}")
                traceback.print_exc()
        except Exception:
            failed += 1
            print(f"FAIL {name}.{test_name}")
            traceback.print_exc()
        finally:
            patch.undo()
            shutil.rmtree(tmp, ignore_errors=True)
    return passed, failed, skipped


total_pass = total_fail = total_skip = 0
#: The offline-capable suites: everything the hub owns that a pin shim can drive without a Wayland session, a
#: box, or a live network.  Box-side suites (`tests/cosmic-settings/`, harness tests) need real pytest on a lab
#: box, and the workstation refuses to run pytest at all because it carries a global 192.168.* address.
#: Every pin module in `tests/`, discovered rather than listed.  The list used to be hand-written, and four
#: modules written this week (`test_cosmic_launch`, `test_cosmic_state`, `test_network_page_aiming`,
#: `test_network_row_menu`) were not in it: their pins never ran locally, which is how a broken liveness witness
#: sat unnoticed until it was run on a box.  A glob cannot miss a new file.
#:
#: `_pin_loaders` is not a suite: it is the helper the other pins import.
DEFAULT_SUITES = sorted(f"tests.{path.name[:-3]}" for path in REPO.glob("tests/test_*.py")
                        if path.name != "test___init__.py")

for suite in sys.argv[1:] or DEFAULT_SUITES:
    passed, failed, skipped = run_module(suite)
    total_pass += passed
    total_fail += failed
    total_skip += skipped
    print(f"{suite}: {passed} passed, {failed} failed, {skipped} skipped")
print(f"\nTOTAL {total_pass} passed, {total_fail} failed, {total_skip} skipped (parametrized pins need the real pytest run on a lab box)")
#: A runner that always exits 0 is a gate that always opens: the mutation run below reads this exit code to learn
#: whether a pin noticed the code being broken, and a script wrapping this one needs to see red too.
sys.exit(1 if total_fail else 0)
