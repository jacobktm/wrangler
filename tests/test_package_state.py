#!/usr/bin/env python3
"""The run page must state the package it is a claim about, not just dump the box's version answer.

Asked on 2026-12-30 about a screenshot of a deployed run page: the only place the box's package state appeared was
the collapsed `apt-cache policy` block at the bottom, eight packages in a scroll, and the one the verdicts describe
was indistinguishable from the others.

    this really needs to show data for the package actually being tested

So the page now reads that answer out: installed, candidate, the commit the version names, and the version table the
box's own lists returned - which archive offers which version, and the priority numbers that decide what `apt`
picks.  The verbatim block stays where it was, because it is the evidence and the reading of it is not a
substitute for it.

The part worth pinning is not the layout, it is where the package name comes from and what the page is forbidden to
say without it.  Three sources in order - this run's build check, this hub's declaration for the suite and side,
the harness's table for the suite - and each one is labelled as what it is.  `builds.subject_for()` answers for an
unknown suite with a guess; a page that used that route would let a run claim it tested a package nobody named, so
these pins hold the guess out and hold the four honest absences in.
"""
from __future__ import annotations

import pathlib
import re
import tempfile

from hub import builds
from hub.render import run
from hub.store import Store, parse_apt_policy, version_evidence_text

BOX = "10.17.90.120"
RUN = "20261229T175933Z-5f1883"

#: The bytes, as a box answered them.  The `cosmic-settings`, `cosmic-settings-daemon` and `cosmic-panel`
#: stanzas are 10.17.90.120's, read off the deployed run page on 2026-12-30.  The second `cosmic-settings` row -
#: the same package offered by `staging/testing-cosmic-settings-pr2378` at priority 500 - is the branch case
#: measured on 10.17.91.235 on 2026-12-29 and recorded in `store.parse_apt_policy`; it is put on this box here so
#: one fixture can pin both the installed version and an unpinned branch build, and nothing in these pins depends
#: on which release that box was on.
RAW = """cosmic-settings:
  Installed: 1.12.0~1798041764~24.04~93fdf5e
  Candidate: 1.12.0~1798041764~24.04~93fdf5e
  Version table:
 *** 1.12.0~1798041764~24.04~93fdf5e 1001
        1001 http://apt.pop-os.org/release noble/main amd64 Packages
        100 /var/lib/dpkg/status
     1.12.0~1798469446~24.04~081599f 500
        500 http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378 noble/main amd64 Packages
cosmic-settings-daemon:
  Installed: 1.12.0~1797612346~24.04~966416c
  Candidate: 1.12.0~1797612346~24.04~966416c
  Version table:
 *** 1.12.0~1797612346~24.04~966416c 1001
        1001 http://apt.pop-os.org/release noble/main amd64 Packages
        100 /var/lib/dpkg/status
cosmic-panel:
  Installed: 1.12.0~1797539714~24.04~52b13c3
  Candidate: 1.12.0~1797539714~24.04~52b13c3
  Version table:
 *** 1.12.0~1797539714~24.04~52b13c3 1001
        1001 http://apt.pop-os.org/release noble/main amd64 Packages
system76-power:
  Installed: 1.2.8~1797592678~24.04~03dd74e
  Candidate: 1.2.8~1797592678~24.04~03dd74e
  Version table:
 *** 1.2.8~1797592678~24.04~03dd74e 1001
        1001 http://apt.pop-os.org/release noble/main amd64 Packages
"""

BUILD = {"side": "candidate", "verdict": "matched", "subject": "cosmic-settings",
         "expected": {"version": "1.12.0~1798041764~24.04~93fdf5e"},
         "found": {"cosmic-settings": {"installed": "1.12.0~1798041764~24.04~93fdf5e", "commit": "93fdf5e"}}}

