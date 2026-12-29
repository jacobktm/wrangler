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


class TestFrameShapeIdioms:
    """A frame is a numpy array: `.shape` is (height, width) and `.size` is a pixel COUNT.

    Measured 2026-12-29: `probes/sound_apps_rows.py` reported `TypeError: 'int' object is not iterable`
    from `list(frame.size)` - after it had opened the Sound page and the Applications sub-page correctly,
    burning a box window on bookkeeping.  `.size` in a boolean test (`if not crop.size`) is a legitimate
    emptiness check and stays legal; wrapping it in `list(...)` can only mean the shape was meant.
    """

    def test_no_list_of_size_anywhere_in_the_shipped_tree(self):
        import re
        pattern = re.compile(r"list\(\s*\w+(?:\.\w+)*\.size\s*\)")
        offenders = []
        for folder in ("harness", "workflows", "probes", "tests", "hub"):
            for path in (ROOT / folder).rglob("*.py"):
                if "__pycache__" in path.parts:
                    continue
                for number, line in enumerate(path.read_text().splitlines(), start=1):
                    if pattern.search(line):
                        offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
        assert not offenders, ("`list(x.size)` asks for a shape from a pixel count - use x.shape[:2]:\n"
                               + "\n".join(offenders))
