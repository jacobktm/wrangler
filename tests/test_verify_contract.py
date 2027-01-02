"""What `harness.gui.locate` does when the caller's `verify` breaks its contract.

Measured 2027-01-02, run `20270102T003052Z-27c654` on the 24.04 lab box, on the campaign's candidate build.  One
item's recorded failure was:

    tests/cosmic-settings/test_display_overlap_gap.py::test_dragging_one_tile_onto_another_does_not_stack_the_outputs
        TypeError: cannot unpack non-iterable bool object

That is not a statement about the Displays page.  `locate(frame, path, description, region=…, verify=…)` documents
`verify(x, y)` as returning `(ok, detail)`, and that test's callback returned a bare bool, so the unpacking inside
the locator raised.  The same shape was in `tests/cosmic-settings/test_bluetooth_pair.py`, whose recorded summary
also said `located={found is not None}` - a sentence that is always true, because `locate` is documented never to
raise and returns `{"aim": None, …}` when it cannot aim.  So a caller that guarded on `is None` had a guard that
could never fire, and a failed aim fell through to an assertion against an empty outcome: a pass with no drag in it.

Both call sites are fixed.  These pins hold the mechanism that keeps the next one from being misfiled as a product
fault: a malformed `verify` answer is recorded as `harness_fault` and the aim is refused, rather than raising a
`TypeError` that the run record attributes to whatever page was on screen.

What these pins cannot prove: that the two fixed callbacks aim correctly on a real page.  Both items need a desktop,
and no offline run can reach one - see `docs/run-record-2026-12-27.md` for the box-side measurements.
"""
from __future__ import annotations

import importlib

#: The module, not the function: `harness.gui` re-exports the function `locate` under the module's own name, so a
#: plain `from harness.gui import locate` binds the function and patching its collaborators then fails.
locate_module = importlib.import_module("harness.gui.locate")

CANDIDATE = {"id": "c1", "x": 100, "y": 50, "box": [90, 40, 20, 20]}


def drive(verify, *, candidates=(CANDIDATE,), named=1, fallback=(), max_rounds=1, max_model_calls=0):
    """One call to `locate` with the perception replaced, so the aim/verify loop is what runs."""
    original = (locate_module.region_candidates, locate_module.name_candidates_with_ocr)
    locate_module.region_candidates = lambda frame, region, **_kw: ([dict(item) for item in candidates], "sheet.png")
    locate_module.name_candidates_with_ocr = lambda frame, cands: named
    try:
        return locate_module.locate(None, "/tmp/opencode/not-a-real-frame.png", "the control",
                                    region=[0, 0, 400, 300], verify=verify, fallback=fallback,
                                    max_rounds=max_rounds, max_model_calls=max_model_calls)
    finally:
        (locate_module.region_candidates, locate_module.name_candidates_with_ocr) = original


class TestAVerifyThatBreaksItsContractIsNamed:
    def test_a_bare_bool_is_recorded_as_this_projects_fault_rather_than_raising(self):
        """The exact shape from the run: `verify` returned `True`."""
        result = drive(lambda x, y: True)
        assert result["aim"] is None, f"a malformed answer must not be taken as an aim: {result}"
        assert "verify callback returned bool" in str(result.get("harness_fault") or ""), result
        assert "not a statement" in str(result.get("note") or ""), result.get("note")
        assert "cannot unpack" not in str(result), \
            "the record must not read like a Python crash attributed to the page"

    def test_the_raw_answer_is_kept_so_the_caller_can_be_fixed_from_the_record(self):
        result = drive(lambda x, y: [False])
        rounds = result["rounds"][-1]
        assert "reply" in (rounds.get("verify") or {}), rounds
        assert "[False]" in str(rounds["verify"]["reply"]), rounds["verify"]
        assert "tuple of 1 item" not in str(result["harness_fault"]), result["harness_fault"]
        assert "list of 1 item(s)" in str(result["harness_fault"]), result["harness_fault"]

    def test_a_wrong_length_tuple_is_named_by_its_length(self):
        result = drive(lambda x, y: (True, {}, None))
        assert "tuple of 3 item(s)" in str(result.get("harness_fault") or ""), result

    def test_the_fallback_points_are_guarded_the_same_way(self):
        """A caller that broke the contract does so at its fallback points too, and that path used to raise as well."""
        result = drive(lambda x, y: False, named=0, max_rounds=2, fallback=[("proven point", 200, 60)])
        assert "harness_fault" in result, result
        assert "verify callback returned bool" in str(result["harness_fault"]), result
        assert result["aim"] is None, result

    def test_a_detail_that_is_not_a_mapping_is_kept_as_a_detail(self):
        """`(True, "the row reacted")` is a wrong shape but a real observation: kept, not crashed on."""
        result = drive(lambda x, y: (True, "the row reacted"))
        assert result["aim"] == [100, 50], result
        assert result["rounds"][-1]["verify"]["detail"] == "the row reacted", result["rounds"][-1]

    def test_a_two_item_list_is_accepted_as_the_pair_it_meant_to_be(self):
        result = drive(lambda x, y: [True, {"how": "measured"}])
        assert result["aim"] == [100, 50], result
        assert result["rounds"][-1]["verify"]["how"] == "measured", result["rounds"][-1]


class TestTheGoodPathStillWorks:
    """The guard must not swallow a correct `verify` that simply reports a failed aim."""

    def test_a_refused_aim_still_moves_on_to_the_callers_fallback_points(self):
        result = drive(lambda x, y: (x == 200, {"note": "only the caller's proven point answers"}),
                       named=1, max_rounds=2, fallback=[("proven point", 200, 60)])
        assert result["aim"] == [200, 60], result
        assert "harness_fault" not in result, result

    def test_a_verified_candidate_is_accepted_without_a_model_call(self):
        result = drive(lambda x, y: (True, {"note": "the control answered"}))
        assert result["aim"] == [100, 50] and result["source"] == "ocr+geometry", result
        assert result["model_calls"] == 0, result
