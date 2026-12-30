"""A run page has to name the code that produced its verdicts, or an A/B claim has no subject.

Measured on the deployed hub on 2026-12-29: run `20261229T104857Z-397ba8` rendered
"code on the box: **not recorded**" although its own `meta.json` recorded the deploy step's output -

    == system76@10.17.90.120
      local code:  210 5d6c780364fbbba7
      box code:    210 5d6c780364fbbba7
      code matches

The cell was reading `meta["versions"]`, which is parsed `apt-cache policy` output (the packages under test) and
has never had a `code_digest` key.  So the field could only ever be blank, and every run in the store displayed a
blank.  These pins use the **real** tails pulled from the hub's own store, because a parser written against an
imagined format is the mistake this project keeps making.
"""
from __future__ import annotations

import json

from hub.render import run as run_page
from hub.store import Store

HOST = "10.17.90.120"
RUN = "20261229T104857Z-397ba8"

#: verbatim from that run's meta.json deploy step, fetched over HTTP from the hub
MATCH_TAIL = ("== system76@10.17.90.120\n"
              "  local code:  210 5d6c780364fbbba7\n"
              "  box code:    210 5d6c780364fbbba7\n"
              "  code matches\n")
MISMATCH_TAIL = ("== system76@10.17.90.120\n"
                 "  local code:  210 5d6c780364fbbba7\n"
                 "  box code:    210 aaaaaaaaaaaaaaaa\n"
                 "  MISMATCH: the box does not hold this checkout - do not trust a run there\n")


def build(tmp_path, steps, versions=None):
    store = Store(tmp_path / "store")
    meta = {"run_id": RUN, "host": HOST, "suite": "cosmic-settings", "run_status": "passed",
            "selection": '-k "time_format"', "steps": steps}
    if versions is not None:
        meta["versions"] = versions
    store.save_run(HOST, RUN, meta)
    bundle = store.run_dir(HOST, RUN) / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps({
        "run_id": RUN, "status": "passed", "summary": {"passed": 6, "failed": 0},
        # A live id from this tree (`test_time_format.py`'s `CHECKLIST` block), because a fixture that names an
        # id the harness has decided it cannot settle teaches the next reader to expect that claim.
        "tests": [{"id": "time.twenty_four_hour_everywhere", "status": "passed",
                   "summary": "the clock reads the new format in Settings, the panel and the lock screen",
                   "evidence": []}]}), encoding="utf-8")
    return store


class TestTheCodeIdentityComesFromTheDeployStep:
    def test_the_digest_the_hub_already_recorded_is_shown(self, tmp_path):
        html = run_page(build(tmp_path, [{"step": "deploy", "rc": 0, "tail": MATCH_TAIL}]), HOST, RUN)
        assert "5d6c780364fbbba7" in html, "the run page must name the code it ran, not say nothing"  # hygiene: allow
        assert "210 files" in html, "the digest is a count plus a hash, and both are what deploy.sh compared"
        assert "they agreed" in html, "the agreement was measured on both ends, so the page may say so"

    def test_a_mismatch_is_named_as_a_mismatch(self, tmp_path):
        """`deploy.sh` refuses and a run should never inherit a quiet pass from a box holding other code."""
        html = run_page(build(tmp_path, [{"step": "deploy", "rc": 1, "tail": MISMATCH_TAIL}]), HOST, RUN)
        assert "aaaaaaaaaaaaaaaa" in html and "MISMATCH" in html  # hygiene: allow - the mismatch fixture's digest
        assert "not a run on the hub" in html, \
            "the reader must be able to see that this box was running different code"

    def test_no_digest_means_no_number_is_invented(self, tmp_path):
        """A run with no deploy digest says so - and package versions never fill the cell."""
        html = run_page(build(tmp_path, [{"step": "driver", "rc": 0, "tail": "run finished"}],
                              versions={"cosmic-settings": {"installed": "1.0.0", "candidate": "1.0.0"}}),
                        HOST, RUN)
        assert "not recorded" in html and "cannot be tied to a checkout" in html, \
            "apt-cache output is not a code identity; borrowing from it is what made this field lie"
