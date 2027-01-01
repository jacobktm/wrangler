"""The per-bundle QA export: the upstream checklist, marked as one bundle marks it, every line linked to its evidence.

This is one of the two marked checklists the hub produces; the release claim is the campaign's pair export
(`hub.campaign_export`), and the two share the document shape so a reviewer reads the same checklist either way.
The shape was given on 2026-12-29 as the upstream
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

When a box gets `[x]` in this document
-------------------------------------
This export marks one bundle: a line is checked when **this run** recorded a passing verdict for it, and every
empty box says which kind of absence it is - failed here, no verdict in this bundle, no id wired to the line, a
manual line, a faulted harness run.  The pair rule that makes a release claim (`hub.vocabulary.compare`, used by
the campaign export) is the stronger claim - passed on both sides, improving, regression - and a checked box here
is always the weaker one, which the header of the document says in its own words.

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

from hub import builds, checklist, checklist_doc
from hub.comparison import children_of
from hub.store import Store

ROOT = Path(__file__).resolve().parent.parent

#: The upstream repository for a suite, read out of the `source` URL of its own manifest - the same URL the
#: checklist text came from, so a commit link cannot point at a repo nobody declared.  Both spellings appear in
#: this repo's manifests: the blob page a person reads, and the raw URL a script fetches.
_REPO = re.compile(r"(?:https://github\.com|https://raw\.githubusercontent\.com)/([^/]+)/([^/]+)/")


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
    rows = checklist.rows(manifest, {name: entries for name, entries in index.items() if entries})
    # Which side this bundle's evidence belongs to, as the run's own record says.  `checklist.paired` fills this key
    # for a pair export; a per-bundle export has one run, so the join is one entry - and it is what lets the export
    # link a claim to the folder its evidence is in instead of naming an id and leaving the reader to walk there.
    # A run that never matched a declared build belongs to no side, and is labelled as this run's evidence rather
    # than as A or B.
    meta = store.read_meta(host, run_id) or {}
    side = str((meta.get("build") or {}).get("side") or "") if isinstance(meta.get("build"), dict) else ""
    attachment = {side if side in builds.SIDES else "unattributed": {"host": host, "run_id": run_id}}
    for row in rows:
        if row.get("item_ids"):
            row["sides"] = attachment
    return rows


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
            # The same sentence the campaign page and the campaign export print, so one run is never described three
            # ways (`hub.builds.build_claim`).
            + f" - {builds.build_claim(build.get('verdict'))}"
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
    def mark_for(row_n: int, line_n: int, into: dict[int, tuple[str, str]]) -> None:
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
        into[line_n] = (mark, suffix + (" · " + " · ".join(links) if links else ""))

    document = checklist_doc.load(suite, root or ROOT)[0]
    lines = checklist_doc.parse(document)
    states: dict[int, tuple[str, str]] = {}
    for line in lines:
        mark_for(line.n, line.n, states)
    out = checklist_doc.reemit(document, states) + "\n"

    additions_document, addition_lines = checklist_doc.load_additions(suite, root or ROOT)
    if addition_lines:
        offset = len(lines)  # the manifest numbers our lines after upstream's, in the same order
        addition_states: dict[int, tuple[str, str]] = {}
        for line in addition_lines:
            mark_for(offset + line.n, line.n, addition_states)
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
        folder_links = [f"[`{name}` in the {_side_word(side)} bundle]"
                        f"({base}/bundle/{entry['host']}/{entry['run_id']}/items/{name}/)"
                        for side in (*builds.SIDES, "unattributed")
                        if (entry := (row.get("sides") or {}).get(side) or {})
                        and entry.get("run_id") and entry.get("host")]
        # A name with no run behind it is stated, not linked: a link into a folder this hub has never received
        # is a click that leads to "not found", which reads like the evidence was deleted rather than never sent.
        links.extend(folder_links or [f"`{name}`"])
    for side in (*builds.SIDES, "unattributed"):
        entry = (row.get("sides") or {}).get(side) or {}
        if entry.get("run_id") and entry.get("host"):
            links.append(f"[{_side_word(side)} run `{entry['run_id']}`]({base}/run/{entry['host']}/{entry['run_id']})")
    for record in row.get("manual") or []:
        links.append(f"[manual verdict by {record.get('operator') or 'a person'}]"
                     f"({base}/history/manual/{record.get('entry')})")
    return links


def _side_word(side: str) -> str:
    """How a bundle is named in a link: the side it proved, or plainly this run when nothing proved a side.

    A verdict whose run never matched a declared build belongs to no side of a pair, and labelling its evidence "A" or
    "B" would be a claim the run did not earn.  The evidence is still there and still linked - it is the label that has
    to stay honest.
    """
    return builds.SIDE_LABEL[side].split(" · ")[0] if side in builds.SIDES else "this run's"


