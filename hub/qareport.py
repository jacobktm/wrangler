"""The QA export: the upstream checklist, marked as the hub's evidence marks it, every line linked to that evidence.

This is the artifact the rest of the system exists to produce.  The shape was given on 2026-12-29 as the upstream
`TESTING.md` itself - headings, wording and nesting unchanged - with the boxes filled in and *"hyperlinks by each
item to the evidence"*, so a reviewer can paste it into a pull request and read the checklist they already know,
with a link behind every claim.

What names a build
------------------
The version string, and inside it the commit tail - not the branch.  Asked the same day which identity to show, the
answer was that a branch name is a moving label (`testing-cosmic-settings-pr2378` gets repushed, retired or reused)
while `1.12.0~1798041764~26.04~93fdf5e`, and the `93fdf5e` inside it, names one set of bytes forever.  So a side is
labelled with the **version the box itself reported**, its commit tail spelled out, and the branch appears only as
provenance: where that build was expected to come from.

A side is named at all only when a verified run saw it.  `hub.builds.pair_state` joins a verdict to a side only when
the run's own `apt-cache policy` answer matched what the hub declared, and this export inherits that rule: a side
nobody measured is reported as not measured, never as "the branch build".

When a box gets `[x]`
---------------------
The rule is the user's, stated 2026-12-29, and it is exactly `hub.campaigns.pair_result`:

* passed on A and passed on B             -> `[x]`
* failed on A, passed on B                -> `[x]`, noted as improving on the candidate
* passed on A, failed on B                -> `[ ]`, noted as **a regression**
* failed on A, failed on B                -> `[ ]`, noted as failing on both and **not** a regression
* one side only, not comparable, neither  -> `[ ]`, with the reason in words

Two situations in the upstream document need a rule of their own, and the export says which rule it used:

* a parent line (`- [ ] Laptop with switchable graphics:`) is a heading that upstream also made a checkbox.  No
  test settles a heading, so it is marked from its children - checked when every child is, otherwise counted in
  words;
* a line whose only evidence is a person's manual verdict stays `[ ]` and says so.  A manual record in this store
  carries no build attribution, so the hub cannot say which build it proves: the verdict is linked as evidence, and
  the reason the box is still empty is printed next to it.

No verdict is invented or softened here.  A line with no test, a line with no recorded verdict, and a line whose
harness run faulted are three different states and get three different sentences - and a line whose coverage only
*observed* the area says that too, because an affordance being present is not a device reconnecting.

Lines this project **added** to the checklist (`docs/additions/<suite>.md`) are exported too - in a final section
titled "Additions this project makes", marked by the same rules and labelled as ours.  They are never spliced into
upstream's text: a reviewer pasting this into a pull request must never read one of our claims as a box the vendor
wrote, and the header cites the additions digest beside the contract's.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from hub import builds, campaigns, checklist, checklist_doc
from hub.comparison import children_of
from hub.store import Store

ROOT = Path(__file__).resolve().parent.parent

#: The upstream repository for a suite, read out of the `source` URL of its own manifest - the same URL the
#: checklist text came from, so a commit link cannot point at a repo nobody declared.  Both spellings appear in
#: this repo's manifests: the blob page a person reads, and the raw URL a script fetches.
_REPO = re.compile(r"(?:https://github\.com|https://raw\.githubusercontent\.com)/([^/]+)/([^/]+)/")

#: The mark and the sentence for each pair state, given the two sides' verdicts.  `""` means the rule settled the
#: line cleanly and no caveat is owed; `campaigns.pair_result`'s own reason fills that gap.
RULE = {
    "same": lambda a, b: ("x" if a == "passed" else " ",
                          "" if a == "passed" else "failing on both builds - not a regression"),
    "better on B": lambda a, b: ("x", "failed on A, passes on B"),
    "worse on B": lambda a, b: (" ", "**REGRESSION**: passed on A, failed on B"),
    "not comparable": lambda a, b: (" ", f"not comparable: A recorded `{a or 'nothing'}`, B recorded "
                                         f"`{b or 'nothing'}`"),
    "one side only": lambda a, b: (" ", "measured on one build only"),
    "neither side": lambda a, b: (" ", "no build-verified verdict on either build"),
}


def repository(manifest: dict[str, Any]) -> str:
    """`pop-os/cosmic-settings`, read out of the manifest's own upstream URL."""
    match = _REPO.search(str(manifest.get("source") or ""))
    return f"{match.group(1)}/{match.group(2)}" if match else ""