#: Which packages the page presents as this run's, read back out of the markup it rendered.
#:
#: Read rather than searched for, because the question is a set comparison - "are these exactly the packages this
#: run asked about?" - and not "do these particular forbidden words appear?".  The heading is the one package the
#: verdicts describe; a beside row is a package the suite also asked about and does not judge; the folded list is
#: what an old broad record happens to hold.
SUBJECT_HEADING = re.compile(r"<h3><code>([^<]+)</code> - the package this run&#39;s verdicts describe</h3>")
BESIDE_ROW = re.compile(r"<td><code>([^<]+)</code></td><td>beside the subject, never judged</td>")
FOLDED_NAMES = re.compile(r"<p class=mono>([^<]*)</p>")


def _named(html: str) -> tuple[str, set[str], set[str]]:
    """(the subject the page names, the packages beside it, the packages folded away as not this run's claim)."""
    heading = SUBJECT_HEADING.search(html)
    folded: set[str] = set()
    # Anchored on the fold's own sentence, not on "the first <details> on the page": a run page has other
    # collapsed blocks, and reading one of theirs would make this reader return someone else's list.
    marker = "in this answer that are not part of this suite&#39;s claim"
    if marker in html:
        found = FOLDED_NAMES.search(html.split(marker, 1)[1].split("</details>", 1)[0])
        if found:
            folded = {name.strip() for name in found.group(1).split(",") if name.strip()}
    return (heading.group(1) if heading else "", set(BESIDE_ROW.findall(html)), folded)


def _page(tmp_path, *, meta: dict) -> str:
    store = Store(pathlib.Path(tmp_path) / "store")
    base = {"host": BOX, "run_id": RUN, "suite": "cosmic-settings", "run_status": "passed",
            "started": "2026-12-29T17:54:33+0000"}
    base.update(meta)
    store.save_run(BOX, RUN, base)
    return run(store, BOX, RUN)


def _full(**extra) -> dict:
    meta = {"versions_raw": RAW, "versions": parse_apt_policy(RAW), "versions_command": version_evidence_text()}
    meta.update(extra)
    return meta


# ---------------------------------------------------------------- the package under test, in words

def test_the_subject_leads_and_says_where_its_name_came_from(tmp_path):
    html = _page(tmp_path, meta=_full(build=BUILD))
    heading = "<h3><code>cosmic-settings</code> - the package this run&#39;s verdicts describe</h3>"
    assert heading in html, "the package the run is about gets its own heading, not a line in a dump"
    assert html.index(heading) < html.index("The packages beside the subject"), \
        "it comes first: a reader who scrolls once should land on the package the verdicts describe"
    assert "named by this run" in html and "own build check" in html, \
        "and the page says the name came from this run's record, not from a convention"


def test_the_installed_candidate_and_commit_are_written_out(tmp_path):
    html = _page(tmp_path, meta=_full(build=BUILD))
    for value in ("1.12.0~1798041764~24.04~93fdf5e", "93fdf5e"):
        assert value in html
    assert "candidate - what a plain install would pick" in html, \
        "candidate is not the same fact as installed, and on an immutable box the difference is the whole question"


def test_the_box_version_table_is_read_rather_than_left_as_bytes(tmp_path):
    """The part the raw block made hardest to see: what else the box's lists offer, and at what priority."""
    html = _page(tmp_path, meta=_full(build=BUILD))
    assert "1.12.0~1798469446~24.04~081599f" in html, "the branch's build, named in the section, not only in the pre"
    assert "on the lists, not installed" in html
    assert "http://apt.pop-os.org/staging/testing-cosmic-settings-pr2378" in html
    assert "priority 500" in html and "priority 1001" in html, "the numbers that decide, not the version strings"
    assert "1 other version of this package" in html
    assert "decided by the priority numbers above, not by which string is newest" in html


# ---------------------------------------------------------------- where the name may come from

