"""Campaigns as records: one pull request, its sides, and the comparison the store can prove.

Asked on 2026-12-29 what the hub's top level should be, and the answer was not "runs" or "checklists" but
<b>the pair</b> - the campaign.  A campaign is one pull request: repo plus branch.  It outlives any run inside
it (the branch stays and the candidate's commit tail changes), and the choice of which historical run is the
baseline is a decision a person made, not something to re-guess from mtimes.  So a campaign is **stored**, as a
small record of references - repo, branch, suite, the baseline run picked, the candidate runs in order, the
checklist revision each answered - while the evidence stays in the bundles and the campaign points at them.

Everything derived - the comparison table, the counts, the campaign's state - comes from `hub.comparison` and
`hub.vocabulary`: one rule, shared by the campaign page, the ad hoc compare page and the markdown export, so
the same campaign cannot be counted two ways.  A campaign is never stored with a state word; the state is read
off the table every time, which is what keeps "the campaign is clean" and "this run found a regression" from
ever being different sentences about one store.

The rules this module inherits, and where they come from:

* A verdict joins a side only when its run was verified to be on that build.  That is
  :func:`hub.builds.pair_state`'s rule, and it is not reimplemented or overridden here.
* A hand verdict joins a checkbox only through a join key the checklist's decisions declare, and it is classed
  by the same comparison rule as a test's verdict - see :mod:`hub.manual` and :mod:`hub.comparison`.
* An item with a verdict on one side only is a single observation, not a comparison: it becomes `candidate
  only` or `baseline only`, never folded into a delta.
* Absence is written as absence.  A campaign with nothing paired reports what is missing and why, never "no
  regressions": the second is a claim about the software and the first is a fact about the lab.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from hub import builds as build_rules
from hub.store import Store


# --- the campaign as a record (issue #1) -------------------------------------------------------------------
#
# A campaign is **one PR**, which outlives any run inside it: the branch stays and the candidate's commit hash
# changes.  The choice of which historical run is the baseline is a decision a person made, not something to
# re-guess from mtimes.  So the record holds references - repo, branch, package, the baseline run picked, the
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


def precheck(*, repo: str, branch: str, checklists: Path | None) -> str:
    """Why this repo/branch could not become a campaign, or "" when it could.

    The same three tests `create_campaign` makes, factored out so the create form's confirm step can ask them before
    spending an archive read on a name that would be refused anyway.  One rule, two callers: a confirm step with its
    own copy of the rules is a confirm step that can disagree with the thing it confirms.
    """
    repo, branch = str(repo or "").strip(), str(branch or "").strip()
    if not branch or not BRANCH_SHAPE.fullmatch(branch) or ".." in branch:
        return "name the branch as it appears in the repository, for example " \
               "`pr-2378` or `testing-cosmic-settings-pr2378`"
    if not repo:
        return "name the repository the change lives in, for example `pop-os/cosmic-settings`"
    repos = known_repos(checklists)
    if repo not in repos:
        return ("this hub has no checklist for "
                f"`{repo}`. It has one for: "
                + (", ".join(f"`{name}`" for name in sorted(repos)) or "no repositories yet")
                + " - the checklist comes from the package, so a campaign cannot be started for a package this hub "
                  "has not been given a checklist for")
    return ""


def create_campaign(store: Store, *, repo: str, branch: str, checklists: Path | None,
                    created: str = "", expectation: dict[str, Any] | None = None) -> dict[str, Any]:
    """Name a pull request, and refuse the request when the hub cannot tell what package it changes.

    Three refusals, each naming the next action: a blank or impossible branch, a repo this hub has no checklist for
    (with the repos it does have, so the person can correct the name), and a campaign that already exists for this
    repo and branch - which is the ordinary case of someone returning to a PR, and the reason the campaign is keyed
    by the branch rather than by a build version.
    """
    if reason := precheck(repo=repo, branch=branch, checklists=checklists):
        return {"ok": False, "reason": reason}
    repo, branch = str(repo or "").strip(), str(branch or "").strip()
    repos = known_repos(checklists)
    ident = campaign_id(repo, branch)
    existing = store.campaign(ident)
    if existing.get("id"):
        return {"ok": False, "campaign": existing,
                "reason": f"this campaign already exists, with {len(existing.get('candidate_runs') or [])} run(s) "
                          "in it - add the run to it rather than starting another one"}
    record = new_campaign(store, repo=repo, branch=branch, suite=repos[repo], created=created,
                          expectation=expectation)
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"campaign named; the checklist follows from {repo} ({repos[repo]})"})
    if expectation:
        for line in expectation_lines(expectation):
            record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "text": f"version read from the "
                                                                                        f"archives: {line}"})
    else:
        record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "text": "no versions were read from the archives for this campaign: no box was named "
                                         "to decide the release"})
    store.save_campaign(record)
    return {"ok": True, "id": ident, "campaign": record, "suite": repos[repo]}


def resolve_sides(store: Store, *, box: str, suite: str, branch: str, getter: Any = None,
                  force: bool = False, cache_dir: Path | None = None) -> dict[str, Any]:
    """Both versions this campaign is about, read out of the archives before any box is dialled.

    Issue #1 section 5.2.2/5.2.3 and acceptance criterion 11: the candidate's version comes from the branch's staging
    build, the baseline's from the release archive for the release that **box** runs, and a person types neither.  The
    two answers are returned together because they are one decision - a campaign is the pair - and a half-resolution
    is shown as one half plus its failure sentence rather than being hidden.

    `getter` is the seam (`hub.archives.Getter`), the sibling of `hub.worker.run_command`: pins answer with a fixture.
    Left alone, the read goes through `hub.archives.GETTER` - which is the same seam, so a resolve reached from any path
    honours whatever a pin pointed it at.  Nothing here says a box runs anything: a resolved version is what the hub
    will *ask* a run to install, and the run's own build check is what decides whether it did.
    """
    from hub import archives

    # The fetched lists are kept under the hub's own store, which is what makes the freshness windows in
    # `hub.archives` real: the release archive's package list is megabytes, and re-reading it for every campaign would
    # buy nothing.  A cached answer is printed with its age, and an explicit re-read bypasses the cache.
    where = Path(cache_dir) if cache_dir else Path(store.root) / archives.CACHE_DIRNAME
    return {"box": box, "suite": suite, "branch": branch, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "baseline": archives.resolve(store, box=box, suite=suite, archive="release", getter=getter,
                                         cache_dir=where, force=force),
            "candidate": archives.resolve(store, box=box, suite=suite, archive="staging", branch=branch,
                                          getter=getter, cache_dir=where, force=force)}


def expectation_lines(expectation: dict[str, Any]) -> list[str]:
    """What a stored resolution says, one line per side, in the words a page prints.

    One wording for the page, the confirmation panel and the export, because a version a reviewer reads in two places
    has to be the same sentence in both.
    """
    lines: list[str] = []
    for side in build_rules.SIDES:
        answer = (expectation or {}).get(side) or {}
        label = build_rules.SIDE_LABEL.get(side, side)
        if answer.get("ok"):
            age = answer.get("age")
            aged = f", read {int(age)}s ago" if isinstance(age, (int, float)) else ", freshly read"
            warning = f" - {answer['warning']}" if answer.get("warning") else ""
            commit = f" (commit {answer['commit']})" if answer.get("commit") else " (no commit tail in this version)"
            lines.append(f"{label}: `{answer.get('version') or '?'}`{commit} from {answer.get('archive')}"
                         f"/{answer.get('branch') or answer.get('codename')}{aged}{warning}")
        else:
            lines.append(f"{label}: not resolved - {answer.get('reason') or 'the archive did not answer'}")
    if (expectation or {}).get("conflict"):
        lines.append(f"the two witnesses disagree: {expectation['conflict']}")
    return lines


def asked_to_install(expectation: dict[str, Any] | None, which: str) -> str:
    """The version a run of this side will be asked to install, or "" when the campaign has no such answer.

    This closes the gap the export notes left open deliberately: an unmeasured side used to print only "not measured",
    which left a reader unable to say what the missing run was supposed to be.  The campaign knows - it read the answer
    out of the archives before it was stored - so the absence can name the build it is waiting for, and a person who
    goes and runs that side can tell afterwards whether the hub will accept it.

    No commit tail is said out loud rather than omitted, for the same reason the run table says it: a version without
    one is a build identified less precisely than it looks.
    """
    answer = (expectation or {}).get(which) or {}
    if not answer.get("ok"):
        return ""
    version = str(answer.get("version") or "")
    if not version:
        return ""
    commit = str(answer.get("commit") or "")
    return f"{version} (commit {commit})" if commit else f"{version} (no commit tail in this version)"


def re_read_notice(outcome: dict[str, Any], expectation: dict[str, Any]) -> str:
    """The sentence a re-read answers with, written so the hub never claims more than the archives gave.

    Three shapes, and they mean different things to the person who asked:

    * a side **moved** - the branch was rebuilt, and the campaign now promises the new build;
    * a side **could not be re-read at all** - its previous answer is kept, because an unreachable vendor is not
      permission to forget the build the last run was measured against;
    * a side **answered from the hub's own cached list** after the archive refused - the version may be the current
      one, and it may not, and saying "nothing has changed" about that would be the hub reporting a refusal as
      agreement.

    That third shape is what this function exists to catch: it was found on the live hub, where a campaign whose
    branch had aged out came back reading "nothing the archives publish has changed" over a 404.
    """
    changed = list(outcome.get("changed") or [])
    failed = list(outcome.get("failed") or [])
    stale = [side for side in build_rules.SIDES if side not in failed
             and str((expectation.get(side) or {}).get("warning") or "")]
    parts = []
    if changed:
        parts.append(" and ".join(build_rules.SIDE_LABEL[side] for side in changed) + " moved")
    for side in failed:
        parts.append(build_rules.SIDE_LABEL[side] + " could not be re-read"
                     + ("; its previous answer is kept"
                        if str((expectation.get(side) or {}).get("version") or "") else ""))
    for side in stale:
        parts.append(build_rules.SIDE_LABEL[side] + " came from the hub's cached list, not from the archive")
    return ("The two versions were read again: "
            + ("; ".join(parts) if parts else "nothing the archives publish has changed"))


def re_read(store: Store, campaign_ident: str, *, getter: Any = None) -> dict[str, Any]:
    """Ask the archives again for a campaign that already has an answer, and keep what the archives did not answer.

    A staging branch is rebuilt whenever the branch moves, so the two versions a campaign was opened with go stale
    while the campaign is still the campaign for that branch.  This is the honest way to refresh them: a person asks,
    the hub shows what moved, and a run queued from here on is judged against the new answer.  It is an action rather
    than a page refresh on purpose - a view that fetched would make reading a campaign depend on the vendor's uptime,
    and would silently change what a stored campaign means between two views of it.

    A side the archives could not answer this time **keeps its previous answer**, carrying a warning that names the
    failure.  "The vendor was unreachable" must not destroy a version that was read yesterday and is still the build
    the last run was measured against.  Runs already collected are untouched either way: refreshing a campaign does not
    rewrite what a past run was judged against.
    """
    record = store.campaign(campaign_ident)
    previous = record.get("expectation") or {}
    box = str(previous.get("box") or "")
    if not box:
        return {"ok": False, "campaign": record,
                "reason": "this campaign was started without naming a box, so it has no release to read lists for "
                          "and nothing to re-read"}
    answer = resolve_sides(store, box=box, suite=str(record.get("suite") or ""),
                           branch=str(record.get("branch") or ""), getter=getter, force=True)
    changed: list[str] = []
    failed: list[str] = []
    for side in build_rules.SIDES:
        fresh, before = answer.get(side) or {}, previous.get(side) or {}
        if not fresh.get("ok"):
            kept = dict(before)
            if kept:
                kept["warning"] = str(fresh.get("reason") or "the archive did not answer")
                answer[side] = kept
            failed.append(side)
        elif before.get("ok") and str(before.get("version") or "") != str(fresh.get("version") or ""):
            changed.append(side)
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": "the two versions were read from the archives again"
                                     + ("; " + " and ".join(build_rules.SIDE_LABEL[side] + " moved"
                                                            for side in changed) if changed else "")
                                     + ("; " + " and ".join(build_rules.SIDE_LABEL[side] + " could not be re-read"
                                                            for side in failed) if failed else "")})
    # One event per moved side, naming both versions.  "The candidate moved" without the two versions is the kind of
    # event a reader cannot act on: the point of the record is to be able to say afterwards what the campaign was
    # judging before, and what it is judging now.
    for side in changed:
        record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "text": f"{build_rules.SIDE_LABEL[side]} moved: {previous.get(side, {}).get('version')} "
                                         f"became {answer.get(side, {}).get('version')}"})
    for side in failed:
        record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                 "text": f"{build_rules.SIDE_LABEL[side]} could not be re-read; its previous answer "
                                         f"{answer.get(side, {}).get('version')} is kept, and a run queued now is "
                                         "judged against that"})
    record["expectation"] = answer
    store.save_campaign(record)
    return {"ok": not failed, "campaign": record, "changed": changed, "failed": failed,
            "reason": "" if not failed else "the archives did not answer for every side; the previous answers are kept"}


def new_campaign(store: Store, *, repo: str, branch: str, suite: str, created: str = "",
                 expectation: dict[str, Any] | None = None) -> dict[str, Any]:
    """A campaign as it starts: a PR named, no sides chosen yet, nothing run.

    The checklist is **not** picked here - it follows from the package, which follows from the repo (the spec's
    section 11.8) - so `suite` is the only contract this takes, and a campaign whose suite has no manifest is a
    campaign the hub should refuse to start rather than one it invents a checklist for.

    `expectation` is the resolution criterion 11 asks for: both versions, read from the archives before anything ran,
    stored with the stamp of when they were read.  It is kept on the campaign because it is what the next run will be
    asked to install, and a version nobody can date is a version nobody can trust after the branch moves.
    """
    record = {"id": campaign_id(repo, branch), "repo": repo, "branch": branch, "suite": suite,
              "created": created or time.strftime("%Y-%m-%dT%H:%M:%S%z"), "started": "",
              "baseline": None, "candidate_runs": [], "failed_runs": [], "events": [],
              "expectation": expectation or {}}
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
            "build_measured": str(build.get("measured") or ""),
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
    supersede_failures(record, host, by="a later run on that box")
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
    if brief.get("build_measured", "").startswith("after the run"):
        # A recovered bundle's build answer is read when the bundle is pulled, which can be hours after the suite ran
        # and after any number of installs.  It is honest evidence about the box, and it is not evidence about what
        # the suite ran on, which is the one thing a side of a comparison has to establish.
        return {"ok": False, "campaign": record,
                "reason": "that run's build answer was read after the run finished, when its bundle was recovered, so "
                          "nothing proves which build the suite ran on: it can be read as history, and starting a run "
                          "from this campaign is what makes it a side"}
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


def supersede_failures(record: dict[str, Any], host: str, *, by: str) -> bool:
    """Drop one box's open collection failures from a campaign record, and say what ended them.

    Shared by `add_candidate` (a run arriving is the proof that a retry worked), `clear_failure` (a person's decision,
    for the case where no run will ever arrive - a retired box, a suite that will not run there) and any future route
    that ends one.  Before this the same list comprehension appeared twice, and only one of them recorded the event.
    """
    if not [failure for failure in record.get("failed_runs") or [] if failure.get("host") == host]:
        return False
    record["failed_runs"] = [failure for failure in record.get("failed_runs") or [] if failure.get("host") != host]
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"the collection failure on {host} was ended by {by}"})
    return True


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


def missing_failures(store: Store, campaign_ident: str) -> list[dict[str, Any]]:
    """Jobs this campaign asked for, which ended with no run, that the campaign does not already hold.

    Asked because of a measured gap: `record_failure` had no caller until today, so the failed collections this hub
    already ran were never written into the campaign.  The job records are the source - they say the state, the box and
    whether a run came out of them - and this function says only what those records say.  A job that produced a run is
    not a failure; a failure already in the campaign is not added twice.
    """
    record = store.campaign(campaign_ident)
    if not record.get("id"):
        return []
    known = {(str(failure.get("run_id") or ""), str(failure.get("host") or ""))
             for failure in record.get("failed_runs") or []}
    missing = []
    for job in store.jobs():
        if str(job.get("campaign") or "") != campaign_ident:
            continue
        # A job is a failure for this purpose when it ended and no run came out of it, whatever word its state
        # carries.  Measured at `b40f429`: the campaign's oldest job reads `done` with `run_id: null` and the note
        # "build switch failed", because `record_job_outcome`'s predecessor wrote `done` unconditionally - a rule this
        # repo fixed on 2027-01-01, after that record was written.  Reading only the words `failed` and `abandoned`
        # would be reading the hub's vocabulary rather than the lab's facts, and would leave that campaign waiting on a
        # run that is not coming.
        if str(job.get("state") or "") not in ("failed", "abandoned", "recover failed", "done"):
            continue
        host, run_id = str(job.get("host") or ""), str(job.get("run_id") or "")
        if run_id or (run_id, host) in known:
            continue
        if any(str(failure.get("run_id") or "") == str(job.get("id") or "")
               for failure in record.get("failed_runs") or []):
            continue
        missing.append({"job_id": str(job.get("id") or ""), "host": host,
                        "state": str(job.get("state") or ""),
                        "reason": str(job.get("note") or "") or "the job ended with no run recorded"})
    return missing


def backfill_failures(store: Store, campaign_ident: str) -> dict[str, Any]:
    """Write those missing failures into the campaign, labelled as rebuilt from the job records.

    Not a silent fix-up.  Each entry carries `rebuilt`, saying that the hub recorded it later, from a job record, rather
    than watching the collection fail - the campaign page prints that beside the failure, because a person deciding
    whether to clear a failure should know how the hub came to know about it.  Nothing here is invented: the reason is
    the job's own note, and a job that produced a run is not a failure at all.
    """
    found = missing_failures(store, campaign_ident)
    if not found:
        return {"ok": True, "added": 0, "campaign": store.campaign(campaign_ident)}
    record = store.campaign(campaign_ident)
    for job_failure in found:
        record.setdefault("failed_runs", []).append(
            {"host": job_failure["host"], "run_id": job_failure["job_id"],
             "reason": f"{job_failure['reason']} (the job ended `{job_failure['state']}`)",
             "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
             "rebuilt": "written into this campaign on this date from the job record, because the hub that ran the job "
                        "did not yet tell campaigns about failed collections"})
    record["events"].append({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                             "text": f"{len(found)} earlier failed collection(s) were rebuilt into this campaign from "
                                     "its job records"})
    store.save_campaign(record)
    return {"ok": True, "added": len(found), "campaign": store.campaign(campaign_ident)}


def clear_failure(store: Store, campaign_ident: str, *, host: str) -> dict[str, Any]:
    """End a box's open collection failures by decision, for the case where no superseding run is coming.

    The campaign page's note says the campaign is "waiting on a retry or a decision", and the retry half was wired:
    `add_candidate` ends the failures when a run arrives.  The decision half was not - nothing called this, so a
    campaign whose box has been retired, or whose suite will not run there at all, sits in `error` forever, and
    `error` is the state the campaigns home sorts to the top.  A person needs a way to say "this is not getting
    fixed, stop holding the campaign open for it", and the record should show that it was a choice, with a date.
    """
    record = store.campaign(campaign_ident)
    supersede_failures(record, host, by="a decision on this page, not by a later run")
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
    #: A side whose run never established its build.  The verdicts are real and stay on the table - the run measured
    #: something on a box, and hiding that would lose the fact a person needs in order to fix it - but the campaign's
    #: counts may not be read as a release answer, because the run is not established as this campaign's build.  The
    #: baseline gets the same test as the candidate even though `choose_baseline` refuses such a run: a campaign record
    #: can hold a baseline chosen before that rule existed, and a side that was never verified was never resolved.
    unverified = []
    from hub import manual
    for side in build_rules.SIDES:
        run = chosen.get(side) or {}
        verdict = str(run.get("build_verdict") or "")
        measured_after = str(run.get("build_measured") or "").startswith("after the run")
        if run.get("run_id") and (verdict != "matched" or measured_after):
            unverified.append({"side": side, "run_id": str(run["run_id"]),
                               "verdict": verdict if not measured_after else "matched, read after the run",
                               "claim": build_rules.build_claim(verdict) if not measured_after else
                                        "the version this box reports now, read when the bundle was recovered, which "
                                        "does not say what the suite ran on"})
    # The hand half of the same rule.  A session opened with the box's build unread - or on a side whose run never
    # recorded a version - leaves verdicts whose attribution this hub never established, and the campaign's counts
    # would otherwise read as release answers about a build nobody confirmed.
    for side in build_rules.SIDES:
        run = chosen.get(side) or {}
        if not run.get("run_id"):
            continue
        unattributed = [str(record.get("session") or "")
                        for record in manual.verdicts(store, str(run["host"]), str(run["run_id"])).values()
                        if not record.get("build_read", True)]
        if unattributed:
            unverified.append({"side": side, "run_id": str(run["run_id"]), "verdict": "read from no box",
                               "claim": f"the hand verdicts in session{'s' if len(unattributed) > 1 else ''} "
                                        f"{', '.join(sorted(set(unattributed)))} were recorded without this hub "
                                        "reading the build the box was on"})
    failures = chosen["failures"]
    state = words.campaign_status(result["rows"], running=running, side_missing=side_missing,
                                  collect_failed=bool(failures), build_unsettled=bool(unverified))
    note = ""
    if failures:
        note = f"{len(failures)} run(s) failed to collect; the campaign is waiting on a retry or a decision"
    elif unverified:
        note = "; ".join(f"{build_rules.SIDE_LABEL[item['side']]} run `{item['run_id']}`: {item['claim']}"
                         for item in unverified) + " - this campaign has no measured build on that side, so its " \
                                                  "counts are not a release answer"
    elif side_missing:
        note = "one side is not measured yet, so nothing on it is comparable"
    elif not result["rows"]:
        note = result["reason"]
    found_missing = missing_failures(store, campaign_ident)
    return {**chosen, "id": campaign_ident, "suite": str((chosen.get("campaign") or {}).get("suite") or ""),
            "rows": result["rows"], "headline": result["headline"],
            "reason": result["reason"], "state": state, "baseline_missing": baseline_missing,
            "side_missing": side_missing, "status_note": note, "against": substituted,
            "unverified_builds": unverified, "against_missing": missing_against,
            "missing_failures": found_missing}


def builds_sides() -> tuple[str, ...]:
    """The two sides a campaign can hold a run on, from the rule that defines them (`hub.builds`)."""
    from hub import builds as build_rules

    return build_rules.SIDES