def blob(manifest: dict[str, Any]) -> str:
    """The manifest's upstream URL, in the form a person clicks.

    The manifest stores the URL the checklist was *fetched* from, which is the raw one - and that is the right thing
    to store, because it is what a script can read.  A report's reader wants the blob page, where the same text has
    line numbers and history.  This only rewrites the host and path shape; anything unrecognised is returned exactly
    as the manifest wrote it, so a source this function cannot parse is still cited truthfully.
    """
    source = str(manifest.get("source") or "")
    match = re.match(r"https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.*)", source)
    if not match:
        return source
    org, repo, branch, path = match.groups()
    return f"https://github.com/{org}/{repo}/blob/{branch}/{path}"


def commit_of(version: str) -> str:
    """The commit tail of a Pop!_OS version: the part of a build name that stays true.

    `1.12.0~1798469446~26.04~081599f` -> `081599f`.  A version with no commit-shaped tail returns `""` and the
    caller says there is none, rather than substituting a shorter guess.
    """
    parts = [part for part in re.split(r"[~+]", str(version or "").strip()) if part]
    if len(parts) >= 2 and re.fullmatch(r"[0-9a-f]{7,12}", parts[-1]):
        return parts[-1]
    return ""


def rows_for(store: Store, suite: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The checklist's rows, each carrying the verdicts recorded on both sides of the pair."""
    index = store.item_index()
    return checklist.paired(checklist.rows(manifest, index, store.manuals()), index, suite=suite)


def campaign_side_facts(store: Store, suite: str) -> dict[str, dict[str, Any]]:
    """Both sides of a suite's pair, measured or not, in the store's own words.

    Only this suite's runs are offered: a build that proved a `system76-power` run says nothing about which
    `cosmic-settings` build a verdict belongs to.
    """
    return campaigns.side_facts(store, suite, [meta for meta in store.runs()
                                               if str(meta.get("suite") or "") == suite])


def line_state(row: dict[str, Any]) -> tuple[str, str]:
    """`[x]`/`[ ]` and the sentence beside it, for one checkbox, from its own two sides.

    The manual line is looked for **before** the "no test covers this line" line, and that order is the fix for a
    defect the touchpad change exposed on 2026-12-30: when items 27/28 stopped carrying automated ids, a recorded
    human verdict vanished from the export, because a row with no `item_ids` returned early and said "no test
    covers this line" without ever reading the person's record joined to it.  A checkbox decided manual usually
    has no automated ids at all, so that early return was not an edge case - it was the whole manual path.

    A row that does have automated coverage keeps the old precedence: the pair rule decides the box, and the
    person's verdict is linked beside it.  Only when the two sides settle nothing does a manual record speak for
    the line - and even then it stays unchecked, because a manual record names a person and a moment, not a build.
    """
    manual = row.get("manual") or []
    if not row.get("item_ids"):
        if manual:
            return " ", _manual_note(manual)
        observed = row.get("observed") or []
        if observed:
            return " ", ("no test settles this line; these ids only looked at the area and settle nothing: "
                         + ", ".join(f"`{name}`" for name in observed))
        if row.get("mode") == "manual":
            return " ", ("a check a person makes by hand, by decision - and no manual verdict for it is recorded "
                         "in this store")
        return " ", "no test covers this line"
    sides_of_row = row.get("sides") or {}
    state, why = campaigns.pair_result(sides_of_row)
    if state == "neither side" and manual:
        return " ", _manual_note(manual)
    mark, note = RULE[state](campaigns.verdict_of(sides_of_row.get("baseline")),
                             campaigns.verdict_of(sides_of_row.get("candidate")))
    return mark, (note or why)


def _manual_note(manual: list[dict[str, Any]]) -> str:
    """The sentence for a checkbox a person settled, and why it still cannot be ticked.

    Saying only "no verdict" would throw away real evidence; checking the box would invent a build attribution
    that was never recorded - a manual entry in this store names no run and no version.
    """
    who = ", ".join(sorted({str(record.get("operator") or "a person") for record in manual}))
    return (f"a verdict from {who} is linked below, and carries no build attribution: a manual record "
            "names no run, so no build is proven")


def decide(rows: list[dict[str, Any]]) -> dict[int, tuple[str, str, str]]:
    """One answer per checkbox: the mark, the sentence, and **which rule** produced it.

    Which-rule matters as much as the mark: a reader comparing two exports needs to know that a parent line was
    settled by its sub-items and every other line by the pair rule.
    """
    kids = children_of(rows)
    marks = {int(row["n"]): line_state(row) for row in rows}
    out: dict[int, tuple[str, str, str]] = {}
    for row in rows:
        n = int(row["n"])
        if n in kids:
            child_marks = [marks[child][0] for child in kids[n]]
            proven = sum(1 for mark in child_marks if mark == "x")
            mark = "x" if child_marks and proven == len(child_marks) else " "
            out[n] = (mark, f"{proven} of {len(child_marks)} sub-items proven",
                      "a parent line, decided by its sub-items")
        else:
            mark, note = marks[n]
            if row.get("item_ids"):
                rule = "pair rule"
            elif row.get("manual"):
                rule = "a person's record, which attributes to no build"
            elif row.get("mode") == "manual":
                rule = "manual by decision, nothing recorded"
            else:
                rule = "no coverage"
            out[n] = (mark, note, rule)
    return out


def decide_run(rows: list[dict[str, Any]]) -> dict[int, tuple[str, str, str]]:
    """The same three-part answer, from **one bundle's** verdicts instead of a pair's.

    The shape is deliberately identical to `decide`, and the rule labels are deliberately different: the mark means
    something weaker here, and an export that let it mean the same thing would be a release claim made by one run.
    """
    kids = children_of(rows)
    marks = {int(row["n"]): run_line_state(row) for row in rows}
    out: dict[int, tuple[str, str, str]] = {}
    for row in rows:
        n = int(row["n"])
        if n in kids:
            child_marks = [marks[child][0] for child in kids[n]]
            proven = sum(1 for mark in child_marks if mark == "x")
            out[n] = ("x" if child_marks and proven == len(child_marks) else " ",
                      f"{proven} of {len(child_marks)} sub-items settled by this run",
                      "a parent line, decided by its sub-items")
            continue
        mark, note = marks[n]
        rule = "this bundle's own verdicts, one build" if row.get("item_ids") else "no coverage"
        out[n] = (mark, note, rule)
    return out


def run_line_state(row: dict[str, Any]) -> tuple[str, str]:
    """One checkbox's mark and sentence, as far as a single bundle can speak.

    Four absences, four sentences - the same discipline as the store-wide export, because "the run did not select
    it", "the run measured and could not tell", "the run skipped it" and "nothing in this project covers this line"
    are four different facts, and a reviewer who cannot tell them apart starts fixing the wrong one.
    """
    if not row.get("item_ids"):
        observed = row.get("observed") or []
        if observed:
            return " ", ("no test settles this line; these ids only looked at the area and settle nothing: "
                         + ", ".join(f"`{name}`" for name in observed))
        if row.get("mode") == "manual":
            return " ", "a check a person makes by hand, by decision - a run cannot settle it"
        return " ", "no test covers this line"
    verdict = str(row.get("verdict") or "")
    if verdict == "passed":
        return "x", "this run recorded passed"
    if verdict == "failed":
        return " ", "this run recorded **failed**"
    if verdict == "skipped":
        return " ", "this run skipped it - the precondition was not met, so the control was never exercised"
    if verdict in ("unknown", "error"):
        return " ", f"this run measured and could not tell ({verdict})"
    return " ", "nothing in this bundle recorded a verdict for this line"


def run_rows_for(store: Store, host: str, run_id: str, manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """The checklist joined to one bundle's verdicts only.

    `store.item_index()` is whole-store by design; this narrows the same index to the bundle being read, so the join
    rules, the ids and the provenance of each line are exactly the ones the store-wide export uses.  Manual entries
    are left out on purpose: a person's verdict belongs to a moment and an operator, not to this bundle.
    """
    index = {name: [entry for entry in entries
                    if entry.get("run_id") == run_id and entry.get("host") == host]
             for name, entries in store.item_index().items()}
    return checklist.rows(manifest, {name: entries for name, entries in index.items() if entries})


def run_header(store: Store, host: str, run_id: str, suite: str, manifest: dict[str, Any],
               rows: list[dict[str, Any]], states_map: dict[int, tuple[str, str, str]]) -> list[str]:
    """What a per-bundle export is, in its first lines: one run, one build, and a weaker mark than the pair's."""
    meta = store.read_meta(host, run_id) or {}
    build = meta.get("build") if isinstance(meta.get("build"), dict) else {}
    found = build.get("found") if isinstance(build.get("found"), dict) else {}
    installed = str((found.get(suite) or {}).get("installed") or "") if isinstance(found.get(suite), dict) else ""
    proven = sum(1 for mark, _note, _rule in states_map.values() if mark == "x")
    upstreams = sum(1 for row in rows if row.get("upstream", True))
    ours = len(rows) - upstreams
    composition = f" ({upstreams} upstream, {ours} this project added)" if ours else ""
    out = [
        "# Regression checklist - one run",
        "",
        f"Run `{run_id}` on `{host}`, suite `{suite}`, selection "
        f"`{meta.get('selection') or '(whole suite - nothing was filtered)'}`.",
        f"Checklist: <{blob(manifest)}> (document sha256 `{manifest.get('document_sha256')}`).",
    ]
    if manifest.get("additions_sha256"):
        out += ["", f"Additions: `docs/additions/{suite}.md` (sha256 `{manifest['additions_sha256']}`) - "
                    f"{ours} line(s) this project added, joined by the same quote rule and marked as ours below."]
    out += ["",
            "**What a checked box means here:** this bundle recorded a passing verdict for that line.  That is a "
            "weaker claim than a campaign's export, and it is not a release claim - one run measured one build, "
            "and the release claim is the pair rule on the export of the campaign this run belongs to.",
            "",
            "Build this run is a claim about: "
            + (f"`{installed}`" if build.get("verdict") == "matched" and installed else
               f"**not proven** (the run's own package answer gave `{build.get('verdict') or 'nothing'}`)")
            + (f", side {build.get('side')}" if build.get("side") else ""),
            f"Result: {proven} of {len(rows)} lines settled by this bundle{composition}.",
            "",
            "## Checklist",
            ""]
    return out


def run_export(store: Store, host: str, run_id: str, suite: str, manifest: dict[str, Any], *,
               base: str = "", root: Path | None = None) -> str:
    """One bundle's QA export: the contract, marked from that bundle's verdicts, every line accounted for."""
    rows = run_rows_for(store, host, run_id, manifest)
    states_map = decide_run(rows)
    out = "\n".join(run_header(store, host, run_id, suite, manifest, rows, states_map)) + "\n"
    out += _marked_documents(suite, rows, states_map, base=base, root=root)
    return out


def _marked_documents(suite: str, rows: list[dict[str, Any]], states_map: dict[int, tuple[str, str, str]], *,
                      base: str = "", root: Path | None = None) -> str:
    """Both documents, marked: upstream's, then ours, each by the states of whichever export is asking.

    Split out because the store-wide export and a per-bundle export differ in **how a mark is earned** and must not
    differ in anything else - not the wording, not the order, not which section our lines land in.
    """
    def mark_for(row_n: int, slug: str, into: dict[str, tuple[str, str]]) -> None:
        state = states_map.get(row_n)
        if not state:
            return
        mark, note, rule = state
        row = next((item for item in rows if int(item["n"]) == row_n), None)
        links = evidence_links(row, suite, base=base) if row else []
        pieces = [note] if note else []
        if rule not in ("pair rule", "no coverage"):
            pieces.append(f"*{rule}*")
        suffix = ("  — " + "; ".join(pieces)) if pieces else ""
        into[slug] = (mark, suffix + (" · " + " · ".join(links) if links else ""))

    document = checklist_doc.load(suite, root or ROOT)[0]
    lines = checklist_doc.parse(document)
    states: dict[str, tuple[str, str]] = {}
    for line in lines:
        mark_for(line.n, line.slug, states)
    out = checklist_doc.reemit(document, states) + "\n"

    additions_document, addition_lines = checklist_doc.load_additions(suite, root or ROOT)
    if addition_lines:
        offset = len(lines)  # the manifest numbers our lines after upstream's, in the same order
        addition_states: dict[str, tuple[str, str]] = {}
        for line in addition_lines:
            mark_for(offset + line.n, line.slug, addition_states)
        out += ("\n## Additions this project makes\n\n"
                "The lines below are **not upstream's**: they are claims this project's tests settle that "
                f"`TESTING.md` never asks, from `docs/additions/{suite}.md`. Same marks, same rules, and their "
                "checkbox pages say so too.\n\n"
                + checklist_doc.reemit(additions_document, addition_states) + "\n")
    return out


def evidence_links(row: dict[str, Any], suite: str, *, base: str = "") -> list[str]:
    """The links behind one checkbox, in the order a reviewer opens them.

    Three kinds, kept distinct because they answer different questions: the checkbox's own page (what is asked, and
    how this project checks it), one link per bundle id whose verdict settles it - straight into the folder of that
    run's evidence, because a verdict that takes two clicks to check is a verdict nobody checks - and the run that
    recorded each side's verdict, which is where the witnesses and screenshots live.  A person's manual verdict is
    linked too, labelled as theirs, and to the history entry behind it rather than to a live form: that entry is
    readable evidence, not an input surface.
    """
    links = [f"[this checkbox]({base}/checklist/{suite}/{row['n']})"]
    for name in row.get("item_ids") or []:
        folder_links = [f"[`{name}` in the {builds.SIDE_LABEL[side].split(' · ')[0]} bundle]"
                        f"({base}/bundle/{entry['host']}/{entry['run_id']}/items/{name}/)"
                        for side in builds.SIDES
                        if (entry := (row.get("sides") or {}).get(side) or {})
                        and entry.get("run_id") and entry.get("host")]
        # A name with no run behind it is stated, not linked: a link into a folder this hub has never received
        # is a click that leads to "not found", which reads like the evidence was deleted rather than never sent.
        links.extend(folder_links or [f"`{name}`"])
    for side in builds.SIDES:
        entry = (row.get("sides") or {}).get(side) or {}
        if entry.get("run_id") and entry.get("host"):
            short = builds.SIDE_LABEL[side].split(" · ")[0]
            links.append(f"[{short} run `{entry['run_id']}`]({base}/run/{entry['host']}/{entry['run_id']})")
    for record in row.get("manual") or []:
        links.append(f"[manual verdict by {record.get('operator') or 'a person'}]"
                     f"({base}/history/manual/{record.get('entry')})")
    return links


def side_label(facts: dict[str, Any], suite: str) -> str:
    """One side of the pair, in the store's own words: package, version, commit tail.

    Several verified versions on one side is a real state - two runs, two builds - and it is printed as a list
    rather than collapsed to one, because collapsing would be a guess about which run the reader means.  With
    nothing verified, the side says what was *declared* instead, which is a plan and not a measurement.
    """
    seen = facts.get("seen") or {}
    if not seen:
        declared = facts.get("declared") or {}
        if declared:
            version = declared.get("version") or "no version declared"
            branch = f", from branch {declared['branch']}" if declared.get("branch") else ""
            return f"not measured (declared as {version}{branch})"
        return "not declared, not measured"
    subject = builds.subject_for(suite)
    parts = []
    for version in sorted(seen):
        commit = commit_of(version)
        parts.append(f"{subject} {version} (commit {commit})" if commit
                     else f"{subject} {version} (no commit tail in this version)")
    return "; ".join(parts)


def header(store: Store, suite: str, manifest: dict[str, Any], rows: list[dict[str, Any]],
           states_map: dict[int, tuple[str, str, str]], *, base: str = "") -> list[str]:
    """What a reader needs before believing a single box: which two builds, which runs, the count, and any regression."""
    facts = campaign_side_facts(store, suite)
    proven = sum(1 for mark, _note, _rule in states_map.values() if mark == "x")
    regressions = [row for row in rows if campaigns.pair_result(row.get("sides") or {})[0] == "worse on B"]
    out = [
        "# Regression checklist",
        "",
        f"Checklist: <{blob(manifest)}> (document sha256 `{manifest.get('document_sha256')}`).",
    ]
    if manifest.get("additions_sha256"):
        ours = sum(1 for row in rows if not row.get("upstream", True))
        out += ["", f"Additions: `docs/additions/{suite}.md` (sha256 `{manifest['additions_sha256']}`) - "
                    f"{ours} line(s) this project added, joined by the same quote rule and marked as ours below."]
    out += ["",
            "A box is marked when the pair rule settles it: passed on both builds, or failed on the baseline and "
            "passing on the candidate. Everything else is left unchecked with its reason beside the line.",
        "",
        "| side | build it was measured on | runs |",
        "| --- | --- | --- |",
    ]
    for side in builds.SIDES:
        entry = facts[side]
        runs = sorted({run for info in (entry.get("seen") or {}).values() for run in info["runs"]})
        out.append(f"| {builds.SIDE_LABEL[side]} | {side_label(entry, suite)} | "
                   + (", ".join(f"`{run}`" for run in runs) if runs else "none") + " |")
    upstreams = sum(1 for row in rows if row.get("upstream", True))
    ours = len(rows) - upstreams
    composition = f" ({upstreams} upstream, {ours} this project added)" if ours else ""
    out += ["", f"Result: {proven} of {len(rows)} checkboxes proven on this pair{composition}; "
                f"{len(regressions)} regression(s).", ""]
    if regressions:
        out += ["**Regressions** - passed on the baseline, failed on the candidate:", ""]
        out += [f"- line {row['n']}: {row['checkbox']} ([evidence]({base}/checklist/{suite}/{row['n']}))"
                for row in regressions]
        out.append("")
    repo = repository(manifest)
    if repo:
        out += [f"Commit tails name builds in <https://github.com/{repo}>.", ""]
    if not base:
        out += ["*Links are hub-relative. Set **Resources → base URL** in the hub's settings for absolute links a "
                "pull request can resolve.*", ""]
    return out


def export(store: Store, suite: str, manifest: dict[str, Any], *, base: str = "", root: Path | None = None) -> str:
    """The upstream document, marked and linked - then ours - the text meant for a pull request or a QA review."""
    rows = rows_for(store, suite, manifest)
    states_map = decide(rows)
    out = "\n".join(header(store, suite, manifest, rows, states_map, base=base)) + "\n"
    return out + _marked_documents(suite, rows, states_map, base=base, root=root)


def summary(store: Store, suite: str, manifest: dict[str, Any]) -> dict[str, Any]:
    """The same facts as `export`, as data, for the hub's own pages - so a page and an export cannot disagree."""
    rows = rows_for(store, suite, manifest)
    states_map = decide(rows)
    facts = campaigns.side_facts(store, suite, [meta for meta in store.runs()
                                                if str(meta.get("suite") or "") == suite])
    return {
        "suite": suite,
        "rows": rows,
        "states": states_map,
        "proven": sum(1 for mark, _note, _rule in states_map.values() if mark == "x"),
        "total": len(rows),
        "regressions": [row for row in rows if campaigns.pair_result(row.get("sides") or {})[0] == "worse on B"],
        "no_coverage": [row for row in rows if not row.get("item_ids")],
        "sides": facts,
        "document_sha256": manifest.get("document_sha256") or "",
        "additions_sha256": manifest.get("additions_sha256") or "",
        "ours": sum(1 for row in rows if not row.get("upstream", True)),
        "source": manifest.get("source") or "",
        "blob": blob(manifest),
    }