def test_a_declaration_is_labelled_as_one_when_the_run_has_no_build_check(tmp_path):
    """A hub's settings are a plan.  Used without the run's own record, the page has to say the plan went un-checked."""
    store = Store(pathlib.Path(tmp_path) / "store")
    store.save_config({"defaults": {"targets": {"cosmic-settings": {
        "candidate": {"package": "cosmic-settings", "version": "1.12.0~1798469446~24.04~081599f"}}}}})
    store.save_run(BOX, RUN, {"host": BOX, "run_id": RUN, "suite": "cosmic-settings", "run_status": "passed",
                              "started": "2026-12-29T17:54:33+0000", **_full()})
    html = run(store, BOX, RUN)
    assert "named by this hub" in html \
        and "settings for suite cosmic-settings on B · candidate" in html, "and which side the plan was for"
    assert "never compared with the box" in html, \
        "the label is a declaration, and the page says no comparison backed it"


def test_an_unknown_suite_gets_no_package_and_says_so(tmp_path):
    """`builds.subject_for()` guesses for an unknown suite.  This page must not use that guess.

    The guess is deliberate in the harness and wrong on a page: a run whose suite nobody has a table for has no
    package named in its record, and naming one anyway is how a run starts to claim it tested a package nobody
    said it was about.
    """
    html = _page(tmp_path, meta=_full(suite="bluetooth", build={}))
    assert builds.subject_for("bluetooth") == "cosmic-settings", "the harness does guess; that is what is pinned out"
    assert "No package is named for this run" in html
    assert "<h3><code>cosmic-settings</code>" not in html, "and the guess is not presented as this run's subject"


# ---------------------------------------------------------------- the four absences, said as four sentences

def test_a_block_that_omits_the_subject_says_what_it_omitted(tmp_path):
    versions = {name: info for name, info in parse_apt_policy(RAW).items() if name != "system76-power"}
    meta = _full(suite="system76-power", versions=versions,
                 build={"side": "candidate", "verdict": "not recorded", "subject": "system76-power",
                        "expected": {"version": "1.2.8~1797592678~24.04~03dd74e"}, "found": {}})
    html = _page(tmp_path, meta=meta)
    assert "The version block does not mention the package this run is about" in html
    assert "it is not proof the package is absent from the box" in html, \
        "what the box answered is not the same statement as what the box contains"
    # Escaped exactly once by `banner()`: the sentence is plain text on the page, and a doubled escape is how a
    # page ends up printing `&lt;code&gt;` where a reviewer expected a package name.
    assert "system76-power (named by this run&#x27;s own build check) is not among the 3 packages" in html


def test_an_unreadable_version_table_is_not_reported_as_an_empty_one(tmp_path):
    """`parse_apt_policy` returns an empty version list for a table it cannot read.  The page must not read that as
    "nothing offers this package"."""
    meta = _full(versions={"cosmic-settings": {"installed": "1.12.0", "candidate": "1.12.0", "commit": None,
                                              "versions": []}}, build=BUILD)
    html = _page(tmp_path, meta=meta)
    assert "The hub cannot read this package" in html
    assert "is not" in html and "nothing offers it" in html


def test_no_version_block_is_a_gap_in_the_record_not_a_fact_about_the_box(tmp_path):
    html = _page(tmp_path, meta={"build": BUILD})
    assert "No version block in this run" in html
    assert "a gap in what the hub collected, not a fact about the box" in html


def test_an_answer_the_hub_cannot_parse_stays_verbatim(tmp_path):
    html = _page(tmp_path, meta={"versions_raw": "cosmic-settings:\n  something odd\n", "versions": {},
                                 "versions_command": version_evidence_text()})
    assert "the hub could not read a package out of 2 lines of it" in html
    assert "nothing is inferred from it here" in html


# ---------------------------------------------------------------- the reading does not replace the record

def test_the_verbatim_block_is_still_the_record(tmp_path):
    """A summary above a dump is only honest while the dump is still there, unchanged."""
    html = _page(tmp_path, meta=_full(build=BUILD))
    assert RAW in html, "the box's answer is served exactly as collected, in the box's own order"
    assert html.index(RAW) > html.index("<h3><code>cosmic-settings</code>"), \
        "and it is still below the reading, where a claim gets checked against it"
    assert "the reading of it, with the package under test first, is in the section above" in html


