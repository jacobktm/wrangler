"""What a campaign is, derived from the records - never stored as a new object.

Asked on 2026-12-29 what the hub's top level should be, and the answer was not "runs" or "checklists" but
<b>the pair</b>:

    the A/B pair / campaign. Top level is the comparison itself: candidate branch vs baseline, per package
    version. Everything hangs off "what changed between these two builds".

That is a different paradigm from the one the hub was built with, which was one table per entity in `store.py` -
runs, items, jobs, boxes - and made a reader navigate between tables to assemble a comparison in their head.  A
campaign makes the comparison the thing you open, and runs, boxes and jobs become attributes of it.

Why "derived" and not a new record: a campaign is not an event someone creates, it is a relationship between two
declared builds and the verdicts measured on each.  The hub already holds all three - `targets.<suite>.<side>` in
its settings, `meta.build` on every run (the side, and whether the box's own `apt-cache policy` answer confirmed
it), and the item index.  Storing a fourth copy would create something that can be out of date, which is the one
job a derived view exists to avoid.  Everything here is a function of the store, so it cannot drift.

The rules this module inherits, and where they come from:

* A verdict joins a side only when its run was verified to be on that build.  That is
  :func:`hub.builds.pair_state`'s rule, and it is not reimplemented or overridden here.
* An item with a verdict on one side only is a single observation, not a comparison.  It is counted in its own
  column and never folded into "same" or into a delta.
* Verdicts are `passed`, `failed` or `unknown` (plus `skipped`/`error` as the harness records them).  The pair
  words here - `same`, `worse on B`, `better on B`, `one side only`, `neither side`, `not comparable` - describe
  a **pair of recorded verdicts**, and a page that shows them says so beside them.
* Absence is written as absence.  A campaign with nothing paired reports `nothing is paired yet`, never "no
  regressions": the second is a claim about the software and the first is a fact about the lab.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from hub.builds import SIDE_LABEL, SIDES
from hub.store import Store

#: The pair states, in the order a page lists them, worst-first for the reader deciding what to look at.
#: Each one is a statement about two recorded verdicts, never a verdict itself.
PAIR_STATES = ("worse on B", "better on B", "not comparable", "same", "one side only", "neither side")

#: Verdicts that mean "this side did not settle it", so they can never make a delta.  `unknown` is the harness
#: recording that it could not tell; `skipped` that it declined to measure; `error` that its own code failed.
#: Treating any of those as a fail would turn a harness fault into a product finding, and treating it as a pass
#: would be worse.
UNSETTLED = ("unknown", "skipped", "error", "not_run", "")


def verdict_of(entry: Any) -> str:
    """One side's recorded verdict, as text, with no default.

    There is deliberately no `or "unknown"` here: `pair_state` uses `None` to mean "no verdict on this side", and
    collapsing that into `"unknown"` would make "not measured" and "measured and inconclusive" the same fact.
    """
    if not entry:
        return ""
    return str(entry.get("verdict") or "")


def pair_result(sides: dict[str, Any]) -> tuple[str, str]:
    """What two sides say together, and why in one short reason.

    Returns a state from :data:`PAIR_STATES` plus the reason a table can print beside it.  The reason is not
    decoration: `same` for two failures and `same` for two passes are different situations, and a reader scanning
    a delta table should not have to open a row to find out which they are looking at.
    """
    a, b = sides.get("baseline"), sides.get("candidate")
    va, vb = verdict_of(a), verdict_of(b)
    if not a and not b:
        if sides.get("unattributed"):
            return "neither side", "a verdict exists, but its run never proved which build it was taken on"
        return "neither side", "no verified verdict on either build"
    if not a or not b:
        missing = "baseline (A)" if not a else "candidate (B)"
        return "one side only", f"{missing} has not been measured on a verified build"
    if va in UNSETTLED or vb in UNSETTLED:
        return "not comparable", f"A recorded {va or 'nothing'}, B recorded {vb or 'nothing'}"
    if va == vb:
        return "same", f"both recorded {va}"
    if va == "passed" and vb == "failed":
        return "worse on B", "passed on A, failed on B"
    if va == "failed" and vb == "passed":
        return "better on B", "failed on A, passed on B"
    return "not comparable", f"A recorded {va}, B recorded {vb}"


def side_facts(store: Store, suite: str, runs: list[dict[str, Any]],
               document: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Per side: what this hub declares, which builds the store actually saw, and which runs say so.

    `declared` is the hub's belief (`targets.<suite>.<side>`), `seen` is what a box answered on the runs that
    were verified against it.  They are kept apart on purpose: a side can be declared at one version and have
    been measured at an older one, and a campaign page that showed only the declaration would describe a
    comparison nobody ran.
    """
    from hub import builds

    document = store.load_config() if document is None else document
    out: dict[str, dict[str, Any]] = {}
    for side in SIDES:
        declared = builds.declared(document, suite, side)
        seen: dict[str, dict[str, Any]] = {}
        unverified = 0
        for meta in runs:
            build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
            if str(build.get("side") or "") != side:
                continue
            if str(build.get("verdict") or "") != "matched":
                unverified += 1
                continue
            subject = str(build.get("subject") or builds.subject_for(suite))
            found = build.get("found") or {}
            state = found.get(subject)
            version = ""
            if isinstance(state, dict):
                version = str(state.get("installed") or "")
            elif state:
                version = str(state)
            if not version:
                version = str((build.get("expected") or {}).get("version") or "")
            stamp = str(meta.get("started") or "")
            entry = seen.setdefault(version or "(version not recorded)", {"runs": [], "commits": set(),
                                                                        "hosts": set(), "latest": ""})
            entry["runs"].append(str(meta.get("run_id") or ""))
            commit = str((state or {}).get("commit") if isinstance(state, dict) else "")
            if commit:
                entry["commits"].add(commit)
            entry["hosts"].add(str(meta.get("host") or ""))
            entry["latest"] = max(entry["latest"], stamp)
        out[side] = {"declared": declared, "seen": seen, "unverified_runs": unverified,
                     "label": SIDE_LABEL[side]}
    return out


