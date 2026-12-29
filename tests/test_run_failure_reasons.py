"""A failed item has to arrive with the reason, or a harness crash reads as a product fault.

Measured 2026-12-29 on the deployed hub, run `20261229T042757Z-686942`: the bundle's manifest recorded
`added.sound_output_volume.value` as `failed` with an empty summary, and the collected `run.log` said

    TypeError: int() argument must be a string, a bytes-like object or a real number, not 'dict'

which is a fault in this harness's own volume restore, not in the slider under test.  On the run page the two
kinds of failure were indistinguishable: a red dot, an empty "what the record says", and 121 folders of
evidence about a press that worked.  The reason already existed in the collected log, joined to the item id by
the report's own `Workflow item evidence:` lines, so the hub's job is to carry it - not to write a verdict about
it.
"""
from __future__ import annotations

import json

from hub.render import run as run_page
from hub.store import Store

HOST = "10.17.90.120"
RUN = "20261229T042757Z-686942"

REPORT = """\
============================================================
TEST RESULT REPORT
============================================================
Run ID: 20261229T042757Z-686942
Run status: failed

Pytest summary:
  passed: 28
  failed: 1
  error: 1

Pytest results:
  [PASSED] tests/cosmic-settings/test_sound_balance.py::test_the_balance_row_moves_the_disc_and_the_channels
  [FAILED] tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink

Failures:
  tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink
    TypeError: int() argument must be a string, a bytes-like object or a real number, not 'dict'
  tests/test_sound_restores.py::TestTheSessionReportsItsOwnResidue::test_an_autouse_session_fixture_snapshots_and_rechecks
    TypeError: unsupported operand type(s) for -: 'dict' and 'int'

Workflow item evidence:
  [PASSED] added.sound_balance_works:   <- tests/cosmic-settings/test_sound_balance.py::test_the_balance_row_moves_the_disc_and_the_channels
  [FAILED] added.sound_output_volume.value:   <- tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink
  [FAILED] added.sound_output_volume.press:   <- tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink
"""


def build(tmp_path, log: str | None = REPORT):
    store = Store(tmp_path / "store")
    store.save_run(HOST, RUN, {"run_id": RUN, "host": HOST, "suite": "cosmic-settings",
                               "run_status": "failed", "steps": []})
    bundle = store.run_dir(HOST, RUN) / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps({
        "run_id": RUN, "status": "failed", "summary": {"passed": 28, "failed": 1},
        "tests": [
            {"id": "added.sound_balance_works", "status": "passed", "summary": "channels moved", "evidence": []},
            {"id": "added.sound_output_volume.value", "status": "failed", "summary": "", "evidence": []},
        ]}), encoding="utf-8")
    if log is not None:
        (bundle / "run.log").write_text(log, encoding="utf-8")
    return store


def test_the_reason_for_a_failure_is_read_from_the_log_the_box_wrote(tmp_path):
    report = build(tmp_path).read_report(HOST, RUN)
    assert report["note"] is None
    assert report["reasons"]["tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink"
                        ].startswith("TypeError: int() argument"), report["reasons"]
    assert "dict" in report["reasons"]["tests/test_sound_restores.py::TestTheSessionReportsItsOwnResidue"
                                    "::test_an_autouse_session_fixture_snapshots_and_rechecks"]


def test_an_item_id_reaches_the_test_that_produced_it(tmp_path):
    """Without this join the reason exists in the log and still cannot be shown next to the item."""
    report = build(tmp_path).read_report(HOST, RUN)
    assert report["items"]["added.sound_output_volume.value"] == [
        "tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink"]
    assert "tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_writes_the_sink" not in \
        report["items"].get("added.sound_balance_works", []), "a passed item is not joined to the failing test"


def test_a_report_section_does_not_run_on_forever(tmp_path):
    """The reason belongs to one entry.  Reading past the section would attribute a later line to it."""
    report = build(tmp_path, log=REPORT + "\nArtifacts (3):\n  - items/whatever/frames/001.png\n").read_report(
        HOST, RUN)
    reason = report["reasons"]["tests/cosmic-settings/test_sound_volume.py::test_the_output_volume_row_"
                            "writes_the_sink"]
    assert "001.png" not in reason and reason.endswith("'dict'"), reason


def test_the_reason_appears_beside_the_item_it_explains(tmp_path):
    html = run_page(build(tmp_path), HOST, RUN)
    assert "why pytest said" in html, "the column has to be labelled, or a reader takes it for the hub's opinion"
    assert "int() argument must be a string" in html, ("the harness's own TypeError, visible where the red dot "
                                                       "is")
    assert "not written by this hub" in html or "copied out of the collected" in html, (
        "and it is labelled as a quotation, because the hub is not the thing that decided what the fault was")


def test_a_bundle_without_a_log_says_so_rather_than_showing_no_reason_everywhere(tmp_path):
    store = build(tmp_path, log=None)
    report = store.read_report(HOST, RUN)
    assert report["note"] == "no run.log was collected for this run"
    html = run_page(store, HOST, RUN)
    assert "nothing in the log names this item" in html, ("absence is stated per row, not filled in - and a "
                                                          "missing log is a collection gap, not a clean run")
