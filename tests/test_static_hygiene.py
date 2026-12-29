"""The shadowing gate, pinned from both directions.

`scripts/check_name_shadowing.py` exists because a name defined twice in one scope compiles, imports, and passes
every other checker: on 2026-12-29 a per-item build cell was added to `hub/render.py` under a name the run page
already used, and the run page silently lost its "this run predates the hub naming a build" sentence while the rest
of the suite stayed green.  A gate that stays silent on the bug it was written for advertises safety it does not
provide, so this file proves the gate **would have said so**, and that it does not cry wolf on the two idioms that
rebind a name on purpose.
"""

from __future__ import annotations

import importlib.util
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("check_name_shadowing",
                                              ROOT / "scripts" / "check_name_shadowing.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


class TestTheShadowingGate:
    def test_the_shipped_tree_has_no_shadowed_name(self):
        targets = ("hub", "harness", "workflows", "tests", "probes", "scripts")
        assert checker.modules(ROOT, targets), "the checker found no modules, which means the paths moved"
        found = checker.check(ROOT, targets)
        assert not found, "\n".join(found)

    def test_the_gate_would_have_caught_the_collision_it_was_written_for(self):
        source = ("def _build_cell(build):\n    return 'run page'\n\n\n"
                  "def _build_cell(entry):\n    return 'item page'\n")
        assert checker.duplicates_in(ast.parse(source)) == ["FunctionDef '_build_cell' defined twice"], \
            "a silent shadow is exactly what this gate exists to catch, so it must still catch it"

    def test_a_property_pair_and_an_overload_stack_are_not_reported(self):
        source = ("class Store:\n"
                  "    @property\n"
                  "    def root(self):\n        return 1\n"
                  "    @root.setter\n"
                  "    def root(self, value):\n        pass\n"
                  "    @staticmethod\n"
                  "    @functools.lru_cache\n"
                  "    def load(name):\n        return name\n")
        assert checker.duplicates_in(ast.parse(source)) == [], \
            "rebinding a name through a decorator is how a property pair *is* written; flagging it would make " \
            "the gate noise rather than a gate"

    def test_two_scopes_may_use_one_name(self):
        source = ("class A:\n    def save(self):\n        pass\n\n\n"
                  "class B:\n    def save(self):\n        pass\n\n\n"
                  "def outer():\n    def helper():\n        pass\n    return helper\n\n\n"
                  "def other():\n    def helper():\n        pass\n    return helper\n")
        assert checker.duplicates_in(ast.parse(source)) == [], \
            "one name in two classes or two functions is ordinary code, not a shadow"

    def test_a_method_redefined_in_the_same_class_is_reported(self):
        """The shape that hides in a test class after a careless paste: two fixtures, one name, last one wins."""
        source = ("class TestThing:\n"
                  "    def store(self, tmp_path):\n        return 1\n"
                  "    def store(self, tmp_path):\n        return 2\n")
        assert checker.duplicates_in(ast.parse(source)) == ["FunctionDef 'store' defined twice"]


def size_wrapper_offenders(tree: ast.AST) -> list[int]:
    """Lines where `list(x.size)` asks a pixel count to be a shape."""
    return [node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "list" and len(node.args) == 1
            and isinstance(node.args[0], ast.Attribute) and node.args[0].attr == "size"]


def indexed_band_offenders(tree: ast.AST) -> list[int]:
    """Lines where `_slider_band(...)["band"]` turns an absent row into a KeyError.

    Both call shapes count: the method (`self._slider_band(...)`) as it appears in the workflow, and the
    bare function as a planted test writes it - a gate that only catches one spelling teaches nothing.
    """
    lines = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Subscript) or not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        name = getattr(func, "attr", None) if isinstance(func, ast.Attribute) else \
            (func.id if isinstance(func, ast.Name) else None)
        if name == "_slider_band" and isinstance(node.slice, ast.Constant) and node.slice.value == "band":
            lines.append(node.lineno)
    return lines