def campaign(store: Store, suite: str, *, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    """One campaign: the pair, the verdicts measured on each side, and what is left unsettled.

    `manifest` is the suite's checklist document, when the hub has one.  With it the campaign is counted in the
    project's own units - checkboxes and their sections - because that is what the pair is a comparison *of*.
    Without it the counts fall back to bundle item ids, and the page says which unit it is using rather than
    letting a number look like the same claim either way.
    """
    from hub import builds, checklist

    runs = [meta for meta in store.runs() if str(meta.get("suite") or "") == suite]
    document = store.load_config()
    index = store.item_index()
    pairs = builds.pair_state(index, suite=suite)
    sides_of_item = pairs

    unit = "checklist checkboxes"
    entries: list[dict[str, Any]] = []
    joined: set[str] = set()
    if manifest and (manifest.get("items") or []):
        rows = checklist.paired(checklist.rows(manifest, index, store.manuals()), index, suite=suite)
        for row in rows:
            sides = row.get("sides") or {}
            state, why = pair_result(sides)
            joined.update(row.get("item_ids") or [])
            entries.append({"key": row.get("n"), "label": row.get("friendly") or row.get("checkbox") or "",
                            "section": row.get("section") or "no section", "sides": sides,
                            "state": state, "why": why, "mode": row.get("mode") or "unknown",
                            "ids": list(row.get("item_ids") or [])})
    else:
        unit = "bundle item ids"
        for name, sides in sides_of_item.items():
            state, why = pair_result(sides)
            joined.add(name)
            entries.append({"key": name, "label": name, "section": "not on a checklist", "sides": sides,
                            "state": state, "why": why, "mode": "unknown", "ids": [name]})

    tally = {state: sum(1 for entry in entries if entry["state"] == state) for state in PAIR_STATES}
    # Item ids this store holds verdicts for that no checkbox names: coverage the hub has and the checklist does
    # not ask about.  Counted and listed, never dropped - silently discarding them would make the campaign's
    # numbers smaller than the evidence the store actually holds.
    unjoined = [name for name in sides_of_item if name not in joined] if manifest else []

    digests = {}
    for meta in runs:
        record = meta.get("checklist") if isinstance(meta.get("checklist"), dict) else {}
        if record.get("digest"):
            digests.setdefault(str(record["digest"]), []).append(str(meta.get("run_id") or ""))

    return {
        "suite": suite,
        "subject": builds.subject_for(suite),
        "runs": runs,
        "entries": entries,
        "tally": tally,
        "unit": unit,
        "unjoined": unjoined,
        "sides": side_facts(store, suite, runs, document),
        "checklist_digests": digests,
        # An unreadable settings document is not an empty one.  Reported here so `blockers()` can say the hub
        # cannot say what is declared, rather than reporting that nothing is.
        "settings_unreadable": str(document.get("_unreadable") or ""),
        "latest": max((str(meta.get("started") or "") for meta in runs), default=""),
    }


def campaigns(store: Store, *, manifests: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every campaign the hub can name: one per suite that has runs, a checklist, or a declared side.

    A suite with a declared pair and no runs is still a campaign - it is the plan the lab has made - and its
    record says so with zero runs rather than being hidden, because "nothing measured yet" is the fact a reader
    needs before concluding anything about the pair.
    """
    from hub import builds

    manifests = manifests or {}
    named: set[str] = set()
    document = store.load_config()
    for suite in builds.SUITE_SUBJECT:
        if any(builds.declared(document, suite, side) for side in SIDES):
            named.add(suite)
    named.update(str(meta.get("suite") or "") for meta in store.runs() if meta.get("suite"))
    named.update(manifests)
    named.discard("")
    return sorted((campaign(store, suite, manifest=manifests.get(suite)) for suite in named),
                  key=lambda item: (str(item["latest"]), str(item["suite"])), reverse=True)


def blockers(camp: dict[str, Any]) -> list[str]:
    """What stops this campaign from settling its question, in the order a person would act on them.

    Every entry is generated from a record, and the wording is checked by the claim gate: a side nobody declared,
    a side declared but never measured, a side measured on a build the hub could not verify, several different
    builds recorded under one side name (which makes the pair state a mixture rather than a comparison), and a
    checklist revised between the runs on the two sides.
    """
    out: list[str] = []
    if camp["settings_unreadable"]:
        # The distinction matters: "nothing is declared" is a statement about the lab, and it would be false.
        out.append("the hub's settings file could not be read, so nothing can be said here about which builds "
                   "are declared - the pair state below is built only from what the runs themselves recorded")
    for side in SIDES:
        if camp["settings_unreadable"]:
            break
        facts = camp["sides"][side]
        declared = facts["declared"]
        label = facts["label"]
        if not declared:
            out.append(f"nothing is declared for {label}: no version and no branch, so a run on that side "
                       "records what it found with nothing validating it")
            continue
        if not facts["seen"]:
            kind = "branch" if declared.get("branch") else "version"
            out.append(f"{label} is declared ({kind} {declared.get('branch') or declared.get('version')}) "
                       "but no run here has been verified against it")
        if facts["unverified_runs"]:
            out.append(f"{facts['unverified_runs']} run(s) for {label} did not confirm the build from the box's "
                       "own answer, so their verdicts are not counted on that side")
        if len(facts["seen"]) > 1:
            versions = ", ".join(sorted(facts["seen"]))
            out.append(f"{label} has been measured on {len(facts['seen'])} different builds "
                       f"({versions}): the pair state below mixes them, and a comparison is only between "
                       "two named builds")
    if len(camp["checklist_digests"]) > 1:
        out.append(f"the runs in this campaign were measured against {len(camp['checklist_digests'])} different "
                   "revisions of the checklist, so a checkbox's two sides may not be the same question")
    tally = camp["tally"]
    if not (tally["same"] or tally["worse on B"] or tally["better on B"] or tally["not comparable"]):
        out.append("nothing is paired on both builds yet, so this campaign cannot say whether the candidate "
                   "changed anything")
    return out


# --- the campaign as a record (issue #1) -------------------------------------------------------------------
#
# Everything above derives a pair from the settings document.  The redesign asks for the other thing: a campaign is
# **one PR**, which outlives any run inside it - the branch stays and the candidate's commit hash changes - and the
# choice of which historical run is the baseline is a decision a person made, not something to re-guess from mtimes.
# So a campaign is stored, as a small record of references: repo, branch, package, the baseline run picked, the
# candidate runs in order, and the checklist revision each run was measured against.  The evidence stays in the
# bundles; a campaign points at them.


def campaign_id(repo: str, branch: str) -> str:
    """One campaign per PR: the repo and branch, slugged, because the branch is what stays constant."""
    from hub.store import _slug

    return f"{_slug(repo)}-{_slug(branch)}"


#: A branch name a campaign will accept: enough for `pr-2378`, `testing-cosmic-settings-pr2378` or
#: `feature/dark-mode`, and nothing that can be mistaken for a path traversal or a command option.  It is deliberately
#: not Pop!_OS's staging-branch grammar: this is a source branch in someone's repo, not an apt pocket.
BRANCH_SHAPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")


def known_repos(checklists: Path | None) -> dict[str, str]:
    """`{repo: suite}` for every checklist this hub carries - which is what makes the checklist a consequence.

    The spec's decision 11.8 is that a repo with a regression checklist has exactly one, so the hub can say which
    package a campaign is about from the repo alone.  The answer is read out of each manifest's own upstream URL
    rather than a list, so adding a checklist adds a repo without anyone remembering to update a table.
    """
    from hub import checklist
    from hub.qareport import repository

    if not checklists or not Path(checklists).is_dir():
        return {}
    out: dict[str, str] = {}
    for path in sorted(Path(checklists).glob("*.json")):
        suite = path.stem
        if suite.startswith("_") or suite in ("decisions", "beyond-checklist"):
            continue
        repo = repository(checklist.load_manifest(Path(checklists), suite))
        if repo:
            out[repo] = suite
    return out


def create_campaign(store: Store, *, repo: str, branch: str, checklists: Path | None,
                    created: str = "") -> dict[str, Any]:
    """Name a pull request, and refuse the request when the hub cannot tell what package it changes.

    Three refusals, each naming the next action: a blank or impossible branch, a repo this hub has no checklist for
    (with the repos it does have, so the person can correct the name), and a campaign that already exists for this
    repo and branch - which is the ordinary case of someone returning to a PR, and the reason the campaign is keyed
    by the branch rather than by a build version.
    """
    repo, branch = str(repo or "").strip(), str(branch or "").strip()
    if not branch or not BRANCH_SHAPE.fullmatch(branch) or ".." in branch:
        return {"ok": False, "reason": "name the branch as it appears in the repository, for example "
                                       "`pr-2378` or `testing-cosmic-settings-pr2378`"}
    if not repo:
        return {"ok": False, "reason": "name the repository the change lives in, for example `pop-os/cosmic-settings`"}
    repos = known_repos(checklists)
    if repo not in repos:
        return {"ok": False, "reason": "this hub has no checklist for "
                                       f"`{repo}`. It has one for: "
                                       + (", ".join(f"`{name}`" for name in sorted(repos))
                                          or "no repositories yet")
                                       + " - the checklist comes from the package, so a campaign cannot be started "
                                         "for a package this hub has not been given a checklist for"}
    ident = campaign_id(repo, branch)
    existing = store.campaign(ident)
    if existing.get("id"):
        return {"ok": False, "campaign": existing,
                "reason": f"this campaign already exists, with {len(existing.get('candidate_runs') or [])} run(s) "
                          "in it - add the run to it rather than starting another one"}
    record = new_campaign(store, repo=repo, branch=branch, suite=repos[repo], created=created)
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"campaign named; the checklist follows from {repo} "
                                     f"({repos[repo]})"})
    store.save_campaign(record)
    return {"ok": True, "id": ident, "campaign": record, "suite": repos[repo]}


def new_campaign(store: Store, *, repo: str, branch: str, suite: str, created: str = "") -> dict[str, Any]:
    """A campaign as it starts: a PR named, no sides chosen yet, nothing run.

    The checklist is **not** picked here - it follows from the package, which follows from the repo (the spec's
    section 11.8) - so `suite` is the only contract this takes, and a campaign whose suite has no manifest is a
    campaign the hub should refuse to start rather than one it invents a checklist for.
    """
    record = {"id": campaign_id(repo, branch), "repo": repo, "branch": branch, "suite": suite,
              "created": created or time.strftime("%Y-%m-%dT%H:%M:%S%z"), "started": "",
              "baseline": None, "candidate_runs": [], "failed_runs": [], "events": []}
    store.save_campaign(record)
    return record


def run_brief(store: Store, host: str, run_id: str) -> dict[str, Any]:
    """What a campaign keeps about a run it points at: identity, side, build, and the checklist revision.

    Public because it is how a page shows a run the way the record layer will see it.  A page that read `meta.json`
    itself would show a version string the campaign never recorded, and the number a person chose on would not be
    the number the choice was checked against.
    """
    meta = store.read_meta(host, run_id) or {}
    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    found = build.get("found") if isinstance(build.get("found"), dict) else {}
    suite = str(meta.get("suite") or "")
    version = str((found.get(suite) or {}).get("installed") or "") if isinstance(found.get(suite), dict) else ""
    return {"host": host, "run_id": run_id, "suite": suite, "started": meta.get("started") or "",
            "version": version, "build_verdict": str(build.get("verdict") or ""),
            "checklist_digest": str((meta.get("checklist") or {}).get("digest") or ""),
            "has_bundle": bool(store.read_manifest(host, run_id))}


def add_candidate(store: Store, campaign_ident: str, *, host: str, run_id: str) -> dict[str, Any]:
    """A candidate run joins its campaign, and the newest one becomes the comparison.

    This is acceptance criterion 10: a PR is updated, the commit hash in the package version changes, the branch does
    not, and the new run lands in the **same** campaign.  The comparison moves to the newest candidate; the earlier
    one stays in the record so the regression it found is still visible beside the fix.
    """
    record = store.campaign(campaign_ident)
    brief = run_brief(store, host, run_id)
    if brief["suite"] != record.get("suite"):
        return {"ok": False, "campaign": record,
                "reason": f"that run tested {brief['suite'] or 'no suite'}, and this campaign is about "
                          f"{record.get('suite')} - its checklist would not be the same contract"}
    if not brief["has_bundle"]:
        return {"ok": False, "campaign": record,
                "reason": "that bundle has no manifest here, so it holds no verdicts to compare"}
    if any(run["run_id"] == run_id and run["host"] == host for run in record["candidate_runs"]):
        return {"ok": False, "campaign": record, "reason": "that run is already in this campaign"}
    record["candidate_runs"].append(brief)
    record["candidate_runs"].sort(key=lambda run: str(run.get("started") or ""))
    #: A run that arrived ends the campaign's error state for that box: the retry worked, and holding the failure
    #: open after it did would teach a reader to ignore the state.
    if any(failure.get("host") == host for failure in record.get("failed_runs") or []):
        record["failed_runs"] = [failure for failure in record["failed_runs"] if failure.get("host") != host]
        record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "text": f"a run on {host} arrived, so its collection failure is superseded"})
    record["started"] = record.get("started") or str(brief.get("started") or "") or \
        time.strftime("%Y-%m-%dT%H:%M:%S%z")
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"candidate run {run_id} joined ({brief['version'] or 'version not recorded'})"})
    store.save_campaign(record)
    return {"ok": True, "campaign": record, "run": brief,
            "note": "the comparison is now against the newest candidate; earlier runs remain in the campaign's history"}


def choose_baseline(store: Store, campaign_ident: str, *, host: str, run_id: str,
                    current_digest: str = "") -> dict[str, Any]:
    """Pick the run that A is, and refuse it if it was measured against an older checklist.

    The spec's decision 11.3 is the reason this refuses rather than warns: the baseline is always the current release
    version, and a run taken before the checklist changed is not a valid baseline, because the two sides would be
    answering different questions.  `current_digest` is the hub's own checklist revision - the same digest a run
    records - so the comparison is between two named revisions, not a guess about what each run meant.
    """
    record = store.campaign(campaign_ident)
    brief = run_brief(store, host, run_id)
    if brief["suite"] != record.get("suite"):
        return {"ok": False, "campaign": record,
                "reason": f"that run tested {brief['suite'] or 'no suite'}, not {record.get('suite')}"}
    if not brief["has_bundle"]:
        return {"ok": False, "campaign": record, "reason": "that bundle has no manifest here, so it holds no verdicts"}
    if brief["build_verdict"] and brief["build_verdict"] != "matched":
        return {"ok": False, "campaign": record,
                "reason": f"that run never proved which build it ran on ({brief['build_verdict']}), so its verdicts "
                          "belong to no side of a comparison"}
    if current_digest and not brief["checklist_digest"]:
        return {"ok": False, "campaign": record,
                "reason": "that run never recorded which revision of the checklist it answered, so the hub cannot "
                          "show it was measured against this one; run it again, or treat it as history rather than "
                          "as the side everything else is compared to"}
    if current_digest and brief["checklist_digest"] and brief["checklist_digest"] != current_digest:
        return {"ok": False, "campaign": record,
                "reason": f"that run was measured against checklist {brief['checklist_digest']} and this hub is on "
                          f"{current_digest}: the checklist changed, so an updated baseline run is required"}
    record["baseline"] = {**brief, "source": "picked"}
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"baseline run {run_id} picked ({brief['version'] or 'version not recorded'})"})
    store.save_campaign(record)
    return {"ok": True, "campaign": record, "run": brief}


def started_run(store: Store, campaign_ident: str, *, job_id: str, side: str, host: str) -> dict[str, Any]:
    """Record that a campaign asked for a run, and on which side it will be measured.

    This is the only place a campaign's live state comes from: the job carries the campaign id, and the campaign
    carries the job id, so a page can show "in flight" before any bundle exists.  The side is recorded because a run
    that does not say which build it claims to be cannot become one side of a comparison.
    """
    record = store.campaign(campaign_ident)
    record.setdefault("requested_runs", []).append(
        {"job": job_id, "side": side, "host": host, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"a {side} run was started on {host} (job {job_id})"})
    store.save_campaign(record)
    return record


def request_baseline(store: Store, campaign_ident: str) -> dict[str, Any]:
    """Say "run me a fresh baseline" instead of picking one, and mean it: the campaign waits on that run."""
    record = store.campaign(campaign_ident)
    record["baseline"] = {"source": "requested"}
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": "a fresh baseline run was requested for the current release version"})
    store.save_campaign(record)
    return record


def record_failure(store: Store, campaign_ident: str, *, host: str, run_id: str = "",
                   reason: str = "") -> dict[str, Any]:
    """A run that failed to collect is a campaign event, with the reason and the box it happened on.

    Section 5.3 asks for this specifically: a failed collection used to be a row in a job table the reviewer had to
    go and triage somewhere else.  It belongs to the campaign that was waiting for it, and it holds the campaign in
    `error` until a later run on that box supersedes it or a person clears it.
    """
    record = store.campaign(campaign_ident)
    record.setdefault("failed_runs", []).append(
        {"host": host, "run_id": run_id, "reason": reason or "the run did not produce a bundle",
         "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"a run on {host} failed to collect: {reason or 'no bundle produced'}"})
    store.save_campaign(record)
    return record


def clear_failure(store: Store, campaign_ident: str, *, host: str) -> dict[str, Any]:
    """Drop a box's open collection failure, which is what "retried and it worked" means in the record."""
    record = store.campaign(campaign_ident)
    remaining = [failure for failure in record.get("failed_runs") or [] if failure.get("host") != host]
    if len(remaining) != len(record.get("failed_runs") or []):
        record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "text": f"the collection failure on {host} was superseded by a later run"})
    record["failed_runs"] = remaining
    store.save_campaign(record)
    return record


