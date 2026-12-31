"""The campaign as a stored record: one PR, many runs, one comparison that moves as the PR is updated.

Issue #1 put the campaign at the centre of the site, and a campaign is not a pair of settings entries: it is one pull
request that outlives its runs.  The branch stays constant while the candidate's package version changes commit hash,
so the record has to say which run is the comparison, which runs are history, and which checklist revision each of
them answered.  These pins hold the parts of that which, if wrong, would make the site's headline number a lie:

* a new candidate joins the **same** campaign and takes over the comparison, while the run that found the regression
  stays reachable (acceptance criterion 10);
* a baseline measured against an older checklist is **refused**, with the two digests named (acceptance criterion 12);
* a campaign can name a baseline picked from history or ask for a fresh one, and the comparison says which (criterion 3);
* any two runs of one checklist compare through the same call a campaign uses (criterion 5);
* the record holds references, not a second copy of the evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

from hub import campaigns
from hub import vocabulary as words
from hub.store import Store

REPO_NAME = "pop-os/cosmic-settings"
BRANCH = "pr-2378"
SUITE = "cosmic-settings"
HOST = "10.17.91.235"
CURRENT_DIGEST = "e384a4b3a81e"

MANIFEST = {"items": [
    {"n": 1, "slug": "net", "checkbox": "Network works.", "section": "Network", "subsection": "", "upstream": True,
     "items": ["network.wifi"], "observed": [], "mode": "automated", "depth": 0, "parent": ""},
    {"n": 2, "slug": "dock", "checkbox": "The dock hides.", "section": "Desktop", "subsection": "Dock",
     "upstream": True, "items": ["dock.autohide"], "observed": [], "mode": "automated", "depth": 0, "parent": ""},
    {"n": 3, "slug": "manual", "checkbox": "The touchpad feels right.", "section": "Input", "subsection": "",
     "upstream": True, "items": [], "observed": [], "mode": "manual", "depth": 0, "parent": ""},
]}


def add_run(store: Store, run_id: str, verdicts: dict[str, str], *, version: str, digest: str = CURRENT_DIGEST,
            build_verdict: str = "matched", suite: str = SUITE, started: str = "2026-12-31T10:00:00+0000",
            host: str = HOST) -> None:
    """One collected run: the meta the hub wrote, and the bundle manifest the verdicts live in."""
    store.save_run(host, run_id, {
        "host": host, "run_id": run_id, "suite": suite, "started": started,
        "build": {"side": "baseline" if digest == CURRENT_DIGEST and "network.wifi" in verdicts and started.endswith(
            "10:00:00+0000") else "candidate", "verdict": build_verdict, "found": {suite: {"installed": version}}},
        "checklist": {"digest": digest, "suites": {suite: {"items": 3}}},
    })
    bundle = store.run_dir(host, run_id) / "bundle"
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / "manifest.json").write_text(json.dumps(
        {"created": started, "tests": [{"id": name, "status": status} for name, status in verdicts.items()]}),
        encoding="utf-8")


def campaign(store: Store) -> dict:
    return campaigns.new_campaign(store, repo=REPO_NAME, branch=BRANCH, suite=SUITE)


def test_two_runs_are_one_campaign_and_the_newest_candidate_wins_the_comparison(tmp_path):
    """Acceptance criterion 10: a PR update joins the same campaign, and the regression's run stays visible.

    The shape is measured rather than invented: a candidate run fails a checkbox, the PR is fixed, a second candidate
    run passes it.  If the campaign keyed on the version, the fix would look like a different piece of work and the
    regression it answered would disappear from the record.
    """
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-a", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~aaaaaaa")
    add_run(store, "run-b", {"network.wifi": "failed", "dock.autohide": "passed"}, version="24.04~bbbbbbb",
            started="2026-12-31T11:00:00+0000")
    add_run(store, "run-c", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~ccccccc",
            started="2026-12-31T12:00:00+0000")

    assert campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-a")["ok"]
    first = campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-b")
    assert first["ok"], first
    second = campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-c")
    assert second["ok"], second

    chosen = campaigns.sides(store, camp["id"])
    assert chosen["candidate"]["run_id"] == "run-c" and chosen["baseline"]["run_id"] == "run-a", chosen
    assert [run["run_id"] for run in chosen["history"]] == ["run-b"], "the superseded run stays in the campaign"

    now = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
    assert now["headline"]["counts"][words.REGRESSION] == 0
    assert now["headline"]["counts"][words.PROVEN] == 2, now["headline"]

    # The run that found the regression is still comparable, and still shows it: that is what a reviewer of the fix
    # needs to see - the change answered a real finding.
    then = campaigns.compare_runs(store, chosen["baseline"], chosen["history"][0], MANIFEST)
    assert [row["n"] for row in then["headline"]["regressions"]] == [1], then["headline"]


def test_a_baseline_measured_against_an_older_checklist_is_refused_by_name(tmp_path):
    """Acceptance criterion 12, and the reason carries both digests.

    The checklist gains an item; a baseline run from before that change answered fewer questions than the candidate
    will, so marking a checkbox "proven" from that pair would compare two different contracts.  Refusing is the
    decision the spec records (11.3), and the message names the revisions so the person knows which run to pick.
    """
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-old", {"network.wifi": "passed"}, version="24.04~old", digest="111111111111")
    add_run(store, "run-new", {"network.wifi": "passed"}, version="24.04~new", digest=CURRENT_DIGEST)
    refused = campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-old", current_digest=CURRENT_DIGEST)
    assert not refused["ok"] and "111111111111" in refused["reason"] and CURRENT_DIGEST in refused["reason"], refused
    assert store.campaign(camp["id"])["baseline"] is None, "a refusal must not half-pick a baseline"
    assert campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-new",
                                     current_digest=CURRENT_DIGEST)["ok"]


def test_a_run_that_never_proved_its_build_cannot_be_a_side_of_a_pair(tmp_path):
    """An unverified run is a real observation and not a side of a comparison - the same rule the index applies."""
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-x", {"network.wifi": "passed"}, version="24.04~x", build_verdict="mismatched")
    refused = campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-x", current_digest=CURRENT_DIGEST)
    assert not refused["ok"] and "mismatched" in refused["reason"], refused


def test_a_run_of_another_checklist_cannot_join_the_campaign(tmp_path):
    """The checklist follows from the package, so a campaign cannot be fed a run of a different one."""
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-power", {"network.wifi": "passed"}, version="1.2~p", suite="system76-power")
    refused = campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-power")
    assert not refused["ok"] and "system76-power" in refused["reason"], refused


def test_a_requested_baseline_is_recorded_as_requested_and_says_the_side_is_unmeasured(tmp_path):
    """Acceptance criterion 3: picked or fresh, the comparison states which, and an unbuilt side is not a result."""
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-b", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~b")
    campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-b")
    campaigns.request_baseline(store, camp["id"])
    answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
    assert answer["baseline"]["source"] == "requested"
    assert answer["state"] == words.CAMPAIGN_DRAFT and "not measured yet" in answer["status_note"], answer
    campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-b", current_digest=CURRENT_DIGEST)
    answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
    assert answer["baseline"]["source"] == "picked" and answer["state"] == words.CAMPAIGN_WAITING_MANUAL


def test_a_history_pair_compares_through_the_same_call(tmp_path):
    """Acceptance criterion 5: an ad hoc comparison is not a second implementation with its own counting rule."""
    store = Store(tmp_path / "store")
    add_run(store, "run-a", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~a")
    add_run(store, "run-b", {"network.wifi": "failed", "dock.autohide": "passed"}, version="24.04~b")
    a = campaigns._run_brief(store, HOST, "run-a")
    b = campaigns._run_brief(store, HOST, "run-b")
    direct = campaigns.compare_runs(store, a, b, MANIFEST)
    assert [row["n"] for row in direct["headline"]["regressions"]] == [1]
    assert direct["headline"]["counts"][words.PROVEN] == 1


def test_the_comparison_reads_the_named_bundles_and_no_other_run_of_the_same_test(tmp_path):
    """Scoping is the claim: a campaign compares two runs, not the newest verdict the store happens to hold.

    The store's item index is newest-first across everything; if a comparison read that, a newer run of the same test
    would silently replace the one the campaign named, and a `proven` would mean "some run passed it somewhere".
    """
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-a", {"network.wifi": "passed"}, version="24.04~a")
    add_run(store, "run-b", {"network.wifi": "failed"}, version="24.04~b")
    add_run(store, "run-newer", {"network.wifi": "passed"}, version="24.04~c",
            started="2027-01-01T09:00:00+0000")
    campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-a", current_digest=CURRENT_DIGEST)
    campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-b")
    answer = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
    assert answer["headline"]["counts"][words.REGRESSION] == 1, \
        "the newer passing run is not part of this campaign, so it cannot turn a regression into a pass"


def test_run_verdicts_read_the_named_bundle_and_fold_the_harness_words(tmp_path):
    """The bundle speaks `passed`/`skipped`/`deselected`/`error`; a comparison speaks verdicts.

    `skipped` and `deselected` become `not run` - nothing was executed - and an unrecognised word becomes `unknown`,
    never a silent pass.  A run that does not exist answers `{}`, which the comparison then calls `no verdict` for
    every line rather than pretending the line was measured and went well.
    """
    store = Store(tmp_path / "store")
    add_run(store, "run-m", {"network.wifi": "deselected", "dock.autohide": "skipped", "added.other": "unheard-of"},
            version="24.04~m")
    assert store.run_verdicts(HOST, "run-m") == {"network.wifi": words.NOT_RUN, "dock.autohide": words.NOT_RUN,
                                                 "added.other": words.UNKNOWN}
    assert store.run_verdicts(HOST, "a-run-that-was-never-collected") == {}


def test_the_record_holds_references_and_never_a_second_copy_of_the_verdicts(tmp_path):
    """The bundle is the evidence; a campaign that cached verdicts would be a second record that can go stale."""
    store = Store(tmp_path / "store")
    camp = campaign(store)
    add_run(store, "run-b", {"network.wifi": "passed", "dock.autohide": "failed"}, version="24.04~b")
    campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-b")
    record = store.campaign(camp["id"])
    assert {"host", "run_id", "version", "checklist_digest"} <= set(record["candidate_runs"][0])
    for key in ("verdicts", "tests", "items", "rows"):
        assert key not in json.dumps(record), f"the campaign record carries {key!r} - a copy of bundle data"
    assert record["candidate_runs"][0]["version"] == "24.04~b"


def test_the_state_comes_from_the_table_and_a_failed_collection_holds_the_campaign(tmp_path):
    """No sides measured means `draft`; a live run means `running`; a failed collect means `error` until retried.

    Section 5.3 asks that a run which fails to collect be a campaign event with a reason and a retry, not a job to
    triage elsewhere - so the state has to carry it, and a later run on that box has to be able to clear it.
    """
    store = Store(tmp_path / "store")
    camp = campaign(store)
    assert campaigns.campaign_comparison(store, camp["id"], MANIFEST)["state"] == words.CAMPAIGN_DRAFT
    add_run(store, "run-a", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~a")
    add_run(store, "run-b", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~b")
    campaigns.choose_baseline(store, camp["id"], host=HOST, run_id="run-a", current_digest=CURRENT_DIGEST)
    campaigns.add_candidate(store, camp["id"], host=HOST, run_id="run-b")
    assert campaigns.campaign_comparison(store, camp["id"], MANIFEST)["state"] == words.CAMPAIGN_WAITING_MANUAL, \
        "the automated lines are proven and the manual line is still open, which is its own state"
    assert campaigns.campaign_comparison(store, camp["id"], MANIFEST, running=True)["state"] \
        == words.CAMPAIGN_RUNNING

    campaigns.record_failure(store, camp["id"], host="10.17.90.120", reason="the box never reported")
    held = campaigns.campaign_comparison(store, camp["id"], MANIFEST)
    assert held["state"] == words.CAMPAIGN_ERROR and "failed to collect" in held["status_note"], held
    assert any("never reported" in event["text"] for event in store.campaign(camp["id"])["events"]), \
        "the failure is an event on the campaign, with its reason"

    add_run(store, "run-c", {"network.wifi": "passed", "dock.autohide": "passed"}, version="24.04~c",
            started="2026-12-31T13:00:00+0000", host="10.17.90.120")
    campaigns.add_candidate(store, camp["id"], host="10.17.90.120", run_id="run-c")
    assert campaigns.campaign_comparison(store, camp["id"], MANIFEST)["state"] == words.CAMPAIGN_WAITING_MANUAL, \
        "the retry arrived, so the campaign is not holding a failure that no longer stands"