def test_the_other_packages_are_labelled_by_what_they_are_to_this_run(tmp_path):
    """`cosmic-settings-daemon` is context the harness asked for; the rest was asked by the same command and
    is nobody's claim here.  Those are different facts, and the page keeps them apart."""
    html = _page(tmp_path, meta=_full(build=BUILD))
    assert "beside the subject, never judged" in html
    assert "stamped from its own build" in html


def test_the_packages_the_page_names_are_the_packages_this_run_asked_about(tmp_path):
    """The rule worth holding, from the 2026-12-30 complaint about a deployed cosmic-settings run page:

        this is the cosmic-settings tests so it should not be mentioning cosmic-panel or system76-power

    Held as a set comparison rather than as a list of names that must not appear.  What has to be true is that
    every package the page presents as one of this run's is a package this run's own `apt-cache policy` question
    was about - so the names are read back out of the markup and compared with `builds.packages_for(suite)`.  A
    denylist would pass for the wrong reason: on a box that merely happens not to have the others installed, a
    page that asked the whole lab list would look correct.
    """
    answered = set(parse_apt_policy(RAW))
    for suite in sorted(builds.SUITE_SUBJECT):
        asked = set(builds.packages_for(suite))
        meta = _full(suite=suite, build={"side": "candidate", "verdict": "matched",
                                         "subject": builds.subject_for(suite), "expected": {}, "found": {}})
        html = _page(pathlib.Path(tmp_path) / suite, meta=meta)
        subject, beside, folded = _named(html)
        assert subject == builds.subject_for(suite), f"{suite}: the heading names {subject!r}"
        assert {subject} | beside == asked & answered, \
            f"{suite}: the page names {sorted({subject} | beside)}, this run asked about {sorted(asked)}"
        assert beside <= asked - {subject}, f"{suite}: a package beside the subject that the suite never claimed"
        assert len(SUBJECT_HEADING.findall(html)) == 1, f"{suite}: two packages presented as this run's subject"


def test_what_is_not_this_runs_claim_is_counted_and_folded_not_tabled(tmp_path):
    """An old broad record still holds packages this suite never claimed.  They are named once, folded, and
    never given a row - a row is what made them read as part of the run."""
    asked = set(builds.packages_for("cosmic-settings"))
    html = _page(tmp_path, meta=_full(build=BUILD))
    subject, beside, folded = _named(html)
    assert folded == set(parse_apt_policy(RAW)) - asked, \
        "the fold names exactly what the record holds and the suite did not ask about"
    assert not beside & folded, "and none of them is presented as one of this run's packages"
    assert f"{len(folded)} packages in this answer that are not part of this suite&#39;s claim" in html, \
        "the count on the page is the count of what is folded, not a number written beside it"
    assert "A collect now asks only the suite&#39;s own packages" in html


def test_a_record_collected_for_its_suite_names_those_and_nothing_else(tmp_path):
    """The fix is at the collect, not only at the page: a record asked for its own suite's packages has nothing extra."""
    packages = builds.collect_packages("cosmic-settings")
    versions = {name: info for name, info in parse_apt_policy(RAW).items() if name in packages}
    meta = _full(versions=versions, versions_raw=RAW.split("cosmic-panel:")[0],
                 versions_command=version_evidence_text(packages), build=BUILD)
    html = _page(tmp_path, meta=meta)
    subject, beside, folded = _named(html)
    assert {subject} | beside == set(packages) and folded == set(), (sorted({subject} | beside), sorted(packages))
    assert "not part of this suite&#39;s claim" not in html, "nothing to fold away, so no sentence about it"
    assert version_evidence_text(packages) in html, "the page quotes the command that was actually asked"