def sides(store: Store, campaign_ident: str) -> dict[str, Any]:
    """The two runs a comparison is made of: the picked baseline, and the newest candidate.

    `history` is every other candidate run, oldest first - the runs that found a regression and were superseded,
    which stay reachable because acceptance criterion 10 asks that a fix be shown against the run that found it.
    """
    record = store.campaign(campaign_ident)
    candidates = list(record.get("candidate_runs") or [])
    return {"campaign": record, "baseline": record.get("baseline"),
            "candidate": candidates[-1] if candidates else None, "history": candidates[:-1],
            "failures": list(record.get("failed_runs") or [])}


def compare_runs(store: Store, baseline: dict[str, Any], candidate: dict[str, Any],
                 manifest: dict[str, Any]) -> dict[str, Any]:
    """One comparison table for two named runs - the campaign's pair or any two runs out of history.

    This is the seam acceptance criterion 5 needs: History lets a person pick any two runs of one checklist and gets
    the same table a campaign page shows, because it is the same call.

    Each side brings two kinds of verdict: what its bundle measured, and what a person recorded in a sealed manual
    session on that same run.  Both are passed to `comparison.table` - the hand ones separately, so the row can say
    where a verdict came from - which is what makes acceptance criterion 4 true instead of nearly true: a checkbox
    checked by hand on both sides is two verdicts on one checklist, and `compare()` classes them like any other pair.
    """
    from hub import comparison, manual

    if not baseline or not candidate or not baseline.get("has_bundle") or not candidate.get("has_bundle"):
        return {"rows": [], "headline": None, "reason": "both sides need a bundle with a manifest to be compared"}
    hands = {side: manual.verdicts(store, str(run["host"]), str(run["run_id"]))
             for side, run in (("baseline", baseline), ("candidate", candidate))}
    rows = comparison.table(manifest,
                            store.run_verdicts(str(baseline["host"]), str(baseline["run_id"])),
                            store.run_verdicts(str(candidate["host"]), str(candidate["run_id"])),
                            manual=hands)
    return {"rows": rows, "headline": comparison.headline(rows), "reason": "", "manual": hands}


