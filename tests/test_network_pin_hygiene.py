"""Pins on the pins: a network page pin must never reach a radio or a screen.

Found on 2026-12-30 while adding the neighbour rule.  `aim_row`, `open_row_menu` and `reconnect_row` now ask the box
what else is on its air (`scan_neighbours()` → `nmcli dev wifi list`), and the scripted cards in these three modules
stubbed the page but not the scan.  One pin therefore ran a **real** `nmcli` on whatever machine was executing the
tests - which, this workstation being on the lab's Wi-Fi, answered with the real lab's networks, and a pin aiming at
`TestNet Rma` failed because `TestNet Rma 2.4` is a different SSID in that real scan.  Nothing in the failure said a
radio had been read, which is what made it worth pinning: a suite whose offline pins depend on the air their runner
happens to be near produces different verdicts on different machines, and reads as the product being flaky.

The rule these pins hold: any test that drives one of the page's row-clicking verbs builds its card through this
module's scripted-card helper, and those helpers stub the scan as well as the frame.

"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
PIN_FILES = ["tests/test_network_row_menu.py", "tests/test_network_page_aiming.py", "tests/test_network_item.py"]

#: The verbs that read the card, and therefore need a scripted screen **and** a scripted scan.
ROW_VERBS = ("reconnect_row", "aim_row", "open_row_menu")

#: The helpers that script both.  A test may of course stub the two names itself; that is what these helpers do, so
#: requiring the helper is requiring the stub, not a particular spelling.
SCRIPTED_HELPERS = ("on_screen", "patched")


def _functions(path: pathlib.Path):
    tree = ast.parse(path.read_text(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            yield node


def _calls(node: ast.AST, names: tuple[str, ...]) -> list[str]:
    """Attribute names called anywhere inside `node`, e.g. `network_page.reconnect_row` -> `reconnect_row`."""
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Attribute) and func.attr in names:
                found.append(func.attr)
    return found


def _names_used(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _scripting_helpers(path: pathlib.Path) -> set[str]:
    """Names of helpers in this module that stub the box's scan, and so are safe ways to build a card.

    The rule is not "call the helper with this name" but "something in the path from the test to the verb stubbed the
    scan": each module keeps its own scripted-card helper, and a module may legitimately have more than one.
    """
    tree = ast.parse(path.read_text(), filename=str(path))
    helpers = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        text = ast.unparse(node)
        if "scan_neighbours" in text:
            helpers.add(node.name)
    return helpers


class TestThePinsDoNotReadARadio:
    def test_every_row_click_in_the_offline_pins_runs_over_a_scripted_scan(self):
        offenders = []
        for name in PIN_FILES:
            path = ROOT / name
            helpers = _scripting_helpers(path)
            for function in _functions(path):
                verbs = _calls(function, ROW_VERBS)
                if not verbs:
                    continue
                #: The *called attribute* (`network_page.aim_row` -> `aim_row`) and the called bare name, so a helper
                #: reached as `self._hunted(...)` counts as reached.
                called = {child.func.attr for child in ast.walk(function)
                          if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)}
                called |= {child.func.id for child in ast.walk(function)
                           if isinstance(child, ast.Call) and isinstance(child.func, ast.Name)}
                if helpers & called or "scan_neighbours" in ast.unparse(function):
                    continue
                offenders.append(f"{name}:{function.lineno}:{function.name} calls {sorted(set(verbs))} "
                                 f"with no scripted scan (helpers here: {sorted(helpers)})")
        assert not offenders, (
            "a pin clicked a network row without a scripted scan, so the box's own scan (an `nmcli` on whatever "
            f"machine runs the tests) decided the outcome: {offenders}")

    def test_the_scripted_card_stubs_the_scan_and_says_so(self):
        """The helper is the one place the stub lives, and it must stub the scan, not only the frame."""
        text = (ROOT / "tests" / "test_network_row_menu.py").read_text()
        helper = text[text.index("def on_screen("):text.index("class TestWhereTheKebabIs")]
        assert "scan_neighbours" in helper, "on_screen scripts the screen but leaves the scan live"
        aiming = (ROOT / "tests" / "test_network_page_aiming.py").read_text()
        patch = aiming[aiming.index("def patched("):aiming.index("class TestThePageIsTwoLevelsDeep")]
        assert "scan_neighbours" in patch, "patched scripts the screen but leaves the scan live"

    def test_the_scan_the_pins_script_is_a_measured_one(self):
        """Scripted names have to be the names this lab's air was measured carrying, or the neighbour rule is pinned
        against a fiction.  The spellings here are synthetic - the repository carries no real network name - but the
        set, and the shape that makes two of them collide, is the one `nmcli` answered on the box."""
        aiming = (ROOT / "tests" / "test_network_page_aiming.py").read_text()
        block = aiming[aiming.index("LAB_SCAN = ["):]
        block = block[:block.index("]")]
        for name in ("TestNet", "TestNetFront", "TestNet Rma 2.4", "TestNet Rma"):
            assert f'"{name}"' in block, (f"{name!r} is a name this lab's air was measured carrying, and the scripted "
                                          "scan lacks it")