class TestFrameShapeIdioms:
    """A frame is a numpy array: `.shape` is (height, width) and `.size` is a pixel COUNT.

    Measured 2026-12-29: `probes/sound_apps_rows.py` reported `TypeError: 'int' object is not iterable`
    from `list(frame.size)` - after it had opened the Sound page and the Applications sub-page correctly,
    burning a box window on bookkeeping.  `.size` in a boolean test (`if not crop.size`) is a legitimate
    emptiness check and stays legal; wrapping it in `list(...)` can only mean the shape was meant.

    The first version of this pin matched text per line and duly reported **its own docstring and the
    probe's explanatory comment** as offenders - a gate that reads English instead of syntax advertises a
    finding it does not have.  It walks the syntax tree now.
    """

    def test_no_call_wraps_a_size_attribute_in_list(self):
        offenders = []
        for folder in ("harness", "workflows", "probes", "tests", "hub"):
            for path in (ROOT / folder).rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                tree = ast.parse(path.read_text(), filename=str(path))
                offenders.extend(f"{path.relative_to(ROOT)}:{line}"
                                 for line in size_wrapper_offenders(tree))
        assert not offenders, ("`list(x.size)` asks for a shape from a pixel count - use x.shape[:2]:\n"
                               + "\n".join(offenders))

    def test_the_gate_would_have_caught_the_call_that_broke_the_probe(self):
        """Pinned from both directions, the way the shadowing gate in this file is."""
        planted = "def read(frame):\n    return {\"frame\": list(frame.size)}\n"
        assert size_wrapper_offenders(ast.parse(planted)) == [2], (
            "a gate that stays silent on the bug it was written for advertises safety it does not provide")
        legal = ("def read(frame, crop):\n"
                 "    if not crop.size:\n        return None\n"
                 "    return list(frame.shape[:2])\n")
        assert size_wrapper_offenders(ast.parse(legal)) == [], (
            "`if not crop.size` is an emptiness test and stays legal")


class TestAnAbsentRowIsReportedNotCrashed:
    """A locator's "not found" path must return a report, not raise - the way every other call site does.

    Measured 2026-12-29 on the Sound → Applications sub-page: `slider_read("Balance", ...)` died with
    `KeyError: 'band'` because it indexed `_slider_band(...)["band"]`, while an absent row's report carries
    a `note` and no band.  Every other caller of that helper already reads `.get("band")`; the one site that
    indexed turned a missing control into a traceback, which in a run log reads like a broken harness rather
    than a page without that row.
    """

    def test_no_call_site_indexes_the_band_report(self):
        offenders = []
        for path in (ROOT / "workflows").rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            tree = ast.parse(path.read_text(), filename=str(path))
            offenders.extend(f"{path.relative_to(ROOT)}:{line}"
                             for line in indexed_band_offenders(tree))
        assert not offenders, ('read the band report with .get("band") and report a missing row as '
                               "found=False with a note:\n" + "\n".join(offenders))

    def test_the_gate_would_have_caught_the_indexing_that_crashed(self):
        planted = "def read(label):\n    band = _slider_band(label, item_id=x)[\"band\"]\n    return band\n"
        assert indexed_band_offenders(ast.parse(planted)) == [2], "the crash shape, caught"
        legal = "def read(label):\n    row = _slider_band(label, item_id=x)\n    return row.get(\"band\")\n"
        assert indexed_band_offenders(ast.parse(legal)) == [], "the way every other caller reads it"

    def test_the_read_reports_a_missing_row(self):
        source = (ROOT / "workflows" / "cosmic_settings" / "settings.py").read_text()
        body = source.split("def slider_read")[1].split("def slider_value")[0]
        assert 'located.get("band")' in body, "the band is read optionally, so an absent row cannot raise"
        assert '"found": False' in body and "note" in body, (
            "the absent-row path returns the same shape as every other not-found: found False, note named")