def ad_hoc_pair(store: Store, baseline_id: str, candidate_id: str) -> dict[str, Any]:
    """Two runs out of history, checked for whether putting them side by side means anything.

    Acceptance criterion 5 asks that any two historical runs **of one checklist** be comparable per checkbox.  The
    qualifier is the whole rule, and these are the same refusals `choose_baseline` makes, for the same reason: two
    runs measured against two revisions of a checklist are not measuring the same contract, and a table that
    presented their difference as a regression would be a fabricated finding.

    Refusing is not the same as being unable.  Each answer says which run is missing what, so the next try is not
    another guess.
    """
    found: dict[str, dict[str, Any]] = {}
    for side, run_id in (("baseline", baseline_id), ("candidate", candidate_id)):
        run_id = str(run_id or "").strip()
        if not run_id:
            return {"ok": False, "reason": "name both runs - a comparison needs two sides"}
        matches = store.find_run(run_id)
        if not matches:
            return {"ok": False, "reason": f"no run `{run_id}` in this store. `/history` lists what this hub holds"}
        if len(matches) > 1:
            return {"ok": False, "reason": f"`{run_id}` came from more than one box "
                                           f"({', '.join(sorted(str(m.get('host')) for m in matches))}); "
                                           "this hub addresses runs by id alone, so it will not pick one silently"}
        found[side] = run_brief(store, str(matches[0].get("host")), run_id)
    baseline, candidate = found["baseline"], found["candidate"]
    if baseline["run_id"] == candidate["run_id"]:
        return {"ok": False, "reason": "a comparison needs two different runs; you named the same one twice"}
    if baseline["suite"] != candidate["suite"]:
        return {"ok": False, "reason": f"those runs tested different checklists - {baseline['suite'] or 'no suite'} "
                                       f"and {candidate['suite'] or 'no suite'}. There is no per-checkbox "
                                       "comparison between two different contracts"}
    if not baseline["has_bundle"] or not candidate["has_bundle"]:
        missing = [brief["run_id"] for brief in (baseline, candidate) if not brief["has_bundle"]]
        return {"ok": False, "reason": f"{' and '.join(missing)} has no bundle in this store, so it holds no "
                                       "verdicts to compare"}
    if not baseline["checklist_digest"] or not candidate["checklist_digest"]:
        missing = [brief["run_id"] for brief in (baseline, candidate) if not brief["checklist_digest"]]
        return {"ok": False, "reason": f"{' and '.join(missing)} never recorded which revision of the checklist it "
                                       "answered, so the hub cannot show these two runs answered the same questions"}
    if baseline["checklist_digest"] != candidate["checklist_digest"]:
        return {"ok": False, "reason": f"those runs answered different revisions of the checklist "
                                       f"({baseline['checklist_digest']} and {candidate['checklist_digest']}). "
                                       "A changed checklist needs a fresh run; comparing across two documents turns "
                                       "a renamed checkbox into a phantom regression"}
    return {"ok": True, "baseline": baseline, "candidate": candidate, "suite": baseline["suite"]}


