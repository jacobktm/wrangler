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
