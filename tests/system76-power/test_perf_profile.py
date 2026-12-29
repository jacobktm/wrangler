import pytest

from workflows.system76_power import System76PowerCLIWorkflow

#: Which lines of upstream `TESTING.md` this file is evidence for, written as the upstream text verbatim.
#:
#: `scripts/checklist_join.py` joins coverage to a checkbox only through a declaration like this one, or a verbatim
#: quote in the module docstring - never by row position.  A positional join is what once attached coverage to the
#: wrong system76-power lines: the old parse dropped upstream's two `- [ ] Laptop with switchable graphics:` parent
#: lines, so every line after them was off by one or more.
#:
#: `CHECKLIST` means the listed ids' verdicts settle the line.  `CHECKLIST_OBSERVED` means they looked at the area
#: and settle nothing - querying `switchable` tells you the machine has switchable graphics, not that a transition
#: worked - and only `CHECKLIST` entries can mark a checkbox proven in the QA export.
#:
#: Where the harness records one verdict for a whole walk (the twelve GUI graphics transitions share the id
#: `gui.graphics_transitions`), that one id is declared against all twelve lines, because one result genuinely
#: settles all twelve and pretending otherwise would invent twelve ids no bundle emits.
CHECKLIST = {
    "Power profiles can be queried and set": ["cli.power_profiles_can_be_queried_and_set"],
}

CHECKLIST_OBSERVED = {}

__all__ = ["test_get_perf_profile_returns_valid_profile"]

VALID_PERF_PROFILES = frozenset({"battery", "balanced", "performance"})


@pytest.fixture(scope="module")
def system76_workflow(artifacts):
    return System76PowerCLIWorkflow(artifacts=artifacts)


def test_get_perf_profile_returns_valid_profile(system76_workflow: System76PowerCLIWorkflow) -> None:
    result = system76_workflow.query_profile(item_id="cli.power_profiles_can_be_queried_and_set")
    assert result.success
    assert result.data["profile"] in VALID_PERF_PROFILES