def campaign_comparison(store: Store, campaign_ident: str, manifest: dict[str, Any], *,
                        running: bool = False, against: str = "") -> dict[str, Any]:
    """A campaign's answer: the table, the headline, the state, and what is missing to make them meaningful.

    `against` replaces the candidate side with one named run.  That is acceptance criterion 10: a fix is only
    meaningful beside the run that found the problem, so a person has to be able to put the old run back on the table
    without editing the campaign.  The campaign's own side is untouched - this is a viewing, and the page says so.
    """
    from hub import vocabulary as words

    chosen = sides(store, campaign_ident)
    substituted, missing_against = "", ""
    if against:
        pool = [brief for brief in (chosen["candidate"], *chosen["history"]) if brief]
        found = [brief for brief in pool if str(brief.get("run_id")) == str(against)]
        if found:
            chosen["candidate"] = found[0]
            substituted = str(found[0]["run_id"])
        elif chosen["baseline"] and str(chosen["baseline"].get("run_id")) == str(against):
            missing_against = (f"{against} is this campaign's baseline.  It is already on the table - the other side "
                               "of a comparison has to be a different run")
        else:
            missing_against = (f"{against} is not a run this campaign has measured.  Its candidate runs are: "
                               + ", ".join(f"`{brief['run_id']}`" for brief in pool))
    result = compare_runs(store, chosen["baseline"], chosen["candidate"], manifest)
    baseline_missing = not chosen["baseline"] or chosen["baseline"].get("source") == "requested"
    side_missing = baseline_missing or not chosen["candidate"]
    failures = chosen["failures"]
    state = words.campaign_status(result["rows"], running=running, side_missing=side_missing,
                                  collect_failed=bool(failures))
    note = ""
    if failures:
        note = f"{len(failures)} run(s) failed to collect; the campaign is waiting on a retry or a decision"
    elif side_missing:
        note = "one side is not measured yet, so nothing on it is comparable"
    elif not result["rows"]:
        note = result["reason"]
    return {**chosen, "rows": result["rows"], "headline": result["headline"], "reason": result["reason"],
            "state": state, "baseline_missing": baseline_missing, "side_missing": side_missing,
            "status_note": note, "against": substituted, "against_missing": missing_against}
